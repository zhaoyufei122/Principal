#!/usr/bin/env python3
"""Command gate for agent CLIs that have no usable pre-tool hook (agy in print mode).

data/gate/ holds symlinks named rm, sudo, git, kill, ... pointing here, and that directory goes first on the
agent's PATH. Each call is checked against the same guard_rules.json as the Claude hook: harmless calls run
the real program straight away; dangerous ones wait for your approval (Telegram or the APP).
Standard library only. Like the Claude hook, this stops ordinary commands, not a determined script.
"""

import os
import shlex
import sys
from pathlib import Path

HERE = Path(os.path.realpath(__file__)).parent
sys.path.insert(0, str(HERE))
from guard import ask_core, matches, own_dir  # noqa: E402  (same rules, same approval endpoint)


def real_program(name: str, gate_dir: str) -> str | None:
    for d in os.environ.get("PATH", "").split(os.pathsep):
        if not d or os.path.realpath(d) == gate_dir:
            continue
        p = os.path.join(d, name)
        if os.path.isfile(p) and os.access(p, os.X_OK) and os.path.realpath(p) != os.path.realpath(__file__):
            return p
    return None


def main():
    name = os.path.basename(sys.argv[0])
    gate_dir = os.path.realpath(os.path.dirname(os.path.abspath(sys.argv[0])))
    target = real_program(name, gate_dir)
    if target is None:
        sys.exit(f"{name}: command not found")
    command = shlex.join([name, *sys.argv[1:]])
    hits = matches(command, os.getcwd(), own_dir()) if os.environ.get("LAB_SESSION_KEY") else []
    if hits:
        label = "、".join(hits)
        try:
            res = ask_core({"session_key": os.environ.get("LAB_SESSION_KEY", ""), "label": label,
                            "command": command, "cwd": os.getcwd()})
        except Exception:
            res = {"decision": "deny", "via": "core"}
        if res.get("decision") != "allow":
            why = {"timeout": "用户超时未答", "core": "Principal 后台没有运行，无法请示"}.get(res.get("via"), "用户拒绝了")
            print(f"这条命令属于「{label}」，{why}，没有执行。不要换别的方式绕过；确实需要的话，先向用户说明原因。",
                  file=sys.stderr)
            sys.exit(126)
    os.execv(target, [target, *sys.argv[1:]])


if __name__ == "__main__":
    main()
