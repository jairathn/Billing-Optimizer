"""
The trace: the net under the named rules, and the record of what they missed (rules only, no AI).

1. The trace (touches, summary), for every open item on every run. Every dated activity on the item's claim and service
   (the same bill, date of service and code) from every source the store holds, dated after the evidence the item rests
   on (the payer's answer it was listed from, the 837 send, EMA's row): 835 processings of the service from any payer,
   837 sends of it to any payer, EMA's postings of any kind on its line (payments, adjustments, transfers, reversals, a
   charge posted again), EMA's claim status and action changes, the A/R's notes and worked marks, the patient's
   payments. Left out: what the listing itself rests on (the remittance's own posting on its posting day, EMA's
   posting-rule write-off that day), the pricing EMA posts with any payer's answer on file (that answer's own CO-45 and
   CO-253 on the day EMA posted its check, over every day EMA posted one where its row holds several: _posting_of_answer)
   and statement runs. summary() says by source what was
   checked and found; the run keeps it on the item (findings.trace) and the drawer shows it, so a person can hand-check
   the item.

2. The hook (decide): states._decide's last fallback, after every named rule. Activity of a handled-evidence kind
   (HANDLED_KINDS, calibrated on the reviewers' judged items) holds an item only while it waits for the answer to that
   activity (the owner, 2 Dec 2026: worked once is never done):
   - EMA shows the line at $0, its totals reconcile to the cent, money came in, nothing was written off since the
     listing, on a report dated on or after the newest evidence: done, settled, with that proof;
   - a payer's answer dated on or after the newest such activity (a new denial, a denial upheld, a part payment, a
     request for records): Work now at once, with that answer as its evidence and the next step;
   - else Waiting until WAIT_DAYS after the activity ("Something happened on this claim since <date>: <what>. Check it
     before working it."), on the Waiting list with its dollars and the day it comes back, then Work now again.
   Nothing closes on a status word alone, and no item is held whose newest evidence is a payer's answer.

3. The miss record (record): an item that left the billers' list on evidence dated before it was listed (a late feed, a
   source the rules did not read), or that a person closed as already worked or paid (a status with that reason, a
   one-click report when that table exists). For people to fix rules: nothing here changes a rule, a state or the
   ranking. The weekly self-audit, the weekly email and the diagnostic bundle carry it in counts, dollars, kinds, codes
   and finding ids (never a note or a date of one claim).
"""
from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import date, timedelta
from typing import Any

from . import silence
from .codes import item_payer

VERSION = "2"
WAIT_DAYS = 30                      # an activity holds an item this long for its answer, then the item is Work now again
RULE = "touched_since"              # waiting: handled evidence since the listing, no answer to it yet
RULE_BACK = "touched_unsettled"     # Work now: the wait passed and nothing settled it
RULE_ANSWERED = "touched_answered"  # Work now: a payer answered on or after the activity (its answer, the next step)
RULE_SETTLED = "touched_settled"    # done: EMA shows the line settled since the activity, and its totals reconcile
RULES = (RULE, RULE_BACK, RULE_ANSWERED, RULE_SETTLED)

# What each kind of activity is, in the item's words (plain English: the drawer, the Work row and the Waiting list)
KIND_WORDS = {
    "payer_answer": "an answer from {payer} for this service",
    "payer_paid": "a payment of {cents} from {payer} for this service",
    "claim_resent": "the claim sent again to {payer}",
    "next_payer_billed": "the claim sent to {payer}",
    "claim_sent_other": "the claim sent to another payer ({payer})",
    "ema_payment": "a payment of {cents} from {payer} posted in EMA",
    "ema_reversal": "a payment of {cents} from {payer} taken back in EMA",
    "ema_writeoff": "a write-off of {cents} ({code}) posted in EMA",
    "ema_contractual": "a contractual adjustment of {cents} ({code}) posted in EMA",
    "ema_to_patient": "{cents} moved to the patient ({code}) in EMA",
    "ema_adjustment_back": "an adjustment ({code}) of {cents} put back on the balance in EMA",
    "ema_charge": "the charge posted again in EMA",
    "ema_posting": "a posting on the line in EMA",
    "ema_status": "EMA's claim status changed to {value}",
    "ema_action": "EMA's claim action changed to {value}",
    "ar_note": "a billing note in EMA's A/R report",
    "ar_worked": "EMA's A/R report shows the claim worked",
    "patient_payment": "a payment of {cents} from the patient posted in EMA",
}
KINDS = tuple(KIND_WORDS)
# each kind's short name: the weekly email, the self-audit and the bundle's readers
KIND_NAMES = {
    "payer_answer": "a payer's answer for the service", "payer_paid": "a payer's payment for the service",
    "claim_resent": "the claim sent again to the same payer", "next_payer_billed": "the claim sent to the next payer",
    "claim_sent_other": "the claim sent to another payer", "ema_payment": "a payment posted in EMA",
    "ema_reversal": "a payment taken back in EMA", "ema_writeoff": "a write-off posted in EMA",
    "ema_contractual": "a contractual adjustment posted in EMA", "ema_to_patient": "money moved to the patient in EMA",
    "ema_adjustment_back": "an adjustment put back on the balance in EMA", "ema_charge": "the charge posted again in EMA",
    "ema_posting": "a later posting on the line in EMA", "ema_status": "a change of EMA's claim status",
    "ema_action": "a change of EMA's claim action", "ar_note": "a billing note in EMA's A/R report",
    "ar_worked": "the A/R report showing the claim worked", "patient_payment": "a payment from the patient in EMA",
    "none_on_file": "nothing on file (the person knew what the store does not show)",
}
# the trace's sources as the drawer lists them, and the kinds each holds
SOURCES = (("835", "835s from every payer", ("payer_answer", "payer_paid")),
           ("837", "837s", ("claim_resent", "next_payer_billed", "claim_sent_other")),
           ("ema", "EMA postings", ("ema_payment", "ema_reversal", "ema_writeoff", "ema_contractual", "ema_to_patient",
                                    "ema_adjustment_back", "ema_charge", "ema_posting")),
           ("status", "EMA claim status", ("ema_status", "ema_action")),
           ("ar", "A/R notes", ("ar_note", "ar_worked")),
           ("patient", "patient payments", ("patient_payment",)))
SOURCE_OF = {k: s for s, _label, kinds in SOURCES for k in kinds}

# The handled-evidence set, calibrated on the reviewers' 1,200 judged Work now items (plans/progress/guard-S.md has the
# whole table): the kinds that follow the listing evidence on items they judged already handled (already worked, already
# paid, the patient's share, a duplicate) and seldom on items they judged right. The other kinds follow the listing on
# right items as often or more (payments, write-offs, answers, later postings): they never hold an item by themselves,
# and the trace still shows them on the item
HANDLED_KINDS: frozenset = frozenset({"ema_contractual", "next_payer_billed"})

# the kinds that bring money in: a settlement needs one of them since the listing (_settled)
MONEY_KINDS = ("payer_paid", "ema_payment", "patient_payment")

NOT_ITS_MONEY = ("sister", "misposted", "back")      # insurance money on EMA's line that pays nothing of the item (states.ema_money)
PATIENT_GROUPS = ("PR",)                            # EMA's group of a reason that moves money to the patient
NEXT_PAYER_SIGNALS = ("SECONDARY_NOT_BILLED",)      # items whose work is billing the next payer
SIGNALS_SKIPPED = ("CREDIT_BALANCE", "EMA_DENIAL_AS_CONTRACTUAL", "MIPS_ADJUSTMENT", "SEQUESTRATION")
RECORDS_CARCS = ("252", "226")                      # an answer that asks for records or information
RESEND_KINDS = ("claim_resent", "claim_sent_other", "next_payer_billed", "ema_charge")
OPEN = ("open", "in_progress", "appealed")


