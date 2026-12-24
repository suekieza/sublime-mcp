#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ -n "${PYTHON:-}" ]; then
    "$PYTHON" scripts/runtime_check.py "${1:-menu}"
    exec "$PYTHON" scripts/install_assistant.py "$@"
fi
for runtime in .venv/bin/python python3 python3.14 python3.13 python3.12 python3.11 python; do
    if "$runtime" scripts/runtime_check.py "${1:-menu}" >/dev/null 2>&1; then
        exec "$runtime" scripts/install_assistant.py "$@"
    fi
done
echo "Install Python 3.11+ with venv, pip and Tk, or set PYTHON to its executable." >&2
if [ -d wheelhouse ]; then echo "Python must match the offline wheels." >&2; fi
exit 1
