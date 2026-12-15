"""Read a session's full history from the CLI's own files, so adopted sessions show what came before.

Claude Code: ~/.claude/projects/<folder>/<id>.jsonl      Codex: ~/.codex/sessions/**/rollout-*-<id>.jsonl
Kimi: ~/.kimi-code/sessions/*/<id>/agents/main/wire.jsonl  Gemini (agy): ~/.gemini/antigravity-cli/brain/<id>/…/transcript_full.jsonl

Rows use the APP's message shape: {role: user|assistant|thinking|tool|system, text, via, label, ts};
tool rows also carry detail: {input, output, ok} so the APP can unfold them like a terminal session. Prompts that
Principal wrote carry its own tags ("[Telegram · 10-11 16:16]", "[来自 …]", the role briefing); those are
turned back into sources. Files can be tens of MB, so each is parsed once and then only from where it grew.
"""

import json
import os
import re
import time
from datetime import datetime
from pathlib import Path

TAG = re.compile(r"^\[(?P<tag>[^\]\n]+?) · (?P<when>\d\d-\d\d \d\d:\d\d)\]$")
SYSTEM_REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)
PASTED = re.compile(r'<pasted_content id="(\w+)">\n?(.*?)\n?</pasted_content id="\1">', re.S)  # you pasted it in a terminal

_cache: dict[str, dict] = {}  # path -> {"offset", "rows", "tools": {call id -> tool row}}

IN_MAX, OUT_MAX = 4000, 8000


def _clip(text: str, n: int) -> str:
    return text if len(text) <= n else text[:n] + f"\n…（还有 {len(text) - n} 字）"


def _attach(state: dict, call_id: str, output, ok: bool = True):
    """Put a tool's output on the tool row that started it (outputs arrive on a later line)."""
    row = state["tools"].pop(call_id, None)
    if row is None:
        return
    if isinstance(output, list):
        output = "\n".join(x.get("text", "[图片]" if x.get("type") == "image" else "") for x in output if isinstance(x, dict))
    row["detail"]["output"] = _clip(str(output or ""), OUT_MAX)
    row["detail"]["ok"] = ok


def _ts(v) -> float:
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def split_prompt(text: str, ts: float) -> list[dict]:
    """One prompt Principal sent (possibly several queued messages) -> user rows with their real source."""
    rows = []
    if "[/岗位说明]" in text:
        text = text.split("[/岗位说明]", 1)[1]
    text = text.strip()
    if text.startswith("[系统通知]"):
        block, _, text = text.partition("\n\n")
        rows.append({"role": "system", "text": "系统通知：" + "；".join(l[2:] for l in block.splitlines()[1:] if l.startswith("- ")),
                     "ts": ts})
    current, body = None, []

    def flush():
        if current is None and not "\n".join(body).strip():
            return
        tag = current or ""
        msg = "\n".join(body).strip()
        if not msg:
            return
        if tag in ("Telegram", "飞书"):
            via, label = ("telegram" if tag == "Telegram" else "feishu"), None
        elif tag in ("APP",):
            via, label = "app", None
        elif tag.startswith("用户直接指示"):
            via, label = "app", tag
        elif tag:
            via, label = "lab", tag
        else:
            via, label = "terminal", "终端"  # typed directly in the CLI before Principal took over
        rows.append({"role": "user", "text": msg, "via": via, "label": label, "ts": ts})

    for line in text.splitlines():
        m = TAG.match(line.strip())
        if m:
            flush()
            current, body = m.group("tag"), []
        else:
            body.append(line)
    flush()
    return rows


# ---------------------------------------------------------------- Claude Code

