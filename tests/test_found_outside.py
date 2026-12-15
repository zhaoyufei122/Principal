"""Bugs an outside test of 0.7.0 found (2026-12), each kept here as it was reproduced."""
import asyncio
import json
import os
import shutil
import time
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401  (isolates data, HOME and CLIs before core is imported)
from core.agents.base import TurnResult
from core.bus import EventBus
from core.config import DATA, write_json
from core.labs import LabError, Labs, key_of
from core.relay import Streaming
from core.resources import REGISTRY, Resources
from core.sessions import SessionManager


def make_lab(sessions, bus, lab_id, roles=(), tasks=()):
    folder = tests.TMP / "labs" / lab_id
    (folder / ".lab").mkdir(parents=True, exist_ok=True)
    lab = {"id": lab_id, "name": lab_id, "created": time.time(), "template": "lead_review", "roles": [
        {"id": "pi", "title": "PI", "kind": "pi", "duty": "", "provider": "claude", "model": "claude-opus-5-5", "effort": "max"},
        *roles]}
    write_json(folder / ".lab/lab.json", lab)
    write_json(folder / ".lab/tasks.json", list(tasks))
    write_json(DATA / "labs.json", {"labs": [{"id": lab_id, "path": str(folder)}]})
    return Labs(sessions, bus, {"labs_root": str(tests.TMP / "labs")}), folder


ANALYST = {"id": "analyst", "title": "分析", "kind": "worker", "duty": "看数据", "provider": "claude",
           "model": "claude-sonnet-5-5", "effort": "high"}
WORKER = {"id": "m1", "title": "执行", "kind": "worker", "duty": "", "provider": "claude", "model": "claude-sonnet-5-5",
          "effort": "high"}


class ImportingACopy(unittest.IsolatedAsyncioTestCase):
    """A copy of a lab's folder, imported while the lab itself is still on the list, is a lab of its own with the
    same members: not a fresh team from the default template written over the copy's lab.json."""

    async def test_the_copy_keeps_its_members_and_their_tasks(self):
        bus = EventBus()
        sessions = SessionManager(bus, {})
        orig = f"orig{time.time_ns()}"
        labs, folder = make_lab(sessions, bus, orig, roles=[ANALYST], tasks=[
            {"id": 3, "title": "看分布", "detail": "看分布", "owner": "analyst", "by": "user", "by_label": "你",
             "status": "review", "created": time.time(), "result": "看完了"}])
        copy = folder.with_name(folder.name + "-copy")
        shutil.copytree(folder, copy)
        lab = labs.create("副本", "import", str(copy), "lead_review", {})
        self.assertNotEqual(lab["id"], orig)
        self.assertEqual([r["id"] for r in lab["roles"]], ["pi", "analyst"])
        on_disk = json.loads((copy / ".lab/lab.json").read_text())
        self.assertEqual((on_disk["id"], [r["id"] for r in on_disk["roles"]]), (lab["id"], ["pi", "analyst"]))
        self.assertEqual([r["id"] for r in labs.labs[orig]["roles"]], ["pi", "analyst"])   # the original as it was
        # its members start new conversations: the original's stay with the original
        self.assertNotEqual(sessions.specs[key_of(lab["id"], "analyst")]["session_id"],
                            sessions.specs[key_of(orig, "analyst")]["session_id"])
        sessions.submit = lambda *a, **k: asyncio.get_running_loop().create_future()   # (no CLI is run)
        labs.reject("user", lab["id"], 3, "再看一下尾部")                                 # used to fail: no analyst
        self.assertEqual(labs.tasks(lab["id"])[0]["status"], "doing")


