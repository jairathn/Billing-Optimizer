"""Private: an independent check of the billers' Work now list on a cycled copy of a world. For every item with money it
looks, without the app's own state rules, for the signs a biller would find in EMA before working it: the patient paid it
(on the line, or that day on a line the ledger could not tie to a claim), the gap is the patient's share on the 835, a
billing note or an EMA claim action came after the payer's answer, the claim was sent again, a later remittance paid it,
EMA's line is closed, EMA moved the balance to the patient. And whether a biller can find the claim in EMA at all (a
claim id in EMA's shape, a name on the remittance, EMA's own claim link). Prints aggregates only: signals, counts and
dollars (no patient data, no ids of claims).

usage: python3 -I -B list_check.py TREE WORLD LEDGER [TODAY] [--sample SIGN N]
  --sample SIGN N   after the counts, the facts of N items that show SIGN (the first N by a hash of their ids), one line
                    each: amounts, codes, payer group and days counted from the payer's answer only (no ids, no dates)
  TREE    a code tree (only detect.OWNER_WORK_SIGNALS is read, to leave the owner's line out of the billers' list)
  WORLD   a cycled copy (measure.sh with KEEP_COPY=1 leaves one: OUT/world.sqlite)
  LEDGER  the EMA postings ledger of that world
  TODAY   the day the cycles ran (measure.sh: 2026-11-24)
"""
import collections, json, os, re, sqlite3, sys

TREE, WORLD, LEDGER = sys.argv[1:4]
ARGS = [a for a in sys.argv[4:]]
SAMPLE = None
if "--sample" in ARGS:
    i = ARGS.index("--sample")
    SAMPLE = (ARGS[i + 1], int(ARGS[i + 2]))
    del ARGS[i:i + 3]
TODAY = ARGS[0] if ARGS else "2026-11-24"
sys.path.insert(0, TREE)
from remitwatch.detect import OWNER_WORK_SIGNALS  # noqa: E402  (a constant: the owner's line, never a rule's verdict)

SHARE = 0.95                      # money that covers at least this share of the item's amount covers it
BILL = re.compile(r"([A-Z]{2}\d{2}[A-Z0-9]{5,6})C\d{0,3}")
MONEY = ("denial", "bundling", "downcoding", "underpayment")


def bill_of(pcn):
    if not pcn:
        return None
    s = str(pcn)
    m = BILL.fullmatch(s[1:] if s.startswith("F") and len(s) == 14 else s)
    if not m:
        return None
    return ("F" if s.startswith("F") and len(s) == 14 else "") + m.group(1)


def d10(v):
    return str(v or "")[:10]


c = sqlite3.connect(f"file:{WORLD}?mode=ro", uri=True)
c.execute(f"ATTACH DATABASE 'file:{LEDGER}?mode=ro' AS L")
cols = {r[1] for r in c.execute("pragma table_info(findings)")}
for need in ("work_state", "follow_up_on", "ema_link"):
    if need not in cols:
        sys.exit(f"list_check: the copy has no findings.{need}: measure it first (measure.sh, KEEP_COPY=1)")

items = [dict(zip(("fid", "signal", "category", "group", "pcn", "svc", "code", "orig", "billed", "on", "short", "exp", "paid",
                   "line_key", "claim_key", "link", "state", "evidence", "first_seen", "rule", "block"), r))
         for r in c.execute("""SELECT finding_id, signal, category, payer_group, patient_control_number, service_date, procedure_code,
                                      original_procedure_code, billed_code, payment_date, COALESCE(shortfall_cents, 0),
                                      COALESCE(expected_cents, 0), COALESCE(paid_cents, 0), line_key, claim_key, ema_link, work_state,
                                      evidence, first_seen, state_rule, appeal_block
                               FROM findings WHERE COALESCE(stale, 0) = 0 AND status IN ('open', 'in_progress', 'appealed')
                               AND (work_state = 'work_now' OR (work_state = 'waiting' AND follow_up_on <= ?))""", (TODAY,))]
