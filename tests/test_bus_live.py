"""The numbered event bus and the one format every CLI's turn is folded into (core/bus.py, core/live.py).

    .venv/bin/python -m unittest discover -s tests -v
"""
import asyncio
import unittest

from core.bus import EventBus
from core.live import LiveTurn, command_phase


def replay(ops, steps=None):
    """What the APP ends up showing after applying the operations core sends (as store.ts does)."""
    steps = list(steps or [])
    for op in ops:
        i = op["i"]
        if op["op"] == "put":
            steps[i:i + 1] = [dict(op["step"])]
        elif op["op"] == "add":
            steps[i]["text"] += op["text"]
        elif op["op"] == "arg":
            steps[i]["detail"]["input"] += op["text"]
    return steps


class Bus(unittest.IsolatedAsyncioTestCase):
    async def test_events_are_numbered_and_replayed(self):
        bus = EventBus()
        q = bus.subscribe(private=False)
        for n in range(5):
            bus.publish("x", n=n)
        self.assertEqual([q.get_nowait()["seq"] for _ in range(5)], [1, 2, 3, 4, 5])
        self.assertEqual([e["n"] for e in bus.since(3)], [3, 4])
        self.assertEqual(bus.since(5), [])

    async def test_too_far_behind_means_start_over(self):
        bus = EventBus()
        for n in range(bus.recent.maxlen + 10):
            bus.publish("x", n=n)
        self.assertIsNone(bus.since(3))
        self.assertEqual(len(bus.since(bus.seq - 2)), 2)

    async def test_raw_cli_events_stay_inside_core(self):
        bus = EventBus()
        app, relay = bus.subscribe(private=False), bus.subscribe()
        bus.publish("agent_event", key="k", event={})
        bus.publish("turn", key="k")
        self.assertEqual(app.qsize(), 1)
        self.assertEqual(relay.qsize(), 2)
        self.assertEqual(bus.seq, 1)  # the raw one has no number: the APP must not see a gap


class Live(unittest.TestCase):
    def test_claude_stream_then_exact_blocks(self):
        t, ops = LiveTurn("t1"), []
        feed = lambda ev: ops.extend(t.feed(ev))
        feed({"type": "system", "subtype": "init"})
        self.assertEqual(t.phase, "thinking")
        feed({"type": "stream_event", "event": {"type": "message_start"}})
        feed({"type": "stream_event", "event": {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}})
        for part in ("你", "好"):
            feed({"type": "stream_event", "event": {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": part}}})
        self.assertEqual(replay(ops)[0]["text"], "你好")           # streamed words are sent once, not twice
        feed({"type": "assistant", "message": {"content": [{"type": "text", "text": "你好"}]}})
        self.assertEqual(len(t.steps), 1)                          # the finished block is the same step
        feed({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "a", "name": "Bash",
                                                            "input": {"command": "ls", "description": "看目录"}}]}})
        self.assertEqual((t.steps[1]["role"], t.steps[1]["pending"], t.steps[1]["text"]), ("tool", True, "运行：看目录"))
        self.assertEqual(t.phase, "searching")
        feed({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "a", "content": "a.py", "is_error": False}]}})
        self.assertEqual(t.steps[1]["detail"], {"input": "ls", "output": "a.py", "ok": True})
        self.assertFalse(t.steps[1]["pending"])
        self.assertEqual(replay(ops), t.steps)                     # the APP's copy is core's copy

    def test_codex_items(self):
        t = LiveTurn()
        t.feed({"type": "turn.started"})
        t.feed({"type": "item.started", "item": {"id": "c1", "type": "command_execution", "command": "lab assign m1 x"}})
        self.assertEqual(t.phase, "delegating")
        t.feed({"type": "item.completed", "item": {"id": "c1", "type": "command_execution", "command": "lab assign m1 x",
                                                   "aggregated_output": "ok", "exit_code": 0}})
        t.feed({"type": "item.completed", "item": {"id": "m", "type": "agent_message", "text": "done"}})
        self.assertEqual([(s["role"], s.get("pending")) for s in t.steps], [("tool", False), ("assistant", None)])
        self.assertEqual(t.steps[0]["detail"]["ok"], True)

    def test_kimi_and_agy(self):
        t = LiveTurn()
        t.feed({"role": "assistant", "content": [{"type": "think", "think": "想"}, {"type": "text", "text": "先看"}],
                "tool_calls": [{"id": "k1", "function": {"name": "Shell", "arguments": '{"command": "pytest"}'}}]})
        t.feed({"role": "tool", "tool_call_id": "k1", "content": "<system>ERROR</system>\nboom"})
        self.assertEqual([s["role"] for s in t.steps], ["thinking", "assistant", "tool"])
        self.assertEqual((t.steps[2]["detail"]["ok"], t.steps[2]["detail"]["output"]), (False, "boom"))
        g = LiveTurn()
        g.feed({"event": "step_update", "step_update": {"step_index": 1, "step_type": "agent_response", "text_delta": "A"}})
        g.feed({"event": "step_update", "step_update": {"step_index": 1, "step_type": "agent_response", "text_delta": "B"}})
        g.feed({"event": "step_update", "step_update": {"step_index": 2, "step_type": "tool", "state": "DONE",
                                                         "tool_info": {"parameters": {"CommandLine": "ls"}, "output": "x"}}})
        self.assertEqual([(s["role"], s["text"]) for s in g.steps], [("assistant", "AB"), ("tool", "运行：ls")])

    def test_terminal_tools_keep_the_phase(self):
        """A terminal reports each tool as it starts; its session file repeats the steps later and must not drag
        the phase back."""
        t = LiveTurn()
        t.feed({"type": "principal_tool", "name": "Bash", "input": {"command": "lab ask pi 进度"}, "id": "x"})
        self.assertEqual((t.phase, t.activity), ("delegating", "运行：lab ask pi 进度"))
        t.feed({"type": "assistant", "message": {"content": [{"type": "thinking", "thinking": "嗯"}]}})
        self.assertEqual(t.phase, "delegating")

    def test_a_turn_you_typed_in_the_terminal_has_only_its_line(self):
        t = LiveTurn(external=True)
        self.assertEqual(t.feed({"type": "assistant", "message": {"content": [{"type": "text", "text": "hi"}]}}), [])
        t.feed({"type": "principal_tool", "name": "Read", "input": {"file_path": "/a/b.py"}})
        self.assertEqual((t.steps, t.activity), ([], "读取：b.py"))

    def test_command_phase(self):
        self.assertEqual(command_phase("cd x && git status"), "searching")
        self.assertEqual(command_phase("lab report 完成"), "delegating")
        self.assertEqual(command_phase("python train.py"), "working")


if __name__ == "__main__":
    unittest.main()
