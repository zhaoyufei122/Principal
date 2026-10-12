"""DeepSeek as an agent: Claude Code driven by DeepSeek's Anthropic-compatible API.

DeepSeek has no agent CLI of its own, but serves the Anthropic Messages API at /anthropic, so Claude Code runs
unchanged on it: same tools, same guard hook, same session files and history. Only the model service differs.
"""

import os
import re
from pathlib import Path

from core.agents.claude import ClaudeAdapter

BASE_URL = "https://api.deepseek.com/anthropic"
MODELS = [{"id": "deepseek-chat", "name": "DeepSeek Chat"}, {"id": "deepseek-reasoner", "name": "DeepSeek Reasoner"}]


def read_key(key_file: str) -> str | None:
    path = Path(key_file).expanduser()
    m = re.search(r"\bsk-[A-Za-z0-9]{20,}\b", path.read_text()) if path.exists() else None
    return m.group(0) if m else None


class DeepSeekAdapter(ClaudeAdapter):
    provider = "deepseek"

    def __init__(self, key_file: str):
        super().__init__()
        self.key_file = key_file

    def extra_env(self, spec: dict) -> dict:
        no_proxy = os.environ.get("NO_PROXY", "localhost,127.0.0.1,::1")
        return {"ANTHROPIC_BASE_URL": BASE_URL, "ANTHROPIC_AUTH_TOKEN": read_key(self.key_file) or "",
                "ANTHROPIC_MODEL": spec["model"], "ANTHROPIC_SMALL_FAST_MODEL": "deepseek-chat",
                # a domestic service: no need to go through the proxy
                "NO_PROXY": f"{no_proxy},api.deepseek.com", "no_proxy": f"{no_proxy},api.deepseek.com"}
