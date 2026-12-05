"""Terminals (终端): a real interactive Claude Code per role, kept running in a pseudo-terminal.

`claude -p` ends with its turn, and with it the scheduled tasks, background monitors and connectors a session set
up; slash commands do not exist there at all. Here the CLI stays up between messages. The APP shows it in a terminal
tab where you can use it directly, and messages from your chat app (Telegram, 飞书), the APP or other roles are typed into it.

Every role that can have one works in its terminal. The secretary and the PIs keep theirs open (常开: scheduled tasks
and monitors live there); for the others it is opened when needed, when a message comes or you open its tab, and
closed again once nobody needs it: no turn running, no tab open, nothing for LINGER seconds.

Claude Code's hooks (core/hooks/console_hook.py) say what happens inside:
  SessionStart        which session it is on (also after /clear or /resume typed in the terminal)
  UserPromptSubmit    a turn began: one Principal typed, one you typed in the terminal, or a scheduled task
  PreToolUse          a tool is starting: shown at once (the session file has it only once the step is done)

A message for a role whose terminal is mid-turn is typed in at once, as you would in the CLI: Claude Code
queues it and hands it to the model at its next step, which answers it and carries on (the session file says
"queue-operation remove"). If no step is left, Claude Code runs it as a turn of its own right after (no new
UserPromptSubmit then); Principal follows that turn too, so the answer still goes back where it was asked.
  Stop, StopFailure   the turn ended, with its last message or the error
  PermissionRequest   a tool needs approval; for turns that did not come from the terminal it is asked in the APP
                      and in your chat app, since nobody may be at the terminal

Messages are typed, not pasted: Claude Code marks pasted text as "pasted from somewhere else" (instructions in it
are not taken as the user's own), and one large write counts as a paste. So text goes in as small chunks, newlines
as Ctrl+J, then Enter.
"""

import asyncio
import fcntl
import json
import logging
import os
import pty
import re
import secrets
import signal
import struct
import subprocess
import termios
import time
from dataclasses import dataclass, field
from pathlib import Path

import pyte

from core import sandbox
from core.agents import agy, codex, kimi
from core.agents.base import TurnResult, clean_env, die_with_parent
from core.agents.claude import record_event, session_file
from core.config import BIN_DIR, DATA, ROOT
from core.history import busy_elsewhere, codex_file, kimi_file

log = logging.getLogger("console")

PROVIDERS = {"claude", "deepseek", "codex", "kimi", "agy"}  # Claude Code underneath the first two; agy is Gemini
SETTINGS = DATA / "console_settings.json"
REGISTRY = Path.home() / ".claude/sessions"  # Claude Code lists its running sessions here, one file per process
COLS, ROWS = 120, 36
KEEP = 1_500_000   # bytes of recent output replayed to a terminal tab that opens
BOOT_WAIT = 90     # seconds for the prompt box to come up
LINGER = 30        # seconds a terminal opened when needed stays up after its last turn or its tab closing
TAKE_WAIT = 20     # seconds for a typed message to be taken
COMPACT_WAIT = 900 # seconds a CLI may spend on a message before it reports taking it (Codex compacting first)
CHUNK, GAP = 60, 0.012  # typing speed: bytes per write, seconds between writes (faster counts as a paste)
DIALOG = ("Enter to confirm", "Esc to cancel", "Do you want to", "trust this folder", "Resume full session")
MODE = re.compile(rb"\x1b\[\?([\d;]+)([hl])")
# a terminal's answers to queries; core answers those itself, so the ones the APP's terminal sends are dropped
ANSWERS = re.compile(rb"\x1b\[[?>][\d;]*c|\x1b\[\d+;\d+R|\x1b\[\?[\d;]*\$y|\x1b\]1[0-2];rgb:[^\x07\x1b]*(?:\x07|\x1b\\)"
                     rb"|\x1bP>\|[^\x1b]*\x1b\\|\x1b\[\?\d+u")


def default_on(key: str) -> bool:
    """The secretary and every PI keep a terminal open unless you turn it off; others open theirs when needed."""
    return key == "secretary" or key.endswith(":pi")


def write_settings() -> str:
    """Hooks for the terminals: the guard on shell commands, and the reporter of what happens inside."""
    py = "/usr/bin/python3"
    report = f"{py} {ROOT / 'core/hooks/console_hook.py'}"
    quick = [{"hooks": [{"type": "command", "command": report, "timeout": 10}]}]
    settings = {"hooks": {
        "PreToolUse": [{"matcher": "Bash|Monitor", "hooks": [
            {"type": "command", "command": f"{py} {ROOT / 'core/hooks/guard.py'}", "timeout": 900}]}, *quick],
        "SessionStart": quick, "UserPromptSubmit": quick, "Stop": quick, "StopFailure": quick,
        "PermissionRequest": [{"hooks": [{"type": "command", "command": report, "timeout": 900}]}]}}
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(settings, indent=2))
    return str(SETTINGS)


def signature(spec: dict) -> tuple:
    """What a terminal was started with. When Principal changes any of it, the terminal restarts once idle
    (`/model` and `/effort` typed into it would also change your own defaults for new sessions)."""
    return (spec.get("provider"), spec.get("model"), spec.get("effort"), spec.get("permission"), spec.get("cwd"),
            tuple(spec.get("add_dirs") or ()), spec.get("session_id"))


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text)


def hook_prompt(data: dict) -> str:
    """The text a UserPromptSubmit hook reports (Kimi Code sends it as content parts, the legacy Kimi CLI not at all)."""
    p = data.get("prompt") or ""
    if isinstance(p, list):
        return "\n".join(x.get("text", "") for x in p if isinstance(x, dict) and x.get("type") == "text")
    return p if isinstance(p, str) else ""


