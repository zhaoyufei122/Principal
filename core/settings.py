"""Settings the APP edits, on first run and later: Feishu, Telegram, DeepSeek, proxy, where new labs go.

Stored in config.json (only your user can read it). A fresh install has no config.json: every setting has a
default, Feishu and Telegram are simply off. Secrets never go back to the page; it only learns whether they are set.
"""

import os
import re
from pathlib import Path

from core.config import CONFIG_PATH, DATA, load_config, save_config

CLIS = {"claude": "claude", "codex": "codex", "agy": "agy", "kimi": "kimi"}  # vendor -> executable
DEEPSEEK_KEY = DATA / "deepseek_key.txt"


def installed(vendor: str) -> bool:
    from core.health import find
    return vendor in CLIS and bool(find(CLIS[vendor]))


def default_secretary(cfg: dict) -> dict:
    """The secretary's brain on a fresh install: Claude if it is there, else the first CLI that is."""
    from core.providers import catalog, fit_effort, strongest
    if cfg.get("secretary") or installed("claude"):
        brain = {"provider": "claude", "model": "claude-opus-5-5", "effort": "max", **(cfg.get("secretary") or {})}
        brain["effort"] = fit_effort(brain["provider"], brain["model"], brain["effort"])
        return brain
    cat = catalog()
    for vendor in ("codex", "agy", "kimi"):
        if installed(vendor) and cat.get(vendor, {}).get("models"):
            model = cat[vendor]["models"][0]
            efforts = model.get("efforts") or cat[vendor].get("efforts") or ["high"]
            return {"provider": vendor, "model": model["id"], "effort": "high" if "high" in efforts else strongest(efforts)}
    return {"provider": "claude", "model": "claude-opus-5-5", "effort": "max"}


def _deepseek(cfg: dict) -> dict | None:
    return next((a for a in cfg.get("api_accounts", []) if a.get("provider") == "deepseek"), None)


def view() -> dict:
    cfg = load_config()
    t, fs = cfg.get("telegram") or {}, cfg.get("feishu") or {}
    ds = _deepseek(cfg)
    net = cfg.get("network") or {}
    return {
        "first_run": not CONFIG_PATH.exists(),
        "telegram": {"token_set": bool(t.get("bot_token")), "admin_chat_id": t.get("admin_chat_id") or 0},
        "feishu": {"app_id": fs.get("app_id", ""), "secret_set": bool(fs.get("app_secret")),
                   "bound": bool(fs.get("owner_open_id"))},
        "deepseek": {"key_set": bool(ds and Path(ds["key_file"]).expanduser().exists())},
        "network": {"proxy": net.get("proxy", ""), "proxy_start_cmd": net.get("proxy_start_cmd", "")},
        "labs_root": cfg.get("labs_root", "~/Desktop"),
        "clis": {v: installed(v) for v in CLIS},
    }


def _feishu(cfg: dict, changes: dict):
    if changes.get("feishu_off"):
        cfg.pop("feishu", None)
        return
    f = cfg.setdefault("feishu", {})
    if changes.get("feishu_unbind"):
        f.pop("owner_open_id", None)
    app_id = (changes.get("feishu_app_id") or "").strip()
    secret = (changes.get("feishu_app_secret") or "").strip()
    if app_id and not re.fullmatch(r"cli_[0-9a-z]{8,}", app_id):
        raise ValueError("飞书 App ID 的格式不对，应该像 cli_a1b2c3d4e5f6g7h8（在应用的「凭证与基础信息」里）")
    if app_id or secret:
        new_id, new_secret = app_id or f.get("app_id", ""), secret or f.get("app_secret", "")
        if new_id and new_secret:
            from core.feishu import verify
            if why := verify(new_id, new_secret):
                raise ValueError(why)
        if app_id and app_id != f.get("app_id"):
            f.pop("owner_open_id", None)  # another bot: whoever writes to it first is bound again
        f.update({k: v for k, v in (("app_id", new_id), ("app_secret", new_secret)) if v})
    if not f:
        cfg.pop("feishu", None)


def save(changes: dict) -> dict:
    """Merge what the settings page sent; empty secret fields mean "keep what is there"."""
    cfg = load_config()
    if changes.get("telegram_off"):
        cfg.pop("telegram", None)
    else:
        t = cfg.setdefault("telegram", {})
        if token := (changes.get("telegram_token") or "").strip():
            if not re.fullmatch(r"\d{5,}:[\w-]{30,}", token):
                raise ValueError("Telegram bot token 的格式不对，应该像 123456789:AAE…（从 @BotFather 复制）")
            t["bot_token"] = token
        if (chat := changes.get("telegram_chat_id")) not in (None, ""):
            try:
                t["admin_chat_id"] = int(str(chat).strip())
            except ValueError:
                raise ValueError("chat id 是一串数字（可以问 @userinfobot）")
        if not t.get("bot_token") and not t.get("admin_chat_id"):
            cfg.pop("telegram", None)
    _feishu(cfg, changes)
    if key := (changes.get("deepseek_key") or "").strip():
        if not re.fullmatch(r"sk-[A-Za-z0-9]{20,}", key):
            raise ValueError("DeepSeek API key 应该以 sk- 开头")
        DEEPSEEK_KEY.parent.mkdir(parents=True, exist_ok=True)
        DEEPSEEK_KEY.write_text(key + "\n")
        os.chmod(DEEPSEEK_KEY, 0o600)
        accounts = [a for a in cfg.get("api_accounts", []) if a.get("provider") != "deepseek"]
        cfg["api_accounts"] = accounts + [{"provider": "deepseek", "key_file": str(DEEPSEEK_KEY)}]
    if changes.get("deepseek_off"):
        cfg["api_accounts"] = [a for a in cfg.get("api_accounts", []) if a.get("provider") != "deepseek"]
    if "proxy" in changes or "proxy_start_cmd" in changes:
        net = cfg.setdefault("network", {})
        for k in ("proxy", "proxy_start_cmd"):
            if k in changes:
                net[k] = (changes[k] or "").strip()
    if (root := (changes.get("labs_root") or "").strip()):
        cfg["labs_root"] = root
    save_config(cfg)
    return view()