def _claude_input(block: dict) -> str:
    name, i = block.get("name", ""), block.get("input") or {}
    if name == "Bash":
        return i.get("command", "")
    if name == "Read":
        return i.get("file_path", "") + (f"  (从第 {i['offset']} 行)" if i.get("offset") else "")
    if name == "Edit":
        return f"{i.get('file_path', '')}\n--- 原文\n{i.get('old_string', '')}\n+++ 改为\n{i.get('new_string', '')}"
    if name == "Write":
        return f"{i.get('file_path', '')}\n{i.get('content', '')}"
    if name in ("Grep", "Glob"):
        return f"{i.get('pattern', '')}  {i.get('path', '')}".strip()
    return json.dumps(i, ensure_ascii=False, indent=1)


def _claude_tool(block: dict) -> str:
    name, i = block.get("name", ""), block.get("input") or {}
    base = lambda p: Path(p).name if p else ""
    if name == "Bash":
        return f"运行：{i.get('description') or i.get('command', '')}"
    if name == "Read":
        return f"读取：{base(i.get('file_path'))}"
    if name in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        return f"修改：{base(i.get('file_path') or i.get('notebook_path'))}"
    if name in ("Grep", "Glob"):
        return f"搜索：{i.get('pattern', '')}"
    if name == "WebSearch":
        return f"搜索网页：{i.get('query', '')}"
    if name == "WebFetch":
        return f"打开网页：{i.get('url', '')}"
    if name in ("Task", "Agent"):
        return f"派子任务：{i.get('description', '')}"
    return f"使用 {name}"


def _typed_mid_turn(d: dict) -> list[dict]:
    """A message typed in while a turn runs (an interjection from Principal, or you in the terminal). Claude Code
    hands it to the model at its next step and writes it down as an attachment, not as a user line: `mid` says so.
    Other things come the same way (a background task reporting, another session writing in): not yours, not shown."""
    a = d.get("attachment") or {}
    origin = a.get("origin")
    if a.get("type") != "queued_command" or a.get("commandMode", "prompt") != "prompt" \
            or (origin.get("kind") if isinstance(origin, dict) else origin or "human") != "human":
        return []
    p = a.get("prompt")
    text = p if isinstance(p, str) else "\n".join(
        x.get("text", "") for x in p or [] if isinstance(x, dict) and x.get("type") == "text")
    text = PASTED.sub(lambda m: m.group(2), SYSTEM_REMINDER.sub("", text)).strip()
    if not text or text.startswith("<"):
        return []
    rows = split_prompt(text, _ts(d.get("timestamp") or a.get("timestamp")))
    return [{**r, "mid": True} if r["role"] == "user" else r for r in rows]


def _claude_rows(line: str, state: dict) -> list[dict]:
    d = json.loads(line)
    t = d.get("type")
    if t == "attachment" and not d.get("isSidechain"):
        return _typed_mid_turn(d)
    if t not in ("user", "assistant") or d.get("isSidechain"):
        return []
    ts = _ts(d.get("timestamp"))
    content = (d.get("message") or {}).get("content")
    if t == "user" and isinstance(content, list):
        for x in content:
            if x.get("type") == "tool_result":
                _attach(state, x.get("tool_use_id"), x.get("content"), not x.get("is_error"))
    if t == "user":
        if d.get("isCompactSummary"):
            return [{"role": "system", "text": "（之前的对话在这里被压缩过，之后从摘要继续）", "ts": ts}]
        if d.get("isMeta"):
            return []
        text = content if isinstance(content, str) else "\n".join(
            x.get("text", "") for x in content or [] if x.get("type") == "text")
        text = PASTED.sub(lambda m: m.group(2), SYSTEM_REMINDER.sub("", text)).strip()
        if not text:
            return []
        if text.startswith("[Request interrupted"):
            return [{"role": "system", "text": "（这一轮被中断了）", "ts": ts}]
        if text.startswith("<"):  # slash-command wrappers, local command output
            m = re.search(r"<command-name>(.*?)</command-name>", text)
            return [{"role": "system", "text": f"终端命令 {m.group(1)}", "ts": ts}] if m else []
        return split_prompt(text, ts)
    rows = []
    for block in content or []:
        if block.get("type") == "text" and block.get("text", "").strip():
            rows.append({"role": "assistant", "text": block["text"], "ts": ts})
        elif block.get("type") == "thinking" and block.get("thinking", "").strip():
            rows.append({"role": "thinking", "text": block["thinking"], "ts": ts})
        elif block.get("type") == "tool_use":
            row = {"role": "tool", "text": _claude_tool(block), "ts": ts,
                   "detail": {"input": _clip(_claude_input(block), IN_MAX)}}
            state["tools"][block.get("id")] = row
            rows.append(row)
    return rows


