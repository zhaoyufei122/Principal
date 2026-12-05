"""Paths and config.json access."""

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("LAB_SUPERVISOR_DATA", ROOT / "data"))  # override only for tests
CONFIG_PATH = Path(os.environ.get("PRINCIPAL_CONFIG", ROOT / "config.json"))  # override only for tests
SECRETARY_DIR = ROOT / "secretary"
BIN_DIR = ROOT / "bin"
CORE_INFO = DATA / "core.json"  # port + token of the running core, read by bin/lab and the guard hook

DEFAULT_SECRETARY = {"provider": "claude", "model": "claude-opus-5-5", "effort": "max"}


def load_config() -> dict:
    """config.json, or {} on a fresh install: every setting has a default (Telegram is off until set)."""
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def save_config(cfg: dict) -> None:
    tmp = CONFIG_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    os.chmod(tmp, 0o600)  # holds the Telegram token
    tmp.replace(CONFIG_PATH)


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def backup_state(keep: int = 30):
    """A copy of the small files that say who your people are (sessions, labs, equipment, what waits for you), taken
    each time core starts and they have changed: data/backups/auto/<time>/. The newest `keep` copies stay."""
    import hashlib
    import shutil
    import time
    files = [p for p in (DATA / n for n in ("sessions.json", "labs.json", "resources.json", "attention.json")) if p.is_file()]
    if not files:
        return
    root = DATA / "backups" / "auto"
    sign = hashlib.sha256(b"".join(p.name.encode() + p.read_bytes() for p in files)).hexdigest()
    try:
        old = sorted(d for d in root.iterdir() if d.is_dir()) if root.is_dir() else []
        if old and (old[-1] / "sha256").is_file() and (old[-1] / "sha256").read_text().strip() == sign:
            return
        dest = root / time.strftime("%Y%m%d_%H%M%S")
        dest.mkdir(parents=True, exist_ok=True)
        for p in files:
            shutil.copy2(p, dest / p.name)
        (dest / "sha256").write_text(sign)
        for d in (old + [dest])[:-keep]:
            shutil.rmtree(d, ignore_errors=True)
    except OSError:
        pass  # a full disk must not keep core from starting


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)
