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
import subprocess
import time
import uuid
from pathlib import Path

from core import sandbox
from core.agents.deepseek import upgrade as upgrade_model
from core.bus import EventBus
from core.config import DATA, read_json, write_json
from core.providers import model_name
from core.sessions import SessionManager

log = logging.getLogger("labs")

REGISTRY = DATA / "labs.json"
ROBOTS = DATA / "robots"  # a robot's development home, unless you bring a folder of your own: kept out of the desktop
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

ROBOT_DUTY = "这台机器人的负责人：开发和维护它的接口（相机、雷达、机械臂……），替秘书和各实验室使用它。"

ROBOT_RULES = """你对这台机器人的技术问题有决策权。以下情况先用 `lab report "..."` 请示用户，等答复再做：
- 让它做可能伤到人、东西或它自己的动作（机械臂、底盘、夹爪），而用户没有明确要它做
- 刷系统、改网络、改开机启动这类做坏了就连不上它的操作
- 任何对外发布的内容"""

ROBOT_README = """# {name}

这台机器人的开发目录，由它的负责人（Principal 里专门负责它的 agent）维护。
秘书和各实验室要用它时找负责人，负责人用这里的接口完成。

## 接口

每做好一个接口写一条：名字、怎么调用、输出什么、放在设备上的哪里。

（还没有）

## 设备

型号、接线、驱动、要注意的地方。
"""