class Leases(unittest.TestCase):
    """Who uses a server (core/resources.py)."""

    def setUp(self):
        REGISTRY.unlink(missing_ok=True)
        self.bus = EventBus()
        self.sessions = SessionManager(self.bus, {})
        self.labs, _ = make_lab(self.sessions, self.bus, f"res{time.time_ns()}", roles=[WORKER])
        self.lab = next(iter(self.labs.labs))
        self.told = []
        self.sessions.submit = lambda key, text, **kw: self.told.append((key, text))
        self.res = Resources(self.bus, self.labs, self.sessions)
        self.a, self.b = key_of(self.lab, "pi"), key_of(self.lab, "m1")

    def test_taking_back_one_use_leaves_the_others(self):
        self.res.use(self.a, "本机", "看日志", heavy=False)
        self.res.use(self.b, "本机", "跑评测", heavy=False)
        first = self.res.leases[0]
        self.res.done("", "本机", by_you=True, lease=first["id"])
        self.assertEqual([l["holder"] for l in self.res.leases], [self.b])
        self.assertEqual([k for k, _ in self.told], [self.a])                # only the one it was taken from is told

    def test_light_use_that_waited_to_become_heavy_is_one_use(self):
        self.res.use(self.a, "本机", "看日志", heavy=False)
        self.res.use(self.b, "本机", "训练", heavy=True)
        self.assertIn("排在第 1 位", self.res.use(self.a, "本机", "训练第二版", heavy=True)["text"])
        self.res.done(self.b, "本机")
        mine = [l for l in self.res.leases if l["holder"] == self.a]
        self.assertEqual([(l["heavy"], l["purpose"]) for l in mine], [(True, "训练第二版")])
        self.assertEqual(self.res.queue, [])
        self.assertEqual([k for k, _ in self.told], [self.a])


class ShortNotices(unittest.IsolatedAsyncioTestCase):
    """The secretary's answer goes out on Feishu and Telegram unless it already went out piece by piece."""

    async def test_a_short_answer_nothing_was_streamed_of_goes_out(self):
        ch = Streaming()
        self.assertFalse(ch.already_sent("已完成"))
        ch._streamed = ["我先看一下日志。"]
        self.assertFalse(ch.already_sent("好了"))                            # what went out was something else

    async def test_an_answer_that_went_out_as_it_was_said_is_not_sent_again(self):
        ch = Streaming()
        ch._streamed = ["训练跑完了，成功率 62%。", "**下一步**：把学习率调回 3e-4 再跑一轮。"]
        self.assertTrue(ch.already_sent("训练跑完了，成功率 62%。\n\n下一步：把学习率调回 3e-4 再跑一轮。"))
        ch._streamed = ["已完成"]
        self.assertTrue(ch.already_sent("已完成。"))


class AcceptedEarly(unittest.IsolatedAsyncioTestCase):
    """A task accepted while its owner is still at it stays accepted when the owner hands the result in."""

    async def asyncSetUp(self):
        self.bus = EventBus()
        self.sessions = SessionManager(self.bus, {})
        self.labs, _ = make_lab(self.sessions, self.bus, f"acc{time.time_ns()}", roles=[WORKER], tasks=[
            {"id": 5, "title": "调参", "detail": "调参", "owner": "m1", "by": "", "by_label": "PI", "status": "doing",
             "created": time.time(), "result": None, "criteria": "成功率过 60%"}])
        self.lab = self.labs.labs[next(iter(self.labs.labs))]
        self.role = self.labs.role(self.lab, "m1")

    async def handed_in(self, text: str):
        fut = asyncio.get_running_loop().create_future()
        fut.set_result(TurnResult(True, text))
        await self.labs._task_done(self.lab, self.role, {"id": 5}, "", fut)
        return self.labs.tasks(self.lab["id"])[0]

    async def test_it_stays_done_and_the_result_is_kept(self):
        self.labs.accept("user", self.lab["id"], 5, "够了")
        task = await self.handed_in("成功率 63%")
        self.assertEqual((task["status"], task["accepted_by"], task["result"]), ("done", "你", "成功率 63%"))

    async def test_sent_back_after_it_was_accepted_it_is_open_again(self):
        self.labs.accept("user", self.lab["id"], 5, "够了")
        self.sessions.submit = lambda *a, **k: asyncio.get_running_loop().create_future()   # (no CLI is run)
        self.labs.reject("user", self.lab["id"], 5, "再跑一个种子")
        task = self.labs.tasks(self.lab["id"])[0]
        self.assertEqual(task["status"], "doing")
        self.assertNotIn("accepted_by", task)
        self.assertEqual((await self.handed_in("两个种子都过 60%"))["status"], "review")


