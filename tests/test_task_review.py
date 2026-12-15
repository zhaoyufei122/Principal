"""Board maintenance uses local state and explicit confirmations, never an agent turn for the inspection."""
import asyncio
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import tests  # noqa: F401
from core.agents.base import TurnResult
from core.bus import EventBus
from core.config import write_json
from core.labs import LabError, Labs, key_of
from core.sessions import SessionManager
from core.task_review import DAY, inspect_board, quota_block
from tests.test_found_outside import ANALYST, WORKER, make_lab


class TaskReview(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bus = EventBus()
        self.s = SessionManager(self.bus, {})
        self.lid = f"triage{time.time_ns()}"
        self.pi, self.m1, self.m2 = (key_of(self.lid, k) for k in ("pi", "m1", "analyst"))
        self.old = dict(id=12, title="检查实验", detail="检查实验和对照组", criteria="报告独立结果", owner="m1",
                        by=self.pi, by_label="实验室 · PI", created=time.time() - 9 * DAY, status="doing", result=None)
        self.labs, folder = make_lab(self.s, self.bus, self.lid, [WORKER, ANALYST], [self.old])
        self.board = folder / ".lab/tasks.json"
        self.lab = self.labs.get(self.lid)
        self.send = self.s.submit
        self.s.submit = Mock(side_effect=lambda *a, **kw: asyncio.get_running_loop().create_future())

    def view(self):
        return self.labs.tasks_view(self.lid)[0]

    def manage(self, action, **kw):
        return self.labs.manage(self.lid, 12, action, self.view()["revision"], **kw)

    def test_inspection_is_read_only_and_does_not_close_remote_work(self):
        other = {**self.old, "id": 13, "owner": "analyst", "detail": "参考 #12 的设计", "status": "done"}
        write_json(self.board, [self.old, other])
        self.assertNotIn("possible_successor", self.view())
        other.update(status="review", finished=time.time() - 3 * DAY, detail="这原是派给 m1 的 #12，m1 卡住了，改由你做")
        write_json(self.board, [self.old, other])
        before = self.board.read_bytes()
        old, new = self.labs.tasks_view(self.lid)
        self.assertEqual(old["stale_since"], self.old["created"])
        self.assertEqual(old["possible_successor"], 13)
        self.assertTrue(new["review_due"])
        self.assertIn("可能已有 #13 接手", self.labs.status("secretary")["text"])
        self.assertEqual(before, self.board.read_bytes())
        self.s.submit.assert_not_called()
        self.labs.manage(self.lid, 13, "remind", new["revision"])
        self.assertIn("#13", self.s.specs[self.pi]["notes"][-1])
        with self.assertRaises(LabError):
            self.labs.manage(self.lid, 13, "remind", new["revision"])
        self.s.submit.assert_not_called()

    def test_receipts_need_same_owner_time_and_substantial_matching_text(self):
        base = {**self.old, "finished": time.time(), "result": "相同回复" * 15, "status": "done"}
        tasks = [base, {**base, "id": 13, "finished": base["finished"] + .02},
                 {**base, "id": 14, "owner": "analyst"}, {**base, "id": 15, "finished": base["finished"] + 30}]
        inspect_board(tasks, time.time())
        self.assertEqual([t.get("similar_receipt") for t in tasks], [13, 12, None, None])

    def test_check_receipts_never_changes_results_or_acceptance(self):
        old = {**self.old, "status": "done", "result": "RESULT: ok", "finished": time.time()}
        peer = {**old, "id": 15, "status": "review", "finished": old["finished"] + .016}
        write_json(self.board, [old, peer])
        self.assertEqual(self.view()["similar_receipt"], 15)
        with self.assertRaises(LabError):
            self.manage("check", target="99")
        self.manage("check", target="15", text="已查阅记录")
        original, second = self.labs.tasks_view(self.lid)
        self.assertEqual((original["status"], second["status"]), ("done", "review"))
        for t in (original, second):
            self.assertEqual(t["receipt_note"], "已查阅记录")
            self.assertEqual(t["result"], old["result"])
            self.assertNotIn("similar_receipt", t)
        self.s.submit.assert_not_called()

    def test_followup_goes_to_pi_without_reassigning_executor(self):
        write_json(self.board, [{**self.old, "by": self.m2, "by_label": "分析"}])
        with self.assertRaises(LabError):
            self.labs.remove_role(self.lid, "analyst")
        self.manage("handover")
        self.labs.remove_role(self.lid, "analyst")
        t = self.view()
        self.assertEqual((t["by"], t["original_by"], t["owner"], t["status"]), (self.pi, self.m2, "m1", "doing"))
        self.s.submit.assert_not_called()

    def test_unreadable_board_cannot_release_a_member_or_be_overwritten_by_assign(self):
        self.board.write_text("{")
        with self.assertRaises(LabError):
            self.labs.remove_role(self.lid, "m1")
        with self.assertRaises(LabError):
            self.labs.assign(self.pi, "m1", "检查", [])
        self.assertEqual(self.board.read_text(), "{")
        self.assertIn(self.m1, self.s.specs)

    def test_activity_and_concurrent_changes_prevent_management(self):
        version = self.view()["revision"]
        for container, key, value in [
            (self.s.queues, self.m1, [1]), (self.s.external, self.m1, True), (self.s.state, self.m1, "working"),
            (self.labs.waits_on, self.m1, self.pi), (self.s.batches, self.m1, [1]),
        ]:
            container[key] = value
            self.assertNotIn("stale_since", self.view())
            for action in ("pause", "archive", "transfer"):
                with self.assertRaises(LabError):
                    self.labs.manage(self.lid, 12, action, version, "analyst")
            container.pop(key)
        self.labs.runs = SimpleNamespace(active={(self.lid, 7): {"by": self.m1}})
        self.assertIn("#7", self.view()["waiting"])
        with self.assertRaises(LabError):
            self.manage("archive")
        self.labs.runs.active.clear()
        self.labs.approvals = SimpleNamespace(listing=lambda: [{"info": {"session_key": self.m1}}])
        self.assertNotIn("stale_since", self.view())
        self.labs.approvals = None
        self.labs.resources = SimpleNamespace(leases=[{"holder": self.m1}], queue=[])
        self.assertNotIn("stale_since", self.view())
        self.labs.resources = None
        write_json(self.board, [{**self.old, "detail": "刚改过的要求"}])
        with self.assertRaises(LabError):
            self.labs.manage(self.lid, 12, "archive", version)
        self.s.submit.assert_not_called()

    async def test_transfer_preserves_original_and_criteria_and_releases_owner(self):
        self.labs.set_suspended(self.lid, "m1", True)
        version = self.view()["revision"]
        result = self.manage("transfer", target="analyst", text="先检查日志")
        self.assertEqual(result["task"], 13)
        old, new = self.labs.tasks(self.lid)
        self.assertEqual((old["transferred_to"], new["transferred_from"]), (13, 12))
        self.assertEqual((old["status"], old["owner"], new["owner"], new["by"]), ("transferred", "m1", "analyst", self.pi))
        self.assertEqual(self.labs.listing()[0]["open_tasks"], 1)
        self.assertEqual(new["criteria"], self.old["criteria"])
        args, kwargs = self.s.submit.call_args
        self.assertEqual((args[0], kwargs["task"]), (self.m2, 13))
        for term in (self.old["detail"], new["criteria"], "先检查日志"):
            self.assertIn(term, args[1])
        with self.assertRaises(LabError):
            self.labs.manage(self.lid, 12, "transfer", version, "analyst")
        fut = asyncio.get_running_loop().create_future()
        fut.set_result(TurnResult(True, "迟到的回执"))
        await self.labs._task_done(self.lab, WORKER, self.old, self.pi, fut)
        self.assertEqual(self.labs.tasks(self.lid)[0], old)
        self.s.submit.assert_called_once()
        self.labs.remove_role(self.lid, "m1")
        self.assertEqual(self.view()["owner_title"], WORKER["title"])
        with self.assertRaises(LabError):
            self.labs.remove_role(self.lid, "analyst")

    def test_archive_preserves_result_and_cannot_be_reopened_by_reject(self):
        write_json(self.board, [{**self.old, "status": "review", "result": "未验收的结果"}])
        self.manage("archive", text="已由另一工作覆盖")
        self.assertEqual(self.labs.listing()[0]["open_tasks"], 0)
        self.assertEqual(self.view()["result"], "未验收的结果")
        with self.assertRaises(LabError):
            self.labs.reject(self.pi, self.lid, 12, "重跑")
        with self.assertRaises(LabError):
            self.labs.accept(self.pi, self.lid, 12)
        self.s.submit.assert_not_called()

    def test_no_transfer_to_self_assigner_or_disabled_target_and_rollback_on_submit_error(self):
        for target in ("m1", "no-such-role", "pi"):
            with self.assertRaises(LabError):
                self.manage("transfer", target=target)
        self.labs.set_suspended(self.lid, "analyst", True)
        with self.assertRaises(LabError):
            self.manage("transfer", target="analyst")
        self.labs.set_suspended(self.lid, "analyst", False)
        self.s.submit.side_effect = RuntimeError("本地队列不可用")
        with self.assertRaises(RuntimeError):
            self.manage("transfer", target="analyst")
        self.assertEqual(self.labs.tasks(self.lid), [self.old])

    async def test_suspension_survives_restart_and_never_cancels_or_resumes(self):
        with self.assertRaises(LabError):
            self.labs.set_suspended(self.lid, "pi", True)
        self.labs.set_suspended(self.lid, "m1", True)
        self.labs = Labs(self.s, self.bus, {})
        self.assertEqual(self.view()["status"], "doing")
        self.assertIn("已停用", self.labs.status("secretary")["text"])
        for command in (lambda: self.labs.assign(self.pi, "m1", "检查", []),
                        lambda: self.labs.tell(self.pi, "m1", "检查"),
                        lambda: self.labs.reject(self.pi, self.lid, 12, "检查")):
            with self.assertRaises(LabError):
                command()
        with self.assertRaises(LabError):
            await self.labs.ask(self.pi, "m1", "检查", [])
        self.manage("pause")
        with self.assertRaises(LabError):
            self.labs.remove_role(self.lid, "m1")
        with self.assertRaises(LabError):
            self.manage("resume")
        self.labs.set_suspended(self.lid, "m1", False)
        self.s.submit.assert_not_called()
        self.manage("resume")
        self.assertEqual(self.view()["status"], "doing")
        self.assertNotIn("stale_since", self.view())
        self.s.submit.assert_called_once()

    async def test_exhaustion_is_not_inferred_from_a_stale_balance_or_generic_rate_limit(self):
        now = time.time()
        a = dict(id="deepseek", status="ok", updated_at=now, balance={"amount": 0})
        self.assertTrue(quota_block(a, now))
        self.assertFalse(quota_block(a, now + 1300))
        self.assertFalse(quota_block({**a, "status": "stale"}, now))
        self.assertFalse(quota_block({**a, "id": "kimi"}, now))
        w = dict(label="每周", used_pct=100, resets_at=now + 300)
        claude = dict(id="claude", name="Claude", windows=[w], status="ok", updated_at=now)
        self.labs.accounts = SimpleNamespace(items={"claude": claude})
        self.assertIn("额度", self.view()["dispatch_block"])
        with self.assertRaises(LabError):
            self.labs.assign(self.pi, "m1", "开始", [])
        self.assertFalse(quota_block(claude, now + 301))
        w["label"] = "专项 · 周"
        self.assertFalse(quota_block(claude, now))
        for error, expected in (("429 Too Many Requests", "failed"), ("Insufficient Balance", "paused")):
            write_json(self.board, [self.old])
            fut = asyncio.get_running_loop().create_future()
            fut.set_result(TurnResult(False, "", error=error))
            await self.labs._task_done(self.lab, WORKER, self.old, self.pi, fut)
            self.assertEqual(self.view()["status"], expected)

    async def test_queued_results_attached_to_their_own_tasks_and_criteria(self):
        self.s.submit = self.send
        async def run(key, batch, attach=False):
            return TurnResult(True, "单独交付 " + str(batch[0].task))
        self.s._run = run
        self.labs.assign(self.pi, "m1", "核对图像", [], "报告缺少的画面")
        self.labs.assign(self.pi, "m1", "核对时间戳", [])
        for _ in range(20):
            await asyncio.sleep(0)
            if not self.labs._inflight:
                break
        one, two = self.labs.tasks(self.lid)[1:]
        self.assertEqual((one["result"], one["status"]), ("单独交付 13", "review"))
        self.assertEqual((two["result"], two["status"]), ("单独交付 14", "done"))
        for w in self.s.workers.values():
            w.cancel()

    async def test_explicit_quota_failure_parks_queued_tasks_without_another_turn(self):
        self.s.submit = self.send
        calls = []

        async def run(key, batch, attach=False):
            calls.append(batch[0].task)
            return TurnResult(False, "", error="Insufficient Balance")

        self.s._run = run
        self.labs.assign(self.pi, "m1", "第一项", [])
        self.labs.assign(self.pi, "m1", "第二项", [])
        for _ in range(20):
            await asyncio.sleep(0)
            if not self.labs._inflight:
                break
        first, second = self.labs.tasks(self.lid)[1:]
        self.assertEqual(calls, [13])
        self.assertEqual([first["status"], second["status"]], ["paused", "paused"])
        self.assertIn("#14 尚未开始", second["result"])
        self.assertNotIn(self.m1, self.s._owed)
        self.s.workers[self.m1].cancel()

    async def test_two_queued_assignments_get_separate_replies_and_normal_chat_still_batches(self):
        turns = []

        async def run(key, batch, attach=False):
            turns.append([i.text for i in batch])
            await asyncio.sleep(0)
            return TurnResult(True, f"reply {len(turns)}")

        self.s._run = run
        futures = [self.send(self.m1, text, via="lab", task=tid)
                   for text, tid in (("a", None), ("b", None), ("first", 7), ("second", 8), ("c", None))]
        self.assertEqual(self.s._owed[self.m1]["tasks"], [7, 8])
        replies = await asyncio.wait_for(asyncio.gather(*futures), 2)
        self.assertEqual(turns, [["a", "b"], ["first"], ["second"], ["c"]])
        self.assertEqual([r.text for r in replies], ["reply 1", "reply 1", "reply 2", "reply 3", "reply 4"])
        self.assertNotIn(self.m1, self.s._owed)
        self.s.workers[self.m1].cancel()
