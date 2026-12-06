"""Checkpoints: what each turn really changed in a lab's files, measured by Principal, not told by the agent.

Before and after every turn of a writing role, Principal records the lab folder in a shadow git repository kept in
data/checkpoints/<lab>.git. The project gets no .git of its own and nothing in it is touched (a project that is a
git repository keeps its branches, index and stash as they are). The difference between the two records is what
changed during the turn: it shows in the conversation, goes into the record handed back to whoever asked, and can
be undone. Left out: what the project's .gitignore lists, the usual data and weight folders and formats (EXCLUDE),
files over 10 MB, and result-like files (JSON, CSV, logs) over 512 KB: experiment outputs rewritten at every step
were nine tenths of what these repositories held. Protect raw data with read-only folders instead (core/protect.py).

The repositories are packed in the background now and then (tidy_forever): git keeps every record as loose files
until someone packs them, and records older than the newest KEEP of a role are dropped after two weeks.
"""

import asyncio
import logging
import os
import shutil
import subprocess
import time
from pathlib import Path

from core.config import DATA

log = logging.getLogger("checkpoints")

ROOT = DATA / "checkpoints"
BIG = 10 * 1024 * 1024
RESULTS = (".json", ".jsonl", ".ndjson", ".csv", ".tsv", ".log")  # written by programs, not by hand, when large
RESULTS_BIG = 512 * 1024
TIDY_EVERY = 7 * 86400   # seconds between two packings of one repository
TIDY_LOOSE = 3000        # ... or sooner, once this many loose objects have piled up
MAX_FILES = 20000
KEEP = 60  # records kept per role (older ones are let go)
EXCLUDE = """\
# Principal checkpoints leave these out: data, weights, environments, caches
.lab/
.git/
__pycache__/
*.pyc
.venv*/
venv/
.*venv/
node_modules/
.cache/
.ipynb_checkpoints/
wandb/
data/
dataset/
datasets/
checkpoints/
logs/
runs/
output/
outputs/
*.pt
*.pth
*.ckpt
*.safetensors
*.bin
*.onnx
*.engine
*.pkl
*.npy
*.npz
*.h5
*.hdf5
*.parquet
*.arrow
*.mp4
*.avi
*.mkv
*.mov
*.bag
*.db3
*.mcap
*.zip
*.tar
*.tgz
*.tar.gz
*.7z
"""
GIT_ENV = {"GIT_AUTHOR_NAME": "Principal", "GIT_AUTHOR_EMAIL": "principal@localhost",
           "GIT_COMMITTER_NAME": "Principal", "GIT_COMMITTER_EMAIL": "principal@localhost", "GIT_TERMINAL_PROMPT": "0"}


class CheckpointError(Exception):
    pass


