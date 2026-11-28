"""The Work page's questions and the panel's walk in a browser (Playwright through node, tests/ask_page.js) on the invented
store of tests/test_hotfix2_pages (review uiv-f): a bulk question's Yes changes only the rows it named, and nothing when
the ticks changed while it was open; each Undo toast undoes its own change; a plan's step names the panel on its own list
only; Esc after the last row was let go gives the focus to the row now last. Invented data only."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request

import pytest

from tests.test_hotfix2_pages import OWNER, PW, _port, _store

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_a_question_changes_only_what_it_named_and_the_panel_walks_where_it_says(tmp_path, monkeypatch):
    if subprocess.run(["node", "-e", "require('playwright')"], capture_output=True).returncode:
        pytest.skip("needs Playwright for node")
    site = _store(tmp_path, monkeypatch)
    port = _port()
    env = dict(os.environ)
    for k in [k for k in env if k.startswith(("SRFAX_", "DROPBOX_", "TRIZETTO_", "ANTHROPIC_", "MODMED_", "SMTP_"))] + \
            ["REMITWATCH_MODE", "REMITWATCH_SHOW_PHI", "REMITWATCH_SYNC_INTERVAL_MINUTES", "REPORT_TO", "ALERT_WEBHOOK_URL", "REMITWATCH_DB",
             "REMITWATCH_STATE_DIR", "VERCEL", "VERCEL_ENV"]:
        env.pop(k, None)
    env.update(site, REMITWATCH_PASSWORD=PW, REMITWATCH_USER="oda", REMITWATCH_OWNER_PASSWORD=OWNER, PYTHONDONTWRITEBYTECODE="1")
    srv = subprocess.Popen([sys.executable, "-B", "-m", "uvicorn", "remitwatch.api:app", "--host", "127.0.0.1", "--port", str(port),
                            "--log-level", "warning"], cwd=REPO, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        for _ in range(150):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        run = subprocess.run(["node", os.path.join(HERE, "ask_page.js"), str(port), "oda", PW], capture_output=True, text=True, timeout=600)
        out = json.loads(run.stdout.strip().splitlines()[-1])
    finally:
        srv.terminate()
        srv.wait(timeout=10)
    assert run.returncode == 0 and out["fails"] == [], out
