#!/bin/bash
# Launch the Principal desktop APP. It starts the core (secretary + Telegram) and stops it on quit.
# --no-sandbox: Chromium's sandbox helper needs root setup on Ubuntu 24.04 (see README); the APP only
# loads its own local page.
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "$DIR/app/node_modules/electron/dist/electron" --no-sandbox "$DIR/app" "$@"