owner = [it for it in items if it["signal"] in OWNER_WORK_SIGNALS]
items = [it for it in items if it["signal"] not in OWNER_WORK_SIGNALS]
money = [it for it in items if it["category"] in MONEY and it["short"] > 0]
for it in items:
    it["bill"] = bill_of(it["pcn"])
    it["codes"] = {x for x in (it["code"], it["orig"], it["billed"]) if x}
    it["svc"], it["on"] = d10(it["svc"]), d10(it["on"])
    if not it["on"]:      # no payer's answer (never answered, rejected, not sent): the day it was sent, else first listed
        try:
            ev = json.loads(it["evidence"] or "{}")
        except ValueError:
            ev = {}
        it["on"] = d10(ev.get("sent") if isinstance(ev, dict) else None) or d10(it["first_seen"])
    it["evidence"] = None

# ---------------------------------------------------------------------------------------------------------- EMA's lines
links = {int(it["link"]) for it in items if it["link"] not in (None, "")}
bills = {it["bill"] for it in items if it["bill"]}
by_bill_link = collections.defaultdict(set)
for link, bill in c.execute("SELECT link, bill FROM ema_link_map WHERE bill IS NOT NULL"):
    if bill in bills:
        by_bill_link[bill].add(int(link))
for it in items:
    it["links"] = ({int(it["link"])} if it["link"] not in (None, "") else set()) | by_bill_link.get(it["bill"], set())
    links |= it["links"]
ema = collections.defaultdict(list)      # (link, svc) -> rows
person_of = {}
for row in c.execute("""SELECT link, svc, cpt, person, COALESCE(balance, 0), COALESCE(pat_paid_joined, 0), COALESCE(ins_paid, 0),
                               action, action_on, status_class, COALESCE(noncontractual, 0), COALESCE(contractual, 0),
                               COALESCE(charges, 0) FROM ema_lines"""):
    link = int(row[0])
    if link in links:
        ema[(link, d10(row[1]))].append(row)
        person_of[(link, d10(row[1]))] = row[3]
# every EMA line's patient money joined, by person and day (what the ledger tied to a line)
joined = collections.Counter()
for person, svc, pp in c.execute("SELECT person, svc, COALESCE(pat_paid_joined, 0) FROM ema_lines"):
    joined[(person, d10(svc))] += pp
want_people = {v for v in person_of.values() if v is not None}
paid_day = collections.Counter()
for person, svc, pp in c.execute("SELECT person, svc, pat_paid FROM L.postings WHERE pat_paid <> 0"):
    if person in want_people:
        paid_day[(person, d10(svc))] += pp

# ------------------------------------------------------------------------------------------------------- the remittances
pr_line = collections.Counter()          # the patient's share (PR) on the item's own 835 line
line_keys = [it["line_key"] for it in items if it["line_key"]]
for i in range(0, len(line_keys), 500):
    part = line_keys[i:i + 500]
    for lk, amt in c.execute(f"SELECT line_key, SUM(amount_cents) FROM adjustments WHERE group_code = 'PR' AND line_key IN "
                             f"({','.join('?' * len(part))}) GROUP BY line_key", part):
        pr_line[lk] = amt or 0
later = collections.defaultdict(list)    # (bill, svc, code) -> [(payment_date, paid, status)]
day_pr = collections.Counter()           # (bill, svc) -> the patient's share the 835s gave that day (newest answer per code)
newest = {}
for pcn, svc, code, ocode, on, paid, st, lk in c.execute(
        """SELECT c.patient_control_number, l.service_date, l.procedure_code, l.original_procedure_code, l.payment_date,
                  COALESCE(l.paid_cents, 0), c.claim_status_code, l.line_key
           FROM lines l JOIN claims c ON c.claim_key = l.claim_key JOIN transactions t ON t.transaction_key = l.transaction_key
           WHERE COALESCE(t.superseded, 0) = 0"""):
    b = bill_of(pcn)
    if b not in bills:
        continue
    for cd in {code, ocode} - {None}:
        later[(b, d10(svc), cd)].append((d10(on), paid, str(st or "")))
    k = (b, d10(svc), code)
    if st != "22" and (k not in newest or d10(on) > newest[k][0]):
        newest[k] = (d10(on), lk)
