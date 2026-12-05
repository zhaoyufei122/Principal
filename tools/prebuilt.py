#!/usr/bin/env python3
"""The window without Node: a release carries its built interface in app/prebuilt/, and Electron is one zip.

    tools/prebuilt.py make       for whoever makes a release (needs Node): build the interface into app/prebuilt/
    tools/prebuilt.py check      exit 0 when app/prebuilt/ was built from exactly the interface source in this checkout
    tools/prebuilt.py use        app/prebuilt/ becomes app/dist/, which is what the window loads
    tools/prebuilt.py electron   make sure the pinned Electron is in app/node_modules/electron/dist/

install.sh runs check, use and electron: a release installs and updates with no Node on the machine. Between
releases, or once you change app/src, the source no longer matches what was built, check says no, and install.sh
builds with Node as before. So a stale app/prebuilt/ is never shown: at worst it is not used.

Electron comes from its GitHub release, or from ELECTRON_MIRROR (the variable npm's own installer reads, for example
https://npmmirror.com/mirrors/electron/), and is checked against the sha256 written down when the release was made.

Standard library only: this runs before anything is installed.
"""

import argparse
import hashlib
import json
import os
import platform
import shutil
import stat
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NOTE = "BUILD.json"   # in app/prebuilt/ (and, copied with it, in app/dist/): what was built from what
OFFICIAL = "https://github.com/electron/electron/releases/download/"
ARCH = {"x86_64": "x64", "aarch64": "arm64", "armv7l": "armv7l"}
SETTINGS = {".html", ".json", ".js", ".cjs", ".mjs", ".ts"}   # index.html, package-lock.json, vite.config.ts, ...
LICENCES = "THIRD_PARTY_LICENSES.txt"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def source_files(app: Path) -> list[Path]:
    """What the build reads: the pages, package and build settings at the top of app/, and all of app/src/."""
    top = [p for p in app.iterdir() if p.is_file() and p.suffix in SETTINGS]
    deep = [p for d in ("src", "public") if (app / d).is_dir() for p in (app / d).rglob("*") if p.is_file()]
    return sorted(p for p in top + deep if not any(part.startswith(".") for part in p.relative_to(app).parts))


def source_hash(app: Path) -> str:
    """One hash of the interface source: names and contents, nothing else (not dates, not permissions)."""
    h = hashlib.sha256()
    for p in source_files(app):
        h.update(f"{p.relative_to(app).as_posix()}\0{sha256(p)}\n".encode())
    return h.hexdigest()


def note(folder: Path) -> dict:
    try:
        return json.loads((folder / NOTE).read_text())
    except (OSError, ValueError):
        return {}


def matches(app: Path) -> bool:
    built = note(app / "prebuilt")
    return bool(built.get("source")) and (app / "prebuilt/index.html").is_file() and built["source"] == source_hash(app)


def replace(src: Path, dest: Path):
    """dest becomes a copy of src; never left half-copied where the window would load it."""
    fresh, old = dest.with_name(dest.name + ".new"), dest.with_name(dest.name + ".old")
    for leftover in (fresh, old):
        shutil.rmtree(leftover, ignore_errors=True)
    shutil.copytree(src, fresh, symlinks=True)
    if dest.exists():
        dest.rename(old)
    fresh.rename(dest)
    shutil.rmtree(old, ignore_errors=True)


def licences(app: Path) -> str:
    """The licence texts of what the built interface is made of: every package the lock file does not mark as
    used for building only. A copy of their code is in app/prebuilt/, so their notices travel with it."""
    lock = json.loads((app / "package-lock.json").read_text())["packages"]
    out = ["The built interface in this folder contains code from the packages below, each under its own licence.",
           "(Electron is not in this folder: its licences are in the archive it is downloaded as.)", ""]
    for path in sorted(p for p, meta in lock.items() if p.startswith("node_modules/") and not meta.get("dev")):
        folder = app / path
        if not folder.is_dir():
            continue  # optional, for another system
        text = next((f.read_text(errors="replace").strip() for f in sorted(folder.iterdir()) if f.is_file()
                     and f.name.lower().split(".")[0].split("-")[0] in ("license", "licence", "copying")), "")
        out += ["=" * 78, f"{path.split('node_modules/')[-1]} {lock[path].get('version', '')}  ({lock[path].get('license', 'see below')})",
                "=" * 78, text or "(the package carries no licence file; the licence named above applies)", ""]
    return "\n".join(out)