def typeable(text: str) -> str:
    """Text as keystrokes for the prompt box: newlines stay (they arrive as Ctrl+J), tabs become spaces, other
    control characters go. A trailing @word would leave the file picker open, so Enter would pick a file."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    ")
    text = re.sub(r"[\x00-\x09\x0b-\x1f\x7f]", "", text).strip("\n")
    return text + " " if re.search(r"@\S*$", text) else text


def terminal_status(session_id: str, ours: set[int]) -> str | None:
    """What Claude Code itself says about this session when you have it open in a terminal of your own:
    busy | idle | waiting | blocked (it rewrites ~/.claude/sessions/<pid>.json at every change). None: not open."""
    for f in REGISTRY.glob("*.json"):
        try:
            d = json.loads(f.read_text())
            pid = int(d.get("pid") or 0)
        except (OSError, ValueError, json.JSONDecodeError):
            continue
        if d.get("sessionId") != session_id or d.get("kind") != "interactive" or pid in ours:
            continue
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            continue
        except PermissionError:
            pass
        return str(d.get("status") or "busy")
    return None


def own_status(pid: int) -> str | None:
    """What one Claude Code process says about itself: busy | idle | waiting | blocked; None if it says nothing."""
    try:
        return str(json.loads((REGISTRY / f"{pid}.json").read_text()).get("status") or "") or None
    except (OSError, ValueError, json.JSONDecodeError):
        return None


def held_elsewhere(session_id: str, ours: set[int]) -> int | None:
    """pid of a Claude Code you opened yourself on this session: two processes must not write one session."""
    for f in REGISTRY.glob("*.json"):
        try:
            d = json.loads(f.read_text())
            pid = int(d.get("pid") or 0)
        except (OSError, ValueError, json.JSONDecodeError):
            continue
        if d.get("sessionId") != session_id or d.get("kind") != "interactive" or pid in ours:
            continue
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            continue
        except PermissionError:
            pass
        return pid
    return None


def _tool_text(tool: str, args) -> str:
    """What a tool wants to do, for the approval card."""
    if not isinstance(args, dict):
        return tool
    if tool == "Bash":
        return args.get("command", "")
    if args.get("file_path"):
        return f"{tool}: {args['file_path']}"
    shown = json.dumps(args, ensure_ascii=False)
    return f"{tool} {shown[:600]}{'…' if len(shown) > 600 else ''}"


# Files whose change reaches beyond the work: logins and keys, shell setup, the system, Principal itself.
SENSITIVE = [Path.home() / p for p in (".ssh", ".gnupg", ".aws", ".config/gh", ".netrc", ".git-credentials", ".bashrc",
                                       ".bash_profile", ".profile", ".zshrc", ".claude/settings.json", ".claude.json",
                                       ".codex/config.toml", ".kimi", ".kimi-code")] + [Path("/etc"), ROOT / "config.json", ROOT / "core",
                                                                          ROOT / "data", ROOT / "app", ROOT / "bin"]


def _sensitive(args) -> str | None:
    """The sensitive file a tool call touches, if any."""
    if not isinstance(args, dict):
        return None
    for key in ("file_path", "path", "notebook_path"):
        if isinstance(args.get(key), str) and args[key]:
            p = Path(os.path.realpath(os.path.expanduser(args[key])))
            if any(p == s or s in p.parents for s in SENSITIVE):
                return str(p)
    return None


def _decision(allow: bool, message: str = "") -> dict:
    decision = {"behavior": "allow"} if allow else {"behavior": "deny", "message": message}
    return {"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": decision}}


@dataclass
class Turn:
    source: str            # principal (typed by Principal) | terminal (you typed it there) | auto (scheduled task)
    head: str = ""         # start and end of the text Principal typed, to recognise it when Claude Code takes it
    tail: str = ""
    pos: int = 0           # how far into the session file this turn has been read (whole lines only)
    closed: bool = False   # its end-of-turn line is read: what follows belongs to the next turn
    skip_end: bool = False # starts before the previous turn's end-of-turn line (written late): pass over that one
    started: float = field(default_factory=time.time)
    taken: asyncio.Event = field(default_factory=asyncio.Event)
    end: asyncio.Future = field(default_factory=lambda: asyncio.get_running_loop().create_future())
    texts: list = field(default_factory=list)
    actions: dict = field(default_factory=dict)
    absorbed: list = field(default_factory=list)  # ids of Principal's interjections the model got within this turn
    carried: list = field(default_factory=list)   # ids left over: Claude Code runs them as the next turn
    tid: str = ""          # Codex: the turn's id in its hooks
    outcome: tuple | None = None  # Codex: how the session file says it ended, should its hook not come
    inputs: int = 0        # agy: messages read in its log (a second one starts the next turn)

    def finish(self, kind: str, data=None):
        if not self.end.done():
            self.end.set_result((kind, data))

    def matches(self, prompt: str) -> bool:
        p = _squash(prompt)
        return bool(self.head) and (p.startswith(self.head) or p.endswith(self.tail))


@dataclass
class Queued:
    """A message typed into the terminal while a turn was running; Claude Code holds it for the model."""
    id: str
    head: str
    tail: str
    principal: bool          # typed by Principal (an interjection) rather than by you in the terminal
    confirmed: bool = False  # Claude Code took it into its queue (UserPromptSubmit)
    consumed: bool = False   # handed to the model within the running turn

    def matches(self, text: str) -> bool:
        p = _squash(text)
        return bool(self.head) and (p.startswith(self.head) or p.endswith(self.tail))


class Pty:
    """A program in a pseudo-terminal that core keeps: its recent output for tabs that open later, its screen."""

    def __init__(self, key: str, on_output, on_exit):
        self.key = key
        self.cols, self.rows = COLS, ROWS
        self._new_screen()
        self.out = bytearray()            # recent output, for terminal tabs that open later
        self.modes: dict[bytes, bytes] = {}  # terminal modes it switched on or off (mouse, paste, alternate screen)
        self.on_output, self.on_exit = on_output, on_exit
        self.proc: subprocess.Popen | None = None
        self._cli, self._wrapped = 0, False
        self.fd = -1
        self.wbuf = bytearray()
        self.stopping = False
        self.waiter: asyncio.Task | None = None

    # ---- process ----
    def start(self, cmd: list[str], env: dict, cwd: str):
        self._cli, self._wrapped = 0, os.path.basename(cmd[0]) == "bwrap"
        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", self.rows, self.cols, 0, 0))

        def child():  # a session of its own with the pseudo-terminal as controlling terminal; dies with core
            os.setsid()
            fcntl.ioctl(0, termios.TIOCSCTTY, 0)
            die_with_parent()

        try:
            self.proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=slave, stdout=slave, stderr=slave,
                                         preexec_fn=child, close_fds=True)
        except OSError:
            os.close(master)
            raise
        finally:
            os.close(slave)
        os.set_blocking(master, False)
        self.fd = master
        asyncio.get_running_loop().add_reader(master, self._read)
        self.waiter = asyncio.create_task(self._wait_exit())

    @property
    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    @property
    def pid(self) -> int:
        """The CLI's own pid, the one it registers and locks its session under (under the sandbox of a read-only
        role core's child is bubblewrap, and the CLI is that one's child)."""
        if not self.proc:
            return 0
        if self._cli in (0, self.proc.pid) and self._wrapped:  # bubblewrap had not started the CLI when last asked
            self._cli = sandbox.cli_pid(self.proc.pid)
        return self._cli or self.proc.pid

    async def _wait_exit(self):
        code = await asyncio.to_thread(self.proc.wait)
        await asyncio.sleep(0.1)  # the reader takes the last output
        if self.fd >= 0:
            loop = asyncio.get_running_loop()
            loop.remove_reader(self.fd)
            loop.remove_writer(self.fd)
            os.close(self.fd)
            self.fd = -1
        self._ended(code)
        self.on_exit(self, code)

    def _ended(self, code: int):
        """What ends with the program, before the owner hears of it."""

    def terminate(self, sig: int = signal.SIGTERM):
        self.stopping = True
        if self.alive:
            try:
                os.killpg(self.proc.pid, sig)
            except ProcessLookupError:
                pass

    def kill(self):
        if self.alive:
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    # ---- terminal I/O ----
    def _new_screen(self):
        self.screen = pyte.Screen(self.cols, self.rows)
        self.screen.write_process_input = lambda data: self.write(data.encode())  # answers "which terminal?"
        self.stream = pyte.ByteStream(self.screen)

    def _read(self):
        try:
            data = os.read(self.fd, 65536)
        except BlockingIOError:
            return
        except OSError:  # EIO: the program closed the terminal
            data = b""
        if not data:
            asyncio.get_running_loop().remove_reader(self.fd)
            return
        for m in MODE.finditer(data):
            for n in m.group(1).split(b";"):
                self.modes[n] = m.group(2)
        self.out += data
        if len(self.out) > KEEP:
            cut = self.out.find(b"\n", len(self.out) - KEEP // 2)
            del self.out[:cut + 1 if cut >= 0 else len(self.out) - KEEP // 2]
        try:
            self.stream.feed(data)
        except Exception:  # an escape sequence the emulator chokes on: start a clean screen
            self._new_screen()
        self.on_output(self.key, data)

    def write(self, data: bytes):
        if self.fd < 0 or not data:
            return
        self.wbuf += data
        self._flush()

    def _flush(self):
        loop = asyncio.get_running_loop()
        try:
            while self.wbuf:
                del self.wbuf[:os.write(self.fd, self.wbuf)]
        except BlockingIOError:
            pass
        except OSError:
            self.wbuf.clear()
        if self.wbuf:
            loop.add_writer(self.fd, self._flush)
        elif self.fd >= 0:
            loop.remove_writer(self.fd)

    def resize(self, cols: int, rows: int) -> bool:
        cols, rows = max(20, min(int(cols), 400)), max(6, min(int(rows), 200))
        if (cols, rows) == (self.cols, self.rows):
            return False
        self.cols, self.rows = cols, rows
        if self.fd >= 0:
            fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))  # sends SIGWINCH
        self.screen.resize(rows, cols)
        return True

    def replay(self) -> bytes:
        """What a terminal tab that opens now needs: a reset, the modes in force, then recent output."""
        modes = b"".join(b"\x1b[?" + n + v for n, v in self.modes.items())
        return b"\x1bc" + modes + bytes(self.out)

    def text(self, last: int = 0) -> str:
        try:
            lines = [line.rstrip() for line in self.screen.display]
        except IndexError:  # pyte stumbles over an empty cell left by a half-overwritten wide character
            sc = self.screen
            lines = ["".join(sc.buffer[y][x].data for x in range(sc.columns)).rstrip() for y in range(sc.lines)]
        return "\n".join(lines[-last:] if last else lines)


class Console(Pty):
    """One interactive Claude Code in a pseudo-terminal."""

    cli = "Claude Code"
    inject_ok = True   # a message typed in mid-turn is queued for the model (see Consoles.inject)
    menus = True       # asks things in its own menus without a hook (see Consoles._check_dialog)
    prompt_in_hook = True  # UserPromptSubmit says what was sent (Kimi's is empty)

    def __init__(self, key: str, spec: dict, on_output, on_exit):
        super().__init__(key, on_output, on_exit)
        self.provider = spec.get("provider")
        self.cid = secrets.token_hex(6)  # hooks from an older process of this role are ignored
        self.sig = signature(spec)
        self.session_id = spec["session_id"]
        self.transcript = session_file(spec["cwd"], spec["session_id"])
        self.hooked = asyncio.Event()     # SessionStart seen
        self.ready = asyncio.Event()      # prompt box up, nothing in the way
        self.turn: Turn | None = None     # the turn running in it, whoever started it
        self.expect: Turn | None = None   # what Principal typed, until Claude Code takes it
        self.idle = asyncio.Event()
        self.idle.set()
        self.asking = False               # a permission question of this terminal is out in the APP / chat app
        self.dialog_seen: tuple[str, float] | None = None  # a menu on screen nobody answered: (its text, since)
        self.queued: list[Queued] = []    # messages typed in during the running turn
        self.next_turn: Turn | None = None  # the turn Claude Code started by itself for Principal's leftover interjections
        self.typing = asyncio.Lock()

    @property
    def busy(self) -> bool:
        return self.turn is not None or self.expect is not None

    def _ended(self, code: int):
        for t in (self.turn, self.expect):
            if t:
                t.finish("exit", code)
        self.expect = None
        self.set_turn(None)

    # ---- driving it ----
    def set_turn(self, t: Turn | None):
        self.turn = t
        self.idle.clear() if t else self.idle.set()

    async def choose(self, label: str):
        """Pick an option in one of Claude Code's menus (❯ marks the highlighted one), then press Enter."""
        for _ in range(5):
            lines = self.screen.display
            target = next((i for i, line in enumerate(lines) if label in line), None)
            if target is None:
                return
            near = [i for i in range(max(0, target - 6), min(len(lines), target + 7)) if "❯" in lines[i]]
            if not near:
                return
            cur = min(near, key=lambda i: abs(i - target))
            if cur == target:
                self.write(b"\r")
                return
            self.write((b"\x1b[B" if target > cur else b"\x1b[A") * abs(target - cur))
            await asyncio.sleep(0.4)

    async def boot(self) -> bool:
        """Wait for the prompt box, answering what Claude Code may ask first: trust this folder (its default is
        "No, exit"), and resume a long session from a summary or in full (in full: it is the same session)."""
        answered: dict[str, float] = {}
        end = time.monotonic() + BOOT_WAIT
        while time.monotonic() < end and self.alive:
            await asyncio.sleep(0.3)
            text = self.text()
            for name, label in (("trust", "Yes, I trust this folder"), ("resume", "Resume full session as-is")):
                if label in text and time.monotonic() - answered.get(name, 0) > 3:
                    answered[name] = time.monotonic()
                    await self.choose(label)
                    break
            else:
                bottom = self.text(14)
                if self.hooked.is_set() and not any(d in bottom for d in DIALOG) and re.search(r"^\s*❯", bottom, re.M):
                    await asyncio.sleep(0.5)
                    self.ready.set()
                    return True
        return False

    async def type(self, text: str):
        buf = ""
        for ch in text:
            buf += ch
            if len(buf.encode()) >= CHUNK:
                self.write(buf.encode())
                buf = ""
                await asyncio.sleep(GAP)
        self.write(buf.encode())

    def size(self) -> int:
        try:
            return self.transcript.stat().st_size
        except (OSError, AttributeError):  # not written yet (Codex: no session file before the first message)
            return 0

    def record(self, ev: dict, turn: Turn):
        record_event(ev, turn.texts, turn.actions)

    def own_status(self) -> str | None:
        return own_status(self.pid)

    def begun(self, turn: Turn) -> tuple | None:
        """Whether it started on the message before reporting it (UserPromptSubmit): None if it cannot tell or
        has not; ("working",) while it is busy on it; ("ended", kind, data) if that turn ended unreported."""
        return None

    def hook(self, data: dict) -> dict | None:
        """A hook's report in Claude Code's terms (agy's differ); None: nothing to act on."""
        return data

    def interrupted(self, turn: Turn) -> bool:
        """Esc ended the turn though its log does not say so (agy)."""
        return False

    @staticmethod
    def held(spec: dict, ours: set[int]) -> int | None:
        return held_elsewhere(spec["session_id"], ours)

    def locate(self, session_id: str) -> Path | None:
        """Its session file, when SessionStart does not say (Kimi)."""
        return None

    async def submit(self, text: str) -> Turn:
        """Type a message into the prompt box and press Enter."""
        text = typeable(text)
        s = _squash(text)
        turn = Turn("principal", head=s[:60], tail=s[-60:], pos=self.size())
        self.expect = turn
        await self.type(text)
        await asyncio.sleep(0.3)
        self.write(b"\r")
        return turn

    def still_typed(self, text: str) -> bool:
        """Is the message still sitting in the prompt box (Enter did not take)?"""
        last = next((line.strip() for line in reversed(typeable(text).splitlines()) if line.strip()), "")[:20]
        return bool(last) and last in self.text(16)

    def read_new(self, turn: Turn) -> list[dict]:
        """Session-file lines written since the turn was last read (the same shape as stream-json events), up to
        the turn's own end: Claude Code may go straight on with a queued message, and those lines are the next turn's."""
        if turn.closed:
            return []
        try:
            with open(self.transcript, "rb") as f:
                f.seek(turn.pos)
                chunk = f.read()
        except OSError:
            return []
        out = []
        for raw in chunk.split(b"\n")[:-1]:  # whole lines; a half-written last one waits for the next read
            turn.pos += len(raw) + 1
            try:
                d = json.loads(raw)
            except ValueError:
                continue
            if d.get("type") == "system" and d.get("subtype") == "turn_duration":
                if turn.skip_end:
                    turn.skip_end = False
                    continue
                turn.closed = True
                break
            if d.get("type") in ("user", "assistant") and not d.get("isSidechain"):
                out.append(d)
            elif d.get("type") == "queue-operation" and d.get("operation") == "remove":
                self.took(d.get("content") or "")  # an interjection handed to the model within the turn
        return out

    def scan_queue(self, pos: int):
        """Look ahead for interjections the model took, without moving the turn's reading position."""
        if self.transcript is None:
            return
        try:
            with open(self.transcript, "rb") as f:
                f.seek(pos)
                rest = f.read()
        except OSError:
            return
        for raw in rest.split(b"\n"):
            if b"queue-operation" in raw:
                try:
                    d = json.loads(raw)
                except ValueError:
                    continue
                if d.get("operation") == "remove":
                    self.took(d.get("content") or "")

    def took(self, text: str):
        for q in self.queued:
            if not q.consumed and q.matches(text):
                q.consumed = True
                return


