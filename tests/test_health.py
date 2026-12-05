"""Whether each vendor's CLI still takes the options Principal passes (core/health.py)."""
import os
import unittest

import tests  # noqa: F401
from core.bus import EventBus
from core.health import FILE, NEEDS, Health, find


class Clis(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        FILE.unlink(missing_ok=True)
        os.environ.pop("FAKE_CLAUDE_DROPS", None)

    async def test_a_cli_that_takes_everything_is_fine_and_is_not_asked_twice(self):
        bus = EventBus()
        news = bus.subscribe(private=False)
        health = Health(bus)
        self.assertEqual([r["installed"] for r in health.state], [True, False, False, False])  # only the stand-in claude
        rows = await health.check()
        claude = rows[0]
        self.assertEqual((claude["vendor"], claude["version"], claude["ok"], claude["missing"]), ("claude", "9.9.9", True, []))
        self.assertEqual(news.get_nowait()["type"], "clis")
        os.environ["FAKE_CLAUDE_DROPS"] = "--effort"       # the executable itself did not change: not asked again
        self.assertTrue((await health.check())[0]["ok"])
        self.assertEqual(news.qsize(), 0)
        self.assertTrue(Health(bus).state[0]["ok"])         # and a restart remembers the answer

    async def test_an_update_that_drops_an_option_is_noticed_before_a_turn_fails(self):
        os.environ["FAKE_CLAUDE_DROPS"] = "--effort --session-id"
        health = Health(EventBus())
        with self.assertLogs("health", "WARNING") as logged:
            claude = (await health.check(force=True))[0]
        self.assertEqual((claude["ok"], claude["missing"]), (False, ["--effort", "--session-id"]))
        self.assertIn("--effort", logged.output[0])

    def test_every_adapter_has_its_list(self):
        from core.settings import CLIS
        self.assertEqual(set(NEEDS), set(CLIS))
        self.assertTrue(find("claude").endswith("tests/fakes/claude"))


if __name__ == "__main__":
    unittest.main()
