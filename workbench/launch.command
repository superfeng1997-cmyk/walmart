#!/bin/sh
set -eu
unset CDPATH
cd "$(dirname "$0")"
export PYTHONUTF8=1

find_python() {
    # Finder may not inherit a shell's PATH. Prefer a current python.org installer on macOS.
    if [ "$(uname -s)" = Darwin ]; then
        for version in 3.14 3.13 3.12 3.11; do
            candidate="/Library/Frameworks/Python.framework/Versions/$version/bin/python3"
            if [ -x "$candidate" ]; then
                printf '%s\n' "$candidate"
                return
            fi
        done
        set -- /opt/homebrew/bin/python3 /usr/local/bin/python3 python3
    else
        set -- python3
    fi
    for candidate in "$@"; do
        if "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
            printf '%s\n' "$candidate"
            return
        fi
    done
    echo "请先从 https://www.python.org/downloads/ 安装 Python 3.11–3.14 标准版。" >&2
    return 1
}

if [ ! -x .venv/bin/python ]; then
    python_bin=$(find_python)
    "$python_bin" -m venv .venv
fi
if ! cmp -s requirements.lock .venv/harbor-installed.lock; then
    .venv/bin/python -m pip install --require-hashes -r requirements.lock
    cp requirements.lock .venv/harbor-installed.lock
fi
if [ "$#" -eq 0 ] && [ "$(uname -s)" = Darwin ]; then
    nohup .venv/bin/python start.py --background </dev/null >/dev/null 2>&1 &
    exit 0
fi
exec .venv/bin/python start.py "$@"
