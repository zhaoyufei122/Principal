"""Principal core. Started by the APP and stopped with it; never runs as a standalone daemon.

    python -m core.main [--port N] [--no-telegram] [--exit-with-parent]
"""

import argparse
import asyncio
import contextlib
import fcntl
import logging
import logging.handlers
import os
import re
import secrets
import signal
import socket
import subprocess
import sys
from urllib.parse import urlparse

import uvicorn

from core.accounts import Accounts
from core.agents.agy import GATE_DIR, AgyAdapter
from core.agents.claude import ClaudeAdapter
from core.agents.codex import CodexAdapter
from core.agents.deepseek import DeepSeekAdapter, refresh_models as refresh_deepseek_models
from core.agents.kimi import KimiAdapter
from core import providers, sandbox
from core.approvals import Approvals
from core.attention import Attention
from core.bus import EventBus
from core.checkpoints import Checkpoints
from core.commands import Commands
from core.console import Consoles
from core.protect import Protect
from core.runs import Runs
from core.settings import default_secretary
from core.update import Updates
from core.config import CORE_INFO, DATA, ROOT, SECRETARY_DIR, backup_state, load_config, write_json
from core.labs import Labs
from core.providers import refresh_agy_models, refresh_claude_models
from core.relay import SECRETARY, Relay
from core.server import Ctx, create_app
from core.sessions import SessionManager
from core.telegram import Telegram, TelegramChannel, http_proxy_from_env

log = logging.getLogger("core")


def setup_logging():
    (DATA / "logs").mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    fh = logging.handlers.RotatingFileHandler(DATA / "logs/core.log", maxBytes=5_000_000, backupCount=3)
    sh = logging.StreamHandler(sys.stderr)
    for h in (fh, sh):
        h.setFormatter(fmt)
    logging.basicConfig(level=logging.INFO, handlers=[fh, sh])
    logging.getLogger("httpx").setLevel(logging.WARNING)


def single_instance_lock():
    DATA.mkdir(parents=True, exist_ok=True)
    fd = open(DATA / "core.lock", "w")
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit("另一个 Principal core 已在运行。")
    return fd


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server(uvicorn.Server):
    """uvicorn re-raises SIGTERM after serve() returns, which kills the process before our cleanup runs.
    Signals are handled in amain instead."""

    @contextlib.contextmanager
    def capture_signals(self):
        yield


def apply_network(cfg: dict):
    """A desktop launch does not inherit the terminal's proxy variables, so config.json is the source of
    truth. Agent CLIs inherit these too (in China they cannot reach their APIs without the proxy)."""
    net = cfg.get("network", {})
    proxy = net.get("proxy")
    if proxy:
        for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
            os.environ[k] = proxy
        for k in ("NO_PROXY", "no_proxy"):
            os.environ[k] = "localhost,127.0.0.1,::1"
    ensure_proxy(http_proxy_from_env(), net.get("proxy_start_cmd", ""))


def ensure_proxy(proxy: str | None, start_cmd: str):
    """In China Telegram needs the local clash proxy; start it (clashon -s) if it is not listening."""
    if not proxy or not start_cmd:
        return
    u = urlparse(proxy)
    if u.hostname not in ("127.0.0.1", "localhost"):
        return
    try:
        socket.create_connection((u.hostname, u.port or 80), timeout=2).close()
        return
    except OSError:
        pass
    log.info("proxy %s is down, running: %s", proxy, start_cmd)
    try:
        subprocess.run(["bash", "-ic", start_cmd], timeout=30, capture_output=True)
    except (OSError, subprocess.TimeoutExpired) as e:
        log.warning("could not start proxy: %s", e)


