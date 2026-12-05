"""What is kept on disk and read back: pages of a conversation, what waits for you, tasks a restart cut off."""
import json
import subprocess
import time
import unittest

import tests  # noqa: F401  (isolates data, HOME and CLIs before core is imported)
from core import history, sandbox
from core.agents.base import TurnResult
from core.attention import Attention
from core.bus import EventBus
from core.config import DATA, backup_state, write_json
from core.labs import Labs, key_of
from core.sessions import TRANSCRIPTS, SessionManager, _safe


def make_lab(sessions, bus, lab_id="demo", tasks=()):
    folder = tests.TMP / "labs" / lab_id
    (folder / ".lab").mkdir(parents=True, exist_ok=True)
    lab = {"id": lab_id, "name": "演示", "created": time.time(), "roles": [
        {"id": "pi", "title": "PI", "kind": "pi", "duty": "", "provider": "claude", "model": "claude-opus-5-5", "effort": "max"},
        {"id": "m1", "title": "执行", "kind": "worker", "duty": "", "provider": "claude", "model": "claude-sonnet-5-5", "effort": "high"}]}
    write_json(folder / ".lab/lab.json", lab)
    write_json(folder / ".lab/tasks.json", list(tasks))
    write_json(DATA / "labs.json", {"labs": [{"id": lab_id, "path": str(folder)}]})
    return Labs(sessions, bus, {"labs_root": str(tests.TMP / "labs")})


@unittest.skipUnless(sandbox.check()["ok"], "bubblewrap cannot run here")
class ReadOnlyRoles(unittest.TestCase):
    """A read-only role's CLI is started where its lab folder cannot be written (core/sandbox.py)."""

    def setUp(self):
        self.lab = tests.TMP / "labs" / f"ro-{time.time_ns()}"
        self.lab.mkdir(parents=True)
        self.spec = {"permission": "read", "provider": "claude", "cwd": str(self.lab)}

    def test_the_folder_is_closed_and_the_rest_is_as_it_was(self):
        out = tests.TMP / f"out-{time.time_ns()}"
        cmd = sandbox.wrap(["/bin/sh", "-c", f"pwd; touch inside; echo rc=$?; touch {out}; echo rc=$?; echo to-null > /dev/null && echo dev"], self.spec)
        r = subprocess.run(cmd, cwd=self.lab, capture_output=True, text=True, timeout=20)
        self.assertEqual(r.stdout.split(), [str(self.lab), "rc=1", "rc=0", "dev"], r.stderr)
        self.assertIn("Read-only file system", r.stderr)
        self.assertEqual((list(self.lab.iterdir()), out.exists()), ([], True))

    def test_only_read_only_roles_of_the_clis_without_a_sandbox_of_their_own(self):
        cmd = ["claude", "-p"]
        self.assertEqual(sandbox.wrap(cmd, {**self.spec, "permission": "write"}), cmd)   # a worker writes its folder
        self.assertEqual(sandbox.wrap(cmd, {**self.spec, "provider": "codex"}), cmd)     # Codex brings its own
        self.assertEqual(sandbox.wrap(cmd, {**self.spec, "cwd": str(tests.TMP)}), cmd)   # the folder holds your home
        for provider in ("claude", "deepseek", "agy", "kimi"):
            self.assertEqual(sandbox.wrap(cmd, {**self.spec, "provider": provider})[-3:], ["--", *cmd])

    def test_core_follows_the_cli_itself_not_the_sandbox_around_it(self):
        proc = subprocess.Popen(sandbox.wrap(["sleep", "20"], self.spec), cwd=self.lab)
        try:
            end = time.time() + 5
            while sandbox.cli_pid(proc.pid) == proc.pid and time.time() < end:
                time.sleep(0.02)
            inner = sandbox.cli_pid(proc.pid)
            self.assertNotEqual(inner, proc.pid)
            for _ in range(100):   # bubblewrap's child becomes the command a moment after it is forked
                if (tests.Path(f"/proc/{inner}/comm").read_text().strip()) == "sleep":
                    break
                time.sleep(0.02)
            self.assertEqual(tests.Path(f"/proc/{inner}/comm").read_text().strip(), "sleep")
        finally:
            proc.kill()
            proc.wait()
        plain = subprocess.Popen(["sleep", "5"])
        try:
            self.assertEqual(sandbox.cli_pid(plain.pid), plain.pid)
        finally:
            plain.kill()
            plain.wait()


