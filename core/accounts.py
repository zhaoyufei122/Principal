"""Logged-in AI accounts on this machine and their remaining quota (the APP's left column).

Only credential files' presence and the providers' own usage endpoints are used; secrets never leave core.
"""

import asyncio
import os
import json
import logging
import re
import time
from datetime import datetime
from pathlib import Path

import httpx

from core.bus import EventBus
from core.config import DATA, read_json, write_json
from core.telegram import http_proxy_from_env
from core.task_review import quota_block

log = logging.getLogger("accounts")

HOME = Path.home()
CACHE = DATA / "usage"
REFRESH_EVERY = 300
CLAUDE_EVERY = 900

PLAN_NAMES = {"pro": "Pro", "max": "Max", "free": "Free", "team": "Team", "enterprise": "Enterprise",
              "prolite": "Pro 100", "plus": "Plus", "business": "Business"}


def _plan(raw: str | None) -> str | None:
    return PLAN_NAMES.get((raw or "").lower(), raw)


def _epoch(v) -> float | None:
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return v / 1000 if v > 1e12 else float(v)
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _window_label(seconds: float | None) -> str:
    if not seconds:
        return "额度"
    h = seconds / 3600
    if abs(h - 5) < 0.5:
        return "5 小时"
    if abs(h - 168) < 1:
        return "每周"
    if 672 <= h <= 744:
        return "每月"
    return f"{h:.0f} 小时" if h < 48 else f"{h / 24:.0f} 天"


def _account(id_, provider, name, kind, **kw) -> dict:
    return {"id": id_, "provider": provider, "name": name, "kind": kind, "plan": None, "status": "ok",
            "windows": [], "balance": None, "updated_at": time.time(), "note": None, **kw}


# ---------------------------------------------------------------- providers

_PLANS: dict[str, tuple[float, str]] = {}  # vendor -> (when asked, plan name): plans change rarely
PLAN_EVERY = 6 * 3600


def _plan_cached(vendor: str) -> str | None:
    hit = _PLANS.get(vendor)
    return hit[1] if hit and time.time() - hit[0] < PLAN_EVERY else None


async def _claude_plan(http: httpx.AsyncClient, token: str) -> str | None:
    """The plan as the account has it now. The credentials file keeps the one from the last login, so an
    upgrade (Pro to Max) does not show there until you log in again."""
    if plan := _plan_cached("claude"):
        return plan
    try:
        r = await http.get("https://api.anthropic.com/api/oauth/profile",
                           headers={"Authorization": f"Bearer {token}", "anthropic-beta": "oauth-2025-04-20"})
        if r.status_code != 200:
            return None
        d = r.json()
    except (httpx.HTTPError, ValueError):
        return None
    acc, org = d.get("account") or {}, d.get("organization") or {}
    tier = org.get("rate_limit_tier") or ""
    plan = ("Max 20x" if "max_20x" in tier else "Max 5x" if "max_5x" in tier else "Max" if acc.get("has_claude_max")
            else "Pro" if acc.get("has_claude_pro") else {"claude_team": "Team", "claude_enterprise": "Enterprise"}.get(
                org.get("organization_type") or ""))
    if plan:
        _PLANS["claude"] = (time.time(), plan)
    return plan


async def claude(http: httpx.AsyncClient) -> dict | None:
    cred_path = HOME / ".claude/.credentials.json"
    if not cred_path.exists():
        return None
    oauth = read_json(cred_path, {}).get("claudeAiOauth", {})
    acc = _account("claude", "claude", "Claude", "cli", plan=_plan(oauth.get("subscriptionType")))
    if (oauth.get("expiresAt") or 0) / 1000 < time.time():
        # Claude Code refreshes its own token the next time it runs; using an expired one only earns a 401
        raise StaleError("登录凭证已过期，Claude 下次运行时会自动刷新")
    r = await http.get("https://api.anthropic.com/api/oauth/usage",
                       headers={"Authorization": f"Bearer {oauth.get('accessToken', '')}",
                                "anthropic-beta": "oauth-2025-04-20"})
    if r.status_code == 401:
        raise StaleError("登录凭证已过期，Claude 下次运行时会自动刷新")
    if r.status_code == 429:
        raise StaleError("查询太频繁，稍后自动再试")
    r.raise_for_status()
    acc["plan"] = await _claude_plan(http, oauth.get("accessToken", "")) or acc["plan"]
    for lim in r.json().get("limits") or []:
        kind, scope = lim.get("kind"), lim.get("scope") or {}
        if kind == "session":
            label = "5 小时"
        elif kind == "weekly_all":
            label = "每周"
        elif kind == "weekly_scoped":
            label = f"{((scope.get('model') or {}).get('display_name')) or '专项'} · 周"
        else:
            continue
        acc["windows"].append({"label": label, "used_pct": lim.get("percent") or 0,
                               "resets_at": _epoch(lim.get("resets_at"))})
    return acc


