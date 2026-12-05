"""A release installs with no Node on the machine (tools/prebuilt.py, install.sh): the interface it carries is used
only for the very source it was built from, and Electron arrives as one zip that must be the one written down."""

import hashlib
import json
import os
import platform
import shutil
import stat
import subprocess
import sys
import time
import unittest
import zipfile

import tests

TOOL = tests.ROOT / "tools/prebuilt.py"
ARCH = {"x86_64": "x64", "aarch64": "arm64"}.get(platform.machine(), platform.machine())


class Release(unittest.TestCase):
    def setUp(self):
        self.root = tests.TMP / f"release-{time.time_ns()}"
        self.app = app = self.root / "app"
        (app / "src/components").mkdir(parents=True)
        (app / "index.html").write_text("<div id=root></div>")
        (app / "package.json").write_text('{"version": "9.9.9"}')
        (app / "src/main.tsx").write_text("render()")
        (app / "src/components/A.tsx").write_text("A")
        # what `tools/prebuilt.py make` leaves behind (it needs Node, so here it is written by hand)
        (app / "prebuilt/assets").mkdir(parents=True)
        (app / "prebuilt/index.html").write_text("<script src=assets/main.js></script>")
        (app / "prebuilt/assets/main.js").write_text("built")
        self.mirror = self.root / "mirror"
        self.note(self.archive({"electron": (0o755, "#!/bin/sh\necho v9.9.9\n"), "version": (0o644, "9.9.9"),
                                "resources/default_app.asar": (0o644, "asar"), "also": (stat.S_IFLNK | 0o777, "electron")}))

    def run_tool(self, what, **env):
        return subprocess.run([sys.executable, str(TOOL), what, "--root", str(self.root)], capture_output=True, text=True,
                              env={**os.environ, "ELECTRON_MIRROR": self.mirror.as_uri() + "/", **env}, timeout=60)

    def archive(self, files: dict) -> str:
        """An Electron zip on a mirror, as its release would hold it; returns its sha256."""
        path = self.mirror / "v9.9.9" / f"electron-v9.9.9-linux-{ARCH}.zip"
        path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(path, "w") as z:
            for name, (mode, text) in files.items():
                item = zipfile.ZipInfo(name)
                item.create_system, item.external_attr = 3, (mode if mode > 0o777 else stat.S_IFREG | mode) << 16
                z.writestr(item, text)
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def note(self, sha: str):
        source = self.run_tool("hash").stdout.strip()
        (self.app / "prebuilt/BUILD.json").write_text(json.dumps(
            {"version": "9.9.9", "source": source, "electron": {"version": "9.9.9", "sha256": {ARCH: sha}}}))

    def test_the_interface_a_release_carries_is_used_only_for_the_source_it_was_built_from(self):
        self.assertEqual(self.run_tool("check").returncode, 0)
        self.assertEqual(self.run_tool("use").returncode, 0)
        self.assertEqual((self.app / "dist/assets/main.js").read_text(), "built")
        # what the build does not read changes nothing: what is installed, what was built, your editor's own files
        (self.app / "node_modules/x").mkdir(parents=True)
        (self.app / "node_modules/x/index.js").write_text("x")
        (self.app / "src/.main.tsx.swp").write_text("x")
        os.utime(self.app / "src/main.tsx", (1, 1))
        self.assertEqual(self.run_tool("check").returncode, 0)
        # one changed line of source, and it is no longer this interface: not used, and what the window has stays
        (self.app / "dist/assets/main.js").write_text("built here, by Node")
        (self.app / "src/components/A.tsx").write_text("A, changed")
        self.assertEqual((self.run_tool("check").returncode, self.run_tool("use").returncode), (1, 1))
        self.assertEqual((self.app / "dist/assets/main.js").read_text(), "built here, by Node")
        (self.app / "src/components/A.tsx").write_text("A")
        (self.app / "src/New.tsx").write_text("new")   # a new file counts too
        self.assertEqual(self.run_tool("check").returncode, 1)
        (self.app / "src/New.tsx").unlink()
        self.assertEqual(self.run_tool("use").returncode, 0)   # back at the release: its interface again
        self.assertEqual((self.app / "dist/assets/main.js").read_text(), "built")
        shutil.rmtree(self.app / "prebuilt")                   # a checkout that carries none builds with Node
        self.assertEqual(self.run_tool("check").returncode, 1)

    def test_electron_is_one_zip_and_it_must_be_the_one_written_down(self):
        home = self.app / "node_modules/electron"
        self.note("0" * 64)                                     # a mirror that serves something else
        r = self.run_tool("electron")
        self.assertEqual((r.returncode, (home / "dist").exists()), (1, False), r.stderr)
        self.assertIn("不一样", r.stderr)
        self.note(hashlib.sha256((self.mirror / f"v9.9.9/electron-v9.9.9-linux-{ARCH}.zip").read_bytes()).hexdigest())
        r = self.run_tool("electron")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(subprocess.run([home / "dist/electron"], capture_output=True, text=True).stdout, "v9.9.9\n")  # a program
        self.assertFalse(os.access(home / "dist/version", os.X_OK))
        self.assertEqual(os.readlink(home / "dist/also"), "electron")
        self.assertEqual(sorted(p.name for p in home.iterdir()), ["dist"])   # nothing half-downloaded left behind
        shutil.rmtree(self.mirror)                              # already there: nothing is downloaded again
        self.assertEqual(self.run_tool("electron").returncode, 0)
        (home / "dist/version").write_text("9.9.8")             # an older one is replaced, and that needs the download
        r = self.run_tool("electron")
        self.assertEqual((r.returncode, (home / "dist/version").read_text()), (1, "9.9.8"), r.stderr)

    def test_a_zip_cannot_write_outside_its_own_folder(self):
        self.note(self.archive({"version": (0o644, "9.9.9"), "../../../escaped": (0o644, "x")}))
        r = self.run_tool("electron")
        self.assertEqual((r.returncode, (self.app / "escaped").exists(), (self.app / "node_modules/electron/dist").exists()),
                         (1, False, False), r.stderr)

    @unittest.skipUnless((tests.ROOT / "app/prebuilt/BUILD.json").exists(), "this checkout carries no built interface")
    def test_what_this_checkout_carries_says_which_electron_it_needs(self):
        built = json.loads((tests.ROOT / "app/prebuilt/BUILD.json").read_text())
        lock = json.loads((tests.ROOT / "app/package-lock.json").read_text())["packages"]["node_modules/electron"]["version"]
        if subprocess.run([sys.executable, str(TOOL), "check"]).returncode == 0:   # (a stale one is simply not used)
            self.assertEqual(built["electron"]["version"], lock)
            self.assertEqual(built["version"], json.loads((tests.ROOT / "app/package.json").read_text())["version"])
        self.assertTrue({"x64", "arm64"} <= set(built["electron"]["sha256"]), built["electron"])
        self.assertTrue((tests.ROOT / "app/prebuilt/index.html").exists())