class TypedMidTurn(unittest.TestCase):
    """Claude Code writes a message typed into a running turn as an attachment, not as a user line."""

    def line(self, prompt, **more):
        return json.dumps({"type": "attachment", "timestamp": "2026-12-05T06:45:00.000Z", "isSidechain": False,
                           "attachment": {"type": "queued_command", "prompt": prompt, "commandMode": "prompt",
                                          "origin": {"kind": "human"}, **more}})

    def test_it_is_a_row_of_the_conversation_marked_as_typed_into_the_turn(self):
        rows = history._claude_rows(self.line("[APP · 12-05 14:45]\n顺便看看磁盘"), {"tools": {}})
        self.assertEqual([(r["role"], r["text"], r["via"], r["mid"]) for r in rows], [("user", "顺便看看磁盘", "app", True)])
        self.assertGreater(rows[0]["ts"], 0)
        rows = history._claude_rows(self.line("终端里打的一句"), {"tools": {}})
        self.assertEqual([(r["text"], r["via"], r["mid"]) for r in rows], [("终端里打的一句", "terminal", True)])

    def test_what_is_not_yours_is_not_shown(self):
        for more in ({"commandMode": "task-notification", "origin": {"kind": "task-notification"}}, {"origin": {"kind": "peer"}}):
            self.assertEqual(history._claude_rows(self.line("<task-notification>done</task-notification>", **more), {"tools": {}}), [])
        self.assertEqual(history._claude_rows(json.dumps({"type": "attachment", "attachment": {"type": "todo_reminder"}}), {"tools": {}}), [])


