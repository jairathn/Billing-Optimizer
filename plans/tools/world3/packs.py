"""Private evidence packs for a sweep: for each finding id, what is on file about its visit, so a person (or a strong
model) can judge whether the item is still work. It reads a measured copy of a world (a store with ema_ledger.sqlite
beside it, kept by measure.sh with KEEP_COPY=1) through the app's own whole-claim view, for the item's bill and for the
same person's other bills within 7 days of the visit (by the 835's name or member id, and by EMA's person key), with
the 837s sent for them to any payer, the item's decision log, people's actions and the A/R notes' fixed facts.

The packs are patient data's neighbours, so they stay private (OUT is made 0700, never in git) and are de-identified as
far as judging allows: dates are days from the item's service day (D+12), claim ids are B1, B2..., and names, member
ids, check and trace numbers, file names and keys are left out, and people's notes keep their words with names masked.
A bill no payer answered is found through its 837s (every submission, by its full claim id), with the lines billed,
and its person through the 837's keyed name with birth date and member id.
With --compact (a fifth argument) a pack keeps every record but says each once, for a judge reading many: the story's
rows that repeat a raw row go (an 835 answer, a Production posting, EMA's weekly row or claim status, an 837 send), a
row's code list goes (its text names each code), a field that is 0 goes, and the same person's other bills keep their
answers, EMA's line totals, statuses, write-offs, notes and balance but not each posting.
usage: python3 -I -B packs.py TREE STORE IDS_FILE OUT [--compact] [--today=YYYY-MM-DD]"""
import datetime as dt
import json
import os
import re
import sqlite3
import sys

tree, store, ids_file, out = sys.argv[1:5]
COMPACT = "--compact" in sys.argv[5:]
# the day the list was built (YYYY-MM-DD): a judge needs it, because DECISIONS rows carry the clock time of the run that
# rebuilt the copy, which can be days after the data's own day
TODAY = next((a.split("=", 1)[1] for a in sys.argv[5:] if a.startswith("--today=")), None)
sys.path.insert(0, tree)
for k in list(os.environ):     # a copy never reaches a live feed
    if k.startswith(("SRFAX_", "DROPBOX_", "TRIZETTO_", "ANTHROPIC_", "SMTP_", "MODMED_")) or k in ("REPORT_TO", "ALERT_WEBHOOK_URL"):
        os.environ.pop(k)
os.environ["REMITWATCH_MODE"] = "server"
os.environ["REMITWATCH_DB"] = store
from remitwatch import api                      # noqa: E402
from remitwatch.detect import bill_of           # noqa: E402
from remitwatch.runlog import Scrubber          # noqa: E402

api.SHOW_PHI = False
DROP = {"patient", "member_id", "patient_last", "patient_first", "patient_middle", "insured_last", "insured_first", "insured_id",
        "patient_id", "subscriber_id", "source_name", "payer_claim_control_number", "check_no", "checks", "trace_key",
        "trace_number", "claim_url", "payer_phone", "payer_url", "rendering_provider_name", "rendering_provider_last",
        "rendering_provider_first", "rendering_provider_npi", "rendering_npi", "billing_npi", "name_key", "mrn_key", "initials",
        "note_hash", "last_note_hash", "person", "person_key", "patient_key", "claim_key", "transaction_key", "line_key",
        "file_sha256", "original_reference_number", "line_control_number", "reference", "mrn", "provider", "referring_provider",
        "row_fingerprint", "bill_item_id", "first_key", "claim_837_key", "line_837_key", "facility", "hin", "pccn", "twin_link",
        "links", "link", "item_key", "auth_number", "prior_auth", "policy_number", "group_number", "rendering_provider_id",
        "tags", "check_tail", "payee_npi", "payee_name", "payee_id", "payee_tax_id", "tax_id", "npi", "line_keys"}
DATE = re.compile(r"\b(20\d\d)-(\d\d)-(\d\d)(?:[T ][0-9:.]+Z?)?\b")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
WORDS = re.compile(r"\b(" + "|".join(MONTHS) + r") (\d{1,2}), (20\d\d)\b")       # the pages' "Mar 3, 2026"
CHECK = re.compile(r"\b(checks?(?: no\.?| number| #)?(?: ending(?: in)?)?:?\s*)\d{3,}\b", re.I)   # a check's digits


def rel(day0: dt.date, m: re.Match) -> str:
    try:
        d = (dt.date(int(m[1]), int(m[2]), int(m[3])) - day0).days
    except ValueError:
        return "D?"
    return "D" if d == 0 else f"D{d:+d}"


