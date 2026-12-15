"""Codex role collaboration. Use the same isolated core as the other end-to-end tests, no model calls."""
import asyncio
import json
import os
import subprocess
import time
import tomllib
import unittest
import urllib.error
from unittest.mock import patch

import tests
from core.agents import principal_mcp as bridge
from core.agents.base import TurnResult
from core.agents.codex import CodexAdapter, record_event, rollout_event
from core.bus import EventBus
from core.config import write_json
from core.history import _codex_rows
from core.live import LiveTurn
from core.labs import LabError, Labs, key_of
from core.sessions import SessionManager
from tests.test_core_e2e import Running, make_lab
from tests.test_found_outside import make_lab as unit_lab, WORKER


def launch_config(key, interactive=False, resume=False, read=False):
    cmd = CodexAdapter().build_cmd(dict(key=key, model="gpt-6.3-astra", effort="high",
                                        started=resume, session_id="demo", permission="read" if read else "write"),
                                   interactive=interactive)
    return cmd, tomllib.loads(next(arg for arg in cmd if arg.startswith("mcp_servers.")))["mcp_servers"]["principal_lab"]


class LabTools(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        bus = EventBus()
        self.s = SessionManager(bus, {})
        self.lid = f"codex{time.time_ns()}"
        self.pi, self.m = (key_of(self.lid, k) for k in ("pi", "m1"))
        self.labs, self.folder = unit_lab(self.s, bus, self.lid, [WORKER])
        self.labs.update_role(self.lid, "pi", provider="codex", model="gpt-6.3-astra", effort="high")
        self.board = self.folder / ".lab/tasks.json"

    def test_scoped_tools_without_changing_sandbox_or_global_config(self):
        for interactive in (False, True):
            for resume in (False, True):
                for read in (False, True):
                    cmd, config = launch_config(self.pi, interactive, resume, read)
                    self.assertIn('sandbox_mode="read-only"' if read else 'sandbox_mode="workspace-write"', cmd)
                    self.assertNotIn("danger-full-access", str(cmd))
                    self.assertEqual(config["args"][-2:], [self.pi, "reviewer" if read else "pi"])
                    self.assertEqual(config["args"][0], "-I")
        self.assertEqual(set(bridge.tools_for("reviewer")), {"lab_status"})
        self.assertNotIn("lab_assign", bridge.tools_for("worker"))
        self.assertIn("lab_assign", bridge.tools_for("secretary"))
        self.assertNotIn("lab_run", bridge.tools_for("pi"))

    def test_old_codex_pi_gets_new_brief_even_on_resume(self):
        self.s.specs[self.pi]["started"] = True
        self.s._save()
        s = SessionManager(EventBus(), {})
        labs = Labs(s, s.bus, {})
        self.assertTrue(s.specs[self.pi]["brief_pending"])
        brief = labs.brief_for(self.pi)
        self.assertIn("principal_lab", brief)
        self.assertIn("lab_assign", brief)
        self.assertNotIn("没有 `lab` 命令", brief)
        self.assertNotIn("lab report", brief)

    def test_codex_tool_visible_in_live_history_and_returned_actions(self):
        state = {"tools": {}}
        wrapper = dict(type="custom_tool_call", name="exec", call_id="call",
                       input="text(await tools.mcp__principal_lab__lab_assign({target:'m1'}))")
        rows = _codex_rows(json.dumps(dict(type="response_item", payload=wrapper)), state)
        item = dict(type="McpToolCall", id="exec-1", server="principal_lab", tool="lab_assign",
                    arguments={"target": "m1", "text": "check"}, status="completed",
                    result={"content": [{"type": "text", "text": "任务 #9"}], "isError": False})
        line = dict(type="event_msg", payload=dict(type="item_completed", item=item))
        rows.extend(_codex_rows(json.dumps(line), state))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["text"], "派发任务 · m1")
        event = rollout_event(line)
        turn = LiveTurn()
        turn.feed(dict(event, type="item.started"))
        turn.feed(event)
        self.assertEqual(turn.phase, "delegating")
        self.assertEqual(len(turn.steps), 1)
        self.assertFalse(turn.steps[0]["pending"])
        self.assertEqual(turn.steps[0]["detail"]["output"], "任务 #9")
        actions = {}
        record_event(event, [], actions)
        self.assertTrue(actions["exec-1"]["ok"])
        item["result"]["isError"] = True
        record_event(rollout_event(line), [], actions)
        self.assertFalse(actions["exec-1"]["ok"])

    async def test_ticket_wait_is_caller_bound_and_does_not_resubmit(self):
        future = asyncio.get_running_loop().create_future()
        with patch.object(self.s, "submit", return_value=future) as submit, patch("core.labs.MCP_WAIT", 0):
            ticket = (await self.labs.ask(self.pi, "m1", "核对", [], short=True))["ticket"]
            self.assertFalse(future.cancelled())
            with self.assertRaises(LabError):
                await self.labs.wait(ticket, self.m)
            future.set_result(TurnResult(True, "checked"))
            self.assertIn("checked", (await self.labs.wait(ticket, self.pi))["text"])
            self.assertEqual(submit.call_count, 1)
            with self.assertRaises(LabError):
                await self.labs.wait(ticket, self.pi)

    def test_manually_recorded_result_is_not_a_delivery(self):
        t = dict(id=1, owner="m1", title="probe", by=self.pi, by_label="PI", status="done",
                 accepted_by="PI", created=time.time()-5, finished=time.time(), result="claimed", unverified=False)
        write_json(self.board, [t])
        before = self.board.read_bytes()
        self.assertTrue(self.labs.tasks_view(self.lid)[0]["unverified"])
        self.assertIn("未核实岗位回执", self.labs.status(self.pi)["text"])
        self.assertEqual(self.board.read_bytes(), before)
        self.assertFalse(self.s.history(self.m))
        write_json(self.board, [dict(t, status="review")])
        with self.assertRaisesRegex(LabError, "回执"):
            self.labs.accept(self.pi, self.lid, 1)
        with self.assertRaisesRegex(LabError, "回执"):
            self.labs.reject(self.pi, self.lid, 1, "retry")

    def test_old_delivery_must_match_the_correct_member(self):
        now = time.time()
        t = dict(id=13, owner="m1", title="check", by=self.pi, by_label="PI", status="done",
                 created=now-10, finished=now, result="original")
        write_json(self.board, [t])
        self.s._append(self.m, dict(role="user", ts=now-9, label="任务 #13 · 来自 PI", via="lab"))
        self.s._append(self.m, dict(role="assistant", ts=now-.01, text="original"))
        self.assertNotIn("unverified", self.labs.tasks_view(self.lid)[0])
        for forged in [dict(t, id=1), dict(t, result="edited"), dict(t, owner="pi")]:
            write_json(self.board, [forged])
            self.assertTrue(self.labs.tasks_view(self.lid)[0]["unverified"])


