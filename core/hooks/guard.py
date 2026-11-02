#!/usr/bin/env python3
"""Claude Code PreToolUse hook: a Bash command that matches a danger rule waits for your approval.

You are the boss, not the PI: you are asked only about what cannot be undone or reaches outside (sudo, disks,
git push, piping a download into a shell, the robot arm, wiping cron or a whole conda environment), deleting
outside the role's own lab folder, and killing processes wholesale. Inside its own folder a role decides for
itself: every turn is checkpointed there and can be undone, and it all shows in the lab's feed.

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


# ---- what is the role's own business ----
SAFE_ROOTS = [Path("/tmp"), Path("/var/tmp"), Path.home() / ".cache"]  # scratch space anyone may clear
# killing these by name hits every one of them, whoever started it
WHOLESALE = {"python", "python2", "python3", "bash", "sh", "zsh", "node", "java", "claude", "codex", "agy", "kimi",
             "electron", "ssh", "sshd", "systemd", "conda", "xorg", "gnome-shell", "code", "chrome", "firefox",
             "docker", "dockerd", "tmux", "screen", "principal"}
DELETERS = {"rm", "rmdir", "unlink", "shred", "trash-put", "trash", "srm"}


def own_dir() -> str | None:
    """The calling role's own folder (its lab, or the secretary's), from Principal's session list."""
    key = os.environ.get("LAB_SESSION_KEY")
    try:
        return os.path.realpath(json.loads((CORE_INFO.parent / "sessions.json").read_text())[key]["cwd"]) if key else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


class Scope:
    """Where a shell line runs: its folder (cd moves it), the variables it sets, the role's own folder."""

    def __init__(self, command: str, cwd: str, own: str | None):
        self.cwd, self.own = os.path.realpath(cwd or os.getcwd()), own
        self.vars = {m.group(1): m.group(2).strip("\"'") for m in
                     re.finditer(r"(?:^|[;&|\s])([A-Za-z_]\w*)=(\"[^\"]*\"|'[^']*'|[^\s;&|]+)", command)}

    def path(self, word: str) -> str | None:
        """The path a word names (a glob: its fixed part); None when it hides behind a variable we cannot see."""
        missing = []
        word = re.sub(r"\$\{?(\w+)\}?", lambda m: self.vars.get(m.group(1)) or (
            os.environ.get(m.group(1)) if m.group(1) in ("HOME", "USER") else missing.append(1) or ""), word)
        if missing or "$(" in word or "`" in word:
            return None
        word = os.path.expanduser(word)
        if any(c in word for c in "*?["):
            word = os.path.dirname(re.split(r"[*?\[]", word)[0] + "x")
        return os.path.realpath(os.path.join(self.cwd, word))

    def mine(self, word: str) -> bool:
        """Inside the role's own folder or scratch space, and not the whole of either."""
        p = self.path(word)
        if p is None:
            return False
        roots = ([self.own] if self.own else []) + [str(r) for r in SAFE_ROOTS]
        return any(p != r and p.startswith(r.rstrip("/") + "/") for r in roots)


def its_own_business(name: str, rest: list[str], scope: Scope) -> bool:
    """A command a danger rule caught, that the role may still do on its own say-so."""
    targets = [w for w in rest if not w.startswith("-")]
    if name in DELETERS:
        return bool(targets) and all(scope.mine(t) for t in targets)
    if name == "find":  # find <where> ... -delete
        where = rest[:next((i for i, w in enumerate(rest) if w.startswith(("-", "(", "!"))), len(rest))]
        return all(scope.mine(w) for w in (where or ["."]))
    if name == "chmod":
        return bool(targets[1:]) and all(scope.mine(t) for t in targets[1:])
    if name == "git":  # git rm, and throwing away uncommitted work: in its own repo, checkpoints can undo it
        return bool(scope.own) and (scope.cwd == scope.own or scope.cwd.startswith(scope.own + "/"))
    if name == "kill":
        return bool(targets) and all(re.fullmatch(r"\d+", t) and int(t) > 1 for t in targets) and "-1" not in rest
    if name in ("pkill", "killall"):
        if any(w in ("-u", "-U", "--euid", "--uid", "-g", "--pgroup") for w in rest):
            return False
        pattern = (targets[-1] if targets else "").strip("^$").lower()
        full = "-f" in rest or "--full" in rest
        return bool(pattern) and pattern not in WHOLESALE and (len(pattern) >= 6 if full else len(pattern) >= 4)
    return False


