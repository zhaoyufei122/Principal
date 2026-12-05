"""Antigravity CLI (agy) adapter: Gemini models, plus the Claude and GPT models agy offers.

Each role keeps one agy process running (`agy -p= --input-format stream-json --output-format stream-json`):
a message goes in as one line on stdin, the turn ends with a "result" event. Starting agy costs about 5 seconds
before the model is even asked, so a fresh process per message made every reply ~3x slower. The process is
started again (with `--conversation <id>`, so the context is kept) after a change of model, effort or session,
after a stop, and after half an hour unused.

agy's print mode cannot ask for permission and does not run hooks, so it runs with --dangerously-skip-permissions
and every dangerous command goes through the command gate on PATH. Its stream has no thinking, so only the reply
text and tool steps are shown.

A turn is judged by its own steps, not by the result's status: once a request in a conversation has failed (a proxy
node dropping the connection, say), agy reports that same error with status ERROR in every later result of the
conversation, even in a fresh process and even when the turn went fine. A turn failed only if an error step was the
last thing it did; an error step followed by an answer or a tool is one agy retried past.

A role's terminal (core/console.py) runs agy interactively. Its hooks report what happens inside, but agy reads hooks
only from a workspace's .agents/hooks.json or the user's global config, and --settings does not take them: they live
in a folder of Principal's own that the terminal adds to its workspace (--add-dir), so neither your agy config nor the
lab's folder is touched. Every conversation keeps a step log (brain/<id>/.system_generated/logs/transcript_full.jsonl)
that the terminal and the APP's history read.
"""

import asyncio
import json
import logging
import re
import shutil
import time
from pathlib import Path

from core import sandbox
from core.agents.base import Adapter, TurnResult, clean_env, die_with_parent
from core.config import BIN_DIR, DATA, ROOT

log = logging.getLogger("agy")

GATE_DIR = DATA / "gate"
HOOK_DIR = DATA / "agy_hooks"  # added to a terminal's workspace: agy reads .agents/hooks.json there
BRAIN = Path.home() / ".gemini/antigravity-cli/brain"
IDLE_LIMIT = 1800  # seconds an unused process is kept
REQUEST = re.compile(r"<USER_REQUEST>\n?(.*?)\n?</USER_REQUEST>", re.S)


def transcript_file(conversation_id: str) -> Path:
    """A conversation's step log, one JSON line per step (written by print mode and the terminal alike)."""
    return BRAIN / conversation_id / ".system_generated/logs/transcript_full.jsonl"


def write_hooks() -> str:
    """The terminal's hooks, in the folder it adds to its workspace. A PreToolUse hook that prints nothing lets the
    tool run as agy would have ({} denies it); the reporter prints nothing for agy."""
    report = [{"type": "command", "command": f"/usr/bin/python3 {ROOT / 'core/hooks/console_hook.py'}", "timeout": 10}]
    hooks = {"principal": {"SessionStart": report, "PreInvocation": report, "Stop": report,
                           "PreToolUse": [{"matcher": "*", "hooks": report}]}}
    f = HOOK_DIR / ".agents/hooks.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(hooks, indent=1)
    if not f.exists() or f.read_text() != text:
        f.write_text(text)
    return str(HOOK_DIR)


def request_text(content: str) -> str:
    """What was sent, from a USER_INPUT step (agy wraps it with the time and settings changes, and puts /plan in front
    of every message of a read-only role: --mode plan)."""
    found = REQUEST.findall(content or "")
    text = "\n".join(found).strip() if found else (content or "").strip()
    return re.sub(r"^/plan\s+", "", text)


def step_output(step: dict) -> str:
    """A tool step's result without agy's Created At / Completed At lines."""
    text = "\n".join(line for line in (step.get("content") or "").splitlines()
                     if not line.startswith(("Created At:", "Completed At:")))
    return text.strip() or step.get("error") or ""


def result_index(step: dict, k: int) -> int:
    """The step index of the result of a planner step's k-th tool call (a result that never got logged leaves a gap
    in the numbering, so results are matched by index, not by order)."""
    return step.get("step_index", 0) + 1 + k


