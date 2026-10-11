#!/usr/bin/env python3
"""Claude Code PreToolUse hook: a Bash command that matches a danger rule waits for your approval.

Standard library only (runs under /usr/bin/python3). No output = normal permission flow.
"""

import json
import os
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RULES = Path(__file__).with_name("guard_rules.json")
_LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # core is local: never proxy
CORE_INFO = Path(os.environ.get("LAB_SUPERVISOR_DATA", ROOT / "data")) / "core.json"


def matches(command: str) -> list[str]:
    rules = json.loads(RULES.read_text(encoding="utf-8"))
    return list(dict.fromkeys(r["label"] for r in rules if re.search(r["pattern"], command)))


def decide(decision: str, reason: str):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decision,
                                             "permissionDecisionReason": reason}}, ensure_ascii=False))
    sys.exit(0)


def ask_core(payload: dict) -> dict:
    info = json.loads(CORE_INFO.read_text())
    req = urllib.request.Request(
        f"http://127.0.0.1:{info['port']}/api/approval", data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "X-Lab-Token": info["token"]})
    with _LOCAL.open(req, timeout=890) as r:
        return json.load(r)


def main():
    data = json.load(sys.stdin)
    if data.get("tool_name") != "Bash":
        return
    command = data.get("tool_input", {}).get("command", "")
    hits = matches(command)
    if not hits:
        return
    label = "、".join(hits)
    try:
        res = ask_core({"session_key": os.environ.get("LAB_SESSION_KEY", ""), "label": label,
                        "command": command, "cwd": data.get("cwd", "")})
    except Exception:
        decide("deny", f"这条命令属于「{label}」，需要用户确认，但 Lab Supervisor 后台没有运行，无法请示，已拒绝。")
    if res.get("decision") == "allow":
        decide("allow", f"用户已确认（{label}）")
    why = "用户超时未答" if res.get("via") == "timeout" else "用户拒绝了"
    decide("deny", f"这条命令属于「{label}」，{why}，没有执行。不要换别的方式绕过；确实需要的话，先向用户说明原因。")


if __name__ == "__main__":
    main()
