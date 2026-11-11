"""Which vendors can fill a role, with their models and effort levels (for the APP's pickers)."""

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from core.config import DATA, read_json, write_json

AGY_CACHE = DATA / "agy_models.json"
CLAUDE_CACHE = DATA / "claude_models.json"
EFFORT_ORDER = ["low", "medium", "high", "xhigh", "max", "ultra"]

CLAUDE_FALLBACK = [  # until Claude Code has been asked (or when it cannot be)
    {"id": "claude-opus-5-5", "name": "Opus 5.5"},
    {"id": "claude-fable-5-1", "name": "Fable 5.1"},
    {"id": "claude-sonnet-5-5", "name": "Sonnet 5.5"},
    {"id": "claude-haiku-5-5", "name": "Haiku 5.5"},
]
CLAUDE_EFFORTS = ["low", "medium", "high", "xhigh", "max"]


def refresh_claude_models(max_age: float = 6 * 3600) -> bool:
    """The models of Claude Code's /model menu, from the handshake its SDK mode answers (no message, no tokens).
    Asked again when Claude Code updates itself (a new version is a new file) and every few hours (a model can
    open up without an update). True when the list changed."""
    exe = shutil.which("claude")
    if not exe:
        return False
    build = os.path.realpath(exe)
    cached = read_json(CLAUDE_CACHE, None)
    if cached and cached.get("build") == build and time.time() - cached.get("ts", 0) < max_age:
        return False
    from core.agents.base import clean_env
    hello = json.dumps({"type": "control_request", "request_id": "models", "request": {"subtype": "initialize"}})
    try:
        out = subprocess.run([exe, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
                              "--no-session-persistence"], input=hello + "\n", capture_output=True, text=True,
                             timeout=60, cwd=DATA, env=clean_env()).stdout
    except (OSError, subprocess.TimeoutExpired):
        return False
    rows = []
    for line in out.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("type") == "control_response" and (ev.get("response") or {}).get("request_id") == "models":
            rows = ((ev["response"].get("response") or {}).get("models")) or []
    models, seen = [], set()
    for m in rows:  # the latest of each family (opus, fable, sonnet, haiku) first, then the older ones
        mid = m.get("resolvedModel") or m.get("value")
        if m.get("value") == "default" or not mid or mid in seen:
            continue
        seen.add(mid)
        models.append({"id": mid, "name": m.get("displayName") or mid,
                       "efforts": [e for e in m.get("supportedEffortLevels") or [] if e in EFFORT_ORDER]})
    if not models:
        return False
    write_json(CLAUDE_CACHE, {"ts": time.time(), "build": build, "models": models})
    return models != (cached or {}).get("models")


def _claude_models() -> list[dict]:
    return read_json(CLAUDE_CACHE, {}).get("models") or CLAUDE_FALLBACK


def _codex_models() -> list[dict]:
    cache = read_json(Path.home() / ".codex/models_cache.json", {})
    rows = cache.get("models", []) if isinstance(cache, dict) else []
    out = []
    for m in rows:
        if isinstance(m, dict) and m.get("visibility", "list") == "list" and m.get("slug"):
            out.append({"id": m["slug"], "name": m.get("display_name") or m["slug"],
                        "efforts": [r.get("effort") for r in m.get("supported_reasoning_levels") or [] if r.get("effort")]})
    return out or [{"id": "gpt-6-astra", "name": "GPT-6-Astra", "efforts": ["low", "medium", "high", "xhigh", "max"]}]


def refresh_agy_models(max_age: float = 6 * 3600) -> bool:
    """`agy models` takes a few seconds, so its list is cached. Google unlocks models (Argon) without a CLI
    update, so the core looks again every few hours. True when the list changed."""
    cached = read_json(AGY_CACHE, None)
    if cached and time.time() - cached.get("ts", 0) < max_age or not shutil.which("agy"):
        return False
    try:
        out = subprocess.run(["agy", "models"], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.TimeoutExpired):
        return False
    rows = [l.split("\t", 1) for l in out.splitlines() if "\t" in l]
    if not rows:
        return False
    models = [{"id": i.strip(), "name": n.strip()} for i, n in rows]
    write_json(AGY_CACHE, {"ts": time.time(), "models": models})
    return models != (cached or {}).get("models")


def _agy_models() -> list[dict]:
    """agy names a model per effort (gemini-3.8-flash-high): group them into one model with its efforts."""
    fams: dict[str, dict] = {}
    for m in read_json(AGY_CACHE, {}).get("models", []):
        mm = re.fullmatch(r"(.+)-(" + "|".join(EFFORT_ORDER) + ")", m["id"])
        fam, eff = (mm.group(1), mm.group(2)) if mm else (m["id"], "medium")
        name = re.sub(r"\s*\([^)]*\)$", "", m["name"])
        f = fams.setdefault(fam, {"id": fam, "name": name, "efforts": []})
        f["efforts"].append(eff)
    for f in fams.values():
        f["efforts"].sort(key=EFFORT_ORDER.index)
    return list(fams.values())


DEEPSEEK_KEY_FILE: str | None = None  # set by main from config.json api_accounts


def catalog() -> dict:
    """Vendors whose CLI is on this machine (a friend may have only some of them)."""
    from core.settings import installed
    codex = _codex_models()
    agy = _agy_models()
    claude = _claude_models()
    out = {}
    if installed("claude"):
        out["claude"] = {"name": "Claude", "icon": "claude", "models": claude,
                         "efforts": sorted({e for m in claude for e in m.get("efforts") or []}, key=EFFORT_ORDER.index)
                         or CLAUDE_EFFORTS}
    if installed("codex"):
        out["codex"] = {"name": "ChatGPT · Codex", "icon": "openai", "models": codex,
                        "efforts": sorted({e for m in codex for e in m["efforts"]}, key=EFFORT_ORDER.index)}
    from core.agents.kimi import models as kimi_models
    if km := kimi_models():
        out["kimi"] = {"name": "Kimi", "icon": "kimi", "models": km, "efforts": ["low", "high"]}
    if DEEPSEEK_KEY_FILE and installed("claude"):  # DeepSeek runs on Claude Code
        from core.agents.deepseek import models as deepseek_models
        ds = deepseek_models()
        out["deepseek"] = {"name": "DeepSeek", "icon": "deepseek", "models": ds,
                           "efforts": sorted({e for m in ds for e in m["efforts"]}, key=EFFORT_ORDER.index)}
    if agy:
        out["agy"] = {"name": "Gemini · Antigravity", "icon": "gemini", "models": agy,
                      "efforts": sorted({e for m in agy for e in m["efforts"]}, key=EFFORT_ORDER.index)}
    return out


def model_name(provider: str, model: str) -> str:
    for m in catalog().get(provider, {}).get("models", []):
        if m["id"] == model:
            return m["name"]
    return model
