"""Private: build the word lists for the release's privacy scan from the private copy (the store and EMA's reports).
Reads $RW_PRIV/world/audit/world.sqlite and $RW_PRIV/world/reports/* (plans/tools/world/README.md builds them); writes
$RW_PRIV/words/{core,soft,names,ids_*}.txt and core_origin.json (mode 600). Prints counts only, never a value.
usage: RW_PRIV=<mode-700 private folder> python3 -I -B words_build.py"""
import csv, glob, os, re, sqlite3, sys
from urllib.parse import urlparse
import openpyxl
P = os.environ["RW_PRIV"]
W = P + "/words"
os.umask(0o077)
os.makedirs(W, mode=0o700, exist_ok=True)
c = sqlite3.connect(f"file:{P}/world/audit/world.sqlite?mode=ro", uri=True)
class LSet(set):
    """A set that remembers the source label of each word (ORIGIN), set by the caller's LABEL."""
    def add(self, w):
        ORIGIN.setdefault(w, set()).add(LABEL[0]); super().add(w)
    def update(self, ws):
        ws = list(ws)
        for w in ws: ORIGIN.setdefault(w, set()).add(LABEL[0])
        super().update(ws)
ORIGIN, LABEL = {}, ['?']
core, soft, names, ids = LSet(), set(), set(), {}

def col(q):
    try: return [r[0] for r in c.execute(q) if r[0] not in (None, "")]
    except sqlite3.Error as e:
        print("query failed:", type(e).__name__); return []

def person(first, last, bucket=core, also_last=True):
    first, last = (first or "").strip(), (last or "").strip()
    first = first.split()[0] if first.split() else ""
    if len(re.sub(r"[^A-Za-z]", "", first)) < 2 or len(re.sub(r"[^A-Za-z]", "", last)) < 2: return
    for f, l in ((first, last), (first.upper(), last.upper()), (first.title(), last.title())):
        bucket.update({f"{f} {l}", f"{l}, {f}", f"{l} {f}", f"{l},{f}"})
    if also_last: soft.update({last, last.upper(), last.title()})

def person_text(s, bucket=core, also_last=True):
    s = (s or "").strip()
    if not s: return
    if "," in s:
        last, first = s.split(",", 1); person(first, last, bucket, also_last)
    else:
        t = s.split()
        if len(t) >= 2: person(t[0], t[-1], bucket, also_last)

def add_ids(kind, vals, minlen=6):
    s = ids.setdefault(kind, set())
    for v in vals:
        v = str(v).strip().upper()
        if len(v) < minlen or len(set(v)) == 1: continue
        s.add(v)

# the practice (835 payee), its bank, its trading-partner ids
LABEL[0] = 'payee_name'
for v in col("select distinct payee_name from transactions"): core.update({v.strip(), v.strip().title()})
for q in ("payee_npi", "payee_tin", "payee_id", "payee_bank_routing", "payee_account", "isa_receiver", "gs_receiver", "receiver_id"):
    LABEL[0] = q
    for v in col(f"select distinct {q} from transactions"):
        v = str(v).strip()
        if len(v) >= 5: core.add(v)
LABEL[0] = "payee_other_ids"
for v in col("select distinct payee_other_ids from transactions"):
    for t in re.findall(r"[A-Za-z0-9]{5,}", str(v)): core.add(t)
LABEL[0] = "payee_address"
for v in col("select distinct payee_address from transactions"): core.update({v.strip(), v.strip().title()})
for v in col("select distinct payee_city from transactions"): soft.update({v.strip(), v.strip().title()})
for v in col("select distinct payee_zip from transactions"):
    v = str(v).strip(); soft.add(v); soft.add(v[:5])
# clinicians and staff
LABEL[0] = "npi"
for q in ("select distinct npi from providers", "select distinct rendering_provider_npi from claims", "select distinct billing_npi from claims_837",
          "select distinct rendering_npi from claims_837", "select distinct npi from provider_tiers", "select distinct rendering_provider_npi from findings",
          "select distinct provider_id from provider_roster"):
    for v in col(q):
        v = str(v).strip()
        if re.fullmatch(r"\d{10}", v): core.add(v)
for q in ("select distinct name from providers", "select distinct name from provider_roster", "select distinct ema_name from provider_roster",
          "select distinct name from provider_tiers", "select distinct provider from ema_rows", "select distinct referring_provider from ema_rows",
          "select distinct rendering_provider_name from claims"):
    LABEL[0] = q.split()[2] + "@" + q.split()[-1]
    for v in col(q): person_text(v)