def rel_words(day0: dt.date, m: re.Match) -> str:
    try:
        d = (dt.date(int(m[3]), MONTHS.index(m[1]) + 1, int(m[2])) - day0).days
    except ValueError:
        return "D?"
    return "D" if d == 0 else f"D{d:+d}"


SCR = Scrubber()        # learns the store's patient and staff names in main(): a name in people's free text is masked
FREE = {"note", "notes", "auto_note"}       # text people wrote (the app's own sentences name payers, never patients)
IDKEY = re.compile(r"\d{5,}|^(?=[A-Z0-9]*\d)[A-Z0-9]{6,}$")      # a key that is an id (a claim number, an EMA claim id)


class Masker:
    def __init__(self, day0: dt.date):
        self.day0, self.ids, self.nb, self.nn = day0, {}, 0, 0

    def bill(self, cid: str) -> str:
        b = bill_of(cid) or cid
        if b not in self.ids:
            self.nb += 1
            self.ids[b] = f"B{self.nb}"
        lab = self.ids[b]
        return lab + (cid[len(b):] if cid.startswith(b) else "")

    def key(self, k):
        """A dict key that is an id (the A/R's statuses are keyed by claim id or claim number) gets a label too."""
        if not isinstance(k, str) or not IDKEY.search(k):
            return k
        if bill_of(k) != k or k in self.ids:
            return self.bill(k)
        if k not in self.ids:
            self.nn += 1
            self.ids[k] = f"N{self.nn}"
        return self.ids[k]

    def text(self, s: str) -> str:
        s = DATE.sub(lambda m: rel(self.day0, m), s)
        s = WORDS.sub(lambda m: rel_words(self.day0, m), s)
        s = CHECK.sub(lambda m: m.group(1) + "####", s)
        for raw in sorted(self.ids, key=len, reverse=True):
            s = s.replace(raw, self.ids[raw])
        return s

    def walk(self, o):
        if isinstance(o, dict):
            got = {}
            for k, v in o.items():
                if k in DROP or v in (None, "", [], {}):
                    continue
                if k in FREE and isinstance(v, (str, list)):
                    got[k] = (SCR._names(self.text(v)) if isinstance(v, str)
                              else [SCR._names(self.text(x)) if isinstance(x, str) else self.walk(x) for x in v])
                elif k in ("patient_control_number", "claim_id", "bill", "pcn") and isinstance(v, str):
                    got[k] = self.bill(v)
                elif k in ("claim_ids", "answered") and isinstance(v, list):
                    got[k] = [self.bill(x) for x in v if isinstance(x, str)]
                else:
                    got[self.key(k)] = self.walk(v)
            return got
        if isinstance(o, list):
            return [self.walk(x) for x in o]
        if isinstance(o, str):
            return self.text(o)
        return o


ZERO = (0, 0.0, False, "0")
REPEATS = {("835", k) for k in ("adjudication", "payment", "reversal", "takeback", "plb")} | {
    ("production", k) for k in ("charge", "adjustment", "zero_answer", "patient_payment", "ema_status", "payment",
                                "patient_adjustment", "charge_void", "takeback")} | {
    ("weekly", "charge_line"), ("claim_status", "claim_status"), ("837", "send")}


def compact_view(v, own: bool):
    """The claim view with each record said once (see the module's note). Nothing a judge needs is lost: the raw rows
    the story repeats stay, and every story row with no raw twin (A/R rows, twins, actions, diagnoses) stays."""
    if not isinstance(v, dict):
        return v
    v = dict(v)
    st = v.get("story")
    if isinstance(st, dict):
        st = dict(st)
        rows = []
        for r in st.get("rows") or []:
            if isinstance(r, dict) and (r.get("source"), r.get("kind")) in REPEATS:
                continue
            if isinstance(r, dict):
                r = {k: x for k, x in r.items() if k != "codes"}
            rows.append(r)
        st["rows"] = rows
        v["story"] = st
    if not own:
        v.pop("ema", None)
        eb = v.get("ema_block")
        if isinstance(eb, dict):
            v["ema_block"] = {k: x for k, x in eb.items() if k != "postings"}
    return v


def lines_of(o, depth=0, cap=60) -> list[str]:
    """A compact outline of a value: one line per scalar, lists capped at `cap` items."""
    pad, outl = "  " * depth, []
    if isinstance(o, dict):
        flat = {k: v for k, v in o.items() if not isinstance(v, (dict, list)) and not (COMPACT and v in ZERO and v is not True)}
        if flat:
            outl.append(pad + "; ".join(f"{k}={v}" for k, v in flat.items()))
        for k, v in o.items():
            if isinstance(v, (dict, list)):
                outl.append(pad + f"{k}:")
                outl += lines_of(v, depth + 1, cap)
    elif isinstance(o, list):
        for x in o[:cap]:
            outl += lines_of(x, depth, cap) if isinstance(x, (dict, list)) else [pad + str(x)]
            if isinstance(x, dict) and not COMPACT:
                outl.append(pad + "-")
        if len(o) > cap:
            outl.append(pad + f"... {len(o) - cap} more")
    else:
        outl.append(pad + str(o))
    return outl


