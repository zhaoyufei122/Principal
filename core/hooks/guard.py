#!/usr/bin/env python3
"""Claude Code PreToolUse hook: a Bash command that matches a danger rule waits for your approval.

Standard library only (runs under /usr/bin/python3). No output = normal permission flow.
"""

import json
import os
import re
import shlex
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RULES = Path(__file__).with_name("guard_rules.json")
_LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # core is local: never proxy
CORE_INFO = Path(os.environ.get("LAB_SUPERVISOR_DATA", ROOT / "data")) / "core.json"


# programs that run another program: look at what they run too (sudo rm, xargs rm, timeout 60 python train.py)
WRAPPERS = {"sudo", "doas", "pkexec", "env", "nohup", "timeout", "nice", "ionice", "xargs", "exec", "command",
            "time", "stdbuf", "setsid", "watch", "strace", "chrt", "taskset", "unbuffer"}
SHELLS = {"bash", "sh", "zsh", "dash"}
OPERATORS = set(";&|()")


def simple_commands(command: str, depth: int = 0) -> list[list[str]]:
    """Split a shell line into the commands it actually runs, as word lists. Words inside quotes stay words,
    so `grep "rm"` is a grep, not an rm. Raises ValueError on unbalanced quotes."""
    lex = shlex.shlex(command, posix=True, punctuation_chars=";&|()<>")
    lex.whitespace_split = True
    lex.commenters = ""
    segments, cur = [], []
    for tok in lex:
        if tok and set(tok) <= OPERATORS:
            segments.append(cur)
            cur = []
        else:
            cur.append(tok)
    segments.append(cur)
    out = []
    for seg in segments:
        words, skip = [], False
        for tok in seg:  # drop redirections and their targets
            if skip:
                skip = False
            elif tok and set(tok) <= set("<>") or re.fullmatch(r"\d+[<>]+|&>", tok or ""):
                skip = True
            else:
                words.append(tok)
        while words and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0]):  # FOO=1 cmd
            words.pop(0)
        if not words:
            continue
        out.append(words)
        w = words
        while w and os.path.basename(w[0]) in WRAPPERS:
            w = w[1:]
            while w and (w[0].startswith("-") or re.fullmatch(r"\d+(\.\d+)?[smhd]?", w[0])):
                w = w[1:]
            if w:
                out.append(w)
        if os.path.basename(words[0]) in SHELLS and "-c" in words and depth < 3:
            i = words.index("-c")
            if i + 1 < len(words):
                out += simple_commands(words[i + 1], depth + 1)
    return out


def matches(command: str) -> list[str]:
    """Labels of the danger rules this shell line triggers (empty: harmless)."""
    rules = json.loads(RULES.read_text(encoding="utf-8"))
    hits = [r["label"] for r in rules if "raw" in r and re.search(r["raw"], command)]
    try:
        cmds = simple_commands(command)
    except ValueError:  # unbalanced quotes: judge every word as if it could be a command
        cmds = [[w] for w in re.findall(r"[\w./-]+", command)]
    for words in cmds:
        name, rest = os.path.basename(words[0]), words[1:]
        if name == "git":  # global options come before the subcommand: git -C repo push
            while rest and rest[0].startswith("-"):
                rest = rest[2:] if rest[0] in ("-C", "-c", "--git-dir", "--work-tree", "--namespace") else rest[1:]
        args = " ".join(rest)
        for r in rules:
            if "raw" in r:
                continue
            if name in r.get("cmd", ()) or ("cmd_re" in r and re.match(r["cmd_re"], name)):
                if "args" not in r or re.search(r["args"], args):
                    hits.append(r["label"])
    return list(dict.fromkeys(hits))


def decide(decision: str, reason: str):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decision,
                                             "permissionDecisionReason": reason}}, ensure_ascii=False))
    sys.exit(0)


def ask_core(payload: dict, wait: float = 890) -> dict:
    info = json.loads(CORE_INFO.read_text())
    req = urllib.request.Request(
        f"http://127.0.0.1:{info['port']}/api/approval", data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "X-Lab-Token": info["token"]})
    with _LOCAL.open(req, timeout=wait) as r:
        return json.load(r)


SHELL_TOOLS = {"Bash", "Shell"}  # Claude Code calls its shell tool Bash, Kimi CLI calls it Shell


def main():
    # --max-wait N: answer within N seconds. Kimi lets a hook run 600 s at most and then *allows* the call,
    # so its hook passes a shorter wait: an unanswered request must end as a refusal, never as a timeout.
    max_wait = int(sys.argv[sys.argv.index("--max-wait") + 1]) if "--max-wait" in sys.argv else 600
    data = json.load(sys.stdin)
    if data.get("tool_name") not in SHELL_TOOLS:
        return
    command = data.get("tool_input", {}).get("command", "")
    hits = matches(command)
    if not hits:
        return
    label = "、".join(hits)
    try:
        res = ask_core({"session_key": os.environ.get("LAB_SESSION_KEY", ""), "label": label,
                        "command": command, "cwd": data.get("cwd", ""),
                        "why": data.get("tool_input", {}).get("description", ""),  # the agent's own words
                        "timeout": max_wait}, wait=max_wait + 20)
    except Exception:
        decide("deny", f"这条命令属于「{label}」，需要用户确认，但 Lab Supervisor 后台没有运行，无法请示，已拒绝。")
    if res.get("decision") == "allow":
        decide("allow", f"用户已确认（{label}）")
    why = "用户超时未答" if res.get("via") == "timeout" else "用户拒绝了"
    decide("deny", f"这条命令属于「{label}」，{why}，没有执行。不要换别的方式绕过；确实需要的话，先向用户说明原因。")


if __name__ == "__main__":
    main()