def _d(iso: Any) -> date | None:
    s = _day10(iso)
    if not s:
        return None                     # no day at all (None, a blank): nothing went wrong
    try:
        return date.fromisoformat(s)
    except ValueError as exc:           # a day of the right shape that is no date (Feb 30): read as none, and logged
        from .runlog import caught
        caught(exc, "hindsight.day")
        return None


def _add(iso: Any, days: int) -> str | None:
    d = _d(iso)
    return (d + timedelta(days=days)).isoformat() if d else None


def _day10(v: Any) -> str:
    s = str(v or "")[:10]
    return s if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s) else ""


def usd(cents: Any) -> str:
    from .states import usd as _usd
    return _usd(cents)


def day(iso: Any) -> str:
    from .states import day as _day
    return _day(iso)


def _n(k: int) -> str:
    return {1: "one", 2: "two", 3: "three", 4: "four", 5: "five"}.get(k, f"{k:,}")


# ---------------------------------------------------------------------------------------------------- 1. the trace
def anchor(fx: dict) -> str:
    """The day of the evidence the item was listed from: the payer's answer (its remittance's date), the 837 send an
    unanswered claim rests on, the day EMA first showed a denial or the charge an unsent claim rests on."""
    from . import states as S
    f = fx["item"]
    ev = S._ev(f)
    sig = f.get("signal") or ""
    if sig in ("NO_ANSWER", "REJECTED_PRE_PAYER"):
        return _day10(ev.get("sent")) or _day10(f.get("payment_date"))
    if sig == "NOT_SENT":
        return _day10(ev.get("since")) or _day10(f.get("service_date"))
    if sig == "EMA_DENIED":
        return _day10(ev.get("first_denial_posted")) or _day10(f.get("payment_date"))
    return _day10(f.get("payment_date"))


def anchor_words(fx: dict) -> str:
    """What the item was listed from, with its day: 'the payer's answer of Mar 28, 2026'."""
    sig = fx["item"].get("signal") or ""
    base = anchor(fx)
    what = {"NO_ANSWER": "the claim sent", "REJECTED_PRE_PAYER": "the claim sent", "NOT_SENT": "the charge",
            "EMA_DENIED": "EMA's denial"}.get(sig, "the payer's answer")
    return f"{what} of {day(base)}" if base else what


def _posting_day(fx: dict, base: str) -> str:
    """The day EMA posted the remittance the item was listed from (its own check), else the listing day itself: what EMA
    posted that day (the payment, the posting rule's write-off) is the listing's own evidence, not later work."""
    from . import states as S
    own = S.own_rows(fx) if fx["item"].get("payment_date") else []
    traces = [x.get("trace") for x in own if x.get("trace")]
    tks = {x.get("tk") for x in own if x.get("tk")}
    days = [_day10(p.get("posted")) for p in fx["ema"]["pays"]
            if (p.get("trace_key") and p.get("trace_key") in tks) or any(S._same_check(p.get("check"), t) for t in traces)]
    days = [d for d in days if d and d >= base]
    return max([base] + days)


def _statement(v: Any) -> bool:
    # a statement run is a batch the practice sends to patients, not work on the claim
    return "statement" in str(v or "").lower()


def touches(fx: dict) -> list[dict]:
    """Every dated activity on the item's claim and services after its listing evidence, oldest first: [{'kind', 'date',
    'source', 'cents', 'payer', 'group', 'code', 'value'}]. An activity whose day is unknown is left out (nothing here
    guesses a date). Kept on fx for the run (the hook and the summary read the same list)."""
    if "_touches" in fx:
        return fx["_touches"]
    out = _touches(fx)
    fx["_touches"] = out
    return out