GATED = ["rm", "rmdir", "shred", "unlink", "trash-put", "find", "sudo", "su", "pkexec", "doas", "kill", "pkill",
         "killall", "xkill", "shutdown", "reboot", "poweroff", "halt", "systemctl", "dd", "mkfs", "fdisk", "parted",
         "wipefs", "mkswap", "chown", "chmod", "git", "pip", "pip3", "conda", "apt", "apt-get", "snap", "dpkg",
         "crontab", "torchrun", "accelerate", "deepspeed", "lerobot-train"]


def setup_gate():
    """data/gate/<cmd> -> core/hooks/gate.py; agents without a pre-tool hook get this directory first on PATH."""
    GATE_DIR.mkdir(parents=True, exist_ok=True)
    script = ROOT / "core/hooks/gate.py"
    for name in GATED:
        link = GATE_DIR / name
        if not link.is_symlink() or os.readlink(link) != str(script):
            link.unlink(missing_ok=True)
            link.symlink_to(script)


def setup_secretary_files():
    """The secretary's instructions: the shared CLAUDE.base.md plus your own local.md (your machine, tools and
    projects; never uploaded), written to CLAUDE.md. agy reads AGENTS.md where Claude Code reads CLAUDE.md."""
    base = (SECRETARY_DIR / "CLAUDE.base.md").read_text(encoding="utf-8")
    local_path = SECRETARY_DIR / "local.md"
    local = local_path.read_text(encoding="utf-8").strip() if local_path.exists() else ""
    text = base.replace("{LOCAL}", local).replace("{ROOT}", str(ROOT))
    text = re.sub(r"\n{3,}", "\n\n", text)
    target = SECRETARY_DIR / "CLAUDE.md"
    if not target.exists() or target.read_text(encoding="utf-8") != text:
        target.write_text(text, encoding="utf-8")
    agents = SECRETARY_DIR / "AGENTS.md"
    if not agents.is_symlink():
        agents.unlink(missing_ok=True)
        agents.symlink_to("CLAUDE.md")


async def watch_parent(server: uvicorn.Server):
    parent = os.getppid()
    while not server.should_exit:
        if os.getppid() != parent:  # the APP died without stopping us
            log.info("parent process gone, shutting down")
            server.should_exit = True
        await asyncio.sleep(2)


