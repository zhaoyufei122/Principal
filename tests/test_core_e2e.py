"""The whole core, started as the APP starts it, driven over its real HTTP and WebSocket interface, with a stand-in
CLI (tests/fakes/claude) in place of the vendors'. Nothing here reaches the network or your real data."""
import asyncio
import json
import os
import subprocess
import sys
import time
import unittest
import urllib.request
from pathlib import Path

import websockets

import tests
from core import sandbox

DATA = tests.TMP / "e2e-data"
LAB = tests.TMP / "labs" / "e2e"
PI, M1, R1 = "lab:e2e:pi", "lab:e2e:m1", "lab:e2e:r1"
TLAB, TR1 = tests.TMP / "labs" / "term", "lab:term:r1"   # the lab of the core that runs with terminals on
HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def make_lab(folder, lab_id, tasks):
    (folder / ".lab").mkdir(parents=True)
    role = lambda rid, title, kind: {"id": rid, "title": title, "kind": kind, "duty": "", "provider": "claude",
                                     "model": "claude-sonnet-5-5", "effort": "high"}
    (folder / ".lab/lab.json").write_text(json.dumps({"id": lab_id, "name": "演示", "created": time.time(),
                                                       "roles": [role("pi", "PI", "pi"), role("m1", "执行", "worker"),
                                                                 role("r1", "复核", "reviewer")]}))
    (folder / ".lab/tasks.json").write_text(json.dumps(tasks))


class Running:
    """A core process on its own data folder, started and stopped as the APP does it."""

    def __init__(self, data, terminals=False):
        self.data = data
        self.out = open(data / "core.out", "a")  # a file, not a pipe: nobody reads it while the tests run
        env = {**os.environ, "LAB_SUPERVISOR_DATA": str(data)}
        if terminals:  # as in the APP: a role's turns run in the interactive CLI core keeps open for it
            del env["PRINCIPAL_HEADLESS"]
        self.proc = subprocess.Popen([sys.executable, "-m", "core.main", "--no-telegram"], cwd=tests.ROOT,
                                     env=env, stdout=self.out, stderr=subprocess.STDOUT)
        deadline = time.time() + 30
        while True:  # core.json is written just before it listens: wait until it answers
            try:
                info = json.loads((data / "core.json").read_text())
                if info["pid"] != self.proc.pid:
                    raise ValueError("the file of an earlier run")
                self.base, self.token = f"127.0.0.1:{info['port']}", info["token"]
                HTTP.open(f"http://{self.base}/api/health", timeout=2).close()
                break
            except (OSError, ValueError):
                if self.proc.poll() is not None or time.time() > deadline:
                    raise RuntimeError("core did not start:\n" + (data / "core.out").read_text()[-2000:])
                time.sleep(0.1)

    def stop(self):
        self.proc.terminate()  # what Electron sends when you quit the APP
        try:
            self.proc.wait(15)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        self.out.close()

    def call(self, path, body=None):
        req = urllib.request.Request(f"http://{self.base}{path}", data=None if body is None else json.dumps(body).encode(),
                                     headers={"X-Lab-Token": self.token, "Content-Type": "application/json"})
        return json.load(HTTP.open(req, timeout=30))

    def settled(self, check, seconds=12):
        """Wait until the state says so (turns end a moment after their last event)."""
        end = time.time() + seconds
        while True:
            state = self.call("/api/state")
            if check(state) or time.time() > end:
                return state
            time.sleep(0.2)