class LabStdio(unittest.TestCase):
    """Real stdio helper, HTTP API, queues, member transcripts and task board. Only vendor replies are scripted."""

    @classmethod
    def setUpClass(cls):
        cls.data = tests.TMP / "codex-data"
        cls.data.mkdir()
        folder = tests.TMP / "labs" / "bridge"
        make_lab(folder, "bridge", [])
        cls.board = folder / ".lab/tasks.json"
        path = folder / ".lab/lab.json"
        lab = json.loads(path.read_text())
        for role in lab["roles"][:2]:
            role.update(provider="codex", model="gpt-6.3-astra")
        write_json(path, lab)
        write_json(cls.data / "labs.json", {"labs": [{"id": "bridge", "path": str(folder)}]})
        # Confine this fake to this core, leaving the no-Codex-installed tests untouched.
        fake = cls.data / "codex"
        fake.write_text("""#!/usr/bin/python3
import sys,json
if 'exec' in sys.argv:
    prompt = sys.stdin.read()
    text = 'resubmitted' if '退回' in prompt else 'delivery'
    print(json.dumps(dict(type='item.completed',item=dict(id='a',type='agent_message',text=text))))
    print(json.dumps(dict(type='turn.completed')))
""")
        fake.chmod(0o755)
        with patch.dict(os.environ, PATH=f"{cls.data}:{os.environ['PATH']}"):
            cls.core = Running(cls.data)
        cls.addClassCleanup(cls.core.stop)
        with patch("core.agents.codex.CORE_INFO", cls.data / "core.json"):
            _, cfg = launch_config("lab:bridge:pi")
        cls.launch = [cfg["command"], *cfg["args"]]

    def call(self, name, error=False, **args):
        messages = [
            {"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": name, "arguments": args}},
        ]
        out = subprocess.run(self.launch, input="".join(json.dumps(x)+"\n" for x in messages),
                             capture_output=True, text=True, timeout=35, check=True)
        self.assertNotIn(self.core.token, out.stdout + out.stderr)
        init, schema, result = [json.loads(line)["result"] for line in out.stdout.splitlines()]
        self.assertEqual(init["protocolVersion"], "2025-06-18")
        self.assertEqual(len(schema["tools"]), 8)
        self.assertEqual(result["isError"], error, str(result)[:320])
        return result["content"][0]["text"]

    def review(self, rejected=0):
        for _ in range(120):
            t = self.core.call("/api/labs/bridge/tasks")[0]
            if t["status"] == "review" and t.get("rejected", 0) == rejected:
                self.assertNotIn("unverified", t)
                return t
            time.sleep(.05)
        self.fail(str(t))

    def test_codex_pi_and_worker_with_independent_claude_review(self):
        self.assertIn("m1", self.call("lab_status"))
        self.call("lab_ask", target="r1", text="核对标准")
        self.assertIn("#1", self.call("lab_assign", target="m1", text="执行评测", check="核对日志"))
        self.assertEqual(self.review()["result"], "delivery")
        self.call("lab_reject", target="1", text="补全记录")
        self.assertEqual(self.review(1)["result"], "resubmitted")
        self.call("lab_ask", target="r1", text="独立复查")
        self.call("lab_accept", target="1", text="复查通过")
        result = self.core.call("/api/labs/bridge/tasks")[0]
        self.assertEqual((result["status"], result["accepted_by"]), ("done", "PI"))
        self.assertNotIn("unverified", result)
        events = self.core.call("/api/labs/bridge/transcript")
        self.assertEqual([e["kind"] for e in events], ["ask","reply","assign","task_done","reject",
                                                        "task_done","ask","reply","accept"])
        for key in ("m1","r1"):
            rows = self.core.call(f"/api/sessions/lab:bridge:{key}/history")["rows"]
            self.assertEqual(sum(r["role"] == "assistant" for r in rows), 2)
        # Direct edits to content or verdict must not inherit a real task's receipt.
        original = json.loads(self.board.read_text())
        for key in ("result", "accepted_by", "criteria", "owner", "verdict"):
            write_json(self.board, [dict(original[0], **{key: "changed"})])
            self.assertTrue(self.core.call("/api/labs/bridge/tasks")[0]["unverified"])
        write_json(self.board, original)

    def test_tool_boundary(self):
        for name, args in [("lab_run", {"text":"never"}), ("lab_assign", {"target":"m1","text":"x","caller":"secretary"}),
                           ("lab_assign", {"target":"other/m1","text":"x"}), ("lab_ask", {"target":"pi","text":"x"}),
                           ("lab_assign", {"target":"m1","text":"  "}), ("lab_assign", {"target":"missing","text":"x"})]:
            self.call(name, error=True, **args)
        with self.assertRaises(urllib.error.HTTPError) as err:
            self.core.call("/api/codex/lab", {"caller":"lab:bridge:m1","tool":"lab_assign",
                                              "arguments":{"target":"r1","text":"restricted"}})
        self.assertEqual(err.exception.code, 400)