def sent_of(conn, tables, b) -> list[dict]:
    """The 837s sent for one bill: every submission (the bill id plus a suffix) of an EMA bill, or the claim id itself."""
    if not b or "claims_837" not in tables:
        return []
    return [dict(r) for r in conn.execute("""SELECT patient_control_number, person_key, subscriber_id FROM claims_837
                                             WHERE patient_control_number >= ? AND patient_control_number < ?""", (b, b + "\uffff"))
            if r["patient_control_number"] and bill_of(r["patient_control_number"]) == b]


def main() -> None:
    os.makedirs(out, mode=0o700, exist_ok=True)
    conn = sqlite3.connect(f"file:{store}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    print(f"names learned: {SCR.learn(conn)}")
    ids = [x.strip() for x in open(ids_file) if x.strip()]
    done = failed = 0
    for fid in ids:
        try:
            pack(conn, tables, fid)
            done += 1
        except Exception as exc:        # one item's failure is counted, never shown with its values
            failed += 1
            print(f"{fid}: {type(exc).__name__}", file=sys.stderr)
    print(f"packs: {done} written, {failed} failed, in {out}")


def pack(conn, tables, fid: str) -> None:
    f = conn.execute("SELECT * FROM findings WHERE finding_id=?", (fid,)).fetchone()
    if f is None:
        open(os.path.join(out, f"{fid}.txt"), "w").write("not in this store\n")
        return
    f = dict(f)
    day0 = dt.date.fromisoformat((f.get("service_date") or f.get("payment_date") or "2026-01-01")[:10])
    m = Masker(day0)
    pcn = f.get("patient_control_number")
    if not pcn and f.get("claim_key"):
        r = conn.execute("SELECT patient_control_number FROM claims WHERE claim_key=?", (f["claim_key"],)).fetchone()
        pcn = r[0] if r else None
    bills = [bill_of(pcn)] if pcn else []
    if bills:
        m.bill(bills[0])
    lo, hi = (day0 - dt.timedelta(days=7)).isoformat(), (day0 + dt.timedelta(days=7)).isoformat()
    # the same person's other bills within 7 days: the 835's name or member id (past a plan prefix), and EMA's person key
    who = conn.execute("""SELECT upper(patient_last) l, upper(patient_first) f, insured_id i FROM claims
                          WHERE patient_control_number >= ? AND patient_control_number < ? LIMIT 20""",
                       (bills[0], bills[0] + "￿")).fetchall() if bills else []
    other = set()
    # a bill no payer answered has no 835 to name its person: its 837s do (EMA's keyed name with birth date, and the
    # member id), so the same person's other bills are found for it too
    for s in sent_of(conn, tables, bills[0] if bills else None):
        if s["person_key"] is not None:
            if "ema_lines" in tables:
                for r in conn.execute("SELECT DISTINCT bill FROM ema_lines WHERE person = ? AND svc BETWEEN ? AND ? AND bill IS NOT NULL",
                                      (s["person_key"], lo, hi)):
                    other.add(r[0])
            for r in conn.execute("SELECT DISTINCT patient_control_number FROM claims_837 WHERE person_key = ? AND service_date BETWEEN ? AND ?",
                                  (s["person_key"], lo, hi)):
                if r[0]:
                    other.add(bill_of(r[0]))
        mid = re.sub(r"^[A-Z]{3}", "", (s["subscriber_id"] or "").upper())
        if len(mid) >= 6:
            for r in conn.execute("""SELECT DISTINCT c.patient_control_number FROM claims c JOIN lines l ON l.claim_key = c.claim_key
                                     WHERE l.service_date BETWEEN ? AND ? AND upper(c.insured_id) LIKE '%' || ?""", (lo, hi, mid)):
                if r[0]:
                    other.add(bill_of(r[0]))
    for w in who:
        mid = re.sub(r"^[A-Z]{3}", "", (w["i"] or "").upper())
        for r in conn.execute("""SELECT DISTINCT c.patient_control_number FROM claims c JOIN lines l ON l.claim_key = c.claim_key
                                 WHERE l.service_date BETWEEN ? AND ? AND ((upper(c.patient_last) = ? AND upper(c.patient_first) = ?)
                                       OR (length(?) >= 6 AND upper(c.insured_id) LIKE '%' || ?))""",
                              (lo, hi, w["l"], w["f"], mid, mid)):
            if r[0]:
                other.add(bill_of(r[0]))
    if "ema_lines" in tables and bills:
        persons = {r[0] for r in conn.execute("SELECT person FROM ema_lines WHERE bill = ? AND person IS NOT NULL", (bills[0],))}
        for p in persons:
            for r in conn.execute("SELECT DISTINCT bill FROM ema_lines WHERE person = ? AND svc BETWEEN ? AND ? AND bill IS NOT NULL",
                                  (p, lo, hi)):
                other.add(r[0])
    for b in sorted(other - set(bills))[:6]:
        bills.append(b)
        m.bill(b)
    head = {"today": TODAY} if TODAY else {}
    head |= {k: f.get(k) for k in ("finding_id", "signal", "category", "payer_group", "payer_kind", "payer_name", "plan", "procedure_code",
                                  "modifiers", "billed_code", "pos", "charge_cents", "allowed_cents", "paid_cents", "expected_cents",
                                  "shortfall_cents", "expected_value_cents", "carc", "rarc", "status", "work_state", "follow_up_on",
                                  "state_rule", "state_basis", "appeal_block", "closes_on", "appeal_deadline", "deadline_basis",
                                  "ema_handling", "ema_outcome", "first_seen", "payment_date", "service_date", "recovered_cents", "auto_note",
                                  "notes", "stale")}
    head["service_date"] = "D"
    parts = [("ITEM", head)]
    if "item_decisions" in tables:
        parts.append(("DECISIONS", [dict(r) for r in conn.execute(
            "SELECT at, step, kind, rule, change, evidence FROM item_decisions WHERE finding_id=? ORDER BY id", (fid,))]))
    parts.append(("PEOPLE", [dict(r) for r in conn.execute(
        "SELECT at, kind, from_status, to_status, amount_cents, substr(note, 1, 160) note FROM finding_events WHERE finding_id=? ORDER BY id", (fid,))]))
    for i, b in enumerate(bills):
        v = api._claim_view(b)
        parts.append((f"BILL {m.bill(b)}" + (" (the item's)" if i == 0 else " (same person, within 7 days)"),
                      (compact_view(v, i == 0) if COMPACT else v) or "no remittance and no EMA row"))
        # every submission of the bill sent on an 837 (stored under its full claim id, C017, C024...), answered or not
        ids837 = sorted(set((v or {}).get("claim_ids") or []) | {b} | {s["patient_control_number"] for s in sent_of(conn, tables, b)}
                        | ({pcn} if i == 0 and pcn else set()))
        q = ",".join("?" * len(ids837))
        if "claims_837" in tables:
            sent = [dict(r) for r in conn.execute(f"""SELECT patient_control_number, bht_created sent, frequency_code, place_of_service, payer_name,
                                                             payer_id, total_charge_cents, payer_resp, filing_indicator, other_payer_name,
                                                             other_payer_resp, other_paid_cents, other_left_cents, other_pr_cents, line_count, service_date,
                                                             claim_837_key
                                                      FROM claims_837 WHERE patient_control_number IN ({q}) ORDER BY bht_created""", ids837)]
            if "lines_837" in tables:
                for s in sent:      # what was billed: the judge of a claim no payer answered has nothing else
                    s["lines"] = [dict(r) for r in conn.execute(
                        "SELECT line_seq, procedure_code, modifiers, units, charge_cents, service_date FROM lines_837 WHERE claim_837_key = ? ORDER BY line_seq",
                        (s["claim_837_key"],))]
            parts.append((f"837s SENT FOR {m.bill(b)}", sent or "none on file"))
        if "ema_ar" in tables and "ema_note_readings" in tables:
            notes = [dict(r) for r in conn.execute(f"""SELECT a.as_of, a.claim_status, a.claim_action, a.follow_up, a.note_kind, a.note_date,
                                                              a.balance_cents, a.denial_cents, r.note_kind read_kind, r.work_date, r.wait_days,
                                                              r.says_paid, r.says_denied
                                                       FROM ema_ar a LEFT JOIN ema_note_readings r ON r.note_hash = a.note_hash
                                                       WHERE a.claim_id IN ({q}) OR a.bill = ? ORDER BY a.as_of""", ids837 + [b])]
            if notes:
                parts.append((f"A/R ROWS AND NOTE FACTS FOR {m.bill(b)}", notes))
    with open(os.path.join(out, f"{fid}.txt"), "w") as fh:
        for title, body in parts:
            fh.write(f"== {title}\n")
            fh.write("\n".join(lines_of(m.walk(json.loads(json.dumps(body, default=str))), cap=300 if COMPACT else 60)) + "\n")
    os.chmod(os.path.join(out, f"{fid}.txt"), 0o600)


if __name__ == "__main__":
    main()
