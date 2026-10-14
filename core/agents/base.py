"""Common interface for agent CLIs: one call = one turn in a persistent session."""

import asyncio
import ctypes
import os
import signal
from dataclasses import dataclass, field


@dataclass
class TurnResult:
    ok: bool
    text: str
    session_id: str | None = None
    error: str | None = None
    usage: dict | None = None  # provider-specific rate-limit info seen during the turn
    extra: dict = field(default_factory=dict)


def die_with_parent():
    # Linux: the agent process gets SIGTERM if core dies, so closing the APP never leaves agents running.
    try:
        ctypes.CDLL("libc.so.6").prctl(1, signal.SIGTERM)  # PR_SET_PDEATHSIG
    except OSError:
        pass


def clean_env(extra: dict | None = None) -> dict:
    """Environment for an agent CLI: drop markers of any Claude Code session core itself runs under."""
    env = {k: v for k, v in os.environ.items()
           if not (k == "CLAUDECODE" or k.startswith("CLAUDE_CODE_"))}
    env.update(extra or {})
    return env


async def spawn(cmd: list[str], cwd: str, env: dict, stdin_text: str | None = None):
    proc = await asyncio.create_subprocess_exec(
        *cmd, cwd=cwd, env=env,
        stdin=asyncio.subprocess.PIPE if stdin_text is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        limit=16 * 1024 * 1024, preexec_fn=die_with_parent,
    )
    if stdin_text is not None:
        proc.stdin.write(stdin_text.encode())
        await proc.stdin.drain()
        proc.stdin.close()
    return proc


def session_title(text: str) -> str | None:
    """A readable title from a session's first prompt, skipping Principal's own briefing and source tags."""
    if "[/岗位说明]" in text:
        text = text.split("[/岗位说明]", 1)[1]
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith(("[", "<", "- ")):
            return line[:80]
    return None


class Adapter:
    provider = ""

    def list_sessions(self, cwd: str, limit: int = 30) -> list[dict]:
        """Existing sessions of this CLI in a folder, newest first: [{id, title, updated}]."""
        return []

    def extra_env(self, spec: dict) -> dict:
        """Environment its CLI needs besides Principal's own (see DeepSeekAdapter)."""
        return {}

    async def run_turn(self, spec: dict, prompt: str, on_event, on_proc) -> TurnResult:
        """spec: provider/model/effort/cwd/session_id/permission/add_dirs.
        on_event(dict) streams raw events to the UI; on_proc(proc) lets the manager cancel the turn."""
        raise NotImplementedError
