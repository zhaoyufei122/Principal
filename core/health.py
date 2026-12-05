"""Are the vendors' command-line tools still the ones Principal knows how to drive?

Principal starts each vendor's own CLI with a handful of options and reads what it prints. When a CLI updates and
renames an option, the first sign used to be a turn that failed. Here every installed CLI is asked for its version
and its help text (no model is called, nothing is spent), and each option Principal passes must still be listed.
The answers are remembered per executable (path, size, time of change), so a CLI is asked again only after it was
updated, or once a day. The APP shows the result next to the phone and background status; a problem is also logged
as a warning, so it goes into a feedback report.
"""

import asyncio
import logging
import os
import re
import shutil
import time
from pathlib import Path

from core.agents.base import clean_env
from core.config import DATA, read_json, write_json

log = logging.getLogger("health")

FILE = DATA / "cli_health.json"
NAMES = {"claude": "Claude Code", "codex": "Codex", "agy": "Antigravity", "kimi": "Kimi CLI"}
ELSEWHERE = {"kimi": ".kimi-code/bin/kimi"}  # where a CLI lives when it is not on PATH (the others: ~/.local/bin)
# What the adapters pass (core/agents/*.py, core/commands.py, core/providers.py), under the help that must list it.
NEEDS: dict[str, list[tuple[tuple[str, ...], tuple[str, ...]]]] = {
    "claude": [(("--help",), ("--print", "--output-format", "--input-format", "--verbose", "--include-partial-messages",
                              "--model", "--effort", "--permission-mode", "--settings", "--add-dir", "--resume",
                              "--session-id", "--no-session-persistence"))],
    "codex": [(("--help",), ("--model", "--config", "--dangerously-bypass-hook-trust", "exec", "resume")),
              (("exec", "--help"), ("--json", "--skip-git-repo-check", "--model", "--config", "resume"))],
    "agy": [(("--help",), ("--dangerously-skip-permissions", "--model", "--mode", "--conversation", "--add-dir",
                           "--output-format", "--input-format", "--print"))],
    "kimi": [(("--help",), ("--model", "--auto", "--session", "--output-format", "--prompt"))],
}
AGAIN = 86400  # an executable that looks unchanged is still asked once a day (a wrapper script can stay the same)


def find(vendor: str) -> str | None:
    """The executable the adapters start (by their rule), or None when the CLI is not installed."""
    exe = shutil.which(vendor)
    if exe:
        return exe
    path = Path.home() / ELSEWHERE.get(vendor, f".local/bin/{vendor}")
    return str(path) if path.exists() else None


async def _ask(exe: str, *args: str) -> tuple[int, str]:
    try:
        proc = await asyncio.create_subprocess_exec(exe, *args, env=clean_env(), stdin=asyncio.subprocess.DEVNULL,
                                                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    except OSError as e:
        return 127, str(e)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), 30)
    except asyncio.TimeoutError:
        proc.kill()
        return 124, "30 秒内没有回答"
    return proc.returncode or 0, out.decode(errors="replace")


async def examine(vendor: str, exe: str) -> dict:
    """Ask one CLI who it is and whether it still takes what Principal passes."""
    code, out = await _ask(exe, "--version")
    version = re.search(r"\d+(?:\.\d+)+", out)
    result = {"version": version.group(0) if version else "", "missing": [], "error": ""}
    if code != 0:
        result["error"] = f"{vendor} --version 没有正常回答：{out.strip()[-200:] or code}"
        return result
    for args, options in NEEDS[vendor]:
        code, text = await _ask(exe, *args)
        if not text.strip() or code in (124, 127):
            result["error"] = f"{vendor} {' '.join(args)} 没有正常回答：{text.strip()[-200:] or code}"
            break
        result["missing"] += [o for o in options if o not in result["missing"]
                              and not re.search(rf"(?<![\w-]){re.escape(o)}(?![\w-])", text)]
    return result


def _sig(exe: str) -> list | None:
    try:
        st = os.stat(exe)
        return [os.path.realpath(exe), st.st_size, int(st.st_mtime)]
    except OSError:
        return None


class Health:
    def __init__(self, bus):
        self.bus = bus
        self.known: dict = read_json(FILE, {})  # vendor -> {"sig", "at", "version", "missing", "error"}
        self.state = self._rows()               # what the APP shows; until the first check, what was last found

    def _rows(self) -> list[dict]:
        rows = []
        for vendor, name in NAMES.items():
            exe = find(vendor)
            known = self.known.get(vendor) if exe else None
            if known and known.get("sig") != _sig(exe):
                known = None  # updated since: nothing is known about this one yet
            row = {"vendor": vendor, "name": name, "installed": bool(exe), "version": (known or {}).get("version", ""),
                   "missing": (known or {}).get("missing", []), "error": (known or {}).get("error", "")}
            rows.append({**row, "ok": not (row["missing"] or row["error"])})
        return rows

    async def check(self, force: bool = False) -> list[dict]:
        changed = False
        for vendor, name in NAMES.items():
            exe = find(vendor)
            if not exe:
                continue
            sig, known = _sig(exe), self.known.get(vendor)
            if not force and known and known.get("sig") == sig and time.time() - known.get("at", 0) < AGAIN:
                continue
            found = await examine(vendor, exe)
            self.known[vendor] = {"sig": sig, "at": time.time(), **found}
            changed = True
            if found["error"] or found["missing"]:
                log.warning("%s %s: %s", name, found["version"],
                            found["error"] or "its help no longer lists " + " ".join(found["missing"]))
            elif not known or known.get("version") != found["version"]:
                log.info("%s %s: takes every option Principal passes", name, found["version"])
        if changed:
            write_json(FILE, self.known)
        rows = self._rows()
        if rows != self.state:
            self.state = rows
            self.bus.publish("clis", clis=rows)
        return rows

    async def run_forever(self):
        await asyncio.sleep(8)  # not while everything is starting up
        while True:
            try:
                await self.check()
            except Exception:
                log.exception("the CLI check failed")
            await asyncio.sleep(1800)