def _touches(fx: dict) -> list[dict]:
    from . import states as S
    f = fx["item"]
    base = anchor(fx)
    if not base or (f.get("signal") or "") in SIGNALS_SKIPPED:
        return []
    keys = set(S._service_keys(f))
    codes_by_day: dict[str, set] = defaultdict(set)
    for s, c in keys:
        codes_by_day[str(s or "")[:10]].add(str(c or "").upper())
    out: list[dict] = []

    def same_service(svc: Any, *codes: Any) -> bool:
        # the same date of service and code (same person: every row read is the item's own bill); an item with no
        # service of its own (a whole claim) takes every service on its bill
        if not keys:
            return True
        cs = codes_by_day.get(str(svc or "")[:10])
        if cs is None:
            return not svc
        cs = cs - {""}
        got = {str(c).upper() for c in codes if c}
        return not cs or not got or bool(cs & got)

    def add(kind: str, when: Any, source: str, **kw: Any) -> None:
        w = _day10(when)
        if not w:
            return
        row = {"kind": kind, "date": w, "source": source}
        row.update({k: v for k, v in kw.items() if v is not None})
        out.append(row)
    # 835 processings of the service from any payer after the listing (the item's own lines are its evidence)
    own = {id(x) for x in S.own_rows(fx)} if f.get("payment_date") else set()
    for x in fx["r835"]["rows"]:
        if id(x) in own or not x.get("date") or str(x["date"])[:10] <= base:
            continue
        if not same_service(x.get("svc"), x.get("code"), x.get("ocode")):
            continue
        if S.other_line(fx, x):
            continue            # the answer of the code's other line that day (a second lesion) is nothing done on this one
        paid = int(x.get("paid") or 0)
        add("payer_paid" if paid > 0 and x.get("status") != "22" else "payer_answer", x["date"], "835",
            cents=paid, payer=x.get("payer") or "", status=str(x.get("status") or ""),
            codes=[f"{g}-{c}" for g, c, _a in (x.get("adj") or [])])
    # 837 sends of the service to any payer after the listing: to the payer that answered (a corrected claim or a
    # resubmission), or to another payer (the next payer's bill: the work itself on an item about billing the next payer)
    for s in fx.get("s837") or []:
        if not s.get("date") or s["date"] <= base:
            continue
        if keys and s.get("services") and not (set(s["services"]) & keys):
            continue
        grp, company = S._837_payer(s)
        if (f.get("signal") or "") in NEXT_PAYER_SIGNALS:
            # the work is the next payer's bill: the claim sent back to the first payer is not that work (the named rules count
            # only work that reached the second payer, states._decide), so it is the claim sent again, which never holds the item
            kind = "claim_resent" if _to_first_payer(fx, s, grp, company) else "next_payer_billed"
        else:
            kind = "claim_resent" if grp == (f.get("payer_group") or "") else "claim_sent_other"
        add(kind, s["date"], "837", payer=S.answer_words(dict(s, group=grp), ""), group=grp or None)
    # EMA's postings on the item's lines after the remittance's own posting day
    post = _posting_day(fx, base)
    own_traces = [x.get("trace") for x in S.own_rows(fx) if x.get("trace")] if f.get("payment_date") else []
    seen_days: set = set()
    # money on EMA's line that is no payment of this service, by the remittances on file (states.ema_money): the code's other
    # line's, on the wrong line, or taken back since. What is left of a payment taken back in part still counts
    not_its: dict[int, int] = defaultdict(int)
    for m in S.ema_money(fx):
        if m["kind"] in NOT_ITS_MONEY:
            not_its[m["n"]] += m["cents"]
    for n, p in enumerate(fx["ema"]["pays"]):
        d = _day10(p.get("posted"))
        if not d or d <= post or any(S._same_check(p.get("check"), t) for t in own_traces):
            continue
        cents = int(p.get("cents") or 0)
        if not_its.get(n):
            cents -= not_its[n]
            seen_days.add(d)
            if cents <= 0:
                continue
        add("ema_reversal" if cents < 0 else "ema_payment", d, "ema", cents=cents, payer=p.get("payer") or "")
        seen_days.add(d)
    # a second payer's share: what the first payer left of it, for the item's own amount has already come down by an adjustment
    # that took a part of the share
    ev, answers = S._ev(f), _answers_posted(fx)
    owed = max(int(f.get("shortfall_cents") or 0), int(ev.get("patient_share_cents") or 0) - max(0, int(ev.get("ema_patient_paid_cents") or 0)))
    for z in fx["ema"]["reasons"]:
        d = _day10(z.get("last"))
        if not d or d <= post:
            continue
        kind, cents = _reason_kind(z)
        if kind == "ema_contractual" and (_posting_of_answer(z, cents, answers) or _priced_by_an_answer(fx, z, cents, answers)):
            continue            # EMA's posting of a payer's answer, its own pricing: that answer, never work on the item
        if kind == "ema_contractual" and f.get("signal") in NEXT_PAYER_SIGNALS and owed and S._ema_line_totals(fx)["balance"] >= owed:
            # a share the second payer owes, all of it still open in EMA after that adjustment (the first payer's write-down
            # posted twice and taken back): nobody worked the share (the read of 24 Dec 2026)
            continue
        grp = str(z.get("grp") or "").upper()
        add(kind, d, "ema", cents=cents, code=f"{grp}-{z.get('code')}" if grp else str(z.get("code") or ""))
        seen_days.add(d)
    for ln in fx["ema"]["lines"]:
        fc = _day10(ln.get("first_charge_posted"))
        if fc and fc > post:
            add("ema_charge", fc, "ema")
            seen_days.add(fc)
        lp = _day10(ln.get("last_posted"))
        if lp and lp > post and lp not in seen_days:
            add("ema_posting", lp, "ema")
        if int(ln.get("pat_after_denial") or 0) > 0:
            dp = _day10(ln.get("denial_first_posted"))
            if dp and dp >= base:
                # EMA's patients' payments carry no line, only the day they posted after the line's denial
                add("patient_payment", dp, "ema", cents=int(ln.get("pat_after_denial") or 0))
    # EMA's claim status and action changes, first seen after the listing (never the first report's own snapshot)
    first_prod = _day10((fx.get("ctx") or {}).get("first_prod"))
    for e in fx["ema"]["events"]:
        d = _day10(e.get("first_seen"))
        if (d and d > base and (not first_prod or d > first_prod) and e.get("kind") in ("status", "action")
                and not _statement(e.get("value"))):
            add("ema_" + e["kind"], d, "ema", value=str(e.get("value") or ""))
    # the A/R: a note's own date (and its kind when the reader classified it), a changed note, a worked mark, a status
    # or action that changed between reports
    prev: dict = {}
    for r in fx["ar"]:
        nk = str(r.get("note_kind") or "").split(",")[0] or None
        nd = _day10(r.get("note_date"))
        if nd and nd > base:
            add("ar_note", nd, "ar", value=nk)
        nc = _day10(r.get("hist_note_changed"))
        if nc and nc > base:
            add("ar_note", nc, "ar", value=nk)
        wo = _day10(r.get("hist_worked_on"))
        if wo and wo > base:
            add("ar_worked", wo, "ar")
        k = r.get("item_key")
        was = prev.get(k)
        asof = _day10(r.get("as_of"))
        if was and asof and asof > base:
            for col, kind in (("status", "ema_status"), ("action", "ema_action")):
                if (r.get(col) or "") != (was.get(col) or "") and r.get(col) and not _statement(r.get(col)):
                    add(kind, asof, "ar", value=str(r.get(col)))
        prev[k] = r
    uniq, seen = [], set()
    for t in sorted(out, key=lambda t: (t["date"], t["kind"], t.get("cents") or 0, t.get("code") or "", t.get("value") or "")):
        k = (t["kind"], t["date"], t.get("cents"), t.get("code"), t.get("value"), t.get("payer"))
        if k not in seen:
            seen.add(k)
            uniq.append(t)
    return uniq


def _answers_posted(fx: dict) -> dict[str, dict[tuple, int]]:
    """What EMA's posting of each payer's answer on file brings with it, by the day EMA posted it (the item's own answer's
    posting day too): {day: {(group, reason): cents}}, the adjustments of every 835 line of the item's services on the
    check EMA posted that day (its trace, or its own record of the 835: trace_key, or the 835 the check match paired the
    check with: trace_835, the pairing states._payer_answers_after reads as that answer posted late). EMA posts a
    remittance's payment with that remittance's own pricing (CO-45, CO-253) the same day. So a paper check EMA posted under
    another number, the check match's pair of the item's own 835, brings that 835's pricing, never work on the item (release
    2's merge: a crossover's line found by the patient, date and code, OB6, had its CO-45 held as work for 30 days)."""
    out: dict[str, dict[tuple, int]] = {}
    for p in fx["ema"]["pays"]:
        d = _day10(p.get("posted"))
        if not d:
            continue
        for x in _remitted_as(fx, p):
            if x.get("status") == "22" or str(x.get("date") or "")[:10] > d:
                continue
            got = out.setdefault(d, {})
            for g, c, a in x.get("adj") or ():
                k = (str(g or "").upper(), str(c or "").upper())
                got[k] = got.get(k, 0) + int(a or 0)
    return out


def _remitted_as(fx: dict, p: dict) -> list[dict]:
    """The 835 lines on file of the answer EMA posted as the payment row `p` (a $0 answer has one too): its own record of the 835, the
    one the check match paired it with, or the same check number."""
    from . import states as S
    return [x for x in fx["r835"]["rows"] if (p.get("trace_key") and p.get("trace_key") == x.get("tk"))
            or (p.get("trace_835") and p.get("trace_835") == x.get("tk")) or (x.get("trace") and S._same_check(p.get("check"), x["trace"]))]


def _priced_by_an_answer(fx: dict, z: dict, cents: int, answers: dict[str, dict[tuple, int]]) -> bool:
    """Whether one of EMA's routine reason rows is the price an insurer's own answer set, though no check of that answer says so (the hand
    read of 29 Dec 2026: three items said "Worked since the payer's answer" and asked for a second-level appeal of claims nobody had
    appealed):
    - a $0 answer has no check, so EMA shows its write-down alone, days after the remittance: the row is to the cent what an answer on
      file, or all of them up to that posting together, carry of the reason for the service;
    - an answer EMA posted whose remittance is not on file: the row was posted with it, that very day.
    Any other row stays work on file: another amount, or another day."""
    first, last = _day10(z.get("first")), _day10(z.get("last"))
    if not first or not last or cents <= 0:
        return False
    k, code = (str(z.get("grp") or "").upper(), str(z.get("code") or "").upper()), str(z.get("cpt") or "").upper()
    carried = [sum(int(a or 0) for g, c, a in x.get("adj") or () if (str(g or "").upper(), str(c or "").upper()) == k)
               for x in fx["r835"]["rows"] if x.get("status") != "22" and x.get("date") and str(x["date"])[:10] <= first
               and (not code or code in (str(x.get("code") or "").upper(), str(x.get("ocode") or "").upper()))]
    if any(a > 0 and abs(a - cents) <= 1 for a in (*carried, sum(carried))):
        return True
    unseen = {_day10(p.get("posted")) for p in fx["ema"]["pays"] if not _remitted_as(fx, p)} - {""}
    return bool(unseen & {first, last}) and {first, last} <= unseen | set(answers)


