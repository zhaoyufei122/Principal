"""Resources: the company's equipment (docs/DESIGN.md §13). Two sorts:

  servers   this computer and rented GPU servers: compute every lab shares. Training on one is a lease, one lab
            at a time, the others queue.
  robots    a Raspberry Pi with a camera, a robot arm, one day the robot at home: each has its own agent, its
            keeper, living in a folder that is the robot's development home (core/labs.py, kind "robot"). You,
            the secretary and every lab ask the keeper; it builds the robot's interfaces (camera, lidar, arm)
            and uses them. Cameras and lidars are parts of a robot, not resources of their own.

  status    ssh in (keys only, never a password prompt) on start, every hour and when asked: online or not,
            and what it has: CPUs, memory, disk, GPUs and their load, cameras and serial devices.
  leases    heavy use (training that fills the GPUs) and anything on a robot is one holder at a time. A role
            that asks while someone else holds it is queued; when it frees up the next in line gets it and is
            told. First come, first served, unless the secretary has given a lab a higher priority. Nobody is
            ever pushed off.
  use       short commands (`lab res run`), copying files and taking a photo go through Principal, which holds
            the keys, applies the same danger rules as on this computer, and writes every use down.
"""

import asyncio
import json
import logging
import os
import re
import secrets
import shlex
import sys
import time
from pathlib import Path

from core import sandbox
from core.bus import EventBus
from core.config import DATA, ROOT, read_json, write_json
from core.labs import LabError, SECRETARY, parse_key

log = logging.getLogger("resources")

REGISTRY = DATA / "resources.json"
USE_LOG = DATA / "resources_log.jsonl"
INBOX = DATA / "inbox"
CHECK_EVERY = 3600
KINDS = {"local": "本机", "server": "服务器", "robot": "机器人",
         # added before robots had keepers; still shown, no longer offered
         "camera": "相机", "lidar": "雷达", "arm": "机械臂", "other": "其他"}
EXCLUSIVE = {"robot", "camera", "lidar", "arm"}  # one user at a time unless you say otherwise
PRIORITY = {"高": 3, "普通": 2, "低": 1}

# What a resource has, as JSON on one line. Plain python3 (a Pi or a server has it); nothing is installed.
PROBE = r"""
import json, os, platform, shutil, subprocess, glob
def sh(c):
    try:
        return subprocess.run(c, shell=True, capture_output=True, text=True, timeout=8).stdout.strip()
    except Exception:
        return ""
def name(p):
    try:
        return open(p).read().strip()
    except Exception:
        return ""
os_name = ""
try:
    os_name = dict(l.strip().split("=", 1) for l in open("/etc/os-release") if "=" in l).get("PRETTY_NAME", "").strip('"')
except Exception:
    pass
mem = {}
try:
    for l in open("/proc/meminfo"):
        k, v = l.split(":")
        mem[k] = int(v.split()[0]) // 1024
except Exception:
    pass
st = os.statvfs(os.path.expanduser("~"))
gpus = []
for l in sh("nvidia-smi --query-gpu=name,memory.used,memory.total,utilization.gpu --format=csv,noheader,nounits").splitlines():
    p = [x.strip() for x in l.split(",")]
    if len(p) == 4:
        gpus.append({"name": p[0], "mem_used": int(float(p[1])), "mem_total": int(float(p[2])), "util": int(float(p[3]))})
skip = ("pispbe", "rpivid", "bcm2835-codec", "bcm2835-isp", "hevc", "rp1-cfe-fe", "codec", "isp")
cams = []
for d in sorted(glob.glob("/sys/class/video4linux/video*")):
    n = name(d + "/name")
    if n and not any(n.startswith(s) for s in skip) and n not in [c["name"] for c in cams]:
        cams.append({"dev": "/dev/" + os.path.basename(d), "name": n})
csi = sh("rpicam-hello --list-cameras 2>&1 || libcamera-hello --list-cameras 2>&1")
print(json.dumps({
    "hostname": platform.node(), "os": os_name, "arch": platform.machine(),
    "uptime": int(float(name("/proc/uptime").split()[0] or 0)), "load": os.getloadavg()[0], "cpus": os.cpu_count(),
    "mem_total": mem.get("MemTotal", 0), "mem_free": mem.get("MemAvailable", 0),
    "disk_total": st.f_blocks * st.f_frsize // 2**30, "disk_free": st.f_bavail * st.f_frsize // 2**30,
    "gpus": gpus, "cameras": cams, "csi": "Available cameras" in csi and "No cameras" not in csi,
    "serial": sorted(glob.glob("/dev/ttyUSB*") + glob.glob("/dev/ttyACM*")),
    "tools": [t for t in ("rpicam-still", "libcamera-still", "fswebcam", "ffmpeg") if shutil.which(t)],
}))
"""


