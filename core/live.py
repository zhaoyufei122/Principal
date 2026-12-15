"""The turn in progress, in one format.

Each CLI streams a turn its own way: Claude Code's stream-json (and the same lines read from its session file when
it runs in a terminal), Codex's --json items, Kimi's whole messages, agy's step updates. LiveTurn folds all of them
into steps shaped like history rows (core/history.py):

    {role: thinking | assistant | tool, text, ts, id, pending, detail: {input, output, ok}}

so the APP draws a running turn and a finished one with the same code and knows nothing about vendors.

feed(event) returns what changed as small operations, sent to the APP as they happen:

    {"op": "put", "i": n, "step": {...}}    step n is new (n is the length so far) or replaced
    {"op": "add", "i": n, "text": "..."}    more text for step n (streamed words or thinking)
    {"op": "arg", "i": n, "text": "..."}    more of tool n's input (streamed)

It also keeps one line saying what the role is doing right now (activity) and what kind of work that is (phase:
thinking, searching, delegating, working), both from the turn's own events, never from a clock.
"""

import json
import re
import time

from core.agents.codex import lab_step
from core.history import _claude_input, _claude_tool

PHASES = ("thinking", "searching", "delegating", "working")

_LOOKUP = re.compile(r"^\s*(cd\s+\S+\s*&&\s*)?(ls|cat|head|tail|less|grep|rg|find|fd|tree|wc|stat|du|df|nvidia-smi"
                     r"|git\s+(log|status|show|diff))\b")
_DELEGATE = re.compile(r"\blab\s+(ask|assign|tell|report)\b")
_LAB_LOOK = re.compile(r"\blab\s+(status|runs|run-log|tasks|res)\b")


def command_phase(cmd: str) -> str:
    """A shell command: asking or handing work to another role is delegating; looking things up is searching."""
    if _DELEGATE.search(cmd):
        return "delegating"
    if _LAB_LOOK.search(cmd) or _LOOKUP.match(cmd):
        return "searching"
    return "working"


def tool_phase(name: str, inp) -> str:
    inp = inp if isinstance(inp, dict) else {}
    if name == "Bash":
        return command_phase(str(inp.get("command") or ""))
    if name in ("Read", "Grep", "Glob", "WebSearch", "WebFetch", "ToolSearch"):
        return "searching"
    if name in ("Task", "Agent"):
        return "delegating"
    return "working"