ROLE_RULES = {
    "reviewer": "你和 PI 平级，独立于 PI：核对 PI 和执行岗位的方案、代码和结论，只读，只给意见，不改任何文件。"
                "看到问题直接说清楚，不必迁就 PI；你和 PI 意见不一致、PI 又无法裁决时，PI 会请示用户。",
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
    changes = r.extra.get("changes")
    if not (said or acts or changes):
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
    if changes:
        word = {"A": "新增", "M": "修改", "D": "删除"}
        lines = [f"- {word.get(f['status'], f['status'])} {f['path']}"
                 + (f"（+{f['add']} −{f['del']}）" if f.get("add") is not None else "") for f in changes["files"][:60]]
        if changes["count"] > 60:
            lines.append(f"- …一共 {changes['count']} 个文件")
        if changes.get("concurrent"):
            lines.append(f"（这段时间 {'、'.join(changes['concurrent'])} 也在干活，上面可能包含它们的改动。）")
        parts.append("项目文件的实际改动（Principal 对比这一轮前后的文件得出，不依赖它自己的说法）：\n" + "\n".join(lines))
    return "\n\n".join(parts)


def key_of(lab_id: str, role_id: str) -> str:
    return f"lab:{lab_id}:{role_id}"


def parse_key(key: str) -> tuple[str, str] | None:
    m = re.fullmatch(r"lab:([\w-]+):([\w-]+)", key or "")
    return (m.group(1), m.group(2)) if m else None


def _slug(text: str, fallback: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:32] or fallback


def _placed(role: dict, have: dict, pi: dict | None) -> dict:
    """A role on a CLI this computer has (`have`: core.providers.catalog()). One whose CLI is not installed gets
    another vendor's: a reviewer preferably not the PI's, for a look of its own; else the PI's brain, or the first
    there is. `was` names the vendor it would have had. Without any CLI it is left as it is."""
    if not have or role["provider"] in have:
        return role
    pi_vendor = (pi or {}).get("provider")
    others = [p for p in have if p != pi_vendor]
    vendor = others[0] if others and role.get("kind") == "reviewer" else pi_vendor if pi_vendor in have else next(iter(have))
    from core.providers import strongest
    models = [m["id"] for m in have[vendor]["models"]]
    efforts = have[vendor].get("efforts") or []
    model = pi["model"] if pi and vendor == pi_vendor and pi.get("model") in models else (models or [""])[0]
    return {**role, "was": role["provider"], "provider": vendor, "model": model,
            "effort": role.get("effort") if role.get("effort") in efforts or not efforts else strongest(efforts)}


class Labs:
    def __init__(self, sessions: SessionManager, bus: EventBus, cfg: dict):
        self.sessions = sessions
        self.bus = bus
        self.root = Path(cfg.get("labs_root", "~/Desktop")).expanduser()
        self.labs: dict[str, dict] = {}
        self.tickets: dict[str, asyncio.Future] = {}
        self.waits_on: dict[str, str] = {}  # caller -> target while a `lab ask` blocks the caller
        self._bg: set[asyncio.Task] = set()
        self.runs = None       # core.runs.Runs, set in main
        self.protect = None    # core.protect.Protect, set in main
        self.approvals = None  # core.approvals.Approvals, set in main (task board: "waiting for your approval")
        self.resources = None  # core.resources.Resources, set in main (lab status lists them)
        self.attention = None  # core.attention.Attention, set in main (what waits for you)
        sessions.on_external.append(self.external_turn)
        # labs whose folder is not there now (in the trash, say): they stay on the list, so with the folder back
        # the lab is back too, members and all
        self.missing: list[dict] = []
        upgraded = []
        for entry in read_json(REGISTRY, {"labs": []})["labs"]:
            lab = read_json(Path(entry["path"]) / ".lab/lab.json", None)
            if lab:
                lab["path"] = entry["path"]
                self.labs[lab["id"]] = lab
                if sum(map(upgrade_model, lab["roles"])):  # a retired model name (see core/agents/deepseek.py)
                    upgraded.append(lab)
                for role in lab["roles"]:
                    self._ensure_session(lab, role)
            else:
                log.warning("%s: its folder or .lab/lab.json is gone; kept on the list until it is back", entry["path"])
                self.missing.append(entry)
        for lab in upgraded:  # once all are loaded: saving rewrites the lab registry
            self._save(lab)
        sessions.brief_for = self.brief_for

    # ---------------------------------------------------------------- storage
    def _save(self, lab: dict):
        d = Path(lab["path"]) / ".lab"
        write_json(d / "lab.json", {k: v for k, v in lab.items() if k != "path"})
        self._save_registry()
        self.bus.publish("labs", labs=self.listing())

    def _save_registry(self):
        here = {l["path"] for l in self.labs.values()}
        self.missing = [e for e in self.missing if e["path"] not in here]  # imported again
        write_json(REGISTRY, {"labs": [{"id": l["id"], "path": l["path"]} for l in self.labs.values()] + self.missing})

    def _ensure_session(self, lab: dict, role: dict, fresh: bool = False):
        """The role's session, in step with the roster: lab.json is what the APP shows, so it is what runs.
        `fresh`: a new role, which does not take over a session an earlier role under the same id left behind."""
        key = key_of(lab["id"], role["id"])
        attrs = dict(label=f"{lab['name']} · {role['title']}", provider=role["provider"], model=role["model"],
                     effort=role["effort"], cwd=lab["path"],
                     permission="read" if role["kind"] == "reviewer" else "write")
        self.sessions.ensure(key, fresh=fresh, add_dirs=[], **attrs)
        self.sessions.sync(key, **attrs)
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
    def create(self, name: str, mode: str, path: str | None, template: str, pi: dict,
               robot: str | None = None) -> dict:
        """A lab, or with `robot` (a resource id) the home of that robot's own agent: its keeper."""
        name = name.strip()
        if not name:
            raise LabError("实验室需要一个名字")
        inside = bool(robot) and not path and mode != "import"  # a robot's home inside Principal
        folder = Path(path).expanduser() if path else ROBOTS / name.replace("/", "-") if inside else self.root / name
        if mode == "import":
            if not folder.is_dir():
                raise LabError(f"文件夹不存在：{folder}")
        elif inside:  # a robot added again under its old name finds its code and notes where it left them
            folder.mkdir(parents=True, exist_ok=True)
            if not (folder / ".git").exists():  # its own repository: its agent sees this one, not Principal's
                try:
                    subprocess.run(["git", "init", "-q", str(folder)], capture_output=True, check=False)
                except OSError:
                    pass
        else:
            if folder.exists():
                raise LabError(f"文件夹已存在：{folder}（要用已有文件夹请选“导入”）")
            folder.mkdir(parents=True)
        folder = folder.resolve()
        if any(Path(l["path"]) == folder for l in self.labs.values()):
            raise LabError("这个文件夹已经是一个实验室了")
        before = read_json(folder / ".lab/lab.json", None) if mode == "import" and not robot else None
        if before and before.get("roles") and before.get("id"):
            if before["id"] not in self.labs:
                return self._restore(before, folder, name)
            return self._copy(before, folder, name)  # a copy of a lab that is still on the list
        lab_id = (robot if robot.startswith("robot") else f"robot-{robot}") if robot else _slug(folder.name, f"lab-{len(self.labs) + 1}")
        while lab_id in self.labs:
            lab_id += "-2"
        d = folder / ".lab"
        d.mkdir(exist_ok=True)
        for fname, head in (("decisions.md", f"# {name} · 决策记录\n\n"), ("notes.md", f"# {name} · 项目笔记\n\n")):
            if not (d / fname).exists():
                (d / fname).write_text(head, encoding="utf-8")
        if not (d / "tasks.json").exists():
            write_json(d / "tasks.json", [])
        if robot and not (folder / "README.md").exists():
            (folder / "README.md").write_text(ROBOT_README.format(name=name), encoding="utf-8")
        roles = [{"id": "pi", "title": "负责人" if robot else "PI", "kind": "pi",
                  "duty": ROBOT_DUTY if robot else "本实验室的最高技术负责人：定方案、拆任务、验收结果；可以自己动手，也可以派给执行岗位。",
                  "provider": pi.get("provider", "claude"), "model": pi.get("model", "claude-opus-5-5"),
                  "effort": pi.get("effort", "max")}]
        from core.providers import catalog
        have = catalog()
        roles[0] = _placed(roles[0], have, None)  # (the APP offers only installed CLIs; a script may name any)
        roles += self.team(template, roles[0], have)
        roles = [{k: v for k, v in r.items() if k != "was"} for r in roles]
        lab = {"id": lab_id, "name": name, "path": str(folder), "created": time.time(), "template": template, "roles": roles}
        if robot:
            lab.update(kind="robot", robot=robot)
        self.labs[lab_id] = lab
        for r in roles:
            self._ensure_session(lab, r, fresh=True)
        self._save(lab)
        what = "机器人的负责人上岗" if robot else "实验室创建"
        self.log(lab, {"kind": "system", "text": f"{what}（{'导入' if mode == 'import' else '新建'}：{folder}）"})
        return lab

    @staticmethod
    def team(template: str, pi: dict, have: dict | None = None) -> list[dict]:
        """The members a template starts with besides the PI, each on a CLI this computer has (see _placed)."""
        if have is None:
            from core.providers import catalog
            have = catalog()
        return [_placed(dict(r), have, pi) for r in TEMPLATES.get(template, [])]

    def _restore(self, lab: dict, folder: Path, name: str) -> dict:
        """A folder that was a lab before (taken off the list, or back from the trash) is that lab again: its members,
        and the sessions they were in if Principal still has them. A new team in it would take over the old members'
        ids, and with them the vendors and conversations of whoever had them before."""
        lab.update(name=name, path=str(folder))
        for r in lab["roles"]:
            upgrade_model(r)
        self.labs[lab["id"]] = lab
        for r in lab["roles"]:
            self._ensure_session(lab, r)
        self._save(lab)
        self.log(lab, {"kind": "system", "text": f"实验室恢复（导入：{folder}），原来的 {len(lab['roles'])} 个岗位都在"})
        return lab

    def _copy(self, lab: dict, folder: Path, name: str) -> dict:
        """A copy of the folder of a lab that is still on the list: a lab of its own with the same members (its tasks
        name them), under an id of its own. Its members start new conversations; the original's stay with it."""
        source_id = lab["id"]
        source = self.labs[source_id]["name"]
        lab_id = _slug(folder.name, f"lab-{len(self.labs) + 1}")
        while lab_id in self.labs:
            lab_id += "-2"
        lab = {k: v for k, v in lab.items() if k not in ("kind", "robot")}  # a robot has one keeper: the original
        lab.update(id=lab_id, name=name, path=str(folder), created=time.time())
        for r in lab["roles"]:
            upgrade_model(r)
        self.labs[lab_id] = lab
        for r in lab["roles"]:
            self._ensure_session(lab, r, fresh=True)
        self._save(lab)
        # its tasks were given by members of the original: in the copy, by the same roles of the copy (results and
        # sent-back work go to them, not to the original's)
        tasks = self.tasks(lab_id)
        for t in tasks:
            parsed = parse_key(t.get("by") or "")
            if parsed and parsed[0] == source_id and any(r["id"] == parsed[1] for r in lab["roles"]):
                t["by"] = key_of(lab_id, parsed[1])
                t["by_label"] = self._who(t["by"])[1]
        if tasks:
            self._save_tasks(lab, tasks)
        self.log(lab, {"kind": "system", "text": f"实验室导入（导入：{folder}）：是「{source}」的副本，"
                                                 f"{len(lab['roles'])} 个岗位照原样，对话从头开始"})
        return lab

    def rename(self, lab_id: str, name: str):
        """A robot renamed in the APP: its agent's home follows."""
        lab = self.get(lab_id)
        if name.strip() and name.strip() != lab["name"]:
            lab["name"] = name.strip()
            for r in lab["roles"]:
                self.sessions.update(key_of(lab_id, r["id"]), label=f"{lab['name']} · {r['title']}")
            self._save(lab)

    def reorder(self, ids: list[str]):
        """Order of the lab cards on HQ (drag and drop); unknown ids are ignored, missing ones keep their place."""
        ordered = [i for i in ids if i in self.labs] + [i for i in self.labs if i not in ids]
        self.labs = {i: self.labs[i] for i in ordered}
        self._save_registry()
        self.bus.publish("labs", labs=self.listing())

    def remove(self, lab_id: str):
        """Unregister only: the folder and its .lab/ memory stay on disk."""
        lab = self.get(lab_id)
        for r in lab["roles"]:
            self.sessions.remove(key_of(lab_id, r["id"]))
        del self.labs[lab_id]
        self._save_registry()
        if self.resources:  # what its members held or waited for goes to the next in line
            self.resources.forget(lambda k: (parse_key(k) or ("",))[0] == lab_id)
        self.bus.publish("labs", labs=self.listing())

    def add_role(self, lab_id: str, title: str, kind: str, duty: str, provider: str, model: str, effort: str,
                 session_id: str | None = None, session_title: str = "") -> dict:
        """A new member; with session_id it carries on a session you already had in this folder (a Kimi you
        worked with in a terminal, say), context and all."""
        lab = self.get(lab_id)
        if kind not in ("worker", "reviewer"):
            raise LabError("岗位类型只能是执行或复核")
        rid = _slug(title, "")
        if not rid or rid.isdigit() or any(r["id"] == rid for r in lab["roles"]):  # 分析员2 -> m1, not "2"
            n = 1
            while any(r["id"] == f"m{n}" for r in lab["roles"]):
                n += 1
            rid = f"m{n}"
        role = {"id": rid, "title": title.strip() or KIND_CN[kind], "kind": kind, "duty": duty.strip(),
                "provider": provider, "model": model, "effort": effort}
        if session_id and any(s.get("session_id") == session_id for s in self.sessions.specs.values()):
            raise LabError("这个会话已经被别的岗位用着了")
        lab["roles"].append(role)
        self._ensure_session(lab, role, fresh=True)
        if session_id:
            self.sessions.adopt(key_of(lab_id, rid), session_id, session_title)
        self._save(lab)
        self._tell_pi(lab, f"新成员加入：{role['id']}（{role['title']} · {model_name(provider, model)}）。职责：{role['duty'] or '未写'}")
        self.log(lab, {"kind": "system", "text": f"新增岗位 {role['title']}（{role['id']}）"
                                                 + (f"，接续已有会话：{session_title or session_id}" if session_id else "")})
        return role

    def update_role(self, lab_id: str, role_id: str, **changes) -> dict:
        lab = self.get(lab_id)
        role = self.role(lab, role_id)
        allowed = {k: v.strip() if k in ("title", "duty") else v for k, v in changes.items()
                   if k in ("title", "duty", "provider", "model", "effort") and v is not None}
        if "title" in allowed and not allowed["title"]:
            raise LabError("岗位名称不能为空")
        before = {k: role.get(k) for k in ("title", "duty")}
        role.update(allowed)
        key = key_of(lab_id, role_id)
        self.sessions.update(key, label=f"{lab['name']} · {role['title']}", provider=role["provider"],
                             model=role["model"], effort=role["effort"])
        if any(role.get(k) != before[k] for k in before):  # its briefing changed: it gets the new one next turn
            for r in lab["roles"]:
                spec = self.sessions.specs.get(key_of(lab_id, r["id"]))
                if spec and spec.get("started") and (r is role or role["title"] != before["title"]):
                    spec["brief_pending"] = True  # the members list names it too
            self.sessions._save()
            what = f"「{role['title']}」的职责改成了：{role['duty'] or '（空）'}" if role["duty"] != before["duty"] \
                else f"「{before['title']}」改名为「{role['title']}」"
            self.log(lab, {"kind": "system", "text": what})
            if role_id != "pi":
                self._tell_pi(lab, what)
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
        if self.resources:  # what it held or waited for goes to the next in line
            self.resources.forget(lambda k: k == key_of(lab_id, role_id))
        self._tell_pi(lab, f"成员 {role_id}（{role['title']}）已被移出实验室。")

    def candidates(self, lab_id: str, role_id: str) -> list[dict]:
        return self.sessions_in(lab_id, self.role(self.get(lab_id), role_id)["provider"])

    def sessions_in(self, lab_id: str, provider: str) -> list[dict]:
        """Sessions of this CLI already in the lab's folder (you used it there in a terminal): one can be carried on."""
        lab = self.get(lab_id)
        adapter = self.sessions.adapters.get(provider)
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
    def _robot_brief(self, lab: dict) -> list[str]:
        """Who a robot's keeper is: the device it looks after, how to reach it, what it is for."""
        R = self.resources
        try:
            dev = R.get(lab["robot"]) if R else None
        except LabError:
            dev = None
        where, facts, ssh = "（设备的登记已删除）", "", ""
        if dev:
            host = R.host_of(dev)
            where = R.where(dev)
            facts = R.describe(dev)
            if host.get("ssh"):
                s = host["ssh"]
                ssh = (f"ssh {'-i ' + s['key'] + ' ' if s.get('key') else ''}{'-p ' + str(s['port']) + ' ' if s.get('port') not in (None, 22) else ''}"
                       f"{s['user'] + '@' if s.get('user') else ''}{s['host']}")
        how = (f"直接 `{ssh}`（密钥已配好，设备上的代码放在 ~/principal/ 下），或者 `lab res run {lab['name']} \"<命令>\"`、"
               f"`lab res put/get` 拷文件。" if ssh else "它接在本机上，直接在本机操作。")
        return [
            f"你是机器人「{lab['name']}」的负责人：Principal 里专门负责这台机器人的 agent，长期照管它。",
            f"设备：{where}{'；' + facts if facts else ''}。它在不在线、谁在用，`lab res` 随时可看。",
            f"本文件夹（{lab['path']}）是它的开发目录：接口代码（相机、雷达、机械臂、底盘……）、说明和笔记都放这里，"
            "README.md 的「接口」一节写清楚每个接口怎么用。",
            "你的工作：",
            "- 开发和维护它的接口。用户（经秘书）说\"给它做一个相机接口\"，你在这里写好、部署到设备上、实测通过，再把用法写进 README.md。",
            "- 替别人用它。秘书和各实验室会用 lab ask 找你（\"拍张照\"、\"读一下雷达\"、\"让它动一下\"），用你的接口完成，"
            f"结果写在最后的回复里。照片、数据这类文件拷回本机（`lab res get {lab['name']} <远端路径>` 默认放到 data/inbox），"
            "回复里给本机路径，秘书会发给用户。没有现成接口就先做一个，做不了照实说。",
            "- 在 README.md 的「设备」一节记下它身上有什么：型号、接线、驱动、踩过的坑。",
            f"在设备上做事：{how}设备上的危险操作（sudo、装系统软件、删东西、控制机械臂）照样会请示用户。",
            "有实验室占用着这台机器人时（lab res 里能看到），先别动它，告诉找你的人。",
        ]

    def brief_for(self, key: str) -> str | None:
        parsed = parse_key(key)
        if not parsed or parsed[0] not in self.labs:
            return None
        lab = self.labs[parsed[0]]
        try:
            role = self.role(lab, parsed[1])
        except LabError:
            return None
        robot = lab.get("kind") == "robot"
        members = "\n".join(
            f"- {r['id']}：{r['title']}（{'负责人' if robot and r['kind'] == 'pi' else KIND_CN[r['kind']]} · {model_name(r['provider'], r['model'])}"
            f"{' · 只读' if r['kind'] == 'reviewer' else ''}）{'← 你' if r is role else ''}" for r in lab["roles"])
        boss = {"pi": "用户（经秘书）", "reviewer": "用户（你独立于 PI）"}.get(role["kind"], "负责人" if robot else "PI")
        if robot and role["kind"] == "pi":
            lines = ["[岗位说明 · 系统]", *self._robot_brief(lab)]
        else:
            lines = [
                "[岗位说明 · 系统]",
                f"你是{'机器人' if robot else ''}「{lab['name']}」{'' if robot else '实验室'}的 {role['title']}（{KIND_CN[role['kind']]}）。",
                f"职责：{role['duty'] or '见 PI 的安排'}",
                f"项目目录：{lab['path']}",
            ]
        lines += [
            f"你直接向 {boss} 负责。{'这台机器人' if robot else '实验室'}的成员：",
            members,
            "长期记忆在 .lab/ 里：decisions.md（决策记录）、tasks.json（任务板）、notes.md（项目笔记）。新会话开工前先读这几个文件"
            + ("和 README.md。" if robot else "。"),
        ]
        if role["provider"] in ("claude", "agy", "deepseek", "kimi"):
            lines.append('沟通用 `lab` 命令：`lab ask <成员> "..."`（等对方回复）、`lab assign <成员> "..."`（派任务，'
                         '对方做完结果自动交回给你）、`lab status`、`lab note "..."`（记一条重要决定到 decisions.md）。'
                         '服务器（本机、租的显卡服务器）各实验室共用，用 `lab res` 看和用：'
                         '在上面开训练前先 `lab res use <服务器> "<用途>" --heavy`，被占用就会排队、轮到你时通知你，'
                         '不要硬上；用完 `lab res done <服务器>`。`lab res --help` 看全部用法。'
                         '机器人（树莓派、机械臂……）各有一位负责人：要它做事（拍照、读传感器、让它动、给它加功能）用 '
                         '`lab ask <机器人> "..."` 找负责人；要长时间拿它做实验，先 `lab res use <机器人> "<用途>"` 占住。'
                         '找本实验室的成员（包括复核）只用 `lab` 命令，不要自己用 codex、claude 等命令去 resume 成员的会话：'
                         '那样这次沟通不会记进动态、排不上队，两边同时写一个会话还会冲突。`lab ask` 用的就是对方一直延续的那个会话。')
            if role["kind"] != "reviewer":
                lines.append('训练、评测、数据处理这类长任务用 `lab run "<命令>" --name <名字>` 在后台跑：它不跟着这一轮结束，'
                             '断网或 APP 关了也继续，结束后结果自动作为新消息交回给你。不要在这一轮里干等长任务。'
                             '`lab runs` 看列表，`lab run-log <编号>` 看日志，`lab run-stop <编号>` 停止。'
                             '需要 conda 环境时写 `conda run --no-capture-output -n <环境> <命令>`。')
        else:
            lines.append("你在沙箱里运行，没有 `lab` 命令。直接回复即可，你的回复会自动交回给提问的人。")
        lines.append((ROBOT_RULES if robot else PI_RULES) if role["kind"] == "pi" else ROLE_RULES[role["kind"]])
        if role["kind"] == "pi" and role["provider"] in ("claude", "agy", "deepseek", "kimi"):
            lines.append('请示时能给出选项就写上，用户在 APP 里点一下就能答复你：'
                         '`lab report "<要用户决定的事>" --option "<选项一>" --option "<选项二>"`。')
        if role["kind"] == "pi" and role["provider"] in ("claude", "agy", "deepseek", "kimi"):
            lines.append('派任务时可以写验收标准：`lab assign <成员> "<任务>" --check "<标准>"`。带标准的任务做完会进入"待验收"，'
                         '你核对后用 `lab accept <编号>` 通过，或 `lab reject <编号> "<原因>"` 退回重做。科研实验尽量写清：保留基线、'
                         '评测条件一致、记录配置和日志、结论能追到真实的运行记录。')
        if sandbox.applies({"permission": "read" if role["kind"] == "reviewer" else "write", "provider": role["provider"],
                            "cwd": lab["path"]}):
            lines.append("实验室文件夹对你是系统级只读的：任何方式都写不进去，这是有意的，不是故障。"
                         "核对时要生成临时文件（脚本、输出）就放到 /tmp 下面。")
        if lab.get("protected"):
            lines.append("这些文件夹是只读的（用户保护的原始数据）：" + "、".join(lab["protected"])
                         + "。不要修改、移动、删除里面的东西，也不要改它们的权限；确实需要时用 `lab report` 请示用户。")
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
        write_json(Path(lab["path"]) / ".lab/tasks.json", [{k: v for k, v in t.items() if k != "waiting"} for t in tasks])
        self.bus.publish("lab_tasks", lab=lab["id"], tasks=self.tasks_view(lab["id"]))

    def _tell_all(self, lab: dict, text: str):
        for r in lab["roles"]:
            self.sessions.add_note(key_of(lab["id"], r["id"]), text)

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
                        "kind": lab.get("kind", "lab"), "robot": lab.get("robot"), "roles": roles, "open_tasks": sum(t["status"] in ("todo", "doing", "review") for t in tasks),
                        "protected": lab.get("protected", [])})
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

    def external_turn(self, key: str, busy: bool, by: str):
        """Another role drove this member's session with its CLI directly, bypassing `lab`: still in the feed."""
        if not by.startswith("role:"):
            return
        parsed = parse_key(key)
        if not parsed or parsed[0] not in self.labs:
            return
        lab = self.labs[parsed[0]]
        try:
            member = self.role(lab, parsed[1])["title"]
        except LabError:
            return
        caller = self._title(by[5:])
        rows = self.sessions.history(key, limit=20)
        want = "user" if busy else "assistant"
        last = next((r for r in reversed(rows) if r.get("role") == want), None)
        text = (last or {}).get("text", "").strip()[:4000] or "（没读到内容）"
        if busy:
            self.log(lab, {"kind": "direct", "from": caller, "to": member, "text": text})
        else:
            self.log(lab, {"kind": "direct_reply", "from": member, "to": caller, "text": text})

    def terminal_prompt(self, key: str, text: str):
        """You typed to a role in its always-on terminal: the lab's feed and the PI should know, as with the APP."""
        parsed = parse_key(key)
        if not parsed or parsed[0] not in self.labs:
            return
        lab = self.labs[parsed[0]]
        try:
            role = self.role(lab, parsed[1])
        except LabError:
            return
        from core.history import PASTED
        text = PASTED.sub(lambda m: m.group(2), text).strip()
        self.log(lab, {"kind": "user", "to": role["title"], "via": "terminal", "text": text[:4000]})
        if parsed[1] != "pi":
            self._tell_pi(lab, f"用户在终端里直接给 {parsed[1]}（{role['title']}）下了指示：{text[:1000]}")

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
            lab = self.labs.get(lab_part) or next((l for l in self.labs.values() if l["name"] == lab_part), None) \
                or self._robot(lab_part)
            if not lab:
                raise LabError(f"没有这个实验室：{lab_part}。有：{', '.join(self.labs) or '（还没有）'}")
        elif caller_lab and (any(r["id"] == target for r in caller_lab["roles"]) or not self._robot(target)):
            lab, role_part = caller_lab, target
        else:
            lab = self.labs.get(target) or next((l for l in self.labs.values() if l["name"] == target), None) \
                or self._robot(target)
            if not lab:
                raise LabError(f"秘书要写成 <实验室>/<成员>，比如 {next(iter(self.labs), 'smolvla')}/pi")
            role_part = "pi"
        role = self.role(lab, role_part or "pi")
        return lab, role, key_of(lab["id"], role["id"])

    def _robot(self, ref: str) -> dict | None:
        """A robot's home by its name, its lab id or its device's id: anyone may ask its keeper."""
        for l in self.labs.values():
            if l.get("kind") == "robot" and ref in (l["id"], l["name"], l.get("robot")):
                return l
        return None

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
        self._answered(caller, tkey)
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
        self._answered(caller, tkey)
        self.log(lab, {"kind": "tell", "from": self._title(caller), "to": role["title"], "text": text})
        return {"text": f"已转给 {role['id']}（{role['title']}）。"}

    def _answered(self, caller: str, target_key: str):
        """The secretary writing to a role passes on what you said: whatever it had asked you is answered."""
        if caller == SECRETARY and self.attention:
            self.attention.told(target_key)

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

    def assign(self, caller: str, target: str, text: str, chain: list[str], check: str = "") -> dict:
        lab, role, tkey = self._resolve(caller, target)
        self._check_chain(caller, tkey, [])  # async: the caller is not blocked, so no deadlock
        _, who = self._who(caller)
        tasks = self.tasks(lab["id"])
        tid = max((t["id"] for t in tasks), default=0) + 1
        task = {"id": tid, "title": text.strip().splitlines()[0][:80], "detail": text, "owner": role["id"],
                "by": caller, "by_label": who, "status": "doing", "created": time.time(), "result": None,
                "criteria": check.strip() or None}
        tasks.append(task)
        self._save_tasks(lab, tasks)
        crit = f"\n\n验收标准（做完会按这个核对）：\n{task['criteria']}" if task["criteria"] else ""
        self._send_task(lab, role, task, caller, f"{text}{crit}\n\n（做完直接回复结果，会自动交回给 {who}。）",
                        f"任务 #{tid} · 来自 {who}")
        self.log(lab, {"kind": "assign", "from": self._title(caller), "to": role["title"], "task": tid,
                       "text": text + (f"\n验收标准：{task['criteria']}" if task["criteria"] else "")})
        return {"task": tid, "text": f"已把任务 #{tid} 交给 {role['id']}（{role['title']}）。做完后结果会作为新消息交回给你"
                                     + ("，带了验收标准，交回后先进入待验收。" if task["criteria"] else "。")}

    def _send_task(self, lab: dict, role: dict, task: dict, caller: str, text: str, label: str):
        fut = self.sessions.submit(key_of(lab["id"], role["id"]), text, via="lab", label=label, task=task["id"])

        def done(f):
            t = asyncio.get_running_loop().create_task(self._task_done(lab, role, task, caller, f))
            self._bg.add(t)
            t.add_done_callback(self._bg.discard)
        fut.add_done_callback(done)

    def _task(self, lab: dict, tid: int) -> tuple[list[dict], dict]:
        tasks = self.tasks(lab["id"])
        for t in tasks:
            if t["id"] == tid:
                return tasks, t
        raise LabError(f"「{lab['name']}」没有任务 #{tid}")

    def _may_verify(self, caller: str, lab: dict, task: dict):
        if caller in ("user", task["by"], key_of(lab["id"], "pi"), SECRETARY):
            return
        raise LabError(f"任务 #{task['id']} 由派任务的人（{task['by_label']}）或 PI 验收")

    def accept(self, caller: str, lab_id: str | None, tid: int, text: str = "") -> dict:
        lab = self.get(lab_id) if lab_id else self._who(caller)[0]
        if lab is None:
            raise LabError("秘书验收时要写 <实验室>/<编号>")
        tasks, task = self._task(lab, tid)
        self._may_verify(caller, lab, task)
        if task["status"] not in ("review", "doing", "failed"):
            raise LabError(f"任务 #{tid} 现在是「{task['status']}」，不用验收")
        who = "你" if caller == "user" else self._title(caller)
        task.update(status="done", accepted_by=who, accepted=time.time(), verdict=text.strip() or None)
        self._save_tasks(lab, tasks)
        self.log(lab, {"kind": "accept", "from": who, "task": tid, "text": text.strip() or task["title"]})
        if caller == "user" and task["by"] in self.sessions.specs:
            self.sessions.add_note(task["by"], f"用户验收通过了任务 #{tid}（{task['title']}）。{text.strip()}")
        return {"text": f"任务 #{tid} 验收通过。"}

    def reject(self, caller: str, lab_id: str | None, tid: int, text: str) -> dict:
        lab = self.get(lab_id) if lab_id else self._who(caller)[0]
        if lab is None:
            raise LabError("秘书退回任务时要写 <实验室>/<编号>")
        if not text.strip():
            raise LabError('退回要写原因：lab reject <编号> "<原因>"')
        tasks, task = self._task(lab, tid)
        self._may_verify(caller, lab, task)
        role = self.role(lab, task["owner"])
        who = "你" if caller == "user" else self._title(caller)
        task.update(status="doing", rejected=(task.get("rejected") or 0) + 1, verdict=text.strip())
        for k in ("accepted_by", "accepted"):  # sent back after it was accepted: open again
            task.pop(k, None)
        self._save_tasks(lab, tasks)
        self.log(lab, {"kind": "reject", "from": who, "to": role["title"], "task": tid, "text": text.strip()})
        crit = f"\n验收标准：{task['criteria']}" if task.get("criteria") else ""
        label = "用户" if caller == "user" else task["by_label"]
        self._send_task(lab, role, task, task["by"],
                        f"任务 #{tid}（{task['title']}）没有通过验收。\n原因：{text.strip()}{crit}\n\n"
                        f"请改好后直接回复结果，会再交回给 {task['by_label']} 验收。", f"任务 #{tid} 退回 · 来自 {label}")
        return {"text": f"已把任务 #{tid} 退回给 {role['id']}（{role['title']}）。"}

    def tasks_view(self, lab_id: str) -> list[dict]:
        """The task board with what each open task is waiting for, read from core's own state."""
        lab = self.get(lab_id)
        tasks = self.tasks(lab_id)
        pending = {a["info"].get("session_key") for a in (self.approvals.listing() if self.approvals else [])}
        runs = [r for r in (self.runs.listing(lab_id) if self.runs else []) if r["status"] == "running"]
        for t in tasks:
            if t["status"] == "review":
                t["waiting"] = f"等 {t['by_label'].split(' · ')[-1]} 验收"
                continue
            if t["status"] != "doing":
                continue
            key = key_of(lab_id, t["owner"])
            mine = [r for r in runs if r["by"] == key]
            if key in pending:
                t["waiting"] = "等你批准"
            elif key in self.waits_on:
                t["waiting"] = f"在等 {self._title(self.waits_on[key])} 回复"
            elif self.sessions.state.get(key) == "working":
                t["waiting"] = "正在做"
            elif mine:
                t["waiting"] = "后台运行 " + "、".join(f"#{r['id']}" for r in mine) + " 进行中"
            elif self.sessions.busy(key):
                t["waiting"] = "排队中"
            elif self.sessions.external.get(key):
                t["waiting"] = "终端里有别的事在做"
        return tasks

    async def _task_done(self, lab: dict, role: dict, task: dict, caller: str, fut: asyncio.Future):
        if self.sessions.stopping:  # Principal is quitting and cut this turn off: the task stays open, and the next
            return                  # start closes it and tells you and whoever assigned it (reconcile)
        r = fut.result()
        tasks = self.tasks(lab["id"])
        review = accepted = False
        for t in tasks:
            if t["id"] == task["id"]:
                accepted = t["status"] == "done" and bool(t.get("accepted_by"))  # accepted while it was still at it
                review = r.ok and bool(t.get("criteria")) and not accepted
                status = "done" if accepted else "review" if review else "done" if r.ok else \
                    ("cancelled" if r.extra.get("cancelled") else "failed")
                t.update(status=status, finished=time.time(), result=(r.text if r.ok else r.error)[:4000])
                task = t
        self._save_tasks(lab, tasks)
        self.log(lab, {"kind": "task_done", "from": role["title"], "to": self._title(caller), "task": task["id"], "ok": r.ok,
                       "text": r.text if r.ok else r.error})
        if caller in self.sessions.specs:
            status = "完成（已验收）" if accepted else "待验收" if review else "完成" if r.ok else "没有完成"
            text = full_record(r)
            if review:
                text += (f"\n\n——\n这个任务带了验收标准：\n{task['criteria']}\n请逐条核对（以实际改动和运行记录为准，不只看它怎么说），"
                         f"然后用 `lab accept {task['id']}` 通过，或 `lab reject {task['id']} \"<原因>\"` 退回。")
            self.sessions.submit(caller, text, via="lab", label=f"任务 #{task['id']} {status} · 来自 {role['title']}",
                                 notify=caller == SECRETARY)

    def report(self, caller: str, text: str, options: list[str] | None = None) -> dict:
        """To the secretary, who tells you; and into what waits for you in the APP, where you can answer at once
        (the options, when the role gave some, are one click)."""
        lab, who = self._who(caller)
        if lab is None:
            raise LabError("秘书不需要 report，直接回复用户即可")
        options = [o.strip() for o in options or [] if o.strip()]
        choice = ("\n选项：" + "；".join(f"{n}. {o}" for n, o in enumerate(options, 1))) if options else ""
        self.sessions.submit(SECRETARY, text + choice, via="lab", label=f"{who} 上报", notify=True)
        self.log(lab, {"kind": "report", "from": self._title(caller), "to": "秘书", "text": text + choice})
        if self.attention:
            self.attention.ask(caller, text, options)
        return {"text": "已上报给秘书，秘书会转告用户；用户也会在 APP 里直接看到。用户的答复会作为新消息发给你。"}

    # ---------------------------------------------------------------- after a restart
    def reconcile(self, cut: dict[str, dict]):
        """`cut`: the roles the last run of core still owed a turn when it ended (SessionManager.cut_off): a turn was
        running or messages were waiting, because you quit the APP while they worked, or core crashed. Their work is
        gone and nobody would hear of it again, so you are told (what waits for you), with one click to send it out
        again. A task such a role was doing is closed as not finished, and whoever assigned it reads so at its next
        turn. Tasks of roles that were not working are left as they are, however old: no restart cut them off."""
        for key, owed in cut.items():
            if key not in self.sessions.specs or not self.attention:
                continue
            parsed = parse_key(key)
            lab = self.labs.get(parsed[0]) if parsed else None
            closed = []
            if lab:
                tasks = self.tasks(lab["id"])
                closed = [t for t in tasks if t["id"] in owed.get("tasks", []) and t["owner"] == parsed[1]
                          and t["status"] in ("todo", "doing")]
                for t in closed:
                    t.update(status="failed", finished=time.time(), result="Principal 重启时这一轮被打断，没有做完。")
                if closed:
                    self._save_tasks(lab, tasks)
                name = self._title(key)
                for t in closed:
                    self.log(lab, {"kind": "system", "text": f"任务 #{t['id']}（{name}）在 Principal 重启时被打断，没有做完。"})
                    if t.get("by") in self.sessions.specs:
                        self.sessions.add_note(t["by"], f"你派给 {t['owner']}（{name}）的任务 #{t['id']}「{t['title']}」在 Principal "
                                                        "重启时被打断，没有做完。先看看它做到了哪里，需要的话重新派一次。")
                    self.attention.interrupted(key, f"任务 #{t['id']}「{t['title']}」在 Principal 重启时被打断，没有做完。", t["id"])
            if not closed and not owed.get("asked"):  # (a `lab ask` alone: whoever asked was cut off too, and asks again)
                self.attention.interrupted(key, "Principal 退出的时候它这一轮还没做完，被打断了。", None)
            log.info("%s was cut off by the restart (%d task(s) closed as not finished)", key, len(closed))

    def resend(self, lab_id: str, tid: int):
        """Send a task that was cut off to its owner again, as the same task."""
        lab = self.get(lab_id)
        tasks, task = self._task(lab, tid)
        role = self.role(lab, task["owner"])
        task.update(status="doing", result=None)
        task.pop("finished", None)
        self._save_tasks(lab, tasks)
        crit = f"\n\n验收标准（做完会按这个核对）：\n{task['criteria']}" if task.get("criteria") else ""
        self._send_task(lab, role, task, task.get("by") or "",
                        f"{task['detail']}{crit}\n\n（这个任务上次在 Principal 重启时被打断。先检查已经做到了哪里，从中断处继续，"
                        f"不要重复已经完成的操作。做完直接回复结果，会自动交回给 {task['by_label']}。）",
                        f"任务 #{tid} · 来自 {task['by_label']}（重启后继续）")
        self.log(lab, {"kind": "assign", "from": "你", "to": role["title"], "task": tid, "text": f"重启后继续：{task['title']}"})

    def note(self, caller: str, text: str) -> dict:
        lab, who = self._who(caller)
        if lab is None:
            raise LabError("秘书的备忘写在自己目录的 notes.md 里")
        with open(Path(lab["path"]) / ".lab/decisions.md", "a", encoding="utf-8") as f:
            f.write(f"- **{time.strftime('%Y-%m-%d %H:%M')}** · {who}：{text.strip()}\n")
        self.log(lab, {"kind": "note", "from": self._title(caller), "text": text})
        return {"text": "已记入 .lab/decisions.md"}

    def _latest(self, key: str) -> list[str]:
        """What a role was last told and last said, from its full history: that includes what you typed to it
        in a terminal, which Principal never relayed. This, not a guess from files or titles, is what it is on."""
        try:
            rows = self.sessions.history(key, limit=80)
        except Exception:
            return []
        when = lambda r: time.strftime("%m-%d %H:%M", time.localtime(r.get("ts", 0)))
        src = {"terminal": "你在终端里说的", "telegram": "来自 Telegram", "feishu": "来自飞书", "app": "来自 APP"}
        out = []
        # the last few instructions, newest first: the newest alone can be "继续吧" with the real task one further back
        asks = [r for r in rows if r.get("role") == "user"][-3:][::-1]
        for i, ask in enumerate(asks):
            origin = ask.get("label") or src.get(ask.get("via"), ask.get("via") or "")
            text = " ".join(ask["text"].split())
            cut = 300 if i == 0 else 160
            out.append(f"    {'最近收到的指示' if i == 0 else '更早的指示'}（{when(ask)}，{origin}）：{text[:cut]}{'…' if len(text) > cut else ''}")
        ask = asks[0] if asks else None
        said = next((r for r in reversed(rows) if r.get("role") == "assistant"), None)
        if said and (not ask or said.get("ts", 0) >= ask.get("ts", 0)):
            text = " ".join(said["text"].split())
            out.append(f"    最近的回复（{when(said)}）：{text[:300]}{'…' if len(text) > 300 else ''}")
        elif ask:
            out.append("    （还没回复最近这条指示）")
        return out

    def status(self, caller: str) -> dict:
        lab, _ = self._who(caller)
        labs = [lab] if lab else list(self.labs.values())
        if not labs:
            return {"text": "还没有实验室。"}
        out = []
        labs.sort(key=lambda l: l.get("kind") == "robot")  # labs first, then the robots
        for l in labs:
            out.append(f"# {'机器人「' + l['name'] + '」' if l.get('kind') == 'robot' else l['name']}（{l['id']}） {l['path']}")
            for r in l["roles"]:
                k = key_of(l["id"], r["id"])
                state, by = self.sessions.state.get(k), self.sessions.external_by.get(k)
                st = ("工作中" if state == "working" else "定时任务运行中" if state == "external" and by == "auto"
                      else "在用户自己的终端里工作" if state == "external" else "空闲")
                out.append(f"- {r['id']}：{r['title']} · {model_name(r['provider'], r['model'])} · {st}")
                out += self._latest(k)
            open_tasks = [t for t in self.tasks(l["id"]) if t["status"] in ("todo", "doing", "review")]
            for t in open_tasks:
                out.append(f"  任务 #{t['id']} → {t['owner']}：{t['title']}{'（待验收）' if t['status'] == 'review' else ''}")
            for r in (self.runs.listing(l["id"]) if self.runs else []):
                if r["status"] == "running":
                    out.append(f"  运行 #{r['id']} 进行中：{r['name']}（{r['by_label']}）")
        if self.resources is not None:
            out += ["", "# 设备", self.resources.summary()]
        out.append("\n（每个岗位在做什么，以上面这些指示的原话为准：最近一条如果只是\"继续\"之类，任务在更早的指示里。"
                   "转述时不要换成别的事，也不要补充没写的内容；更细的进展用 lab ask 问它。）")
        return {"text": "\n".join(out)}