class Pages(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.sessions = SessionManager(EventBus(), {})
        self.key = f"kimi-{time.time_ns()}"   # a CLI whose own history is not read here: only Principal's rows
        self.sessions.ensure(self.key, provider="none", cwd=str(tests.TMP))
        sid = self.sessions.specs[self.key]["session_id"]
        for n in range(50):                    # every message is three rows with one timestamp, as in a real turn
            for role in ("thinking", "tool", "assistant"):
                self.sessions._append(self.key, {"role": role, "text": f"{role} {n}", "ts": 1000.0 + n, "session_id": sid})

    async def test_pages_join_without_gaps_or_repeats(self):
        got, before = [], None
        while True:
            page = self.sessions.page(self.key, limit=20, before=before)
            self.assertEqual(len({r["ts"] for r in page["rows"][:3]}), 1, "a page starts at a whole message")
            got = page["rows"] + got
            if not page["more"]:
                break
            before = page["rows"][0]["ts"]
        self.assertEqual([r["text"] for r in got], [f"{role} {n}" for n in range(50) for role in ("thinking", "tool", "assistant")])

    async def test_catching_up_from_a_time(self):
        page = self.sessions.page(self.key, after=1048.0)
        self.assertEqual(len(page["rows"]), 6)
        self.assertTrue(page["more"])

    async def test_only_new_lines_are_read(self):
        self.sessions.page(self.key)
        path = str(TRANSCRIPTS / f"{_safe(self.key)}.jsonl")
        size = self.sessions._own[path]["size"]
        self.sessions._append(self.key, {"role": "error", "text": "x", "ts": 2000.0, "session_id": self.sessions.specs[self.key]["session_id"]})
        with open(path, "a") as f:
            f.write('{"role": "assistant", "text": "half a li')   # a line still being written
        rows = self.sessions.page(self.key, limit=1)["rows"]
        self.assertEqual(rows[-1]["text"], "x")
        self.assertGreater(self.sessions._own[path]["size"], size)


class Waiting(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.bus = EventBus()
        self.sessions = SessionManager(self.bus, {})
        self.sessions.ensure("secretary", provider="none", cwd=str(tests.TMP))
        self.labs = make_lab(self.sessions, self.bus, f"lab{time.time_ns()}", tasks=[
            {"id": 7, "title": "训练基线", "detail": "训练基线", "owner": "m1", "by": "", "by_label": "PI", "status": "doing",
             "created": time.time(), "result": None}])
        self.lab = next(iter(self.labs.labs))
        (DATA / "attention.json").unlink(missing_ok=True)
        self.attention = Attention(self.bus, self.sessions, self.labs)
        self.sessions.attention = self.labs.attention = self.attention

    async def test_a_question_is_answered_to_whoever_asked(self):
        pi = key_of(self.lab, "pi")
        self.labs.report(pi, "手续费按万 2.5 还是万 3？", ["万 2.5", "万 3"])
        item = self.attention.listing()[0]
        self.assertEqual((item["kind"], item["key"], item["options"]), ("question", pi, ["万 2.5", "万 3"]))
        self.assertEqual(json.loads((DATA / "attention.json").read_text())[0]["id"], item["id"])  # survives a restart
        self.attention.answer(item["id"], "万 2.5")
        self.assertEqual(self.attention.listing(), [])
        self.assertIn("万 2.5", self.sessions.queues[pi][0].text)
        self.assertIn("万 2.5", self.sessions.specs["secretary"]["notes"][-1])  # the secretary reads it at her next turn

    async def test_the_secretary_passing_it_on_closes_the_question(self):
        pi = key_of(self.lab, "pi")
        self.labs.report(pi, "要不要换方向？")
        self.labs.tell("secretary", f"{self.lab}/pi", "用户说不换")
        self.assertEqual(self.attention.listing(), [])

    async def test_a_failed_turn_waits_until_one_works(self):
        m1 = key_of(self.lab, "m1")
        self.attention.turn_ended(m1, TurnResult(False, "", error="API Error: 529 overloaded"))
        self.attention.turn_ended(m1, TurnResult(False, "", error="again"))
        failed = [i for i in self.attention.listing() if i["kind"] == "failed"]
        self.assertEqual([i["text"] for i in failed], ["again"])            # one per role, the latest
        self.attention.turn_ended(m1, TurnResult(False, "", error="stop", extra={"cancelled": True}))
        self.assertEqual(len(self.attention.listing()), 1)                  # stopping it yourself is not a failure
        self.attention.turn_ended(m1, TurnResult(True, "ok"))
        self.assertEqual(self.attention.listing(), [])

    async def test_a_task_cut_off_by_a_restart_is_closed_and_can_go_out_again(self):
        m1 = key_of(self.lab, "m1")
        self.labs.reconcile({m1: {"since": time.time() - 60, "tasks": [7], "asked": False}})
        task = self.labs.tasks(self.lab)[0]
        self.assertEqual(task["status"], "failed")
        item = self.attention.listing()[0]
        self.assertEqual((item["kind"], item["task"], item["key"]), ("failed", 7, m1))
        self.labs.reconcile({})
        self.assertEqual(len(self.attention.listing()), 1)                  # a second start finds nothing more to close
        self.attention.dismiss(item["id"])
        self.labs.resend(self.lab, 7)
        self.assertEqual(self.labs.tasks(self.lab)[0]["status"], "doing")
        self.assertIn("训练基线", self.sessions.queues[m1][0].text)
        self.assertEqual(self.sessions._owed[m1]["tasks"], [7])             # and it is owed again, as a task

    async def test_an_old_task_nobody_was_doing_is_left_alone(self):
        """Tasks marked as being done for weeks are not this restart's doing: closing them all (and telling every PI)
        would be noise, and worse, PIs acting on it."""
        self.labs.reconcile({})
        self.assertEqual(self.labs.tasks(self.lab)[0]["status"], "doing")
        self.assertEqual(self.attention.listing(), [])
        pi = key_of(self.lab, "pi")                                          # the PI was cut off; the task is m1's
        self.labs.reconcile({pi: {"since": time.time(), "tasks": [], "asked": False}})
        self.assertEqual(self.labs.tasks(self.lab)[0]["status"], "doing")
        self.assertEqual([(i["key"], i.get("task")) for i in self.attention.listing()], [(pi, None)])

    async def test_a_cut_off_turn_without_a_task_waits_once_and_an_ask_alone_does_not(self):
        pi, m1 = key_of(self.lab, "pi"), key_of(self.lab, "m1")
        cut = {"secretary": {"since": time.time(), "tasks": [], "asked": False},
               m1: {"since": time.time(), "tasks": [], "asked": True}}      # m1 was only answering the PI's `lab ask`
        self.labs.reconcile(cut)
        self.labs.reconcile(cut)
        self.assertEqual([(i["key"], i["kind"]) for i in self.attention.listing()], [("secretary", "failed")])
        self.assertIn("被打断", self.attention.listing()[0]["text"])

    async def test_what_is_owed_is_on_disk_while_it_is_owed(self):
        from core.sessions import OWED_PATH
        m1 = key_of(self.lab, "m1")
        self.sessions.submit(m1, "跑一下", via="lab", label="任务 #7", task=7)
        self.assertEqual(json.loads(OWED_PATH.read_text())[m1]["tasks"], [7])
        for t in self.sessions.workers.values():   # (no CLI is run in this test)
            t.cancel()
        self.sessions.queues[m1].clear()
        self.sessions._owe()
        self.assertEqual(json.loads(OWED_PATH.read_text()), {})
        self.sessions.submit(m1, "再跑", via="lab", task=7)
        await self.sessions.shutdown()             # quitting does not wipe the record: that is when it is needed
        self.sessions.queues[m1].clear()
        self.sessions._owe()
        self.assertEqual(list(json.loads(OWED_PATH.read_text())), [m1])


class SessionFiles(unittest.TestCase):
    """Claude Code's own session files are your conversations: Principal resumes them, and deletes none."""

    def setUp(self):
        from core.agents.claude import ClaudeAdapter, session_file
        self.cwd = str(tests.TMP / f"proj-{time.time_ns()}")
        self.adapter, self.sid = ClaudeAdapter(), "11111111-2222-3333-4444-555555555555"
        self.path = session_file(self.cwd, self.sid)
        self.path.parent.mkdir(parents=True)
        self.spec = {"session_id": self.sid, "cwd": self.cwd, "model": "m", "effort": "high", "permission": "write"}

    def test_a_conversation_is_resumed_however_its_json_is_spaced(self):
        from core.agents.claude import has_conversation
        for line in ('{"type":"user","message":{"role":"user","content":"你好"}}',
                     '{"type": "user", "message": {"role": "user", "content": "你好"}}',
                     '{"sessionId": "x", "type" : "assistant", "message": {}}'):
            self.path.write_text('{"type":"summary","summary":"标题"}\n' + line + "\n")
            self.assertTrue(has_conversation(self.path), line)
            cmd = self.adapter.build_cmd(self.spec)
            self.assertIn("--resume", cmd)
            self.assertNotIn("--session-id", cmd)
            self.assertIn("你好" if "你好" in line else "assistant", self.path.read_text())   # and the file is as it was

    def test_a_file_with_a_title_only_is_set_aside_not_deleted(self):
        stub = '{"type":"summary","summary":"只有标题"}\n'
        self.path.write_text(stub)
        cmd = self.adapter.build_cmd(self.spec)
        self.assertEqual(cmd[cmd.index("--session-id") + 1], self.sid)
        self.assertFalse(self.path.exists())                       # the id is free again for Claude Code
        kept = list(self.path.parent.glob("*.stub"))
        self.assertEqual([k.read_text() for k in kept], [stub])    # ... and what was in the file still exists
        self.assertEqual(self.adapter.list_sessions(self.cwd), [])  # it is not offered as a session to carry on


class Outside(unittest.IsolatedAsyncioTestCase):
    """Whether someone is at work in a session outside Principal (you, in a terminal of your own) is read from its file."""

    async def test_a_terminal_that_just_closed_is_not_someone_at_work_in_the_file(self):
        from core.agents.claude import session_file
        sessions, key = SessionManager(EventBus(), {}), "lab:x:m1"
        cwd = str(tests.TMP / f"proj-{time.time_ns()}")
        sessions.ensure(key, provider="claude", cwd=cwd)
        spec = sessions.specs[key]
        path = session_file(cwd, spec["session_id"])
        path.parent.mkdir(parents=True)
        step = '{"type":"assistant","message":{"role":"assistant","content":[{"type":"tool_use","id":"t","name":"Bash","input":{}}],"stop_reason":"tool_use"}}\n'
        # its last turn was stopped: going by its lines alone, the file ends in the middle of a turn
        path.write_text('{"type":"user","message":{"role":"user","content":"跑一下"}}\n' + step)

        class Terminals:   # the role's own terminal, opened when needed: up, then closed for want of work
            up, live = True, {}
            def running(self, key):
                return self.up
        sessions.consoles = Terminals()
        await sessions._check_external(key, spec)
        sessions.consoles.up = False
        await sessions._check_external(key, spec)
        self.assertNotEqual(sessions.state.get(key), "external")   # nothing was written: nobody is at work in it
        with open(path, "a") as f:                                  # ... and a line somebody else writes still counts
            f.write(step)
        await sessions._check_external(key, spec)
        self.assertEqual(sessions.state.get(key), "external")


class Connecting(unittest.IsolatedAsyncioTestCase):
    """An APP that connects in the middle of a turn draws it once: what it is given and what it is sent after agree."""

    async def test_what_was_about_to_be_sent_is_not_given_twice(self):
        from core.live import LiveTurn
        bus = EventBus()
        sessions, key = SessionManager(bus, {}), "secretary"
        sessions.lives[key] = LiveTurn("t1", time.time())
        q = bus.subscribe(private=False)
        ev = lambda e: sessions.emit(key, {"type": "stream_event", "event": e}, "t1")
        ev({"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}})
        ev({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "两处都"}})
        # core holds these back for a moment (several in one event): the APP asks for the state right then
        given, seq = sessions.live()[key], bus.seq
        self.assertEqual(given["steps"][-1]["text"], "两处都")
        later = []
        while not q.empty():
            e = q.get_nowait()
            if e["type"] == "turn" and e["seq"] > seq:
                later.append(e)
        self.assertEqual(later, [])      # nothing of it is still on its way
        self.assertFalse(sessions._ops)
        ev({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "改了"}})
        sessions._send_ops(key)
        ops = [op for e in iter(lambda: q.get_nowait() if not q.empty() else None, None) for op in e.get("ops", [])]
        self.assertEqual([op["text"] for op in ops if op["op"] == "add"], ["改了"])


class CodexSteps(unittest.TestCase):
    """Codex's `exec` is a script that calls its tools: a step is named after what the script does."""

    def test_a_step_is_named_after_what_its_script_does(self):
        tool = history._codex_tool
        self.assertEqual(tool("shell", json.dumps({"command": ["bash", "-lc", "ls -la"]})), ("运行：ls -la", "ls -la"))
        self.assertEqual(tool("exec", 'const r = await tools.exec_command({ cmd: "pytest -q\\ntail log", yield_time_ms: 1000 });')[0],
                         "运行：pytest -q\ntail log")
        self.assertEqual(tool("exec", "await tools.exec_command({cmd: `git status`})")[0], "运行：git status")
        patch = "await tools.apply_patch(`*** Begin Patch\n*** Update File: core/a.py\n@@\n-x\n+y\n*** Add File: docs/b.md\n+z\n*** End Patch`)"
        self.assertEqual(tool("exec", patch)[0], "修改：a.py 等 2 个文件")
        self.assertEqual(tool("exec", "const c = parts.join(' '); await tools.exec_command({cmd: c})")[0], "运行：（命令由脚本拼出）")
        self.assertEqual(tool("exec", "await tools.mcp__files__read({path: 'a'})")[0], "使用 files · read")
        self.assertEqual(tool("exec", "text('done')")[0], "运行脚本")
        self.assertEqual(tool("update_plan", "{}")[0], "使用 update_plan")


class Backups(unittest.TestCase):
    def test_a_copy_at_every_start_that_changed_something(self):
        write_json(DATA / "resources.json", {"resources": [], "n": time.time_ns()})
        root = DATA / "backups" / "auto"
        before = len(list(root.iterdir())) if root.is_dir() else 0
        backup_state()
        backup_state()   # nothing changed: no second copy
        copies = sorted(root.iterdir())
        self.assertEqual(len(copies), before + 1)
        self.assertEqual(json.loads((copies[-1] / "resources.json").read_text()), json.loads((DATA / "resources.json").read_text()))


class Records(unittest.IsolatedAsyncioTestCase):
    """What a turn changed (core/checkpoints.py): large result files are left out, and packing loses nothing."""

    async def test_big_results_are_left_out_and_packing_keeps_the_records(self):
        from core.checkpoints import ROOT, Checkpoints
        bus = EventBus()
        sessions = SessionManager(bus, {})
        labs = make_lab(sessions, bus, f"rec{time.time_ns()}")
        lab = next(iter(labs.labs.values()))
        folder = tests.TMP / "labs" / lab["id"]
        (folder / "train.py").write_text("print(1)\n")
        cp = Checkpoints(labs)
        token = await cp.begin(key_of(lab["id"], "pi"))
        (folder / "train.py").write_text("print(2)\n")
        (folder / "results.json").write_text("[" + "0," * 400_000 + "0]")   # 800 KB written by a program
        (folder / "config.json").write_text('{"lr": 0.001}')
        changes = await cp.end(token)
        self.assertEqual([f["path"] for f in changes["files"]], ["config.json", "train.py"])
        repo = ROOT / f"{lab['id']}.git"
        before, after = cp._tidy(repo, force=True)
        self.assertFalse([d for d in (repo / "objects").iterdir() if len(d.name) == 2 and any(d.iterdir())], "no loose objects left")
        self.assertIsNone(cp._tidy(repo))                                    # not due again for a week
        undone = await cp.undo(lab["id"], changes["before"], changes["after"], ["train.py"])
        self.assertEqual(undone["undone"], ["train.py"])
        self.assertEqual((folder / "train.py").read_text(), "print(1)\n")


if __name__ == "__main__":
    unittest.main()
