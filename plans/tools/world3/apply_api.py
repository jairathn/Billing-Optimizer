"""Apply the owner's rules for codes not pursued from any payer (77600 since Dec 1, 96904 since Dec 2) to a private store
copy the way the app does on the server, one code after the other: the Write-off policy page's 'See what it lets go'
(GET /api/hide/preview, payer '*', the code), then 'Stop pursuing code ...' (POST /api/hide with the owner's words, the
count typed back and the owner's password), through the app itself (FastAPI's test client over the copy; no lifespan, so
no scheduler and no feed). A try without the owner's password first must be refused (403).

Prints counts, dollars and HTTP status codes only: no value read from the store. The passwords are random and never shown.

Usage: python3 -I -B apply_api.py TREE DB PRIVATE_DIR [CODES], CODES a comma list (default 77600,96904)
"""
import json
import os
import secrets
import sys

tree, db, priv = sys.argv[1], sys.argv[2], sys.argv[3]
CODES = (sys.argv[4] if len(sys.argv) > 4 else "77600,96904").split(",")
for k in list(os.environ):
    if k == "ANTHROPIC_BASE_URL" or k.startswith(("SRFAX_", "DROPBOX_", "TRIZETTO_", "SMTP_", "MODMED_", "VERCEL", "REMITWATCH_")):
        del os.environ[k]
PW, OWNER = secrets.token_urlsafe(18), secrets.token_urlsafe(18)
tmp = os.path.join(priv, "tmp")
os.environ.update(REMITWATCH_MODE="server", REMITWATCH_DB=db, REMITWATCH_USER="owner", REMITWATCH_PASSWORD=PW, REMITWATCH_OWNER_PASSWORD=OWNER,
                  TMPDIR=tmp, REMITWATCH_TMP=tmp, SQLITE_TMPDIR=tmp, REMITWATCH_EMA_LEDGER=os.path.join(priv, "ema_ledger.sqlite"),
                  REMITWATCH_ARCHIVE_DIR=os.path.join(priv, "archive"), REMITWATCH_DATA_DIR=os.path.join(priv, "data"))
sys.path.insert(0, tree)
sys.dont_write_bytecode = True
import base64  # noqa: E402

from fastapi.testclient import TestClient  # noqa: E402

import remitwatch.api as api  # noqa: E402

assert api.DB_PATH == db and api.OWNER_PASSWORD == OWNER and api.USERNAME == "owner"
c = TestClient(api.app)
auth = {"Authorization": "Basic " + base64.b64encode(f"owner:{PW}".encode()).decode()}
xhr = dict(auth, **{"X-Requested-With": "remitwatch"})
WORDS = {"77600": "Not pursued from any payer: the owner's rule of Dec 1, 2026.",
         "96904": "Not pursued from any payer: the owner's rule of Dec 2, 2026."}

for code in CODES:
    p = c.get("/api/hide/preview", params={"payer_group": "*", "code": code}, headers=auth)
    print(code, "preview:", p.status_code, json.dumps({k: p.json().get(k) for k in ("n", "cents", "in_window_n", "in_window_cents",
                                                                                     "in_flight_n", "claims", "owner", "every_payer")}))
    pv = p.json()
    assert p.status_code == 200, p.status_code
    body = {"payer_group": "*", "code": code, "note": WORDS[code], "confirm": pv["n"]}
    r = c.post("/api/hide", json=body, headers=xhr)
    print(code, "without the owner's password:", r.status_code)
    r = c.post("/api/hide", json=dict(body, confirm=pv["n"] + 1), headers=dict(xhr, **{api.OWNER_HEADER: OWNER}))
    print(code, "with a count that is not the preview's:", r.status_code)
    r = c.post("/api/hide", json=body, headers=dict(xhr, **{api.OWNER_HEADER: OWNER}))
    print(code, "with the owner's password:", r.status_code, json.dumps({k: v for k, v in r.json().items() if k in ("ok", "hidden", "left_out")}))
rules = c.get("/api/hide", headers=auth).json().get("rules") or []
print("hidden list:", json.dumps([{k: x.get(k) for k in ("label", "n", "cents", "every_payer")} for x in rules]))
b = c.get("/api/brief", headers=auth).json().get("owner_rule") or {}
print("today's line:", json.dumps({k: b.get(k) for k in ("n", "cents", "parts_n", "parts_cents", "words")}))
