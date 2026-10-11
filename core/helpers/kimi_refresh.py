"""Run with Kimi CLI's own Python: refresh its OAuth token through its own code (file lock + correct storage)."""

import asyncio

from kimi_cli.auth.oauth import OAuthManager
from kimi_cli.config import load_config


async def main():
    await OAuthManager(load_config()).ensure_fresh()


asyncio.run(main())
