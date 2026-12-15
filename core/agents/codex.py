"""Codex adapter: `codex exec` for the first turn, `codex exec resume <thread>` afterwards; or (interactive) the
Codex of a role's terminal (core/console.py).

Codex names the thread only after the first turn (thread.started), so the manager renames the session then.
Read-only roles run in the read-only sandbox; workers may write inside the lab folder only.

A terminal reports what happens inside through Codex's hooks, which take the same events and fields as Claude
Code's. They are given on the command line (-c hooks.<Event>=...), so the user's own config is never touched, and
--dangerously-bypass-hook-trust runs them without the review Codex asks for hooks it has not seen: they are
Principal's own, the same reporter the Claude terminals use.
"""

import json
import shutil
from pathlib import Path

from core.agents.base import Adapter, TurnResult, clean_env, session_title, spawn
from core.agents import principal_mcp
from core.config import BIN_DIR, CORE_INFO, ROOT

REPORT = f"/usr/bin/python3 {ROOT / 'core/hooks/console_hook.py'}"
HOOKS = {"SessionStart": 10, "UserPromptSubmit": 10, "PreToolUse": 10, "Stop": 10, "Interrupt": 3}  # timeout, s


def lab_step(item: dict) -> tuple[str, dict]:
    """Present the actual MCP call and its receipt, not the script that wrapped it."""
    labels = {"lab_status": "查看实验室", "lab_ask": "询问岗位", "lab_tell": "留言", "lab_assign": "派发任务",
              "lab_report": "向秘书请示", "lab_accept": "验收任务", "lab_reject": "退回任务", "lab_result": "取回回复"}
    args, result = item.get("arguments") or {}, item.get("result") or {}
    target = args.get("target") if isinstance(args, dict) else None
    label = labels.get(item.get("tool"), "实验室协作") + (f" · {target}" if target else "")
    output = "\n".join(c.get("text", "") for c in result.get("content", []) if c.get("type") == "text")
    ok = item.get("status") == "completed" and not (item.get("error") or result.get("isError") or result.get("is_error"))
    return label, {"input": json.dumps(args, ensure_ascii=False)[:4000],
                   "output": (output or str(item.get("error") or ""))[:8000], "ok": ok}


def record_event(ev: dict, texts: list[str], actions: dict) -> None:
    """Fold one event (codex exec --json, or a terminal's session-file item made into one) into the turn's record."""
    item = ev.get("item") or {}
    if ev.get("type") != "item.completed":
        return
    if item.get("type") == "agent_message" and (item.get("text") or "").strip():
        texts.append(item["text"])
    elif item.get("type") == "command_execution":
        actions[item.get("id") or len(actions)] = {"text": f"运行：{(item.get('command') or '')[:300]}",
                                                   "ok": item.get("exit_code") == 0}
    elif item.get("type") == "mcp_tool_call" and item.get("server") == principal_mcp.SERVER:
        label, detail = lab_step(item)
        actions[item.get("id") or len(actions)] = {"text": label, "ok": detail["ok"]}
    elif item.get("type") == "file_change":
        for ch in item.get("changes") or []:
            actions[f"{item.get('id')}:{ch.get('path')}"] = {"text": f"修改：{ch.get('path', '')}", "ok": True}


def rollout_event(line: dict) -> dict | None:
    """A step in a Codex session file, in the shape `codex exec --json` gives it (what the APP shows live)."""
    p = line.get("payload") or {}
    if line.get("type") != "event_msg" or p.get("type") != "item_completed":
        return None
    it = p.get("item") or {}
    kind = it.get("type")
    if kind == "McpToolCall" and it.get("server") == principal_mcp.SERVER:
        return {"type": "item.completed", "item": {**it, "type": "mcp_tool_call"}}
    if kind == "AgentMessage":
        text = "".join(c.get("text", "") for c in it.get("content") or [] if isinstance(c, dict))
        return {"type": "item.completed", "item": {"id": it.get("id"), "type": "agent_message", "text": text}}
    if kind == "CommandExecution":
        cmd = it.get("command")
        if isinstance(cmd, list):  # ["/bin/bash", "-lc", "ls -la"]: the line it ran
            cmd = cmd[-1] if len(cmd) >= 3 and cmd[-2] in ("-lc", "-c") else " ".join(cmd)
        return {"type": "item.completed", "item": {
            "id": it.get("id"), "type": "command_execution", "command": cmd or "",
            "aggregated_output": it.get("aggregated_output") or "", "exit_code": it.get("exit_code")}}
    if kind == "FileChange":
        changes = it.get("changes") or {}
        return {"type": "item.completed", "item": {"id": it.get("id"), "type": "file_change", "changes": [
            {"path": path, "kind": (v or {}).get("type", "")} for path, v in changes.items()]}}
    if kind == "Reasoning":
        text = "\n".join(x if isinstance(x, str) else x.get("text", "") for x in it.get("summary_text") or [])
        return {"type": "item.completed", "item": {"id": it.get("id"), "type": "reasoning", "text": text}}
    return None


