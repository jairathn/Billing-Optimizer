#!/bin/bash
# RemitWatch's test environments (CLAUDE.md, "Tests: four environments"), built once per fresh container:
#   python3 (newest Python) with the pinned libraries, and three venvs under $RW_ENVS (default /root/rw-envs):
#   pinned (newest Python, requirements-dev.txt), py312 (Python 3.12, SQLite 3.45: the AWS image and CI),
#   py311 (Python 3.11.1 from uv, SQLite 3.40.0: Vercel's SQLite).
# Every step may fail on its own and says so: a failed step never stops a session from starting.
E=${RW_ENVS:-/root/rw-envs}
if [ -d Billing-Optimizer ]; then
  cd Billing-Optimizer
  mkdir -p "$E"
  python3 -m pip install -q -r requirements-dev.txt || echo "rw-setup: python3's libraries were not installed"
  { [ -x "$E/pinned/bin/python" ] || python3 -m venv "$E/pinned"; } \
    && "$E/pinned/bin/pip" install -q -r requirements-dev.txt || echo "rw-setup: the pinned venv failed"
  { [ -x "$E/py312/bin/python" ] || /usr/bin/python3.12 -m venv "$E/py312"; } \
    && "$E/py312/bin/pip" install -q -r requirements-dev.txt || echo "rw-setup: the 3.12 venv failed"
  U=$(command -v uv || echo /root/.local/bin/uv)
  "$U" python install 3.11.1 \
    && { [ -x "$E/py311/bin/python" ] || "$("$U" python find 3.11.1)" -m venv "$E/py311"; } \
    && "$E/py311/bin/pip" install -q -r requirements-dev.txt || echo "rw-setup: the 3.11.1 venv failed"
fi
exit 0