# ---------------------------------------------------------------- Codex

_CODEX_CMD = re.compile(r'''\b(?:cmd|command)["']?\s*:\s*(?:"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)'|`((?:[^`\\]|\\.)*)`)''', re.S)
_CODEX_PATCHED = re.compile(r"\*\*\* (?:Update|Add|Delete) File: ([^\\\n\"'`]+)")
_CODEX_CALLS = re.compile(r"\btools\.(\w+)")


def _codex_tool(name: str, src: str) -> tuple[str, str]:
    """How a Codex tool call reads in the conversation, and what to keep as its input.

    Codex's `exec` is a script that calls the real tools (tools.exec_command, tools.apply_patch, ...): the step is
    named after what the script does, in the words used for every vendor, never after `exec` itself."""
    if src.lstrip().startswith("{"):  # a plain function call: its arguments are JSON, the command a string or an argv
        try:
            cmd = (json.loads(src) or {}).get("command")
        except (ValueError, AttributeError):
            cmd = None
        if isinstance(cmd, list) and cmd:
            cmd = cmd[-1] if len(cmd) == 3 and cmd[1] in ("-lc", "-c") else " ".join(map(str, cmd))
        if isinstance(cmd, str) and cmd.strip():
            return f"运行：{cmd[:200]}", cmd
    calls = _CODEX_CALLS.findall(src)
    files = [Path(f.strip()).name for f in _CODEX_PATCHED.findall(src)] if name == "apply_patch" or "apply_patch" in calls else []
    if files:
        return "修改：" + files[0] + (f" 等 {len(files)} 个文件" if len(files) > 1 else ""), src
    m = _CODEX_CMD.search(src)
    if m:
        if m.group(1) is not None:  # a JS string literal in double quotes: the same escapes as JSON
            try:
                cmd = json.loads('"' + m.group(1) + '"')
            except ValueError:
                cmd = m.group(1)
        else:
            raw = m.group(2) if m.group(2) is not None else m.group(3)
            cmd = re.sub(r"\\(.)", lambda x: {"n": "\n", "t": "\t"}.get(x.group(1), x.group(1)), raw, flags=re.S)
        return f"运行：{cmd[:200]}", cmd
    if "exec_command" in calls:
        return "运行：（命令由脚本拼出）", src
    if calls:
        return f"使用 {calls[0].removeprefix('mcp__').replace('__', ' · ')}", src
    return ("运行脚本" if name == "exec" else f"使用 {name}"), src