def ssh_base(r: dict, timeout: int = 10, batch: bool = True) -> list[str]:
    """ssh to a device. Principal's own use never waits for a password (batch); your terminal may ask you one."""
    s = r.get("ssh") or {}
    cmd = ["ssh", *(["-o", "BatchMode=yes"] if batch else ["-t"]), "-o", f"ConnectTimeout={timeout}",
           "-o", "StrictHostKeyChecking=accept-new", "-o", "ServerAliveInterval=15"]
    if s.get("key"):
        cmd += ["-i", os.path.expanduser(s["key"]), "-o", "IdentitiesOnly=yes"]
    if s.get("port") and int(s["port"]) != 22:
        cmd += ["-p", str(s["port"])]
    return cmd + [f"{s['user']}@{s['host']}" if s.get("user") else s["host"]]


def scp_base(r: dict) -> list[str]:
    s = r.get("ssh") or {}
    cmd = ["scp", "-q", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-o", "StrictHostKeyChecking=accept-new"]
    if s.get("key"):
        cmd += ["-i", os.path.expanduser(s["key"]), "-o", "IdentitiesOnly=yes"]
    if s.get("port") and int(s["port"]) != 22:
        cmd += ["-P", str(s["port"])]
    return cmd


def remote(r: dict, path: str) -> str:
    s = r.get("ssh") or {}
    return f"{s['user']}@{s['host']}:{path}" if s.get("user") else f"{s['host']}:{path}"


async def run(cmd: list[str], timeout: float, stdin: bytes | None = None) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(*cmd, stdin=asyncio.subprocess.PIPE if stdin is not None else
                                                asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                                                stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(stdin), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        return 124, f"超过 {int(timeout)} 秒没有结束，已停止"
    return proc.returncode, out.decode(errors="replace")


def ssh_keys() -> list[str]:
    """Private keys in ~/.ssh, for the add dialog (names only; Principal never reads them)."""
    d = Path.home() / ".ssh"
    return sorted(f"~/.ssh/{p.name}" for p in d.glob("*") if p.is_file() and (p.with_suffix(".pub").exists()
                                                                          or p.name.startswith("id_")) and p.suffix != ".pub")


class Resources:
    def __init__(self, bus: EventBus, labs, sessions):
        self.bus, self.labs, self.sessions = bus, labs, sessions
        self.approvals = None  # set in main: dangerous remote commands ask you like local ones
        reg = read_json(REGISTRY, {})
        self.items: list[dict] = reg.get("resources") or []
        self.leases: list[dict] = reg.get("leases") or []
        self.queue: list[dict] = reg.get("queue") or []
        self.priority: dict[str, int] = reg.get("priority") or {}
        self.status: dict[str, dict] = {}  # id -> {online, checked, error, facts}
        self._checking: dict[str, asyncio.Task] = {}  # a check under way: whoever asks again waits for it
        for r in self.items:
            if r["kind"] == "pi":  # a Raspberry Pi is a robot now: it gets a keeper
                r["kind"] = "robot"
        if not any(r["kind"] == "local" for r in self.items):
            self.items.insert(0, {"id": "local", "name": "本机", "kind": "local", "note": "运行 Principal 的这台电脑",
                                  "created": time.time()})
            self._save()
        self.forget(self.gone)  # left behind by a role taken out before this was looked after

    # ---- the registry ----
    def _save(self):
        write_json(REGISTRY, {"resources": self.items, "leases": self.leases, "queue": self.queue,
                              "priority": self.priority})

    def _publish(self):
        self.bus.publish("resources", resources=self.listing())

    def get(self, ref: str) -> dict:
        """A resource by id or name (any unambiguous part of the name)."""
        ref = (ref or "").strip()
        for r in self.items:
            if ref in (r["id"], r["name"]):
                return r
        found = [r for r in self.items if ref and ref.lower() in r["name"].lower()]
        if len(found) == 1:
            return found[0]
        names = "、".join(r["name"] for r in self.items)
        raise LabError(f"没有叫「{ref}」的资源。现有：{names}" if not found else f"「{ref}」不止一个：{'、'.join(r['name'] for r in found)}")

    def host_of(self, r: dict) -> dict:
        """Where a resource's commands run: itself, or the device it is plugged into."""
        seen = set()
        while r.get("parent") and r["id"] not in seen:
            seen.add(r["id"])
            r = next((p for p in self.items if p["id"] == r["parent"]), r)
        return r

    def _agent(self, r: dict) -> str | None:
        """A robot's keeper: the id of its home in core/labs.py, when it has one."""
        return r.get("agent") if r.get("agent") in self.labs.labs else None

    def add_robot(self, body: dict) -> dict:
        """Add a robot (or give one that has none a keeper): the device, and the agent who looks after it,
        living in a folder of its own."""
        new = not body.get("id")
        name = (body.get("name") or "").strip()
        if any(l["name"] == name and l.get("robot") != body.get("id") for l in self.labs.labs.values()):
            raise LabError(f"已经有叫「{name}」的实验室或机器人了，换个名字")
        r = self.save({**body, "kind": "robot"})
        if self._agent(r) is None:
            try:
                lab = self.labs.create(r["name"], body.get("mode") or "new", body.get("path"), "solo",
                                       body.get("agent") or {}, robot=r["id"])
            except LabError:
                if new:
                    self.remove(r["id"])
                raise
            r["agent"] = lab["id"]
            self._save()
        else:
            self.labs.rename(r["agent"], r["name"])
        self._publish()
        return {**r, "agent": r["agent"]}

    def where(self, r: dict) -> str:
        """How to reach it, in a few words."""
        if r["kind"] == "local":
            return "运行 Principal 的这台电脑"
        if r.get("parent"):
            return "接在" + self.host_of(r)["name"] + "上"
        s = r.get("ssh") or {}
        return f"{s.get('user') + '@' if s.get('user') else ''}{s.get('host', '')}" + (
            f":{s['port']}" if s.get("port") not in (None, 22) else "")

    def describe(self, r: dict) -> str:
        """What it has, from the last check: for a briefing or a summary line."""
        st = self.status.get(r["id"]) or self.status.get(self.host_of(r)["id"]) or {}
        f = st.get("facts") or {}
        bits = []
        if f.get("os"):
            bits.append(f"{f['os']} · {f.get('arch', '')}")
        if f.get("cpus"):
            bits.append(f"{f['cpus']} 核")
        if f.get("mem_total"):
            bits.append(f"内存 {f['mem_total'] / 1024:.0f}G")
        if f.get("gpus"):
            bits.append("显卡 " + "、".join(g["name"] for g in f["gpus"]))
        cams = [c["name"] for c in f.get("cameras") or []] + (["排线摄像头"] if f.get("csi") else [])
        if f:
            bits.append("摄像头：" + ("、".join(cams) if cams else "没有"))
        if f.get("serial"):
            bits.append("串口 " + "、".join(f["serial"]))
        return "，".join(bits)

    def exclusive(self, r: dict) -> bool:
        return r.get("exclusive", r["kind"] in EXCLUSIVE)

    def save(self, body: dict) -> dict:
        """Add a resource, or change one (with its id)."""
        name = (body.get("name") or "").strip()
        kind = body.get("kind") or "other"
        if not name:
            raise LabError("给资源起个名字")
        if kind not in KINDS:
            raise LabError(f"不认识的类型：{kind}")
        ssh = body.get("ssh") or None
        if ssh:
            host = (ssh.get("host") or "").strip()
            if "@" in host and not ssh.get("user"):
                ssh["user"], host = host.split("@", 1)
            if ":" in host and not ssh.get("port"):
                host, ssh["port"] = host.rsplit(":", 1)
            ssh = {"host": host, "user": (ssh.get("user") or "").strip(), "port": int(ssh.get("port") or 22),
                   "key": (ssh.get("key") or "").strip()}
            if not host:
                ssh = None
        if kind not in ("local",) and not ssh and not body.get("parent"):
            raise LabError("填上怎么连它（SSH 地址），或者选它插在哪台设备上")
        entry = next((r for r in self.items if r["id"] == body.get("id")), None) if body.get("id") else None
        if entry is None:
            if any(r["name"] == name for r in self.items):
                raise LabError(f"已经有一个叫「{name}」的资源了")
            entry = {"id": re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:20] or f"{kind}-{secrets.token_hex(2)}",
                     "created": time.time()}
            if any(r["id"] == entry["id"] for r in self.items):
                entry["id"] += "-" + secrets.token_hex(2)
            self.items.append(entry)
        if entry.get("agent") in self.labs.labs:
            self.labs.rename(entry["agent"], name)
        entry.update(name=name, kind=kind, ssh=ssh, parent=body.get("parent") or None,
                     note=(body.get("note") or "").strip(), photo=(body.get("photo") or "").strip())
        if "exclusive" in body and body["exclusive"] is not None:
            entry["exclusive"] = bool(body["exclusive"])
        self._save()
        asyncio.get_running_loop().create_task(self.check(entry["id"]))
        self._publish()
        return entry

    def remove(self, rid: str):
        r = self.get(rid)
        if r["kind"] == "local":
            raise LabError("本机不能删")
        if any(l["res"] == r["id"] for l in self.leases):
            raise LabError(f"{r['name']} 正在被用，先收回再删")
        if self._agent(r):
            self.labs.remove(r["agent"])  # the keeper's folder and its notes stay on disk
        self.items = [x for x in self.items if x["id"] != r["id"]]
        for x in self.items:
            if x.get("parent") == r["id"]:
                x["parent"] = None
        self.queue = [q for q in self.queue if q["res"] != r["id"]]
        self.status.pop(r["id"], None)
        self._save()
        self._publish()

    def listing(self) -> list[dict]:
        out = []
        for r in self.items:
            out.append({**r, "kind_label": KINDS.get(r["kind"], r["kind"]), "agent": self._agent(r),
                        "exclusive": self.exclusive(r), "status": self.status.get(r["id"]),
                        "leases": [l for l in self.leases if l["res"] == r["id"]],
                        "queue": [q for q in self.queue if q["res"] == r["id"]],
                        "photo_ready": bool(r.get("photo") or self._photo_cmd(r, quiet=True))})
        return out

    # ---- status ----
    async def check(self, rid: str | None = None):
        """ssh in and look (or look here, for this computer). All of them when no id is given."""
        targets = [r for r in self.items if rid in (None, r["id"])]
        await asyncio.gather(*(self._check_one(r) for r in targets))
        self._publish()

    async def _check_one(self, r: dict):
        if (running := self._checking.get(r["id"])) is None or running.done():
            running = self._checking[r["id"]] = asyncio.get_running_loop().create_task(self._look(r))
        await asyncio.shield(running)

    async def _look(self, r: dict):
        try:
            host = self.host_of(r)
            if host["kind"] == "local":
                code, out = await run([sys.executable, "-c", PROBE], 20)
            elif host.get("ssh"):
                code, out = await run(ssh_base(host) + ["python3", "-"], 25, stdin=PROBE.encode())
            else:
                code, out = 1, "不知道怎么连它"
            facts = None
            if code == 0:
                try:
                    facts = json.loads(out.strip().splitlines()[-1])
                except (ValueError, IndexError):
                    pass
            err = None if facts else (out.strip().splitlines()[-1] if out.strip() else f"退出码 {code}")
            if facts is None and code == 0:
                err = "连上了，但读不到它的信息（没有 python3？）"
            self.status[r["id"]] = {"online": code == 0, "checked": time.time(), "error": err, "facts": facts}
        finally:
            self._checking.pop(r["id"], None)

    async def run_forever(self):
        await asyncio.sleep(5)
        while True:
            try:
                await self.check()
            except Exception:
                log.exception("resource check failed")
            await asyncio.sleep(CHECK_EVERY)

    # ---- leases: who is using what ----
    def gone(self, holder: str) -> bool:
        """Is this no longer anyone: a role taken out of its lab, or the member of a lab taken off the list? (A lab
        whose folder is away for now keeps its members, and so what they hold.)"""
        parsed = parse_key(holder)
        if not parsed:
            return False
        lab = self.labs.labs.get(parsed[0])
        if lab is None:
            return not any(e.get("id") == parsed[0] for e in self.labs.missing)
        return not any(r["id"] == parsed[1] for r in lab["roles"])

    def forget(self, who) -> None:
        """Whoever `who(holder)` says has left: its uses end and its places in the queue go, and the next in line
        gets what it held."""
        leases = [l for l in self.leases if who(l["holder"])]
        queued = [q for q in self.queue if who(q["holder"])]
        if not leases and not queued:
            return
        self.leases = [l for l in self.leases if l not in leases]
        self.queue = [q for q in self.queue if q not in queued]
        for l in leases:
            r = next((x for x in self.items if x["id"] == l["res"]), None)
            if r:
                self._log("", r, "收回", f"{l['who']} 已经不在了（{l['purpose']}）")
        self._save()
        for rid in {l["res"] for l in leases}:
            if r := next((x for x in self.items if x["id"] == rid), None):
                self._next(r)
        self._publish()

    def _holder(self, caller: str) -> tuple[str, str | None]:
        lab, who = self.labs._who(caller)
        return who, (lab["id"] if lab else None)

    def _conflict(self, r: dict, heavy: bool, caller: str) -> dict | None:
        for l in self.leases:
            if l["res"] == r["id"] and l["holder"] != caller and (self.exclusive(r) or (heavy and l["heavy"])):
                return l
        return None

    def use(self, caller: str, ref: str, purpose: str, heavy: bool) -> dict:
        r = self.get(ref)
        who, lab_id = self._holder(caller)
        mine = next((l for l in self.leases if l["res"] == r["id"] and l["holder"] == caller), None)
        if mine and (mine["heavy"] or not heavy):
            return {"text": f"{r['name']} 已经在你名下了。用完记得 lab res done {r['name']}。"}
        if (held := self._conflict(r, heavy, caller)) is not None:
            if not any(q["res"] == r["id"] and q["holder"] == caller for q in self.queue):
                self.queue.append({"res": r["id"], "holder": caller, "who": who, "lab": lab_id, "purpose": purpose,
                                   "heavy": heavy, "since": time.time()})
            self._sort_queue()
            self._save()
            self._publish()
            pos = [q["holder"] for q in self.queue if q["res"] == r["id"]].index(caller) + 1
            return {"text": f"{r['name']} 现在归 {held['who']}（{held['purpose']}，已用 {_ago(held['since'])}）。"
                            f"你排在第 {pos} 位，轮到你时会通知你；在那之前{'不要在它上面开训练' if heavy and not self.exclusive(r) else '先别用它'}。"}
        if mine:  # light use becoming heavy: the same lease, now heavy
            mine.update(heavy=True, purpose=purpose)
            self._save()
            self._log(caller, r, "改成重活", purpose)
            self._publish()
        else:
            self._grant(r, {"holder": caller, "who": who, "lab": lab_id, "purpose": purpose, "heavy": heavy})
        tip = "它是独占的，" if self.exclusive(r) else ("这是重活，别人这段时间不会在上面开训练；" if heavy else "")
        return {"text": f"{r['name']} 归你用了：{purpose}。{tip}用完 lab res done {r['name']}。"}

    def _grant(self, r: dict, who: dict):
        self.leases.append({"id": secrets.token_hex(3), "res": r["id"], **who, "since": time.time()})
        self._save()
        self._log(who["holder"], r, "开始用", who["purpose"] + ("（重活）" if who["heavy"] else ""))
        self._publish()

    def done(self, caller: str, ref: str, by_you: bool = False, lease: str | None = None) -> dict:
        """Release what the caller holds of it; or, `by_you`, take back one use (`lease`) or all of them."""
        r = self.get(ref)
        mine = [l for l in self.leases if l["res"] == r["id"]
                and ((not lease or l.get("id") == lease) if by_you else l["holder"] == caller)]
        self.queue = [q for q in self.queue if not (q["res"] == r["id"] and q["holder"] == caller)]
        if not mine:
            self._save()
            return {"text": f"{r['name']} 不在你名下（排队的也已取消）。"}
        for l in mine:
            self.leases.remove(l)
            self._log(l["holder"], r, "收回" if by_you else "用完", f"{l['purpose']}，用了 {_ago(l['since'])}")
            if by_you and l["holder"] in self.sessions.specs:
                self.sessions.submit(l["holder"], f"你对「{r['name']}」的使用（{l['purpose']}）被用户收回了。"
                                                  f"不要再在它上面继续，需要的话重新 lab res use。", via="lab", label=f"资源 · {r['name']}")
        self._save()
        self._next(r)
        self._publish()
        return {"text": f"{r['name']} 已释放。"}

    def _next(self, r: dict):
        """Hand a freed resource to whoever waits for it, in order, as far as it can be shared."""
        for q in [q for q in self.queue if q["res"] == r["id"]]:
            if self.gone(q["holder"]):  # left while it waited
                self.queue.remove(q)
                continue
            if self._conflict(r, q["heavy"], q["holder"]) is not None:
                break
            self.queue.remove(q)
            if held := next((l for l in self.leases if l["res"] == r["id"] and l["holder"] == q["holder"]), None):
                held.update(heavy=held["heavy"] or q["heavy"], purpose=q["purpose"])  # light use that waited to be heavy
                self._save()
                self._log(q["holder"], r, "改成重活", q["purpose"])
            else:
                self._grant(r, {k: q[k] for k in ("holder", "who", "lab", "purpose", "heavy")})
            if q["holder"] in self.sessions.specs:
                self.sessions.submit(q["holder"], f"轮到你了：「{r['name']}」现在归你用（{q['purpose']}）。"
                                                  f"用完 lab res done {r['name']}。", via="lab", label=f"资源 · {r['name']}")

    def _sort_queue(self):
        self.queue.sort(key=lambda q: (-self.priority.get(q.get("lab") or "", 2), q["since"]))

    def set_priority(self, caller: str, lab_ref: str, level: str) -> dict:
        if caller != SECRETARY:
            raise LabError("实验室的优先级由秘书按用户的意思来定")
        if level not in PRIORITY:
            raise LabError("优先级写 高、普通 或 低")
        lab = next((l for l in self.labs.labs.values() if lab_ref in (l["id"], l["name"])), None)
        if lab is None:
            raise LabError(f"没有实验室「{lab_ref}」")
        self.priority[lab["id"]] = PRIORITY[level]
        self._sort_queue()
        self._save()
        self._publish()
        return {"text": f"{lab['name']} 用资源的优先级：{level}。排队时高优先级的排前面；正在用的人不会被挤掉。"}

    # ---- doing things on a resource ----
    def _may_touch(self, caller: str, r: dict):
        held = self._conflict(r, self.exclusive(r), caller) if self.exclusive(r) else None
        if held is not None:
            raise LabError(f"{r['name']} 现在归 {held['who']}（{held['purpose']}），先 lab res use 排队")

    async def _ask(self, caller: str, r: dict, command: str):
        """The same danger rules as on this computer; on a device only ~/principal and /tmp count as one's own."""
        sys.path.insert(0, str(ROOT / "core/hooks"))
        from guard import REMOTE_OWN, matches
        hits = matches(command, "/", None if self.host_of(r)["kind"] == "local" else REMOTE_OWN)
        if not hits or self.approvals is None:
            return
        ok, _ = await self.approvals.request({"session_key": caller, "label": f"在{r['name']}上：{'、'.join(hits)}",
                                              "command": command, "cwd": r["name"], "timeout": 600})
        if not ok:
            raise LabError(f"这条命令属于「{'、'.join(hits)}」，用户没有同意，没有执行。")

    def _closed(self, caller: str, cmd: list[str]) -> list[str]:
        """What core runs on this computer for a read-only role: where its lab folder cannot be written (core/sandbox.py)."""
        return sandbox.wrap(cmd, self.sessions.specs.get(caller) or {}, cwd=os.getcwd(), whoever=True)

    async def run_cmd(self, caller: str, ref: str, command: str, timeout: int = 120) -> dict:
        r = self.get(ref)
        host = self.host_of(r)
        self._may_touch(caller, r)
        await self._ask(caller, r, command)
        if host["kind"] == "local":  # this computer: a read-only role's command cannot write its lab folder
            code, out = await run(self._closed(caller, ["bash", "-lc", command]), min(timeout, 600))
        else:
            code, out = await run(ssh_base(host) + ["bash -lc " + shlex.quote(command)], min(timeout, 600))
        self._log(caller, r, "运行", command[:300] + ("" if code == 0 else f"（退出码 {code}）"))
        out = out.strip()
        if len(out) > 8000:
            out = "…（前面省略）\n" + out[-8000:]
        if code == 255 and host["kind"] != "local":
            self.status[host["id"]] = {**(self.status.get(host["id"]) or {}), "online": False, "checked": time.time(),
                                       "error": out[-300:]}
            self._publish()
            return {"text": f"连不上 {host['name']}：{out[-300:]}"}
        return {"text": (out or "（没有输出）") + ("" if code == 0 else f"\n（退出码 {code}）")}

    async def copy(self, caller: str, ref: str, src: str, dest: str, up: bool) -> dict:
        r = self.get(ref)
        host = self.host_of(r)
        self._may_touch(caller, r)
        if host["kind"] == "local":
            raise LabError("本机的文件直接用 cp")
        if up:
            code, out = await run(scp_base(host) + ["-r", src, remote(host, dest)], 1800)
        else:
            dest = dest or str(INBOX / f"{time.strftime('%Y%m%d_%H%M%S')}_{secrets.token_hex(2)}_{Path(src).name}")
            Path(dest).parent.mkdir(parents=True, exist_ok=True)
            code, out = await run(self._closed(caller, scp_base(host) + ["-r", remote(host, src), dest]), 1800)
        self._log(caller, r, "上传" if up else "下载", f"{src} → {dest}")
        if code != 0:
            return {"text": f"复制失败：{out.strip()[-500:]}"}
        return {"text": f"已复制到 {dest if not up else remote(host, dest)}"}

    def _photo_cmd(self, r: dict, quiet: bool = False) -> str | None:
        """How this resource takes a picture into {out}: its own setting, else what its host turned out to have."""
        if r.get("photo"):
            return r["photo"]
        host = self.host_of(r)
        facts = (self.status.get(r["id"]) or self.status.get(host["id"]) or {}).get("facts") or {}
        tools, cams = facts.get("tools") or [], facts.get("cameras") or []
        dev = next((c["dev"] for c in cams), None)
        if facts.get("csi") and "rpicam-still" in tools:
            return "rpicam-still -n -t 1500 -o {out}"
        if facts.get("csi") and "libcamera-still" in tools:
            return "libcamera-still -n -t 1500 -o {out}"
        if dev and "fswebcam" in tools:
            return f"fswebcam -q -d {dev} -r 1280x720 --no-banner -S 10 {{out}}"
        if dev and "ffmpeg" in tools:
            return f"ffmpeg -loglevel error -y -f v4l2 -i {dev} -frames:v 1 {{out}}"
        return None

    async def photo(self, caller: str, ref: str) -> dict:
        r = self.get(ref)
        host = self.host_of(r)
        self._may_touch(caller, r)
        cmd = self._photo_cmd(r)
        if not cmd:
            facts = (self.status.get(host["id"]) or {}).get("facts") or {}
            what = "没有找到摄像头" if not (facts.get("cameras") or facts.get("csi")) else \
                   "有摄像头，但没有拍照工具（装 fswebcam 或 ffmpeg，树莓派排线摄像头装 rpicam-apps）"
            raise LabError(f"{r['name']} 上{what}。插好或装好后，在 APP 的资源里点「检查」再试。")
        name = f"{time.strftime('%Y%m%d_%H%M%S')}_{secrets.token_hex(2)}_{r['id']}.jpg"
        local = INBOX / name
        INBOX.mkdir(parents=True, exist_ok=True)
        if host["kind"] == "local":
            code, out = await run(["bash", "-lc", cmd.format(out=shlex.quote(str(local)))], 60)
        else:
            tmp = f"/tmp/principal_{name}"
            code, out = await run(ssh_base(host) + ["bash -lc " + shlex.quote(cmd.format(out=tmp))], 60)
            if code == 0:
                code, out = await run(scp_base(host) + [remote(host, tmp), str(local)], 120)
                await run(ssh_base(host) + [f"rm -f {tmp}"], 20)
        self._log(caller, r, "拍照", "成功" if code == 0 else "失败")
        if code != 0 or not local.exists():
            return {"text": f"拍照失败：{out.strip()[-400:] or code}"}
        return {"text": f"拍好了：{local}\n要发给用户就 lab send-photo {local} \"说明\"", "path": str(local)}

    def summary(self) -> str:
        """For lab status and `lab res`: every server and robot, whether it is up, who uses it, who waits."""
        if not self.items:
            return "还没有登记资源。"
        robots = [r for r in self.items if r["kind"] == "robot"]
        servers = [r for r in self.items if r["kind"] != "robot"]
        lines = []
        for title, group in (("服务器（各实验室共用；开训练先 lab res use <服务器> \"<用途>\" --heavy）", servers),
                             ("机器人（各有负责人：要它做事用 lab ask <机器人> \"...\" 找负责人）", robots)):
            if not group:
                continue
            lines.append(title)
            for r in group:
                st = self.status.get(r["id"]) or {}
                f = st.get("facts") or {}
                state = "在线" if st.get("online") else ("离线" if st else "还没检查")
                bits = []
                if f.get("gpus"):
                    bits.append("显卡 " + "、".join(f"{g['name']} {g['util']}%·{g['mem_used'] // 1024}/{g['mem_total'] // 1024}G" for g in f["gpus"]))
                if f.get("mem_total"):
                    bits.append(f"内存余 {f['mem_free'] / 1024:.0f}/{f['mem_total'] / 1024:.0f}G")
                if f.get("cameras") or f.get("csi"):
                    bits.append("有摄像头")
                if r["kind"] == "robot":
                    agent = self._agent(r)
                    bits.append(f"负责人：{'lab ask ' + r['name'] if agent else '还没有（请用户在 APP 里安排）'}")
                where = self.where(r) if r["kind"] != "local" else ""
                lines.append(f"- {r['name']}（{KINDS.get(r['kind'], r['kind'])}{'，独占' if self.exclusive(r) and r['kind'] != 'robot' else ''}"
                             f"{'，' + where if where else ''}）：{state}{'；' + '，'.join(bits) if bits else ''}")
                for l in self.leases:
                    if l["res"] == r["id"]:
                        lines.append(f"    在用：{l['who']} · {l['purpose']}{'（重活）' if l['heavy'] else ''} · {_ago(l['since'])}")
                for q in self.queue:
                    if q["res"] == r["id"]:
                        lines.append(f"    排队：{q['who']} · {q['purpose']}")
        if self.priority:
            names = {l["id"]: l["name"] for l in self.labs.labs.values()}
            level = {v: k for k, v in PRIORITY.items()}
            lines.append("实验室优先级：" + "，".join(f"{names.get(k, k)} {level.get(v, v)}" for k, v in self.priority.items()))
        return "\n".join(lines)

    def _log(self, caller: str, r: dict, what: str, detail: str):
        who, lab_id = self._holder(caller) if caller else ("你", None)
        row = {"ts": time.time(), "res": r["id"], "who": who, "what": what, "detail": detail}
        with open(USE_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        if lab_id:
            self.labs.log(self.labs.labs[lab_id], {"kind": "resource", "from": self.labs._title(caller), "to": r["name"],
                                                   "text": f"{what}：{detail}"})

    def history(self, rid: str, limit: int = 30) -> list[dict]:
        if not USE_LOG.exists():
            return []
        rows = [json.loads(l) for l in USE_LOG.read_text(encoding="utf-8").splitlines() if l.strip()]
        return [r for r in rows if r["res"] == rid][-limit:]


def _ago(ts: float) -> str:
    s = int(time.time() - ts)
    return f"{s // 60} 分钟" if s < 3600 else f"{s // 3600} 小时 {s % 3600 // 60} 分"