def _text_of(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join("[图片]" if isinstance(x, dict) and x.get("type") == "image" else
                         (x.get("text") or "") if isinstance(x, dict) else "" for x in content)
    return ""


class LiveTurn:
    def __init__(self, turn_id: str = "", started: float | None = None, external: bool = False):
        self.turn_id = turn_id
        self.started = started or time.time()
        self.external = external      # a turn Principal did not send (typed in the terminal, a scheduled task):
                                      # its steps are read from the CLI's file by the history; only the line is live
        self.steps: list[dict] = []
        self.activity: str | None = None
        self.phase: str | None = None
        self._blocks: dict[int, int] = {}  # Claude stream: content block index -> step
        self._hooked = False               # a terminal reports each tool as it starts; its file repeats them later

    # ---- what the APP needs to draw it from scratch ----
    def snapshot(self) -> dict:
        return {"turn_id": self.turn_id, "started": self.started, "steps": self.steps, "activity": self.activity,
                "phase": self.phase, "external": self.external}

    # ---- helpers ----
    def _put(self, i: int, patch: dict, ops: list):
        if i == len(self.steps):
            self.steps.append(patch)
        else:
            self.steps[i] = {**self.steps[i], **patch}
        step = dict(self.steps[i])  # a copy: streamed text is added to the step later, and must not be sent twice
        if "detail" in step:
            step["detail"] = dict(step["detail"])
        ops.append({"op": "put", "i": i, "step": step})

    def _find(self, sid) -> int:
        if sid:
            for i in range(len(self.steps) - 1, -1, -1):
                if self.steps[i].get("id") == sid:
                    return i
        return -1

    def _doing(self, line: str | None, phase: str | None = None, hook: bool = False):
        """The line and the phase. Tools a terminal reports as they start win over the same steps read from its
        session file a moment later, which must not drag the phase back."""
        if line:
            self.activity = line
        if self._hooked and not hook:
            return
        if phase == "reply":  # writing the answer after real work is still work; with nothing done yet, thinking
            phase = "working" if self.phase and self.phase != "thinking" else "thinking"
        if phase:
            self.phase = phase

    def _tool(self, sid, text: str, inp: str, ops: list, pending: bool = True, **more) -> int:
        i = self._find(sid)
        patch = {"role": "tool", "text": text, "id": sid or f"s{len(self.steps)}", "pending": pending,
                 "detail": {**(self.steps[i].get("detail") or {} if i >= 0 else {}), "input": inp, **more}}
        if i < 0:
            i, patch["ts"] = len(self.steps), time.time()
        self._put(i, patch, ops)
        return i

    def _say(self, role: str, text: str, ops: list, sid: str = ""):
        if text and text.strip():
            self._put(len(self.steps), {"role": role, "text": text, "ts": time.time(),
                                        "id": sid or f"s{len(self.steps)}"}, ops)

    # ---- one raw event ----
    def feed(self, ev: dict) -> list[dict]:
        ops: list[dict] = []
        if not isinstance(ev, dict):
            return ops
        t = ev.get("type")

        # Principal's own notices
        if t == "principal_wait_external":
            self._doing("等终端里正在进行的这一轮结束，再把消息送进去…")
            return ops
        if t == "principal_compacting":
            self._doing(f"{ev.get('cli') or 'CLI'} 上下文快满了，正在压缩，压完就处理这条消息…")
            return ops
        if t == "principal_retry":
            self._doing(f"网络中断，{ev.get('wait')} 秒后重试（第 {ev.get('attempt')}/{ev.get('of')} 次）")
            return ops
        if t == "principal_tool":  # a terminal's tool, the moment it starts (its hook)
            self._hooked = True
            name, inp = ev.get("name") or "", ev.get("input") or {}
            self._doing(_claude_tool({"name": name, "input": inp}), tool_phase(name, inp), hook=True)
            return ops
        if self.external:
            return ops

        # ---- Claude Code: stream-json with partial messages, or session-file lines ----
        if t == "system" and ev.get("subtype") == "init":
            self._doing("准备中…", "thinking")
            return ops
        if t == "stream_event":
            e = ev.get("event") or {}
            et = e.get("type")
            if et == "message_start":
                self._blocks = {}
            elif et == "content_block_start":
                b = e.get("content_block") or {}
                role = {"tool_use": "tool", "thinking": "thinking", "text": "assistant"}.get(b.get("type"))
                if role:
                    i = len(self.steps)
                    step = {"role": role, "text": f"使用 {b.get('name')}" if role == "tool" else "", "ts": time.time(),
                            "id": b.get("id") or f"s{i}"}
                    if role == "tool":
                        step.update(pending=True, detail={"input": ""})
                    self._put(i, step, ops)
                    self._blocks[e.get("index")] = i
            elif et == "content_block_delta" and e.get("index") in self._blocks:
                i, d = self._blocks[e.get("index")], e.get("delta") or {}
                more = d.get("text") if d.get("type") == "text_delta" else d.get("thinking") if d.get("type") == "thinking_delta" else None
                if more:
                    self.steps[i]["text"] += more
                    ops.append({"op": "add", "i": i, "text": more})
                elif d.get("type") == "input_json_delta" and d.get("partial_json"):
                    self.steps[i]["detail"]["input"] += d["partial_json"]
                    ops.append({"op": "arg", "i": i, "text": d["partial_json"]})
            return ops
        if t == "assistant":  # the finished block: exact text, or the tool's full input
            for b in (ev.get("message") or {}).get("content") or []:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "tool_use":
                    self._tool(b.get("id"), _claude_tool(b), _claude_input(b), ops)
                    self._doing(_claude_tool(b), tool_phase(b.get("name") or "", b.get("input")))
                elif b.get("type") in ("text", "thinking"):
                    role = "assistant" if b["type"] == "text" else "thinking"
                    text = b.get("text") if b["type"] == "text" else b.get("thinking")
                    if not (text or "").strip():
                        continue
                    i = next((k for k in range(len(self.steps) - 1, -1, -1) if self.steps[k]["role"] == role), -1)
                    if i >= 0 and text.startswith(self.steps[i]["text"][:20]) and self.steps[i]["text"] != text \
                            and i in self._blocks.values():
                        self._put(i, {"text": text}, ops)  # the streamed copy of this block, now exact
                    elif i < 0 or self.steps[i]["text"] != text:
                        self._say(role, text, ops)
                    self._doing("整理回复…" if role == "assistant" else "思考中…", "reply" if role == "assistant" else "thinking")
            return ops
        if t == "user":  # tool results come back on the next user message
            content = (ev.get("message") or {}).get("content")
            for b in content if isinstance(content, list) else []:
                if isinstance(b, dict) and b.get("type") == "tool_result":
                    i = self._find(b.get("tool_use_id"))
                    if i >= 0:
                        self._put(i, {"pending": False, "detail": {**(self.steps[i].get("detail") or {}),
                                                                    "output": _text_of(b.get("content")),
                                                                    "ok": not b.get("is_error")}}, ops)
            return ops

        # ---- Kimi --print stream-json: whole messages (thinking, text, tool calls), then tool results ----
        if ev.get("role") == "assistant" and isinstance(ev.get("content"), (list, str)):
            content = ev["content"]
            for c in [{"type": "text", "text": content}] if isinstance(content, str) else content:
                if not isinstance(c, dict):
                    continue
                if c.get("type") == "think":
                    self._say("thinking", c.get("think") or "", ops)
                    self._doing("思考中…", "thinking")
                elif c.get("type") == "text":
                    self._say("assistant", c.get("text") or "", ops)
                    self._doing("整理回复…", "reply")
            for tc in ev.get("tool_calls") or []:
                fn = (tc or {}).get("function") or {}
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except ValueError:
                    args = {}
                cmd = args.get("command") if fn.get("name") == "Shell" and isinstance(args, dict) else None
                text = f"运行：{cmd}" if cmd else f"使用 {fn.get('name')}"
                self._tool(tc.get("id"), text, cmd or json.dumps(args, ensure_ascii=False, indent=1), ops)
                self._doing(text, command_phase(cmd) if cmd else "working")
            return ops
        if ev.get("role") == "tool" and ev.get("tool_call_id"):
            i = self._find(ev["tool_call_id"])
            if i >= 0:
                out = _text_of(ev.get("content"))
                self._put(i, {"pending": False, "detail": {
                    **(self.steps[i].get("detail") or {}), "output": re.sub(r"^<system>.*?</system>\n?", "", out),
                    "ok": "<system>ERROR" not in out and "Blocked by" not in out}}, ops)
            return ops

        # ---- agy stream-json: step updates with text deltas and tool steps (no thinking in its stream) ----
        if ev.get("event") == "step_update":
            b = ev.get("step_update") or {}
            sid = f"agy-{b.get('step_index')}"
            i = self._find(sid)
            if b.get("step_type") == "agent_response" and b.get("text_delta"):
                if i >= 0:
                    self.steps[i]["text"] += b["text_delta"]
                    ops.append({"op": "add", "i": i, "text": b["text_delta"]})
                else:
                    self._say("assistant", b["text_delta"], ops, sid)
                self._doing("整理回复…", "reply")
            elif b.get("step_type") == "tool":
                info = b.get("tool_info") or {}
                cmd = (info.get("parameters") or {}).get("CommandLine")
                text = f"运行：{cmd}" if cmd else f"使用 {info.get('name') or b.get('tool_name')}"
                done = b.get("state") == "DONE"
                more = {"output": info.get("output") or "", "ok": not info.get("error")} if done else {}
                self._tool(sid, text, cmd or json.dumps(info.get("parameters") or {}, ensure_ascii=False, indent=1),
                           ops, pending=not done, **more)
                self._doing(text, command_phase(cmd) if cmd else "working")
            return ops

        # ---- Codex --json ----
        if t == "turn.started":
            self._doing("准备中…", "thinking")
            return ops
        item = ev.get("item")
        if isinstance(item, dict) and t in ("item.started", "item.completed"):
            done, kind, sid = t == "item.completed", item.get("type"), item.get("id")
            if kind == "command_execution":
                cmd = item.get("command") or ""
                more = {"output": item.get("aggregated_output") or "", "ok": item.get("exit_code") == 0} if done else {}
                self._tool(sid, f"运行：{cmd}", cmd, ops, pending=not done, **more)
                self._doing(f"运行：{cmd}", command_phase(cmd))
            elif kind == "mcp_tool_call" and item.get("server") == "principal_lab":
                title, detail = lab_step(item)
                inp = detail.pop("input")
                self._tool(sid, title, inp, ops, pending=not done, **(detail if done else {}))
                self._doing(title, "searching" if item.get("tool") == "lab_status" else "delegating")
            elif kind == "web_search":
                self._tool(sid, f"搜索网页：{item.get('query') or ''}", item.get("query") or "", ops, pending=not done)
                self._doing(f"搜索网页：{item.get('query') or ''}", "searching")
            elif kind == "file_change":
                paths = "\n".join(str(c.get("path") or "") for c in item.get("changes") or [] if isinstance(c, dict))
                self._tool(sid, "修改文件", paths, ops, pending=not done, **({"ok": True} if done else {}))
                self._doing("修改文件", "working")
            elif kind == "reasoning":
                if done:
                    self._say("thinking", item.get("text") or "", ops, sid)
                self._doing("思考中…", "thinking")
            elif kind == "agent_message":
                if done:
                    self._say("assistant", item.get("text") or "", ops, sid)
                self._doing("整理回复…", "reply")
        return ops