class CodexConsole(Console):
    """One interactive Codex. Its hooks report like Claude Code's (core/agents/codex.py); its session file is read for
    the steps. Differences: a new session has no id and no file until the first message (SessionStart says both);
    a message goes in as one bracketed paste (Codex takes fast typing for a paste and Enter then for a new line);
    Esc ending a turn is an Interrupt hook; one typed mid-turn steers the running turn, so Principal waits instead."""

    cli = "Codex"
    inject_ok = False
    menus = False

    def __init__(self, key: str, spec: dict, on_output, on_exit):
        super().__init__(key, spec, on_output, on_exit)
        self.transcript = codex_file(spec["session_id"]) if spec.get("started") else None

    async def boot(self) -> bool:
        """Wait for its prompt line (› …) with no turn running. SessionStart comes only with the first message."""
        end = time.monotonic() + BOOT_WAIT
        while time.monotonic() < end and self.alive:
            await asyncio.sleep(0.3)
            bottom = self.text(12)
            if re.search(r"^\s*› ", bottom, re.M) and "esc to interrupt" not in bottom.lower():
                await asyncio.sleep(0.5)
                self.ready.set()
                return True
        return False

    async def submit(self, text: str) -> Turn:
        text = typeable(text)
        s = _squash(text)
        turn = Turn("principal", head=s[:60], tail=s[-60:], pos=self.size())
        self.expect = turn
        self.write(b"\x1b[200~" + text.encode() + b"\x1b[201~")
        await asyncio.sleep(0.5)
        self.write(b"\r")
        return turn

    def still_typed(self, text: str) -> bool:
        bottom = self.text(16)
        last = next((line.strip() for line in reversed(typeable(text).splitlines()) if line.strip()), "")[:20]
        return "[Pasted Content" in bottom or (bool(last) and last in bottom)

    def read_new(self, turn: Turn) -> list[dict]:
        """Steps written since the turn was last read, as `codex exec --json` events, up to the turn's end."""
        if turn.closed or self.transcript is None:
            return []
        try:
            with open(self.transcript, "rb") as f:
                f.seek(turn.pos)
                chunk = f.read()
        except OSError:
            return []
        out = []
        for raw in chunk.split(b"\n")[:-1]:
            turn.pos += len(raw) + 1
            try:
                d = json.loads(raw)
            except ValueError:
                continue
            p = d.get("payload") or {}
            if d.get("type") == "event_msg" and p.get("type") == "task_complete":
                turn.closed, turn.outcome = True, ("stop", {"last_assistant_message": p.get("last_agent_message")})
                break
            if d.get("type") == "event_msg" and p.get("type") == "turn_aborted":
                reason = p.get("reason") or ""
                turn.closed, turn.outcome = True, ("cancel", None) if reason == "interrupted" else ("fail", {"error": reason})
                break
            if d.get("type") == "event_msg" and p.get("type") == "error":
                turn.outcome = ("fail", {"error": p.get("message") or "Codex 出错"})
            elif ev := codex.rollout_event(d):
                out.append(ev)
        return out

    def record(self, ev: dict, turn: Turn):
        codex.record_event(ev, turn.texts, turn.actions)

    def own_status(self) -> str | None:
        return None

    def begun(self, turn: Turn) -> tuple | None:
        """A nearly full context is compacted first, and UserPromptSubmit comes only after that (93 s for 400k
        tokens), but the session file has task_started at once."""
        if self.transcript is None:
            return None
        try:
            with open(self.transcript, "rb") as f:
                f.seek(turn.pos)
                chunk = f.read()
        except OSError:
            return None
        state, error = None, None
        for raw in chunk.split(b"\n")[:-1]:
            try:
                d = json.loads(raw)
            except ValueError:
                continue
            p = d.get("payload") or {}
            kind = p.get("type") if d.get("type") == "event_msg" else None
            if kind == "task_started":
                state = ("working",)
            elif kind == "error" and state:
                error = p.get("message")
            elif kind == "turn_aborted" and state:
                if p.get("reason") == "interrupted":
                    return ("ended", "cancel", None)
                return ("ended", "fail", {"error": error or p.get("reason") or "Codex 没能开始这一轮"})
            elif kind == "task_complete" and state:
                if error:
                    return ("ended", "fail", {"error": error})
                return ("ended", "stop", {"last_assistant_message": p.get("last_agent_message")})
        return state

    @staticmethod
    def held(spec: dict, ours: set[int]) -> int | None:
        """pid of a Codex you opened yourself on this session (`codex resume <id>` in a terminal of your own)."""
        return _cli_on(spec, ours, b"codex", b"exec")


