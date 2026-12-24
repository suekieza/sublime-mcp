#!/bin/sh
set -eu
cd "$(dirname "$0")"
exec "${PYTHON:-python3.13}" scripts/install_assistant.py "$@"
