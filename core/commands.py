"""Slash commands in the APP's chat box, as in a CLI: a menu while you type "/", run without asking the model.

Three kinds:
  principal  Principal's own, for every role: /usage (this vendor's quota), /new, /stop, /terminal, /help
  cli        the CLI's own read-only commands, run once in print mode (Gemini: /credits, /skills, ...)
  terminal   everything Claude Code knows, typed into the role's always-on terminal; the APP switches to it
A command never reaches the model: what it prints goes into the conversation as a command row.
"""

import asyncio
import json
import logging
import re
import shutil
import time
from datetime import datetime
from pathlib import Path

from core.agents.base import clean_env

log = logging.getLogger("commands")

ACCOUNT_OF = {"claude": "claude", "deepseek": "deepseek", "codex": "codex", "kimi": "kimi", "agy": "gemini"}

PRINCIPAL = [
    ("/usage", "看这家账号的额度和余额"),
    ("/new", "换一位新人：现在这位先写交接再离岗（加\"不交接\"就直接换）"),
    ("/stop", "叫停正在进行的这一轮"),
    ("/help", "列出这里能用的命令"),
]
TERMINAL_ONLY = ("/terminal", "切到这个岗位的终端")

# Gemini (agy) commands that print something and touch nothing in print mode
AGY = [("/credits", "剩余的 G1 点数"), ("/skills", "可用的技能"), ("/agents", "自定义 agent"), ("/changelog", "更新日志")]

# Claude Code: names come from the CLI itself (see claude_commands); these get a Chinese description
CLAUDE_CN = {
    "clear": "清空对话，开新会话", "compact": "压缩上下文，腾出空间", "context": "看上下文占用",
    "init": "生成项目说明 CLAUDE.md", "mcp": "管理 MCP 服务器和连接器", "agents": "管理子 agent", "config": "设置",
    "doctor": "检查安装是否正常", "loop": "按间隔反复执行一件事", "schedule": "定时任务", "code-review": "代码审查",
    "security-review": "安全审查", "ultrareview": "云端多 agent 审查（计费）", "simplify": "精简刚改的代码",
    "debug": "调试", "verify": "验证改动", "recap": "回顾这段对话", "insights": "使用情况分析", "rename": "给会话改名",
    "output-style": "回复风格", "autocompact": "自动压缩设置", "import": "导入", "goal": "设定目标并跟进",
    "batch": "批量任务", "usage-credits": "额外用量额度", "extra-usage": "额外用量", "list-agents": "列出 agent",
    "reload-plugins": "重新加载插件", "reload-skills": "重新加载技能", "skill-doctor": "检查技能",
    "help": "帮助", "status": "状态：版本、账号、模型", "resume": "换到另一个会话", "memory": "编辑记忆文件",
    "permissions": "工具权限", "hooks": "钩子", "export": "导出对话", "rewind": "回退到之前某一步", "tasks": "后台任务",
    "statusline": "状态栏设置", "add-dir": "添加工作目录",
}
INTERACTIVE_ONLY = ["help", "status", "resume", "memory", "permissions", "hooks", "export", "rewind", "tasks"]
# not offered: they change your own Claude Code defaults (model, effort; use the picker under the box), end the
# terminal (exit), or are internal
HIDDEN = {"model", "effort", "fast", "exit", "quit", "login", "logout", "heapdump", "color", "focus", "usage",
          "design-consent", "design-revoke", "team-onboarding", "auto-mode-setup", "workflow-launch-exec"}
PROBE_MODEL = "principal-probe-not-a-model"  # an unknown model: Claude Code lists its commands, then stops


def _when(ts) -> str:
    if not ts:
        return "—"
    if isinstance(ts, str):
        try:
            ts = datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return ts
    d = datetime.fromtimestamp(ts)
    return d.strftime("%H:%M") if d.date() == datetime.now().date() else d.strftime("%m-%d %H:%M")


WORDS = {"Weekly Limit Remaining": "每周", "Five Hour Limit Remaining": "5 小时",
         "Gemini Models": "Gemini", "Claude and GPT models": "Claude / GPT", "Remaining credits": "剩余点数",
         "Upgrade": "升级"}
HEADERS = {"/usage": ["模型", "额度", "剩余", "重置"], "/credits": ["项目", "内容"], "/skills": ["技能", "说明"],
           "/agents": ["agent", "说明"]}