async def codex(http: httpx.AsyncClient) -> dict | None:
    auth = read_json(HOME / ".codex/auth.json", None)
    if not auth:
        return None
    tokens = auth.get("tokens") or {}
    acc = _account("codex", "openai", "ChatGPT", "cli")
    r = await http.get("https://chatgpt.com/backend-api/wham/usage",
                       headers={"Authorization": f"Bearer {tokens.get('access_token', '')}",
                                "ChatGPT-Account-Id": tokens.get("account_id", ""), "User-Agent": "codex-cli"})
    r.raise_for_status()
    d = r.json()
    acc["plan"] = _plan(d.get("plan_type"))
    rl = d.get("rate_limit") or {}
    for w in (rl.get("primary_window"), rl.get("secondary_window")):
        if w:
            acc["windows"].append({"label": _window_label(w.get("limit_window_seconds")),
                                   "used_pct": w.get("used_percent") or 0, "resets_at": _epoch(w.get("reset_at"))})
    acc["windows"].sort(key=lambda w: {"5 小时": 0, "每周": 1}.get(w["label"], 2))
    return acc


KIMI_PY = HOME / ".local/share/uv/tools/kimi-cli/bin/python"
HELPERS = Path(__file__).resolve().parent / "helpers"


async def _run(cmd: list[str], timeout: float, cwd: Path | None = None) -> str:
    proc = await asyncio.create_subprocess_exec(*cmd, cwd=cwd, stdin=asyncio.subprocess.DEVNULL,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        raise
    return out.decode(errors="replace")


async def kimi(http: httpx.AsyncClient) -> dict | None:
    cred_path = HOME / ".kimi-code/credentials/kimi-code.json"
    if not cred_path.exists():
        cred_path = HOME / ".kimi/credentials/kimi-code.json"
    if not cred_path.exists():
        return None
    acc = _account("kimi", "kimi", "Kimi", "cli", plan="Kimi Code")
    if KIMI_PY.exists():
        # Access tokens live ~15 min. Refresh through Kimi CLI's own code (it locks and stores tokens itself).
        await _run([str(KIMI_PY), "-I", str(HELPERS / "kimi_refresh.py")], timeout=30, cwd=DATA)
    cred = read_json(cred_path, {})
    if (cred.get("expires_at") or 0) < time.time():
        raise StaleError("登录凭证已过期，用一次 Kimi 后刷新")
    auth = {"Authorization": f"Bearer {cred.get('access_token', '')}"}
    r = await http.get("https://api.kimi.com/coding/v1/usages", headers=auth)
    r.raise_for_status()
    d = r.json()
    if not (level := _plan_cached("kimi")):  # the membership tier: Andante, Moderato, Allegretto, ...
        try:
            me = await http.get("https://api.kimi.com/coding/v1/me", headers=auth)
            level = me.json().get("user_level_name") if me.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            level = None
        if level:
            _PLANS["kimi"] = (time.time(), level)
    acc["plan"] = level or acc["plan"]
    for key, label in (("limit_5h", "5 小时"), ("limit_7d", "每周")):
        u = (d.get("usages") or {}).get(key)
        if u:
            acc["windows"].append({"label": label, "used_pct": round(100 * float(u.get("used_ratio") or 0)),
                                   "resets_at": _epoch(u.get("reset_time"))})
    wallet = d.get("booster_wallet") or {}
    bal = wallet.get("balance") or {}
    if bal.get("amountLeft") is not None:
        # 5e8 units per yuan: amount 12500000000 is the ¥25 the user topped up (topupLimit ¥2975 = the ¥3000 cap
        # minus those 25, and monthlyUsed fits). Spent once the weekly quota is used up.
        acc["balance"] = {"amount": int(bal["amountLeft"]) / 5e8, "currency": "CNY", "label": "钱包",
                          "total": int(bal.get("amount") or 0) / 5e8}
    cap, used = wallet.get("monthlyChargeLimit") or {}, wallet.get("monthlyUsed") or {}
    if cap.get("priceInCents"):
        c, u = float(cap["priceInCents"]) / 100, float(used.get("priceInCents") or 0) / 100
        sym = "¥" if cap.get("currency") == "CNY" else ""
        acc["windows"].append({"label": "每月", "used_pct": round(100 * u / c), "resets_at": None,
                               "detail": f"{sym}{u:.2f} / {sym}{c:.0f}"})
    return acc


GEMINI_GROUPS = {"Gemini Models": "Gemini", "Claude and GPT models": "Claude/GPT"}


async def gemini(http: httpx.AsyncClient) -> dict | None:
    if not (HOME / ".gemini/oauth_creds.json").exists():
        return None
    acc = _account("gemini", "gemini", "Gemini", "cli", plan="Antigravity")
    # agy answers /usage locally in print mode without running the model (0 tokens).
    out = await _run(["agy", "-p", "/usage", "--output-format", "json"], timeout=60, cwd=DATA)
    data = (json.loads(out).get("command") or {}).get("data") or {}
    for g in data.get("groups") or []:
        group = GEMINI_GROUPS.get(g.get("name"), g.get("name"))
        for b in sorted(g.get("buckets") or [], key=lambda b: b.get("window") != "5h"):
            win = {"5h": "5 小时", "weekly": "每周"}.get(b.get("window"), b.get("window"))
            acc["windows"].append({"label": f"{group} · {win}",
                                   "used_pct": round(100 * (1 - float(b.get("remaining_fraction") or 0))),
                                   "resets_at": _epoch(b.get("reset_time")),
                                   # Antigravity also lends Claude and GPT: listed, but not Gemini's own quota
                                   **({} if group == "Gemini" else {"own": False})})
    return acc


async def deepseek(http: httpx.AsyncClient, key_file: str) -> dict | None:
    path = Path(key_file).expanduser()
    m = re.search(r"\bsk-[A-Za-z0-9]{20,}\b", path.read_text()) if path.exists() else None
    if not m:
        return None
    acc = _account("deepseek", "deepseek", "DeepSeek", "api", plan="API")
    async with httpx.AsyncClient(timeout=15, trust_env=False) as direct:  # domestic: no proxy needed
        r = await direct.get("https://api.deepseek.com/user/balance", headers={"Authorization": f"Bearer {m.group(0)}"})
    r.raise_for_status()
    info = (r.json().get("balance_infos") or [{}])[0]
    if info.get("total_balance") is not None:
        acc["balance"] = {"amount": float(info["total_balance"]), "currency": info.get("currency") or "CNY"}
    return acc


class StaleError(Exception):
    pass


# ---------------------------------------------------------------- registry

ORDER = ["claude", "codex", "kimi", "deepseek", "gemini"]


class Accounts:
    def __init__(self, bus: EventBus, cfg: dict):
        self.bus = bus
        self.cfg = cfg
        self.items: dict[str, dict] = {k: v for k, v in read_json(CACHE / "accounts.json", {}).items()}
        self._lock = asyncio.Lock()
        self._claude_at = 0.0
        # dev aid for README screenshots: PRINCIPAL_DEMO=<file> shows these accounts instead of yours
        self.demo = os.environ.get("PRINCIPAL_DEMO")
        if self.demo:
            self.items = {a["id"]: {**a, "updated_at": time.time()} for a in read_json(Path(self.demo), [])}

    def listing(self) -> list[dict]:
        now = time.time()
        items = sorted(self.items.values(), key=lambda a: ORDER.index(a["id"]) if a["id"] in ORDER else 99)
        return [{**a, "dispatch_block": quota_block(a, now)} for a in items]

    async def refresh(self, force: bool = False) -> list[dict]:
        if self.demo:
            return self.listing()
        async with self._lock:
            http = httpx.AsyncClient(timeout=15, trust_env=False, proxy=http_proxy_from_env())
            jobs = {"codex": codex(http), "kimi": kimi(http), "gemini": gemini(http)}
            # Anthropic rate-limits its usage endpoint (429 at a 5-minute pace): ask at most every 15 minutes
            if force or time.time() - self._claude_at >= CLAUDE_EVERY:
                self._claude_at = time.time()
                jobs["claude"] = claude(http)
            for api in self.cfg.get("api_accounts", []):
                if api.get("provider") == "deepseek":
                    jobs["deepseek"] = deepseek(http, api["key_file"])
            try:
                results = await asyncio.gather(*jobs.values(), return_exceptions=True)
            finally:
                await http.aclose()
            for key, res in zip(jobs, results):
                if res is None:
                    self.items.pop(key, None)
                elif isinstance(res, dict):
                    self.items[key] = res
                else:
                    self._mark_stale(key, res)
            write_json(CACHE / "accounts.json", self.items)
            listing = self.listing()
            self.bus.publish("accounts", accounts=listing)
            return listing

    def _mark_stale(self, key: str, err: Exception):
        """Keep the last good numbers, flagged as stale."""
        msg = str(err) if isinstance(err, StaleError) else f"刷新失败：{type(err).__name__}"
        if not isinstance(err, StaleError):
            log.warning("usage refresh failed for %s: %s", key, err)
        prev = self.items.get(key)
        if prev:
            prev.update(status="stale", note=msg)
        else:
            names = {"claude": ("claude", "Claude", None), "codex": ("openai", "ChatGPT", None),
                     "kimi": ("kimi", "Kimi", "Kimi Code"), "deepseek": ("deepseek", "DeepSeek", "API"),
                     "gemini": ("gemini", "Gemini", None)}
            provider, name, plan = names.get(key, (key, key, None))
            self.items[key] = _account(key, provider, name, "api" if key == "deepseek" else "cli",
                                       plan=plan, status="stale", note=msg, updated_at=None)

    async def run_forever(self):
        while True:
            try:
                await self.refresh()
            except Exception:
                log.exception("accounts refresh crashed")
            await asyncio.sleep(REFRESH_EVERY)