def _codex_rows(line: str, state: dict) -> list[dict]:
    d = json.loads(line)
    ts = _ts(d.get("timestamp"))
    if d.get("type") == "compacted":
        return [{"role": "system", "text": "（之前的对话在这里被压缩过，之后从摘要继续）", "ts": ts}]
    p = d.get("payload") or {}
    if d.get("type") == "event_msg" and p.get("type") == "item_completed":
        item = p.get("item") or {}
        if item.get("type") == "McpToolCall" and item.get("server") == "principal_lab":
            from core.agents.codex import lab_step
            label, detail = lab_step(item)
            row = {"role": "tool", "text": label, "ts": ts, "detail": detail}
            # Code-mode calls are wrapped in an exec step. Replace it with the actual
            # tool event so its success flag isn't overwritten by the outer script.
            for cid, pending in reversed(state["tools"].items()):
                if f"mcp__principal_lab__{item.get('tool')}" in pending["detail"]["input"]:
                    state["tools"].pop(cid).update(row)
                    return []
            return [row]
    if d.get("type") != "response_item":
        return []
    kind = p.get("type")
    if kind == "message" and p.get("role") in ("user", "assistant"):
        text = "\n".join(c.get("text", "") for c in p.get("content") or []
                         if c.get("type") in ("input_text", "output_text", "text")).strip()
        if not text or (p["role"] == "user" and text.startswith("<")):  # injected context blocks
            return []
        return split_prompt(text, ts) if p["role"] == "user" else [{"role": "assistant", "text": text, "ts": ts}]
    if kind == "reasoning":
        text = "\n".join(x.get("text", "") for x in p.get("summary") or []).strip()
        return [{"role": "thinking", "text": text, "ts": ts}]  # often encrypted: then only the step shows
    if kind in ("custom_tool_call", "function_call", "local_shell_call"):
        src = p.get("input") or p.get("arguments") or ""
        name = p.get("name", "")
        if name == "wait":
            return []
        text, shown = _codex_tool(name, src if isinstance(src, str) else json.dumps(src, ensure_ascii=False))
        row = {"role": "tool", "text": text, "ts": ts, "detail": {"input": _clip(shown, IN_MAX)}}
        state["tools"][p.get("call_id")] = row
        return [row]
    if kind in ("custom_tool_call_output", "function_call_output"):
        _attach(state, p.get("call_id"), p.get("output"))
    return []


# ---------------------------------------------------------------- entry points

def _parse(path: Path, to_rows) -> list[dict]:
    key = str(path)
    st = path.stat()
    c = _cache.get(key)
    if c is None or st.st_size < c["offset"]:  # new file, or rewritten
        c = _cache[key] = {"offset": 0, "rows": [], "tools": {}}
    if st.st_size > c["offset"]:
        with path.open("rb") as f:
            f.seek(c["offset"])
            chunk = f.read()
        end = chunk.rfind(b"\n") + 1  # leave a half-written last line for next time
        for raw in chunk[:end].splitlines():
            try:
                c["rows"].extend(to_rows(raw.decode("utf-8", errors="replace"), c))
            except (json.JSONDecodeError, AttributeError, TypeError):
                continue
        c["offset"] += end
    return c["rows"]


def claude_file(cwd: str, session_id: str) -> Path:
    return Path.home() / ".claude/projects" / re.sub(r"[^A-Za-z0-9]", "-", cwd) / f"{session_id}.jsonl"


def codex_file(session_id: str) -> Path | None:
    hits = sorted((Path.home() / ".codex/sessions").glob(f"*/*/*/rollout-*{session_id}.jsonl"))
    return hits[-1] if hits else None


def kimi_file(session_id: str) -> Path | None:
    """Kimi's complete event log, including records no longer in the model's compacted context."""
    hits = sorted((Path.home() / ".kimi-code/sessions").glob(f"*/{session_id}/agents/main/wire.jsonl"))
    if not hits:  # Sessions created by the legacy Python CLI.
        hits = sorted((Path.home() / ".kimi/sessions").glob(f"*/{session_id}/wire.jsonl"))
    return hits[-1] if hits else None


def native_path(provider: str, cwd: str, session_id: str) -> Path | None:
    """The CLI's own file for this session, if it exists."""
    if not session_id:
        return None
    if provider in ("claude", "deepseek"):  # DeepSeek runs on Claude Code
        f = claude_file(cwd, session_id)
        return f if f.exists() else None
    if provider == "codex":
        return codex_file(session_id)
    if provider == "kimi":
        return kimi_file(session_id)
    if provider == "agy":
        from core.agents.agy import transcript_file
        f = transcript_file(session_id)
        return f if f.exists() else None
    return None