def step_events(step: dict, pending: dict) -> list[dict]:
    """A step of the log as the stream-json events print mode gives (what the APP shows live). `pending` holds the
    tool calls still waiting for their result, by the result's step index."""
    kind, idx = step.get("type"), step.get("step_index", 0)
    if kind == "PLANNER_RESPONSE":
        out = []
        if (step.get("content") or "").strip():
            out.append({"event": "step_update", "step_update": {"step_index": idx, "step_type": "agent_response",
                                                                "text_delta": step["content"]}})
        for k, call in enumerate(step.get("tool_calls") or []):
            sid = result_index(step, k)
            info = {"name": call.get("name", ""), "parameters": call.get("args") or {}}
            pending[sid] = info
            out.append({"event": "step_update", "step_update": {"step_index": sid, "step_type": "tool",
                                                                "tool_name": info["name"], "tool_info": info,
                                                                "state": "RUNNING"}})
        return out
    if kind == "GENERIC" and idx in pending:
        sid, info = idx, pending.pop(idx)
        failed = step.get("status") in ("ERROR", "INVALID")
        info = {**info, "output": step_output(step)[:8000], **({"error": step.get("error") or "失败"} if failed else {})}
        return [{"event": "step_update", "step_update": {"step_index": sid, "step_type": "tool", "tool_name": info["name"],
                                                         "tool_info": info, "state": "DONE"}}]
    return []


def record_event(ev: dict, texts: list[str], actions: dict) -> None:
    """Fold one event (a terminal's log step made into one) into the turn's record."""
    b = ev.get("step_update") or {}
    if b.get("step_type") == "agent_response" and (b.get("text_delta") or "").strip():
        texts.append(b["text_delta"].strip())
    elif b.get("step_type") == "tool" and b.get("state") == "DONE":
        info = b.get("tool_info") or {}
        text, _ = tool_summary(info.get("name", ""), info.get("parameters"))
        if text.startswith(("运行：", "修改：")):
            actions[b.get("step_index")] = {"text": text, "ok": not info.get("error")}


def claude_tool(name: str, args: dict) -> tuple[str, dict]:
    """An agy tool call as the Claude Code tool the APP and the chat apps describe (运行, 读取, 修改, 搜索) and the
    secretary's look follows (a `lab ask` command is her delegating)."""
    path = args.get("AbsolutePath") or args.get("TargetFile") or args.get("FilePath") or args.get("Path") or ""
    if name == "run_command":
        return "Bash", {"command": args.get("CommandLine", "")}
    if name in ("view_file", "view_file_outline", "read_file"):
        return "Read", {"file_path": path}
    if name.startswith(("write_to_file", "write_file", "replace_file_content", "multi_replace", "edit")):
        return "Edit", {"file_path": path}
    if name in ("grep_search", "find_by_name", "codebase_search", "list_dir"):
        return "Grep", {"pattern": args.get("Query") or args.get("Pattern") or args.get("SearchPath")
                        or args.get("DirectoryPath") or ""}
    if name.startswith("search_web"):
        return "WebSearch", {"query": args.get("query") or args.get("Query") or ""}
    if name == "read_url_content":
        return "WebFetch", {"url": args.get("Url") or args.get("url") or ""}
    return name, args


