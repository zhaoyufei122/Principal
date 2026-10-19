"""DeepSeek as an agent: Claude Code driven by DeepSeek's Anthropic-compatible API.

DeepSeek has no agent CLI of its own, but serves the Anthropic Messages API at /anthropic, so Claude Code runs
unchanged on it: same tools, same guard hook, same session files and history. Only the model service differs.

DeepSeek renames and retires models with each release (chat/reasoner → v4-flash → flash), so the model list comes
from its /models endpoint, cached in data/; a role still on a retired name moves to its successor.
"""

import os
import re
import time
from pathlib import Path

import httpx

from core.agents.claude import ClaudeAdapter
from core.config import DATA, read_json, write_json

BASE_URL = "https://api.deepseek.com/anthropic"
CACHE = DATA / "deepseek_models.json"
FAST = "deepseek-flash"  # Claude Code's side requests and subagents (DeepSeek's own recommendation)
FALLBACK = [{"id": "deepseek-flash", "name": "V4.1 Flash", "efforts": ["low", "high", "max"],
             "context": 1048576}]
RETIRED = {"deepseek-chat": "deepseek-flash", "deepseek-reasoner": "deepseek-flash",
           "deepseek-v4-flash": "deepseek-flash", "deepseek-v4-flash-vision-exp": "deepseek-flash"}
EFFORT_ORDER = ["low", "medium", "high", "xhigh", "max"]


def read_key(key_file: str) -> str | None:
    path = Path(key_file).expanduser()
    m = re.search(r"\bsk-[A-Za-z0-9]{20,}\b", path.read_text()) if path.exists() else None
    return m.group(0) if m else None


def refresh_models(key_file: str, max_age: float = 6 * 3600) -> bool:
    """Ask DeepSeek which models it serves now. True when the list changed."""
    cached = read_json(CACHE, None)
    key = read_key(key_file)
    if cached and time.time() - cached.get("ts", 0) < max_age or not key:
        return False
    try:
        with httpx.Client(timeout=15, trust_env=False) as c:  # domestic: no proxy needed
            r = c.get("https://api.deepseek.com/models", headers={"Authorization": f"Bearer {key}"})
        r.raise_for_status()
        rows = r.json().get("data") or []
    except (httpx.HTTPError, ValueError):
        return False
    out = []
    for m in rows:
        caps = m.get("api_capabilities")
        if not m.get("id") or caps is not None and "anthropic_messages" not in caps:  # Claude Code needs this API
            continue
        levels = (m.get("effort") or {}).get("supported_levels") or ["high"]
        name = re.sub(r"^deepseek[- ]", "", m.get("name") or m["id"], flags=re.I).replace("-", " ")  # V4.1 Flash
        out.append({"id": m["id"], "name": name,
                    "efforts": sorted((e for e in levels if e in EFFORT_ORDER), key=EFFORT_ORDER.index) or ["high"],
                    "context": m.get("context_window") or 0})
    if not out:
        return False
    write_json(CACHE, {"ts": time.time(), "models": out})
    return out != (cached or {}).get("models")


def models() -> list[dict]:
    return read_json(CACHE, {}).get("models") or FALLBACK


def upgrade(d: dict) -> bool:
    """A role (spec or lab role) on a retired model moves to its successor. True when it changed."""
    if d.get("provider") != "deepseek" or d.get("model") not in RETIRED:
        return False
    d["model"] = RETIRED[d["model"]]
    if d.get("effort") not in ("low", "high", "max"):
        d["effort"] = "high"
    return True


def cli_model(model: str) -> str:
    """The name Claude Code gets: [1m] tells it the real context window (it assumes 200k for a name it does not
    know, and would compact far too early). The suffix stays in Claude Code; DeepSeek sees the bare name."""
    ctx = next((m.get("context", 0) for m in models() if m["id"] == model), 0)
    return f"{model}[1m]" if ctx >= 1_000_000 else model


class DeepSeekAdapter(ClaudeAdapter):
    provider = "deepseek"

    def __init__(self, key_file: str):
        super().__init__()
        self.key_file = key_file

    def build_cmd(self, spec: dict, interactive: bool = False, settings: str | None = None) -> list[str]:
        return super().build_cmd({**spec, "model": cli_model(spec["model"])}, interactive, settings)

    def extra_env(self, spec: dict) -> dict:
        no_proxy = os.environ.get("NO_PROXY", "localhost,127.0.0.1,::1")
        model = cli_model(spec["model"])
        env = {"ANTHROPIC_BASE_URL": BASE_URL, "ANTHROPIC_AUTH_TOKEN": read_key(self.key_file) or "",
               "ANTHROPIC_MODEL": model,
               # Claude Code's opus/sonnet/haiku aliases, side requests and subagents must stay on DeepSeek too
               "ANTHROPIC_DEFAULT_OPUS_MODEL": model, "ANTHROPIC_DEFAULT_SONNET_MODEL": cli_model(FAST),
               "ANTHROPIC_DEFAULT_HAIKU_MODEL": FAST, "CLAUDE_CODE_SUBAGENT_MODEL": FAST,
               # a domestic service: no need to go through the proxy
               "NO_PROXY": f"{no_proxy},api.deepseek.com", "no_proxy": f"{no_proxy},api.deepseek.com"}
        if model.endswith("[1m]"):
            env["CLAUDE_CODE_AUTO_COMPACT_WINDOW"] = "786432"  # DeepSeek's advice: compact at 3/4 of the window
        return env
