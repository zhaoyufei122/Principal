"""The browser-only demo (docs/demo): what it replays says nothing about the machine it was recorded on."""
import getpass
import json
import re
import socket
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "docs/demo"


def recorded() -> tuple[str, dict]:
    text = (DEMO / "demo-data.js").read_text()
    body = text[text.index("window.__DEMO_DATA__ = ") + len("window.__DEMO_DATA__ = "):].rstrip().rstrip(";")
    return body, json.loads(body)


class Recording(unittest.TestCase):
    def test_nothing_of_the_machine_it_was_recorded_on(self):
        text, _ = recorded()
        text = re.sub(r"github\.com/[\w.-]+/[\w.-]+", "", text)  # the project's own address may name its author
        text = re.sub(r'"(before|after)":"[0-9a-f]{40}"', "", text)  # the made-up lab's checkpoints, around a change
        for what in ("/home/", "/tmp/", "/Users/", "scratchpad", "fake Claude", socket.gethostname(), getpass.getuser()):
            self.assertNotIn(what.lower(), text.lower(), f"the demo's data has {what!r} in it")
        self.assertIsNone(re.search(r"\b[0-9a-f]{32,}\b", text), "something that looks like a token")

    def test_every_turn_it_plays_is_there(self):
        _, data = recorded()
        for name in ("work", "secretary", "generic", "answer", "approve", "deny"):
            take = data["takes"][name]
            self.assertTrue(take["events"], name)
            times = [dt for dt, _ in take["events"]]
            self.assertEqual(times, sorted(times), name)
        for name in ("work", "secretary", "generic", "answer"):  # a turn ends, and leaves its rows in the conversation
            take = data["takes"][name]
            self.assertTrue(any(rows for rows in take["rows"].values()), name)
            states = [e["state"] for _, e in take["events"] if e["type"] == "session_state"]
            self.assertEqual(states[-1], "idle", name)
        for key in data["get"]["/api/state"]["sessions"]:
            self.assertIn(f"/api/sessions/{key}/history", data["get"])

    def test_the_page_reads_the_interface_a_release_ships(self):
        page = (DEMO / "index.html").read_text()
        self.assertIn('<base href="../../app/prebuilt/" />', page)
        self.assertTrue((ROOT / "app/prebuilt/index.html").is_file())


if __name__ == "__main__":
    unittest.main()
