#!/usr/bin/env python3
"""Claude Code hook of Principal's always-on terminals (core/console.py).

Reports SessionStart, UserPromptSubmit, PreToolUse, Stop and StopFailure to core, and for PermissionRequest prints core's
decision. Standard library only (runs under /usr/bin/python3). Prints nothing else: whatever a SessionStart or
UserPromptSubmit hook prints is added to the conversation.
"""

import json
import os
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CORE_INFO = Path(os.environ.get("LAB_SUPERVISOR_DATA", ROOT / "data")) / "core.json"
_LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # core is local: never proxy


def main():
    key, cid = os.environ.get("LAB_SESSION_KEY"), os.environ.get("PRINCIPAL_CONSOLE")
    if not key or not cid:  # a Claude Code that Principal did not start
        return
    data = json.load(sys.stdin)
    wait = 890 if data.get("hook_event_name") == "PermissionRequest" else 8
    try:
        info = json.loads(CORE_INFO.read_text())
        req = urllib.request.Request(
            f"http://127.0.0.1:{info['port']}/api/console/hook",
            data=json.dumps({"key": key, "cid": cid, "data": data}).encode(),
            headers={"Content-Type": "application/json", "X-Lab-Token": info["token"]})
        with _LOCAL.open(req, timeout=wait) as r:
            out = json.load(r).get("output")
    except Exception:  # core gone or slow: Claude Code carries on as if there were no hook
        return
    if out:
        print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