class KimiConsole(CodexConsole):
    """One interactive Kimi (`kimi --auto -S <id>`). Like Codex it takes a message as one bracketed paste. Its
    hooks: SessionStart at start-up, with the session's id (a new session has one at once); UserPromptSubmit;
    Stop without the last message, which comes from wire.jsonl; StopFailure with the error; Interrupt for Esc
    (the legacy CLI had none: wire.jsonl then has TurnEnd and the screen says "Interrupted by user")."""

    cli = "Kimi"
    prompt_in_hook = False
    begun = Console.begun

    def __init__(self, key: str, spec: dict, on_output, on_exit):
        Console.__init__(self, key, spec, on_output, on_exit)
        self.transcript = kimi_file(spec["session_id"]) if spec.get("started") else None

    def locate(self, session_id: str) -> Path | None:
        return kimi_file(session_id)

    def size(self) -> int:
        if self.transcript is None:  # a new session's wire.jsonl appears with its first message
            self.transcript = kimi_file(self.session_id)
        return super().size()

    async def boot(self) -> bool:
        """Wait for its input box and the status line under it (legacy and 2.x layouts), trusting a new lab's folder
        first (Kimi Code asks once per folder; its default would exit)."""
        end, trusted = time.monotonic() + BOOT_WAIT, 0.0
        while time.monotonic() < end and self.alive:
            await asyncio.sleep(0.3)
            if "Trust and continue" in self.text() and time.monotonic() - trusted > 3:
                trusted = time.monotonic()
                await self.choose("Trust and continue")
                continue
            if ("── input ─" in self.text() or "│ >" in self.text()) and "context:" in self.text():
                await asyncio.sleep(0.5)
                self.ready.set()
                return True
        return False

    def read_new(self, turn: Turn) -> list[dict]:
        """Steps written since the turn was last read, as `kimi --print` stream-json messages, up to TurnEnd."""
        if self.transcript is None:
            self.transcript = kimi_file(self.session_id)
        if turn.closed or self.transcript is None:
            return []
        try:
            with open(self.transcript, "rb") as f:
                f.seek(turn.pos)
                chunk = f.read()
        except OSError:
            return []
        out = []
        for raw in chunk.split(b"\n")[:-1]:
            turn.pos += len(raw) + 1
            try:
                m = kimi.wire_message(json.loads(raw))
            except ValueError:
                continue
            if m.get("type") == "TurnEnd":
                p = m.get("payload") or {}
                turn.closed = True
                if p.get("reason") == "cancelled" or "Interrupted by user" in self.text():
                    turn.outcome = ("cancel", None)
                elif p.get("reason") == "failed":
                    turn.outcome = ("fail", {"error": (p.get("error") or {}).get("message") or "Kimi 出错"})
                else:
                    turn.outcome = ("stop", None)
                break
            if ev := kimi.wire_event(m):
                out.append(ev)
        return out

    def record(self, ev: dict, turn: Turn):
        kimi.record_event(ev, turn.texts, turn.actions)

    @staticmethod
    def held(spec: dict, ours: set[int]) -> int | None:
        """pid of a Kimi you opened yourself on this session (`kimi -S <id>` in a terminal of your own): Kimi locks a
        session while a process has it open. Principal's own one-off runs (stream-json) do not count."""
        pid = kimi.session_holder(spec["session_id"]) if spec.get("started") else None
        if pid is None or pid in ours:
            return None
        try:
            argv = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
        except OSError:
            return None
        return None if b"stream-json" in argv else pid