class Checkpoints:
    def __init__(self, labs):
        self.labs = labs
        self.locks: dict[str, asyncio.Lock] = {}
        self.spans: dict[str, list[list]] = {}  # lab -> [key, start, end]: who else was working during a turn
        self.off: dict[str, str] = {}           # lab -> why it has no checkpoints

    # ---- git plumbing (blocking; called in a thread) ----
    def _git(self, lab: dict, *args: str, timeout: float = 180, data: bytes | None = None) -> str:
        repo = ROOT / f"{lab['id']}.git"
        if not repo.exists():
            ROOT.mkdir(parents=True, exist_ok=True)
            subprocess.run(["git", f"--git-dir={repo}", "init", "-q"], check=True, capture_output=True)
            (repo / "info").mkdir(exist_ok=True)
            (repo / "info/exclude").write_text(EXCLUDE)
            for k, v in (("core.bare", "false"), ("core.quotepath", "false"), ("gc.auto", "0")):
                subprocess.run(["git", f"--git-dir={repo}", "config", k, v], check=True, capture_output=True)
        r = subprocess.run(["git", f"--git-dir={repo}", f"--work-tree={lab['path']}", *args], capture_output=True,
                           cwd=lab["path"], timeout=timeout, env={**os.environ, **GIT_ENV}, input=data)
        if r.returncode:
            raise CheckpointError(r.stderr.decode(errors="replace").strip()[:300])
        return r.stdout.decode("utf-8", errors="surrogateescape")

    def _snapshot(self, lab: dict, who: str, note: str) -> str:
        """Record the lab folder as it is now; returns the record's id (a commit in the shadow repository)."""
        work = Path(lab["path"])
        files = [f for f in self._git(lab, "ls-files", "-z", "-m", "-o", "--exclude-standard").split("\0") if f]
        if len(files) > MAX_FILES:
            raise CheckpointError(f"要记录的文件太多（{len(files)} 个）。把数据目录写进项目的 .gitignore 就能减少。")
        big = []
        for f in files:
            try:  # (a link is recorded as the link, whatever the size of what it points at)
                if (work / f).lstat().st_size > (RESULTS_BIG if f.lower().endswith(RESULTS) else BIG):
                    big.append(f)
            except OSError:
                pass
        self._git(lab, "add", "-A", "--", ".", *(f":(exclude,literal){f}" for f in big))
        tree = self._git(lab, "write-tree").strip()
        commit = self._git(lab, "commit-tree", tree, "-m", note).strip()
        self._git(lab, "update-ref", f"refs/principal/{who}/{int(time.time() * 1000)}", commit)
        refs = self._git(lab, "for-each-ref", "--format=%(refname)", f"refs/principal/{who}/").split()
        for ref in sorted(refs, key=lambda r: int(r.rsplit("/", 1)[1]))[:-KEEP]:
            self._git(lab, "update-ref", "-d", ref)
        return commit

    def _diff(self, lab: dict, before: str, after: str) -> list[dict]:
        names = self._git(lab, "diff", "--no-renames", "--name-status", "-z", before, after).split("\0")
        files = {names[i + 1]: {"path": names[i + 1], "status": names[i][:1], "add": None, "del": None}
                 for i in range(0, len(names) - 1, 2) if names[i]}
        for rec in self._git(lab, "diff", "--no-renames", "--numstat", "-z", before, after).split("\0"):
            parts = rec.split("\t", 2)
            if len(parts) == 3 and parts[2] in files:
                files[parts[2]].update({"add": int(parts[0]) if parts[0].isdigit() else None,
                                        "del": int(parts[1]) if parts[1].isdigit() else None})
        return sorted(files.values(), key=lambda f: f["path"])

    # ---- around a turn ----
    def _target(self, key: str) -> tuple[dict, dict] | None:
        from core.labs import LabError, parse_key
        parsed = parse_key(key)
        if not parsed or parsed[0] not in self.labs.labs:
            return None
        lab = self.labs.labs[parsed[0]]
        try:
            role = self.labs.role(lab, parsed[1])
        except LabError:
            return None
        return (lab, role) if role["kind"] != "reviewer" and Path(lab["path"]).is_dir() else None

    async def _locked(self, lab: dict, fn, *args):
        async with self.locks.setdefault(lab["id"], asyncio.Lock()):
            return await asyncio.to_thread(fn, lab, *args)

    async def begin(self, key: str) -> dict | None:
        target = self._target(key)
        if not target:
            return None
        lab, role = target
        try:
            before = await self._locked(lab, self._snapshot, role["id"], f"{role['id']} 这一轮开始前")
        except (CheckpointError, subprocess.SubprocessError, OSError) as e:
            self.off[lab["id"]] = str(e)
            log.warning("%s: no checkpoint: %s", lab["id"], e)
            return None
        self.off.pop(lab["id"], None)
        span = [key, time.time(), None]
        spans = self.spans.setdefault(lab["id"], [])
        spans[:] = [s for s in spans if s[2] is None or time.time() - s[2] < 86400] + [span]
        return {"lab": lab, "role": role, "key": key, "before": before, "span": span}

    async def end(self, token: dict) -> dict | None:
        lab, role, span = token["lab"], token["role"], token["span"]
        try:
            after = await self._locked(lab, self._snapshot, role["id"], f"{role['id']} 这一轮结束后")
            files = await self._locked(lab, self._diff, token["before"], after)
        except (CheckpointError, subprocess.SubprocessError, OSError) as e:
            log.warning("%s: checkpoint after the turn failed: %s", lab["id"], e)
            return None
        finally:
            span[2] = time.time()
        if not files:
            return None
        others = sorted({self.labs._title(k) for k, start, stop in self.spans.get(lab["id"], [])
                         if k != token["key"] and start < span[2] and (stop is None or stop > span[1])})
        return {"lab": lab["id"], "before": token["before"], "after": after, "files": files[:300],
                "count": len(files), "concurrent": others}

    async def warm(self):
        """A first record of every lab at startup, so the first turn does not wait for it."""
        for lab in list(self.labs.labs.values()):
            if Path(lab["path"]).is_dir():
                try:
                    await self._locked(lab, self._snapshot, "baseline", "启动时的记录")
                except (CheckpointError, subprocess.SubprocessError, OSError) as e:
                    self.off[lab["id"]] = str(e)
                    log.warning("%s: no checkpoint: %s", lab["id"], e)

    # ---- housekeeping ----
    @staticmethod
    def _size(repo: Path) -> int:
        return sum(f.stat().st_size for f in repo.rglob("*") if f.is_file())

    def _tidy(self, repo: Path, force: bool = False) -> tuple[int, int] | None:
        """Pack one shadow repository if it is due. Safe while turns run: git packs beside whoever is writing, and
        only unreachable objects older than two weeks go, so recent turns stay undoable."""
        mark = repo / "principal-tidied"
        age = time.time() - mark.stat().st_mtime if mark.exists() else None
        if not force and age is not None and age < TIDY_EVERY:
            loose = sum(1 for d in (repo / "objects").iterdir() if len(d.name) == 2 for _ in d.iterdir())
            if loose < TIDY_LOOSE:
                return None
        before = self._size(repo)
        # in the background of a machine that may be training: lowest CPU and disk priority, two threads, little memory
        quiet = (["ionice", "-c", "3"] if shutil.which("ionice") else []) + ["nice", "-n", "19"]
        r = subprocess.run([*quiet, "git", f"--git-dir={repo}", "-c", "pack.threads=2", "-c", "pack.windowMemory=256m",
                            "gc", "--quiet", "--prune=2.weeks.ago"],
                           capture_output=True, timeout=3600, env={**os.environ, **GIT_ENV})
        if r.returncode:
            raise CheckpointError(r.stderr.decode(errors="replace").strip()[:300])
        mark.write_text(time.strftime("%Y-%m-%d %H:%M:%S\n"))
        return before, self._size(repo)

    async def tidy_forever(self):
        """Keep the shadow repositories small: a few minutes after start, then a look every six hours."""
        await asyncio.sleep(180)
        while True:
            for repo in sorted(ROOT.glob("*.git")) if ROOT.is_dir() else []:
                try:
                    done = await asyncio.to_thread(self._tidy, repo)
                    if done:
                        log.info("%s: packed, %d MB -> %d MB", repo.name, done[0] >> 20, done[1] >> 20)
                except (CheckpointError, subprocess.SubprocessError, OSError) as e:
                    log.warning("%s: could not pack: %s", repo.name, e)
            await asyncio.sleep(6 * 3600)

    # ---- undo ----
    def _now(self, lab: dict, rel: str) -> str | None:
        """What is at a path now, as git names it: a symbolic link by where it points (hash-object would follow it)."""
        path = Path(lab["path"]) / rel
        if path.is_symlink():
            return self._git(lab, "hash-object", "--stdin", data=os.fsencode(os.readlink(path))).strip()
        return self._git(lab, "hash-object", "--", rel).strip() if path.is_file() else None

    def _undo(self, lab: dict, before: str, after: str, paths: list[str] | None) -> dict:
        work = Path(lab["path"])
        files = [f for f in self._diff(lab, before, after) if not paths or f["path"] in paths]
        safety = self._snapshot(lab, "undo", "撤销之前的记录")  # so the undo itself can be undone
        done, kept = [], []
        for f in files:
            path = work / f["path"]
            expected = None if f["status"] == "D" else self._git(lab, "rev-parse", f"{after}:{f['path']}").strip()
            current = self._now(lab, f["path"])
            if current != expected:  # changed again after that turn: leave it alone
                kept.append(f["path"])
                continue
            if f["status"] == "A":
                path.unlink()
            else:
                self._git(lab, "restore", f"--source={before}", "--worktree", "--", f["path"])
            done.append(f["path"])
        return {"undone": done, "kept": kept, "safety": safety}

    async def undo(self, lab_id: str, before: str, after: str, paths: list[str] | None = None) -> dict:
        lab = self.labs.get(lab_id)
        return await self._locked(lab, self._undo, before, after, paths)