class UndoingLinks(unittest.IsolatedAsyncioTestCase):
    """A symbolic link a turn made is undone like a file (core/checkpoints.py)."""

    async def test_a_new_link_goes_with_the_rest_of_the_turn(self):
        from core.checkpoints import BIG, Checkpoints
        bus = EventBus()
        sessions = SessionManager(bus, {})
        labs, folder = make_lab(sessions, bus, f"link{time.time_ns()}")
        lab = next(iter(labs.labs.values()))
        (folder / "train.py").write_text("print(1)\n")
        (folder / "weights").mkdir()
        (folder / "weights" / "big.bin.part").write_bytes(b"\0" * (BIG + 1))
        cp = Checkpoints(labs)
        token = await cp.begin(key_of(lab["id"], "pi"))
        (folder / "train.py").write_text("print(2)\n")
        os.symlink("train.py", folder / "latest.py")
        os.symlink("weights", folder / "ckpt")                            # to a folder
        os.symlink("weights/big.bin.part", folder / "best")               # to a file too big to keep: the link is small
        changes = await cp.end(token)
        self.assertEqual([f["path"] for f in changes["files"]], ["best", "ckpt", "latest.py", "train.py"])
        undone = await cp.undo(lab["id"], changes["before"], changes["after"])
        self.assertEqual((sorted(undone["undone"]), undone["kept"]), (["best", "ckpt", "latest.py", "train.py"], []))
        self.assertEqual((folder / "train.py").read_text(), "print(1)\n")
        self.assertFalse(any(os.path.lexists(folder / n) for n in ("latest.py", "ckpt", "best")))
        self.assertTrue((folder / "weights" / "big.bin.part").exists())   # what they pointed at is not touched

    async def test_a_link_changed_again_after_the_turn_is_left_alone(self):
        from core.checkpoints import Checkpoints
        bus = EventBus()
        sessions = SessionManager(bus, {})
        labs, folder = make_lab(sessions, bus, f"link{time.time_ns()}")
        lab = next(iter(labs.labs.values()))
        (folder / "a.py").write_text("a\n")
        (folder / "b.py").write_text("b\n")
        cp = Checkpoints(labs)
        token = await cp.begin(key_of(lab["id"], "pi"))
        os.symlink("a.py", folder / "cur.py")
        changes = await cp.end(token)
        os.unlink(folder / "cur.py")
        os.symlink("b.py", folder / "cur.py")                             # pointed elsewhere since
        undone = await cp.undo(lab["id"], changes["before"], changes["after"])
        self.assertEqual((undone["undone"], undone["kept"]), ([], ["cur.py"]))
        self.assertEqual(os.readlink(folder / "cur.py"), "b.py")


class LeftWhileWaiting(unittest.TestCase):
    """A role taken out of its lab no longer holds or waits for anything (second round, 2026-12)."""

    def setUp(self):
        REGISTRY.unlink(missing_ok=True)
        self.bus = EventBus()
        self.sessions = SessionManager(self.bus, {})
        self.labs, _ = make_lab(self.sessions, self.bus, f"left{time.time_ns()}", roles=[
            WORKER, {**WORKER, "id": "m2", "title": "仿真"}])
        self.lab = next(iter(self.labs.labs))
        self.told = []
        self.sessions.submit = lambda key, text, **kw: self.told.append((key, text))
        self.res = Resources(self.bus, self.labs, self.sessions)
        self.labs.resources = self.res
        self.a, self.b, self.c = (key_of(self.lab, r) for r in ("pi", "m1", "m2"))

    def test_the_next_in_line_gets_it(self):
        self.res.use(self.a, "本机", "训练", heavy=True)
        self.res.use(self.b, "本机", "训练", heavy=True)
        self.res.use(self.c, "本机", "训练", heavy=True)
        self.labs.remove_role(self.lab, "m1")
        self.assertEqual([q["holder"] for q in self.res.queue], [self.c])
        self.res.done(self.a, "本机")                                     # used to fail (400) and hand it to m1
        self.assertEqual([l["holder"] for l in self.res.leases], [self.c])
        on_disk = json.loads(REGISTRY.read_text())
        self.assertEqual(([l["holder"] for l in on_disk["leases"]], on_disk["queue"]), ([self.c], []))

    def test_what_it_held_goes_on_and_what_was_left_on_disk_is_cleared_at_start(self):
        self.res.use(self.b, "本机", "训练", heavy=True)
        self.res.use(self.c, "本机", "训练", heavy=True)
        self.labs.remove_role(self.lab, "m1")
        self.assertEqual([l["holder"] for l in self.res.leases], [self.c])
        data = json.loads(REGISTRY.read_text())                           # as an earlier version left it
        data["leases"] = [{**data["leases"][0], "id": "old111", "holder": key_of(self.lab, "gone")}]
        write_json(REGISTRY, data)
        self.assertEqual(Resources(self.bus, self.labs, self.sessions).leases, [])