newest_lks = [lk for (_, lk) in newest.values()]
lk_bs = {lk: (b, svc) for (b, svc, code), (on, lk) in newest.items()}
for i in range(0, len(newest_lks), 500):
    part = newest_lks[i:i + 500]
    for lk, amt in c.execute(f"SELECT line_key, SUM(amount_cents) FROM adjustments WHERE group_code = 'PR' AND line_key IN "
                             f"({','.join('?' * len(part))}) GROUP BY line_key", part):
        day_pr[lk_bs[lk]] += amt or 0
sent = collections.defaultdict(list)       # (bill, svc, code) -> the days an 837 billed that service
sent_to = collections.defaultdict(list)    # (bill, svc, code) -> (day, payer name, frequency code) of each 837
for pcn, svc, code, made, payer, freq in c.execute("""SELECT l.patient_control_number, l.service_date, l.procedure_code,
                                         c.bht_created, c.payer_name, c.frequency_code
                                         FROM lines_837 l JOIN claims_837 c ON c.claim_837_key = l.claim_837_key"""):
    b = bill_of(pcn)
    if b in bills:
        sent[(b, d10(svc), code)].append(d10(made))
        sent_to[(b, d10(svc), code)].append((d10(made), payer, freq))
# a name the row can show: its own remittance's (the app's _with_patient), else a remittance of its bill (_loose_people)
named, named_claims = set(), set()
for ck, pcn in c.execute("""SELECT claim_key, patient_control_number FROM claims
                            WHERE patient_last IS NOT NULL AND TRIM(patient_last) <> ''"""):
    named_claims.add(ck)
    b = bill_of(pcn)
    if b in bills:
        named.add(b)

# ------------------------------------------------------------------------------------------------------- EMA's A/R report
ar = collections.defaultdict(list)       # link or bill -> rows
for link, bill, claim_id, party, bal, has_note, note_date, kind in c.execute(
        "SELECT link, bill, claim_id, party, COALESCE(balance_cents, 0), has_note, note_date, note_kind FROM ema_ar"):
    row = (party, bal, has_note, d10(note_date), kind)
    if link is not None:
        ar[("link", int(link))].append(row)
    if bill:
        ar[("bill", bill)].append(row)


def ar_rows(it):
    out = []
    for link in it["links"]:
        out += ar.get(("link", link), [])
    if it["bill"]:
        out += ar.get(("bill", it["bill"]), [])
    return out


# ----------------------------------------------------------------------------------------------------------- the checks
CHECKS = ("patient_paid_on_line", "patient_money_not_tied_that_day", "patient_paid_beyond_share_that_day",
          "gap_is_patient_share_on_835", "later_remit_paid_it", "later_remit_answered", "ema_closed_paid",
          "ema_closed_written_off", "ema_closed_other", "ema_action_after_answer", "ar_note_after_answer",
          "ar_note_unread_after_answer", "service_sent_again", "ema_moved_to_patient", "no_ema_line_found")
FIND = ("no_claim_id_in_ema_shape", "no_name_on_any_remittance", "no_ema_claim_link")


def days(a, b):
    from datetime import date
    try:
        return (date.fromisoformat(b) - date.fromisoformat(a)).days
    except (TypeError, ValueError):
        return None


