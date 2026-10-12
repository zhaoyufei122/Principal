"""Antigravity CLI (agy) adapter: Gemini models, plus the Claude and GPT models agy offers.

`agy -p=<prompt> --output-format stream-json`, and `--conversation <id>` from the second turn on (agy names the
conversation in its first event). agy's print mode cannot ask for permission and does not run hooks, so it runs
with --dangerously-skip-permissions and every dangerous command goes through the command gate on PATH.
agy's stream has no thinking, so only the reply text and tool steps are shown.
"""

import json
import shutil
from pathlib import Path

from core.agents.base import Adapter, TurnResult, clean_env, spawn
from core.config import BIN_DIR, DATA

GATE_DIR = DATA / "gate"


def tool_summary(name: str, params: dict) -> tuple[str, str]:
    """(one-line summary, input shown when unfolded) for an agy tool step."""
    p = params or {}
    if name == "run_command":
        cmd = p.get("CommandLine", "")
        return f"运行：{cmd[:200]}", cmd
    path = p.get("AbsolutePath") or p.get("TargetFile") or p.get("FilePath") or p.get("Path") or ""
    base = Path(path).name if path else ""
    if name in ("view_file", "view_file_outline", "read_file"):
        return f"读取：{base}", path
    if name.startswith(("write_to_file", "replace_file_content", "multi_replace", "edit")):
        return f"修改：{base}", path
    if name in ("grep_search", "find_by_name", "codebase_search", "list_dir"):
        q = p.get("Query") or p.get("Pattern") or p.get("SearchPath") or p.get("DirectoryPath") or ""
        return f"搜索：{q}", json.dumps(p, ensure_ascii=False, indent=1)
    if name.startswith("search_web") or name == "read_url_content":
        return f"搜索网页：{p.get('query') or p.get('Url') or ''}", json.dumps(p, ensure_ascii=False, indent=1)
    return f"使用 {name}", json.dumps(p, ensure_ascii=False, indent=1)


class AgyAdapter(Adapter):
    provider = "agy"

    def __init__(self):
        self.exe = shutil.which("agy") or str(Path.home() / ".local/bin/agy")

    def build_cmd(self, spec: dict, prompt: str) -> list[str]:
        cmd = [self.exe, "--output-format", "stream-json", "--dangerously-skip-permissions",
               "--model", f"{spec['model']}-{spec['effort']}"]
        if spec.get("permission") == "read":
            cmd += ["--mode", "plan"]
        if spec.get("started"):
            cmd += ["--conversation", spec["session_id"]]
        return cmd + [f"-p={prompt}"]  # "-p=" form: a prompt starting with "-" is never taken for a flag

    async def run_turn(self, spec, prompt, on_event, on_proc) -> TurnResult:
        path = clean_env().get("PATH", "")
        env = clean_env({"LAB_SESSION_KEY": spec["key"], "LAB_CALL_CHAIN": ",".join(spec.get("call_chain", ())),
                         "PATH": f"{GATE_DIR}:{BIN_DIR}:{path}"})
        proc = await spawn(self.build_cmd(spec, prompt), spec["cwd"], env)
        on_proc(proc)
        conv, result, steps, texts = None, None, {}, {}
        async for raw in proc.stdout:
            try:
                ev = json.loads(raw)
            except json.JSONDecodeError:
                continue
            on_event(ev)
            kind = ev.get("event")
            body = ev.get(kind) or {}
            if kind == "init":
                conv = body.get("conversation_id") or ev.get("conversation_id")
            elif kind == "step_update" and body.get("step_type") == "agent_response" and body.get("text_delta"):
                texts[body.get("step_index")] = texts.get(body.get("step_index"), "") + body["text_delta"]
            elif kind == "step_update" and body.get("step_type") == "tool":
                info = body.get("tool_info") or {}
                text, shown = tool_summary(info.get("name", body.get("tool_name", "")), info.get("parameters"))
                row = steps.setdefault(body.get("step_index"), {"role": "tool", "text": text, "detail": {"input": shown}})
                if body.get("state") == "DONE":
                    row["detail"]["output"] = str(info.get("output", ""))[:8000]
                    row["detail"]["ok"] = not info.get("error")
            elif kind == "result":
                result = body
        stderr = (await proc.stderr.read()).decode(errors="replace")[-2000:]
        await proc.wait()
        conv = conv or (result or {}).get("conversation_id")
        # agy keeps no history file the APP can read: the steps go into Principal's own transcript
        ordered = [steps[k] for k in sorted(steps)]
        extra = {"steps": ordered, "texts": [texts[k] for k in sorted(texts) if texts[k].strip()],
                 "actions": [{"text": s["text"], "ok": s["detail"].get("ok")} for s in ordered
                             if s["text"].startswith(("运行：", "修改："))],
                 "progressed": bool(steps or texts)}
        if result and result.get("status") == "SUCCESS":
            return TurnResult(True, (result.get("response") or "").strip() or "（这一轮没有文字回复）", conv, extra=extra)
        err = (result or {}).get("error") or stderr.strip() or f"agy 退出码 {proc.returncode}"
        if result and result.get("denied_actions"):
            err += "（agy 拒绝了需要权限的操作）"
        return TurnResult(False, "", conv, error=err, extra=extra)