class DefaultTeam(unittest.TestCase):
    """A template's members are put on CLIs this computer has (here only Claude Code, tests/fakes)."""

    def test_a_vendor_that_is_not_installed_is_replaced(self):
        team = Labs.team("lead_review", {"provider": "claude", "model": "claude-opus-5-5"})
        self.assertEqual([(r["id"], r["provider"], r.get("was")) for r in team], [("reviewer", "claude", "codex")])
        self.assertEqual(team[0]["model"], "claude-opus-5-5")             # the PI's brain, as nothing else is here
        split = Labs.team("lead_split", {"provider": "claude", "model": "claude-opus-5-5"})
        self.assertEqual([(r["id"], r["provider"], r.get("was")) for r in split], [("p1", "claude", None), ("p2", "claude", "codex")])

    def test_the_lab_is_made_with_them(self):
        bus = EventBus()
        sessions = SessionManager(bus, {})
        labs, _ = make_lab(sessions, bus, f"team{time.time_ns()}")
        lab = labs.create(f"新{time.time_ns()}", "new", None, "lead_review", {"provider": "claude", "model": "claude-opus-5-5"})
        self.assertEqual([(r["id"], r["provider"]) for r in lab["roles"]], [("pi", "claude"), ("reviewer", "claude")])
        self.assertNotIn("was", lab["roles"][1])


class OldSessionsOfAnotherVendor(unittest.TestCase):
    """A role's past session is read with the parser of the CLI it was in, not the role's vendor now."""

    def test_after_a_change_of_vendor_the_old_session_is_read_as_what_it_was(self):
        from core.history import claude_file
        bus = EventBus()
        sessions = SessionManager(bus, {})
        cwd = str(tests.TMP / "labs")
        key = f"lab:old{time.time_ns()}:m1"   # (sessions are kept on disk between tests: a key of its own)
        sessions.ensure(key, provider="claude", model="claude-sonnet-5-5", cwd=cwd)
        old = "11111111-2222-3333-4444-555555555555"
        f = claude_file(cwd, old)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("".join(json.dumps(r) + "\n" for r in (
            {"type": "user", "message": {"role": "user", "content": "看一下日志"}, "timestamp": "2026-12-06T01:00:00Z"},
            {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "看完了"}]},
             "timestamp": "2026-12-06T01:00:05Z"})))
        sessions.adopt(key, old, "终端里的会话")
        sessions.update(key, provider="codex", model="gpt-6-astra")
        past = sessions.specs[key]["past_sessions"][-1]
        self.assertEqual((past["id"], past["provider"], past["model"]), (old, "claude", "claude-sonnet-5-5"))
        rows = sessions.page(key, session_id=old)["rows"]
        self.assertEqual([r["role"] for r in rows if r["role"] in ("user", "assistant")], ["user", "assistant"])
        del past["provider"], past["cwd"]                                  # archived before the vendor was written down
        sessions._found.clear()
        self.assertEqual(sessions._where(sessions.specs[key], old), ("claude", cwd))