def facts(it):
    """One item's numbers for --sample: no ids, names or dates (days counted from the item's anchor day only)."""
    rows = []
    for link in it["links"]:
        rows += [r for r in ema.get((link, it["svc"]), []) if r[2] in it["codes"]]
    people = {person_of.get((link, it["svc"])) for link in it["links"]} - {None}
    day_paid = sum(paid_day[(p, it["svc"])] for p in people)
    tied = sum(joined[(p, it["svc"])] for p in people)
    ans = sorted({(days(it["on"], x[0]), x[1], x[2]) for cd in it["codes"] for x in later.get((it["bill"], it["svc"], cd), [])},
                 key=lambda x: (x[0] is None, x[0]))
    a = ar_rows(it)
    u = lambda c: f"{(c or 0) / 100:.2f}"   # noqa: E731
    return (f"{it['fid']} {it['signal']} [{it['group']}] codes {sorted(it['codes'])} amount {u(it['short'])} expected {u(it['exp'])} "
            f"paid835 {u(it['paid'])} pr835line {u(pr_line[it['line_key']])} | ema lines {len(rows)}: "
            + "; ".join(f"chg {u(r[12])} ins {u(r[6])} pat {u(r[5])} co {u(r[11])} wo {u(r[10])} bal {u(r[4])} {r[9]}"
                        + (f" action +{days(it['on'], d10(r[8]))}d" if r[7] not in (None, '', 'None') else "") for r in rows)
            + f" | patient that day {u(day_paid)} (tied {u(tied)}), 835 PR that day {u(day_pr[(it['bill'], it['svc'])])}"
            + f" | answers (day, paid, status): {[(d, u(p), st) for d, p, st in ans][:6]}"
            + f" | ar: {[(x[0], u(x[1]), 'note' if x[2] else '', days(it['on'], x[3]) if x[3] else None, x[4]) for x in a][:4]}"
            + f" | sent (+days, payer, freq): {sorted({(days(it['on'], d), p, f) for cd in it['codes'] for d, p, f in sent_to.get((it['bill'], it['svc'], cd), [])}, key=lambda x: (x[0] is None, x[0]))[:4]}"
            + f" | rule {it['rule']} block {it['block']}")


def checks(it):
    hit = set()
    short = it["short"]
    target = SHARE * short
    rows = []
    for link in it["links"]:
        rows += [r for r in ema.get((link, it["svc"]), []) if r[2] in it["codes"]]
    if not rows:
        hit.add("no_ema_line_found")
    pat_line = sum(r[5] for r in rows)
    if short and pat_line >= target:
        hit.add("patient_paid_on_line")
    people = {person_of.get((link, it["svc"])) for link in it["links"]} - {None}
    day_paid = sum(paid_day[(p, it["svc"])] for p in people)
    not_tied = day_paid - sum(joined[(p, it["svc"])] for p in people)
    if short and not_tied >= target:
        hit.add("patient_money_not_tied_that_day")
    if short and day_paid - day_pr[(it["bill"], it["svc"])] >= target:
        hit.add("patient_paid_beyond_share_that_day")
    if it["category"] == "underpayment" and short and pr_line[it["line_key"]] >= target:
        hit.add("gap_is_patient_share_on_835")
    ans = [x for cd in it["codes"] for x in later.get((it["bill"], it["svc"], cd), []) if x[0] > it["on"]]
    if ans:
        hit.add("later_remit_answered")
        if short and sum(p for _, p, _ in ans) >= target:
            hit.add("later_remit_paid_it")
    if rows and all(r[4] <= 100 for r in rows):
        # closed by money (what EMA holds from insurance and the patient covers what the item reads as paid plus its
        # amount) or by a write-off (EMA's posting rule or a person: the money can still be the payer's)
        came = sum(r[6] + r[5] for r in rows)
        if short and came >= it["paid"] + target:
            hit.add("ema_closed_paid")
        elif any(r[10] > 0 for r in rows):
            hit.add("ema_closed_written_off")
        else:
            hit.add("ema_closed_other")
    if any(r[7] not in (None, "", "None") and d10(r[8]) >= it["on"] for r in rows):
        hit.add("ema_action_after_answer")
    a = ar_rows(it)
    if any(x[2] and x[3] >= it["on"] for x in a):
        hit.add("ar_note_after_answer")
        if any(x[2] and x[3] >= it["on"] and not x[4] for x in a):
            hit.add("ar_note_unread_after_answer")
    if any(x[0] == "Patient" and x[1] > 0 for x in a):
        hit.add("ema_moved_to_patient")
    if it["bill"] and any(d > it["on"] for cd in it["codes"] for d in sent.get((it["bill"], it["svc"], cd), [])):
        hit.add("service_sent_again")
    if not it["bill"]:
        hit.add("no_claim_id_in_ema_shape")
    if (it["claim_key"] not in named_claims) if it["claim_key"] else (it["bill"] not in named):
        hit.add("no_name_on_any_remittance")
    if not it["links"]:
        hit.add("no_ema_claim_link")
    return hit


