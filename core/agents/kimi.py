"""Kimi CLI adapter (Kimi Code subscription; once the weekly quota is used up it draws on the Kimi wallet).

`kimi --print --output-format stream-json -p=<prompt>`, `-r <id>` from the second turn on (Kimi names the session
at the end of the first run). Print mode approves every tool call by itself, so dangerous shell commands are held
by a PreToolUse hook (core/hooks/guard.py) in a generated config: the user's ~/.kimi/config.toml plus that hook,
written as JSON to data/, so the user's own file is never touched.

A role's terminal (core/console.py) runs `kimi --yolo -S <id>` with the same config plus the reporter hooks
(SessionStart, UserPromptSubmit, PreToolUse, Stop, StopFailure); its steps are read from wire.jsonl.
"""

import hashlib
import json
import re
import shutil
import tomllib
from pathlib import Path

from core.agents.base import Adapter, TurnResult, clean_env, spawn
from core.config import BIN_DIR, DATA, ROOT

USER_CONFIG = Path.home() / ".kimi/config.toml"
GEN_CONFIG = DATA / "kimi_config.json"
CONSOLE_CONFIG = DATA / "kimi_console_config.json"
HOOK_WAIT = 540  # Kimi gives a hook 600 s at most and then lets the call run; answer well before that
REPORT = f"/usr/bin/python3 {ROOT / 'core/hooks/console_hook.py'}"


def models() -> list[dict]:
    try:
        cfg = tomllib.loads(USER_CONFIG.read_text())
    except (OSError, tomllib.TOMLDecodeError):
        return []
    return [{"id": mid, "name": m.get("display_name") or mid, "efforts": ["low", "high"]}
            for mid, m in (cfg.get("models") or {}).items()]


def write_config(console: bool = False) -> str:
    """The user's Kimi config with Principal's guard hook added (rewritten each turn to pick up their edits); for a
    role's terminal (console) also the reporter of what happens inside (core/hooks/console_hook.py)."""
    cfg = tomllib.loads(USER_CONFIG.read_text())
    guard = ROOT / "core/hooks/guard.py"
    cfg["hooks"] = [h for h in cfg.get("hooks") or [] if "Lab_Supervisor" not in h.get("command", "")] + [
        {"event": "PreToolUse", "matcher": "^Shell$", "timeout": 600,
         "command": f"/usr/bin/python3 {guard} --max-wait {HOOK_WAIT}"}]
    if console:
        cfg["hooks"] += [{"event": e, "command": REPORT, "timeout": 10}
                         for e in ("SessionStart", "UserPromptSubmit", "PreToolUse", "Stop", "StopFailure")]
    out = CONSOLE_CONFIG if console else GEN_CONFIG
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(cfg, ensure_ascii=False))
    out.chmod(0o600)  # holds the user's Kimi credentials reference
    return str(out)


def wire_event(m: dict) -> dict | None:
    """A step in a terminal's wire.jsonl, in the shape `kimi --print --output-format stream-json` gives it."""
    kind, p = m.get("type"), m.get("payload") or {}
    if kind == "ContentPart" and p.get("type") in ("text", "think"):
        return {"role": "assistant", "content": [p]}
    if kind == "ToolCall":
        return {"role": "assistant", "content": [], "tool_calls": [{"id": p.get("id"), "function": p.get("function") or {}}]}
    if kind == "ToolResult":
        rv = p.get("return_value") or {}
        out = str(rv.get("output") or rv.get("message") or "")[:8000]
        return {"role": "tool", "tool_call_id": p.get("tool_call_id"),
                "content": [{"type": "text", "text": ("<system>ERROR</system>\n" if rv.get("is_error") else "") + out}]}
    return None


def record_event(ev: dict, texts: list[str], actions: dict) -> None:
    """Fold one stream-json message into the turn's record for the asker: what it said, what it ran and changed."""
    if ev.get("role") == "assistant":
        if said := "".join(_texts(ev, "text")).strip():
            texts.append(said)
        for tc in ev.get("tool_calls") or []:
            fn = tc.get("function") or {}
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            text, _ = tool_summary(fn.get("name", ""), args)
            if text.startswith(("运行：", "修改：")):
                actions[tc.get("id")] = {"text": text, "ok": None}
    elif ev.get("role") == "tool" and ev.get("tool_call_id") in actions:
        out = "\n".join(_texts(ev, "text"))
        actions[ev["tool_call_id"]]["ok"] = "<system>ERROR" not in out and "Blocked by" not in out


def _texts(msg: dict, kind: str) -> list[str]:
    """Kimi sends content either as a plain string (text only) or as a list of typed parts."""
    content = msg.get("content")
    if isinstance(content, str):
        return [content] if kind == "text" else []
    return [c.get(kind, "") for c in content or [] if isinstance(c, dict) and c.get("type") == kind]


def _first_input(wire: Path) -> str:
    """What the session was started with: its first real message (not a /command)."""
    try:
        with wire.open(encoding="utf-8") as f:
            for line in f:
                m = json.loads(line).get("message") or {}
                if m.get("type") == "TurnBegin":
                    u = (m.get("payload") or {}).get("user_input")
                    text = (u if isinstance(u, str) else " ".join(
                        x.get("text", "") for x in u or [] if isinstance(x, dict))).strip()
                    if text and not text.startswith("/"):
                        return " ".join(text.split())[:80]
    except (OSError, ValueError):
        pass
    return ""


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

    def list_sessions(self, cwd: str, limit: int = 30) -> list[dict]:
        """Kimi keeps a folder's sessions under ~/.kimi/sessions/<md5 of the folder path>/<session id>/."""
        root = Path.home() / ".kimi/sessions" / hashlib.md5(cwd.encode()).hexdigest()
        out = []
        for d in root.glob("*/"):
            wire = d / "wire.jsonl"
            if not wire.exists():
                continue
            try:
                state = json.loads((d / "state.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                state = {}
            if state.get("archived"):
                continue
            title = (state.get("custom_title") or "").strip() or _first_input(wire) or d.name
            out.append({"id": d.name, "title": title, "updated": wire.stat().st_mtime})
        return sorted(out, key=lambda c: c["updated"], reverse=True)[:limit]

    def build_cmd(self, spec: dict, prompt: str = "", interactive: bool = False, settings: str | None = None) -> list[str]:
        """One --print run, or (interactive) the Kimi of a role's terminal: --yolo approves as print mode does, and
        the guard hook still holds dangerous shell commands."""
        cmd = [self.exe, *([] if interactive else ["--print", "--output-format", "stream-json"]), "-m", spec["model"],
               "--thinking" if spec.get("effort") != "low" else "--no-thinking",
               "-w", spec["cwd"], "--config-file", write_config(console=interactive)]
        if interactive:
            cmd.append("--yolo")
        if spec.get("permission") == "read":
            cmd.append("--plan")
        if spec.get("started"):
            cmd += ["-S" if interactive else "-r", spec["session_id"]]
        return cmd if interactive else cmd + [f"--prompt={prompt}"]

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