class AnswerOfThePredecessor(unittest.IsolatedAsyncioTestCase):
    """Someone new takes the role while the one before is still answering: the answer stays with who gave it."""

    async def test_it_is_written_to_the_session_it_was_said_in(self):
        go = asyncio.Event()

        class Slow:
            async def run_turn(self, spec, prompt, on_event=None, on_proc=None, **kw):
                await go.wait()
                return TurnResult(True, "前任的最后一句", spec["session_id"])

        bus = EventBus()
        sessions = SessionManager(bus, {"claude": Slow()})
        key = f"lab:pred{time.time_ns()}:m1"
        sessions.ensure(key, provider="claude", model="claude-sonnet-5-5", cwd=str(tests.TMP))
        events = bus.subscribe()
        before = sessions.specs[key]["session_id"]
        fut = sessions.submit(key, "说点什么", via="app")
        await asyncio.sleep(0.05)
        await sessions.replace(key, handoff=False)                      # (a turn is running: no handover asked)
        after = sessions.specs[key]["session_id"]
        go.set()
        await fut
        said = lambda sid: [r["text"] for r in sessions._own_rows(key, sid) if r["role"] == "assistant"]
        self.assertEqual((said(before), said(after)), (["前任的最后一句"], []))
        sent = []
        while not events.empty():
            e = events.get_nowait()
            if e["type"] == "message" and e.get("role") == "assistant":
                sent.append(e)
        self.assertTrue(sent and all(e.get("former") for e in sent))    # the APP leaves it out of the new one's chat


class StoppedAfterItEnded(unittest.IsolatedAsyncioTestCase):
    """Stopping a run that has just ended by itself records how it ended, not "stopped"."""

    async def test_the_run_keeps_its_own_ending(self):
        from core.runs import Runs
        bus = EventBus()
        sessions = SessionManager(bus, {})
        labs, _ = make_lab(sessions, bus, f"run{time.time_ns()}")
        lab = next(iter(labs.labs))
        sessions.submit = lambda *a, **k: None
        runs = Runs(bus, sessions, labs, None)
        rid = (await runs.start(key_of(lab, "pi"), "echo done", "", "快"))["run"]
        proc = runs.procs[(lab, rid)]
        for _ in range(200):
            if proc.poll() is not None and (tests.TMP / "labs" / lab / ".lab/runs" / str(rid) / "exit_code").exists():
                break
            await asyncio.sleep(0.02)
        self.assertEqual(runs.get(labs.labs[lab], rid)["status"], "running")   # not looked at yet (every 3 s)
        self.assertIn("已经结束了（完成）", runs.stop(lab, rid, "你")["text"])
        run = runs.get(labs.labs[lab], rid)
        self.assertEqual((run["status"], run["exit_code"]), ("done", 0))


