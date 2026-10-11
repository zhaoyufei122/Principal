"""Which vendors can fill a role, with their models and effort levels (for the APP's pickers)."""

from pathlib import Path

from core.config import read_json

CLAUDE_MODELS = [
    {"id": "claude-opus-5-5", "name": "Opus 5.5"},
    {"id": "claude-fable-5-1", "name": "Fable 5.1"},
    {"id": "claude-sonnet-5-5", "name": "Sonnet 5.5"},
    {"id": "claude-haiku-5-5", "name": "Haiku 5.5"},
]
CLAUDE_EFFORTS = ["low", "medium", "high", "xhigh", "max"]


def _codex_models() -> list[dict]:
    cache = read_json(Path.home() / ".codex/models_cache.json", {})
    rows = cache.get("models", []) if isinstance(cache, dict) else []
    out = []
    for m in rows:
        if isinstance(m, dict) and m.get("visibility", "list") == "list" and m.get("slug"):
            out.append({"id": m["slug"], "name": m.get("display_name") or m["slug"],
                        "efforts": [r.get("effort") for r in m.get("supported_reasoning_levels") or [] if r.get("effort")]})
    return out or [{"id": "gpt-6-astra", "name": "GPT-6-Astra", "efforts": ["low", "medium", "high", "xhigh", "max"]}]


def catalog() -> dict:
    codex = _codex_models()
    return {
        "claude": {"name": "Claude", "icon": "claude", "models": CLAUDE_MODELS, "efforts": CLAUDE_EFFORTS},
        "codex": {"name": "ChatGPT · Codex", "icon": "openai", "models": codex,
                  "efforts": sorted({e for m in codex for e in m["efforts"]},
                                    key=["low", "medium", "high", "xhigh", "max", "ultra"].index)},
    }


def model_name(provider: str, model: str) -> str:
    for m in catalog().get(provider, {}).get("models", []):
        if m["id"] == model:
            return m["name"]
    return model