async def amain(args):
    cfg = load_config()
    backup_state()  # before anything reads these files, and perhaps rewrites them
    apply_network(cfg)
    bus = EventBus()
    setup_gate()
    adapters = {"claude": ClaudeAdapter(), "codex": CodexAdapter(), "agy": AgyAdapter(), "kimi": KimiAdapter()}
    ds = next((a for a in cfg.get("api_accounts", []) if a.get("provider") == "deepseek"), None)
    if ds:
        providers.DEEPSEEK_KEY_FILE = ds["key_file"]
        adapters["deepseek"] = DeepSeekAdapter(ds["key_file"])
    sessions = SessionManager(bus, adapters)
    sec = default_secretary(cfg)
    SECRETARY_DIR.mkdir(exist_ok=True)
    setup_secretary_files()
    net = cfg.get("network", {})
    sessions.network_check = lambda: ensure_proxy(http_proxy_from_env(), net.get("proxy_start_cmd", ""))
    sessions.ensure(SECRETARY, label="秘书", provider=sec["provider"], model=sec["model"], effort=sec["effort"],
                    cwd=str(SECRETARY_DIR), permission="write", add_dirs=[str(ROOT)])

    labs = Labs(sessions, bus, cfg)
    from core.resources import Resources
    resources = Resources(bus, labs, sessions)
    labs.resources = resources
    approvals = Approvals(bus)
    accounts = Accounts(bus, cfg)
    relay = Relay(sessions, approvals, bus)  # chat apps, each optional: set in the APP
    approvals.notifier = relay
    tcfg, fcfg = cfg.get("telegram") or {}, cfg.get("feishu") or {}
    if not args.no_telegram and tcfg.get("bot_token") and tcfg.get("admin_chat_id"):
        relay.add(TelegramChannel(Telegram(tcfg["bot_token"]), int(tcfg["admin_chat_id"]), relay))
    if not args.no_telegram and fcfg.get("app_id") and fcfg.get("app_secret"):
        from core.feishu import FeishuChannel
        relay.add(FeishuChannel(fcfg["app_id"], fcfg["app_secret"], fcfg.get("owner_open_id", ""), relay))

    token = secrets.token_urlsafe(24)
    port = args.port or free_port()
    write_json(CORE_INFO, {"port": port, "token": token, "pid": os.getpid()})
    os.chmod(CORE_INFO, 0o600)
    print(f"LAB_CORE_READY port={port}", flush=True)  # the APP waits for this line
    log.info("core listening on 127.0.0.1:%s (chat apps: %s)", port, ", ".join(relay.channels) or "none")

    consoles = Consoles(bus, sessions, approvals, adapters)
    consoles.labs = labs
    updates = Updates(bus)
    runs = Runs(bus, sessions, labs, approvals)
    sessions.checkpoints = Checkpoints(labs)
    protect = Protect(labs)
    labs.approvals = approvals
    resources.approvals = approvals
    attention = Attention(bus, sessions, labs)
    sessions.attention = labs.attention = attention
    labs.reconcile(sessions.cut_off)  # whoever was at work when the last run of core ended
    sessions.cut_off = {}
    sessions._owe()                   # ... has been told about; from here on the file follows this run
    from core.health import Health
    from core.shells import Shells
    shells = Shells(resources)
    health = Health(bus)
    sandbox.enabled = cfg.get("reviewer_sandbox", True) is not False
    sandbox.check()  # once, so the first reviewer to start does not wait for it; the APP shows what was found
    server = Server(uvicorn.Config(create_app(Ctx(token, bus, sessions, approvals, relay, accounts, labs, consoles, runs,
                                                       Commands(sessions, accounts, labs), updates, resources, shells,
                                                       attention, health)),
                                           host="127.0.0.1", port=port, log_level="warning",
                                   timeout_graceful_shutdown=3))
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        loop.add_signal_handler(sig, lambda: setattr(server, "should_exit", True))
    async def agy_models():
        while True:
            changed = await asyncio.to_thread(refresh_agy_models)
            if await asyncio.to_thread(refresh_claude_models):
                changed = True
            if ds and await asyncio.to_thread(refresh_deepseek_models, ds["key_file"]):
                changed = True
            if changed:
                bus.publish("catalog")  # the APP refetches the model lists
            await asyncio.sleep(600)  # each list keeps its own age; Claude Code's also follows its updates
    side = [asyncio.create_task(accounts.run_forever()), asyncio.create_task(agy_models()),
            asyncio.create_task(sessions.watch_external()), asyncio.create_task(consoles.run_forever()),
            asyncio.create_task(runs.run_forever()), asyncio.create_task(sessions.checkpoints.warm()),
            asyncio.create_task(sessions.checkpoints.tidy_forever()), asyncio.create_task(health.run_forever()),
            asyncio.create_task(protect.run_forever()), asyncio.create_task(updates.run_forever()),
            asyncio.create_task(resources.run_forever())]
    side += [asyncio.create_task(ch.run_forever()) for ch in relay.channels.values()]
    if relay.channels:
        side.append(asyncio.create_task(relay.watch()))
    if args.exit_with_parent:
        side.append(asyncio.create_task(watch_parent(server)))
    try:
        await server.serve()
    finally:
        for t in side:
            t.cancel()
        await sessions.shutdown()
        await consoles.shutdown()
        await shells.shutdown()
        await relay.close()
        CORE_INFO.unlink(missing_ok=True)
        log.info("core stopped")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--no-telegram", action="store_true", help="UI-only mode: Telegram and Feishu stay silent")
    ap.add_argument("--exit-with-parent", action="store_true")
    args = ap.parse_args()
    setup_logging()
    _lock = single_instance_lock()
    asyncio.run(amain(args))


if __name__ == "__main__":
    main()
