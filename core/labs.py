"""Labs: a project folder, a PI and some roles. Roles are long-lived; their sessions are work records.

Long-term memory lives in <lab>/.lab/ (decisions, tasks, notes), never only inside one session:
    lab.json          name, roles
    decisions.md      decisions worth keeping (lab note)
    notes.md          project notes
    tasks.json        task board (lab assign)
    transcript.jsonl  every message between roles, for the APP
"""

import asyncio
import json
import logging
import re
import time
import uuid
from pathlib import Path

from core.bus import EventBus
from core.config import DATA, read_json, write_json
from core.providers import model_name
from core.sessions import SessionManager

log = logging.getLogger("labs")

REGISTRY = DATA / "labs.json"
SECRETARY = "secretary"
ASK_WAIT = 540  # seconds a `lab ask` blocks; agents' shell tools time out at ~10 min
MAX_CHAIN = 5

KIND_CN = {"pi": "PI", "worker": "执行", "reviewer": "复核"}

TEMPLATES = {
    "solo": [],
    "lead_review": [
        {"id": "reviewer", "title": "复核", "kind": "reviewer", "duty": "审查 PI 的方案、代码和结论，只给意见，不改文件。",
         "provider": "codex", "model": "gpt-6-astra", "effort": "max"},
    ],
    "lead_split": [
        {"id": "p1", "title": "执行 P1", "kind": "worker", "duty": "负责 PI 分给你的第一部分工作。",
         "provider": "claude", "model": "claude-sonnet-5-5", "effort": "high"},
        {"id": "p2", "title": "执行 P2", "kind": "worker", "duty": "负责 PI 分给你的第二部分工作。",
         "provider": "codex", "model": "gpt-6-astra", "effort": "high"},
    ],
}

PI_RULES = """你对本实验室的技术问题有决策权，可以自己做，也可以分给成员。以下情况必须先用 `lab report "..."` 请示用户，等用户答复后再做：
- 改变研究方向或范围
- 不可逆的操作
- 复核意见和你冲突、你无法裁决
- 大量占用 GPU 或时间的实验
- 任何对外发布的内容"""

ROLE_RULES = {
    "reviewer": "你只读：只给意见，不改任何文件。",
    "worker": "你负责执行分给你的任务。做完直接回复结果，结果会自动交回给派任务的人。",
}


class LabError(Exception):
    pass


def full_record(r) -> str:
    """What a role hands back to whoever asked it: its last reply, plus everything else it said and did in that
    turn. A role often states facts mid-turn ("deleted X") and then writes a long final answer; the asker must
    see both, and the commands actually run, to report truthfully."""
    if not r.ok:
        what = "被叫停了" if r.extra.get("cancelled") else f"出错了：{r.error}"
        body = f"对方这一轮{what}"
    else:
        body = r.text
    final = (r.text or "").strip()
    said = [t.strip() for t in r.extra.get("texts", []) if t.strip() and t.strip() != final]
    acts = r.extra.get("actions", [])
    if not (said or acts):
        return body
    parts = [body, "——\n（上面是对方最后的回复。下面是这一轮的完整过程，供你核对；转告时以实际做过的操作为准。）"]
    if said:
        quoted = "\n".join("> " + t.replace("\n", "\n> ") for t in said)
        parts.append("它中途说过的话：\n" + (quoted if len(quoted) <= 4000 else quoted[:4000] + "\n> …（后面省略）"))
    if acts:
        mark = {True: "✓", False: "✗", None: "·"}
        lines = [f"- {mark[a.get('ok')]} {a['text']}" for a in acts[:60]]
        if len(acts) > 60:
            lines.append(f"- …还有 {len(acts) - 60} 项")
        parts.append("它实际做过的操作（✓ 成功，✗ 失败）：\n" + "\n".join(lines))
    return "\n\n".join(parts)


def key_of(lab_id: str, role_id: str) -> str:
    return f"lab:{lab_id}:{role_id}"


def parse_key(key: str) -> tuple[str, str] | None:
    m = re.fullmatch(r"lab:([\w-]+):([\w-]+)", key or "")
    return (m.group(1), m.group(2)) if m else None


def _slug(text: str, fallback: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:32] or fallback