def _posting_of_answer(z: dict, cents: int, answers: dict[str, dict[tuple, int]]) -> bool:
    """Whether one of EMA's routine reason rows (a contractual adjustment) is the posting of payers' answers on file: its
    first and its last posting each on a day EMA posted an answer's check (_answers_posted), and its total, every posting of
    the reason on the line, what those answers carry of the reason over every day EMA posted one of them from the first to
    the last. It is those answers (the trace shows them), never anyone's work on the item (the check of 11 Dec 2026: EMA
    holds a lesion billed twice as one line of two units, and its posting of the other lesion's payment, with that payment's
    own sequestration, held the denied lesion as worked and brought it back as a follow-up; and EMA keeps one total for a
    reason on a line, so a denial priced with its own CO-45 the day it posted and the other lesion's CO-45 posted later make
    one row over two days, the review of 11 Dec 2026). A row with a posting on another day, or of more than the answers
    carry (a person's adjustment, or one beside them), stays work on file."""
    first, last = _day10(z.get("first")), _day10(z.get("last"))
    if not first or not last or first not in answers or last not in answers:
        return False
    k = (str(z.get("grp") or "").upper(), str(z.get("code") or "").upper())
    carried = sum(got.get(k, 0) for d, got in answers.items() if first <= d <= last)
    return carried > 0 and abs(carried - cents) <= 1


def _reason_kind(z: dict) -> tuple[str, int]:
    """(the trace's kind of one EMA reason row, its cents): money put back on the balance, moved to the patient, a routine
    contractual adjustment, else a write-off."""
    cents = int(z.get("contr") or 0) + int(z.get("nonc") or 0)
    grp = str(z.get("grp") or "").upper()
    # an adjustment netting below zero put money back on the balance: the opposite of settling it
    kind = ("ema_adjustment_back" if cents < 0 else "ema_to_patient" if grp in PATIENT_GROUPS else
            "ema_contractual" if (z.get("cls") == "routine" and int(z.get("contr") or 0)) else "ema_writeoff")
    return kind, cents


def _to_first_payer(fx: dict, s: dict, grp: str, company: str) -> bool:
    """Whether an 837 of an item about billing the next payer went back to the first payer (the payer whose answer the item
    rests on): its group or company, or the payer id of the claim that payer answered. A send to the second payer the
    evidence names is never the first payer's, even when one company carries both."""
    from . import states as S
    from .detect import payer_company
    f = fx["item"]
    second = S._ev(f).get("second_payer")
    if second and grp and S._from_second(f, grp, second):
        return False
    first = f.get("payer_group") or ""
    if grp and S._same_payer(grp, first):
        return True
    if company and company == payer_company(first):
        return True
    answered = {x.get("payer_id") for x in fx.get("s837") or [] if x.get("payer_id") and x.get("date")
                and x["date"] <= (f.get("payment_date") or "") and x.get("claim_id") == f.get("patient_control_number")}
    return bool(s.get("payer_id")) and s.get("payer_id") in answered


def describe(t: dict) -> str:
    """One activity in the item's words: what happened and when."""
    words = KIND_WORDS.get(t.get("kind") or "", "an activity").format(
        payer=t.get("payer") or "a payer", cents=usd(abs(int(t.get("cents") or 0))), code=t.get("code") or "a reason code",
        value=t.get("value") or "another value")
    return f"{words} on {day(t.get('date'))}"


def _what(ts: list[dict], n: int = 2) -> str:
    """The newest activities first, at most n named, the rest counted."""
    new = sorted(ts, key=lambda t: (t["date"], t["kind"]), reverse=True)
    text = " and ".join(describe(t) for t in new[:n])
    return text + (f", and {len(new) - n} more" if len(new) > n else "")


def summary(fx: dict) -> dict:
    """What the trace checked and found on the item, by source with dates (the drawer's block, findings.trace):
    {'since', 'found': {source: count}, 'kinds': {kind: newest day}, 'text'}."""
    base = anchor(fx)
    if not base:
        return {"since": None, "found": {}, "kinds": {}, "text": "The trace had no dated evidence to start from, so it "
                "could not check what happened since the listing: check the claim in EMA before working it."}
    ts = touches(fx)
    post = _posting_day(fx, base)
    by: dict[str, list] = defaultdict(list)
    for t in ts:
        by[SOURCE_OF.get(t["kind"], "ema")].append(t)
    parts = []
    for key, label, _kinds in SOURCES:
        xs = sorted(by.get(key) or [], key=lambda t: (t["date"], t["kind"]))
        since = post if key == "ema" else base
        if not xs:
            parts.append(f"{label}: none since {day(since)}")
            continue
        top = xs[-1]
        if key == "837":
            to = ", ".join(sorted({str(t.get("payer") or "a payer") for t in xs}))
            parts.append(f"{label}: {_n(len(xs))} to {to}, the newest on {day(top['date'])}")
        elif key == "ar":
            notes = [t for t in xs if t["kind"] == "ar_note"]
            kinds = sorted({str(t.get("value")) for t in notes if t.get("value")})
            parts.append(f"{label}: {_n(len(xs))}, the newest on {day(top['date'])}" + (f", kind {', '.join(kinds)}" if kinds else ""))
        else:
            parts.append(f"{label}: {_n(len(xs))}, the newest {describe(top)}")
    from . import states as S
    ev = S._ev(fx["item"])
    # (a claim answered in part, NA1 and NA9: its payer did answer its other lines, so the trace says which it looked for)
    of = f" for {', '.join(ev['codes'])}" if ev.get("answered_in_part") and ev.get("codes") else ""
    lead = (f"The trace found nothing{of} since {anchor_words(fx)}" if not ts else f"The trace{of} since {anchor_words(fx)}")
    found = {key: len(by.get(key) or []) for key, _l, _k in SOURCES}
    kinds: dict[str, str] = {}
    for t in ts:
        kinds[t["kind"]] = max(kinds.get(t["kind"], ""), t["date"])
    return {"since": base, "found": found, "kinds": kinds, "text": (lead + ": " + "; ".join(parts) + ".")[:700]}


