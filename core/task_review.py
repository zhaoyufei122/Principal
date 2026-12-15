"""Read-only checks shared by the secretary's lab status and the app's task board."""
import hashlib
import json
import logging
import re

from core.config import DATA, read_json, write_json

OPEN = {"todo", "doing", "review", "paused"}
HISTORY = {"transferred", "archived"}
DAY = 86400


def receipt_digest(task: dict) -> str:
    """Only the assignment, delivery and verdict. Later reminders and annotations are independent."""
    fields = ("id", "created", "dispatched", "owner", "title", "detail", "criteria", "finished", "result",
              "status", "accepted_by", "accepted", "verdict", "rejected")
    values = [task.get(k) for k in fields] + [task.get("original_by") or task.get("by")]
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()


class Receipts:
    """Keep evidence outside the writable project. Never sign a bulk board save or trust a flag in it."""

    def __init__(self, sessions):
        self.sessions = sessions
        self.legacy = {}

    @staticmethod
    def path(lab):
        ident = json.dumps([lab["id"], lab.get("created")]).encode()
        return DATA / "task_receipts" / (hashlib.sha256(ident).hexdigest() + ".json")

    def load(self, lab):
        path = self.path(lab)
        try:
            records = read_json(path, None)
            return records if isinstance(records, dict) else (None if path.exists() else {})
        except OSError:
            return None

    def record(self, lab, task):
        records = self.load(lab)
        if records is None:
            logging.getLogger(__name__).warning("Cannot verify task receipts for %s", lab["id"])
            return
        # Record every dispatch too. An old reply must not validate a new attempt.
        records[str(task["id"])] = receipt_digest(task)
        try:
            write_json(self.path(lab), records)
        except OSError:
            logging.getLogger(__name__).exception("Cannot save task receipt for %s", lab["id"])

    def matches(self, lab, task, records):
        if records is None:
            return False
        digest = receipt_digest(task)
        if str(task["id"]) in records:
            return records[str(task["id"])] == digest
        # Before this feature, Principal already logged the request and reply under the actual role.
        key = f"lab:{lab['id']}:{task['owner']}"
        if (key, digest) not in self.legacy:
            self.legacy[key, digest] = self.sessions.has_delivery(key, task)
        return self.legacy[key, digest]

# Only explicit statements about a previous assignment. Merely citing #12 as a dependency is common.
_REPLACES = re.compile(
    r"(?:原(?:来|本)?(?:是)?派给[^\n#]{0,32}|(?:重派|续做|接替|接手|替代|转派自|改派自|重新派发)[ ：:（(的任务]*)"
    r"#(\d{1,9})(?!\d)|#(\d{1,9})(?!\d)[^#\n。]{0,36}(?:改由你|改派给你|由你接手|重新派给你)"
)
_QUOTA = re.compile(r"insufficient[_ ](?:balance|quota|credits)|(?:quota|credits?) (?:has been )?exhausted"
                    r"|余额不足|额度(?:不足|已用完|已耗尽)|usage limit (?:reached|exceeded)", re.I)


def quota_error(error: str | None) -> bool:
    """Only use this on an actual failed turn. A 429 or network error alone is inconclusive."""
    return bool(error and _QUOTA.search(error))


def quota_block(account: dict, now: float) -> str | None:
    """Use fresh account-wide limits only. A scoped model quota or an empty add-on wallet is ambiguous."""
    if account.get("status") != "ok" or not 0 <= now - (account.get("updated_at") or 0) <= 1200:
        return None
    vendor = account["id"]
    if vendor == "deepseek" and (account.get("balance") or {}).get("amount", 1) <= 0:
        return "DeepSeek 余额不足"
    if vendor in ("codex", "claude"):
        for w in account.get("windows", []):
            if (w.get("used_pct", 0) >= 100 and w.get("own", True)
                    and (not w.get("resets_at") or w["resets_at"] > now)
                    and (vendor != "claude" or w["label"] in ("每周", "5 小时"))):
                return f"{account.get('name', vendor)} {w.get('label', '')}额度已用完"
    return None


def revision(task: dict) -> str:
    """A confirmation belongs to exactly the record the user saw, even across a retry of the same ID."""
    return hashlib.sha256(json.dumps(task, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:20]


def same_receipt(a: dict, b: dict) -> bool:
    if not a.get("finished") or not b.get("finished") or a["owner"] != b["owner"] or a["id"] == b["id"]:
        return False
    result = (a.get("result") or "").strip()
    gap = abs(a["finished"] - b["finished"])
    return (a["status"] in ("done", "review") and b["status"] in ("done", "review")
            and result == (b.get("result") or "").strip()
            and ((len(result) >= 32 and gap <= 1) or (len(result) >= 8 and gap <= .05)))


def inspect_board(tasks: list[dict], now: float):
    """Annotate a disposable view. Never conclude that a remote experiment stopped or a result is correct."""
    pending = {t["id"]: t for t in tasks if t["status"] in ("doing", "todo", "paused") and not t.get("activity")}
    receipts = {}
    for t in tasks:
        if t["status"] == "review":
            since = t.get("finished") or t.get("created")
            if since and now - since >= 2 * DAY:
                t["review_due"] = True
        if t["id"] in pending and t["status"] != "paused":
            since = t.get("dispatched") or t.get("created")
            if since and now - since >= 7 * DAY:
                t["stale_since"] = since
        if pending and t["status"] not in HISTORY | {"failed", "cancelled"}:
            for m in _REPLACES.finditer(t.get("detail") or t.get("title") or ""):
                old = pending.get(int(m[1] or m[2]))
                if old and old["id"] < t["id"] and old["owner"] != t["owner"]:
                    old["possible_successor"] = t["id"]
        # Older versions recorded the same reply for multiple assignments queued together.
        # Keep both originals available for inspection, including already accepted results.
        result = (t.get("result") or "").strip()
        if t["status"] in ("done", "review") and t.get("finished") and len(result) >= 8 and not t.get("receipt_checked"):
            key = (t["owner"], result)
            other = receipts.get(key)
            if other and same_receipt(other, t):
                other["similar_receipt"] = t["id"]
                t["similar_receipt"] = other["id"]
            receipts[key] = t
