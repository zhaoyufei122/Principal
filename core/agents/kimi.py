"""Kimi Code CLI adapter.

Non-interactive turns use `kimi -p <prompt> --output-format stream-json`; later turns resume with `-S <id>`.
Principal adds its guard and reporter hooks in a separate generated Kimi home, leaving the user's config untouched;
login, sessions and session locks are the user's own (symlinked), so a session open in your terminal shows as held.

A role's terminal (core/console.py) runs `kimi --auto -S <id>` (Never Ask: nobody sits at it to answer a question;
the guard hook still holds dangerous shell commands). Plan mode is never used: in Kimi Code every plan waits for a
person to approve it, so a role in Plan mode stops for good. A read-only role (reviewer) is kept from writing files by
a hook instead (PRINCIPAL_READ_ONLY in its environment).
"""

import json
import os
import re
import shutil
import tomllib
from pathlib import Path

from core import sandbox
from core.agents.base import Adapter, TurnResult, clean_env, spawn
from core.config import BIN_DIR, DATA, ROOT

USER_HOME = Path.home() / ".kimi-code"
USER_CONFIG = USER_HOME / "config.toml"
GEN_HOME = DATA / "kimi_code"         # one-off runs (kimi -p)
CONSOLE_HOME = DATA / "kimi_console"  # role terminals
SHARED = ("credentials", "sessions", "session_index.jsonl", "locks", "workspaces.json", "workspace-trust",
          "migration-report.json", "device_id", "region", "mcp.json", "skills", "plugins", "AGENTS.md")
HOOK_WAIT = 540  # Kimi gives a hook 600 s at most and then lets the call run; answer well before that
REPORT = f"/usr/bin/python3 {ROOT / 'core/hooks/console_hook.py'}"
READ_ONLY = '[ -z "$PRINCIPAL_READ_ONLY" ] || { echo "你是只读岗位：不改文件，把意见写在回复里。" >&2; exit 2; }'


def models() -> list[dict]:
    try:
        cfg = tomllib.loads(USER_CONFIG.read_text())
    except (OSError, tomllib.TOMLDecodeError):
        return []
    return [{"id": mid, "name": m.get("display_name") or mid,
             "efforts": [e for e in m.get("support_efforts") or ["low", "high"] if e in ("low", "high", "max")]}
            for mid, m in (cfg.get("models") or {}).items()]


def write_config(console: bool = False) -> str:
    """A separate Kimi home with Principal's hooks, sharing the user's login, sessions and session locks."""
    home = CONSOLE_HOME if console else GEN_HOME
    home.mkdir(parents=True, exist_ok=True)
    (home / ".skip-migration-from-kimi-cli").touch()
    for name in SHARED:
        src, dst = USER_HOME / name, home / name
        if name == "locks" and dst.is_dir() and not dst.is_symlink():  # an earlier home kept locks of its own
            shutil.rmtree(dst, ignore_errors=True)
        if src.exists() and not dst.exists():
            dst.symlink_to(src, target_is_directory=src.is_dir())
    tui = home / "tui.toml"
    if tui.is_symlink():
        tui.unlink()
    try:
        tui_config = (USER_HOME / "tui.toml").read_text()
    except OSError:
        tui_config = ""
    tui_config, n = re.subn(r"(?m)^cache_expiry_hint\s*=.*$", "cache_expiry_hint = false", tui_config, count=1)
    if not n:
        tui_config = "cache_expiry_hint = false\n" + tui_config
    tui.write_text(tui_config)
    guard = ROOT / "core/hooks/guard.py"
    hooks = [{"event": "PreToolUse", "matcher": "^Bash$", "timeout": 600,
              "command": f"/usr/bin/python3 {guard} --max-wait {HOOK_WAIT}"},
             {"event": "PreToolUse", "matcher": "^(Write|Edit)$", "timeout": 10, "command": READ_ONLY}]
    if console:
        hooks += [{"event": e, "command": REPORT, "timeout": 10}
                  for e in ("SessionStart", "UserPromptSubmit", "PreToolUse", "Stop", "StopFailure", "Interrupt")]
    extra = "\n".join(f'[[hooks]]\nevent = "{h["event"]}"\nmatcher = "{h.get("matcher", "")}"\n'
                      f'command = {json.dumps(h["command"], ensure_ascii=False)}\ntimeout = {h["timeout"]}'
                      for h in hooks)
    config = USER_CONFIG.read_text().rstrip()
    config, n = re.subn(r"(?m)^default_plan_mode\s*=.*$", "default_plan_mode = false", config, count=1)
    if not n:
        config = "default_plan_mode = false\n" + config
    out = home / "config.toml"
    out.write_text(config + "\n\n" + extra + "\n")
    out.chmod(0o600)
    return str(home)


def run_env(spec: dict, home: Path) -> dict:
    """What a Kimi process of this role needs on top of the usual: its home, effort, and read-only flag."""
    env = {"KIMI_CODE_HOME": str(home), "KIMI_MODEL_THINKING_EFFORT": spec.get("effort") or "high"}
    if spec.get("permission") == "read":
        env["PRINCIPAL_READ_ONLY"] = "1"
    return env


def upgrade(spec: dict) -> bool:
    """A role still on a legacy kimi-cli session carries on in it once `kimi migrate` has brought it over (Kimi Code
    names it ses_<old id>; the legacy id stays an alias). True when it changed."""
    sid = spec.get("session_id") or ""
    if spec.get("provider") != "kimi" or not re.fullmatch(r"[0-9a-f-]{36}", sid) \
            or not any((USER_HOME / "sessions").glob(f"*/ses_{sid}/state.json")):
        return False
    spec.setdefault("session_aliases", {})[f"ses_{sid}"] = sid
    spec["session_id"] = f"ses_{sid}"
    return True


