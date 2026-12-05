"""Updates and feedback through GitHub, without a website: the repository is the release channel.

A release is a git tag (v0.5.0); ordinary commits are never offered. Checking runs `git fetch --tags` (through
the proxy in config.json) and compares the newest tag with app/package.json's version. Updating fast-forwards
the checkout to that tag and runs ./install.sh --update; the APP then restarts. The tag carries its interface
already built (app/prebuilt/, tools/prebuilt.py), so updating needs no Node. A checkout with changes of your
own, or one that has gone its own way, is left alone and you are told how to update by hand.

Feedback opens a new GitHub issue with the version, system and recent warnings filled in (never conversations).
"""

import asyncio
import json
import logging
import os
import platform
import re
import shutil
import time
from pathlib import Path

from core.config import DATA, ROOT

log = logging.getLogger("update")

CHECK_EVERY = 6 * 3600
CLI_VERSION = {"claude": ["claude", "--version"], "codex": ["codex", "--version"], "agy": ["agy", "--version"],
               "kimi": ["kimi", "--version"]}


def current_version() -> str:
    try:
        return json.loads((ROOT / "app/package.json").read_text())["version"]
    except (OSError, ValueError, KeyError):
        return "0.0.0"


def _v(tag: str) -> tuple[int, ...] | None:
    m = re.fullmatch(r"v?(\d+)\.(\d+)(?:\.(\d+))?", tag.strip())
    return tuple(int(x or 0) for x in m.groups()) if m else None


def repo_url(remote: str) -> str | None:
    """git@github.com:owner/repo.git or https://github.com/owner/repo(.git) -> https://github.com/owner/repo"""
    m = re.search(r"github\.com[:/]([^/]+)/([^/]+?)(?:\.git)?/?$", remote.strip())
    return f"https://github.com/{m.group(1)}/{m.group(2)}" if m else None


def notes_since(changelog: str, current: tuple[int, ...]) -> str:
    """The CHANGELOG sections newer than what is installed."""
    out, keep = [], False
    for line in changelog.splitlines():
        if line.startswith("## "):
            m = re.match(r"## v?([\d.]+)", line)
            keep = bool(m and (_v(m.group(1)) or (0,)) > current)
        if keep:
            out.append(line)
    return "\n".join(out).strip()


# an SSH clone, or a fork kept private, needs your GitHub login; never sit waiting for a password nobody will type
GIT_ENV = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_SSH_COMMAND": "ssh -o BatchMode=yes -o ConnectTimeout=15"}


