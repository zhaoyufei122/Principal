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


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)