PARSERS = {"claude": "_claude_rows", "deepseek": "_claude_rows", "codex": "_codex_rows", "kimi": "_kimi_rows",
           "agy": "_agy_rows"}


def native(provider: str, cwd: str, session_id: str) -> list[dict] | None:
    """Full history from the CLI's files, or None when this session has no file yet."""
    f = native_path(provider, cwd, session_id)
    return _parse(f, globals()[PARSERS[provider]]) if f else None


# ---------------------------------------------------------------- Kimi

def _kimi_input(u) -> str:
    return (u if isinstance(u, str) else "\n".join(
        x.get("text", "") for x in u or [] if isinstance(x, dict) and x.get("type") == "text")).strip()


def _kimi_rows(line: str, state: dict) -> list[dict]:
    """wire.jsonl: one event per line, each with its time. A turn starts with what was typed or sent
    (TurnBegin; SteerInput when typed into a running turn), then its thinking, words, tool calls and results.
    A slash command typed in the terminal (/afk, /compact) shows with its answer, like Principal's own."""
    d = json.loads(line)
    from core.agents.kimi import tool_summary, wire_message
    m = wire_message(d)
    kind, p = m.get("type"), m.get("payload") or {}
    ts = float(d.get("timestamp") or (d.get("time") or 0) / 1000)
    if kind in ("TurnBegin", "SteerInput"):
        text = _kimi_input(p.get("user_input"))
        state["kimi_cmd"] = None
        if kind == "TurnBegin" and re.match(r"/[a-z][\w-]*(\s|$)", text):
            row = {"role": "command", "command": text, "text": "", "ts": ts}
            state["kimi_cmd"] = row
            return [row]
        return split_prompt(text, ts) if text else []
    if kind == "ContentPart":
        if state.get("kimi_cmd") is not None and p.get("type") == "text":  # the answer to a slash command
            state["kimi_cmd"]["text"] = (state["kimi_cmd"]["text"] + "\n" + p.get("text", "")).strip()
            return []
        if p.get("type") == "think" and p.get("think", "").strip():
            return [{"role": "thinking", "text": p["think"], "ts": ts}]
        if p.get("type") == "text" and p.get("text", "").strip():
            return [{"role": "assistant", "text": p["text"], "ts": ts}]
        return []
    if kind == "ToolCall":
        fn = p.get("function") or {}
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except json.JSONDecodeError:
            args = {}
        text, shown = tool_summary(fn.get("name", ""), args)
        row = {"role": "tool", "text": text, "ts": ts, "detail": {"input": _clip(shown, IN_MAX)}}
        state["tools"][p.get("id")] = row
        return [row]
    if kind == "ToolResult":
        rv = p.get("return_value") or {}
        _attach(state, p.get("tool_call_id"), rv.get("output"), not rv.get("is_error"))
    elif kind == "CompactionEnd":
        return [{"role": "system", "text": "Kimi 压缩了对话记录（之前的内容它只记得摘要）", "ts": ts}]
    return []


# ---------------------------------------------------------------- Gemini (agy)

def _agy_rows(line: str, state: dict) -> list[dict]:
    """transcript_full.jsonl: one step per line. A message (USER_INPUT), the model's answer with its thinking and
    tool calls (PLANNER_RESPONSE), then each call's result as a step of its own (GENERIC) numbered after the call."""
    from core.agents.agy import request_text, result_index, step_output, tool_summary
    d = json.loads(line)
    kind, ts = d.get("type"), _ts(d.get("created_at"))
    if kind == "USER_INPUT":
        text = request_text(d.get("content") or "")
        return split_prompt(text, ts) if text else []
    if kind == "PLANNER_RESPONSE":
        rows = []
        if (d.get("thinking") or "").strip():
            rows.append({"role": "thinking", "text": d["thinking"].strip(), "ts": ts})
        if (d.get("content") or "").strip():
            rows.append({"role": "assistant", "text": d["content"].strip(), "ts": ts})
        for k, call in enumerate(d.get("tool_calls") or []):
            text, shown = tool_summary(call.get("name", ""), call.get("args") or {})
            row = {"role": "tool", "text": text, "ts": ts, "detail": {"input": _clip(shown, IN_MAX)}}
            state["tools"][result_index(d, k)] = row
            rows.append(row)
        return rows
    if kind == "GENERIC":
        _attach(state, d.get("step_index"), step_output(d), d.get("status") not in ("ERROR", "INVALID"))
    elif kind == "CHECKPOINT":
        return [{"role": "system", "text": "Gemini 压缩了对话记录（之前的内容它只记得摘要）", "ts": ts}]
    return []