LABEL[0] = "rendering_first_last"
for f, l in c.execute("select distinct rendering_provider_first, rendering_provider_last from claims where rendering_provider_last is not null"):
    person(f, l)
# patients (names as first-last pairs for the name scanner; ids for the token scanner)
for f, l in c.execute("select distinct patient_first, patient_last from claims where patient_last is not null"):
    if f and l: names.add((f.strip().upper().split()[0] if f.strip() else "", l.strip().upper()))
for f, l in c.execute("select distinct corrected_patient_first, corrected_patient_last from claims where corrected_patient_last is not null"):
    if f and l: names.add((f.strip().upper().split()[0] if f.strip() else "", l.strip().upper()))
for v in col("select distinct patient_name from ema_ar"):
    if "," in v:
        l, f = v.split(",", 1); f = f.strip().split()
        if f: names.add((f[0].upper(), l.strip().upper()))
add_ids("claim_pcn", col("select distinct patient_control_number from claims"))
add_ids("claim_payer_no", col("select distinct payer_claim_control_number from claims"))
add_ids("member", col("select distinct patient_id from claims"))
add_ids("member", col("select distinct subscriber_id from claims_837"))
add_ids("check", col("select distinct trace_number from transactions"))
add_ids("check", col("select distinct check_no from ema_checks"))
add_ids("ema_link", col("select distinct link from ema_ar"), minlen=5)
# EMA's reports: staff, links (the EMA address), MRNs, checks, claim numbers, patient names
hosts = set()
def report_row(r):
    for k in ("Primary Biller", "Primary Provider", "Attendee Name", "Bill Assignee", "Claim Assignee"):
        LABEL[0] = "report:" + k
        person_text(r.get(k))
    u = (r.get("Claim Link") or "").strip()
    if u:
        try:
            pu = urlparse(u)
            if pu.hostname: hosts.add(pu.hostname)
            add_ids("ema_link", re.findall(r"\d{5,}", pu.path + "?" + (pu.query or "")), minlen=5)
        except ValueError: pass
    add_ids("mrn", [r.get("Patient MRN")], minlen=4)
    add_ids("check", [r.get("Check Number")])
    add_ids("claim_payer_no", [r.get("Payer Claim Control Number")])
    add_ids("ar_claim", [r.get("A/R Claim ID")], minlen=5)
    v = (r.get("Patient Name") or "").strip()
    if "," in v:
        l, f = v.split(",", 1); f = f.strip().split()
        if f: names.add((f[0].upper(), l.strip().upper()))
    elif len(v.split()) >= 2:
        t = v.split(); names.add((t[0].upper(), t[-1].upper()))
rows = 0
for p in sorted(glob.glob(P + "/world/reports/*")):
    if p.endswith(".xlsx"):
        wb = openpyxl.load_workbook(p, read_only=True); ws = wb.worksheets[0]
        it = ws.iter_rows(values_only=True); hdr = [str(h or "") for h in next(it)]
        for row in it:
            report_row({h: ("" if v is None else str(v)) for h, v in zip(hdr, row)}); rows += 1
    else:
        with open(p, newline="", encoding="utf-8-sig", errors="replace") as fh:
            for r in csv.DictReader(fh): report_row(r); rows += 1
LABEL[0] = 'ema_host'
for h in hosts:
    core.add(h)
    parts = h.split(".")
    if len(parts) > 2: core.add(parts[0])           # the practice's own sub-name at EMA
core = {w for w in core if len(w) >= 4}
soft = {w for w in soft if len(w) >= 3} - core
def write(name, words):
    with open(f"{W}/{name}", "w", encoding="utf-8") as f:
        for w in sorted(words): f.write(w + "\n")
    os.chmod(f"{W}/{name}", 0o600)
write("core.txt", core); write("soft.txt", soft)
import json
with open(W + "/core_origin.json", "w") as fh: json.dump({i + 1: sorted(ORIGIN.get(w, [])) for i, w in enumerate(sorted(core))}, fh)
os.chmod(W + "/core_origin.json", 0o600)
write("names.txt", {f"{a}\t{b}" for a, b in names if len(re.sub(r'[^A-Z]', '', a)) >= 2 and len(re.sub(r'[^A-Z]', '', b)) >= 2})
for k, s in ids.items(): write(f"ids_{k}.txt", s)
print("report rows read", rows, "| core", len(core), "| soft", len(soft), "| patient names", len(names), "| ema hosts", len(hosts),
      "| ids", {k: len(v) for k, v in ids.items()})