def make(app: Path) -> int:
    lock = json.loads((app / "package-lock.json").read_text())["packages"]["node_modules/electron"]["version"]
    try:
        have = json.loads((app / "node_modules/electron/package.json").read_text())["version"]
        sums = json.loads((app / "node_modules/electron/checksums.json").read_text())
    except (OSError, ValueError):
        have, sums = None, {}
    if have != lock:
        print(f"app/node_modules has Electron {have}, package-lock.json says {lock}: run `npm ci` in app/ first", file=sys.stderr)
        return 1
    if subprocess.run(["npm", "run", "-s", "build"], cwd=app).returncode != 0:
        return 1
    pinned = {arch: sums[name] for arch in ARCH.values() if (name := f"electron-v{lock}-linux-{arch}.zip") in sums}
    built = {"version": json.loads((app / "package.json").read_text())["version"], "source": source_hash(app),
             "electron": {"version": lock, "sha256": pinned}}
    (app / "dist" / NOTE).write_text(json.dumps(built, indent=2) + "\n")
    (app / "dist" / LICENCES).write_text(licences(app))
    replace(app / "dist", app / "prebuilt")
    size = sum(p.stat().st_size for p in (app / "prebuilt").rglob("*") if p.is_file())
    print(f"app/prebuilt/: version {built['version']}, {size / 1e6:.1f} MB, Electron {lock} for {', '.join(pinned)}")
    return 0


def use(app: Path) -> int:
    if not matches(app):
        print("app/prebuilt/ was not built from this source", file=sys.stderr)
        return 1
    replace(app / "prebuilt", app / "dist")   # always: a few MB, and what is in app/dist/ may be anybody's build
    return 0


def unzip(archive: Path, dest: Path):
    """Extract keeping what a plain zipfile.extractall drops: which files are programs, and links."""
    base = dest.resolve()
    with zipfile.ZipFile(archive) as z:
        for item in z.infolist():
            target = (dest / item.filename).resolve()
            if target != base and base not in target.parents:
                raise ValueError(f"{item.filename} would land outside {dest}")
            mode = item.external_attr >> 16
            if item.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            if stat.S_ISLNK(mode):
                os.symlink(z.read(item).decode(), target)
                continue
            with z.open(item) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)
            if mode & 0o777:
                target.chmod(mode & 0o777)


def electron(app: Path) -> int:
    pin = note(app / "prebuilt").get("electron") or {}
    version, home = pin.get("version"), app / "node_modules/electron"
    if not version:
        print("app/prebuilt/ does not say which Electron it needs", file=sys.stderr)
        return 1
    try:
        if (home / "dist/version").read_text().strip() == version and os.access(home / "dist/electron", os.X_OK):
            return 0
    except OSError:
        pass
    arch = ARCH.get(platform.machine(), platform.machine())
    want = (pin.get("sha256") or {}).get(arch)
    if not want:
        print(f"no Electron {version} is written down for this kind of machine ({arch}): install Node and rerun", file=sys.stderr)
        return 1
    name = f"electron-v{version}-linux-{arch}.zip"
    mirror = os.environ.get("ELECTRON_MIRROR") or OFFICIAL
    url = f"{mirror.rstrip('/')}/v{version}/{name}"
    home.mkdir(parents=True, exist_ok=True)
    archive, fresh = home / (name + ".part"), home / "dist.new"
    try:
        print(f"下载 Electron {version}（约 120 MB）：{url}", flush=True)
        got = subprocess.run(["curl", "-fL", "--progress-bar", "--retry", "2", "-o", str(archive), url]).returncode
        if got != 0:
            print("下载 Electron 失败。设置代理（export https_proxy=…），或者换镜像后重试：\n"
                  "  ELECTRON_MIRROR=https://npmmirror.com/mirrors/electron/ ./install.sh", file=sys.stderr)
            return 1
        if (have := sha256(archive)) != want:
            print(f"下载到的 Electron 和发布时记下的不一样（sha256 {have[:16]}…，应为 {want[:16]}…），没有使用。"
                  "换一个镜像或者去掉 ELECTRON_MIRROR 再试。", file=sys.stderr)
            return 1
        shutil.rmtree(fresh, ignore_errors=True)
        try:
            unzip(archive, fresh)
        except (ValueError, OSError, zipfile.BadZipFile) as e:
            print(f"Electron 的压缩包解不开：{e}", file=sys.stderr)
            return 1
        old = home / "dist.old"
        shutil.rmtree(old, ignore_errors=True)
        if (home / "dist").exists():
            (home / "dist").rename(old)
        fresh.rename(home / "dist")
        shutil.rmtree(old, ignore_errors=True)
        return 0
    finally:
        archive.unlink(missing_ok=True)
        shutil.rmtree(fresh, ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("what", choices=["make", "check", "use", "electron", "hash"])
    ap.add_argument("--root", default=str(ROOT), help="the checkout (default: the one this file is in)")
    args = ap.parse_args()
    app = Path(args.root) / "app"
    if args.what == "hash":
        print(source_hash(app))
        return 0
    if args.what == "check":
        return 0 if matches(app) else 1
    return {"make": make, "use": use, "electron": electron}[args.what](app)


if __name__ == "__main__":
    sys.exit(main())