def session_holder(session_id: str) -> int | None:
    """pid of the Kimi process that has this session open (Kimi locks a session while it runs), if any."""
    try:
        lock = json.loads((USER_HOME / "locks/sessions" / f"{session_id}.lock").read_text())
        pid = int(lock["pid"])
        os.kill(pid, 0)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return pid


def wire_message(d: dict) -> dict:
    """Normalize both legacy and Kimi Code 2.x wire records for history and terminals."""
    if (m := d.get("message") or {}).get("type"):
        return m
    kind = d.get("type")
    if kind in ("turn.prompt", "turn.steer"):
        return {"type": "TurnBegin" if kind == "turn.prompt" else "SteerInput",
                "payload": {"user_input": d.get("input")}}
    if kind == "turn.ended":
        return {"type": "TurnEnd", "payload": d}
    if kind != "context.append_loop_event":
        return {}
    ev = d.get("event") or {}
    kind = ev.get("type")
    if kind == "content.part":
        return {"type": "ContentPart", "payload": ev.get("part") or {}}
    if kind == "tool.call":
        return {"type": "ToolCall", "payload": {"id": ev.get("toolCallId"), "function": {
            "name": ev.get("name"), "arguments": json.dumps(ev.get("args") or {}, ensure_ascii=False)}}}
    if kind == "tool.result":
        return {"type": "ToolResult", "payload": {"tool_call_id": ev.get("toolCallId"),
                                                   "return_value": ev.get("result") or {}}}
    return {}


def wire_event(m: dict) -> dict | None:
    """A step in a terminal's wire.jsonl, in the shape `kimi -p --output-format stream-json` gives it."""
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
                m = wire_message(json.loads(line))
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
    if name in ("Bash", "Shell"):
        cmd = args.get("command", "")
        return f"运行：{cmd[:200]}", cmd
    path = args.get("path") or args.get("file_path") or ""
    if name in ("Read", "ReadFile", "ReadMediaFile"):
        return f"读取：{Path(path).name}", path
    if name in ("Write", "Edit", "WriteFile", "StrReplaceFile"):
        return f"修改：{Path(path).name}", path
    if name in ("Glob", "Grep"):
        return f"搜索：{args.get('pattern', '')}", json.dumps(args, ensure_ascii=False, indent=1)
    if name in ("WebSearch", "SearchWeb", "FetchURL"):
        return f"搜索网页：{args.get('query') or args.get('url') or ''}", json.dumps(args, ensure_ascii=False, indent=1)
    return f"使用 {name}", json.dumps(args, ensure_ascii=False, indent=1)


class KimiAdapter(Adapter):
    provider = "kimi"

    def __init__(self):
        self.exe = shutil.which("kimi") or str(Path.home() / ".kimi-code/bin/kimi")

    def list_sessions(self, cwd: str, limit: int = 30) -> list[dict]:
        out = []
        for wire in (USER_HOME / "sessions").glob("*/*/agents/main/wire.jsonl"):
            d = wire.parents[2]
            try:
                state = json.loads((d / "state.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                state = {}
            if state.get("archived") or state.get("cwd") != cwd:
                continue
            title = (state.get("title") or state.get("custom_title") or "").strip() or _first_input(wire) or d.name
            out.append({"id": d.name, "title": title, "updated": wire.stat().st_mtime})
        return sorted(out, key=lambda c: c["updated"], reverse=True)[:limit]

    def build_cmd(self, spec: dict, prompt: str = "", interactive: bool = False, settings: str | None = None) -> list[str]:
        write_config(console=interactive)
        cmd = [self.exe, "-m", spec["model"]]
        if interactive:  # also takes a resumed session out of the mode it was saved in (-p runs in auto by itself)
            cmd.append("--auto")
        session_id = spec.get("session_id") or ""
        resumable = session_id and any((USER_HOME / "sessions").glob(f"*/{session_id}/state.json"))
        if spec.get("started") and resumable:
            cmd += ["-S", session_id]
        return cmd if interactive else cmd + ["--output-format", "stream-json", f"--prompt={prompt}"]

    def extra_env(self, spec: dict) -> dict:
        return run_env(spec, CONSOLE_HOME)

    async def run_turn(self, spec, prompt, on_event, on_proc) -> TurnResult:
        env = clean_env({"LAB_SESSION_KEY": spec["key"], "LAB_CALL_CHAIN": ",".join(spec.get("call_chain", ())),
                         "PATH": f"{BIN_DIR}:{clean_env().get('PATH', '')}", **run_env(spec, GEN_HOME)})
        proc = await spawn(sandbox.wrap(self.build_cmd(spec, prompt), spec), spec["cwd"], env)
        on_proc(proc)
        texts, steps, last_text = [], {}, ""
        session = spec["session_id"]
        async for raw in proc.stdout:
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue
            on_event(msg)
            if msg.get("type") == "session.resume_hint" and msg.get("session_id"):
                session = msg["session_id"]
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
        m = re.search(r"kimi -r (session_[0-9a-f-]{36}|[0-9a-f-]{36})", stderr)
        session = m.group(1) if m else session
        ordered = list(steps.values())
        extra = {"steps": ordered, "texts": texts, "progressed": bool(texts or steps),
                 "actions": [{"text": s["text"], "ok": s["detail"].get("ok")} for s in ordered
                             if s["text"].startswith(("运行：", "修改："))]}
        if proc.returncode == 0 and last_text:
            return TurnResult(True, last_text, session, extra=extra)
        err = stderr.strip()[-1500:] or f"kimi 退出码 {proc.returncode}"
        return TurnResult(False, "", session, error=err, extra=extra)
