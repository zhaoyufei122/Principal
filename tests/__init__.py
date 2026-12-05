"""Tests never touch your real data: importing this package points Principal at an empty data folder and a fake HOME,
puts the stand-in CLIs (tests/fakes) first on PATH and turns terminals off, before any core module is loaded.

    .venv/bin/python -m unittest discover -s tests -t . -v
"""
import os
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp(prefix="principal-test-"))
(TMP / "home").mkdir()
(TMP / "data").mkdir()
(TMP / "labs").mkdir()
(TMP / "config.json").write_text('{"labs_root": "%s"}' % (TMP / "labs"))
os.environ.update(
    LAB_SUPERVISOR_DATA=str(TMP / "data"), PRINCIPAL_CONFIG=str(TMP / "config.json"), HOME=str(TMP / "home"),
    PRINCIPAL_HEADLESS="1", PATH=f"{ROOT / 'tests/fakes'}:/usr/bin:/bin")
for name in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
    os.environ.pop(name, None)
