#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
    python3 -c 'import sys; assert sys.version_info >= (3,11), "Install Python 3.11+ (3.12 recommended)"'
    python3 -m venv .venv
fi
if ! cmp -s requirements.lock .venv/harbor-installed.lock; then
    .venv/bin/python -m pip install --require-hashes -r requirements.lock
    cp requirements.lock .venv/harbor-installed.lock
fi
exec .venv/bin/python start.py "$@"