# ---------------------------------------------------------------------------------------------------- 2. the hook
def _settled(fx: dict, newest: str, ts: list[dict]) -> dict | None:
    """EMA shows the item's lines at $0, each line's totals reconcile to the cent (charge = insurance paid + contractual +
    written off + the patient's payments and adjustments + the balance), money came in, nothing was written off since the
    listing (a write-off is a person's decision, never a settlement), on a report dated on or after the newest evidence:
    the proof, else None. Lines whose patients' payments EMA could not tie to one line (several) prove nothing."""
    from . import states as S
    lines = fx["ema"]["lines"]
    if not lines or any(t["kind"] == "ema_writeoff" for t in ts):
        return None
    # a settlement is money that came in since the listing: the listing's own payment is part of what the item rests on, and a
    # $0 reached by adjustments alone (a denied rest adjusted off with a routine contractual code) is money still recoverable
    if not any(t["kind"] in MONEY_KINDS and int(t.get("cents") or 0) > 0 for t in ts):
        return None
    # a write-off posted on the listing's own posting day is left out of the activities (it is the listing's evidence), but it
    # is money written off all the same: a person's decision, never a settlement
    base = anchor(fx)
    for z in fx["ema"]["reasons"]:
        kind, cents = _reason_kind(z)
        if kind == "ema_writeoff" and cents > 0 and (_day10(z.get("last")) or _day10(z.get("first"))) >= base:
            return None
    rows = []
    for ln in lines:
        parts = {k: int(ln.get(k) or 0) for k in ("charges", "ins_paid", "contractual", "noncontractual", "pat_paid_joined",
                                                  "pat_adj_joined", "balance")}
        if parts["balance"] != 0 or ln.get("pat_join") == "several" or parts["charges"] <= 0:
            return None
        if parts["charges"] != sum(v for k, v in parts.items() if k != "charges"):
            return None
        rows.append((ln, parts))
    tot = S._ema_line_totals(fx)
    asof = max((_day10(ln.get("as_of")) for ln, _p in rows), default="")
    if not asof or asof < newest or tot["ins_paid"] + tot["pat_paid"] <= 0:
        return None
    text = (f"EMA shows the line at $0 since the activity of {day(newest)}: charge {usd(tot['charges'])} = insurance paid "
            f"{usd(tot['ins_paid'])} + contractual {usd(tot['contractual'])} + written off {usd(tot['noncontractual'])} + the "
            f"patient's {usd(tot['pat_paid'] + tot['pat_adj'])} (EMA's report of {day(asof)})")
    return {"rule": RULE_SETTLED, "cents": 0, "date": newest, "payer": None, "source": "production", "text": text,
            "charges": tot["charges"], "ins_paid": tot["ins_paid"], "contractual": tot["contractual"],
            "noncontractual": tot["noncontractual"], "patient": tot["pat_paid"] + tot["pat_adj"], "balance": 0, "as_of": asof}


def _answer_after(fx: dict, held: list[dict], newest: str) -> dict | None:
    """The newest payer's answer dated on or after the newest held activity: an 835 processing or EMA's posting of an
    answer, from the item's payer or a payer the claim was sent to since (states._payer_answers_after). An answer the
    same day as the activity counts as after it: an item is never held on a day its payer answered."""
    from . import states as S
    since = _add(newest, -1)
    sent_to = sorted({str(t["group"]) for t in held if t.get("group")})
    got = S._payer_answers_after(fx, since, sent_to) if since else []
    # the 835s of the service from any payer the trace saw (a payer the rules do not tie to the item answered it too)
    for t in touches(fx):
        if t["kind"] in ("payer_answer", "payer_paid") and t["date"] >= newest:
            got.append({"date": t["date"], "source": "835", "paid": int(t.get("cents") or 0), "status": t.get("status"),
                        "payer": t.get("payer"), "group": None, "codes": list(t.get("codes") or [])})
    if not got:
        return None
    # the newest; on one day a payment before a $0 answer, and an answer that names its reasons before one that does not
    return max(got, key=lambda a: (a["date"] or "", a.get("status") != "22", int(a.get("paid") or 0), len(a.get("codes") or [])))


def _next_step(fx: dict, a: dict, held: list[dict]) -> str:
    """What to do with a payer's answer that came after the work: the rest of a part payment, the records asked for, the
    reversal, else the next level of appeal (or a corrected claim when the answer names something to fix)."""
    from . import states as S
    codes = {str(c).split("-")[-1] for c in a.get("codes") or []}
    if int(a.get("paid") or 0) > 0:
        tot = S._ema_line_totals(fx)
        rest = f" ({usd(tot['balance'])} is still open in EMA)" if tot["n"] and tot["balance"] > 0 else ""
        return f"check what is still open{rest} and appeal the rest"
    if a.get("status") == "22":
        return "work the reversal: the payer took its answer back"
    if codes & set(RECORDS_CARCS):
        return "send the records the payer asks for"
    if any(t["kind"] in RESEND_KINDS for t in held):
        return "the claim sent again was denied too: appeal at the next level, or correct what the denial names"
    return "appeal at the next level, or send a corrected claim if the denial names something to fix"


def _answer_words(a: dict) -> str:
    who = a.get("group") or a.get("payer") or "the payer"
    if int(a.get("paid") or 0) > 0:
        return f"{who} paid {usd(a['paid'])} on {day(a['date'])}"
    if a.get("status") == "22":
        return f"{who} reversed its answer on {day(a['date'])}"
    codes = [c for c in a.get("codes") or [] if c]
    return f"{who} answered again on {day(a['date'])}" + (f" ({', '.join(codes[:3])})" if codes else " with $0.00")


def held_of(fx: dict) -> list[dict]:
    """The activities that can hold the item: the handled-evidence kinds since its listing evidence, less those dated on or
    before the day a person last set the item back to To do. A person's To do is theirs (states._skin_policy; _work_seen drops
    RemitWatch's own marks the same way): what they had on file when they chose it never holds the item again, and only an
    activity dated after it can."""
    held = [t for t in touches(fx) if t["kind"] in HANDLED_KINDS]
    todo = _todo_day(fx)
    return [t for t in held if t["date"] > todo] if todo else held


def _todo_day(fx: dict) -> str:
    """The practice day a person last set the item to To do (a manual status line to 'open'), else ''."""
    from . import states as S
    rw = fx.get("rw")
    events = rw.get("events") if isinstance(rw, dict) else None
    return max((S._pday(e.get("at")) for e in events or [] if e.get("kind") == "manual" and e.get("to") == "open"), default="")