class AgyConsole(CodexConsole):
    """One interactive Gemini (agy, Antigravity CLI). Its hooks (core/agents/agy.py) are translated into Claude Code's:
    SessionStart only for a new conversation, with its first message; the first PreInvocation of a turn is its start;
    Stop says how it ended. Esc ends a turn with no hook: the screen then says "Interrupted". Its step log is read for
    the steps and the answer. Like Codex it takes a message as one bracketed paste and Principal waits for a running turn."""

    cli = "Gemini"
    begun = Console.begun

    def __init__(self, key: str, spec: dict, on_output, on_exit):
        Console.__init__(self, key, spec, on_output, on_exit)
        self.transcript = agy.transcript_file(spec["session_id"]) if spec.get("started") else None
        self.pending: dict = {}  # tool calls in the log still waiting for their result step, by its index

    def locate(self, session_id: str) -> Path | None:
        return agy.transcript_file(session_id)

    def hook(self, data: dict) -> dict | None:
        path = Path(data["transcriptPath"]) if data.get("transcriptPath") else self.transcript
        trigger = None
        if data.get("hookEventName") == "PreInvocation" and not data.get("invocationNum") and path:
            trigger = agy.find_step(path, int(data.get("initialNumSteps") or 0) - 1)
        return agy.hook_event(data, trigger)

    async def boot(self) -> bool:
        """Wait for its prompt line with nothing running, trusting a new lab's folder first (agy asks once per folder;
        the highlighted answer is Yes)."""
        end, trusted, tries = time.monotonic() + BOOT_WAIT, 0.0, 0
        while time.monotonic() < end and self.alive:
            await asyncio.sleep(0.3)
            bottom = self.text(10)
            if "? for shortcuts" in bottom and "esc to cancel" not in bottom:
                await asyncio.sleep(0.8)
                self.ready.set()
                return True
            # the question stays on screen once answered, until the prompt comes up below it
            if "> Yes, I trust this folder" in self.text() and tries < 3 and time.monotonic() - trusted > 5:
                trusted, tries = time.monotonic(), tries + 1
                self.write(b"\r")
        return False

    def still_typed(self, text: str) -> bool:
        return "[Pasted" in self.text(16) or super().still_typed(text)

    def interrupted(self, turn: Turn) -> bool:
        """Esc ended the turn (pressed in the terminal or sent by Principal): agy says so on screen, no hook comes.
        The note goes away with the next message."""
        return time.time() - turn.started > 3 and "Interrupted · What should" in self.text(16)

    def read_new(self, turn: Turn) -> list[dict]:
        """Steps logged since the turn was last read, as print mode's stream-json events, up to the next message."""
        if self.transcript is None:
            self.transcript = agy.transcript_file(self.session_id)
        if turn.closed:
            return []
        try:
            with open(self.transcript, "rb") as f:
                f.seek(turn.pos)
                chunk = f.read()
        except OSError:
            return []
        out = []
        for raw in chunk.split(b"\n")[:-1]:
            try:
                d = json.loads(raw)
            except ValueError:
                turn.pos += len(raw) + 1
                continue
            if d.get("type") == "USER_INPUT":
                if turn.inputs:  # the next message's: it belongs to the next turn
                    turn.closed = True
                    break
                turn.inputs += 1
            turn.pos += len(raw) + 1
            out += agy.step_events(d, self.pending)
        return out

    def record(self, ev: dict, turn: Turn):
        agy.record_event(ev, turn.texts, turn.actions)

    @staticmethod
    def held(spec: dict, ours: set[int]) -> int | None:
        """pid of a Gemini you opened yourself on this conversation (`agy --conversation <id>` in a terminal of your own).
        Principal's own one-off process (stream-json) does not count."""
        return _cli_on(spec, ours, b"agy", b"stream-json")


