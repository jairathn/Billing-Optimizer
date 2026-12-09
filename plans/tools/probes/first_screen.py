"""Private: the biller's first screen on a copy (the release's own Worklist route, default order), each item checked
against EMA's evidence. Counts only. usage: python3 -I -B first_screen.py REPO DB LEDGER TMP N"""
import base64, collections, os, sys
# Private: the default Worklist's first N items (Work now, the page's own order, owner's work last), each classed against
# EMA's own reports (what EMA shows open, paid, written off, on the patient), with its flags and its chance in words.
# Aggregates only. usage: python3 -I -B first_screen.py TREE WORLD.sqlite EMA_LEDGER.sqlite TMPDIR N [likely|value]
REPO, DB, LEDGER, TMP, N = sys.argv[1:6]
SORT = sys.argv[6] if len(sys.argv) > 6 else 'likely'
N = int(N)
for k in list(os.environ):
    if k == "ANTHROPIC_BASE_URL" or k.startswith(("SRFAX_", "DROPBOX_", "TRIZETTO_", "SMTP_", "MODMED_", "VERCEL", "REMITWATCH_")):
        del os.environ[k]
os.makedirs(TMP, exist_ok=True)
pw = "a-long-local-password-1"
os.environ.update(REMITWATCH_MODE="server", REMITWATCH_USER="biller", REMITWATCH_DB=DB, REMITWATCH_EMA_LEDGER=LEDGER, REMITWATCH_PASSWORD=pw, TMPDIR=TMP,
                  REMITWATCH_DATA_DIR=os.path.join(TMP, "data"), REMITWATCH_ARCHIVE_DIR=os.path.join(TMP, "archive"))
sys.path.insert(0, REPO)
from fastapi.testclient import TestClient
from remitwatch import api
import sqlite3
c = TestClient(api.app)
h = {"Authorization": "Basic " + base64.b64encode(f"biller:{pw}".encode()).decode()}
r = c.get(f"/api/findings?state=todo&status=all&sort={SORT}&owner_last=1&limit={N}", headers=h)
assert r.status_code == 200, r.status_code
items = r.json()["items"]
W = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
newest = W.execute("SELECT MAX(as_of) FROM ema_ar").fetchone()[0]
verdict = collections.Counter(); money = collections.Counter(); first10 = collections.Counter()
flagc = collections.Counter(); chance10 = collections.Counter(); chance_all = collections.Counter(); first_flag = None
for i, it in enumerate(items):
    fid = it["finding_id"]
    f = W.execute("SELECT signal, state_rule, ema_link, patient_control_number, COALESCE(shortfall_cents,0), payment_date, billed_code, "
                  "payer_group, service_family FROM findings WHERE finding_id=?", (fid,)).fetchone()
    sig, rule, link, pcn, cents, paid_on, code, grp, fam = f
    e = W.execute("SELECT COALESCE(units,1), COALESCE(ins_paid,0), COALESCE(balance,0), last_ins_paid, COALESCE(pat_paid_joined,0) "
                  "FROM ema_lines WHERE link=?", (link,)).fetchone() if link is not None else None
    on_ar = W.execute("SELECT GROUP_CONCAT(DISTINCT party) FROM ema_ar WHERE as_of=? AND (link=? OR claim_id=?)", (newest, link, pcn)).fetchone()[0]
    if fam == "skin_substitute":
        v = "skin substitute"
    elif fam == "radiation":
        v = "radiation" + (" 77600" if code == "77600" else "")
    elif rule in ("bill_patient_denial", "bill_patient"):
        v = "bill the patient: " + ("still on insurance in EMA" if on_ar and "Insurance" in on_ar else "nothing open in EMA" if not on_ar else f"on EMA's A/R as {on_ar}")
    elif e and e[0] == 1 and e[2] <= 0 and e[1] > 0 and e[1] >= cents and e[3] and paid_on and str(e[3]) > str(paid_on):
        v = "EMA shows insurance paid it after the denial, nothing open"
    elif e and e[2] <= 0 and not on_ar:
        v = f"nothing open in EMA ({sig}; insurance paid {'yes' if e[1] > 0 else 'no'}; patient paid {'yes' if e[4] > 0 else 'no'})"
    elif link is None or e is None:
        v = f"no EMA line to check ({sig})"
    elif on_ar and "Insurance" in on_ar:
        v = f"open on EMA's A/R, insurance side ({sig})"
    elif on_ar:
        v = f"on EMA's A/R as {on_ar} ({sig})"
    elif e[2] > 0:
        v = f"EMA line open, not on the newest A/R ({sig})"
    else:
        v = f"other ({sig})"
    fl = ",".join(x["label"] for x in it.get("flags") or [])
    if fl:
        flagc[fl] += 1
        if first_flag is None:
            first_flag = i + 1
        v = "[flagged " + fl + "] " + v
    words = (it.get("likely") or {}).get("words") or "?"
    chance_all[words] += 1
    if i < 10:
        chance10[words] += 1
    verdict[v] += 1; money[v] += cents
    if i < 10:
        first10[v] += 1
print(f"first {len(items)} items of the Worklist sorted {SORT} (Work now, owner's work last), as of the copy; list total {r.json().get('total')}:")
for v, n in verdict.most_common():
    print(f"   {n:3}  ${money[v]/100:>10,.2f}  {v}")
print("first 10:", dict(first10))
print("chance words, first 10:", dict(chance10))
print("chance words, first N:", dict(chance_all))
print("flagged in first N:", dict(flagc), "first flagged at position", first_flag)