def decide(fx: dict, res: dict, today: str, put) -> dict | None:
    """The last fallback of states._decide, after every named rule: an item with activity of a handled-evidence kind since
    its listing evidence is not untouched Work now. Settled with proof: done. A payer's answer on or after that activity:
    Work now at once with the answer and the next step. Else it waits WAIT_DAYS from the newest such activity, then is
    Work now again. None when there is no such activity (the item stays as the named rules left it)."""
    ts = touches(fx)
    held = held_of(fx)
    if not held:
        return _priced_again(fx, res, today, put)
    base = anchor(fx)
    newest = max(t["date"] for t in held)
    top = max(held, key=lambda t: (t["date"], t["kind"]))
    rows = [{"source": t["source"], "kind": "activity", "date": t["date"], "text": describe(t)} for t in held[-5:]]
    res["touched"] = {"kind": top["kind"], "date": top["date"], "since": base, "kinds": sorted({t["kind"] for t in held})}
    newest_any = max([newest] + [t["date"] for t in ts])
    proof = _settled(fx, newest_any, ts)
    if proof:
        res["proof"] = proof
        res["appeal_block"] = "paid"
        return put("done", RULE_SETTLED, f"Settled since {anchor_words(fx)}: {_what(held, 1)}; {proof['text']}",
                   rows + [{"source": "production", "kind": "proof", "date": proof["as_of"], "text": proof["text"]}])
    a = _answer_after(fx, held, newest)
    if a:
        # the owner (2 Dec 2026): worked once is never done. The payer answered the work: the answer is the evidence
        res["touched"]["answer"] = a["date"]
        text = (f"Worked since {anchor_words(fx)} ({_what(held, 1)}), and {_answer_words(a)}: {_next_step(fx, a, held)}.")
        return put("work_now", RULE_ANSWERED, text[:300],
                   rows + [{"source": "835" if a.get("source") == "835" else "production", "kind": "answer", "date": a["date"],
                            "text": _answer_words(a)}])
    lead = f"Something happened on this claim since {day(base)}: {_what(held)}. Check it before working it."
    follow = _follow_day(fx["item"], newest, today)
    due = _due_by(res, today)
    if due and due[0] < follow:
        # a wait never costs a window: like the named waits (states._follow), the item is back on Work now FOLLOW_UP_MARGIN
        # days before its next deadline, or at once when that is closer than the margin (an item held past every window
        # would go from Waiting straight to Expired: states._decide expires it before this hook runs)
        follow, dl = due
        if follow > today:
            res["appeal_block"] = "waiting"
            return put("waiting", RULE, (lead + f" It comes back on {day(follow)}, {_margin_words()} before its deadline of "
                                                f"{day(dl)}, unless something settles it.")[:300], rows, follow=follow)
        return put("work_now", RULE_BACK, (f"Its deadline of {day(dl)} is too near to wait for an answer. " + lead
                                           + " Then work what is still open.")[:300], rows, follow=follow)
    if follow > today:
        res["appeal_block"] = "waiting"
        return put("waiting", RULE, (lead + f" It comes back on {day(follow)} unless something settles it.")[:300], rows,
                   follow=follow)
    got = put("work_now", RULE_BACK, (f"Nothing settled it by {day(follow)}. " + lead + " Then work what is still open.")[:300],
              rows, follow=follow)
    return silence.mark(got, RULE_BACK, follow, f"something happened on this claim since {day(base)}", silence.CHECK)


def _priced_again(fx: dict, res: dict, today: str, put) -> dict | None:
    """The payer's newer answer that priced the service, known only from EMA (the hand read of 29 Dec 2026): a $0 answer of the item's own
    payer posted after this refusal, its remittance not on file, with a routine write-down that day and no reason for refusing, and money
    still open on the line. The first answer's reason is no longer the payer's word, so nobody sends what it asked for: the newer answer is
    looked up first. None when there is no such answer, or a person has worked the item."""
    from . import states as S
    from .settled import same_company
    f = fx["item"]
    base = anchor(fx)
    if not base or res.get("person") or not f.get("payment_date") or not f.get("line_key") or (f.get("signal") or "") in NEXT_PAYER_SIGNALS:
        return None
    post, tot = _posting_day(fx, base), S._ema_line_totals(fx)
    late = [p for p in fx["ema"]["pays"] if _day10(p.get("posted")) > post and same_company(p.get("group"), f.get("payer_group"))]
    if not late or tot["n"] != 1 or tot["balance"] <= 0:
        return None
    last = max(late, key=lambda p: _day10(p["posted"]))
    on = _day10(last["posted"])
    if last.get("in_835") or _remitted_as(fx, last) or any(int(p.get("cents") or 0) for p in late):
        return None
    cut: dict[str, int] = defaultdict(int)
    for z in fx["ema"]["reasons"]:
        if on not in (_day10(z.get("first")), _day10(z.get("last"))) or str(z.get("grp") or "").upper() == "PR":
            continue
        kind, cents = _reason_kind(z)
        if kind != "ema_contractual" or cents <= 0 or _day10(z.get("first")) != on:
            return None                 # a refusal, a person's write-off or a correction posted that day: not a plain price
        cut[f"{str(z.get('grp') or '').upper()}-{z.get('code')}"] += cents
    if not cut:
        return None
    S._size(res, tot["balance"], "newer_answer_open")
    who = last.get("group") or item_payer(f, "The payer")
    text = (f"{who} answered again on {day(on)}, after this refusal: EMA shows $0 paid and {usd(sum(cut.values()))} written down "
            f"({', '.join(sorted(cut))}), and that remittance is not on file here. Look it up first. What it left to the patient is billed to "
            f"the patient ({usd(tot['balance'])} is open in EMA); a new refusal is worked by its own reason.")
    return put("work_now", RULE_ANSWERED, text, [{"source": "production", "kind": "answer", "date": on, "text": text[:text.index(". ")]}])


def _margin_words() -> str:
    from . import states as S
    return "two weeks" if S.FOLLOW_UP_MARGIN == 14 else f"{S.FOLLOW_UP_MARGIN} days"


def _due_by(res: dict, today: str) -> tuple[str, str] | None:
    """(the day a held item must be back on Work now, the deadline it is for): FOLLOW_UP_MARGIN days before the item's next
    deadline still ahead (its own, or its last window once its own has passed), the cap states._follow puts on the named
    waits. None when the item has no deadline ahead (no dates at all; past every window it is expired before the hook)."""
    from . import states as S
    own = _day10(res.get("deadline"))
    last = _day10((res.get("last_window") or {}).get("date"))
    ahead = [d for d in (own, last) if d and d >= today]
    if not ahead:
        return None
    dl = min(ahead)
    return (_add(dl, -S.FOLLOW_UP_MARGIN) or dl), dl


def _follow_day(f: dict, newest: str, today: str) -> str:
    """The day a held item comes back: WAIT_DAYS after the first run that saw the activity (an activity a late feed
    brought still gets its wait), or after a newer one. The item's last stored state carries the day from run to run
    (detect passes it as _prev_state_rule and _prev_follow_up_on; the drawer reads the stored row)."""
    prev_rule = f["_prev_state_rule"] if "_prev_state_rule" in f else f.get("state_rule")
    prev_follow = _day10(f["_prev_follow_up_on"] if "_prev_follow_up_on" in f else f.get("follow_up_on"))
    own = _add(newest, WAIT_DAYS) or today
    if prev_rule == silence.RULE:
        # its wait was over, and it was held only because EMA's reports ended before that day (remitwatch.silence): the newer report
        # decides it now. Only something newer than what started the wait starts another
        return max(_day10(f["_prev_due"] if "_prev_due" in f else silence.due_of(f)) or own, own)
    if prev_rule == RULE and prev_follow:
        return max(prev_follow, own)                    # the wait it started, or a newer activity's
    if prev_rule == RULE_BACK and prev_follow and own <= prev_follow:
        return prev_follow                              # it came back, and nothing newer happened since
    return max(own, _add(today, WAIT_DAYS) or today)   # first seen by this run: its wait starts today


# ------------------------------------------------------------------------------------------------ 3. the miss record
DDL = """
CREATE TABLE IF NOT EXISTS hindsight_listed (finding_id TEXT PRIMARY KEY, listed_on TEXT, signal TEXT, payer_group TEXT,
  code TEXT, reason TEXT, cents INTEGER) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS hindsight_misses (finding_id TEXT NOT NULL, how TEXT NOT NULL, on_day TEXT, listed_on TEXT,
  signal TEXT, payer_group TEXT, code TEXT, reason TEXT, said TEXT, cents INTEGER, kind TEXT, kind_date TEXT, kinds TEXT,
  run_id TEXT, PRIMARY KEY (finding_id, how)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS ix_hindsight_misses_on ON hindsight_misses(on_day);
"""
TABLES = ("hindsight_listed", "hindsight_misses")
LAST_META = "hindsight:last_event"   # the newest finding_events id the miss record has read (ids, never a clock)
CHUNK = 1000                        # items whose facts are gathered at once (a serverless run's memory stays flat)
# how a miss was found: the rules on a later run, a person's status with that reason, a one-click report
HOW_WORDS = {"rules": "a later run of the rules", "person": "a person closed it as already worked or paid",
             "one_click": "a one-click report"}