async def _run(*cmd: str, timeout: float = 60, cwd: Path = ROOT) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(*cmd, cwd=cwd, env=GIT_ENV, stdin=asyncio.subprocess.DEVNULL,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        return 124, "超时"
    return proc.returncode, out.decode(errors="replace")


class Updates:
    def __init__(self, bus):
        self.bus = bus
        self.last: dict | None = None
        self.applying = False
        self._clis: dict | None = None

    async def _remote(self) -> str | None:
        code, out = await _run("git", "remote", "get-url", "origin", timeout=10)
        return out.strip() if code == 0 else None

    async def check(self, force: bool = False) -> dict:
        if self.last and not force and time.time() - self.last["checked"] < CHECK_EVERY:
            return self.last
        cur = current_version()
        info = {"current": cur, "latest": cur, "newer": False, "notes": "", "repo": None, "checked": time.time(),
                "error": None}
        if not (ROOT / ".git").exists() or not shutil.which("git"):
            info["error"] = "这份 Principal 不是用 git 装的，没法自动更新。"
            return info
        remote = await self._remote()
        if not remote:
            info["error"] = "还没有设置 GitHub 仓库地址（git remote origin）。"
            return info
        info["repo"] = repo_url(remote)
        code, out = await _run("git", "fetch", "--tags", "--force", "--quiet", "origin", timeout=90)
        if code != 0:
            info["error"] = (f"连不上 GitHub：{out.strip()[-300:] or code}" + (
                "\nGitHub 没认出你：用 SSH 地址克隆的，要先在 GitHub 上加好 SSH key；"
                f"或者换成 HTTPS 地址（公开仓库不用登录）：git remote set-url origin {info['repo']}.git"
                if info["repo"] and re.search(r"Authentication|could not read Username|Permission denied", out) else ""))
            self.last = info
            return info
        _, tags = await _run("git", "tag", "--list", "v*", timeout=10)
        versions = sorted((v, t) for t in tags.split() if (v := _v(t)))
        mine = _v(cur) or (0,)
        if versions and versions[-1][0] > mine:
            latest = versions[-1][1]
            _, changelog = await _run("git", "show", f"{latest}:CHANGELOG.md", timeout=10)
            info.update(latest=latest.lstrip("v"), newer=True, tag=latest, notes=notes_since(changelog, mine))
        self.last = info
        if info["newer"]:
            self.bus.publish("update", info=info)
        return info

    async def apply(self) -> dict:
        """Move this checkout to the newest release and rebuild what changed. Never discards your changes."""
        if self.applying:
            return {"ok": False, "error": "已经在更新了。"}
        info = await self.check(force=True)
        if info.get("error") or not info["newer"]:
            return {"ok": False, "error": info.get("error") or "已经是最新版本。"}
        self.applying = True
        try:
            _, dirty = await _run("git", "status", "--porcelain", "--untracked-files=no", timeout=20)
            if dirty.strip():
                files = ", ".join(line[3:] for line in dirty.splitlines()[:8])
                return {"ok": False, "error": f"你改过这些文件：{files}。自动更新会覆盖它们，所以没动。"
                                              "先把改动挪走（git stash），或者手动更新：git pull && ./install.sh --update"}
            _, head = await _run("git", "symbolic-ref", "-q", "--short", "HEAD", timeout=10)
            tag = info["tag"]
            if head.strip():  # on a branch (a normal clone): move it forward to the release
                code, out = await _run("git", "merge", "--ff-only", "--quiet", tag, timeout=60)
            else:
                code, out = await _run("git", "checkout", "--quiet", "--detach", tag, timeout=60)
            if code != 0:
                return {"ok": False, "error": f"没法直接前进到 {tag}（你的本地提交和它分叉了）：{out.strip()[-300:]}"}
            code, out = await _run(str(ROOT / "install.sh"), "--update", timeout=1800)
            if code != 0:
                return {"ok": False, "error": f"代码已更新到 {tag}，但安装依赖时出错。终端里运行 ./install.sh --update 看看：\n"
                                              + out.strip()[-1500:]}
            log.info("updated to %s", tag)
            self.last = None
            return {"ok": True, "version": info["latest"]}
        finally:
            self.applying = False

    async def run_forever(self):
        await asyncio.sleep(60)  # not while everything is starting up
        while True:
            try:
                await self.check(force=True)
            except Exception:
                log.exception("update check failed")
            await asyncio.sleep(CHECK_EVERY)

    # ---- feedback ----
    async def about(self) -> dict:
        if self._clis is None:
            self._clis = {}
            for name, cmd in CLI_VERSION.items():
                if shutil.which(cmd[0]):
                    code, out = await _run(*cmd, timeout=10)
                    self._clis[name] = out.strip().splitlines()[0][:80] if code == 0 and out.strip() else "?"
        remote = await self._remote()
        warnings = []
        try:
            lines = (DATA / "logs/core.log").read_text(errors="replace").splitlines()[-2000:]
            seen: dict[str, str] = {}  # the same warning every few minutes counts once (its latest time)
            for line in lines:
                if "[WARNING]" in line or "[ERROR]" in line:
                    seen.pop(line[24:], None)
                    seen[line[24:]] = line[:300]
            warnings = list(seen.values())[-15:]
        except OSError:
            pass
        try:
            system = platform.freedesktop_os_release().get("PRETTY_NAME") or platform.platform()
        except OSError:
            system = platform.platform()
        return {"version": current_version(), "repo": repo_url(remote) if remote else None,
                "system": f"{system} · Python {platform.python_version()}", "clis": self._clis, "warnings": warnings}
