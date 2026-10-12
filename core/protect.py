"""Protected folders: raw data and other things no agent may change, made read-only on disk.

A rule that blocks `rm` does not stop `shutil.rmtree()` in a script. File permissions do: once a folder and
everything in it has no write bits, deleting, overwriting or adding files fails for any program, whatever the
agent tried. (The owner could put the bits back, so this guards against accidents, not against intent; core checks
every half hour and makes the folder read-only again, noting it in the lab's feed.)

Kept in lab.json as "protected": paths relative to the lab folder, or absolute.
"""

import asyncio
import logging
import os
import stat
from pathlib import Path

log = logging.getLogger("protect")

WRITE = stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH
CHECK_EVERY = 1800


def _walk(root: Path):
    yield root
    for d, dirs, files in os.walk(root):
        for name in dirs + files:
            yield Path(d) / name


def lock(root: Path) -> int:
    """Take the write bits off a folder and everything in it; returns how many entries had one."""
    changed = 0
    for p in _walk(root):
        try:
            st = os.lstat(p)
            if stat.S_ISLNK(st.st_mode) or not st.st_mode & WRITE:
                continue
            os.chmod(p, st.st_mode & ~WRITE)
            changed += 1
        except OSError:
            pass
    return changed


def unlock(root: Path):
    """Give the owner write access again (group and others stay as they are now)."""
    for p in _walk(root):
        try:
            st = os.lstat(p)
            if not stat.S_ISLNK(st.st_mode):
                os.chmod(p, st.st_mode | stat.S_IWUSR)
        except OSError:
            pass


class Protect:
    def __init__(self, labs):
        self.labs = labs
        labs.protect = self

    def paths(self, lab: dict) -> list[Path]:
        return [Path(lab["path"]) / p for p in lab.get("protected", [])]

    def _check_path(self, lab: dict, path: str) -> Path:
        from core.labs import LabError
        p = (Path(lab["path"]) / path).resolve()
        lab_root = Path(lab["path"]).resolve()
        if not p.exists():
            raise LabError(f"不存在：{p}")
        if p in (Path("/"), Path.home()) or lab_root.is_relative_to(p):
            raise LabError("不能把整个实验室文件夹（或它的上层）设成只读：实验室自己的记录还要写")
        return p

    async def add(self, lab_id: str, path: str) -> dict:
        lab = self.labs.get(lab_id)
        p = self._check_path(lab, path)
        rel = os.path.relpath(p, lab["path"]) if p.is_relative_to(Path(lab["path"]).resolve()) else str(p)
        lab.setdefault("protected", [])
        if rel not in lab["protected"]:
            lab["protected"].append(rel)
            self.labs._save(lab)
        n = await asyncio.to_thread(lock, p)
        self.labs.log(lab, {"kind": "system", "text": f"你把 {rel} 设成了只读（受保护）"})
        self.labs._tell_all(lab, f"用户把 {rel} 设成了只读（受保护的原始数据）。不要修改、移动、删除里面的东西，也不要改它的权限。")
        return {"path": rel, "locked": n}

    async def remove(self, lab_id: str, path: str) -> dict:
        lab = self.labs.get(lab_id)
        if path not in lab.get("protected", []):
            from core.labs import LabError
            raise LabError(f"{path} 不在保护列表里")
        lab["protected"].remove(path)
        self.labs._save(lab)
        target = Path(lab["path"]) / path
        if target.exists():
            await asyncio.to_thread(unlock, target)
        self.labs.log(lab, {"kind": "system", "text": f"你取消了 {path} 的保护（恢复可写）"})
        self.labs._tell_all(lab, f"用户取消了 {path} 的只读保护。")
        return {"path": path}

    async def run_forever(self):
        """Keep protected folders read-only; tell the lab when something had made them writable again."""
        while True:
            for lab in list(self.labs.labs.values()):
                for rel in list(lab.get("protected", [])):
                    p = Path(lab["path"]) / rel
                    if not p.exists():
                        continue
                    try:
                        n = await asyncio.to_thread(lock, p)
                    except Exception:
                        log.exception("protecting %s failed", p)
                        continue
                    if n:
                        log.warning("%s: %s had %d writable entries, read-only again", lab["id"], rel, n)
                        self.labs.log(lab, {"kind": "system",
                                            "text": f"受保护的 {rel} 里有 {n} 处被改回了可写，已重新设成只读"})
            await asyncio.sleep(CHECK_EVERY)