def _table(text: str, command: str = "") -> str:
    """Tab-separated CLI output as a Markdown table (times local, labels in Chinese); else as a code block."""
    rows = [r.split("\t") for r in text.strip().splitlines() if r.strip()]
    if rows and len({len(r) for r in rows}) == 1 and len(rows[0]) > 1:
        cells = [[_when(c) if re.fullmatch(r"\d{4}-\d\d-\d\dT[\d:.]+Z?", c) else WORDS.get(c, c) for c in r] for r in rows]
        head = HEADERS.get(command) or ["名称", "说明"] if len(cells[0]) == 2 else HEADERS.get(command)
        head = head if head and len(head) == len(cells[0]) else [f"列 {i + 1}" for i in range(len(cells[0]))]
        return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
                         + ["| " + " | ".join(c.replace("|", "\\|") for c in r) + " |" for r in cells])
    return f"```\n{text.strip()}\n```" if text.strip() else "（没有输出）"


class Commands:
    def __init__(self, sessions, accounts, labs):
        self.sessions = sessions
        self.accounts = accounts
        self.labs = labs
        self._claude: dict[str, tuple[float, list[str]]] = {}  # cwd -> (when, names)

    # ---- what can be typed ----
    async def claude_commands(self, spec: dict) -> list[str]:
        cwd = spec["cwd"]
        hit = self._claude.get(cwd)
        if hit and time.time() - hit[0] < 600:
            return hit[1]
        exe = shutil.which("claude") or str(Path.home() / ".local/bin/claude")
        names: list[str] = []
        try:
            proc = await asyncio.create_subprocess_exec(
                exe, "-p", "--output-format", "stream-json", "--verbose", "--model", PROBE_MODEL,
                "--no-session-persistence", cwd=cwd, env=clean_env(), stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            proc.stdin.write(b"x")
            proc.stdin.close()
            line = await asyncio.wait_for(proc.stdout.readline(), 30)
            init = json.loads(line)
            names = list(init.get("slash_commands") or [])
            proc.kill()
            await proc.wait()
        except (OSError, ValueError, asyncio.TimeoutError) as e:
            log.warning("could not list Claude Code commands: %s", e)
        self._claude[cwd] = (time.time(), names)
        return names

    async def listing(self, key: str) -> list[dict]:
        spec = self.sessions.specs[key]
        out = [{"name": n, "desc": d, "kind": "principal"} for n, d in PRINCIPAL]
        consoles = self.sessions.consoles
        if consoles and consoles.info(key)["capable"]:
            out.append({"name": TERMINAL_ONLY[0], "desc": TERMINAL_ONLY[1], "kind": "principal"})
        if spec["provider"] == "agy":
            out += [{"name": n, "desc": d, "kind": "cli"} for n, d in AGY]
        if spec["provider"] in ("claude", "deepseek") and consoles and consoles.running(key):
            names = await self.claude_commands(spec)
            seen = {c["name"][1:] for c in out}  # Principal's own /help and /usage come first
            for n in INTERACTIVE_ONLY + names:
                if n in seen or n in HIDDEN or n.startswith("_"):
                    continue
                seen.add(n)
                desc = CLAUDE_CN.get(n) or ("技能：" + n.split(":", 1)[1] if ":" in n else "")
                out.append({"name": f"/{n}", "desc": desc, "kind": "terminal"})
        return out

    # ---- running one ----
    async def run(self, key: str, text: str) -> dict:
        text = text.strip()
        name = text.split()[0]
        known = {c["name"]: c for c in await self.listing(key)}
        cmd = known.get(name)
        spec = self.sessions.specs[key]
        consoles = self.sessions.consoles
        if cmd is None and consoles and consoles.running(key) and spec["provider"] in ("claude", "deepseek"):
            cmd = {"name": name, "kind": "terminal"}  # a command of yours Claude Code knows (custom, plugin)
        if cmd is None:
            return self._record(key, text, f"没有这个命令：`{name}`。输入 `/` 看这里能用的命令。")
        kind = cmd["kind"]
        if kind == "terminal":
            c = consoles.live.get(key)
            if not c or not c.ready.is_set():
                return self._record(key, text, "终端还没准备好，稍后再试。")
            if c.busy:
                return self._record(key, text, "终端正在忙这一轮，结束后再试；也可以切到终端自己输入。")
            c.write(text.encode())
            await asyncio.sleep(0.3)  # let its command menu settle, then Enter
            c.write(b"\r")
            self._record(key, text, f"已在终端里执行 `{text}`，结果在终端里。")
            return {"switch": "term"}
        if kind == "cli":
            return self._record(key, text, await self._agy(spec, text))
        return await self._principal(key, spec, name, text)

    async def _agy(self, spec: dict, text: str) -> str:
        exe = shutil.which("agy") or str(Path.home() / ".local/bin/agy")
        try:
            proc = await asyncio.create_subprocess_exec(exe, "-p", text, cwd=spec["cwd"], env=clean_env(),
                                                        stdin=asyncio.subprocess.DEVNULL,
                                                        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            out, err = await asyncio.wait_for(proc.communicate(), 60)
        except (OSError, asyncio.TimeoutError) as e:
            return f"运行失败：{e}"
        text_out = out.decode(errors="replace") or err.decode(errors="replace")
        return _table(text_out, text.split()[0])

    async def _principal(self, key: str, spec: dict, name: str, text: str) -> dict:
        if name == "/help":
            rows = [f"| `{c['name']}` | {c['desc'] or '—'} |" for c in await self.listing(key)]
            return self._record(key, text, "| 命令 | 作用 |\n|---|---|\n" + "\n".join(rows))
        if name == "/stop":
            ok = self.sessions.cancel(key)
            return self._record(key, text, "已叫停这一轮。" if ok else "现在没有在进行的一轮。")
        if name == "/new":
            handoff = "不交接" not in text and "--no-handoff" not in text
            r = await self.sessions.replace(key, handoff)
            from core.labs import parse_key
            if parsed := parse_key(key):
                lab = self.labs.get(parsed[0])
                self.labs.log(lab, {"kind": "system", "text": f"{self.labs.role(lab, parsed[1])['title']} 换了一位新人"
                                                              f"（第 {r['tenure']} 任）" + ("，前任写了交接" if r["handoff"] else "")})
            return self._record(key, text, f"换了一位新人（第 {r['tenure']} 任）。"
                                + ("前任写了交接摘要，新人开工时会先读到。" if r["handoff"] else "没有写交接。")
                                + "前任的记录保留，可以在 ⋯ 菜单里翻看。")
        if name == "/terminal":
            return {"switch": "term"}
        if name == "/usage":
            if spec["provider"] == "agy":  # the CLI's own output, as you would see it there
                return self._record(key, text, await self._agy(spec, "/usage"))
            return self._record(key, text, await self._usage(spec))
        return self._record(key, text, f"没有这个命令：`{name}`。")

    async def _usage(self, spec: dict) -> str:
        acc_id = ACCOUNT_OF.get(spec["provider"], spec["provider"])
        acc = next((a for a in self.accounts.listing() if a["id"] == acc_id), None)
        if acc is None:
            return "左栏没有这家账号的额度信息。"
        lines = [f"**{acc['name']}**" + (f" · {acc['plan']}" if acc.get("plan") else "")]
        if acc.get("windows"):
            lines += ["", "| 额度 | 剩余 | 重置 |", "|---|---|---|"]
            for w in acc["windows"]:
                left = w.get("detail") or f"{max(0, 100 - round(w.get('used_pct') or 0))}%"
                lines.append(f"| {w['label']} | {left} | {_when(w.get('resets_at'))} |")
        if b := acc.get("balance"):
            sym = "¥" if b.get("currency") == "CNY" else "$" if b.get("currency") == "USD" else ""
            total = f" / {sym}{b['total']:.2f}" if b.get("total") else ""
            lines += ["", f"{b.get('label') or '余额'}：**{sym}{b['amount']:.2f}**{total}"]
        note = f"（{acc['note']}）" if acc.get("note") else ""
        lines += ["", f"更新于 {_when(acc.get('updated_at'))}{note}"]
        return "\n".join(lines)

    def _record(self, key: str, command: str, output: str) -> dict:
        spec = self.sessions.specs[key]
        self.sessions._append(key, {"role": "command", "command": command, "text": output, "ts": time.time(),
                                    "session_id": spec["session_id"]})
        self.sessions.bus.publish("history_changed", key=key)
        return {"text": output}
