"""What waits for you, in one list.

Work stops for three reasons, and each is something only you can clear:

    approval   a command a role may not run without your yes (core/approvals.py; it lives while its hook waits)
    question   a role asks you to decide:  lab report "<问题>" --option "<A>" --option "<B>"   (or --ask)
    failed     a turn ended in an error (network, quota, a broken CLI), or a restart cut a task off

The APP shows them at the top of headquarters, on the people they concern, on the tray icon and in a desktop notice.
Questions and failures are kept here and on disk (data/attention.json), so a restart does not lose them; approvals
are not, because the command waiting on one dies with core. The APP reads approvals from their own list and shows
both together.

Answering a question sends your words to the role that asked, as your direct instruction, and tells the secretary
at her next turn. When you answer another way (through the secretary on your phone, or by writing to the role
yourself), the question closes by itself.
"""

import logging
import time
import uuid

from core.bus import EventBus
from core.config import DATA, read_json, write_json

log = logging.getLogger("attention")

PATH = DATA / "attention.json"
SECRETARY = "secretary"
RESUME = "上一轮出错中断了。请先检查做到了哪里，从中断处继续，不要重复已经完成的操作。"


class Attention:
    def __init__(self, bus: EventBus, sessions, labs):
        self.bus, self.sessions, self.labs = bus, sessions, labs
        # a role that is gone (its lab was removed while core was off) cannot be waiting for anything
        self.items: list[dict] = [i for i in read_json(PATH, []) if i.get("key") in sessions.specs]

    # ---- the list ----
    def listing(self) -> list[dict]:
        return sorted(self.items, key=lambda i: i["ts"])

    def _changed(self):
        write_json(PATH, self.items)
        self.bus.publish("attention", items=self.listing())

    def _who(self, key: str) -> tuple[str, str | None]:
        """How the APP names the role, and its lab."""
        if key == SECRETARY:
            return "秘书", None
        lab, who = self.labs._who(key)
        return who, lab["id"] if lab else None

    def _add(self, kind: str, key: str, text: str, **more) -> dict:
        who, lab = self._who(key)
        item = {"id": uuid.uuid4().hex[:8], "kind": kind, "key": key, "who": who, "lab": lab, "text": text.strip(),
                "ts": time.time(), **more}
        self.items.append(item)
        self._changed()
        return item

    def _drop(self, keep) -> bool:
        left = [i for i in self.items if keep(i)]
        if len(left) == len(self.items):
            return False
        self.items = left
        self._changed()
        return True

    def get(self, aid: str) -> dict | None:
        return next((i for i in self.items if i["id"] == aid), None)

    # ---- where they come from ----
    def ask(self, key: str, text: str, options: list[str]) -> dict:
        """A role asks you to decide (lab report with --option or --ask)."""
        options = [o.strip() for o in options if o and o.strip()][:6]
        return self._add("question", key, text, options=options)

    def turn_ended(self, key: str, result):
        """A turn that failed waits for you; the next one that works clears it."""
        if result.ok:
            self._drop(lambda i: not (i["kind"] == "failed" and i["key"] == key and not i.get("task")))
            return
        if result.extra.get("cancelled") or key not in self.sessions.specs:
            return
        self.items = [i for i in self.items if not (i["kind"] == "failed" and i["key"] == key and not i.get("task"))]
        self._add("failed", key, (result.error or "这一轮没有完成。").strip()[:600])

    def interrupted(self, key: str, text: str, task: int | None):
        """A restart cut off this role's turn, or a task it was doing (Labs.reconcile)."""
        if task is None:  # one per role, as for a turn that failed; the next turn that works clears it
            self.items = [i for i in self.items if not (i["kind"] == "failed" and i["key"] == key and not i.get("task"))]
        self._add("failed", key, text, cut=True, **({} if task is None else {"task": task}))  # cut: nothing went wrong in it

    def told(self, key: str):
        """You, or the secretary for you, wrote to this role: what it asked is answered."""
        self._drop(lambda i: not (i["kind"] == "question" and i["key"] == key))

    def clear_task(self, lab_id: str, tid: int):
        """A verdict or a retry from the board also settles the corresponding notice at headquarters."""
        self._drop(lambda i: not (i.get("lab") == lab_id and i.get("task") == tid))

    def forget(self, key: str):
        """The role is gone."""
        self._drop(lambda i: i["key"] != key)

    # ---- what you do about them ----
    def answer(self, aid: str, text: str) -> dict:
        """Your answer to a question goes to the role that asked, as your direct instruction."""
        item, text = self.get(aid), text.strip()
        if item is None:
            raise KeyError(aid)
        if not text:
            raise ValueError("答复是空的")
        self.items.remove(item)
        self._changed()
        if item["key"] == SECRETARY:
            self.sessions.submit(SECRETARY, text, via="app")
        else:
            self.labs.user_message(item["key"], f"（答复你的请示：{item['text'][:200]}）\n{text}")
            self.sessions.add_note(SECRETARY, f"用户已经在 APP 里直接答复了 {item['who']} 的请示「{item['text'][:200]}」：{text}"
                                              "（不用再转达）")
        return item

    def retry(self, aid: str) -> dict:
        """Have the role pick up where the failed turn stopped."""
        item = self.get(aid)
        if item is None:
            raise KeyError(aid)
        self.items.remove(item)
        self._changed()
        if item["key"] == SECRETARY:
            self.sessions.submit(SECRETARY, RESUME, via="app")
        else:
            self.labs.user_message(item["key"], RESUME)
        return item

    def dismiss(self, aid: str) -> bool:
        return self._drop(lambda i: i["id"] != aid)
