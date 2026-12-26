#!/bin/sh
set -eu
umask 077
cd "$(dirname "$0")"
# Keep dependencies outside both the checkout and the data folder.
envdir="$HOME/.local/share/chickadee/env"
python3 -I - <<'PY'
from pathlib import Path
import os, sys
if sys.version_info < (3, 10):
    sys.exit("Install Python 3.10 or newer, then rerun setup.")
base = Path.home()/'.local/share/chickadee'
if any((p/'.git').exists() for p in (base.resolve(), *base.resolve().parents)):
    sys.exit("Keep the installation outside git.")
if base.is_symlink() or (base/'env').is_symlink():
    sys.exit("Unexpected link in install path.")
base.mkdir(mode=0o700, parents=True, exist_ok=True)
if base.stat().st_uid != os.getuid() or base.stat().st_mode & 0o077:
    sys.exit("Chickadee needs an owner-only install directory.")
PY
if [ ! -x "$envdir/bin/python" ]; then
    python3 -I -m venv "$envdir"
fi
"$envdir/bin/python" -I -m pip --isolated install --disable-pip-version-check --only-binary=:all: -r requirements.txt
"$envdir/bin/python" -I -B manage.py setup "$@"