class Core(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        DATA.mkdir()
        task = lambda tid, title, created: {"id": tid, "title": title, "detail": title, "owner": "m1", "by": PI, "by_label": "PI",
                                            "status": "doing", "created": created, "result": None}
        make_lab(LAB, "e2e", [task(2, "一个月前留下的", time.time() - 30 * 86400), task(3, "跑基线", time.time() - 300)])
        (DATA / "labs.json").write_text(json.dumps({"labs": [{"id": "e2e", "path": str(LAB)}]}))
        # the run of core before this one ended while m1 was at task 3 (SessionManager._owe); nobody was at task 2
        (DATA / "owed.json").write_text(json.dumps({M1: {"since": time.time() - 200, "tasks": [3], "asked": False}}))
        cls.core = Running(DATA)
        cls.base, cls.token = cls.core.base, cls.core.token

    @classmethod
    def tearDownClass(cls):
        cls.core.stop()

    def call(self, path, body=None):
        req = urllib.request.Request(f"http://{self.base}{path}", data=None if body is None else json.dumps(body).encode(),
                                     headers={"X-Lab-Token": self.token, "Content-Type": "application/json"})
        return json.load(HTTP.open(req, timeout=30))

    def socket(self, more=""):
        return websockets.connect(f"ws://{self.base}/ws?token={self.token}{more}")

    async def until(self, ws, done, seconds=20):
        seen = []
        while True:
            seen.append(json.loads(await asyncio.wait_for(ws.recv(), seconds)))
            if done(seen[-1]):
                return seen

    async def settled(self, check, seconds=10):
        """Wait until the state says so (turns end a moment after their last event)."""
        end = time.time() + seconds
        while True:
            state = self.call("/api/state")
            if check(state) or time.time() > end:
                return state
            await asyncio.sleep(0.2)

    async def test_1_a_restart_closed_the_task_it_cut_off_and_no_other(self):
        state = self.call("/api/state")
        self.assertEqual([(i["kind"], i["key"], i["task"]) for i in state["attention"]], [("failed", M1, 3)])
        self.assertEqual({t["id"]: t["status"] for t in self.call("/api/labs/e2e/tasks")}, {2: "doing", 3: "failed"})
        self.assertEqual(json.loads((DATA / "owed.json").read_text()), {})  # told once

    async def test_2_a_turn_arrives_in_one_format_numbered_and_is_in_the_history(self):
        async with self.socket() as ws:
            hello = json.loads(await ws.recv())
            self.assertEqual((hello["type"], hello["resync"]), ("hello", True))  # a first connection loads everything
            self.call("/api/sessions/secretary/message", {"text": "你好"})
            seen = await self.until(ws, lambda e: e["type"] == "message" and e.get("role") == "assistant")
        seqs = [e["seq"] for e in seen]
        self.assertEqual(seqs, list(range(seqs[0], seqs[0] + len(seqs))))
        self.assertNotIn("agent_event", {e["type"] for e in seen})             # raw CLI events never leave core
        steps = []
        for e in seen:
            for op in e.get("ops") or []:
                if op["op"] == "put":
                    steps[op["i"]:op["i"] + 1] = [dict(op["step"])]
                elif op["op"] == "add":
                    steps[op["i"]]["text"] += op["text"]
        self.assertEqual([s["role"] for s in steps], ["thinking", "tool", "assistant"])
        self.assertEqual(steps[2]["text"], "收到：你好")
        self.assertEqual(steps[1]["detail"]["ok"], True)
        await self.settled(lambda s: s["sessions"]["secretary"]["state"] == "idle")
        page = self.call("/api/sessions/secretary/history?limit=10")
        self.assertEqual([r["role"] for r in page["rows"]], ["user", "thinking", "tool", "assistant"])  # the same turn, from the CLI's file
        self.assertEqual(self.call("/api/state")["live"], {})
        # coming back after a moment away: only what was missed is sent
        async with self.socket(f"&since={seqs[2]}&boot={hello['boot']}") as ws:
            again = json.loads(await ws.recv())
            self.assertFalse(again["resync"])
            first = json.loads(await asyncio.wait_for(ws.recv(), 5))
            self.assertEqual(first["seq"], seqs[3])
        async with self.socket("&since=1&boot=another-run") as ws:
            self.assertTrue(json.loads(await ws.recv())["resync"])

    async def test_3_a_question_with_options_reaches_you_and_your_answer_reaches_the_role(self):
        self.call(f"/api/sessions/{PI}/message", {"text": 'lab report "手续费按万 2.5 还是万 3？" --option "万 2.5" --option "万 3"'})
        state = await self.settled(lambda s: any(i["kind"] == "question" for i in s["attention"]))
        q = next(i for i in state["attention"] if i["kind"] == "question")
        self.assertEqual((q["key"], q["options"]), (PI, ["万 2.5", "万 3"]))
        await self.settled(lambda s: s["sessions"][PI]["state"] == "idle" and s["sessions"]["secretary"]["state"] == "idle")
        self.call(f"/api/attention/{q['id']}", {"action": "answer", "text": "万 2.5"})
        state = await self.settled(lambda s: s["sessions"][PI]["state"] == "idle" and not any(i["kind"] == "question" for i in s["attention"]))
        self.assertFalse([i for i in state["attention"] if i["kind"] == "question"])
        rows = self.call(f"/api/sessions/{PI}/history?limit=4")["rows"]
        self.assertEqual(rows[-1]["text"], "收到：万 2.5")

    async def test_4_a_failed_turn_waits_for_you_and_is_cleared_by_one_that_works(self):
        self.call(f"/api/sessions/{M1}/message", {"text": "请 fail"})
        state = await self.settled(lambda s: any(i["kind"] == "failed" and not i.get("task") for i in s["attention"]))
        failed = [i for i in state["attention"] if i["kind"] == "failed" and not i.get("task")]
        self.assertEqual([i["key"] for i in failed], [M1])
        self.assertIn("按要求出错", failed[0]["text"])
        self.call(f"/api/attention/{failed[0]['id']}", {"action": "retry"})
        state = await self.settled(lambda s: s["sessions"][M1]["state"] == "idle"
                                   and not any(i["kind"] == "failed" and not i.get("task") for i in s["attention"]))
        self.assertFalse([i for i in state["attention"] if i["kind"] == "failed" and not i.get("task")])

    async def test_5_a_role_whose_cli_is_not_installed_says_so_in_plain_words(self):
        self.call("/api/labs/e2e/roles", {"title": "复核", "kind": "reviewer", "duty": "", "provider": "codex",
                                          "model": "gpt-x", "effort": "high"})
        key = next(k for k, v in self.call("/api/state")["sessions"].items() if v["provider"] == "codex")
        self.call(f"/api/sessions/{key}/message", {"text": "看一下"})
        state = await self.settled(lambda s: any(i["key"] == key for i in s["attention"]))
        text = next(i["text"] for i in state["attention"] if i["key"] == key)
        self.assertIn("找不到 codex 命令：Codex 没有安装", text)
        self.assertNotIn("Errno", text)

    async def test_6_every_turn_of_a_session_stays_in_its_history(self):
        """Turn after turn goes into one session: the second must resume the first, not start over in its place."""
        for text in ("第一句", "第二句", "第三句"):
            self.call(f"/api/sessions/{M1}/message", {"text": text})
            await self.settled(lambda s, t=text: s["sessions"][M1]["state"] == "idle" and any(
                r["text"] == f"收到：{t}" for r in self.call(f"/api/sessions/{M1}/history?limit=40")["rows"]))
        rows = self.call(f"/api/sessions/{M1}/history?limit=200")["rows"]
        said = [r["text"] for r in rows if r["role"] == "assistant"]
        for text in ("第一句", "第二句", "第三句"):
            self.assertIn(f"收到：{text}", said)
        self.assertFalse([r for r in rows if r["role"] == "error" and "session" in r["text"].lower()], rows)


    @unittest.skipUnless(sandbox.check()["ok"], "bubblewrap cannot run here")
    async def test_7_a_reviewer_cannot_change_the_lab_folder_whatever_command_it_runs(self):
        """Its CLI's own read-only setting covers its file tools; a shell command is stopped by the system."""
        for key, written in ((R1, False), (M1, True)):
            name = f"proof-{key[-2:]}.txt"
            t0 = time.time()
            self.call(f"/api/sessions/{key}/message", {"text": f"run: touch {name}; echo rc=$?"})
            await self.settled(lambda s: s["sessions"][key]["state"] == "idle" and time.time() - t0 > 1)
            rows = [r for r in self.call(f"/api/sessions/{key}/history?limit=20")["rows"] if r["ts"] >= t0 - 1]
            said = "".join((r.get("detail") or {}).get("output") or "" for r in rows if r["role"] == "tool")
            self.assertEqual((LAB / name).exists(), written, said)
            self.assertIn("rc=0" if written else "Read-only file system", said)
            self.assertTrue([r for r in rows if r["role"] == "assistant"], rows)  # and it could still answer


    @unittest.skipUnless(sandbox.check()["ok"], "bubblewrap cannot run here")
    async def test_8_what_core_runs_for_a_reviewer_cannot_change_the_folder_either(self):
        """A background run and a command on this computer as a device are started by core, outside the role's own
        sandbox: for a read-only role they are closed in the same way."""
        runs = LAB / ".lab/runs"
        for key, written in ((R1, False), (M1, True)):
            who = key[-2:]
            idle = lambda s: s["sessions"][key]["state"] == "idle"
            t0 = time.time()
            # (a device command runs where core runs, so the file is named by its whole path)
            self.call(f"/api/sessions/{key}/message", {"text": f'lab res run local "touch {LAB}/res-{who}.txt; echo rc=$?"'})
            await self.settled(lambda s: idle(s) and time.time() - t0 > 1)
            self.assertEqual((LAB / f"res-{who}.txt").exists(), written)
            before = len(list(runs.glob("*/exit_code"))) if runs.exists() else 0
            t0 = time.time()
            self.call(f"/api/sessions/{key}/message", {"text": f'lab run "touch run-{who}.txt; echo done"'})
            end = time.time() + 15
            while time.time() < end and len(list(runs.glob("*/exit_code"))) == before:
                await asyncio.sleep(0.2)
            done = max(runs.glob("*/exit_code"), key=lambda f: int(f.parent.name))
            log = (done.parent / "output.log").read_text()
            self.assertEqual((LAB / f"run-{who}.txt").exists(), written, log)
            self.assertEqual(done.read_text().strip(), "0", log)   # the run itself went through, and its log was written
            self.assertIn("done", log)
            if not written:
                self.assertIn("Read-only file system", log)
            await self.settled(lambda s: idle(s) and time.time() - t0 > 2)  # its result comes back as a turn of its own


    async def test_9_only_a_message_that_waits_for_the_turn_is_said_to_wait(self):
        """Opened while a turn runs, the conversation marks what is still in the queue, and not the message the turn
        is answering (which the CLI's own file dates a moment after the turn began)."""
        users = lambda: [(r["text"], bool(r.get("queued"))) for r in self.call(f"/api/sessions/{M1}/history?limit=20")["rows"]
                         if r["role"] == "user" and r["text"] in ("第一条 slow 0.8", "第二条")]
        async with self.socket() as ws:
            self.call(f"/api/sessions/{M1}/message", {"text": "第一条 slow 0.8"})
            await self.settled(lambda s: s["sessions"][M1]["state"] == "working")
            await asyncio.sleep(0.5)   # the stand-in CLI has written the first message down by now
            self.call(f"/api/sessions/{M1}/message", {"text": "第二条"})
            self.assertEqual(users(), [("第一条 slow 0.8", False), ("第二条", True)])
            said = []
            while len(said) < 2:   # and the APP is told the same as it happens
                e = json.loads(await asyncio.wait_for(ws.recv(), 20))
                if e.get("type") == "message" and e.get("key") == M1 and e.get("role") == "user" and e["text"][:3] in ("第一条", "第二条"):
                    said.append((e["text"], bool(e.get("queued"))))
            self.assertEqual(said, [("第一条 slow 0.8", False), ("第二条", True)])
        t0 = time.time()
        await self.settled(lambda s: s["sessions"][M1]["state"] == "idle" and time.time() - t0 > 2, seconds=20)
        self.assertEqual(users(), [("第一条 slow 0.8", False), ("第二条", False)])


class Quit(unittest.TestCase):
    """You quit the APP while the secretary is in the middle of a turn, and open it again."""

    def test_the_turn_that_quitting_cut_off_waits_for_you_at_the_next_start(self):
        data = tests.TMP / "quit-data"
        data.mkdir()
        core = Running(data)
        try:
            core.call("/api/sessions/secretary/message", {"text": "把周报写了 slow 4"})
            core.settled(lambda s: s["sessions"]["secretary"]["state"] == "working")
            self.assertIn("secretary", json.loads((data / "owed.json").read_text()))
        finally:
            core.stop()
        self.assertIn("secretary", json.loads((data / "owed.json").read_text()))  # quitting did not wipe it
        core = Running(data)
        try:
            items = core.call("/api/state")["attention"]
            self.assertEqual([(i["kind"], i["key"]) for i in items], [("failed", "secretary")])
            self.assertIn("被打断", items[0]["text"])
            core.call(f"/api/attention/{items[0]['id']}", {"action": "retry"})   # 让它接着做
            state = core.settled(lambda s: not s["attention"] and s["sessions"]["secretary"]["state"] == "idle")
            self.assertEqual(state["attention"], [])
            rows = core.call("/api/sessions/secretary/history?limit=3")["rows"]
            self.assertEqual(rows[-1]["role"], "assistant")
        finally:
            core.stop()
        self.assertEqual(json.loads((data / "owed.json").read_text()), {})          # a quiet quit owes nothing

    def test_a_task_that_quitting_cut_off_is_closed_at_the_next_start_and_goes_out_again(self):
        data, folder = tests.TMP / "quit-task-data", tests.TMP / "labs" / "q2"
        data.mkdir()
        make_lab(folder, "q2", [])
        (data / "labs.json").write_text(json.dumps({"labs": [{"id": "q2", "path": str(folder)}]}))
        pi, m1 = "lab:q2:pi", "lab:q2:m1"
        core = Running(data)
        try:
            core.call(f"/api/sessions/{pi}/message", {"text": 'lab assign m1 "跑基线 slow 1"'})
            core.settled(lambda s: s["sessions"][m1]["state"] == "working")
        finally:
            core.stop()
        task = json.loads((folder / ".lab/tasks.json").read_text())[0]
        self.assertEqual(task["status"], "doing")                                   # quitting itself closes nothing
        core = Running(data)
        try:
            items = {(i["key"], i.get("task")): i for i in core.call("/api/state")["attention"]}
            self.assertIn((m1, 1), items)
            task = core.call("/api/labs/q2/tasks")[0]
            self.assertEqual(task["status"], "failed")
            self.assertIn("被打断", task["result"])
            notes = json.loads((data / "sessions.json").read_text())[pi].get("notes") or []
            self.assertTrue(any("#1" in n and "被打断" in n for n in notes), notes)    # the PI reads so at its next turn
            core.call(f"/api/attention/{items[(m1, 1)]['id']}", {"action": "retry"})   # 重新派出去
            end = time.time() + 25
            while core.call("/api/labs/q2/tasks")[0]["status"] != "done" and time.time() < end:
                time.sleep(0.3)
            self.assertEqual(core.call("/api/labs/q2/tasks")[0]["status"], "done")
            self.assertNotIn((m1, 1), {(i["key"], i.get("task")) for i in core.call("/api/state")["attention"]})
        finally:
            core.stop()


class Terminals(unittest.TestCase):
    """Terminals on, as in the APP: the secretary's turns run in the CLI that core keeps open for her in a
    pseudo-terminal (the stand-in's interactive mode), where you can also type yourself."""

    @classmethod
    def setUpClass(cls):
        data = tests.TMP / "term-data"
        data.mkdir()
        make_lab(TLAB, "term", [])
        (data / "labs.json").write_text(json.dumps({"labs": [{"id": "term", "path": str(TLAB)}]}))
        cls.core = Running(data, terminals=True)
        state = cls.core.settled(lambda s: s["sessions"]["secretary"]["console"]["state"] == "ready", 40)
        assert state["sessions"]["secretary"]["console"]["state"] == "ready", state["sessions"]["secretary"]["console"]

    @classmethod
    def tearDownClass(cls):
        cls.core.stop()

    def say(self, text):
        self.core.call("/api/sessions/secretary/message", {"text": text})

    def at_work(self):
        """The turn is running in the terminal (its first step is out), not only typed into it."""
        state = self.core.settled(lambda s: (s["live"].get("secretary") or {}).get("steps"))
        self.assertTrue((state["live"].get("secretary") or {}).get("steps"), state["sessions"]["secretary"])

    def idle(self, seconds=20):
        state = self.core.settled(lambda s: s["sessions"]["secretary"]["state"] == "idle", seconds)
        self.assertEqual(state["sessions"]["secretary"]["state"], "idle")
        return state

    def rows(self, since, key="secretary"):
        return [r for r in self.core.call(f"/api/sessions/{key}/history?limit=40")["rows"] if r["ts"] >= since]

    def session_id(self, key):
        return self.core.call("/api/state")["sessions"][key]["session_id"]

    def test_1_what_you_say_while_she_works_is_answered_within_that_turn(self):
        t0 = time.time()
        self.say("看一下显卡 slow 1.5")
        self.at_work()
        self.say("顺便看看磁盘")
        self.idle()
        rows = self.rows(t0)
        self.assertEqual([r["text"] for r in rows if r["role"] == "user"], ["看一下显卡 slow 1.5", "顺便看看磁盘"])
        self.assertEqual([r["text"] for r in rows if r["role"] == "assistant"], ["收到：看一下显卡 slow 1.5；顺便看看磁盘"])
        # the conversation says which of the two went into the running turn, and still knows it came from the APP
        self.assertEqual([(bool(r.get("mid")), r["via"]) for r in rows if r["role"] == "user"], [(False, "app"), (True, "app")])

    def test_2_what_you_type_in_her_terminal_is_in_the_conversation(self):
        t0 = time.time()

        async def type_in():
            async with websockets.connect(f"ws://{self.core.base}/ws/console/secretary?token={self.core.token}") as ws:
                await ws.send(json.dumps({"type": "input", "data": "终端里直接打的"}))
                await asyncio.sleep(0.2)
                await ws.send(json.dumps({"type": "input", "data": "\r"}))
                await asyncio.sleep(0.5)
        asyncio.run(type_in())
        end = time.time() + 15
        while time.time() < end and not any(r["role"] == "assistant" for r in self.rows(t0)):
            time.sleep(0.2)
        self.idle()
        rows = self.rows(t0)
        self.assertEqual([(r["text"], r["via"]) for r in rows if r["role"] == "user"], [("终端里直接打的", "terminal")])
        self.assertEqual([r["text"] for r in rows if r["role"] == "assistant"], ["收到：终端里直接打的"])

    @unittest.skipUnless(sandbox.check()["ok"], "bubblewrap cannot run here")
    def test_4_a_reviewer_s_terminal_runs_in_the_sandbox_and_is_followed_like_any_other(self):
        """Opened when its message comes, under bubblewrap: the turn is followed to its end, the answer comes back, the
        folder is not written, and core knows the CLI by its own pid (what Claude Code registers), not the sandbox's."""
        t0 = time.time()
        self.core.call(f"/api/sessions/{TR1}/message", {"text": "run: touch proof-term.txt; echo rc=$?"})
        end = time.time() + 30
        while time.time() < end and not any(r["role"] == "assistant" and r["ts"] >= t0 for r in self.rows(t0, TR1)):
            time.sleep(0.2)
        rows = self.rows(t0, TR1)
        self.assertEqual([r["text"] for r in rows if r["role"] == "assistant"], ["收到：run: touch proof-term.txt; echo rc=$?"])
        self.assertIn("Read-only file system", "".join((r.get("detail") or {}).get("output") or "" for r in rows if r["role"] == "tool"))
        self.assertFalse((TLAB / "proof-term.txt").exists())
        state = self.core.settled(lambda s: s["sessions"][TR1]["state"] == "idle")
        self.assertEqual((state["sessions"][TR1]["state"], state["sessions"][TR1]["console"]["state"]), ("idle", "ready"))
        sid = self.session_id(TR1).encode()
        procs = {}
        for p in Path("/proc").iterdir():
            try:
                if p.name.isdigit() and sid in (p / "cmdline").read_bytes():
                    procs[int(p.name)] = (p / "comm").read_text().strip()
            except (FileNotFoundError, ProcessLookupError):
                continue  # an unrelated process exited after the directory listing
        self.assertEqual((len(procs), sorted(procs.values())[0]), (2, "bwrap"), procs)  # the sandbox, and the CLI in it
        cli = next(pid for pid, name in procs.items() if name != "bwrap")
        cards = [json.loads(f.read_text()) for f in (tests.TMP / "home" / ".claude/sessions").glob("*.json")]
        self.assertIn(self.session_id(TR1), [c["sessionId"] for c in cards if c["pid"] == cli])

    def test_3_stopping_a_turn_presses_esc_in_the_terminal_and_the_terminal_stays(self):
        t0 = time.time()
        self.say("跑个很长的 slow 8")
        self.at_work()
        asked = time.time()
        self.core.call("/api/sessions/secretary/cancel", {})
        state = self.idle(10)
        self.assertLess(time.time() - asked, 8)                      # not the 16 s the turn would have taken
        rows = self.rows(t0)
        self.assertEqual(rows[-1]["role"], "cancelled")
        self.assertFalse([r for r in rows if r["role"] == "assistant"])
        self.assertEqual(state["attention"], [])                      # a turn you stopped is not a failure waiting for you
        self.assertEqual(state["sessions"]["secretary"]["console"]["state"], "ready")
        t1 = time.time()
        self.say("接着来")                                             # and the next message goes through as usual
        end = time.time() + 15
        while time.time() < end and not any(r["role"] == "assistant" for r in self.rows(t1)):
            time.sleep(0.2)
        self.assertEqual([r["text"] for r in self.rows(t1) if r["role"] == "assistant"], ["收到：接着来"])


if __name__ == "__main__":
    unittest.main()