# ---------------------------------------------------------------- is someone using this session elsewhere?

def _tail(path: Path, nbytes: int = 400_000) -> list[str]:
    with path.open("rb") as f:
        f.seek(max(0, path.stat().st_size - nbytes))
        return f.read().decode("utf-8", errors="replace").splitlines()[1:]  # first line may be cut


def busy_elsewhere(provider: str, path: Path) -> bool:
    """Is a turn in progress in this session file (typically you, in a terminal)? A long tool run counts as
    busy; an interrupted turn (your message last, nothing for 3 minutes) does not."""
    idle_for = time.time() - path.stat().st_mtime
    if provider in ("claude", "deepseek"):
        for line in reversed(_tail(path)):
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            if d.get("type") not in ("user", "assistant") or d.get("isSidechain") or d.get("isMeta"):
                continue
            if d["type"] == "assistant":
                return (d.get("message") or {}).get("stop_reason") not in ("end_turn", "stop_sequence", "max_tokens")
            content = (d.get("message") or {}).get("content")
            text = content if isinstance(content, str) else ""
            return idle_for < 180 and not text.startswith("[Request interrupted")
        return False
    if provider == "codex":
        for line in reversed(_tail(path)):
            p = (json.loads(line) if line.strip().startswith("{") else {}).get("payload") or {}
            if p.get("type") in ("task_complete", "turn_aborted"):
                return False
            if p.get("type") == "task_started":
                return idle_for < 7200
        return False
    if provider == "kimi":
        from core.agents.kimi import session_holder, wire_message
        for line in reversed(_tail(path)):
            d = json.loads(line) if line.strip().startswith("{") else {}
            kind = wire_message(d).get("type")
            if kind == "TurnEnd":
                return False
            if kind == "TurnBegin":
                if path.parent.name == "main":  # Kimi Code: a process killed mid-turn never ends it, so ask the lock
                    return session_holder(path.parents[2].name) is not None
                return idle_for < 7200
        return False
    if provider == "agy":  # an answer without a tool call ends a turn
        for line in reversed(_tail(path)):
            d = json.loads(line) if line.strip().startswith("{") else {}
            kind = d.get("type")
            if kind == "PLANNER_RESPONSE":
                return bool(d.get("tool_calls")) and idle_for < 7200
            if kind in ("GENERIC", "USER_INPUT", "SYSTEM_MESSAGE"):
                return idle_for < (7200 if kind == "GENERIC" else 180)
        return False
    return False


def driven_by(session_id: str) -> str | None:
    """The role whose always-on terminal started the process now running this session from outside Principal (a PI
    calling `codex exec resume <id>` itself, say). Such a process inherits LAB_SESSION_KEY however it was detached;
    None when the process is not found or carries no role (you, in a terminal of your own)."""
    me, sid = os.getpid(), session_id.encode()
    for d in Path("/proc").iterdir():
        if not d.name.isdigit() or int(d.name) == me:
            continue
        try:
            if sid not in (d / "cmdline").read_bytes():
                continue
            env = (d / "environ").read_bytes()
        except OSError:
            continue
        for kv in env.split(b"\0"):
            if kv.startswith(b"LAB_SESSION_KEY="):
                return kv.split(b"=", 1)[1].decode(errors="replace") or None
    return None