# what a person's closing note says (the reason chips of the status form, remitwatch/static/features.js ST_REASONS, and
# the same words typed): matched in SQL, kept as a code word, never the note itself
SAID = (("already_paid", "%already paid%"), ("already_worked", "%already worked%"), ("duplicate", "duplicate claim%"),
        ("patient_share", "patient's share%"))


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(DDL)


def _table(conn: sqlite3.Connection, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def _reason(carc: Any) -> str:
    c = str(carc or "").strip().upper()
    m = re.match(r"^(?:CO|OA|PI|PR|CR)?-?([A-Z0-9]{1,4})$", c) if c else None
    return m.group(1) if m else c[:12]


def _listed_now(conn: sqlite3.Connection, today: str) -> dict[str, dict]:
    """The billers' list as the run leaves it: open items on Work now, and waiting ones whose follow-up day has come."""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(findings)")}
    if "work_state" not in cols:
        return {}
    pick = [c if c in cols else f"NULL AS {c}" for c in ("finding_id", "signal", "payer_group", "procedure_code", "carc",
                                                          "shortfall_cents", "first_seen")]
    fu = "OR (work_state = 'waiting' AND follow_up_on <= ?)" if "follow_up_on" in cols else ""
    cur = conn.execute(f"""SELECT {', '.join(pick)} FROM findings WHERE COALESCE(stale, 0) = 0
                           AND status IN ('open','in_progress','appealed') AND (work_state = 'work_now' {fu})""",
                       (today,) if fu else ())
    names = [d[0] for d in cur.description]
    return {r[0]: dict(zip(names, r)) for r in cur.fetchall()}


def _person_closures(conn: sqlite3.Connection, after_id: int) -> dict[str, tuple[str, str]]:
    """The items a person closed (events after `after_id`) with a note that says already paid, already worked, a
    duplicate or the patient's share: {finding id: (what it said, the day)}. The note is read by SQL only, never kept."""
    if not _table(conn, "finding_events"):
        return {}
    out: dict[str, tuple[str, str]] = {}
    for said, like in SAID:
        for fid, at in conn.execute(
                """SELECT finding_id, MAX(at) FROM finding_events WHERE id > ? AND kind = 'manual'
                   AND to_status IN ('dismissed', 'resolved', 'lost') AND lower(COALESCE(note, '')) LIKE ?
                   GROUP BY finding_id""", (after_id, like)):
            if fid and fid not in out:
                out[fid] = (said, _day10(at))
    return out


def _reported(conn: sqlite3.Connection) -> dict[str, str]:
    """The items a person reported with one click as already worked or paid (the one-click report's table, item_reports,
    when this store has it), not undone: {finding id: the day}. Read whole each run: a miss row is kept once per item."""
    if not _table(conn, "item_reports"):
        return {}
    cols = {r[1] for r in conn.execute("PRAGMA table_info(item_reports)")}
    if "finding_id" not in cols:
        return {}
    at = next((c for c in ("at", "created_at", "reported_at") if c in cols), None)
    undone = " WHERE undone_at IS NULL" if "undone_at" in cols else ""
    return {fid: _day10(d) for fid, d in conn.execute(f"SELECT finding_id, {at or 'NULL'} FROM item_reports{undone}") if fid}


def _rows_of(conn: sqlite3.Connection, fids: list[str]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for i in range(0, len(fids), 500):
        part = fids[i:i + 500]
        cur = conn.execute(f"SELECT * FROM findings WHERE finding_id IN ({','.join('?' * len(part))})", part)
        names = [d[0] for d in cur.description]
        out.update({r[0]: dict(zip(names, r)) for r in cur.fetchall()})
    return out


def _moved_by(row: dict, fx: dict | None, ts: list[dict]) -> dict | None:
    """The activity that took an item off the billers' list, as far as the trace can tell: for the trace's own wait, the
    newest handled activity that holds it (held_of); for any other rule (its settled closure included), the newest
    activity of any kind on file, since anything dated after the listing can be what moved it. None when there is none."""
    pool = held_of(fx) if (row.get("state_rule") == RULE and fx is not None) else ts
    return max(pool, key=lambda t: (t["date"], t["kind"])) if pool else None


def _acted_since(conn: sqlite3.Connection, listed: dict[str, str]) -> set[str]:
    """The items a person acted on (any line of its history not the run's own) on or after the day each was listed. A
    status change the person undid and the Undo itself are no act (actions.UNDONE, UNDO: the item is as it was)."""
    from . import states as S
    from .actions import UNDO, UNDONE
    out: set[str] = set()
    if not listed or not _table(conn, "finding_events"):
        return out
    fids = sorted(listed)
    for i in range(0, len(fids), 500):
        part = fids[i:i + 500]
        for fid, at in conn.execute(f"""SELECT finding_id, MAX(at) FROM finding_events WHERE finding_id IN ({','.join('?' * len(part))})
                                        AND COALESCE(actor, '') != 'system' AND COALESCE(kind, '') NOT IN (?, ?) GROUP BY finding_id""",
                                    (*part, UNDONE, UNDO)):
            if at and S._pday(at) >= listed[fid]:
                out.add(fid)
    return out


def _meta(conn: sqlite3.Connection, key: str) -> Any:
    if not _table(conn, "meta"):
        return None
    r = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return r[0] if r else None


def record(conn: sqlite3.Connection, *, today: str, run_id: str | None = None, now: str | None = None) -> dict:
    """The run's miss record (selfcheck.after_detection, a run that was not held). An item that was on the billers' list
    after the run before and is off it now, other than by its deadline or a person's status or work since its listing,
    because of evidence dated on or before the day it was listed (_moved_by: what took it off the list, never merely
    something else on file): listed on what the rules could have known (how 'rules'). An item a person
    closed since the last record with a note that says already paid or worked (or a one-click report): how 'person' or
    'one_click', with the newest evidence on file before its listing, or none_on_file. One row per item and way; the
    billers' list is kept for the next run. Counts for the run's manifest."""
    from . import states as S
    ensure_schema(conn)
    conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
    try:
        after_id = int(_meta(conn, LAST_META) or 0)
    except (TypeError, ValueError) as exc:
        from .runlog import caught
        caught(exc, "hindsight.last_event")
        after_id = 0                    # a value this build did not write: read every closure again (the rows are kept once)
    last_id = conn.execute("SELECT MAX(id) FROM finding_events").fetchone()[0] if _table(conn, "finding_events") else None
    prev = {r[0]: {"listed_on": r[1]} for r in conn.execute("SELECT finding_id, listed_on FROM hindsight_listed")}
    cur = _listed_now(conn, today)
    left = {fid for fid in prev if fid not in cur}
    people = {fid: ("person", said, d) for fid, (said, d) in _person_closures(conn, after_id).items()}
    for fid, d in _reported(conn).items():
        people.setdefault(fid, ("one_click", "already_worked_or_paid", d))
    fids = sorted(left | set(people))
    out: list[tuple] = []
    for i in range(0, len(fids), CHUNK):
        part = fids[i:i + CHUNK]
        rows = _rows_of(conn, part)
        present = [dict(rows[f]) for f in part if f in rows]
        facts = S.facts_of(conn, present, today=today) if present else {}
        acted = _acted_since(conn, {f: _day10((prev.get(f) or {}).get("listed_on")) or _day10((rows.get(f) or {}).get("first_seen"))
                                    or today for f in part if f in left and f not in people})
        for fid in part:
            row = rows.get(fid)
            if row is None:
                continue
            listed_on = _day10((prev.get(fid) or {}).get("listed_on")) or _day10(row.get("first_seen")) or today
            ts = touches(facts[fid]) if fid in facts else []
            before = [t for t in ts if t["date"] <= listed_on]
            how, said, on_day = people.get(fid) or (None, None, today)
            if how is None:
                # left by the rules: a miss only when what moved it off the list is evidence dated on or before the day it was
                # listed (a late feed, or a source the rules did not read). An item past its last window, closed by a
                # person's status, or acted on by a person since its listing (a Sent, a Start, a note) did not leave on
                # that evidence; nor did one whose evidence is dated after its listing (the rules could not have known it)
                if row.get("work_state") == "expired" or (row.get("status") or "open") not in OPEN or fid in acted:
                    continue
                k = _moved_by(row, facts.get(fid), ts)
                if k is None or k["date"] > listed_on:
                    continue
                how = "rules"
            else:
                k = max(before, key=lambda t: (t["date"], t["kind"])) if before else None
            out.append((fid, how, on_day or today, listed_on, row.get("signal") or "", row.get("payer_group") or "",
                        row.get("procedure_code") or "", _reason(row.get("carc")), said, int(row.get("shortfall_cents") or 0),
                        k["kind"] if k else "none_on_file", k["date"] if k else None,
                        json.dumps(sorted({t["kind"] for t in before})), run_id))
    conn.commit()       # the facts were read through tables of their own, which keep the store as it was then in view: a write from it
    #                     is refused once anybody has saved something since
    conn.executemany("""INSERT OR IGNORE INTO hindsight_misses (finding_id, how, on_day, listed_on, signal, payer_group, code,
                        reason, said, cents, kind, kind_date, kinds, run_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", out)
    conn.execute("DELETE FROM hindsight_listed")
    keep = []
    for fid, r in cur.items():
        # the day it was first on the list: kept from the run before, else the day it was first seen on the first run
        # (the store's own history), else today
        on = (prev.get(fid) or {}).get("listed_on") or (_day10(r.get("first_seen")) if not prev else "") or today
        keep.append((fid, min(on, today), r.get("signal") or "", r.get("payer_group") or "", r.get("procedure_code") or "",
                     _reason(r.get("carc")), int(r.get("shortfall_cents") or 0)))
    conn.executemany("INSERT INTO hindsight_listed (finding_id, listed_on, signal, payer_group, code, reason, cents) "
                     "VALUES (?,?,?,?,?,?,?)", keep)
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (LAST_META, str(last_id or after_id)))
    conn.commit()
    by = Counter(r[1] for r in out)
    return {"listed": len(keep), "left": len(left), "misses": len(out), "by_how": dict(by),
            "by_kind": dict(Counter(r[10] for r in out))}


def week_summary(conn: sqlite3.Connection, today: str) -> dict:
    """The misses recorded in the 7 days to `today`, by evidence kind, by way found and by pattern (signal, payer group,
    code, reason, kind), in counts and dollars: the weekly self-audit keeps it, the weekly email lists it."""
    d0 = _add(today, -6) or today
    out: dict = {"from": d0, "to": today, "n": 0, "cents": 0, "by_kind": [], "by_how": {}, "patterns": []}
    if not _table(conn, "hindsight_misses"):
        return out
    kinds: dict[str, list] = defaultdict(lambda: [0, 0])
    pats: dict[tuple, list] = defaultdict(lambda: [0, 0])
    hows: Counter = Counter()
    seen: set = set()
    for fid, how, sig, grp, code, rsn, kind, cents in conn.execute(
            """SELECT finding_id, how, signal, payer_group, code, reason, kind, cents FROM hindsight_misses
               WHERE on_day >= ? AND on_day <= ? ORDER BY finding_id, how""", (d0, today)):
        hows[how] += 1
        if fid in seen:
            continue            # an item found both ways counts once in the dollars
        seen.add(fid)
        out["n"] += 1
        out["cents"] += int(cents or 0)
        kinds[kind][0] += 1
        kinds[kind][1] += int(cents or 0)
        p = pats[(sig, grp, code, rsn, kind)]
        p[0] += 1
        p[1] += int(cents or 0)
    out["by_kind"] = sorted(([k, v[0], v[1]] for k, v in kinds.items()), key=lambda x: (-x[1], -x[2], x[0]))
    out["by_how"] = dict(hows)
    out["patterns"] = sorted(([*k, v[0], v[1]] for k, v in pats.items()), key=lambda x: (-x[5], -x[6], x[:5]))[:10]
    return out


def week_lines(s: dict) -> list[str]:
    """The weekly email's section: the items listed this week that were already handled, by the evidence that showed it."""
    out = ["## Listed but already handled"]
    if not s.get("n"):
        return out + ["No item was found listed but already handled this week.", ""]
    kinds = ", ".join(f"{KIND_NAMES.get(k, k)} ({n:,})" for k, n, _c in s.get("by_kind") or [])
    out.append(f"Listed but already handled: {s['n']:,} items, {usd(s['cents'])}; the evidence that showed it: {kinds}.")
    hows = ", ".join(f"{HOW_WORDS.get(h, h)} ({n:,})" for h, n in sorted((s.get("by_how") or {}).items()))
    if hows:
        out.append(f"How they were found: {hows}.")
    for sig, grp, code, rsn, kind, n, cents in s.get("patterns") or []:
        what = " · ".join(x for x in (sig, grp or "any payer", code or "any code", rsn and f"reason {rsn}") if x)
        out.append(f"- {what}: {n:,} items, {usd(cents)} ({KIND_NAMES.get(kind, kind)})")
    out.append("These are for people to fix the rules that missed them: nothing here changes a rule, a state or the ranking.")
    return out + [""]


def bundle_part(conn: sqlite3.Connection, days: int = 30, today: str | None = None) -> dict:
    """The misses of the last `days` days to `today` (the practice's today when not given) for the diagnostic bundle:
    finding ids, ways found, kinds, codes, payer groups, counts and dollars (never a note or a date of one claim)."""
    if not _table(conn, "hindsight_misses"):
        return {"count": 0, "cents": 0, "by_kind": {}, "items": []}
    if today is None:
        from .runtime import practice_today
        today = practice_today()
    d0 = _add(today, -days) or today
    items = [{"finding_id": fid, "how": how, "kind": kind, "signal": sig, "payer_group": grp, "code": code, "reason": rsn,
              "cents": int(cents or 0)}
             for fid, how, kind, sig, grp, code, rsn, cents in conn.execute(
                 """SELECT finding_id, how, kind, signal, payer_group, code, reason, cents FROM hindsight_misses
                    WHERE on_day >= ? ORDER BY on_day DESC, finding_id LIMIT 500""", (d0,))]
    by: dict[str, list] = defaultdict(lambda: [0, 0])
    for it in items:
        by[it["kind"]][0] += 1
        by[it["kind"]][1] += it["cents"]
    return {"count": len(items), "cents": sum(i["cents"] for i in items), "by_kind": {k: {"n": v[0], "cents": v[1]} for k, v in by.items()},
            "items": items}