def hook_event(data: dict, trigger: dict | None) -> dict | None:
    """An agy hook as the Claude Code hook the terminal code knows; None when there is nothing to report.
    PreInvocation comes before every model call: the first of a turn (invocationNum 0) is its start, and the step
    before it (`trigger`) says whether a message began it or agy woke by itself (a background task done, a timer).
    Esc ends a turn without any hook (see Console.interrupted)."""
    event = data.get("hookEventName")
    base = {"session_id": data.get("conversationId"), "transcript_path": data.get("transcriptPath")}
    if event == "SessionStart":  # a new conversation, with its first message (a resumed one has none)
        return {**base, "hook_event_name": "SessionStart"}
    if event == "PreInvocation" and not data.get("invocationNum"):
        # one turn at a time: a new start while a turn runs means that one ended unseen (see Consoles.on_hook)
        base["turn_id"] = f"agy-{data.get('initialNumSteps')}"
        if trigger is not None and trigger.get("type") != "USER_INPUT":
            return {**base, "hook_event_name": "UserPromptSubmit", "prompt": "", "source": "auto"}
        prompt = request_text(trigger["content"]) if trigger else data.get("lastUserInput") or ""
        return {**base, "hook_event_name": "UserPromptSubmit", "prompt": prompt}
    if event == "PreToolUse":  # no id: the log has none to match it with (see relay.Progress.ready)
        call = data.get("toolCall") or {}
        name, args = claude_tool(call.get("name") or "", call.get("args") or {})
        return {**base, "hook_event_name": "PreToolUse", "tool_name": name, "tool_input": args, "tool_use_id": ""}
    if event == "Stop":
        reason = data.get("terminationReason") or ""
        if reason == "USER_CANCELED":
            return {**base, "hook_event_name": "Interrupt"}
        if reason == "ERROR":
            return {**base, "hook_event_name": "StopFailure", "error": data.get("error") or "Gemini 出错"}
        return {**base, "hook_event_name": "Stop"}
    return None


def find_step(path: Path, index: int) -> dict | None:
    """The step with this index, looked for from the end of the log."""
    try:
        with path.open("rb") as f:
            f.seek(max(0, path.stat().st_size - 400_000))
            lines = f.read().split(b"\n")
    except OSError:
        return None
    for raw in reversed(lines):
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        if d.get("step_index") == index:
            return d
    return None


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
    if name.startswith(("write_to_file", "write_file", "replace_file_content", "multi_replace", "edit")):
        return f"修改：{base}", path
    if name in ("grep_search", "find_by_name", "codebase_search", "list_dir"):
        q = p.get("Query") or p.get("Pattern") or p.get("SearchPath") or p.get("DirectoryPath") or ""
        return f"搜索：{q}", json.dumps(p, ensure_ascii=False, indent=1)
    if name.startswith("search_web") or name == "read_url_content":
        return f"搜索网页：{p.get('query') or p.get('Url') or ''}", json.dumps(p, ensure_ascii=False, indent=1)
    return f"使用 {name}", json.dumps(p, ensure_ascii=False, indent=1)


class _Warm:
    """A running agy process of one role, and what it was started with."""

    def __init__(self, proc, sig: tuple, sid: str, conv: str | None):
        self.proc, self.sig, self.conv, self.used = proc, sig, conv, time.time()
        self.sid = sid  # the role's session it was started for (before agy names a new one, Principal's own id)


