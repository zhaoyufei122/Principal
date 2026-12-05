"""Read-only roles (复核) under the system sandbox.

Every vendor's CLI has its own idea of "read-only": Codex has a real sandbox, Claude Code and Antigravity a plan
mode, Kimi only hooks on its two file tools (a shell command that writes is not stopped by those). Here the lab
folder is mounted read-only for the whole CLI process and everything it starts, with bubblewrap: whatever tool or
command it uses, the kernel refuses the write. The CLI's own read-only setting stays on as well.

Everything else on the machine is left as it is (its home with the CLI's own state and session files, /tmp, devices,
the network), so the CLI runs as usual and `lab` commands still reach core. What a link inside the lab folder points
to outside it is not covered.

What core runs for such a role goes the same way, or the role could write through core: a background run (`lab run`),
a command on this computer as a device (`lab res run`), a file fetched from a device (`lab res get`).

Not for Codex: its own sandbox already keeps a read-only role from writing, and it sets up namespaces of its own.
bubblewrap needs unprivileged user namespaces. Where it cannot run (not installed, or the system forbids it), roles
start as before and the APP says so.
"""

import logging
import os
import re
import shutil
import subprocess
from pathlib import Path

from core.config import DATA

log = logging.getLogger("sandbox")

WRAPPED = {"claude", "deepseek", "agy", "kimi"}
enabled = True   # config.json "reviewer_sandbox": false turns it off (core/main.py)
_state: dict | None = None


def check(again: bool = False) -> dict:
    """Can bubblewrap do it on this machine? {"ok", "version", "error"}; tried once, with a harmless command."""
    global _state
    if _state is not None and not again:
        return _state
    exe = shutil.which("bwrap")
    state = {"ok": False, "version": "", "error": ""}
    if not enabled or os.environ.get("PRINCIPAL_NO_SANDBOX"):
        state["error"] = "在 config.json 里关掉了"
    elif not exe:
        state["error"] = "没有安装 bubblewrap（Ubuntu：sudo apt install bubblewrap）"
    else:
        try:
            v = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=5).stdout
            state["version"] = (re.search(r"\d+(?:\.\d+)+", v) or [""])[0]
            r = subprocess.run([exe, "--dev-bind", "/", "/", "--ro-bind", "/usr", "/usr", "--die-with-parent", "/bin/true"],
                               capture_output=True, text=True, timeout=10)
            state["ok"] = r.returncode == 0
            if not state["ok"]:
                state["error"] = (r.stderr.strip().splitlines() or [f"退出码 {r.returncode}"])[-1][:200]
        except (OSError, subprocess.TimeoutExpired) as e:
            state["error"] = str(e)[:200]
    if state["ok"]:
        log.info("read-only roles run under bubblewrap %s", state["version"])
    else:
        log.warning("no system sandbox for read-only roles: %s", state["error"])
    _state = state
    return state


def _folder(spec: dict, whoever: bool = False) -> str | None:
    """The folder to close to this role, if it is one that runs under the sandbox here."""
    if spec.get("permission") != "read" or not (whoever or spec.get("provider") in WRAPPED) or not spec.get("cwd") \
            or not check()["ok"]:
        return None
    folder = os.path.realpath(spec["cwd"])
    # a folder that holds the CLI's own state (your home, or all of the disk) cannot be closed to it
    if not os.path.isdir(folder) or _inside(os.path.realpath(Path.home()), folder):
        return None
    return folder


def applies(spec: dict) -> bool:
    return _folder(spec) is not None


def wrap(cmd: list[str], spec: dict, cwd: str | None = None, whoever: bool = False) -> list[str]:
    """The command as it is started: for a read-only role, inside a sandbox where its lab folder cannot be written.
    `whoever`: a command core runs for the role (`lab run`, a command on this computer as a device, a download),
    which is closed in the same way whatever CLI the role itself is; `cwd`: where that command runs."""
    folder = _folder(spec, whoever)
    if folder is None:
        return cmd
    keep = []  # Principal's own files stay writable where the lab folder holds them (hooks, Kimi's home)
    if _inside(data := os.path.realpath(DATA), folder):
        keep = ["--bind", data, data]
    return [shutil.which("bwrap"), "--dev-bind", "/", "/", "--ro-bind", folder, folder, *keep, "--die-with-parent",
            "--chdir", cwd or spec["cwd"], "--", *cmd]


def _inside(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def cli_pid(pid: int) -> int:
    """The pid of the CLI itself, which is what it registers and locks its session under: under the sandbox that is
    the only child of the process core started (bubblewrap stays as its parent); otherwise that process."""
    try:
        if Path(f"/proc/{pid}/comm").read_text().strip() != "bwrap":
            return pid
        kids = Path(f"/proc/{pid}/task/{pid}/children").read_text().split()
        return int(kids[0]) if kids else pid
    except (OSError, ValueError):
        return pid