class ThirdRound(unittest.IsolatedAsyncioTestCase):
    """What the third outside test (2026-12-06) found in the fixes of the second."""

    async def test_work_sent_back_in_a_copy_reports_to_the_copy(self):
        bus = EventBus()
        sessions = SessionManager(bus, {})
        orig = f"orig{time.time_ns()}"
        labs, folder = make_lab(sessions, bus, orig, roles=[ANALYST], tasks=[
            {"id": 4, "title": "看尾部", "detail": "看尾部", "owner": "analyst", "by": key_of(orig, "pi"),
             "by_label": "原 · PI", "status": "review", "created": time.time(), "result": "看完了"}])
        copy = folder.with_name(folder.name + "-copy")
        shutil.copytree(folder, copy)
        lab = labs.create("副本", "import", str(copy), "lead_review", {})
        self.assertEqual(labs.tasks(lab["id"])[0]["by"], key_of(lab["id"], "pi"))
        self.assertEqual(labs.tasks(orig)[0]["by"], key_of(orig, "pi"))              # the original's stays its own
        sent = []

        def submit(key, text, **kw):
            sent.append((key, f := asyncio.get_running_loop().create_future()))
            return f
        sessions.submit = submit
        labs.reject("user", lab["id"], 4, "再看一下")
        self.assertEqual(sent[-1][0], key_of(lab["id"], "analyst"))
        sent[-1][1].set_result(TurnResult(True, "改好了"))
        await asyncio.sleep(0.05)
        self.assertEqual(sent[-1][0], key_of(lab["id"], "pi"))                       # used to be the original's PI

    def test_with_only_codex_the_pi_is_on_codex_too(self):
        codex_only = {"codex": {"name": "ChatGPT · Codex", "icon": "openai", "efforts": ["low", "high", "xhigh"],
                                "models": [{"id": "gpt-6-astra", "name": "GPT-6", "efforts": ["low", "high", "xhigh"]}]}}
        bus = EventBus()
        sessions = SessionManager(bus, {})
        labs, _ = make_lab(sessions, bus, f"cx{time.time_ns()}")
        with mock.patch("core.providers.catalog", return_value=codex_only):
            lab = labs.create(f"新{time.time_ns()}", "new", None, "lead_review",
                              {"provider": "claude", "model": "claude-opus-5-5", "effort": "max"})
        pi = lab["roles"][0]
        self.assertEqual((pi["provider"], pi["model"], pi["effort"]), ("codex", "gpt-6-astra", "xhigh"))
        self.assertEqual([r["provider"] for r in lab["roles"]], ["codex", "codex"])
        self.assertEqual(sessions.specs[key_of(lab["id"], "pi")]["provider"], "codex")
        self.assertFalse(any("was" in r for r in lab["roles"]))

    def test_a_codex_session_is_read_whole_after_a_change_to_claude(self):
        bus = EventBus()
        sessions = SessionManager(bus, {})
        key = f"lab:cx{time.time_ns()}:m1"
        spec = sessions.ensure(key, provider="codex", model="gpt-6-astra", cwd=str(tests.TMP))
        real = f"019a0000-0000-7000-8000-{time.time_ns() % 10**12:012d}"
        spec.update(session_aliases={real: spec["session_id"]}, session_id=real, started=True)  # as after a first turn
        f = Path.home() / ".codex/sessions/2026/12/06" / f"rollout-2026-12-06T01-00-00-{real}.jsonl"
        f.parent.mkdir(parents=True, exist_ok=True)
        item = lambda ts, p: json.dumps({"timestamp": f"2026-12-06T01:00:0{ts}Z", "type": "response_item", "payload": p})
        f.write_text("\n".join([
            item(0, {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "看一下日志"}]}),
            item(1, {"type": "reasoning", "summary": [{"text": "先列文件"}]}),
            item(2, {"type": "function_call", "name": "shell", "call_id": "c1", "arguments": '{"command": ["ls"]}'}),
            item(3, {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "看完了"}]}),
        ]) + "\n")
        before = [r["role"] for r in sessions.page(key, session_id=real)["rows"]]
        self.assertEqual(before, ["user", "thinking", "tool", "assistant"])
        sessions.update(key, provider="claude", model="claude-sonnet-5-5")
        self.assertEqual(spec["past_sessions"][-1]["model"], "gpt-6-astra")
        self.assertEqual([r["role"] for r in sessions.page(key, session_id=real)["rows"]], before)   # was 2 of 4

    async def test_the_new_secretary_does_not_show_the_last_words_of_the_one_before(self):
        go = asyncio.Event()

        class Slow:
            async def run_turn(self, spec, prompt, on_event=None, on_proc=None, **kw):
                await go.wait()
                return TurnResult(True, "前任的最后一句", spec["session_id"])

        bus = EventBus()
        sessions = SessionManager(bus, {"claude": Slow()})
        sessions.specs.pop("secretary", None)
        (DATA / "transcripts/secretary.jsonl").unlink(missing_ok=True)
        sessions._own.clear()
        sessions.ensure("secretary", provider="claude", model="claude-opus-5-5", cwd=str(tests.TMP / f"sec{time.time_ns()}"))
        fut = sessions.submit("secretary", "说点什么", via="app")
        await asyncio.sleep(0.05)
        await sessions.replace("secretary", handoff=False)
        go.set()
        await fut
        shown = [r["text"] for r in sessions.page("secretary")["rows"] if r["role"] == "assistant"]
        self.assertEqual(shown, [])                                                   # the APP's page of it now