class AgyAdapter(Adapter):
    provider = "agy"

    def __init__(self):
        self.exe = shutil.which("agy") or str(Path.home() / ".local/bin/agy")
        self.warm: dict[str, _Warm] = {}

    def build_cmd(self, spec: dict, interactive: bool = False, settings: str | None = None) -> list[str]:
        cmd = [self.exe, "--dangerously-skip-permissions", "--model", f"{spec['model']}-{spec['effort']}"]
        if spec.get("permission") == "read":
            cmd += ["--mode", "plan"]
        if spec.get("started"):
            cmd += ["--conversation", spec["session_id"]]
        if interactive:  # a terminal: its hooks report to core
            return cmd + ["--add-dir", write_hooks()]
        return cmd + ["--output-format", "stream-json", "--input-format", "stream-json", "-p="]  # messages on stdin

    def extra_env(self, spec: dict) -> dict:
        """A terminal's commands go through the command gate too (dangerous ones are asked about)."""
        return {"PATH": f"{GATE_DIR}:{BIN_DIR}:{clean_env().get('PATH', '')}"}

    def release(self, key: str):
        """The role's terminal takes over: the one-off process must not write the same conversation."""
        w = self.warm.pop(key, None)
        if w and w.proc.returncode is None:
            w.proc.kill()

    @staticmethod
    def _sig(spec: dict) -> tuple:
        return spec["model"], spec["effort"], spec.get("permission"), spec["cwd"]

    def _reap(self):
        for key, w in list(self.warm.items()):
            if w.proc.returncode is not None or time.time() - w.used > IDLE_LIMIT:
                if w.proc.returncode is None:
                    w.proc.kill()
                del self.warm[key]

    async def _process(self, spec: dict):
        """The role's running agy, started (or restarted) when needed."""
        self._reap()
        key = spec["key"]
        w = self.warm.get(key)
        # a new person in the role (a new session, not started yet) gets a new process: the old one is still in
        # the previous person's conversation
        same_session = w and spec["session_id"] in (w.sid, w.conv)
        if w and w.proc.returncode is None and w.sig == self._sig(spec) and same_session:
            return w
        if w and w.proc.returncode is None:
            w.proc.kill()
        path = clean_env().get("PATH", "")
        env = clean_env({"LAB_SESSION_KEY": key, "PATH": f"{GATE_DIR}:{BIN_DIR}:{path}"})
        env.pop("LAB_CALL_CHAIN", None)  # one process serves many turns: core knows who waits on whom
        proc = await asyncio.create_subprocess_exec(
            *sandbox.wrap(self.build_cmd(spec), spec), cwd=spec["cwd"], env=env, stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, limit=16 * 1024 * 1024,
            preexec_fn=die_with_parent)
        w = self.warm[key] = _Warm(proc, self._sig(spec), spec["session_id"], spec["session_id"] if spec.get("started") else None)
        return w

    async def run_turn(self, spec, prompt, on_event, on_proc) -> TurnResult:
        w = await self._process(spec)
        proc = w.proc
        on_proc(proc)  # stopping a turn ends the process; the next message starts it again
        try:
            proc.stdin.write((json.dumps({"event": "user", "message": {"content": prompt}}, ensure_ascii=False) + "\n").encode())
            await proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            self.warm.pop(spec["key"], None)
            return TurnResult(False, "", spec["session_id"], error="agy 进程已经退出，下一条消息会重新启动它。")
        conv, result, steps, texts, noise = w.conv, None, {}, {}, []
        last_error = last_progress = -1  # step index of this turn's last error, and of its last answer or tool
        while result is None:
            raw = await proc.stdout.readline()
            if not raw:  # the process ended mid-turn (stopped, or it crashed)
                break
            try:
                ev = json.loads(raw)
            except json.JSONDecodeError:
                noise = (noise + [raw.decode(errors="replace").strip()])[-10:]
                continue
            on_event(ev)
            kind = ev.get("event")
            body = ev.get(kind) or {}
            if kind == "init":
                conv = body.get("conversation_id") or ev.get("conversation_id") or conv
            if kind == "step_update" and body.get("step_type") == "error_message":
                last_error = max(last_error, body.get("step_index", 0))
            elif kind == "step_update" and body.get("step_type") in ("agent_response", "tool"):
                last_progress = max(last_progress, body.get("step_index", 0))
            if kind == "step_update" and body.get("step_type") == "agent_response" and body.get("text_delta"):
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
        conv = conv or (result or {}).get("conversation_id")
        w.conv, w.used = conv, time.time()
        if result is None:
            self.warm.pop(spec["key"], None)
        # agy keeps no history file the APP can read: the steps go into Principal's own transcript
        ordered = [steps[k] for k in sorted(steps)]
        extra = {"steps": ordered, "texts": [texts[k] for k in sorted(texts) if texts[k].strip()],
                 "actions": [{"text": s["text"], "ok": s["detail"].get("ok")} for s in ordered
                             if s["text"].startswith(("运行：", "修改："))],
                 "progressed": bool(steps or texts)}
        if result and (result.get("status") == "SUCCESS" or last_progress > last_error):
            if result.get("status") != "SUCCESS":
                log.info("%s: agy said %s (%s), but the turn went on past it", spec["key"], result.get("status"),
                         (result.get("error") or "")[:160])
            return TurnResult(True, (result.get("response") or "").strip() or "（这一轮没有文字回复）", conv, extra=extra)
        err = (result or {}).get("error") or "\n".join(noise).strip() or f"agy 退出码 {proc.returncode}"
        if result and result.get("denied_actions"):
            err += "（agy 拒绝了需要权限的操作）"
        return TurnResult(False, "", conv, error=err, extra=extra)