SSH_ARG = set("BbcDEeFIiJLlmOoPpQRSWw")  # ssh options that take a value
REMOTE_OWN = os.path.expanduser("~/principal")  # where code lives on a device; ~ reads the same on both sides


def ssh_remote(words: list[str]) -> tuple[str, str]:
    """(host, the command `ssh [options] host <command>` runs there); the command is '' for a login shell."""
    i = 0
    while i < len(words) and words[i].startswith("-") and words[i] != "--":
        flags = words[i][1:]
        i += 1
        for j, c in enumerate(flags):  # -i key takes the next word; -p22 carries its value; -tt are flags only
            if c in SSH_ARG:
                i += j == len(flags) - 1
                break
    i += i < len(words) and words[i] == "--"
    return (words[i] if i < len(words) else ""), " ".join(words[i + 1:])


def matches(command: str, cwd: str = "", own: str | None = None) -> list[str]:
    """Labels of the danger rules this shell line triggers that are yours to decide (empty: go ahead)."""
    rules = json.loads(RULES.read_text(encoding="utf-8"))
    hits = [r["label"] for r in rules if "raw" in r and re.search(r["raw"], command)]
    try:
        cmds = simple_commands(command)
    except ValueError:  # unbalanced quotes: judge every word as if it could be a command
        cmds = [[w] for w in re.findall(r"[\w./-]+", command)]
    scope = Scope(command, cwd, own)
    for words in cmds:
        name, rest = os.path.basename(words[0]), words[1:]
        if name == "cd" and rest:
            scope.cwd = scope.path(rest[0]) or scope.cwd
            continue
        if name == "ssh" and (remote := ssh_remote(rest))[1]:
            # a robot's keeper works on its device over ssh: the same rules there; its own folder there is
            # ~/principal (and /tmp), whoever's home that is
            hits += [f"{h}（在 {remote[0]} 上）" for h in matches(remote[1], "/", REMOTE_OWN)]
            continue
        if name == "git":  # global options come before the subcommand: git -C repo push
            while rest and rest[0].startswith("-"):
                rest = rest[2:] if rest[0] in ("-C", "-c", "--git-dir", "--work-tree", "--namespace") else rest[1:]
        args = " ".join(rest)
        for r in rules:
            if "raw" in r:
                continue
            if name in r.get("cmd", ()) or ("cmd_re" in r and re.match(r["cmd_re"], name)):
                if ("args" not in r or re.search(r["args"], args)) and not its_own_business(name, rest, scope):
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


SHELL_TOOLS = {"Bash", "Monitor", "Shell"}  # Claude Code: Bash, and Monitor (a command watched in the background);
                                           # Kimi CLI: Shell


def main():
    # --max-wait N: answer within N seconds. Kimi lets a hook run 600 s at most and then *allows* the call,
    # so its hook passes a shorter wait: an unanswered request must end as a refusal, never as a timeout.
    max_wait = int(sys.argv[sys.argv.index("--max-wait") + 1]) if "--max-wait" in sys.argv else 600
    data = json.load(sys.stdin)
    if data.get("tool_name") not in SHELL_TOOLS:
        return
    command = data.get("tool_input", {}).get("command", "")
    hits = matches(command, data.get("cwd", ""), own_dir())
    if not hits:
        return
    label = "、".join(hits)
    try:
        res = ask_core({"session_key": os.environ.get("LAB_SESSION_KEY", ""), "label": label,
                        "command": command, "cwd": data.get("cwd", ""),
                        "why": data.get("tool_input", {}).get("description", ""),  # the agent's own words
                        "timeout": max_wait}, wait=max_wait + 20)
    except Exception:
        decide("deny", f"这条命令属于「{label}」，需要用户确认，但 Principal 后台没有运行，无法请示，已拒绝。")
    if res.get("decision") == "allow":
        decide("allow", f"用户已确认（{label}）")
    why = "用户超时未答" if res.get("via") == "timeout" else "用户拒绝了"
    decide("deny", f"这条命令属于「{label}」，{why}，没有执行。不要换别的方式绕过；确实需要的话，先向用户说明原因。")


if __name__ == "__main__":
    main()
