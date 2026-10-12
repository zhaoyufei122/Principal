"""Kimi CLI adapter (Kimi Code subscription; once the weekly quota is used up it draws on the Kimi wallet).

`kimi --print --output-format stream-json -p=<prompt>`, `-r <id>` from the second turn on (Kimi names the session
at the end of the first run). Print mode approves every tool call by itself, so dangerous shell commands are held
by a PreToolUse hook (core/hooks/guard.py) in a generated config: the user's ~/.kimi/config.toml plus that hook,
written as JSON to data/, so the user's own file is never touched.
"""

import json
import re
import shutil
import tomllib
from pathlib import Path

from core.agents.base import Adapter, TurnResult, clean_env, spawn
from core.config import BIN_DIR, DATA, ROOT

USER_CONFIG = Path.home() / ".kimi/config.toml"
GEN_CONFIG = DATA / "kimi_config.json"
HOOK_WAIT = 540  # Kimi gives a hook 600 s at most and then lets the call run; answer well before that


def models() -> list[dict]:
    try:
        cfg = tomllib.loads(USER_CONFIG.read_text())
    except (OSError, tomllib.TOMLDecodeError):
        return []
    return [{"id": mid, "name": m.get("display_name") or mid, "efforts": ["low", "high"]}
            for mid, m in (cfg.get("models") or {}).items()]


def write_config() -> str:
    """The user's Kimi config with Principal's guard hook added (rewritten each turn to pick up their edits)."""
    cfg = tomllib.loads(USER_CONFIG.read_text())
    guard = ROOT / "core/hooks/guard.py"
    cfg["hooks"] = [h for h in cfg.get("hooks") or [] if "Lab_Supervisor" not in h.get("command", "")] + [
        {"event": "PreToolUse", "matcher": "^Shell$", "timeout": 600,
         "command": f"/usr/bin/python3 {guard} --max-wait {HOOK_WAIT}"}]
    GEN_CONFIG.parent.mkdir(parents=True, exist_ok=True)
    GEN_CONFIG.write_text(json.dumps(cfg, ensure_ascii=False))
    GEN_CONFIG.chmod(0o600)  # holds the user's Kimi credentials reference
    return str(GEN_CONFIG)


def _texts(msg: dict, kind: str) -> list[str]:
    """Kimi sends content either as a plain string (text only) or as a list of typed parts."""
    content = msg.get("content")
    if isinstance(content, str):
        return [content] if kind == "text" else []
    return [c.get(kind, "") for c in content or [] if isinstance(c, dict) and c.get("type") == kind]


def tool_summary(name: str, args: dict) -> tuple[str, str]:
    if name == "Shell":
        cmd = args.get("command", "")
        return f"运行：{cmd[:200]}", cmd
    path = args.get("path") or args.get("file_path") or ""
    if name in ("ReadFile", "ReadMediaFile"):
        return f"读取：{Path(path).name}", path
    if name in ("WriteFile", "StrReplaceFile"):
        return f"修改：{Path(path).name}", path
    if name in ("Glob", "Grep"):
        return f"搜索：{args.get('pattern', '')}", json.dumps(args, ensure_ascii=False, indent=1)
    if name in ("SearchWeb", "FetchURL"):
        return f"搜索网页：{args.get('query') or args.get('url') or ''}", json.dumps(args, ensure_ascii=False, indent=1)
    return f"使用 {name}", json.dumps(args, ensure_ascii=False, indent=1)


class KimiAdapter(Adapter):
    provider = "kimi"

    def __init__(self):
        self.exe = shutil.which("kimi") or str(Path.home() / ".local/bin/kimi")

    def build_cmd(self, spec: dict, prompt: str) -> list[str]:
        cmd = [self.exe, "--print", "--output-format", "stream-json", "-m", spec["model"],
               "--thinking" if spec.get("effort") != "low" else "--no-thinking",
               "-w", spec["cwd"], "--config-file", write_config()]
        if spec.get("permission") == "read":
            cmd.append("--plan")
        if spec.get("started"):
            cmd += ["-r", spec["session_id"]]
        return cmd + [f"--prompt={prompt}"]

    async def run_turn(self, spec, prompt, on_event, on_proc) -> TurnResult:
        env = clean_env({"LAB_SESSION_KEY": spec["key"], "LAB_CALL_CHAIN": ",".join(spec.get("call_chain", ())),
                         "PATH": f"{BIN_DIR}:{clean_env().get('PATH', '')}"})
        proc = await spawn(self.build_cmd(spec, prompt), spec["cwd"], env)
        on_proc(proc)
        texts, steps, last_text = [], {}, ""
        async for raw in proc.stdout:
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue
            on_event(msg)
            if msg.get("role") == "assistant":
                said = "".join(_texts(msg, "text")).strip()
                if said:
                    texts.append(said)
                    last_text = said
                for tc in msg.get("tool_calls") or []:
                    fn = tc.get("function") or {}
                    try:
                        args = json.loads(fn.get("arguments") or "{}")
                    except json.JSONDecodeError:
                        args = {}
                    text, shown = tool_summary(fn.get("name", ""), args)
                    steps[tc.get("id")] = {"role": "tool", "text": text, "detail": {"input": shown}}
            elif msg.get("role") == "tool" and msg.get("tool_call_id") in steps:
                out = "\n".join(_texts(msg, "text"))
                step = steps[msg["tool_call_id"]]
                step["detail"]["output"] = re.sub(r"^<system>.*?</system>\n?", "", out)[:8000]
                step["detail"]["ok"] = "<system>ERROR" not in out and "Blocked by" not in out
        stderr = (await proc.stderr.read()).decode(errors="replace")
        await proc.wait()
        m = re.search(r"kimi -r ([0-9a-f-]{36})", stderr)
        session = m.group(1) if m else spec["session_id"]
        ordered = list(steps.values())
        extra = {"steps": ordered, "texts": texts, "progressed": bool(texts or steps),
                 "actions": [{"text": s["text"], "ok": s["detail"].get("ok")} for s in ordered
                             if s["text"].startswith(("运行：", "修改："))]}
        if proc.returncode == 0 and last_text:
            return TurnResult(True, last_text, session, extra=extra)
        err = stderr.strip()[-1500:] or f"kimi 退出码 {proc.returncode}"
        return TurnResult(False, "", session, error=err, extra=extra)