class CodexAdapter(Adapter):
    provider = "codex"

    def __init__(self):
        self.exe = shutil.which("codex") or str(Path.home() / ".local/bin/codex")

    def list_sessions(self, cwd: str, limit: int = 30) -> list[dict]:
        home = Path.home() / ".codex"
        names = {}
        try:
            for line in (home / "session_index.jsonl").read_text(encoding="utf-8").splitlines():
                d = json.loads(line)
                names[d.get("id")] = d.get("thread_name")
        except (OSError, json.JSONDecodeError):
            pass
        files = sorted((home / "sessions").glob("*/*/*/rollout-*.jsonl"), key=lambda f: f.stat().st_mtime, reverse=True)
        out = []
        for f in files[:400]:  # the first line names the thread and its working folder
            try:
                meta = json.loads(f.open(encoding="utf-8").readline()).get("payload") or {}
            except (OSError, json.JSONDecodeError):
                continue
            # skip Codex's own helper threads (guardian reviews, sub-agents): they have a parent thread
            if meta.get("cwd") == cwd and meta.get("id") and not meta.get("parent_thread_id") \
                    and meta.get("thread_source", "user") == "user":
                title = names.get(meta["id"]) or _first_user_text(f)
                out.append({"id": meta["id"], "title": title, "updated": f.stat().st_mtime})
                if len(out) >= limit:
                    break
        return out

    def build_cmd(self, spec: dict, interactive: bool = False, settings: str | None = None) -> list[str]:
        sandbox = "read-only" if spec.get("permission") == "read" else "workspace-write"
        opts = ["-m", spec["model"],
                "-c", f'model_reasoning_effort="{spec["effort"]}"',
                "-c", f'sandbox_mode="{sandbox}"',
                "-c", 'approval_policy="never"']  # as in exec mode: nobody may be at the terminal to answer
        key = spec.get("key", "")
        if key == "secretary" or key.startswith("lab:"):
            # Codex starts this single-purpose stdio server. Shell commands stay in the
            # original sandbox. No token in argv, model context or global Codex config.
            args = ["-I", str(Path(principal_mcp.__file__).resolve()), str(CORE_INFO.resolve()),
                    key, principal_mcp.access(key, spec.get("permission"))]
            opts += ["-c", f'mcp_servers.{principal_mcp.SERVER}={{command="/usr/bin/python3",'
                     f'args={json.dumps(args, ensure_ascii=False)},tool_timeout_sec=75}}']
        if interactive:
            cmd = [self.exe, *(["resume", spec["session_id"]] if spec.get("started") else []),
                   "--dangerously-bypass-hook-trust", *opts]
            for event, timeout in HOOKS.items():
                cmd += ["-c", f"hooks.{event}=[{{hooks=[{{type=\"command\",command={json.dumps(REPORT)},timeout={timeout}}}]}}]"]
            return cmd
        opts = ["--json", "--skip-git-repo-check", *opts]
        if spec.get("started"):
            return [self.exe, "exec", "resume", spec["session_id"], *opts, "-"]
        return [self.exe, "exec", *opts, "-"]

    async def run_turn(self, spec, prompt, on_event, on_proc) -> TurnResult:
        env = clean_env({"LAB_SESSION_KEY": spec["key"], "LAB_CALL_CHAIN": ",".join(spec.get("call_chain", ())),
                         "PATH": f"{BIN_DIR}:{clean_env().get('PATH', '')}"})
        proc = await spawn(self.build_cmd(spec), spec["cwd"], env, stdin_text=prompt)
        on_proc(proc)
        thread, messages, error, done, actions = None, [], None, False, {}
        async for raw in proc.stdout:
            try:
                ev = json.loads(raw)
            except json.JSONDecodeError:
                continue
            on_event(ev)
            record_event(ev, messages, actions)
            t = ev.get("type")
            if t == "thread.started":
                thread = ev.get("thread_id")
            elif t == "turn.completed":
                done = True
            elif t in ("turn.failed", "error"):
                error = (ev.get("error") or {}).get("message") or ev.get("message") or "Codex 出错"
        stderr = (await proc.stderr.read()).decode(errors="replace")[-2000:]
        await proc.wait()
        record = {"texts": messages, "actions": list(actions.values()), "progressed": bool(messages or actions)}
        if done and messages:
            return TurnResult(True, messages[-1], thread, extra=record)  # earlier agent messages are progress notes
        return TurnResult(False, "", thread, error=_short(error) or stderr.strip() or f"codex 退出码 {proc.returncode}",
                          extra=record)


def _first_user_text(path: Path) -> str:
    """Exec-mode threads have no name; use the first real prompt (skipping injected <context> blocks)."""
    try:
        with path.open(encoding="utf-8") as f:
            for i, line in enumerate(f):
                if i > 60:
                    break
                p = json.loads(line).get("payload") or {}
                if p.get("type") == "message" and p.get("role") == "user":
                    for c in p.get("content") or []:
                        text = (c.get("text") or "").strip()
                        if c.get("type") in ("input_text", "text") and text and not text.startswith("<") \
                                and (title := session_title(text)):
                            return title
    except (OSError, json.JSONDecodeError):
        pass
    return "（无标题）"


def _short(err: str | None) -> str | None:
    """Codex wraps API errors as JSON strings; surface the human message."""
    if not err:
        return None
    try:
        return json.loads(err).get("error", {}).get("message") or err
    except (json.JSONDecodeError, AttributeError):
        return err