class TaskOwnership(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bus = EventBus()
        self.sessions = SessionManager(self.bus, {})
        self.lid = f"owner{time.time_ns()}"
        self.task = {"id": 1, "title": "检查样本", "detail": "列出有误的样本", "owner": "m1",
                     "by": key_of(self.lid, "pi"), "by_label": "原件 · PI", "status": "review",
                     "created": time.time(), "result": "初检完成"}
        self.labs, self.folder = make_lab(self.sessions, self.bus, self.lid, [WORKER, ANALYST], [self.task])

    def add(self, title):
        return self.labs.add_role(self.lid, title, "worker", "", "claude", "claude-sonnet-5-5", "high")

    def test_removal_waits_for_review_and_retired_keys_survive_restart(self):
        with self.assertRaisesRegex(LabError, "#1"):
            self.labs.remove_role(self.lid, "m1")
        self.assertIn(key_of(self.lid, "m1"), self.sessions.specs)
        self.labs.accept("user", self.lid, 1)
        self.labs.remove_role(self.lid, "m1")
        self.labs.remove_role(self.lid, "analyst")
        self.labs = Labs(self.sessions, self.bus, {})
        self.assertNotEqual(self.add("排版员")["id"], "m1")
        self.assertNotEqual(self.add("Analyst")["id"], "analyst")
        self.assertEqual(self.labs.tasks_view(self.lid)[0]["owner_title"], WORKER["title"])
        with self.assertRaises(LabError):
            self.labs.reject("user", self.lid, 1, "复查")

    def test_assigner_is_needed_too_and_old_task_ids_are_reserved(self):
        self.task.update(by=key_of(self.lid, "analyst"), owner="m2", status="doing")
        write_json(self.folder / ".lab/tasks.json", [self.task])
        with self.assertRaisesRegex(LabError, "#1"):
            self.labs.remove_role(self.lid, "analyst")
        self.assertEqual(self.add("资料员")["id"], "m3")

    async def test_copy_of_running_task_waits_for_an_explicit_retry(self):
        from core.attention import Attention
        self.task.update(status="doing", result=None, criteria="附上编号")
        write_json(self.folder / ".lab/tasks.json", [self.task])
        copy = self.folder.with_name(self.lid + "-copy")
        shutil.copytree(self.folder, copy)
        self.labs.attention = Attention(self.bus, self.sessions, self.labs)
        other = self.labs.create("副本", "import", str(copy), "solo", {})["id"]
        self.assertEqual(self.labs.tasks(self.lid), [self.task])
        self.assertEqual(self.labs.tasks(other)[0]["status"], "failed")
        self.assertFalse(self.sessions.busy(key_of(other, "m1")))
        labs = Labs(self.sessions, self.bus, {})
        labs.attention = Attention(self.bus, self.sessions, labs)
        notices = lambda: [i for i in labs.attention.listing() if i["lab"] == other]
        self.assertEqual([(i["key"], i["task"]) for i in notices()], [(key_of(other, "m1"), 1)])
        self.assertEqual(labs.tasks(other)[0]["interrupted"], "copy")
        with mock.patch.object(labs, "_send_task") as send:
            labs.resend(other, 1)
            with self.assertRaises(LabError):
                labs.resend(other, 1)
            send.assert_called_once()
            self.assertEqual(send.call_args.args[3], key_of(other, "pi"))
            self.assertIn("附上编号", send.call_args.args[4])
        self.assertEqual(notices(), [])
        self.assertEqual(labs.tasks(other)[0]["status"], "doing")
        self.assertNotIn("interrupted", labs.tasks(other)[0])

    def test_new_team_added_roles_and_switches_fit_the_selected_model(self):
        models = [{"id": "gpt-6-astra", "name": "A", "efforts": ["low", "high", "persistent"]},
                  {"id": "other", "name": "B", "efforts": ["max"]}]
        with mock.patch("core.providers.catalog", return_value={"codex": {"models": models, "efforts": ["low", "high", "max", "persistent"]}}):
            lab = self.labs.create(self.lid + "-new", "new", None, "lead_review", {})
            self.assertEqual([r["effort"] for r in lab["roles"]], ["high", "high"])
            r = self.labs.add_role(self.lid, "排版员", "worker", "", "codex", "other", "low")
            self.assertEqual(r["effort"], "max")
            self.labs.update_role(self.lid, r["id"], model="gpt-6-astra")
            self.assertEqual(self.sessions.specs[key_of(self.lid, r["id"])]["effort"], "high")
            self.labs.update_role(self.lid, r["id"], effort="persistent")
            self.assertEqual(r["effort"], "persistent")


class NewEffortLevel(unittest.IsolatedAsyncioTestCase):
    """2026-12-11: Codex's model list gained a level Principal had never heard of, /api/providers answered 500, and
    the APP, which waited for it together with the labs, showed no labs at all."""

    def test_a_level_nobody_knows_comes_last(self):
        from core import providers
        cache = Path.home() / ".codex/models_cache.json"
        cache.parent.mkdir(parents=True, exist_ok=True)
        before = cache.read_text() if cache.exists() else None
        cache.write_text(json.dumps({"models": [
            {"slug": "gpt-new", "display_name": "New", "visibility": "list",
             "supported_reasoning_levels": [{"effort": e} for e in ("ultra", "low", "persistent", "high")]},
            {"slug": "gpt-odd", "display_name": "Odd", "supported_reasoning_levels": [{"effort": "persistent"}, {}]}]}))
        try:
            with mock.patch("core.settings.installed", lambda name: name == "codex"):
                codex = providers.catalog()["codex"]
                self.assertEqual(providers.model_name("codex", "gpt-new"), "New")   # the PI's roster reads it too
        finally:
            cache.write_text(before) if before is not None else cache.unlink()
        self.assertEqual(codex["efforts"], ["low", "high", "ultra", "persistent"])
        self.assertEqual([m["efforts"] for m in codex["models"]], [["low", "high", "ultra", "persistent"], ["persistent"]])
        self.assertEqual(providers.strongest(codex["efforts"]), "ultra")               # can be picked, is never the default

    async def test_a_new_model_is_told_to_the_app_while_it_is_open(self):
        from core import providers
        bus, told = EventBus(), []
        bus.publish = lambda kind, **kw: told.append(kind)
        bin_ = Path(os.environ["HOME"]) / f"bin{time.time_ns()}"
        bin_.mkdir()
        cache = Path.home() / ".codex/models_cache.json"
        cache.parent.mkdir(parents=True, exist_ok=True)
        rows = lambda *ids: json.dumps({"models": [{"slug": i, "supported_reasoning_levels": [{"effort": "high"}]} for i in ids]})
        cache.write_text(rows("gpt-a"))
        fake = bin_ / "codex"                      # like Codex: asked for its models, it renews the file it keeps them in
        fake.write_text(f"#!/bin/sh\n[ \"$1 $2\" = 'debug models' ] && cp '{bin_}/next' '{cache}'\n")
        fake.chmod(0o755)
        (bin_ / "next").write_text(rows("gpt-a"))
        ids = lambda: [m["id"] for m in providers.catalog()["codex"]["models"]]
        try:
            with mock.patch.dict(os.environ, PATH=f"{bin_}:{os.environ['PATH']}"), \
                    mock.patch("core.settings.installed", lambda name: name == "codex"):
                models = providers.Models(bus)
                self.assertFalse(await models.refresh())                               # nothing new: nothing said
                (bin_ / "next").write_text(rows("gpt-b", "gpt-a"))
                self.assertFalse(await models.refresh())                               # looked a moment ago
                os.utime(cache, (time.time() - 290,) * 2)
                self.assertTrue(await models.refresh())                                # its time has come
                self.assertEqual((told, ids()), (["catalog"], ["gpt-b", "gpt-a"]))
                (bin_ / "next").write_text(rows("gpt-c"))
                self.assertTrue(await models.refresh(force=True))                      # the refresh button does not wait
                self.assertEqual((told, ids()), (["catalog"] * 2, ["gpt-c"]))
                with mock.patch("core.providers.refresh_agy_models", side_effect=RuntimeError("agy")), \
                        self.assertLogs("providers", "ERROR"):
                    self.assertFalse(await models.refresh(force=True))                 # one vendor's trouble stays its own
        finally:
            cache.unlink()


if __name__ == "__main__":
    unittest.main()
