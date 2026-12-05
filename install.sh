#!/usr/bin/env bash
# Install Principal, or bring an install up to date after `git pull` (./install.sh --update; the APP's
# "update" button runs that). Linux, no sudo: everything goes into this folder and your home directory.
#
#   Python 3.12 environment for the core   .venv/        (made with uv)
#   The window: Electron and the interface app/node_modules/electron/dist, app/dist
#   Menu entry and icon                    ~/.local/share/applications, ~/.local/share/icons
#
# A release carries its interface already built (app/prebuilt/, see tools/prebuilt.py), so installing or updating
# one needs no Node: Electron is downloaded as one zip and checked against the sha256 the release wrote down.
# Only a checkout whose interface source differs from what was built (between releases, or after you edit app/src)
# builds it here, with Node 22: the one on PATH if it is >= 22.12, else one downloaded to ~/.local/opt/.
#
# Behind a proxy or in China: export https_proxy=... first; ELECTRON_MIRROR / NODE_MIRROR choose mirrors
# (for example https://npmmirror.com/mirrors/electron/ and https://npmmirror.com/mirrors/node).
set -euo pipefail
cd "$(dirname "$0")"
DIR="$(pwd)"
UPDATE=0
[[ "${1:-}" == "--update" ]] && UPDATE=1
NODE_VERSION=22.23.3
STATE="$DIR/data/.install-state"

say() { printf '\033[1m· %s\033[0m\n' "$*"; }
die() { printf '\033[31m✗ %s\033[0m\n' "$*" >&2; exit 1; }
hash_of() { sha256sum "$1" | cut -c1-16; }
remembered() { grep -s "^$1=" "$STATE" | cut -d= -f2 || true; }

[[ "$(uname -s)" == Linux ]] || die "Principal 目前只支持 Linux。"
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"  # where uv installs itself; a desktop launch may lack it
mkdir -p data

# ---- core: Python 3.12 ----
command -v uv >/dev/null || die "需要 uv（Python 环境工具）。安装：curl -LsSf https://astral.sh/uv/install.sh | sh ，然后重新打开终端。"
if [[ ! -x .venv/bin/python ]]; then
  say "创建 Python 3.12 环境"
  uv venv -q .venv --python 3.12
fi
say "安装 Python 依赖"
uv pip install -q --python .venv/bin/python -r core/requirements.txt

# ---- window: the interface this release was built with, or Node 22 to build it here ----
if .venv/bin/python tools/prebuilt.py check; then
  say "使用这一版自带的界面（不需要 Node）"
  .venv/bin/python tools/prebuilt.py use
  .venv/bin/python tools/prebuilt.py electron || die "Electron 没有装好，原因见上面。"
  # Electron alone is not what `npm ci` would have installed: say so, for the day the interface is built here
  [[ -f app/node_modules/.package-lock.json ]] || printf 'lock=prebuilt\n' > "$STATE"
else
node_ok() { command -v node >/dev/null && node -e 'const [a,b]=process.versions.node.split(".").map(Number);process.exit(a>22||a==22&&b>=12?0:1)'; }
if ! node_ok; then
  for d in "$HOME"/.local/opt/node-v22*-linux-x64/bin; do [[ -x "$d/node" ]] && export PATH="$d:$PATH"; done
fi
if ! node_ok; then
  arch=$(uname -m); [[ "$arch" == x86_64 ]] && arch=x64; [[ "$arch" == aarch64 ]] && arch=arm64
  name="node-v$NODE_VERSION-linux-$arch"
  say "下载 Node $NODE_VERSION 到 ~/.local/opt（只用来构建界面，不影响系统的 Node）"
  mkdir -p "$HOME/.local/opt"
  curl -fL --progress-bar "${NODE_MIRROR:-https://nodejs.org/dist}/v$NODE_VERSION/$name.tar.xz" | tar -xJ -C "$HOME/.local/opt" \
    || die "下载 Node 失败。设置代理（export https_proxy=…）或 NODE_MIRROR 后重试。"
  export PATH="$HOME/.local/opt/$name/bin:$PATH"
fi
cd app
lock=$(hash_of package-lock.json)
seen=$(remembered lock)
[[ -z "$seen" && -x node_modules/electron/dist/electron ]] && seen=$lock  # installed before this script kept notes
if [[ ! -d node_modules || "$seen" != "$lock" ]]; then
  say "安装界面依赖（第一次会下载 Electron，约 100 MB）"
  npm ci --no-audit --no-fund --loglevel=error
  node node_modules/electron/install.js
fi
say "构建界面"
npm run -s build >/dev/null
cd "$DIR"
printf 'lock=%s\n' "$lock" > "$STATE"
fi

# ---- menu entry ----
if [[ $UPDATE == 0 ]]; then
  say "添加到应用菜单"
  for s in 16 24 32 48 128 256 512; do
    install -Dm644 "assets/brand/principal-$s.png" "$HOME/.local/share/icons/hicolor/${s}x${s}/apps/principal.png"
  done
  mkdir -p "$HOME/.local/share/applications"
  cat > "$HOME/.local/share/applications/principal.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Principal
Comment=One principal. Many agents.
Exec=$DIR/principal.sh
Icon=principal
Terminal=false
Categories=Utility;
StartupWMClass=principal
EOF
  command -v update-desktop-database >/dev/null && update-desktop-database -q "$HOME/.local/share/applications" || true
fi

say "完成。$( [[ $UPDATE == 1 ]] && echo '重启 Principal 后生效。' || echo '在应用菜单里打开 Principal，或运行 ./principal.sh')"
