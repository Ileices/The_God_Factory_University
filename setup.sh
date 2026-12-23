#!/usr/bin/env bash
# Prepares the University (macOS, Linux). Finds the right Python by itself.
cd "$(dirname "$0")" || exit 1
PY=""
for c in python3 python python3.11 python3.12 python3.13 python3.10 python3.14 /opt/homebrew/bin/python3 /usr/local/bin/python3; do
    if "$c" -c 'import sys; sys.exit(sys.version_info < (3, 8))' 2>/dev/null; then PY="$c"; break; fi
done
code=3
if [ -n "$PY" ]; then "$PY" scripts/python_env.py setup; code=$?; fi
if [ "$code" -eq 3 ]; then
    echo "The University needs Python 3.10 to 3.14:"
    echo "  macOS:  brew install python@3.11"
    echo "  Ubuntu: sudo apt install python3 python3-venv"
    echo "  Fedora: sudo dnf install python3"
fi
exit "$code"