def usd(cents):
    return f"${(cents or 0) / 100:,.0f}"


def report(title, its):
    n = collections.Counter(); amt = collections.Counter()
    by_sig = collections.defaultdict(lambda: [0, 0, collections.Counter(), collections.Counter()])
    for it in its:
        h = checks(it)
        s = by_sig[it["signal"]]
        s[0] += 1; s[1] += it["short"]
        settled = h & {"patient_paid_on_line", "patient_money_not_tied_that_day", "patient_paid_beyond_share_that_day",
                       "gap_is_patient_share_on_835", "later_remit_paid_it", "ema_closed_paid", "ema_moved_to_patient"}
        worked = h & {"ema_action_after_answer", "ar_note_after_answer", "service_sent_again", "later_remit_answered"}
        for k in sorted(h) + (["ANY_SIGN_SETTLED"] if settled else []) + (["ANY_SIGN_WORKED"] if worked else []) \
                + (["ANY_SIGN"] if settled or worked else []):
            n[k] += 1; amt[k] += it["short"]; s[2][k] += 1; s[3][k] += it["short"]
    tot = sum(it["short"] for it in its)
    print(f"\n== {title}: {len(its)} items, {usd(tot)}")
    for k in list(CHECKS) + list(FIND) + ["ANY_SIGN_SETTLED", "ANY_SIGN_WORKED", "ANY_SIGN"]:
        if n[k]:
            print(f"  {k:38s} {n[k]:6d} items {usd(amt[k]):>12s}  ({100 * n[k] / max(len(its), 1):.1f}%)")
    print("  by signal (items, dollars; then the share with any sign settled / worked, and the findability gaps):")
    for sig, (k, a, cn, ca) in sorted(by_sig.items(), key=lambda x: -x[1][1]):
        print(f"   {sig:34s} {k:5d} {usd(a):>11s}  settled {cn['ANY_SIGN_SETTLED']:4d} {usd(ca['ANY_SIGN_SETTLED']):>10s}"
              f"  worked {cn['ANY_SIGN_WORKED']:4d} {usd(ca['ANY_SIGN_WORKED']):>10s}  no-name {cn['no_name_on_any_remittance']:4d}"
              f"  no-id {cn['no_claim_id_in_ema_shape']:4d}  no-link {cn['no_ema_claim_link']:4d}")


print(f"list_check on {TODAY}: billers' list {len(items)} items ({len(money)} with money), owner's line {len(owner)} (left out)")
report("billers' Work now, items with money", money)
with_money = {it["fid"] for it in money}
if SAMPLE:
    import hashlib
    sign, k = SAMPLE
    pick = sorted((it for it in items if sign in checks(it)), key=lambda it: hashlib.sha256(it["fid"].encode()).hexdigest())[:k]
    print(f"\n== sample of {len(pick)} items showing {sign}")
    for it in pick:
        print(" -", facts(it))
report("billers' Work now, items with no money figure", [it for it in items if it["fid"] not in with_money])