class Labs:
    def __init__(self, sessions: SessionManager, bus: EventBus, cfg: dict):
        self.sessions = sessions
        self.bus = bus
        self.root = Path(cfg.get("labs_root", "~/Desktop")).expanduser()
        self.labs: dict[str, dict] = {}
        self.tickets: dict[str, asyncio.Future] = {}
        self.waits_on: dict[str, str] = {}  # caller -> target while a `lab ask` blocks the caller
        self._bg: set[asyncio.Task] = set()
        for entry in read_json(REGISTRY, {"labs": []})["labs"]:
            lab = read_json(Path(entry["path"]) / ".lab/lab.json", None)
            if lab:
                lab["path"] = entry["path"]
                self.labs[lab["id"]] = lab
                for role in lab["roles"]:
                    self._ensure_session(lab, role)
        sessions.brief_for = self.brief_for

    # ---------------------------------------------------------------- storage
    def _save(self, lab: dict):
        d = Path(lab["path"]) / ".lab"
        write_json(d / "lab.json", {k: v for k, v in lab.items() if k != "path"})
        write_json(REGISTRY, {"labs": [{"id": l["id"], "path": l["path"]} for l in self.labs.values()]})
        self.bus.publish("labs", labs=self.listing())

    def _ensure_session(self, lab: dict, role: dict):
        key = key_of(lab["id"], role["id"])
        self.sessions.ensure(key, label=f"{lab['name']} · {role['title']}", provider=role["provider"],
                             model=role["model"], effort=role["effort"], cwd=lab["path"],
                             permission="read" if role["kind"] == "reviewer" else "write", add_dirs=[])
        return key

    def get(self, lab_id: str) -> dict:
        if lab_id not in self.labs:
            raise LabError(f"没有这个实验室：{lab_id}")
        return self.labs[lab_id]

    def role(self, lab: dict, role_id: str) -> dict:
        for r in lab["roles"]:
            if r["id"] == role_id:
                return r
        raise LabError(f"「{lab['name']}」里没有成员 {role_id}。成员有：{', '.join(r['id'] for r in lab['roles'])}")

    # ---------------------------------------------------------------- create / edit
    def create(self, name: str, mode: str, path: str | None, template: str, pi: dict) -> dict:
        name = name.strip()
        if not name:
            raise LabError("实验室需要一个名字")
        folder = Path(path).expanduser() if path else self.root / name
        if mode == "import":
            if not folder.is_dir():
                raise LabError(f"文件夹不存在：{folder}")
        else:
            if folder.exists():
                raise LabError(f"文件夹已存在：{folder}（要用已有文件夹请选“导入”）")
            folder.mkdir(parents=True)
        folder = folder.resolve()
        if any(Path(l["path"]) == folder for l in self.labs.values()):
            raise LabError("这个文件夹已经是一个实验室了")
        lab_id = _slug(folder.name, f"lab-{len(self.labs) + 1}")
        while lab_id in self.labs:
            lab_id += "-2"
        d = folder / ".lab"
        d.mkdir(exist_ok=True)
        for fname, head in (("decisions.md", f"# {name} · 决策记录\n\n"), ("notes.md", f"# {name} · 项目笔记\n\n")):
            if not (d / fname).exists():
                (d / fname).write_text(head, encoding="utf-8")
        if not (d / "tasks.json").exists():
            write_json(d / "tasks.json", [])
        roles = [{"id": "pi", "title": "PI", "kind": "pi", "duty": "本实验室的最高技术负责人：定方案、拆任务、协调成员、验收结果。",
                  "provider": pi.get("provider", "claude"), "model": pi.get("model", "claude-opus-5-5"),
                  "effort": pi.get("effort", "max")}]
        roles += [dict(r) for r in TEMPLATES.get(template, [])]
        lab = {"id": lab_id, "name": name, "path": str(folder), "created": time.time(), "template": template, "roles": roles}
        self.labs[lab_id] = lab
        for r in roles:
            self._ensure_session(lab, r)
        self._save(lab)
        self.log(lab, {"kind": "system", "text": f"实验室创建（{'导入' if mode == 'import' else '新建'}：{folder}）"})
        return lab

    def reorder(self, ids: list[str]):
        """Order of the lab cards on HQ (drag and drop); unknown ids are ignored, missing ones keep their place."""
        ordered = [i for i in ids if i in self.labs] + [i for i in self.labs if i not in ids]
        self.labs = {i: self.labs[i] for i in ordered}
        write_json(REGISTRY, {"labs": [{"id": l["id"], "path": l["path"]} for l in self.labs.values()]})
        self.bus.publish("labs", labs=self.listing())

    def remove(self, lab_id: str):
        """Unregister only: the folder and its .lab/ memory stay on disk."""
        lab = self.get(lab_id)
        for r in lab["roles"]:
            self.sessions.remove(key_of(lab_id, r["id"]))
        del self.labs[lab_id]
        write_json(REGISTRY, {"labs": [{"id": l["id"], "path": l["path"]} for l in self.labs.values()]})
        self.bus.publish("labs", labs=self.listing())

    def add_role(self, lab_id: str, title: str, kind: str, duty: str, provider: str, model: str, effort: str) -> dict:
        lab = self.get(lab_id)
        if kind not in ("worker", "reviewer"):
            raise LabError("岗位类型只能是执行或复核")
        rid = _slug(title, "")
        if not rid or any(r["id"] == rid for r in lab["roles"]):
            n = 1
            while any(r["id"] == f"m{n}" for r in lab["roles"]):
                n += 1
            rid = f"m{n}"
        role = {"id": rid, "title": title.strip() or KIND_CN[kind], "kind": kind, "duty": duty.strip(),
                "provider": provider, "model": model, "effort": effort}
        lab["roles"].append(role)
        self._ensure_session(lab, role)
        self._save(lab)
        self._tell_pi(lab, f"新成员加入：{role['id']}（{role['title']} · {model_name(provider, model)}）。职责：{role['duty'] or '未写'}")
        self.log(lab, {"kind": "system", "text": f"新增岗位 {role['title']}（{role['id']}）"})
        return role

    def update_role(self, lab_id: str, role_id: str, **changes) -> dict:
        lab = self.get(lab_id)
        role = self.role(lab, role_id)
        allowed = {k: v for k, v in changes.items() if k in ("title", "duty", "provider", "model", "effort") and v is not None}
        role.update(allowed)
        key = key_of(lab_id, role_id)
        self.sessions.update(key, label=f"{lab['name']} · {role['title']}", provider=role["provider"],
                             model=role["model"], effort=role["effort"])
        self._save(lab)
        return role

    def remove_role(self, lab_id: str, role_id: str):
        lab = self.get(lab_id)
        if role_id == "pi":
            raise LabError("PI 不能删除，可以换模型")
        role = self.role(lab, role_id)
        lab["roles"].remove(role)
        self.sessions.remove(key_of(lab_id, role_id))
        self._save(lab)
        self._tell_pi(lab, f"成员 {role_id}（{role['title']}）已被移出实验室。")

    def rotate(self, lab_id: str, role_id: str):
        lab = self.get(lab_id)
        role = self.role(lab, role_id)
        self.sessions.rotate(key_of(lab_id, role_id))
        self.log(lab, {"kind": "system", "text": f"{role['title']} 开了新会话；旧会话保留可查"})

    def candidates(self, lab_id: str, role_id: str) -> list[dict]:
        lab = self.get(lab_id)
        role = self.role(lab, role_id)
        adapter = self.sessions.adapters.get(role["provider"])
        in_use = {s.get("session_id") for s in self.sessions.specs.values()}
        return [{**c, "in_use": c["id"] in in_use} for c in (adapter.list_sessions(lab["path"]) if adapter else [])]

    def adopt(self, lab_id: str, role_id: str, session_id: str, title: str = ""):
        lab = self.get(lab_id)
        role = self.role(lab, role_id)
        key = key_of(lab_id, role_id)
        if any(s.get("session_id") == session_id and k != key for k, s in self.sessions.specs.items()):
            raise LabError("这个会话已经被别的岗位用着了")
        self.sessions.adopt(key, session_id, title)
        self.log(lab, {"kind": "system", "text": f"{role['title']} 接续了已有会话：{title or session_id}"})

    # ---------------------------------------------------------------- briefing
    def brief_for(self, key: str) -> str | None:
        parsed = parse_key(key)
        if not parsed or parsed[0] not in self.labs:
            return None
        lab = self.labs[parsed[0]]
        try:
            role = self.role(lab, parsed[1])
        except LabError:
            return None
        members = "\n".join(
            f"- {r['id']}：{r['title']}（{KIND_CN[r['kind']]} · {model_name(r['provider'], r['model'])}"
            f"{' · 只读' if r['kind'] == 'reviewer' else ''}）{'← 你' if r is role else ''}" for r in lab["roles"])
        boss = "用户（经秘书）" if role["kind"] == "pi" else "PI"
        lines = [
            "[岗位说明 · 系统]",
            f"你是「{lab['name']}」实验室的 {role['title']}（{KIND_CN[role['kind']]}）。",
            f"职责：{role['duty'] or '见 PI 的安排'}",
            f"项目目录：{lab['path']}",
            f"你直接向 {boss} 负责。实验室成员：",
            members,
            "长期记忆在 .lab/ 里：decisions.md（决策记录）、tasks.json（任务板）、notes.md（项目笔记）。新会话开工前先读这几个文件。",
        ]
        if role["provider"] in ("claude", "agy", "deepseek", "kimi"):
            lines.append('沟通用 `lab` 命令：`lab ask <成员> "..."`（等对方回复）、`lab assign <成员> "..."`（派任务，'
                         '对方做完结果自动交回给你）、`lab status`、`lab note "..."`（记一条重要决定到 decisions.md）。')
        else:
            lines.append("你在沙箱里运行，没有 `lab` 命令。直接回复即可，你的回复会自动交回给提问的人。")
        lines.append(PI_RULES if role["kind"] == "pi" else ROLE_RULES[role["kind"]])
        lines.append("你最后一段回复会交给提问或派任务的人，中途的话别人不一定看到：把这一轮做了什么、"
                     "删了或改了什么、结果如何，在最后完整写一遍。")
        lines.append("消息开头的标签说明来源：[来自 …] 是其他成员；[用户直接指示 · 最高优先级] 是用户本人，优先执行。")
        lines.append("[/岗位说明]")
        return "\n".join(lines)

    # ---------------------------------------------------------------- transcript / tasks
    def log(self, lab: dict, row: dict):
        row = {"ts": time.time(), **row}
        with open(Path(lab["path"]) / ".lab/transcript.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        self.bus.publish("lab_event", lab=lab["id"], row=row)

    def transcript(self, lab_id: str, limit: int = 200) -> list[dict]:
        path = Path(self.get(lab_id)["path"]) / ".lab/transcript.jsonl"
        if not path.exists():
            return []
        return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines()[-limit:] if l.strip()]

    def tasks(self, lab_id: str) -> list[dict]:
        return read_json(Path(self.get(lab_id)["path"]) / ".lab/tasks.json", [])

    def _save_tasks(self, lab: dict, tasks: list[dict]):
        write_json(Path(lab["path"]) / ".lab/tasks.json", tasks)
        self.bus.publish("lab_tasks", lab=lab["id"], tasks=tasks)

    def _tell_pi(self, lab: dict, text: str):
        """A notice the PI sees at the start of its next turn, without spending a turn now."""
        self.sessions.add_note(key_of(lab["id"], "pi"), text)

    # ---------------------------------------------------------------- listing
    def listing(self) -> list[dict]:
        out = []
        for lab in self.labs.values():
            tasks = self.tasks(lab["id"])
            roles = []
            for r in lab["roles"]:
                key = key_of(lab["id"], r["id"])
                spec = self.sessions.specs.get(key, {})
                roles.append({**r, "key": key, "state": self.sessions.state.get(key, "idle"),
                              "by": self.sessions.external_by.get(key),
                              "session_id": spec.get("session_id"),
                              "past_sessions": spec.get("past_sessions", [])})
            out.append({"id": lab["id"], "name": lab["name"], "path": lab["path"], "created": lab.get("created"),
                        "roles": roles, "open_tasks": sum(t["status"] in ("todo", "doing") for t in tasks)})
        return out

    # ---------------------------------------------------------------- user → role (intervention)
    def user_message(self, key: str, text: str):
        lab_id, role_id = parse_key(key)
        lab = self.get(lab_id)
        role = self.role(lab, role_id)
        self.sessions.submit(key, text, via="app", label="用户直接指示 · 最高优先级", priority=True)
        self.log(lab, {"kind": "user", "to": role["title"], "text": text})
        if role_id != "pi":
            self._tell_pi(lab, f"用户直接给 {role_id}（{role['title']}）下了指示：{text}")

    # ---------------------------------------------------------------- agent commands (bin/lab)
    def _who(self, key: str) -> tuple[dict | None, str]:
        """(lab or None, human label) for a session key."""
        if key == SECRETARY:
            return None, "秘书"
        parsed = parse_key(key)
        if parsed and parsed[0] in self.labs:
            lab = self.labs[parsed[0]]
            try:
                return lab, f"{lab['name']} · {self.role(lab, parsed[1])['title']}"
            except LabError:
                pass
        raise LabError("只有秘书和实验室成员能用 lab 命令")

    def _title(self, key: str) -> str:
        """Short name for the lab feed: the role's title, or 秘书."""
        if key == SECRETARY:
            return "秘书"
        parsed = parse_key(key)
        try:
            return self.role(self.labs[parsed[0]], parsed[1])["title"]
        except (KeyError, LabError, TypeError):
            return key

    def _resolve(self, caller: str, target: str) -> tuple[dict, dict, str]:
        caller_lab, _ = self._who(caller)
        target = target.strip()
        if "/" in target:
            lab_part, role_part = target.split("/", 1)
            lab = self.labs.get(lab_part) or next((l for l in self.labs.values() if l["name"] == lab_part), None)
            if not lab:
                raise LabError(f"没有这个实验室：{lab_part}。有：{', '.join(self.labs) or '（还没有）'}")
        elif caller_lab:
            lab, role_part = caller_lab, target
        else:
            lab = self.labs.get(target) or next((l for l in self.labs.values() if l["name"] == target), None)
            if not lab:
                raise LabError(f"秘书要写成 <实验室>/<成员>，比如 {next(iter(self.labs), 'smolvla')}/pi")
            role_part = "pi"
        role = self.role(lab, role_part or "pi")
        return lab, role, key_of(lab["id"], role["id"])

    def _check_chain(self, caller: str, target_key: str, chain: list[str]):
        if target_key == caller:
            raise LabError("不能问自己")
        if target_key in set(chain) | {caller}:
            raise LabError("对方正在等你的回复，不能反过来问它（会互相等待）。直接回复它即可。")
        t, seen = target_key, set()
        while t in self.waits_on and t not in seen:  # is the target (indirectly) blocked waiting on the caller?
            seen.add(t)
            t = self.waits_on[t]
            if t == caller:
                raise LabError("对方正在等你的回复，不能反过来问它（会互相等待）。用 `lab tell` 留言，或直接回复。")
        if len(chain) >= MAX_CHAIN:
            raise LabError("转问的层级太深了，请直接处理或向上回复")

    async def ask(self, caller: str, target: str, text: str, chain: list[str]) -> dict:
        lab, role, tkey = self._resolve(caller, target)
        self._check_chain(caller, tkey, chain)
        caller_lab, who = self._who(caller)
        fut = self.sessions.submit(tkey, text, via="lab", label=f"来自 {who}", chain=tuple(chain) + (caller,))
        self.log(lab, {"kind": "ask", "from": self._title(caller), "to": role["title"], "text": text})
        ticket = uuid.uuid4().hex[:8]
        self.tickets[ticket] = fut
        fut.add_done_callback(lambda f: self._log_reply(lab, role, self._title(caller), f))
        self.waits_on[caller] = tkey
        try:
            return await self.wait(ticket)
        finally:
            self.waits_on.pop(caller, None)

    def tell(self, caller: str, target: str, text: str) -> dict:
        """Leave a message that starts a turn for the target; nobody waits for the reply."""
        lab, role, tkey = self._resolve(caller, target)
        if tkey == caller:
            raise LabError("不能给自己留言")
        _, who = self._who(caller)
        self.sessions.submit(tkey, text, via="lab", label=f"来自 {who}（留言）")
        self.log(lab, {"kind": "tell", "from": self._title(caller), "to": role["title"], "text": text})
        return {"text": f"已转给 {role['id']}（{role['title']}）。"}

    def _log_reply(self, lab: dict, role: dict, to: str, fut: asyncio.Future):
        if fut.cancelled():
            return
        r = fut.result()
        self.log(lab, {"kind": "reply", "from": role["title"], "to": to, "text": r.text if r.ok else f"（出错：{r.error}）"})

    async def wait(self, ticket: str) -> dict:
        fut = self.tickets.get(ticket)
        if fut is None:
            raise LabError("没有这个回执号")
        try:
            r = await asyncio.wait_for(asyncio.shield(fut), ASK_WAIT)
        except asyncio.TimeoutError:
            return {"done": False, "ticket": ticket,
                    "text": f"对方还在处理。稍后用 `lab result {ticket}` 取回回复（每次最多等 9 分钟）。"}
        self.tickets.pop(ticket, None)
        return {"done": True, "text": full_record(r)}

    def assign(self, caller: str, target: str, text: str, chain: list[str]) -> dict:
        lab, role, tkey = self._resolve(caller, target)
        self._check_chain(caller, tkey, [])  # async: the caller is not blocked, so no deadlock
        _, who = self._who(caller)
        tasks = self.tasks(lab["id"])
        tid = max((t["id"] for t in tasks), default=0) + 1
        task = {"id": tid, "title": text.strip().splitlines()[0][:80], "detail": text, "owner": role["id"],
                "by": caller, "by_label": who, "status": "doing", "created": time.time(), "result": None}
        tasks.append(task)
        self._save_tasks(lab, tasks)
        fut = self.sessions.submit(tkey, f"{text}\n\n（做完直接回复结果，会自动交回给 {who}。）", via="lab",
                                   label=f"任务 #{tid} · 来自 {who}")
        self.log(lab, {"kind": "assign", "from": self._title(caller), "to": role["title"], "task": tid, "text": text})
        def done(f):
            t = asyncio.get_running_loop().create_task(self._task_done(lab, role, task, caller, f))
            self._bg.add(t)
            t.add_done_callback(self._bg.discard)
        fut.add_done_callback(done)
        return {"task": tid, "text": f"已把任务 #{tid} 交给 {role['id']}（{role['title']}）。做完后结果会作为新消息交回给你。"}

    async def _task_done(self, lab: dict, role: dict, task: dict, caller: str, fut: asyncio.Future):
        r = fut.result()
        tasks = self.tasks(lab["id"])
        for t in tasks:
            if t["id"] == task["id"]:
                t.update(status="done" if r.ok else ("cancelled" if r.extra.get("cancelled") else "failed"),
                         finished=time.time(), result=(r.text if r.ok else r.error)[:4000])
        self._save_tasks(lab, tasks)
        self.log(lab, {"kind": "task_done", "from": role["title"], "to": self._title(caller), "task": task["id"], "ok": r.ok,
                       "text": r.text if r.ok else r.error})
        if caller in self.sessions.specs:
            status = "完成" if r.ok else "没有完成"
            self.sessions.submit(caller, full_record(r), via="lab", label=f"任务 #{task['id']} {status} · 来自 {role['title']}",
                                 telegram=caller == SECRETARY)

    def report(self, caller: str, text: str) -> dict:
        lab, who = self._who(caller)
        if lab is None:
            raise LabError("秘书不需要 report，直接回复用户即可")
        self.sessions.submit(SECRETARY, text, via="lab", label=f"{who} 上报", telegram=True)
        self.log(lab, {"kind": "report", "from": self._title(caller), "to": "秘书", "text": text})
        return {"text": "已上报给秘书，秘书会转告用户。用户的答复会作为新消息发给你。"}

    def note(self, caller: str, text: str) -> dict:
        lab, who = self._who(caller)
        if lab is None:
            raise LabError("秘书的备忘写在自己目录的 notes.md 里")
        with open(Path(lab["path"]) / ".lab/decisions.md", "a", encoding="utf-8") as f:
            f.write(f"- **{time.strftime('%Y-%m-%d %H:%M')}** · {who}：{text.strip()}\n")
        self.log(lab, {"kind": "note", "from": self._title(caller), "text": text})
        return {"text": "已记入 .lab/decisions.md"}

    def status(self, caller: str) -> dict:
        lab, _ = self._who(caller)
        labs = [lab] if lab else list(self.labs.values())
        if not labs:
            return {"text": "还没有实验室。"}
        out = []
        for l in labs:
            out.append(f"# {l['name']}（{l['id']}） {l['path']}")
            for r in l["roles"]:
                st = "工作中" if self.sessions.state.get(key_of(l["id"], r["id"])) == "working" else "空闲"
                out.append(f"- {r['id']}：{r['title']} · {model_name(r['provider'], r['model'])} · {st}")
            open_tasks = [t for t in self.tasks(l["id"]) if t["status"] in ("todo", "doing")]
            for t in open_tasks:
                out.append(f"  任务 #{t['id']} → {t['owner']}：{t['title']}")
        return {"text": "\n".join(out)}