def _cli_on(spec: dict, ours: set[int], name: bytes, skip: bytes) -> int | None:
    """pid of a `name` process on this session that Principal did not start (nor one of its own runs, `skip`)."""
    if not spec.get("started"):
        return None
    sid = spec["session_id"].encode()
    for d in Path("/proc").iterdir():
        if not d.name.isdigit() or int(d.name) in ours:
            continue
        try:
            argv = (d / "cmdline").read_bytes().split(b"\0")
            ppid = int((d / "stat").read_text().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            continue
        if ppid in ours or not argv or sid not in argv or skip in argv:
            continue
        # a Python CLI (Kimi) runs as `python …/bin/kimi …`: look at the first two words
        if any(a.rsplit(b"/", 1)[-1] == name for a in argv[:2]):
            return int(d.name)
    return None


CONSOLE = {"claude": Console, "deepseek": Console, "codex": CodexConsole, "kimi": KimiConsole, "agy": AgyConsole}


class _Interrupt:
    """Stands in for a process in SessionManager.procs: stopping the turn presses Esc in the terminal."""

    def __init__(self, c: Console, turn: Turn):
        self.c, self.turn = c, turn

    @property
    def returncode(self):
        return 0 if self.turn.end.done() else None

    def terminate(self):
        self.c.write(b"\x1b")

        def give_up():  # no Stop hook follows an interrupt
            self.turn.finish("cancel")
            if self.c.turn is self.turn:
                self.c.set_turn(None)
        asyncio.get_running_loop().call_later(3, give_up)


class Consoles:
    def __init__(self, bus, sessions, approvals, adapters: dict):
        self.bus = bus
        self.sessions = sessions
        self.approvals = approvals
        self.adapters = adapters
        self.live: dict[str, Console] = {}
        self.clients: dict[str, set[asyncio.Queue]] = {}
        self.notes: dict[str, dict] = {}    # why a wanted terminal is not up: held | failed | stopped
        self.crashes: dict[str, list[float]] = {}
        self.locks: dict[str, asyncio.Lock] = {}
        self.starting: dict[str, asyncio.Task] = {}
        self._shown: dict[str, dict] = {}
        self.active: dict[str, float] = {}  # when a terminal opened when needed last had something to do
        self.settings = write_settings()
        self.labs = None  # core.labs.Labs, set in main: what you type in a lab role's terminal goes in its feed
        sessions.consoles = self

    # ---- which roles, and how they are doing ----
    def capable(self, key: str) -> bool:
        """Its CLI can run in a terminal here: its turns go into one, opened when needed."""
        if os.environ.get("PRINCIPAL_HEADLESS"):  # tests: no terminals, every turn is one run of the CLI
            return False
        return (self.sessions.specs.get(key) or {}).get("provider") in PROVIDERS

    def wanted(self, key: str) -> bool:
        """Kept open all the time (常开), not only when needed."""
        if not self.capable(key):
            return False
        on = self.sessions.specs[key].get("console")
        return default_on(key) if on is None else bool(on)

    def touch(self, key: str):
        self.active[key] = time.monotonic()

    def running(self, key: str) -> bool:
        c = self.live.get(key)
        return bool(c and c.alive)

    def info(self, key: str) -> dict:
        spec = self.sessions.specs.get(key) or {}
        c = self.live.get(key)
        note = self.notes.get(key) or {}
        if c and c.alive:
            state = "busy" if c.busy else "ready" if c.ready.is_set() else "starting"
        else:
            state = note.get("state", "off")
        return {"capable": self.capable(key), "enabled": self.wanted(key), "state": state,
                "error": note.get("error") if state == note.get("state") else None}

    def publish(self, key: str):
        info = self.info(key)
        if self._shown.get(key) != info:
            self._shown[key] = info
            self.bus.publish("console", key=key, console=info)

    # ---- starting and stopping ----
    async def ensure(self, key: str, *, force: bool = False) -> Console | None:
        """The role's terminal, ready for a message: started, or restarted with new settings, if needed."""
        async with self.locks.setdefault(key, asyncio.Lock()):
            spec = self.sessions.specs.get(key)
            if not spec or spec.get("provider") not in PROVIDERS:
                return None
            c = self.live.get(key)
            if c and c.alive and signature(spec) != c.sig and not c.busy:
                await self._stop(c)
                c = None
            if c and c.alive:
                return c if c.ready.is_set() else None
            note = self.notes.get(key, {})
            if not force and note.get("state") == "failed" and time.time() - note.get("ts", 0) < 600:
                return None
            pid = CONSOLE[spec["provider"]].held(spec, {x.pid for x in self.live.values()})
            if pid:
                self.notes[key] = {"state": "held", "error": f"这个会话正开在你自己的终端里（进程 {pid}）。"
                                                             "那边关掉后，这里会自动接上。"}
                self.publish(key)
                return None
            return await self._start(key, spec)

    async def _start(self, key: str, spec: dict) -> Console | None:
        adapter = self.adapters[spec["provider"]]
        if release := getattr(adapter, "release", None):  # agy: its one-off process for this role, kept warm
            release(key)
        c = CONSOLE[spec["provider"]](key, spec, self._broadcast, self._exited)
        env = clean_env({"LAB_SESSION_KEY": key, "PRINCIPAL_CONSOLE": c.cid, "TERM": "xterm-256color",
                         "COLORTERM": "truecolor", "PATH": f"{BIN_DIR}:{clean_env().get('PATH', '')}",
                         **adapter.extra_env(spec)})
        env.pop("LAB_CALL_CHAIN", None)  # core knows who is waiting on whom (see server lab commands)
        if "UTF-8" not in env.get("LANG", "").upper():
            env["LANG"] = "C.UTF-8"
        self.notes.pop(key, None)
        try:
            # a read-only role's CLI runs where its lab folder cannot be written (core/sandbox.py)
            c.start(sandbox.wrap(adapter.build_cmd(spec, interactive=True, settings=self.settings), spec), env, spec["cwd"])
        except OSError as e:
            self.notes[key] = {"state": "failed", "error": f"启动失败：{e}", "ts": time.time()}
            self.publish(key)
            return None
        self.live[key] = c
        self.touch(key)
        self._broadcast(key, b"\x1bc")  # open terminal tabs start over with the new process
        self.publish(key)
        log.info("%s: terminal started (pid %s)", key, c.pid)
        if await c.boot():
            self.publish(key)
            return c
        tail = "\n".join(line for line in c.text().splitlines() if line.strip())[-600:]
        await self._stop(c)
        self.notes[key] = {"state": "failed", "ts": time.time(),
                           "error": f"启动后一直没等到输入框，可能卡在某个确认上。终端最后显示：\n{tail}"}
        self.publish(key)
        return None

    async def _stop(self, c: Console):
        c.terminate()
        try:
            await asyncio.wait_for(asyncio.shield(c.waiter), 6)
        except asyncio.TimeoutError:
            c.kill()
            await c.waiter
        if self.live.get(c.key) is c:
            del self.live[c.key]

    async def stop(self, key: str):
        if c := self.live.get(key):
            await self._stop(c)
        self.publish(key)

    def _exited(self, c: Console, code: int):
        if self.live.get(c.key) is not c:
            return
        del self.live[c.key]
        key = c.key
        if self.sessions.external.get(key):
            self.sessions.console_idle(key)
        if not c.stopping:
            log.warning("%s: terminal exited with %s", key, code)
            self._broadcast(key, f"\r\n\x1b[2m[Principal] {c.cli} 已退出（退出码 {code}）\x1b[0m\r\n".encode())
            if code == 0:  # /exit typed in it: open again for the next message, or from the terminal tab
                self.notes[key] = {"state": "stopped", "error": f"终端里的 {c.cli} 已退出。下一条消息会重新打开它。"}
            else:
                recent = [t for t in self.crashes.get(key, []) if time.time() - t < 600] + [time.time()]
                self.crashes[key] = recent
                if len(recent) >= 3:
                    self.notes[key] = {"state": "failed", "ts": time.time(),
                                       "error": f"终端 10 分钟内意外退出了 {len(recent)} 次（最后退出码 {code}），先停下。"}
        self.publish(key)

    async def run_forever(self):
        """Keep the wanted terminals up, restart them after settings changes, stop the unwanted ones."""
        await asyncio.sleep(1)
        while True:
            for key in list(self.sessions.specs):
                try:
                    await self._tend(key)
                except Exception:
                    log.exception("tending the terminal of %s failed", key)
            for key in [k for k in self.live if k not in self.sessions.specs]:  # role removed
                await self.stop(key)
            await asyncio.sleep(3)

    async def _tend(self, key: str):
        c = self.live.get(key)
        busy_starting = key in self.starting and not self.starting[key].done()
        if c and c.alive:
            idle = c.ready.is_set() and not c.busy
            if idle and signature(self.sessions.specs[key]) != c.sig:
                log.info("%s: settings changed, restarting the terminal", key)
                await self._stop(c)
            elif idle and not self.wanted(key) and not self.clients.get(key) \
                    and time.monotonic() - self.active.get(key, 0) > LINGER:
                log.info("%s: nobody needs the terminal now, closing it", key)
                await self._stop(c)
            else:
                self._check_lost(c)
                self._check_dialog(c)
            self.publish(key)
            return
        if not self.wanted(key):
            if not self.clients.get(key) and self.notes.get(key, {}).get("state") in ("held", "failed", "stopped"):
                self.notes.pop(key, None)
            self.publish(key)
            return
        if busy_starting or self.notes.get(key, {}).get("state") == "stopped":
            return
        self.starting[key] = asyncio.create_task(self.ensure(key))

    def _check_lost(self, c: Console):
        """A turn of yours or a scheduled one whose end was never reported (stopped with Esc in the terminal: no
        Stop hook follows). Principal's own turns notice the interrupt in the session file (see _follow)."""
        t = c.turn
        if t and t.source != "principal" and c.interrupted(t):
            log.info("%s: the turn was stopped in the terminal", c.key)
            t.finish("cancel")
            c.set_turn(None)
            self.sessions.console_idle(c.key)
            return
        if not t or t.source == "principal" or time.time() - t.started < 30:
            return
        if c.transcript is None:
            return
        if (status := c.own_status()) is not None:  # Claude Code says so itself: trust that over the file
            if status != "idle":
                return
        try:
            quiet = time.time() - c.transcript.stat().st_mtime
        except OSError:
            return
        # without its word: a quiet file whose last line ends the turn (long tools, compaction and big files can mislead)
        if quiet > 30 and (status == "idle" or not busy_elsewhere(c.provider, c.transcript)):
            log.info("%s: the turn ended without a Stop hook", c.key)
            t.finish("lost")
            c.set_turn(None)
            if t.source != "principal":
                self.sessions.console_idle(c.key)

    def _check_dialog(self, c: Console):
        """Claude Code asks some things in the terminal without a PermissionRequest hook (edits under ~/.claude,
        for one). In a turn that did not come from the terminal nobody is there to answer, so: a "Do you want to"
        question goes to the APP and your chat app like any approval; any other menu left open is cancelled."""
        t = c.turn
        if not t or t.source == "terminal" or c.asking or not c.menus:
            c.dialog_seen = None
            return
        bottom = c.text(18)
        if not re.search(r"^\s*❯\s*1\.", bottom, re.M) or "Esc to cancel" not in bottom:
            c.dialog_seen = None
            return
        if c.dialog_seen is None or c.dialog_seen[0] != bottom:
            c.dialog_seen = (bottom, time.monotonic())
        if "Do you want to" in bottom:
            c.asking = True
            asyncio.create_task(self._ask_dialog(c, t, bottom))
        elif time.monotonic() - c.dialog_seen[1] > 10:
            log.info("%s: closing a menu nobody can answer", c.key)
            c.write(b"\x1b")
            c.dialog_seen = None

    async def _ask_dialog(self, c: Console, t: Turn, screen: str):
        lines = [line.strip() for line in screen.splitlines() if line.strip() and not set(line.strip()) <= set("╌─━═")]
        start = max((i for i, line in enumerate(lines) if "Do you want to" in line), default=0)
        question = "\n".join(lines[max(0, start - 8):start + 1])
        spec = self.sessions.specs.get(c.key, {})
        info = {"session_key": c.key, "label": "终端里的确认", "command": question[:900],
                "cwd": spec.get("cwd", ""), "timeout": 600,
                "why": "终端里弹出了 Claude Code 自己的确认框。同意 = 选第一项（Yes），拒绝 = 取消。"}
        ask = asyncio.create_task(self.approvals.request(info))
        try:
            while not ask.done():  # answered in the terminal meanwhile: withdraw the question
                await asyncio.sleep(1)
                if "Do you want to" not in c.text(18) or c.turn is not t:
                    for aid, entry in list(self.approvals.pending.items()):
                        if entry["info"] is info:
                            self.approvals.resolve(aid, False, "terminal")
                    break
            ok, via = await ask
            if via != "terminal" and c.turn is t and "Do you want to" in c.text(18):
                c.write(b"\r" if ok else b"\x1b")
                await asyncio.sleep(1.5)
        finally:
            c.asking = False

    # ---- an interjection: typed in while its turn runs, as you would in the CLI ----
    def inject(self, key: str, text: str) -> str | None:
        """Type a message into a turn Principal is running; Claude Code hands it to the model at the next step.
        The id to follow it by, or None when it cannot go in now (no such turn, or a question is on screen)."""
        c = self.live.get(key)
        if not c or not c.alive or not c.inject_ok or c.turn is None or c.turn.source != "principal" \
                or not c.turn.taken.is_set() or c.expect is not None or c.asking or c.dialog_seen:
            return None
        text = typeable(text)
        s = _squash(text)
        q = Queued(secrets.token_hex(4), s[:60], s[-60:], principal=True)
        c.queued.append(q)

        async def type_in():
            async with c.typing:
                await c.type(text)
                await asyncio.sleep(0.3)
                c.write(b"\r")
        asyncio.create_task(type_in())
        log.info("%s: interjection typed into the running turn", key)
        return q.id

    # ---- a message from Principal (SessionManager calls this in place of the adapter) ----
    async def run_turn(self, spec: dict, prompt: str, on_event, on_proc, attach: bool = False) -> TurnResult:
        """attach: the message was already typed in as an interjection and Claude Code is running it as a turn of
        its own (Console.next_turn); follow that turn instead of typing anything."""
        key = spec["key"]
        c = await self.ensure(key)  # one that failed to start is retried from its tab, not on every message
        if c is None:  # held by your own terminal, or would not start: a one-off run as before
            return await self.adapters[spec["provider"]].run_turn(spec, prompt, on_event, on_proc)
        if attach and c.next_turn is not None:
            turn, c.next_turn = c.next_turn, None
            on_proc(_Interrupt(c, turn))
            return await self._finish_turn(c, turn, on_event)
        while c.busy and c.alive:  # a turn of yours or a scheduled one is running in it
            on_event({"type": "principal_wait_external"})
            try:
                await asyncio.wait_for(c.idle.wait(), 2)
            except asyncio.TimeoutError:
                pass
        turn = await c.submit(prompt)
        on_proc(_Interrupt(c, turn))
        deadline, retried, working = time.monotonic() + TAKE_WAIT, False, 0.0
        while not turn.taken.is_set() and not turn.end.done():
            if c.turn is not None:  # another turn got in first; Claude Code sends ours after it
                deadline = time.monotonic() + TAKE_WAIT
            elif time.monotonic() > deadline:
                begun = c.begun(turn)
                if begun and begun[0] == "ended":
                    log.info("%s: the turn ended before %s reported taking the message: %s", key, c.cli, begun[1])
                    turn.finish(begun[1], begun[2])
                elif begun and (not working or time.monotonic() - working < COMPACT_WAIT):
                    if not working:  # it is on it (compacting a full context first): wait, the terminal stays up
                        working = time.monotonic()
                        log.info("%s: %s began on the message before reporting it (compacting first?)", key, c.cli)
                        on_event({"type": "principal_compacting", "cli": c.cli})
                    deadline = time.monotonic() + 2
                elif not retried and c.still_typed(prompt):  # Enter went to a menu that popped up while typing
                    c.write(b"\r")
                    retried, deadline = True, time.monotonic() + 10
                else:
                    turn.finish("untaken")
            await asyncio.sleep(0.3)
        if turn.end.done() and c.expect is turn:  # never taken (or stopped by you first): the terminal is free again
            c.expect = None
        return await self._finish_turn(c, turn, on_event)

    async def _finish_turn(self, c: Console, turn: Turn, on_event) -> TurnResult:
        reader = asyncio.create_task(self._follow(c, turn, on_event))
        kind, data = await turn.end
        self.touch(c.key)
        await asyncio.sleep(0.4)  # the last lines of the session file
        reader.cancel()
        for d in c.read_new(turn):
            on_event(d)
            c.record(d, turn)
        if c.next_turn is not None and turn.carried:  # Claude Code's own next turn begins after this one's end
            c.next_turn.pos, c.next_turn.skip_end = turn.pos, not turn.closed
        rec = {"texts": turn.texts, "actions": list(turn.actions.values()),
               "progressed": bool(turn.texts or turn.actions), "absorbed": turn.absorbed, "carried": turn.carried}
        if kind == "stop" or (kind == "lost" and turn.texts):
            text = (data or {}).get("last_assistant_message") or (turn.texts[-1] if turn.texts else "")
            return TurnResult(True, text, c.session_id, extra=rec)
        if kind == "cancel":
            return TurnResult(False, "", c.session_id, error="你叫停了这一轮。", extra={**rec, "cancelled": True})
        error = {
            "fail": lambda: " · ".join(str(x) for x in ((data or {}).get("error"), (data or {}).get("error_details"),
                                                         (data or {}).get("error_message")) if x),
            "exit": lambda: f"终端里的 {c.cli} 退出了（退出码 {data}）",
            "untaken": lambda: "消息没能送进终端（可能有个确认框挡着）。打开 APP 里这个岗位的终端看看。",
            "lost": lambda: "这一轮在终端里被中断了。",
        }[kind]()
        return TurnResult(False, "", c.session_id, error=error or "出错了", extra=rec)

    async def _follow(self, c: Console, turn: Turn, on_event):
        """Stream the turn to the APP as it is written (session-file lines have the shape of stream-json)."""
        await turn.taken.wait()
        while not turn.end.done():
            for d in c.read_new(turn):
                on_event(d)
                c.record(d, turn)
                content = (d.get("message") or {}).get("content")
                text = content if isinstance(content, str) else " ".join(
                    x.get("text", "") for x in content or [] if isinstance(x, dict) and x.get("type") == "text")
                if d.get("type") == "user" and text.startswith("[Request interrupted"):  # Esc in the terminal
                    turn.finish("cancel")
                    if c.turn is turn:
                        c.set_turn(None)
            if turn.taken.is_set() and c.interrupted(turn) and not turn.end.done():  # agy: only its screen says so
                log.info("%s: the turn was stopped in the terminal", c.key)
                turn.finish("cancel")
                if c.turn is turn:
                    c.set_turn(None)
            try:
                quiet = time.time() - c.transcript.stat().st_mtime
            except (OSError, AttributeError):
                quiet = 0
            # Codex: its file has the end (or an error, then nothing more) but no hook came
            if turn.outcome and (turn.closed or quiet > 10) and not turn.end.done():
                await asyncio.sleep(2)
                if not turn.end.done():
                    log.info("%s: the turn ended without its hook (%s)", c.key, turn.outcome[0])
                    turn.finish(*turn.outcome)
                    if c.turn is turn:
                        c.set_turn(None)
            await asyncio.sleep(0.4)

    # ---- what the terminal's hooks report ----
    async def on_hook(self, key: str, cid: str, data: dict) -> dict:
        c = self.live.get(key)
        if not c or c.cid != cid:
            return {}
        data = c.hook(data)
        if data is None:
            return {}
        event = data.get("hook_event_name")
        if event == "SessionStart":
            sid = data.get("session_id")
            if data.get("transcript_path"):
                c.transcript = Path(data["transcript_path"])
            elif sid and (found := c.locate(sid)):
                c.transcript = found
            if sid and sid != c.session_id and not self.sessions.specs[key].get("started"):
                # Codex names a new session only with its first message: the same person, now with its real id
                self.sessions.adopt_id(key, sid)
                c.session_id = sid
                c.sig = signature(self.sessions.specs[key])
            elif sid and sid != c.session_id:  # /clear or /resume typed in the terminal
                old = {**self.sessions.specs[key], "session_id": c.session_id, "started": True}
                c.session_id = sid
                self.sessions.follow_console(key, sid, data.get("source") or "")
                c.sig = signature(self.sessions.specs[key])
                if data.get("source") == "clear":  # a new person: the one who left still writes a handover
                    asyncio.create_task(self._handover_after_clear(key, old))
            c.hooked.set()
        elif event == "UserPromptSubmit" and c.turn is not None and not c.inject_ok:
            # Codex: typed while a turn runs steers that turn (same turn id); a new id means the old one ended unseen
            if data.get("turn_id") and data["turn_id"] != c.turn.tid:
                old = c.turn
                c.set_turn(None)
                old.finish("lost")
                return await self.on_hook(key, cid, data)
            return {}
        elif event == "UserPromptSubmit" and c.turn is not None and c.expect is None:
            # typed while a turn runs (an interjection, or you in the terminal): Claude Code queues it for the model
            prompt = hook_prompt(data)
            q = next((q for q in c.queued if q.principal and not q.confirmed and q.matches(prompt)), None)
            if q is None:
                s = _squash(prompt)
                q = Queued(secrets.token_hex(4), s[:60], s[-60:], principal=False)
                c.queued.append(q)
                log.info("%s: typed in the terminal during a turn, queued: %r", key, prompt[:120])
            q.confirmed = True
            return {}
        elif event == "UserPromptSubmit":
            prompt = hook_prompt(data)
            t = c.expect
            if t and (t.matches(prompt) or (not prompt and not c.prompt_in_hook)):
                c.expect = None
                t.pos = min(t.pos, c.size())
            else:
                auto = data.get("source") not in (None, "user") or prompt.lstrip().startswith("<task-notification>")
                t = Turn("auto" if auto else "terminal", pos=c.size())  # a finished background task wakes it too
                self.sessions.console_busy(key, t.source)
                if t.source == "terminal" and self.labs and prompt and not prompt.lstrip().startswith("/"):
                    self.labs.terminal_prompt(key, prompt)
                log.info("%s: a turn Principal did not type (%s)%s: %r", key, t.source,
                         ", while waiting for its own" if c.expect else "", prompt[:120])
            t.tid = data.get("turn_id") or ""
            t.taken.set()
            c.set_turn(t)
        elif event == "Interrupt":  # Codex: Esc ended the turn
            t = c.turn
            c.set_turn(None)
            self.touch(key)
            if t:
                t.finish("cancel")
                if t.source != "principal":
                    self.sessions.console_idle(key)
        elif event in ("Stop", "StopFailure"):
            t = c.turn
            c.set_turn(None)
            self.touch(key)
            if t and t.taken.is_set():
                c.scan_queue(t.pos)  # interjections it took that the reader has not reached yet
            left = [q for q in c.queued if q.confirmed and not q.consumed] if event == "Stop" else []
            if t:
                t.absorbed = [q.id for q in c.queued if q.principal and q.consumed]
                t.carried = [q.id for q in left if q.principal]
            c.queued, nxt = [], None
            if left:  # Claude Code goes straight on with what is still queued, as a turn of its own
                nxt = Turn("principal" if any(q.principal for q in left) else "terminal", pos=t.pos if t else c.size())
                nxt.taken.set()
                c.set_turn(nxt)
                c.next_turn = nxt if nxt.source == "principal" else None
                log.info("%s: %d queued message(s) run as the next turn", key, len(left))
            if t:
                t.finish("stop" if event == "Stop" else "fail", data)
            was_yours = t is not None and t.source != "principal"
            now_yours = nxt is not None and nxt.source != "principal"
            if was_yours and not now_yours:
                self.sessions.console_idle(key)
            elif now_yours and not was_yours:
                self.sessions.console_busy(key, "terminal")
        elif event == "PermissionRequest":
            return await self._permission(c, data)
        elif event == "PreToolUse":  # what it is doing right now, for the APP (the secretary's look, the activity line)
            self.sessions.emit(key, {
                "type": "principal_tool", "name": data.get("tool_name") or "", "input": data.get("tool_input") or {},
                "id": data.get("tool_use_id") or ""})
            return {}
        self.publish(key)
        return {}

    async def _handover_after_clear(self, key: str, old: dict):
        """/clear typed in the terminal replaced the person; ask the one who left (its session is no longer the
        terminal's, so a one-off run can resume it) for a handover the newcomer reads with its next message."""
        from core.sessions import HANDOFF
        try:
            r = await self.adapters[old["provider"]].run_turn(old, HANDOFF.format(to="一位新同事（同一个岗位）"),
                                                             on_event=lambda e: None, on_proc=lambda p: None)
        except Exception:
            log.exception("%s: handover after /clear failed", key)
            return
        if r.ok and r.text.strip() and key in self.sessions.specs:
            self.sessions.add_note(key, f"你是新上岗的。前任（/clear 之前的会话）留给你的交接摘要：\n{r.text.strip()}")
            spec = self.sessions.specs[key]
            self.sessions._append(key, {"role": "system", "ts": time.time(), "session_id": spec["session_id"],
                                        "text": "前任写好了交接摘要，新人收到下一条消息时会先读到。"})
            self.sessions.bus.publish("history_changed", key=key)

    async def _permission(self, c: Console, data: dict) -> dict:
        t = c.turn
        log.info("%s: permission asked for %s during a %s turn", c.key, data.get("tool_name"), t.source if t else "no")
        if t is not None and t.source == "terminal":
            return {}  # you are at the terminal: Claude Code asks you there
        tool = data.get("tool_name") or ""
        if tool == "AskUserQuestion":
            return _decision(False, "现在没人在终端前。把问题直接写进回复里，用户会在手机（Telegram / 飞书）或 APP 里回答。")
        if not _sensitive(data.get("tool_input")):  # its own call (a README outside the project, say): not yours to judge
            log.info("%s: allowed %s without asking you", c.key, tool)
            return _decision(True)
        spec = self.sessions.specs.get(c.key, {})
        c.asking = True  # its menu may be on screen meanwhile: not a second question
        try:
            ok, via = await self.approvals.request({
                "session_key": c.key, "label": f"使用工具 {tool}", "command": _tool_text(tool, data.get("tool_input")),
                "cwd": spec.get("cwd", ""), "why": f"它要用 {tool} 动一个敏感文件（登录、密钥、系统或 Principal 自身的设置）。",
                "timeout": 600})
        finally:
            c.asking = False
        return _decision(ok, "用户没有同意。" if via != "timeout" else "10 分钟内没人回应，按拒绝处理。")

    # ---- terminal tabs in the APP ----
    def _broadcast(self, key: str, data: bytes | dict):
        """Output (bytes) to every open tab of this terminal; a dict goes as a text frame (its size, say)."""
        for q in list(self.clients.get(key, ())):
            try:
                q.put_nowait(data)
            except asyncio.QueueFull:
                pass

    async def attach(self, key: str, sock):
        """One terminal tab: output out, keystrokes and size in."""
        q: asyncio.Queue = asyncio.Queue(maxsize=5000)
        self.clients.setdefault(key, set()).add(q)
        self.touch(key)
        if (c := self.live.get(key)) and c.alive:
            await sock.send_bytes(c.replay())
            await sock.send_text(json.dumps({"type": "size", "cols": c.cols, "rows": c.rows}))
        elif self.capable(key) and self.notes.get(key, {}).get("state") not in ("held", "failed") \
                and not (key in self.starting and not self.starting[key].done()):
            self.starting[key] = asyncio.create_task(self.ensure(key))  # opening the tab is asking for it

        async def pump():
            while True:
                item = await q.get()
                await (sock.send_bytes(item) if isinstance(item, bytes) else sock.send_text(json.dumps(item)))

        async def listen():
            while True:
                msg = await sock.receive()
                if msg["type"] == "websocket.disconnect":
                    return
                try:
                    m = json.loads(msg.get("text") or "{}")
                except ValueError:
                    continue
                c = self.live.get(key)
                if m.get("type") == "input" and c:
                    c.write(ANSWERS.sub(b"", str(m.get("data", "")).encode()))
                elif m.get("type") == "resize" and c:
                    if not c.resize(m.get("cols", COLS), m.get("rows", ROWS)) and m.get("redraw"):
                        c.resize(c.cols, c.rows - 1)  # same size: nudge it so it draws the whole screen afresh
                        await asyncio.sleep(0.08)
                        c.resize(c.cols, c.rows + 1)
                    # every tab learns the size the CLI now draws at; one that shows a different size says so
                    self._broadcast(key, {"type": "size", "cols": c.cols, "rows": c.rows})
                elif m.get("type") == "start":
                    self.notes.pop(key, None)
                    self.starting[key] = asyncio.create_task(self.ensure(key, force=True))

        tasks = [asyncio.create_task(pump()), asyncio.create_task(listen())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        except asyncio.CancelledError:
            pass
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            self.clients.get(key, set()).discard(q)
            self.touch(key)

    async def shutdown(self):
        await asyncio.gather(*(self._stop(c) for c in list(self.live.values())), return_exceptions=True)
