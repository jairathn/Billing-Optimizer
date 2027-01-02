"""
Archive rules: what the 835 archive alone says about the run's items, before they are saved.

These are the rule gaps that need no EMA data (amendment section 7; the why-missed lens). Each rule is a pure function
over a SQLite connection and the Detector's in-memory items (the finding dicts of Detector.findings, before save), and
returns actions with proof rows. The rules never write to the store and never change an item: evaluate() runs them and
settles which action wins for each item, and apply_actions() applies that to a running Detector at its three hook points
(hook_expected, hook_archive_rules, hook_fold below; the needs file of unit B2 gives the hook bodies).

Actions (each has 'action', 'rule', 'finding_id' where it concerns an item, 'strength' and 'proof'):
  close_with_proof  the archive proves the money was paid: what Detector._mark_paid needs ('paid_date', 'paid_cents',
                    'note', 'detail'). Used only where a payment that still stands proves it.
  reclassify        the item stays listed but is not what its signal says: 'reclass' (a code), 'label', 'hint' (one plain
                    sentence), 'shortfall_cents' (its new size, or None to keep it) and 'state_hint' ('work_now',
                    'waiting' or 'done': the state remitwatch.states should weigh)
  fold_into         a repeat listing of one service: 'into' is the item that carries it
  raise_item        a line no rule lists today: a proto-finding for Detector._emit ('signal', 'category', 'severity',
                    'actionable', 'title', 'line_key', 'claim_key', 'expected_cents', 'shortfall_cents', 'carc', 'rarc',
                    'evidence', 'hint', 'who_should_pay', 'what_to_fix')
  hide_match        an item that a hide rule at payer x code x modifier x reason grain covers ('hide_rule', 'hide_key')
  expected_cents    a fair expected amount where an item has none ('expected_cents', 'shortfall_cents', 'basis')
'strength' is 'proven' (the archive shows it on the item's own service) or 'likely' (one remittance says so, another one
the archive lacks would prove it). A 'likely' action is a hint only: apply_actions never closes an item on it and never
changes its dollars (the size it would set waits in evidence['archive_rule']['proposed_shortfall_cents'] for a person).

Money is what a claim paid. A claim that lists more on its lines than it pays (CLP04), the gap taken by claim-level
adjustments (a reprocessing that repeats an earlier payment and cancels it with OA-23 or B13, a secondary that lists the
primary's part on its lines), pays each line only its share: _restated_claims. One company's plans of different kinds
(its Medicaid plan, its Medicare Advantage plan) are different payers (_two_plans). A fold never removes an item a
person worked (worked_ids).

Proof rows have the shape of a story row (remitwatch.story): {'date', 'source': '835', 'kind', 'payer', 'amount_cents',
'codes': [{'code', 'meaning'}], 'text', 'decisive'} plus keys that find the 835 row again ('line_key', 'claim_key',
'trace', 'claim_status', 'code', 'units', 'allowed_cents'). They belong in an item's evidence, which stays in the store;
nothing here logs them.

The rules:
  1  same_payer_paid_before  a denial or short pay on a line the same payer had already paid: reclassified, never closed
  2  other_payer_paid_first  a denial after another payer paid the line (a second payer's answer, or a plan that is not the
                             patient's): not a recoverable denial; says who paid and what is left of the patient's share
  3  units_split             a denial or short pay that is a units split across lines of one code
  4  short_pay_topped_up     a short payment the same payer later topped up (same bill, a later remittance, any check)
  5  same_day_answers        two answers on one day for one line: the payer's reversal of the item's answer and its new
                             answer, a line the payer split across two claims (MA15), a payment on another remittance the
                             same day, and a whole-claim denial answered on another claim of the bill the same day; and a
                             claim the practice voided afterwards
  6  second_payer_share      a secondary that paid less than half the expected amount paid its share of what the primary
                             left: not an underpayment, and not a denial left unpaid
  7  fold_repeat_denials     one item per service: a payer's older listings of a line fold into its newest answer, whatever
                             the reason (a copy's denial into the payer's own answer; a wrong payer's into the right one's)
  8  pr_group_denials        PR denials that are not deductible, coinsurance or copay (PR-288, PR-27, PR-26, PR-200,
                             PR-49, PR-204) and CO-147: raise the item the archive shows, who should pay and what to fix
  9  hide_matches            hide rules at payer x code x modifier x reason grain (hide_match, hide_sql)
  10 drug_expected           a fair expected amount for drugs and skin substitutes: the payer's own median allowed per unit

Memory: the archive view (Archive) is read once per hook call that needs it and released (Archive.release) before the
call returns, so the Detector's later steps never carry it; its answers and claims refer to each other and would
otherwise wait for the cycle collector.

Efficiency (tests/test_efficiency.py): the compact serverless store has almost no secondary indexes. Every statement here
is one pass over a table, or lookups by a primary key or by one of the compact store's two indexes (lines by claim, claims
by claim id) driven from a temporary key table. None looks a table up once per row of another. The SQL stays within
SQLite 3.40 and never names an outer table inside a correlated subquery's ORDER BY.
"""
from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import nullcontext
from functools import lru_cache
from statistics import median
from typing import Any, Callable, Container, Iterable, Mapping, Sequence

from . import cancelled as cancelled_claims, on_patient, part_cut, runlog, twin_lines
from .codes import DRUG_RE, INJURY_CARCS, PAPER_CARCS, SKIN_SUBSTITUTE_RE, answered_again_that_day, carc_text, code_category, component_of, is_unlisted, one_line, names_medicaid_plan, own_line_number, payer_group_kind, rarc_text, whose

CHUNK = 500
PAYMENT_STATUSES = ("1", "2", "3", "19", "20", "21")
PRIMARY_STATUSES = ("1", "19")
# CARC 22 (covered by another payer) or 23 (the prior payer's adjudication), by the payer: the answer was processed after
# another payer's, whatever claim status it reports (states.AFTER_OTHER_CARCS, detect.AFTER_OTHER_CARCS)
AFTER_OTHER_CARCS = frozenset({"22", "23"})


def _after_other_payer(x) -> bool:
    """This answer was processed after another payer's (CARC 22 or 23 on its line or its claim, by the payer): a supplement
    answering with claim status 1 pays its share as second payer, never another plan's payment as primary (F1's
    fx-ledger-r1-3 reads it the same way in states.paid_proof and detect._taken_back_items). An answer that paid nothing says so
    under the patient's group too (PR-22)."""
    claim = getattr(x, "claim", None)
    return any(r in AFTER_OTHER_CARCS and (g != "PR" or r == "22" and not x.paid) for g, r, _c in list(x.adj or []) + list(getattr(claim, "adj", None) or []))
SECONDARY_STATUSES = ("2", "3", "20", "21")
REVERSAL_STATUS = "22"
COST_SHARE_CARCS = frozenset({"1", "2", "3"})           # the patient's deductible, coinsurance and copay: never a denial
# reasons that only restate a payer's pricing or a prior payer's part (as detect.IGNORE_CARCS): not a denial
PRICING_CARCS = frozenset({"45", "253", "144", "23", "94", "187", "59", "131", "237", "A2", "P1", "W1", "3", "2", "1"})
# a restatement piece (a payer repeating part of an earlier answer as its own line) carries one of these and nothing else
RESTATE_REASONS = PRICING_CARCS | {"B13"}
# modifiers that make a second line of one code another unit (another site, a repeat procedure), not the same line again
DISTINCT_MODS = frozenset({"59", "XS", "XE", "XU", "XP", "76", "77", "91", "RT", "LT", "50", "E1", "E2", "E3", "E4", "FA", "F1",
                           "F2", "F3", "F4", "F5", "F6", "F7", "F8", "F9", "TA", "T1", "T2", "T3", "T4", "T5", "T6", "T7", "T8", "T9"})
MIN_DRUG_LINES = 3              # paid lines of the payer's own a drug's expected amount needs
NO_CODE = frozenset({"99024", "G2211"})                 # post-op visits and G2211 are not appealed (as detect.py)
ROUNDING_CENTS = 100            # $1 or less is rounding, on no list (the owner's decision of 22 Dec 2026)

R_PAID_BEFORE = "same_payer_paid_before"
R_OTHER_PAYER = "other_payer_paid_first"
R_UNITS = "units_split"
R_TOPPED_UP = "short_pay_topped_up"
R_SAME_DAY = "same_day_answers"
R_SECOND = "second_payer_share"
R_FOLD = "fold_repeat_denials"
R_PR = "pr_group_denials"
R_HIDE = "hide_matches"
R_DRUG = "drug_expected"
RULES = (R_SAME_DAY, R_TOPPED_UP, R_UNITS, R_PAID_BEFORE, R_OTHER_PAYER, R_SECOND, R_FOLD, R_PR, R_DRUG, R_HIDE)

# Which action wins when several rules speak about one item: a closure the archive proves first, then the payer's own
# replacement of the item's answer, then what happened before the item's answer, then the size of what is left.
PRECEDENCE = ((R_SAME_DAY, "close_with_proof"), (R_UNITS, "close_with_proof"), (R_TOPPED_UP, "close_with_proof"),
              (R_SAME_DAY, "fold_into"), (R_SAME_DAY, "reclassify"), (R_PR, "reclassify"), (R_PAID_BEFORE, "reclassify"),
              (R_OTHER_PAYER, "reclassify"), (R_UNITS, "reclassify"), (R_SECOND, "reclassify"), (R_TOPPED_UP, "reclassify"),
              (R_FOLD, "reclassify"))

STATUS_WORDS = {"1": "as primary", "19": "as primary", "2": "as secondary", "20": "as secondary", "3": "as tertiary",
                "21": "as tertiary", "22": "reversal", "4": "denied the claim", "23": "not its claim"}

_EMA_CLAIM_ID = re.compile(r"([A-Z]{2}\d{2}[A-Z0-9]{5,6})C\d{0,3}")


def bill_of(pcn: str | None) -> str:
    """The bill a claim id belongs to: the same rule as remitwatch.detect.bill_of (a test pins that the two agree). Kept
    here so this module never imports detect.py, which calls it."""
    m = _EMA_CLAIM_ID.fullmatch(pcn or "")
    return m.group(1) if m else (pcn or "")


def _usd(cents: Any) -> str:
    c = int(round(cents or 0))
    return f"-${abs(c) / 100:,.2f}" if c < 0 else f"${c / 100:,.2f}"


def _units_text(u: float) -> str:
    return f"{u:g} unit" + ("" if u == 1 else "s")


def _ev(f: Mapping) -> dict:
    ev = f.get("evidence")
    if isinstance(ev, dict):
        return ev
    try:
        return json.loads(ev) if ev else {}
    except (TypeError, ValueError):
        return {}


def _chunks(seq: Sequence, n: int = CHUNK):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def _payer_key(payer_id: Any, payer_name: Any) -> str:
    """Who answered, as detect.py compares payers: the payer id, else the payer's name."""
    return str(payer_id or payer_name or "")


def _is_open(f: Mapping) -> bool:
    return not f.get("auto_status")


# ----------------------------------------------------------------------------------------------------- the archive view
class Ans:
    """One 835 service line on one of the items' bills: one payer's answer to one line of one submission. `kind` is the
    payer's kind as the claim filing indicator refines it (medicare, medicare_advantage, medicaid, commercial, ...);
    `restated` marks a paid line whose claim pays less than its lines say (_restated_claims): its money is its share of
    what the claim paid, not the amount the line lists. `beside`: the keys of the lines that answer another lesion than the
    one an item's line is about (_line_items), which answers_of leaves out. `recouped`: what a recoupment on another check
    took back since of a payment that still stands in part (_recouped_in_part). `second_plan`: the patient's second plan with a company gave it,
    whose first plan answered the visit too (detect._second_plan). `others`: the keys of the answers of its claim's other lines, for a line
    refused as their copy (twin_lines.others): _attribute reads none of them as this line's."""
    __slots__ = ("line_key", "claim_key", "txn", "pcn", "bill", "code", "orig", "mods", "charge", "paid", "allowed", "units",
                 "orig_units", "dos", "status", "payer", "payer_name", "group", "kind", "paid_on", "trace", "lcn", "adj", "rem",
                 "standing", "claim", "restated", "beside", "recouped", "second_plan", "others")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))

    @property
    def unit_count(self) -> float:
        """Units this answer pays for (SVC05, one when the payer leaves it out): detect.paid_events' rule."""
        return abs(self.units or 1) or 1

    @property
    def billed_units(self) -> float:
        return abs(self.orig_units or self.units or 1) or 1

    @property
    def billed_code(self) -> str | None:
        """The code the practice billed (the payer may answer under another one)."""
        return self.orig or self.code

    def sig(self) -> frozenset:
        """The modifiers that make this line another unit of its code (another site, a repeat procedure)."""
        return frozenset(m for m in (self.mods or ()) if m in DISTINCT_MODS)

    def piece(self) -> bool:
        """A restatement piece: a line a payer sends to repeat one amount of an earlier answer (the amount paid before as
        B13, the patient's share, the contractual cut), unpaid, with no line control number, one reason taking its charge."""
        if self.lcn or (self.paid or 0) or self.status == REVERSAL_STATUS:
            return False
        amts = [(g, r, c) for g, r, c in (self.adj or []) if c]
        return len(amts) == 1 and amts[0][1] in RESTATE_REASONS and abs(amts[0][2] - (self.charge or 0)) <= 1

    def restated_cents(self) -> int:
        """What the payer says it paid before on this line (B13, previously paid): the B13 amount of a restatement piece,
        or of an unpaid line whose only reason for not paying is B13. 0 for any other line."""
        if (self.paid or 0) or self.status == REVERSAL_STATUS:
            return 0
        if self.piece():
            return sum(c for _g, r, c in self.adj if r == "B13")
        reasons = self.denial_reasons()
        if reasons and all(r == "B13" for _g, r, _c in reasons):
            return sum(c for _g, _r, c in reasons)
        return 0

    def pr_cents(self, codes: Iterable[str] | None = None) -> int:
        want = set(codes) if codes else None
        return sum(c for g, r, c in (self.adj or []) if g == "PR" and (want is None or r in want))

    def amount_of(self, group: str, reason: str) -> int:
        return sum(c for g, r, c in (self.adj or []) if g == group and r == reason)

    def denial_reasons(self) -> list[tuple[str, str, int]]:
        """The payer's reasons for not paying (not its pricing, not the patient's cost share), largest first."""
        out = [(g, r, c) for g, r, c in (self.adj or []) if c > 0 and r not in PRICING_CARCS and not (g == "PR" and r in COST_SHARE_CARCS)]
        return sorted(out, key=lambda x: (-x[2], x[0], x[1]))

    def asks_only(self) -> bool:
        """Whether it paid nothing and only asks for something, whatever group its reasons are filed under (states.asks_only)."""
        from .states import asks_only
        return asks_only({"paid": self.paid, "adj": self.adj, "cadj": getattr(self.claim, "adj", None), "rmk": self.rem, "crmk": getattr(self.claim, "rem", None)})

    def to_patient_only(self) -> bool:
        """Processed with nothing paid and the allowed amount on the patient: a cost share and no denial reason. A payer
        that puts the whole allowed amount on the patient sometimes codes its cut above the allowed amount with another
        reason (CO-16 where CO-45 belongs): one reason taking exactly the charge less the allowed amount is that cut."""
        if (self.paid or 0) or self.status == REVERSAL_STATUS:
            return False
        share = self.pr_cents(COST_SHARE_CARCS)
        if share <= 0:
            return False
        rs = self.denial_reasons()
        if not rs:
            return True
        allowed = self.allowed or 0
        return (allowed > 0 and abs(share - allowed) <= 1 and len(rs) == 1
                and abs(rs[0][2] - ((self.charge or 0) - allowed)) <= 1)


class Claim:
    """One 835 claim (CLP) on an item's bill, with its remittance's date, trace and payer. `halves` are the claims the payer
    split the same submission into on the same remittance (MA15: the same claim id and trace); `same_id` are the payer's
    other answers to the same claim id (another remittance, the same kind of submission, the same role); `reanswer` says
    the remittance also reverses an earlier answer to the claim id (this claim is the payer's new answer). `restated`:
    the claim pays less than its lines list, the gap taken by claim-level adjustments (_restated_claims); `net` is then
    what it paid (CLP04). `seq` is the claim's place in its remittance (the CLP loops' order, claim_seq), None when not
    recorded."""
    __slots__ = ("claim_key", "txn", "pcn", "bill", "status", "charge", "paid", "patient_resp", "pccn", "freq", "crossover",
                 "payer", "payer_name", "group", "kind", "paid_on", "trace", "adj", "rem", "lines", "original_ref", "halves",
                 "same_id", "reanswer", "restated", "net", "seq", "plan")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))
        self.halves = self.halves or []
        self.same_id = self.same_id or []

    def adj_text(self) -> str:
        """The claim-level adjustments, as the remittance gives them ('OA-23 $81.08, CO-B13 $5.00')."""
        return ", ".join(f"{g}-{r} {_usd(c)}" for g, r, c in self.adj if c) or "no claim-level reason"


class Archive:
    """Every 835 answer on the bills of a set of items, keyed for the rules: by line, by claim, by bill, and by service
    (bill, code, date of service; an answer whose payer changed the code is filed under the billed code too).
    `adj_requests` holds, per claim id, the payer's answers that say the practice's adjustment request was processed
    (CO-129 with N770): the claim id's later answers are the practice's corrected claim, whatever its frequency code."""

    def __init__(self):
        self.lines: dict[str, Ans] = {}
        self.claims: dict[str, Claim] = {}
        self.by_service: dict[tuple, list[Ans]] = defaultdict(list)
        self.by_bill: dict[str, list[Claim]] = defaultdict(list)
        self.adj_requests: dict[str, list[Claim]] = defaultdict(list)
        self._cancelled: dict[str, Ans] | None = None

    def release(self) -> None:
        """Drop every answer and claim. The two refer to each other (a claim's lines, a line's claim, a claim's halves),
        so without this they wait for the cycle collector; the Detector's run goes on holding its own large heap, and
        the hooks must not add the archive to its peak."""
        for cl in self.claims.values():
            cl.lines, cl.halves, cl.same_id = [], [], []
        for a in self.lines.values():
            a.claim = None
        self.lines.clear()
        self.claims.clear()
        self.by_service.clear()
        self.by_bill.clear()
        self.adj_requests.clear()
        self._cancelled = None

    def service(self, bill: str, code: str | None, dos: str | None) -> list[Ans]:
        return self.by_service.get((bill, code, dos), []) if code and dos else []

    def answers_of(self, a: Ans) -> list[Ans]:
        """Every answer on the item's service: its bill, the code the practice billed (whatever code the payer answered
        under) and its date of service, oldest first. A line billed under another code is another service, even where the
        payer answered both under one code (77600 recoded to 77436 beside a billed 77436). A line billed for one part of
        the service (the reading, 26, or the technical part, TC) is answered only by answers of that part or of the whole
        service, and the whole service only by answers of the whole: a TC payment pays nothing of the reading (T-C1,
        review money-7; the detector counts two parts paid as the whole service, the rules here leave that to it). Never an
        answer to another lesion of the same code and day, where detection told them apart (`beside`)."""
        code = a.billed_code
        want = component_of(a.mods)
        out = {x.line_key: x for x in self.service(a.bill, code, a.dos) if x.billed_code == code and _answers_part(component_of(x.mods), want)
               and x.line_key not in (a.beside or ())}
        out[a.line_key] = a
        return sorted(out.values(), key=lambda x: (x.paid_on or "", x.trace or "", x.line_key))

    def cancelled(self) -> dict[str, Ans]:
        """{line_key of an answer: the reversal that cancels it}. A reversal (claim status 22) restates the answer it
        takes back with every amount negated; it cancels the payer's most recent earlier answer of that service with those
        amounts, on an earlier remittance (a remittance that reverses an answer and answers again carries both), the one of its own
        claim first: the payer's number of it, then the claim id (two plans of one insurer can refuse a service alike). The payer
        may answer under another payer id or name than the answer it takes back (_same_payer_loose). Where no earlier
        remittance holds such an answer, it cancels the one of its own day, if the payer answered the line again that day (it processed,
        reversed and processed the claim again in one cycle: codes.answered_again_that_day)."""
        if self._cancelled is not None:
            return self._cancelled
        out: dict[str, Ans] = {}
        groups: dict[tuple, list[Ans]] = defaultdict(list)
        for a in self.lines.values():
            groups[(a.bill, a.code, a.dos)].append(a)
        for g in groups.values():
            revs = sorted((x for x in g if x.status == REVERSAL_STATUS), key=lambda x: (x.paid_on or "", x.trace or "", x.line_key))
            for r in revs:
                want = (-(r.charge or 0), -(r.paid or 0), tuple(sorted((gg, c, -x) for gg, c, x in r.adj)))
                same = [a for a in g if a.status != REVERSAL_STATUS and a.line_key not in out and _same_payer_loose(a, r)
                        and ((a.charge or 0), (a.paid or 0), tuple(sorted(a.adj))) == want]
                cands = [a for a in same if (a.paid_on or "") < (r.paid_on or "") or ((a.paid_on or "") == (r.paid_on or "") and a.trace != r.trace)]
                if not cands:
                    mine = [x for x in g if x.pcn == r.pcn and _same_payer_loose(x, r)]
                    if answered_again_that_day([x.paid_on or "" for x in mine if x.status != REVERSAL_STATUS],
                                               [x.paid_on or "" for x in mine if x.status == REVERSAL_STATUS], r.paid_on or ""):
                        # (of two alike the first in the file: the page shows the newer one)
                        cands = sorted((a for a in same if a.pcn == r.pcn and (a.paid_on or "") == (r.paid_on or "")),
                                       key=lambda a: (a.trace != r.trace, a.claim.seq or 0, a.line_key))[:1]
                if cands:
                    out[max(cands, key=lambda a: (bool(r.claim.pccn) and a.claim.pccn == r.claim.pccn, a.pcn == r.pcn, a.paid_on or "", a.trace or "",
                                                  a.line_key)).line_key] = r
        self._cancelled = out
        return out


def load_archive(conn: sqlite3.Connection, items: Iterable[Mapping], *, standing: Mapping[str, int] | None = None,
                 line_keys: Iterable[str] = (), second_plans: Container[str] = ()) -> Archive:
    """The archive view for these items: every claim on their bills (every submission of each bill, whoever answered
    it), with service lines, adjustments, remarks and the remittances' dates, traces and payers. Superseded remittances
    are left out. `line_keys` adds the bills of these 835 lines too. `standing` is the Detector's ledger of payments
    still standing once takebacks are applied (Detector.standing, {line_key: cents}); without it the payments are
    netted here for these bills alone (reversals paired as detect.py pairs them; claim-level takebacks are not seen). `second_plans`:
    the answers of a patient's second plan with an insurer (detect._second_plan), which are another payer's (_two_plans)."""
    arch = Archive()
    bills = {bill_of(f.get("patient_control_number")) for f in items
             if f.get("patient_control_number") and (f.get("line_key") or f.get("claim_key"))}
    extra = sorted(set(line_keys))
    for part in _chunks(extra):
        for (pcn,) in conn.execute(f"SELECT patient_control_number FROM lines WHERE line_key IN ({','.join('?' * len(part))})", part):
            bills.add(bill_of(pcn))
    bills = sorted(bills - {""})
    if not bills:
        return arch
    conn.execute("DROP TABLE IF EXISTS temp.b2_bills")
    conn.execute("DROP TABLE IF EXISTS temp.b2_claims")
    conn.execute("CREATE TEMP TABLE b2_bills (bill TEXT PRIMARY KEY, hi TEXT)")
    conn.execute("CREATE TEMP TABLE b2_claims (claim_key TEXT PRIMARY KEY)")
    try:
        conn.executemany("INSERT OR IGNORE INTO temp.b2_bills VALUES (?, ?)", [(b, b + "D") for b in bills])
        wanted = set(bills)
        keep = []
        # every claim id from the bill up to the bill followed by 'D': the bill itself and its submissions (bill + 'C' + digits)
        for (ck, txn, pcn, st, charge, paid, pr, pccn, freq, cross, oref, cpay, cfi, seq, tpay, trace, pname, pid, plan) in conn.execute(
                """SELECT c.claim_key, c.transaction_key, c.patient_control_number, c.claim_status_code, c.charge_cents, c.paid_cents,
                          c.patient_responsibility_cents, c.payer_claim_control_number, c.claim_frequency_code, c.crossover_carrier_name,
                          c.original_reference_number, c.payment_date, c.claim_filing_indicator, c.claim_seq,
                          t.payment_date, t.trace_number, t.payer_name, t.payer_id, c.contract_class
                   FROM temp.b2_bills b
                   JOIN claims c ON c.patient_control_number >= b.bill AND c.patient_control_number < b.hi
                   JOIN transactions t ON t.transaction_key = c.transaction_key
                   WHERE COALESCE(t.superseded, 0) = 0"""):
            b = bill_of(pcn)
            if b not in wanted:
                continue                # an id that only shares the bill's first characters
            grp, kind = payer_group_kind(pname, cfi)
            cl = Claim(claim_key=ck, txn=txn, pcn=pcn, bill=b, status=st, charge=charge or 0, paid=paid or 0, patient_resp=pr, pccn=pccn,
                       freq=freq, crossover=cross, original_ref=oref, payer=_payer_key(pid, pname), payer_name=pname,
                       group=grp, kind=kind, paid_on=cpay or tpay or "", trace=trace, adj=[], rem=[], lines=[], restated=False, seq=seq,
                       plan=(plan or "").strip() or None)
            arch.claims[ck] = cl
            arch.by_bill[b].append(cl)
            keep.append((ck,))
        conn.executemany("INSERT OR IGNORE INTO temp.b2_claims VALUES (?)", keep)
        for (lk, ck, code, orig, mods, charge, paid, allowed, units, ounits, dos, lcn, st, pname, pid, pay) in conn.execute(
                """SELECT l.line_key, l.claim_key, l.procedure_code, l.original_procedure_code, l.modifiers, l.charge_cents,
                          l.paid_cents, l.allowed_cents, l.paid_units, l.original_units,
                          COALESCE(l.service_date, CASE WHEN l.service_period_start = COALESCE(l.service_period_end, l.service_period_start)
                                                        THEN l.service_period_start END),
                          l.line_control_number, l.claim_status_code, l.payer_name, l.payer_id, l.payment_date
                   FROM temp.b2_claims k JOIN lines l ON l.claim_key = k.claim_key"""):
            cl = arch.claims.get(ck)
            if cl is None:
                continue
            try:
                ml = tuple(json.loads(mods)) if mods else ()
            except ValueError:
                ml = ()
            a = Ans(line_key=lk, claim_key=ck, txn=cl.txn, pcn=cl.pcn, bill=cl.bill, code=code, orig=orig if orig != code else None,
                    mods=ml, charge=charge or 0, paid=paid or 0, allowed=allowed, units=units, orig_units=ounits, dos=dos,
                    status=st or cl.status, payer=_payer_key(pid, pname) or cl.payer, payer_name=pname or cl.payer_name,
                    group=cl.group, kind=cl.kind, paid_on=pay or cl.paid_on, trace=cl.trace, lcn=lcn, adj=[], rem=[], standing=0,
                    claim=cl, restated=False, second_plan=lk in second_plans)
            arch.lines[lk] = a
            cl.lines.append(a)
        # a line with no date of its own takes its claim's one-day statement period (as detect.py's load does)
        undated = sorted({a.claim_key for a in arch.lines.values() if not a.dos})
        period: dict[str, str] = {}
        for part in _chunks(undated):
            for ck, frm, to in conn.execute(f"SELECT claim_key, statement_from, statement_to FROM claims WHERE claim_key IN ({','.join('?' * len(part))})", part):
                if frm and frm == (to or frm):
                    period[ck] = frm
        for a in arch.lines.values():
            if not a.dos:
                a.dos = period.get(a.claim_key)
        for ck, lk, level, grp, reason, amt in conn.execute(
                """SELECT a.claim_key, a.line_key, a.level, a.group_code, a.reason_code, a.amount_cents FROM adjustments a
                   WHERE a.claim_key IN (SELECT claim_key FROM temp.b2_claims)"""):
            row = ((grp or "").upper(), (reason or "").upper(), amt or 0)
            if lk and lk in arch.lines:
                arch.lines[lk].adj.append(row)
            elif ck in arch.claims and (level == "claim" or not lk):
                arch.claims[ck].adj.append(row)
        for ck, lk, level, code in conn.execute(
                """SELECT r.claim_key, r.line_key, r.level, r.code FROM remarks r
                   WHERE r.claim_key IN (SELECT claim_key FROM temp.b2_claims)"""):
            if lk and lk in arch.lines:
                arch.lines[lk].rem.append((code or "").upper())
            elif ck in arch.claims and (level == "claim" or not lk):
                arch.claims[ck].rem.append((code or "").upper())
    finally:
        conn.execute("DROP TABLE IF EXISTS temp.b2_bills")
        conn.execute("DROP TABLE IF EXISTS temp.b2_claims")
    for a in arch.lines.values():
        if a.dos:
            arch.by_service[(a.bill, a.code, a.dos)].append(a)
            if a.orig:
                arch.by_service[(a.bill, a.orig, a.dos)].append(a)
    for v in arch.by_service.values():
        v.sort(key=lambda a: (a.paid_on or "", a.trace or "", a.line_key))
    for cl in arch.claims.values():
        # the payer's word that the practice's adjustment request was processed (CO-129 with N770): what follows on the
        # claim id is the practice's corrected claim, though this payer leaves the frequency code blank
        if cl.status != REVERSAL_STATUS and cl.pcn and "N770" in set(cl.rem).union(*(x.rem for x in cl.lines)) \
                and any(r == "129" and c for adj in [cl.adj] + [x.adj for x in cl.lines] for _g, r, c in adj):
            arch.adj_requests[cl.pcn].append(cl)
    _link_submissions(arch)
    if standing is not None:
        for a in arch.lines.values():
            a.standing = max(0, standing.get(a.line_key, 0) or 0)
        _missed_takebacks(arch)
        _restated_claims(arch)
        _recouped_in_part(conn, arch)
    else:
        _net_payments(arch)
    return arch


def _recouped_in_part(conn: sqlite3.Connection, arch: Archive) -> None:
    """Ans.recouped: what a recoupment on another check (PLB, naming the claim) took back since of a payment that still stands in
    part, by the ledger's own table (detect._save_taken). It is money the payer had paid on that answer, and the takeback's own
    matter (detect._taken_in_part_items), so the short payment rules read the answer as it was paid. Only where that is all that
    was taken of the payment: a restated one's money is its share of its claim's, and a reversal's part stays taken."""
    from .states import _table          # at call time, as detect.py is
    if not _table(conn, "ledger_taken"):
        return
    for lk, cents in conn.execute("SELECT line_key, taken_cents FROM ledger_taken WHERE standing_cents > 0"):
        a = arch.lines.get(lk)
        if a is not None and a.standing == (a.paid or 0) - cents:
            a.recouped = cents


def _restated_claims(arch: Archive) -> None:
    """Claims that pay less than their lines list, the gap taken by claim-level adjustments: a payer's reprocessing that
    repeats an earlier payment on the lines and cancels it at the claim level (OA-23 the prior payment, CO-B13 or PI-B13
    previously paid, PI-22), or a secondary that lists the primary's part on its lines and takes it off the claim (OA-23,
    OA-253, PR-2). The money is the claim's own payment (CLP04): each paid line keeps at most its share of it, so a
    restatement is never read as a second payment. A line's share is what it lists now beyond the payer's latest earlier
    answer of the same line (_line_increases: a line restated unchanged gets none of a payment another line's raise
    explains); where that cannot be told, the claim's payment is shared in proportion to what the lines list. A gap no
    claim-level adjustment accounts for is left as the lines say."""
    for cl in arch.claims.values():
        if cl.status == REVERSAL_STATUS:
            continue
        paid_lines = [x for x in cl.lines if (x.paid or 0) > 0]
        listed = sum(x.paid for x in paid_lines)
        net = cl.paid or 0
        if not paid_lines or net < 0 or listed - net <= 100 or abs(sum(c for _g, _r, c in cl.adj) - (listed - net)) > 100:
            continue
        cl.restated, cl.net = True, net
        raised = _line_increases(cl, paid_lines, net, arch)
        for x in paid_lines:
            x.restated = True
            share = raised[x.line_key] if raised is not None else int(round(x.paid * net / listed))
            x.standing = min(x.standing or 0, share)


def _line_increases(cl: Claim, paid_lines: Sequence[Ans], net: int, arch: Archive) -> dict[str, int] | None:
    """{line_key: the new money} of a restating claim's paid lines: each line's listed payment less what the payer's
    latest earlier answer of the same line paid (the same claim id and payer, the same line number, else the same charge;
    a line it never answered before is all new), never below 0. None when the raises do not add up to the claim's own
    payment within $1: the claim's payment is then shared in proportion to what the lines list."""
    out: dict[str, int] = {}
    for x in paid_lines:
        prev = [y for y in arch.answers_of(x) if y.claim is not None and y.claim is not cl and y.claim.pcn == cl.pcn
                and y.status != REVERSAL_STATUS and _before(y, x) and _same_payer_loose(y, x)
                and ((x.lcn and y.lcn == x.lcn) or abs((y.charge or 0) - (x.charge or 0)) <= 100)]
        last = max(prev, key=lambda y: (y.paid_on or "", y.trace or "", y.line_key)) if prev else None
        out[x.line_key] = max((x.paid or 0) - ((last.paid or 0) if last is not None else 0), 0)
    return out if abs(sum(out.values()) - net) <= 100 else None


def _freq_family(freq: Any) -> str:
    """A replacement or void (frequency 7 or 8) is another submission than the original (1, or none given)."""
    return "7" if str(freq or "") in ("7", "8") else "1"


def _role(status: Any) -> str:
    return "secondary" if status in SECONDARY_STATUSES else "primary"


def _link_submissions(arch: Archive) -> None:
    """Claim.halves, Claim.same_id and Claim.reanswer: the payer's answers to one claim id (one submission), by remittance."""
    by_id: dict[tuple, list[Claim]] = defaultdict(list)
    reversed_on: set[tuple] = set()
    for cl in arch.claims.values():
        if not cl.pcn:
            continue
        if cl.status == REVERSAL_STATUS:
            reversed_on.add((cl.pcn, cl.trace))
        else:
            by_id[(cl.pcn, _freq_family(cl.freq))].append(cl)
    for cls in by_id.values():
        for cl in cls:
            cl.reanswer = (cl.pcn, cl.trace) in reversed_on
            if len(cls) < 2:
                continue
            mates = [c for c in cls if c is not cl and _same_payer(c, cl)]
            cl.halves = [c for c in mates if c.trace == cl.trace]
            cl.same_id = [c for c in mates if c.trace != cl.trace and _role(c.status) == _role(cl.status)]


def _missed_takebacks(arch: Archive) -> None:
    """Payments the Detector's ledger still counts although a reversal in this archive cancels them: the payer reversed
    under another payer id (one payer, renamed), or the reversal's line carries no date of its own. Per service and payer,
    what the reversals took back beyond what the ledger already netted comes off the payments they cancel."""
    canc = arch.cancelled()
    pairs: dict[tuple, list[tuple[Ans, Ans]]] = defaultdict(list)
    for lk, r in canc.items():
        p = arch.lines.get(lk)
        if p is not None and (p.paid or 0) > 0 and (r.paid or 0) < 0:
            pairs[(r.bill, r.code, r.dos)].append((r, p))
    if not pairs:
        return
    rows: dict[tuple, list[Ans]] = defaultdict(list)
    for a in arch.lines.values():
        if (a.bill, a.code, a.dos) in pairs and a.status in PAYMENT_STATUSES and (a.paid or 0) > 0:
            rows[(a.bill, a.code, a.dos)].append(a)
    for key, prs in pairs.items():
        revs = {r.line_key: r for r, _p in prs}
        payers = list(revs.values())
        pays = [p for p in rows.get(key, []) if any(_same_payer_loose(p, r) for r in payers)]
        taken = sum(-(r.paid or 0) for r in revs.values())
        netted = sum(max(0, (p.paid or 0) - p.standing) for p in pays)
        missing = taken - netted
        for r, p in sorted(prs, key=lambda rp: (rp[0].paid_on or "", rp[0].line_key)):
            if missing <= 0:
                break
            take = min(p.standing, missing, -(r.paid or 0))
            if take > 0:
                p.standing -= take
                missing -= take


def _net_payments(arch: Archive) -> None:
    """The payments still standing on these bills, when the Detector's ledger is not given: a reversal (claim status 22,
    a negative payment) cancels the payer's earlier payments of the same bill, code and date, the same amount first, then
    the most recent (as remitwatch.detect pairs them). A claim that only restates payments (_restated_claims) is netted
    first, so a reversal never spends its takeback on a restatement. Claim-level takebacks (PLB WO, a reversal sent
    without lines) are not seen here."""
    pos: dict[tuple, list[Ans]] = defaultdict(list)
    revs: list[Ans] = []
    for a in arch.lines.values():
        a.standing = 0
        if a.status in PAYMENT_STATUSES and (a.paid or 0) > 0:
            a.standing = a.paid
        elif a.status == REVERSAL_STATUS and (a.paid or 0) < 0:
            revs.append(a)
    _restated_claims(arch)
    for a in arch.lines.values():
        if a.standing > 0:
            pos[(a.bill, a.code, a.dos)].append(a)
    for r in sorted(revs, key=lambda x: (x.paid_on or "", x.line_key)):
        need = -r.paid
        cands = [p for p in pos.get((r.bill, r.code, r.dos), []) if p.standing > 0 and (p.paid_on or "") < (r.paid_on or "")]
        cands = [p for p in cands if _same_payer_loose(p, r)] if (r.payer or r.payer_name) else [p for p in cands if p.paid == need]
        cands.sort(key=lambda p: (p.paid_on or "", p.line_key), reverse=True)
        cands.sort(key=lambda p: (p.standing != need and p.paid != need, p.pcn != r.pcn))
        for p in cands:
            take = min(p.standing, need)
            p.standing -= take
            need -= take
            if need <= 0:
                break


# ------------------------------------------------------------------------------------------------------------ helpers
MANY_PAYER_GROUPS = frozenset({"Medicare Supplement carriers", "Self-funded plan TPAs", "Unknown"})


@lru_cache(maxsize=4096)
def _name_key(name: Any) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(name or "").upper())


def _answers_part(got: str, want: str) -> bool:
    """Whether an answer for part `got` of a service (component_of: '26', 'TC', or '' for the whole) is an answer of a
    line billed for part `want`: the same part, or the whole service answering a part (T-C1)."""
    return got == want or (got == "" and want != "")


def _two_plans(a, b) -> bool:
    """Two plans of one company: the claim filing indicators make them different kinds (its Medicaid plan and its
    Medicare Advantage plan, or its commercial plan), whatever name or payer id they share. A kind the rules do not
    know ('other') says nothing. So are the patient's first and second plan with it; whose a reversal is, the answer it turns round says."""
    sa, sb = getattr(a, "second_plan", None), getattr(b, "second_plan", None)
    if sa is not None and sb is not None and sa != sb and "22" not in (a.status, b.status):
        return True
    ka, kb = getattr(a, "kind", None), getattr(b, "kind", None)
    return bool(ka and kb and ka != kb and "other" not in (ka, kb))


def _named(x: Ans) -> str:
    """The payer of an answer as an item names it: a patient's second plan with an insurer is named as that."""
    return f"{whose(x.payer_name)} second plan" if x.second_plan else x.payer_name or "the payer"


def _same_payer(a, b) -> bool:
    """One payer (Ans or Claim): the same payer name, or the same payer group as the claim filing indicator refines it
    (one plan under two names) where the group is one payer, and never two plans of one company (_two_plans: a Medicaid
    plan's denial beside the payment of its Medicare Advantage plan is another payer's answer). The payer id alone is not
    enough: a clearinghouse's id is shared by many payers (a Medigap carrier and a long-term-care insurer answer under
    one). Medicare's two contractors, or two carriers of a group that holds many payers (the Medigap carriers, the
    self-funded plans' administrators), are two."""
    if _two_plans(a, b):
        return False
    na = _name_key(a.payer_name)
    if na and na == _name_key(b.payer_name):
        return True
    return bool(a.group and a.group == b.group and a.group not in MANY_PAYER_GROUPS)


def _same_payer_loose(a, b) -> bool:
    """For pairing a reversal with the answer it restates negated, where the amounts already tie them: _same_payer, or
    the same payer id (a payer that renamed itself), never two plans of one company."""
    return _same_payer(a, b) or bool(a.payer and a.payer == b.payer and not _two_plans(a, b))


def _units_paid(events: Sequence[Ans]) -> float:
    """Units these standing payments pay: the primary payments' units (a secondary pays its share of the same units), or
    the secondary payments' units when no primary payment stands; of two payers those of the one that paid the most, never
    the sum, whatever claim status each answered with (detect.units_paid's rule)."""
    got: Counter = Counter()
    for e in [e for e in events if e.status in PRIMARY_STATUSES] or events:
        got[e.group if e.group and e.group not in MANY_PAYER_GROUPS else _name_key(e.payer_name) or e.payer, e.second_plan] += e.unit_count
    return max(got.values(), default=0)


def _billed_groups(rows: Sequence[Ans]) -> dict[tuple, list[Ans]]:
    """The billed lines among one submission's answers of one billed code and date: {key: answers}. Lines sharing a line
    control number are one billed line (the payer may split it into pieces); a line with none is one billed line; a
    payer's restatement pieces (no line control number: the amount paid before as B13, the patient's share, the
    contractual cut) are parts of the one line with their modifiers, or a billed line of their own where there is none or
    where they add up to that line's whole charge again (a second unit the payer restated as paid before)."""
    groups: dict[tuple, list[Ans]] = {}
    for x in rows:
        if x.lcn:
            groups.setdefault(("L", x.lcn), []).append(x)
        elif not x.piece():
            groups[("X", x.line_key)] = [x]
    loose: dict[frozenset, list[Ans]] = defaultdict(list)
    for x in rows:
        if not x.lcn and x.piece():
            loose[x.sig()].append(x)
    for s, ps in loose.items():
        real = [k for k, v in groups.items() if k[0] != "P" and v[0].sig() == s]
        whole = sum(x.charge or 0 for x in ps)
        if len(real) == 1 and abs(sum(x.charge or 0 for x in groups[real[0]]) - whole) > 100:
            groups[real[0]] = groups[real[0]] + ps
        else:
            groups[("P", ",".join(sorted(s)))] = ps
    return groups


ONCE_A_DAY = frozenset({"em", "postop", "g2211"})          # code families billed once a day: two lines are one service


def _groups(a: Ans) -> tuple[dict[tuple, list[Ans]], tuple]:
    """The billed lines of the item's submission for its billed code and date, and which one is the item's: its claim and
    the claims the payer split it into on the same remittance (MA15). Where the item's claim is a split piece or the
    payer's new answer after a reversal, the lines the payer's earlier answers to the same claim id carry join too (the
    other half, answered on another remittance); a resubmission's own line control numbers say nothing about the old
    ones, nor a later corrected claim's about this one. A line with no charge is the payer's, not a billed line. An office visit is billed once a day: its lines are one."""
    rows = [x for cl in [a.claim] + list(a.claim.halves) for x in cl.lines
            if x.billed_code == a.billed_code and x.dos == a.dos and ((x.charge or 0) > 0 or x is a)]
    if not any(x is a for x in rows):
        rows.append(a)
    if code_category(a.billed_code or "") in ONCE_A_DAY:
        return {("D", "day"): rows}, ("D", "day")
    groups = _billed_groups(rows)
    if a.lcn and ("MA15" in (a.claim.rem or []) or a.claim.reanswer):
        for cl in [c for c in a.claim.same_id if (c.paid_on or "") <= (a.claim.paid_on or "")]:
            for x in cl.lines:
                if x.lcn and x.billed_code == a.billed_code and x.dos == a.dos and (x.charge or 0) > 0 and ("L", x.lcn) not in groups:
                    groups[("L", x.lcn)] = [x]
    mine = next(k for k, v in groups.items() if any(x is a for x in v))
    return groups, mine


def _units_billed(a: Ans, gm: tuple | None = None) -> float:
    """Units the item's submission billed for its code and date: each billed line once (detect.units_billed counts every
    line; a line the payer split into pieces is one)."""
    groups, _mine = gm or _groups(a)
    return sum(max(x.billed_units for x in v) for v in groups.values()) or 1


CLAIM_FILE_MAX_UNITS = 20       # a count past this is a misread quantity (detect.MAX_UNITS): the claim file is not read then


def claim_file_units(conn: sqlite3.Connection, bill: str | None, code: str | None, dos: str | None, part: str = "",
                     cache: dict | None = None, lines: int = 2) -> float:
    """The units the bill's claim file (837) billed for a code, date and part ('26', 'TC' or '' for the whole service):
    the largest single send of the bill, never the sum of its sends (a resend repeats the visit). A payer may answer the
    lines of one bill on answers of their own (a claim split in two, one line denied as an exact duplicate of the other):
    the answers' own lines are then not all that was billed, and a payment of one lesion must not be read as paying a
    second lesion the payer denied (the auditor's money left on the table, guard-ML D1). 0 where the bill has no claim
    file, for a dose code (a drug, a skin substitute) and for a count past CLAIM_FILE_MAX_UNITS: what the payer's answers
    show stands then. A $0.00 line bills nothing (T-N7). 0 too where no send billed the code that day on as many as
    `lines` lines (2 by default): a second lesion is a line of its own, and the units of one line (11103 x 2, 17003 x 7)
    are what any answer of that line answers, though a denial often leaves them unreported (SVC05 0 or empty): counting
    them would part a line another payer paid in full from its denial (the D1 mend). `lines=1` reads the claim file
    whatever its lines (what every unit billed comes to, for a payment test). `cache`: {bill: {(code, date, part):
    (units, lines of the send with the most)}} kept by the caller."""
    if not (bill and code and dos) or DRUG_RE.match(code) or SKIN_SUBSTITUTE_RE.match(code):
        return 0
    got = cache.get(bill) if cache is not None else None
    if got is None:
        got = {}
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='lines_837'").fetchone():
            per_send: Counter = Counter()
            n_lines: Counter = Counter()
            for key, pcn, cpt, mods, units, day, chg in conn.execute(
                    """SELECT claim_837_key, patient_control_number, procedure_code, modifiers, units, service_date, charge_cents
                       FROM lines_837 WHERE patient_control_number >= ? AND patient_control_number < ?""", (bill, bill + "~")):
                if bill_of(pcn) == bill and cpt and day and (chg or 0):
                    per_send[(key, cpt, str(day)[:10], component_of(mods))] += abs(units or 0) or 1
                    n_lines[(key, cpt, str(day)[:10], component_of(mods))] += 1
            for (key, cpt, day, p), u in per_send.items():
                was = got.get((cpt, day, p), (0, 0))
                got[(cpt, day, p)] = (max(was[0], u), max(was[1], n_lines[(key, cpt, day, p)]))
        if cache is not None:
            cache[bill] = got
    u, most = got.get((code, str(dos)[:10], part or ""), (0, 0))
    return u if u <= CLAIM_FILE_MAX_UNITS and most >= lines else 0


def _group_of(a: Ans, x: Ans, gm: tuple) -> tuple | None:
    """The billed line of the item's submission an answer x of the same billed code and date is about, or None when it
    cannot be told: by line control number first; then, where the submission bills the code once on the date, that
    line; then by the modifiers that make a line another unit (59, XS, 76, RT, ...), and by the charge where the
    modifiers leave two lines (two lines billed at different fees)."""
    groups, _mine = gm
    k = next((k for k, v in groups.items() if any(y is x for y in v)), None)
    if k is None and x.lcn and ("L", x.lcn) in groups:
        k = ("L", x.lcn)
        # a payer that leaves every unit-making modifier off its answer of the code (17263-76 answered as 17263 on each
        # line) keeps the line numbers: the number decides, where the line it names was billed at x's charge
        stripped = not x.sig() and not any(y.sig() for y in x.claim.lines if y.billed_code == x.billed_code and y.dos == x.dos)
        same_charge = abs((groups[k][0].charge or 0) - (x.charge or 0)) <= 100
        if groups[k][0].sig() != x.sig() and not (stripped and same_charge):
            # a resubmission numbers its lines anew: where x's unit-making modifiers name exactly one other billed line,
            # that line is x's (a modifier added on a corrected claim, with no line carrying it before, keeps the number)
            by_sig = [k2 for k2, v in groups.items() if v[0].sig() == x.sig()]
            if len(by_sig) == 1:
                k = by_sig[0]
    if k is None:
        if len(groups) <= 1:
            # the submission bills the code once: that line, unless x's own claim billed the item's unit (its unit-making
            # modifiers, 76 for a repeat) on another line, which makes x the other unit (a second Mohs stage resubmitted alone)
            mine_sig = next(iter(groups.values()))[0].sig() if groups else frozenset()
            if x.sig() != mine_sig and x.claim is not None and any(
                    y is not x and y.billed_code == x.billed_code and y.dos == x.dos and (y.charge or 0) > 0 and y.sig() == mine_sig
                    for y in x.claim.lines):
                return ("O", x.line_key)
            return next(iter(groups))
        same = [k2 for k2, v in groups.items() if v[0].sig() == x.sig()]
        if len(same) > 1:
            same = [k2 for k2 in same if abs((groups[k2][0].charge or 0) - (x.charge or 0)) <= 1] or same
        if len(same) == 1:
            k = same[0]
    return k


def _answer_sig(a: Ans) -> tuple:
    """One answer of a line, as a second delivery of it repeats it (fold_repeat_denials): the claim id, status, code,
    date, modifiers, charge, payment and every reason with its amount, under the same plan (REF*CE: an answer under
    another plan is not a copy of it)."""
    return (a.pcn, a.status, a.code, a.dos, tuple(sorted(a.mods or ())), a.charge, a.paid, tuple(sorted(a.adj or ())),
            getattr(a.claim, "plan", None))


def _attribute(a: Ans, x: Ans, gm: tuple | None = None) -> str:
    """Which billed line of the item's submission x is about (_group_of): 'own' (the item's line), 'other' (another
    line) or '' (it cannot be told)."""
    if a.others and x.line_key in a.others:
        return "other"                  # (a refusal on a remittance of its own shows one line: the claim as sent says it is the second lesion's)
    gm = gm or _groups(a)
    k = _group_of(a, x, gm)
    if k is None:
        return ""
    return "own" if k == gm[1] else "other"


def _units_covered(a: Ans, pays: Sequence[Ans], gm: tuple) -> float:
    """Units of the item's submission these payments pay, each billed line once (a line paid twice is one line paid):
    the lines they are tied to, and the units of payments that cannot be tied to a line."""
    groups, _mine = gm
    keys: set = set()
    loose: list[Ans] = []
    for x in pays:
        k = _group_of(a, x, gm)
        if k is None:
            loose.append(x)
        elif k in groups:
            keys.add(k)                 # (a key outside the submission is another unit: it pays none of these lines)
    return sum(max(y.billed_units for y in groups[k]) for k in keys) + _units_paid(loose)


def _line_identity(a: Ans, arch: Archive) -> str:
    """Which billed line of its service an answer is, for telling repeats of one line from other units: '*' when no answer
    of the payer shows the code billed more than once on the date; else its unit-making modifiers, where they tell the
    billed lines apart (77401 and 77401-59); else its line control number."""
    n, distinct = 1, True
    for cl in arch.by_bill.get(a.bill, []):
        if cl.status == REVERSAL_STATUS or not _same_payer(cl, a.claim):
            continue
        rows = [x for x in cl.lines if x.billed_code == a.billed_code and x.dos == a.dos and (x.charge or 0) > 0]
        if len(rows) < 2:
            continue
        g = _billed_groups(rows)
        n = max(n, len(g))
        if len(g) > 1 and len({v[0].sig() for v in g.values()}) < len(g):
            distinct = False
    if n <= 1:
        return "*"
    if distinct or not a.lcn:
        return "S:" + ",".join(sorted(a.sig()))
    return "L:" + a.lcn


def _per_unit(paid: Sequence[Ans], fallback: float | None) -> float | None:
    """What one unit is worth at this payer: its allowed amount per unit on the payments, else what it paid per unit."""
    units = sum(e.unit_count for e in paid)
    allowed = sum(e.allowed or 0 for e in paid if (e.allowed or 0) > 0)
    if units and allowed:
        return allowed / units
    if units and any(e.paid for e in paid):
        return sum(max(e.paid or 0, 0) for e in paid) / units
    return fallback


def _cap(size: float, f: Mapping) -> float:
    """A size from units never above the item's own expected amount, where it has one."""
    exp = f.get("expected_cents") or 0
    return min(size, exp) if exp > 0 else size


def _size_words(per: float, units: float, size: float) -> str:
    """How a denied unit's size was reached (_cap): at the rate per unit the payer allowed on the lines it paid, or, below
    it, at the item's own expected amount (a lesion Medicare paid in full on another line, the denied one reopened as the
    day's second procedure at Medicare's share for it: the check of 11 Dec 2026)."""
    if size >= per * units - 1:
        return " at the payer's own rate per unit"
    return f", the item's own expected amount (its basis says why), below the {_usd(per)} a unit the payer allowed on the line it paid"


def _codes(a: Ans) -> list[dict]:
    out, seen = [], set()
    for g, r, c in sorted(a.adj or [], key=lambda x: -abs(x[2])):
        k = f"{g}-{r}"
        if k not in seen and c:
            seen.add(k)
            out.append({"code": k, "meaning": carc_text(r)})
    for r in a.rem or []:
        if r not in seen:
            seen.add(r)
            out.append({"code": r, "meaning": rarc_text(r)})
    return out


def _reasons_text(a: Ans) -> str:
    rs = a.denial_reasons()
    if rs:
        return ", ".join(f"{g}-{r}" for g, r, _c in rs[:3])
    priced = list(dict.fromkeys(f"{g}-{r}" for g, r, c in (a.adj or []) if c))
    return ("pricing only: " + ", ".join(priced[:3])) if priced else "no reason code"


COPY_CARCS = frozenset({"18", "B13"})       # an exact duplicate, or paid before: a denial of a copy, not of the service
RATE_CATEGORIES = ("underpayment", "downcoding")    # items about the rate (allowed against expected), not about being paid


def _copy_denial(a: Ans) -> bool:
    """An unpaid answer whose only reasons for not paying say it is a copy (a duplicate claim, or paid before)."""
    rs = a.denial_reasons()
    return not (a.paid or 0) and bool(rs) and all(r in COPY_CARCS for _g, r, _c in rs)


def _void(a: Ans) -> bool:
    """A line with no charge, no payment and no adjustment: a payer voiding the claim it replaced, not an answer."""
    return not (a.charge or 0) and not (a.paid or 0) and not any(c for _g, _r, c in (a.adj or []))


def _says(a: Ans) -> str:
    """One answer in plain words."""
    who = a.payer_name or "The payer"
    code = a.code + (f" (billed {a.orig})" if a.orig else "")
    units = f", {_units_text(a.unit_count)}" if a.unit_count != 1 else ""
    if a.status == REVERSAL_STATUS:
        return f"{who} reversed its earlier answer on {code} ({_usd(-(a.paid or 0))} taken back)"
    if (a.paid or 0) > 0 and a.restated and a.claim is not None:
        return (f"{who} listed {code} at {_usd(a.paid)}{units}, but its claim paid {_usd(a.claim.net)} ({a.claim.adj_text()}): "
                f"a restatement, not a new payment (this line's share of the claim's payment is {_usd(a.standing)})")
    if (a.paid or 0) > 0:
        share = a.pr_cents(COST_SHARE_CARCS)
        return (f"{who} paid {code} {_usd(a.paid)} {STATUS_WORDS.get(a.status, '')}{units}"
                + (f"; patient's share {_usd(share)}" if share else "")).replace("  ", " ")
    if a.to_patient_only():
        return f"{who} allowed {code} and put {_usd(a.pr_cents(COST_SHARE_CARCS))} on the patient{units}"
    share = a.pr_cents(COST_SHARE_CARCS)
    return (f"{who} paid {code} nothing ({_reasons_text(a)}){units}"
            + (f"; it allowed {_usd(a.allowed)} and put {_usd(share)} on the patient" if share and (a.allowed or 0) > 0 else ""))


def _proof(a: Ans, kind: str, decisive: bool = False, text: str | None = None) -> dict:
    return {"date": a.paid_on or None, "source": "835", "kind": kind, "payer": a.payer_name, "amount_cents": a.paid or 0,
            "codes": _codes(a), "text": text or _says(a), "decisive": decisive, "line_key": a.line_key,
            "claim_key": a.claim_key, "trace": a.trace, "claim_status": a.status, "code": a.code, "units": a.unit_count,
            "allowed_cents": a.allowed}


def _kind(a: Ans) -> str:
    if a.status == REVERSAL_STATUS:
        return "reversal"
    if (a.paid or 0) > 0 and a.restated:
        return "restatement"
    if (a.paid or 0) > 0:
        return "payment"
    if a.to_patient_only():
        return "to_patient"
    return "denial"


def _act(action: str, rule: str, f: Mapping | None, strength: str, proof: list[dict], **kw) -> dict:
    out = {"action": action, "rule": rule, "finding_id": f.get("finding_id") if f else None, "strength": strength, "proof": proof}
    out.update(kw)
    return out


def _close(rule: str, f: Mapping, pay: Ans, paid_cents: int, note: str, how: str, proof: list[dict], *, recovery: bool,
           strength: str = "proven", arrived_cents: int | None = None) -> dict:
    """A closure in the shape Detector._mark_paid takes: the payment's date, amount, a note and the paid_later detail. The
    detail names the paying line and its units: each unit of a payment counts as recovered on one item only (trace finding
    T-C5: counted by date, trace and claim, a second line paid on the same claim recorded $0). arrived_cents: what actually
    arrived after the item's answer when less than the payment (the payer took back an earlier payment of the service
    with it); the recovery is never more."""
    detail = {"payment_date": pay.paid_on or None, "claim": pay.pcn, "trace": pay.trace, "paid_cents": paid_cents,
              "claim_status": pay.status, "how": how, "rule": rule, "line_key": pay.line_key, "units": pay.unit_count}
    if arrived_cents is not None:
        detail["arrived_cents"] = arrived_cents
    return _act("close_with_proof", rule, f, strength, proof, paid_date=pay.paid_on or None, paid_cents=paid_cents, note=note,
                detail=detail, counts_as_recovery=recovery, arrived_cents=arrived_cents)


def _reclass(rule: str, f: Mapping, reclass: str, label: str, hint: str, shortfall: int | None, state: str, proof: list[dict],
             strength: str = "proven", **kw) -> dict:
    return _act("reclassify", rule, f, strength, proof, reclass=reclass, label=label, hint=hint,
                shortfall_cents=None if shortfall is None else int(round(max(shortfall, 0))), state_hint=state, **kw)


def _line_items(items: Iterable[Mapping], arch: Archive, *, zero_paid: bool | None = None,
                categories: Iterable[str] = ("denial", "bundling", "downcoding", "underpayment")) -> list[tuple[Mapping, Ans]]:
    """Open line items with their own 835 answer: zero-paid ones (True), paid ones (False) or both (None). A second payer's
    denial of the share the first payer left (DN7) names the lines that answer the lesion beside it, which detection told
    apart (detect._share_by_line), and the refusal of a drug at its price the lines of its first claim, at a token charge
    (token_drug.corrected): no rule reads them as answers to this one."""
    cats = set(categories)
    out = []
    for f in items:
        if not _is_open(f) or not f.get("line_key") or f.get("category") not in cats:
            continue
        a = arch.lines.get(f["line_key"])
        if a is None or not a.dos:
            continue
        paid = (f.get("paid_cents") or 0) > 0
        if zero_paid is True and paid or zero_paid is False and not paid:
            continue
        ev = f.get("evidence")              # (read only where it can hold a share: every rule passes every item)
        ev = _ev(f) if ev and (isinstance(ev, dict) or '"second_share"' in ev or '"token_dose_lines"' in ev) else {}
        share = ev.get("second_share")
        a.beside = frozenset(share.get("other_lines") or ()) if isinstance(share, dict) else frozenset(ev.get("token_dose_lines") or ()) or None
        a.others = twin_lines.others(f) or None
        out.append((f, a))
    return out


def _after(x: Ans, a: Ans) -> bool:
    """x came after the item's answer a: a later date, or the same date on another remittance."""
    return (x.paid_on or "") > (a.paid_on or "") or ((x.paid_on or "") == (a.paid_on or "") and x.trace != a.trace)


def _before(x: Ans, a: Ans) -> bool:
    return (x.paid_on or "") < (a.paid_on or "")


def _another_services(a: Ans, arch: Archive) -> Ans | None:
    """The answer of ANOTHER service this payment gives back, or None: the payer had answered 11103 as 11102, reversed that answer
    and paid it again under 11102 in the same remittance, and no longer says that 11103 was billed. Its code, charge and payment
    are the reversed answer's, so it is no second payment of the 11102 billed beside it."""
    gone = arch.cancelled()
    return next((c for c in (arch.lines.get(k) for k, r in gone.items() if r.txn == a.txn)
                 if c is not None and c.line_key != a.line_key and (c.bill, c.dos, c.code, c.charge, c.paid) == (a.bill, a.dos, a.code, a.charge, a.paid)
                 and c.billed_code != a.billed_code and _same_payer(c, a)), None)


# ------------------------------------------------------------------------------------- 1. the same payer paid before
def _restates(x: Ans, pays: Sequence[Ans]) -> Ans | None:
    """The earlier standing payment a B13 restatement piece repeats (its amount within $1 or 3%), if the archive has it."""
    amt = x.restated_cents()
    if not amt:
        return None
    return next((p for p in pays if abs((p.paid or 0) - amt) <= max(100, 0.03 * (p.paid or 0))), None)


def _restates_code(x: Ans, a: Ans, pays: Sequence[Ans]) -> bool:
    """A B13 restatement x speaks for the item's billed code only when the payer answered it under that code, or when the
    amount it restates is a payment of that code: a line billed 77401 that the payer answered as 77280 with B13 restates
    a 77280 payment, and says nothing about 77401."""
    if (x.code or "") == (a.billed_code or ""):
        return True
    return _restates(x, [p for p in pays if (p.code or "") == (a.billed_code or "")]) is not None


def _share_words(a: Ans) -> str:
    """'deductible', 'copay', 'deductible and coinsurance': the cost shares an answer put on the patient."""
    kinds = [k for r, k in (("1", "deductible"), ("2", "coinsurance"), ("3", "copay")) if a.pr_cents(frozenset({r}))]
    return " and ".join(kinds) or "share"


def _on_patient(a: Ans) -> bool:
    """The payer allowed the line and put every cent of the allowed amount on the patient's deductible, coinsurance or
    copay, paying $0, with no reason beside its pricing, and not after another payer's answer (detect.Detector._pt_share:
    such a line below the payer's rate is listed at the gap; a capitated visit or a second payer's answer is not)."""
    return (not (a.paid or 0) and (a.allowed or 0) > 0 and a.pr_cents(COST_SHARE_CARCS) == a.allowed and not a.denial_reasons()
            and not _after_other_payer(a))


def _owed_once(allowed: int, expected: int, share: int) -> int:
    """What a payer owes for one service: its own allowed amount (else the expected one), less the patient's share. A
    payer that paid more than that has overpaid by its own reckoning, which is what it will take back."""
    return max((allowed or expected or 0) - (share or 0), 0)


def _paid_in_parts(total: int, share: int, allowed: int, expected: int) -> int:
    """What a payer has allowed for one service it paid more than once. Payments that, with the patient's share, come to no
    more than the expected amount are one payment made in parts, whatever charge their lines repeat ($72.00, then $4.00 on a
    line of the whole charge again, with $18.00 on the patient, for a visit worth $94.00): all of it is allowed, and nothing
    is overpaid. Above the expected amount the payer paid the service twice, and its own allowed amount stands (allowed)."""
    whole = (total or 0) + (share or 0)
    return whole if expected and (allowed or 0) < whole <= expected + 100 else allowed


def share_named(named: int, paid: int, share: int) -> bool:
    """Whether what a new answer takes off as answered before (`named`) is what the payer had paid and the patient's share of it
    together, to the dollar: the share is then still the patient's, though the answer does not repeat it."""
    return share > 0 and abs((named or 0) - (paid or 0) - share) < min(100, share)


EARLIER_PAID_CARCS = ("B13", "94", "23")    # the reasons a payer takes an earlier payment of the service off a new answer with


def _order(x: Ans) -> tuple:
    """The one order of a service's answers (Archive.answers_of's): of two on one day, one is the newer, never each the
    other's."""
    return x.paid_on or "", x.trace or "", x.line_key


def _in_all(answers: Iterable[Ans], expected: int) -> tuple[int, int, int]:
    """What one payer's standing answers of one service come to together: (allowed, paid, the patient's share). Read oldest
    first, each answer is one of three things:
    - it counts the payment before it: its allowed amount covers that payment, its own and the patient's share, or a reason
      takes the payment off (OA-B13, CO-B13, OA-94, OA-23: $84.00 allowed, $56.00 paid before, $18.00 the patient's, $10.00 paid
      now). It speaks for the whole service. After OA-23 only what was paid and what is left to the patient count, never the
      allowed amount it names: a second plan of the payer names a price of its own there, whatever it left unpaid. An answer
      that takes off all the payer had allowed before (OA-23 of $40.00 after $32.00 paid and $8.00 the patient's) takes the
      patient's share off too: that share still stands, beside what this answer leaves the patient;
    - it only adds (a line for part of the charge, or the whole charge again with the difference alone allowed): what it
      allows is added, as long as the sum is no more than the expected amount;
    - it is the service paid again (_paid_in_parts reads the sum, and the payer's own allowed amount stands above it).
    A line that repeats the patient's share of the answer before it is that answer given again, never an addition.
    Each answer is read as it was paid: what a recoupment took of it since (Ans.recouped) is no payment before it, and comes off
    the money returned alone."""
    rows = sorted(answers, key=_order)
    most = max((x.charge or 0) for x in rows)
    allowed = paid = share = cut = 0
    for i, x in enumerate(rows):
        its, got, pr = x.allowed or 0, _was_paid(x), x.pr_cents(COST_SHARE_CARCS)
        before, paid, own_cut = paid, paid + got, x.amount_of("CO", "253")
        cut += own_cut                  # sequestration: allowed, and paid to nobody
        if not i:
            allowed, share = its, pr
            continue
        named = sum(c for _g, r, c in x.adj or () if r in EARLIER_PAID_CARCS and c > 0)
        if before > 0 and max(named, its - got - pr) >= before - 100:
            pr += share if share_named(named, before, share) else 0
            whole = paid + pr + cut
            allowed, share = max(allowed, whole, 0 if x.amount_of("OA", "23") > 0 else its), pr
        elif (x.charge or 0) < most - 100:
            allowed, share = allowed + (its or got + pr), share + pr
        elif not named and (pr != share or not pr) and allowed + (its or got + pr + own_cut) <= (expected or 0) + 100:
            allowed, share = allowed + (its or got + pr + own_cut), share + pr
        else:
            share = max(share, pr)
            allowed = _paid_in_parts(paid, share, max(allowed, its), expected)
    took = _taken_since(rows)
    if expected and paid + share > expected + 100 >= paid - took + share:
        # a payment that came after some of an earlier one was taken back puts that money back first: what stands is not the service
        # paid twice, and what it still lacks is the takeback's item (_taken_in_part_items), never this one's as well
        allowed = max(allowed, expected)
    return allowed, paid - took, share


def _was_paid(x: Ans) -> int:
    """What an answer paid: what stands of it, with what a recoupment took of it since."""
    return (x.standing or 0) + (x.recouped or 0)


def _taken_since(answers: Iterable[Ans]) -> int:
    """What recoupments took back since of these payments that still stand in part."""
    return sum(x.recouped or 0 for x in answers)


def _taken_since_words(answers: Iterable[Ans]) -> str:
    """One sentence for it, after the payments' own words, which name what was paid: '' where nothing was taken."""
    back = _taken_since(answers)
    return f" It took back {_usd(back)} of its payments since." if back else ""


def _short_items(items: Iterable[Mapping]) -> dict[str, str]:
    """{835 line: the id of the open short payment item that lists it}: an item of its own, else a review of many lines
    (evidence 'line_keys')."""
    own: dict[str, str] = {}
    held: dict[str, str] = {}
    for f in items:
        if not _is_open(f) or f.get("category") not in ("underpayment", "downcoding"):
            continue
        if f.get("line_key"):
            own[f["line_key"]] = f.get("finding_id")
        else:
            held.update({lk: f.get("finding_id") for lk in _ev(f).get("line_keys") or () if isinstance(lk, str)})
    return {**held, **own}


def _later_own(a: Ans, arch: Archive, gm: tuple, on_pt: bool = False) -> list[Ans]:
    """The payer's standing answers of the item's own line on another remittance since (or the same day), in the same role
    (primary or secondary), oldest first. on_pt: the item's line was put wholly on the patient, so an answer that puts it
    there again counts too (_on_patient)."""
    role = PRIMARY_STATUSES if a.status in PRIMARY_STATUSES else SECONDARY_STATUSES
    return [x for x in arch.answers_of(a) if x.line_key != a.line_key and _same_payer(x, a) and x.status in role
            and (x.standing > 0 or (on_pt and _on_patient(x))) and _after(x, a) and _attribute(a, x, gm) == "own"]


def _other_lesions(f: Mapping, a: Ans, x: Ans) -> bool:
    """Whether a later answer is about lesions of its own, billed later for the same visit (a claim number, modifiers and a charge of its
    own), and not about the units an item's line of several left out: as many as it billed, or as it left out, are the item's."""
    if x.pcn == a.pcn or (x.charge or 0) == (a.charge or 0) or x.sig() == a.sig():
        return False
    ev = _ev(f)
    n = ev.get("units_billed")
    return bool(n) and x.billed_units not in (n, n - (ev.get("units_allowed") or 0))


def _newer_listed(f: Mapping, a: Ans, later: Iterable[Ans], listed: Mapping[str, str], dropped: Iterable[str]) -> list[Ans]:
    """The payer's newer answers of the item's line that have a short payment item of their own: what is still missing is
    listed there, once. Never one whose item the save does not make (`dropped`: found past its due date), unless this item
    is not made either."""
    fid = f.get("finding_id")
    return [x for x in later if _order(x) > _order(a) and listed.get(x.line_key, fid) != fid
            and (listed[x.line_key] not in dropped or fid in dropped)]


def _persons_items(conn: sqlite3.Connection, since: Mapping[str, str]) -> set[str]:
    """The items among `since` ({finding id: the day of the payer's newer answer}) that a person holds against that answer:
    one they work (worked_ids: Started, Sent, a note, a fax), or one they decided (let go, lost, paid) on that day or later.
    A decision made before the answer was about the money open then: the new answer is a new matter."""
    out: set[str] = set()
    ids = sorted(worked_ids(conn, since))
    if ids:
        from .runtime import practice_date
        for part in _chunks(ids):
            for fid, status, at in conn.execute("SELECT finding_id, status, status_changed_at FROM findings WHERE finding_id IN "
                                                f"({','.join('?' * len(part))})", part):
                if status in ("dismissed", "lost", "resolved") and at and str(practice_date(str(at)))[:10] < str(since[fid] or "")[:10]:
                    continue
                out.add(fid)
    return out


def _noted_only(conn: sqlite3.Connection, ids: Iterable[str]) -> set[str]:
    """The items among `ids` on which a person wrote a note and did nothing else: still open, nothing sent, no fax being prepared."""
    ids = sorted(ids)
    have = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name IN ('faxes', 'meta')")}
    out: set[str] = set()
    for part in _chunks(ids):
        q = ",".join("?" * len(part))
        out |= {r[0] for r in conn.execute(f"SELECT finding_id FROM findings WHERE finding_id IN ({q}) AND status = 'open' AND appealed_at IS NULL", part)}
        if "faxes" in have:
            out -= {r[0] for r in conn.execute(f"SELECT DISTINCT finding_id FROM faxes WHERE direction = 'out' AND finding_id IN ({q})", part)}
        if "meta" in have:
            out -= {r[0][len("fax:prep:"):] for r in conn.execute(f"SELECT key FROM meta WHERE key IN ({q})", [f"fax:prep:{i}" for i in part])}
    return out


def owed_in_second_role(lines: Sequence[Mapping], others_paid: int, expected: int | None,
                        others_left: int | None = None, known_zero: bool = False) -> dict | None:
    """What a payer owes for a service it answered in another role than the one it denied it in (as secondary after a
    denial as primary), and what is left once its payment is counted (the owner's decision 3 of 2026-11-26: the recovery
    is what arrived; what the payer still owes stays listed). lines: the payer's answer lines in that role, as
    {'allowed', 'charge', 'paid', 'adj': [(group, reason, cents)]} ('paid' what still stands of each); others_paid: what
    the other payers paid for the service, by their remittances on file (standing).
    The rule: its allowed amount (else the item's expected amount, sized as the item is), never above the charge, less what
    the other payers paid (their remittances on file; with none on file, the prior payer's answer as the payer itself
    applied it, OA-23), less the patient's share it set (PR), and never more than the other payers left on the line when
    their remittances are on file (`others_left`: the patient share they set; what they took off as contractual is no
    one's to pay, whatever this payer's own allowed amount: review r1-7). With neither, nothing tells what the other payers
    paid and the remainder cannot be sized: None, never a guess, except where the other payer's remittance is on file and
    says it paid $0 (`known_zero`: it put the service wholly on the patient). Integer cents throughout."""
    allowed = sum(max(int(x.get("allowed") or 0), 0) for x in lines)
    charge = sum(max(int(x.get("charge") or 0), 0) for x in lines)
    paid = sum(int(x.get("paid") or 0) for x in lines)
    stated = sum(int(c or 0) for x in lines for g, r, c in (x.get("adj") or []) if g == "OA" and r == "23")
    share = sum(int(c or 0) for x in lines for g, _r, c in (x.get("adj") or []) if g == "PR")
    if (others_paid or 0) > 0 or known_zero:
        prior, prior_from = max(int(others_paid or 0), 0), "on_file"
    elif stated > 0:
        prior, prior_from = stated, "stated"
    else:
        return None
    base = allowed if allowed > 0 else max(int(expected or 0), 0)
    if charge > 0:
        base = min(base, charge)
    owed = max(base - prior - share, 0)
    capped = None
    if prior_from == "on_file" and others_left is not None and max(int(others_left), 0) < owed:
        owed = capped = max(int(others_left), 0)
    return {"owed_cents": owed, "paid_cents": paid, "left_cents": max(owed - paid, 0), "allowed_cents": allowed or None,
            "base_cents": base, "prior_cents": prior, "prior_from": prior_from, "patient_cents": share, "left_by_others_cents": capped}


def second_role_words(due: Mapping, who: str, role: str, day: str | None) -> str:
    """One plain sentence for a payment in another role short of what the payer owes in it (owed_in_second_role)."""
    prior = ("the other payers' payments on file" if due.get("prior_from") == "on_file"
             else "the prior payer's answer as it applied it (OA-23)")
    allowed = due.get("allowed_cents")
    base = (f"its allowed amount {_usd(due['base_cents'])}" if allowed and allowed == due["base_cents"] else
            f"the charge {_usd(due['base_cents'])}" if allowed else f"the expected {_usd(due['base_cents'])}")
    share = f" and the patient's share {_usd(due['patient_cents'])}" if due.get("patient_cents") else ""
    cap = (f", at most the {_usd(due['left_by_others_cents'])} the other payers left on the line"
           if due.get("left_by_others_cents") is not None else "")
    return (f"{who} paid {_usd(due['paid_cents'])} {role} on {day}; it owes {_usd(due['owed_cents'])} for the service in that role "
            f"({base}, less {prior} {_usd(due['prior_cents'])}{share}{cap}), so {_usd(due['left_cents'])} is left to ask it for.")


def same_payer_paid_before(conn: sqlite3.Connection, items: Iterable[Mapping], *, archive: Archive | None = None,
                           standing: Mapping[str, int] | None = None, dropped: Iterable[str] = ()) -> list[dict]:
    """A denial, or a short payment, on a line the same payer had already paid (a payment that still stands, dated before
    the item's remittance): a repeat submission denied again, a duplicate's denial, a replacement claim denied while the
    original's payment stands (practice-manager case C10). Reclassified with the earlier payment as proof, never closed:
    the practice contests about one in six of these (a second-level review, a takeback to come).
    The payment must be the item's own line's (_attribute: the same line control number; or the submission bills the
    code once that day; or the unit-making modifiers 59, XS, 76, RT, ... point to it); where nothing tells the lines
    apart, the payer's earlier payments must cover every unit the submission billed. A payment on another line is a units
    question (rule 3). The payer's own B13 restatement (it repeats a payment as 'previously paid', C07) counts as its word
    that the line was paid: 'proven' when the restated payment is in the archive, 'likely' when it is not. The line paid
    in full before: nothing is owed unless the payer takes the payment back (state 'done'); fewer units than billed: sized
    at the units left, at the payer's own rate per unit.
    A short payment after an earlier payment of the same line: the payer has paid the service twice. Together above
    what the payer owes once (its own allowed amount, less the patient's share), a possible overpayment to settle, and
    no shortfall to chase (size 0); otherwise what is left is what all the payer's standing answers of the service left
    (_in_all), listed once, on the newest answer that has an item: its window is the open one (P1, the owner's decision of
    22 Dec 2026). An earlier answer's own item closes on it (short_pay_topped_up, 'answered_again'); one a person works
    stays, and this one waits under it ('held_by': once.listed_once). `dropped`: the items the save will not make
    (_newer_listed). A remittance that only
    restates the earlier payment (its claim pays less than its lines: _restated_claims) is never a second payment. A B13
    the payer answered under another code (_restates_code) restates that code's payment, not the item's."""
    items = list(items)
    arch = archive or load_archive(conn, items, standing=standing)
    listed = _short_items(items)
    # a physician's price, which the claim as sent alone shows (detect._physicians_at_np_price): the line of the difference paid since
    # names no clinician, and is held to the lower price for PAs and NPs
    physician = {f["line_key"]: f.get("expected_cents") or 0 for f in items if f.get("line_key") and _ev(f).get("clinician_by_837") == "physician"}
    out = []
    for f, a in _line_items(items, arch):
        if (f.get("paid_cents") or 0) > 0 and _ev(f).get("rest_denied"):
            # the rest of a part payment (detect.rest_denied): the payer's earlier payments of the service are the part its
            # dollars already leave out (what it denied, never more than the service brings less what was paid), not a
            # second payment of it
            continue
        if (f.get("paid_cents") or 0) > 0 and _another_services(a, arch):
            continue            # it pays another service again, which the payer answered under this code: no second payment
        ans = arch.answers_of(a)
        gm = _groups(a)
        same = [x for x in ans if x.line_key != a.line_key and _same_payer(x, a) and x.status != REVERSAL_STATUS]
        before = [x for x in same if x.standing > 0 and _before(x, a) and x.status in PAYMENT_STATUSES]
        stand = [x for x in same if x.standing > 0 and x.status in PAYMENT_STATUSES]
        restating = [x for x in same if x.restated_cents() and _restates_code(x, a, stand)]
        own_piece = bool(a.restated_cents()) and _restates_code(a, a, stand)
        if not before and not restating and not own_piece:
            continue
        # a second payer that had answered the share before (detect._answered_before): all of it, and this is a second copy; or a smaller one, and
        # what it paid then does not answer what the first payer leaves now
        told = _ev(f).get("second_share")
        told = told.get("answered_before") if isinstance(told, dict) else None
        if told and not told["whole"]:
            continue
        who = (before[0] if before else restating[0] if restating else a).payer_name or "The payer"
        if (f.get("paid_cents") or 0) > 0:
            mine = [x for x in before if _attribute(a, x, gm) != "other"]
            since = _later_own(a, arch, gm)
            if not mine or _newer_listed(f, a, since, listed, dropped):
                continue                # (answered again since: this item closes on that newer answer's, rule 4)
            first = mine[0]
            proof = [_proof(x, "payment", True) for x in mine] + [_proof(a, _kind(a), False)] + [_proof(x, "payment", True) for x in since]
            earlier = sum(_was_paid(x) for x in mine)
            expected = max([f.get("expected_cents") or 0] + [physician.get(x.line_key, 0) for x in mine])
            best_allowed, total, share = _in_all(mine + [a] + since, expected)
            took = _taken_since_words(mine + [a] + since)
            owed = _owed_once(best_allowed, expected, share)
            over = total - owed if owed else 0
            left = max(0, expected - best_allowed) if expected else 0
            short = bool(expected) and _still_short(best_allowed, expected)
            strength = "proven" if any(x.status in PRIMARY_STATUSES for x in mine) else "likely"
            if a.restated:
                # the item's remittance lists the payment again and takes it off at the claim level: not a second payment
                hint = (f"{who} paid this service {_usd(earlier)} on {first.paid_on}. The remittance of {a.paid_on} lists {_usd(a.paid)} on "
                        f"the line again, but its claim paid {_usd(a.claim.net)} ({a.claim.adj_text()}): it repeats that payment, it is not "
                        "a second one." + (f" The rate is still {_usd(left)} short of the expected {_usd(expected)}." if short else
                                           " The service is paid; nothing is owed unless the payer takes the payment back."))
                out.append(_reclass(R_PAID_BEFORE, f, "paid_before", "Already paid by this payer (restated)", hint, left,
                                    "work_now" if short else "done", proof, strength))
                continue
            hint = (f"{who} had already paid this service {_usd(earlier)} on {first.paid_on}; this payment is a second one "
                    f"({_usd(a.paid)}).") + took
            if over > 100:
                hint += (f" Together they come to {_usd(total)}, {_usd(over)} more than the payer owes once: a possible overpayment to "
                         "settle with the payer, not a shortfall to chase.")
                out.append(_reclass(R_PAID_BEFORE, f, "paid_before", "Paid twice by this payer", hint, 0, "work_now", proof, strength,
                                    possible_overpayment_cents=over))
            else:
                hint += (f" The rate is still {_usd(left)} short of the expected {_usd(expected)}." if short
                         else " Together they pay the service in full." if not took else " Before that, they paid the service in full.")
                # an earlier answer's item a person works, or decided since this answer, holds the same money: this one waits
                # under it (never one a person works too: then each keeps its status, and the money is the newest answer's)
                earlier_items = {listed[x.line_key]: a.paid_on for x in mine if listed.get(x.line_key, f.get("finding_id")) != f.get("finding_id")}
                holding = _persons_items(conn, earlier_items) if earlier_items and short else set()
                if holding and worked_ids(conn, [f.get("finding_id")]):
                    holding = set()
                keep = next((listed[x.line_key] for x in reversed(mine) if listed.get(x.line_key) in holding), None)
                out.append(_reclass(R_PAID_BEFORE, f, "paid_before", "Already paid by this payer", hint, left,
                                    "work_now" if short else "done", proof, strength, **({"held_by": keep} if keep else {})))
            continue
        if twin_lines.another_lines(f):
            continue                    # (refused as the copy of its claim's other line: that payment is the other line's, and rule 3 counts the two)
        need = _units_billed(a, gm)
        # the item is the payer's own restatement of an earlier payment (a B13 piece)
        if own_piece:
            match = _restates(a, [x for x in same if x.standing > 0 and not _after(x, a)])
            if match is None and not stand and any((x.paid or 0) > 0 and x.status in PAYMENT_STATUSES and not _after(x, a) for x in same):
                # (all it had paid for the service is on file, and it took all of that back: there is no payment left for it to repeat. 1 Jan 2027:
                # the page sent a biller to look up a payment whose takeback was on file)
                continue
            proof = ([_proof(match, "payment", True)] if match else []) + [_proof(a, "denial", True, f"{who} restated {_usd(a.restated_cents())} "
                                                                           f"as paid before (B13) on {a.paid_on}")]
            hint = (f"{who} says it already paid this line {_usd(a.restated_cents())} (B13, previously paid)"
                    + (f": its payment of {match.paid_on} is on file. " if match else ": that payment's remittance is not on file. ")
                    + "This is a restatement, not a denial. Nothing is owed unless the payer takes the payment back.")
            out.append(_reclass(R_PAID_BEFORE, f, "paid_before", "Already paid by this payer (restated)", hint, 0, "done", proof,
                                "proven" if match else "likely"))
            continue
        tag = {x.line_key: _attribute(a, x, gm) for x in before + restating}
        own = [x for x in before if tag[x.line_key] == "own"]
        own_restated = [x for x in restating if tag[x.line_key] == "own"]
        if own:
            got = _units_paid(own)
            prim = [x for x in own if told or x.status in PRIMARY_STATUSES]
            strength = "proven" if prim else "likely"
            proof = [_proof(x, "payment", True) for x in own] + [_proof(a, _kind(a), False)]
            if got >= a.billed_units:
                hint = (f"{who} had answered this share on {told['on']}: it paid {_usd(told['paid'])}"
                        + (f" and left {_usd(told['patient'])} on the patient" if told["patient"] else "")
                        + f". This is its refusal of a second copy of the claim ({_reasons_text(a)}): it owes nothing more unless it takes that payment back."
                        if told else
                        f"Already paid by {who} on {own[0].paid_on} ({_usd(sum(x.standing for x in own))}); this is a later denial of the "
                        f"same line. Nothing is owed unless the payer takes that payment back.")
                out.append(_reclass(R_PAID_BEFORE, f, "paid_before", "Already paid by this payer, denied again", hint, 0, "done", proof,
                                    strength, units_billed=a.billed_units, units_paid=got))
            else:
                per = _per_unit(prim or own, (f.get("expected_cents") or 0) / max(a.billed_units, 1) or None)
                size = _cap(per * (a.billed_units - got), f) if per else f.get("shortfall_cents")
                hint = (f"{who} paid {got:g} of the {_units_text(a.billed_units)} this line billed, on {own[0].paid_on}; this denial is of "
                        f"the rest" + (f", worth about {_usd(size)} at the payer's own rate per unit." if per else "."))
                out.append(_reclass(R_PAID_BEFORE, f, "paid_before_part", "Partly paid by this payer before", hint, size, "work_now", proof,
                                    strength, units_billed=a.billed_units, units_paid=got))
        elif own_restated:
            pays = [x for x in same if x.standing > 0]
            match = next((m for m in (_restates(x, pays) for x in own_restated) if m), None)
            r = own_restated[0]
            proof = ([_proof(match, "payment", True)] if match else []) + [_proof(r, "denial", True, f"{who} restated {_usd(r.restated_cents())} "
                                                                           f"on this line as paid before (B13) on {r.paid_on}")] + [_proof(a, _kind(a), False)]
            hint = (f"{who} says it already paid this line {_usd(r.restated_cents())} (B13 on {r.paid_on})"
                    + (f"; its payment of {match.paid_on} is on file." if match else "; that payment's remittance is not on file.")
                    + " Nothing is owed unless the payer takes the payment back.")
            out.append(_reclass(R_PAID_BEFORE, f, "paid_before", "Already paid by this payer (restated)", hint, 0, "done", proof,
                                "proven" if match else "likely"))
        elif before and _units_covered(a, before, gm) >= need:
            # every billed line of the submission was paid before, this one among them however the lines are numbered now
            prim = [x for x in before if x.status in PRIMARY_STATUSES]
            proof = [_proof(x, "payment", True) for x in before] + [_proof(a, _kind(a), False)]
            hint = (f"Already paid by {who} on {before[0].paid_on} ({_usd(sum(x.standing for x in before))}), every unit the claim billed; "
                    "this is a later denial of the same service. Nothing is owed unless the payer takes that payment back.")
            out.append(_reclass(R_PAID_BEFORE, f, "paid_before", "Already paid by this payer, denied again", hint, 0, "done", proof,
                                "proven" if prim else "likely", units_billed=need, units_paid=_units_covered(a, before, gm)))
    return out


# ----------------------------------------------------------------------------------------- 2. another payer paid first
WRONG_PAYER_CARCS = frozenset({"B11", "109", "22", "24", "26", "27", "31", "32", "33", "177", "200"}) | INJURY_CARCS
WRONG_PAYER_RARCS = frozenset({"N418", "N30"})
COB_CARCS = frozenset({"22"})           # another payer covers this first: the payer is a secondary that wants the primary's answer
NOT_ITS_CARCS = WRONG_PAYER_CARCS - COB_CARCS   # not its member, not its claim, not covered that day
INFO_CARCS = PAPER_CARCS | {"16"}               # the payer asks for information, records or an attachment: what it declined
                                                # is collectible once that is sent, not the patient's


def _in_force(answers: Sequence[Ans]) -> list[Ans]:
    """A payer's answers without the ones it gave again: where each of its claims for one claim number carries the line once, its newest answer stands
    in the place of the ones before, though no reversal of them is on file. What it left on the patient is what the newest says, never the sum (30 Dec
    2026: a plan that first left $5 of a visit and then $50 read as two units of $27.50 each). Answers to two lines of the claim are of two
    lesions, and both stand (codes.one_line). A payer is one by its name or group, whatever id its remittances carry: that one changed it between the two."""
    out = []
    for x in answers:
        its = [y for y in answers if y is x or y.pcn == x.pcn and _same_payer(x, y)]
        again = len({y.claim_key for y in its}) == len(its) and any((y.paid_on or "") > (x.paid_on or "") and one_line(
            x, y, line=lambda z: own_line_number(z.lcn), claim=lambda z: z.claim.pccn, mods=lambda z: z.mods) for y in its)
        out += [] if again else [x]
    return out


def _denied_units(a: Ans, prim: Sequence[Ans]) -> float:
    """The units the denied line billed. A payer that denies a line often reports no units on it (SVC05 0 and no SVC07);
    the line then billed what the primary paid on the line it matches (the same line control number, or the same
    charge)."""
    if (a.units or 0) or (a.orig_units or 0):
        return a.billed_units
    m = next((x for x in prim if (a.lcn and x.lcn == a.lcn) or abs((x.charge or 0) - (a.charge or 0)) <= 100), None)
    return m.billed_units if m is not None else a.billed_units


def _medicaid_owes(f: Mapping, paid_first: Mapping[tuple, int], share: Mapping[tuple, int]) -> tuple[int, bool] | None:
    """What a Medicaid plan that denied a whole claim after another payer answered it owes by its own prices: for each service, its price
    less what the first payer paid for it, at most the share that payer left on it and never below $0, added over the claim's services
    (Medicaid pays the lesser of the two). `paid_first` and `share`: (code, date) -> the first payer's standing payment, and what it put on
    the patient's deductible, coinsurance or copay. (cents, whether every price in it is Medicaid's own rate), or None where the payer is
    no Medicaid plan (detection keeps the prices of the claim's services, 'each_worth', for one alone). A service
    with no price counts at its whole share: what is owed of it is not known, and never more. Fix wave F2: the share named by a second
    payer's claim-level denial was more than Medicaid's own rate. 31 Dec 2026: one service of which Medicaid's payments showed no sure rate
    left the row at everything the first payer had put on the patient, about three times what Medicaid pays."""
    prices, own = _ev(f).get("each_worth"), _ev(f).get("rate_expected") or {}
    if not isinstance(prices, dict):
        return None
    out, sure = 0, True
    for (code, dos), room in share.items():
        name = f"{code} {dos or ''}".strip()
        price = prices.get(name)
        sure = sure and (name in own or not room)
        out += room if price is None else max(0, min(price - paid_first.get((code, dos), 0), room))
    return out, sure


def _owes_words(who: str, owes: int, share: int, sure: bool = True) -> str:
    """Why a Medicaid plan answering second owes less than the share the first payer left (_medicaid_owes)."""
    if not owes:
        return (f" {who} pays a service it answers second only up to its own rate less what the first payer paid, and that leaves "
                f"nothing of the {_usd(share)} share: it is written off (a Medicaid member is never billed)")
    return (f" {who} pays a service it answers second only up to its own rate less what the first payer paid: it owes {'' if sure else 'about '}"
            f"{_usd(owes)} of the {_usd(share)} share, and the rest is written off (a Medicaid member is never billed)")


def other_payer_paid_first(conn: sqlite3.Connection, items: Iterable[Mapping], *, archive: Archive | None = None,
                           standing: Mapping[str, int] | None = None) -> list[dict]:
    """A payer's denial of a service another payer had already paid as primary (a payment that still stands, before the
    denial or the same day on another remittance): a second payer's answer after the primary paid, or a plan that is not
    the patient's denying after the primary and the Medigap paid (practice-manager case C09). Not a denial of the service:
    the item says who paid, and is sized at what the primary left to the patient that no other payer has paid or put on
    the patient since (a secondary's payment or cost share; the denying payer's own payment on another line of the same
    service counts too), for the item's units of what the primary paid. Nothing left: 'done'. Something left: that is all
    the denial is about (a Medicaid crossover denied for enrollment, a Medigap's denial), and the item stays to work at
    that size, or at the size detection gave a second payer's denial of the share where that is less (its evidence's
    second_share, DN7: read with EMA's line of the service and with second payers' payments this archive's ledger never
    holds). Where the denying payer says the claim is not its to pay as primary (CO-22, coordination of benefits),
    it is sent again as a secondary claim with the primary's payment. Where it says the patient or the claim is not its
    at all (B11, 109, 27, N418, ...) and no other plan answered the service, no payer owes the share: the patient's
    share is billed as usual ('done', the share kept as information); another plan that answered gets it as secondary.
    A denying payer that paid part of the share as secondary (on its own line, or at its claim's level) and declined the
    rest: 'done', the rest is the patient's; but where it asks for information, records or an attachment (CO-16,
    CO-226, CO-252) it has not declined the rest, which stays to work.
    Two Medicare contractors (one paid, the other denied) are no primary and secondary: one of them should pay the
    service, so the item keeps its size, 'likely', with the jurisdiction to check while the window is open; unless the
    one that denied says the claim is not in its jurisdiction (CO-109, N104): the other's payment is then the answer. A payment
    another payer made only as secondary says nothing here: a crossover secondary pays on the primary's answer, and when
    the primary has since reversed its payment and denied the line (Medicare's takebacks) the denial is real."""
    items = list(items)
    arch = archive or load_archive(conn, items, standing=standing)
    out = []
    gone = arch.cancelled()             # (an answer its payer took back since settles nothing, its patient's share included)
    for f, a in _line_items(items, arch):
        # the rest of a share its second payer paid part of and denied again (detect._emit_rests), put on the patient since, or one
        # lesion's share beside another's where EMA alone knows the first payer's payment (detect._share_by_line)
        since = _ev(f).get("second_share")
        since = since.get("rest_on_patient") if isinstance(since, dict) else None
        if isinstance(since, dict) and since.get("date"):
            who = a.payer_name or "the payer"
            hint = (f"{who} answered {'the rest' if _ev(f).get('rest_denied') else 'this line again'} on {since['date']} and put "
                    f"{_usd(int(since.get('cents') or 0))} of it on the patient "
                    "(deductible, coinsurance or copay): it is the patient's, billed as usual. Nothing is left to collect from a payer.")
            out.append(_reclass(R_OTHER_PAYER, f, "other_payer_paid", "Paid by another payer first", hint, 0, "done",
                                [_proof(a, _kind(a), False)] + [_proof(x, _kind(x), True) for x in arch.answers_of(a)
                                                                if x.paid_on == since["date"] and _same_payer(x, a)], "proven",
                                paid_by=_ev(f)["second_share"].get("first_payer"), patient_share_left_cents=0))
    for f, a in _line_items(items, arch, zero_paid=True):
        ans = arch.answers_of(a)
        firsts = [x for x in ans if x.line_key != a.line_key and (x.standing > 0 or x.line_key not in gone and x.to_patient_only())
                  and not _same_payer_loose(x, a) and x.status in PRIMARY_STATUSES
                  and not _after_other_payer(x) and (_before(x, a) or ((x.paid_on or "") == (a.paid_on or "") and x.trace != a.trace))]
        prim = [x for x in firsts if x.standing > 0]
        # (a payment its payer has since answered again, leaving the whole service on the patient, is no payment of it any more, though no
        # reversal is on file: the share detection read is what that newest answer leaves)
        if not prim or isinstance(_ev(f).get("second_share"), dict) and not any(x.standing > 0 for x in _in_force(firsts)):
            continue
        p = prim[0]
        proof = [_proof(x, "payment", True) for x in prim]
        who = _named(a)
        own_rem = set(a.rem or []) | set(a.claim.rem or [])
        elsewhere = "109" in {r for _g, r, _c in a.denial_reasons()} or "N104" in own_rem
        if a.kind == "medicare" and all(x.kind == "medicare" for x in prim) and not elsewhere:
            # two Medicare contractors: whichever jurisdiction is right pays; the other's payment may be taken back later
            # (a contractor that says the claim is not in its jurisdiction, CO-109 or N104, has answered that: read below)
            hint = (f"{p.payer_name}, another Medicare contractor, paid this service on {p.paid_on} ({_usd(sum(x.standing for x in prim))}); "
                    f"{who} denied it ({_reasons_text(a)}). One contractor pays a service: check which jurisdiction is right for it (where "
                    f"the service was done) while the window to dispute {who}'s answer is open. If {p.payer_name} is right, nothing is owed by "
                    f"{who}; if {p.payer_name}'s payment is taken back later, this denial is the one to dispute.")
            out.append(_reclass(R_OTHER_PAYER, f, "other_medicare_contractor", "Paid by the other Medicare contractor", hint, None,
                                "work_now", proof + [_proof(a, _kind(a), False)], "likely", paid_by=p.payer_name))
            continue
        now = _in_force(prim)
        share = sum(x.pr_cents(COST_SHARE_CARCS) for x in now)
        taken = {x.line_key for x in prim}
        # detection read the share line by line where the answer speaks for several lines of the service (two lesions, DN7): this
        # line's share is its own, never split over the units again
        by_line = _ev(f).get("second_share") if isinstance(_ev(f).get("second_share"), dict) else {}
        by_line = by_line if by_line.get("by_line") else None
        if by_line:
            share = int(by_line.get("share_cents") or 0)
        later = [x for x in ans if x.line_key != a.line_key and x.line_key not in taken and x.status != REVERSAL_STATUS and x.line_key not in gone
                 and not any(_same_payer(x, q) for q in prim)
                 and (x.standing > 0 or (x.status in SECONDARY_STATUSES and x.pr_cents(COST_SHARE_CARCS)))]
        settled = sum(x.standing for x in later) + sum(x.pr_cents(COST_SHARE_CARCS) for x in later if x.status in SECONDARY_STATUSES)
        # the denying payer's own claim, billing only this service, paid more than its lines list (the payment sits at the
        # claim level): it processed the share as secondary and declined the rest
        own_claim = [x for x in a.claim.lines if x.billed_code == a.billed_code and x.dos == a.dos]
        claim_paid = (max(0, (a.claim.paid or 0) - sum(max(x.paid or 0, 0) for x in a.claim.lines))
                      if a.claim.status != REVERSAL_STATUS and len(own_claim) == len(a.claim.lines) else 0)
        settled += claim_paid
        denier_paid = claim_paid + sum(x.standing for x in later if _same_payer(x, a))
        units = _units_paid(now)
        left = max(0, share - settled)
        mine = _denied_units(a, now)
        if not by_line and units > mine and (a.charge or 0) < sum(x.charge or 0 for x in now) - 100:
            # the item's line billed fewer units than the primary paid: its part of what is left, over the units the denying payer
            # has not paid itself on its other lines (three lines, one paid: each of the two it denied holds half of what is left,
            # never a third), and never more than its part of the share
            rest = max(mine, units - _units_paid([x for x in later if x.standing > 0 and _same_payer(x, a)]))
            left = min(int(round(left * mine / rest)), int(round(share * mine / units)))
        proof += [_proof(x, _kind(x), False) for x in later] + [_proof(a, _kind(a), False)]
        paid_later = [x for x in later if x.standing > 0]
        hint = (f"Paid by {p.payer_name} as primary on {p.paid_on} ({_usd(sum(x.standing for x in prim))}"
                + (f" for {_units_text(units)}" if units > 1 else "") + ")"
                + (f", and by {_named(paid_later[0])} ({_usd(sum(x.standing for x in paid_later))})" if paid_later else ""))
        reasons = {r for _g, r, _c in a.denial_reasons()}
        not_its = bool(reasons & NOT_ITS_CARCS) or any(r in WRONG_PAYER_RARCS for r in (a.rem or []))
        cob = bool(reasons & COB_CARCS)
        asks = bool(reasons & INFO_CARCS)
        # another plan of the patient's that answered the service (neither the primary nor the payer that denied it)
        other_plan = next((x for x in ans if x.line_key != a.line_key and x.status != REVERSAL_STATUS and not _void(x)
                           and not _same_payer_loose(x, a) and not any(_same_payer_loose(x, q) for q in prim)), None)
        state = "work_now" if left else "done"
        size = left
        if left and denier_paid > 0 and not asks:
            # it answered as the secondary it is, paid part of the share and declined the rest: no payer owes the rest (a
            # payer that asks for information or records for the rest has not declined it: that is the work below)
            hint += (f": {who} paid {_usd(denier_paid)} of the patient's share as secondary and declined the rest ({_reasons_text(a)}). "
                     f"The rest, {_usd(left)}, is the patient's, billed as usual (a Medicaid member is never billed: it is written off).")
            state, size = "done", 0
        elif left and not_its and not cob:
            if other_plan is not None:
                hint += (f": {who} says the claim is not its to pay ({_reasons_text(a)}). The patient's share the primary left, {_usd(left)}, "
                         f"goes to {other_plan.payer_name} as a secondary claim.")
            else:
                hint += (f": {who} says the claim is not its to pay ({_reasons_text(a)}), and no other plan answered this service. No payer owes "
                         f"the patient's share the primary left ({_usd(left)}): it is the patient's, billed as usual, unless the patient has "
                         "another plan for that day.")
                state, size = "done", 0
        elif left and cob:
            hint += (f": {who} says another payer covers this claim first ({_reasons_text(a)}): it is not its to pay as primary. Send it as a "
                     f"secondary claim with {'the first plan' if a.second_plan and not p.second_plan else p.payer_name}'s payment: the patient's share "
                     f"the primary left, {_usd(left)}, is what is left "
                     "(never billed to a Medicaid member).")
        elif left:
            hint += (f": this denial by {who} is about the patient's share the primary left, {_usd(left)}, not the whole service. "
                     "Fix what it asks and send it as a secondary claim, or bill the patient where the plan allows it (never a Medicaid member).")
        else:
            hint += f": this denial by {who} is another payer's answer, not a denial to appeal. Nothing is left to collect from a payer."
        if size and isinstance(_ev(f).get("second_share"), dict) and 0 < int(f.get("shortfall_cents") or 0) < size:
            # a second payer's denial of the share, sized by detection (DN7) with what this rule does not read: EMA's line of
            # the service (what the patient paid, its balance) and second payers' payments the archive's ledger never holds
            # (claim status 20 and 21). Never raised here
            size = int(f["shortfall_cents"])
            hint += f" Of it, {_usd(size)} is left to collect."
        if size and isinstance(_ev(f).get("second_share"), dict) and _ev(f)["second_share"].get("since"):
            hint += " " + _ev(f)["second_share"]["since"]       # the first payer answered again, or paid more, after this denial
        out.append(_reclass(R_OTHER_PAYER, f, "other_payer_paid", "Paid by another payer first", hint, size, state, proof, "proven",
                            paid_by=p.payer_name, patient_share_left_cents=left))
    return out + _claim_after_primary(items, arch)


def _claim_reasons(cl: Claim) -> list[tuple[str, str, int]]:
    """A whole claim's reasons for not paying: its claim-level ones and its lines' (not the payer's pricing, not the cost
    share), largest first."""
    got: Counter = Counter()
    for g, r, c in list(cl.adj or []) + [x for a in cl.lines for x in (a.adj or [])]:
        if c > 0 and r not in PRICING_CARCS and not (g == "PR" and r in COST_SHARE_CARCS):
            got[(g, r)] += c
    return sorted(((g, r, c) for (g, r), c in got.items()), key=lambda x: (-x[2], x[0], x[1]))


def _claim_after_primary(items: list, arch: Archive) -> list[dict]:
    """Rule 2 for a whole claim (CLAIM_DENIED_UNPAID): a payer denied the claim (claim status 4) after another payer
    answered its services as primary and paid (a payment that still stands, before the denial or the same day on another
    remittance): a second payer's answer to the claim sent to it as if it were primary (a Medicaid plan behind a Medicare
    Advantage plan denying for the clinician's enrollment or NPI). As for a line, the item names the primary's payment and
    is sized at the patient's share the primary left on the claim's services (what it put on the patient's deductible,
    coinsurance or copay, on the lines it paid and on those it put wholly on the patient) that no other payer has paid or
    put on the patient since; nothing left: 'done'. A claim sent back with no service lines is about the bill's services.
    The same branches as a line's decide what is left to do: another payer covers the claim first (CO-22), it is not the
    payer's (not its member, B11, 109...), the payer paid part of the share and declined the rest, or the share to collect.
    An item detection made of a refusal with no service lines (its evidence's share_refused: detect._snb_on_refusals) is read so
    whatever its claim status, and where the first payer paid nothing and put the services wholly on the patient too; it is worth
    no more than detection left of the share (what the patient paid, by EMA's line, is off it)."""
    out = []
    services: dict[str, set] = defaultdict(set)
    for bill, code, dos in arch.by_service:
        services[bill].add((code, dos))
    gone = arch.cancelled()
    for f in items:
        if not _is_open(f) or f.get("line_key") or f.get("signal") != "CLAIM_DENIED_UNPAID" or not f.get("claim_key"):
            continue
        cl = arch.claims.get(f["claim_key"])
        refused = _ev(f).get("share_refused")
        if cl is None or (cl.status != "4" and not refused):
            continue
        svcs = {(a.billed_code, a.dos) for a in cl.lines if a.dos and a.billed_code} or services.get(cl.bill, set())
        ans = [x for code, dos in sorted(svcs) for x in arch.service(cl.bill, code, dos) if x.claim_key != cl.claim_key]
        before = [x for x in ans if (x.paid_on or "") < (cl.paid_on or "") or ((x.paid_on or "") == (cl.paid_on or "") and x.trace != cl.trace)]
        paid = [x for x in before if x.status in PRIMARY_STATUSES and x.standing > 0 and x.line_key not in gone and not _same_payer_loose(x, cl)]
        # the first payer paid nothing and put the services on the patient (a deductible): its answer comes first all the same
        firsts = paid or [x for x in before if refused and x.status in PRIMARY_STATUSES and x.line_key not in gone
                          and not _same_payer_loose(x, cl) and x.to_patient_only()]
        if not firsts or (cl.kind == "medicare" and all(x.kind == "medicare" for x in firsts)):
            continue                # (two Medicare contractors: rule 2 reads that per line)
        p = firsts[0]
        # the primary's answers of the claim's services: what it paid, and what it put wholly on the patient
        mine = [x for x in before if x.status in PRIMARY_STATUSES and x.line_key not in gone and _same_payer(x, p)
                and (x.standing > 0 or x.to_patient_only())]
        share = sum(x.pr_cents(COST_SHARE_CARCS) for x in mine)
        taken = {x.line_key for x in mine}
        later = [x for x in ans if x.line_key not in taken and x.status != REVERSAL_STATUS and x.line_key not in gone
                 and not any(_same_payer(x, q) for q in mine)
                 and (x.standing > 0 or (x.status in SECONDARY_STATUSES and x.pr_cents(COST_SHARE_CARCS)))]
        claim_paid = max(0, (cl.paid or 0) - sum(max(x.paid or 0, 0) for x in cl.lines))
        settled = sum(x.standing for x in later) + sum(x.pr_cents(COST_SHARE_CARCS) for x in later if x.status in SECONDARY_STATUSES) + claim_paid
        denier_paid = claim_paid + sum(x.standing for x in later if _same_payer(x, cl))
        left = max(0, share - settled)
        if refused:
            left = min(left, int(refused.get("left_cents") or 0))
        # a Medicaid plan owes the share only up to its own rate less the first payer's payment, service by service (fix wave F2)
        first_paid: dict[tuple, int] = defaultdict(int)
        first_left: dict[tuple, int] = defaultdict(int)
        for x in mine:
            first_paid[(x.billed_code, x.dos)] += max(x.standing, 0)
            first_left[(x.billed_code, x.dos)] += x.pr_cents(COST_SHARE_CARCS)
        owes, sure = _medicaid_owes(f, first_paid, first_left) or (None, True)
        owed_by_it = False              # the share is the denying payer's to pay (sent to it again as secondary)
        who = cl.payer_name or "the payer"
        rs = _claim_reasons(cl)
        reasons = {r for _g, r, _c in rs}
        said = ", ".join(f"{g}-{r}" for g, r, _c in rs[:3]) or "no reason code"
        rem = set(cl.rem or []) | {r for a in cl.lines for r in (a.rem or [])}
        not_its = bool(reasons & NOT_ITS_CARCS) or bool(rem & WRONG_PAYER_RARCS)
        other_plan = next((x for x in ans if x.status != REVERSAL_STATUS and not _void(x) and not _same_payer_loose(x, cl)
                           and not any(_same_payer_loose(x, q) for q in mine)), None)
        paid_later = [x for x in later if x.standing > 0]
        hint = ((f"Paid by {p.payer_name} as primary on {p.paid_on} ({_usd(sum(x.standing for x in mine))})" if paid else
                 f"Put on the patient by {p.payer_name} as primary on {p.paid_on} ({_usd(int(refused.get('put_cents') or 0) or share)})")
                + (f", and by {_named(paid_later[0])} ({_usd(sum(x.standing for x in paid_later))})" if paid_later and paid else
                   f", and paid by {_named(paid_later[0])} ({_usd(sum(x.standing for x in paid_later))})" if paid_later else ""))
        state, size = ("work_now" if left else "done"), left
        if left and denier_paid > 0 and not reasons & INFO_CARCS:
            hint += (f": {who} paid {_usd(denier_paid)} of the patient's share as secondary and declined the rest of the claim ({said}). "
                     f"The rest, {_usd(left)}, is the patient's, billed as usual (a Medicaid member is never billed: it is written off).")
            state, size = "done", 0
        elif left and not_its and not reasons & COB_CARCS:
            if other_plan is not None:
                hint += (f": {who} says the claim is not its to pay ({said}). The patient's share the primary left, {_usd(left)}, goes to "
                         f"{other_plan.payer_name} as a secondary claim.")
            else:
                hint += (f": {who} says the claim is not its to pay ({said}), and no other plan answered it. No payer owes the patient's "
                         f"share the primary left ({_usd(left)}): it is the patient's, billed as usual, unless the patient has another plan "
                         "for that day.")
                if not refused:
                    state, size = "done", 0
                # (one detection sized takes the place of a second payer's bill on the lists: it stays there until a person has
                # looked for that other plan and moved the share to the patient)
        elif left and reasons & COB_CARCS:
            hint += (f": {who} says another payer covers this claim first ({said}): it is not its to pay as primary. Send it as a "
                     f"secondary claim with {p.payer_name}'s {'payment' if paid else 'remittance'}: the patient's share the primary left, "
                     f"{_usd(left)}, is what is left (never billed to a Medicaid member).")
            owed_by_it = True
        elif left:
            hint += (f": this claim denial by {who} ({said}) is about the patient's share the primary left, {_usd(left)}, not the whole "
                     "claim. Fix what it asks and send it as a secondary claim, or bill the patient where the plan allows it (never a "
                     "Medicaid member).")
            owed_by_it = True
        else:
            hint += f": this claim denial by {who} is another payer's answer, not a denial to appeal. Nothing is left to collect from a payer."
        if owed_by_it and owes is not None and owes < left and (owes or sure):      # (a price not sure of closes nothing)
            size, state = owes, ("work_now" if owes else "done")
            hint = hint.rstrip(". ") + "." + _owes_words(who, owes, left, sure) + "."
        proof = [_proof(x, "payment" if paid else _kind(x), True) for x in firsts] + [_proof(x, _kind(x), False) for x in later]
        proof += [_proof(cl.lines[0], _kind(cl.lines[0]), False)] if cl.lines else []
        out.append(_reclass(R_OTHER_PAYER, f, "other_payer_paid", "Paid by another payer first" if paid else
                            "The share another payer left", hint, size, state, proof, "proven",
                            paid_by=p.payer_name, patient_share_left_cents=left))
    return out


def _still_short(have: float, expected: float, line: float | None = None, *, floor: int | None = None) -> bool:
    """Whether a service the payer has allowed `have` for, its pieces and later payments counted, is still a short payment
    against `expected`: what is missing makes one as detection does (detect.short_enough: 3 percent of the line's expected
    amount and $1, `floor` where the caller has its own; the owner's decisions of 22 Dec 2026). `line`: the item's own
    expected amount where several lines of the code are measured together, so that a line paid in full never hides what
    the one beside it is short. (95 percent of the expected amount closed it until then: a line $4 short of $98 beside
    one paid in full read as paid.)"""
    from .detect import short_enough    # at call time: detect.py is loaded (it calls this), as _fid
    return short_enough(int(round(expected - have)), int(round(line or expected)), floor)


# ---------------------------------------------------------------------------------------------------------- 3. units
def units_split(conn: sqlite3.Connection, items: Iterable[Mapping], *, archive: Archive | None = None,
                standing: Mapping[str, int] | None = None) -> list[dict]:
    """A denial or a short payment that is a units split across lines of one code (pay per unit against billed units).
    The payer's payments of the service (any claim, any date, the code the practice billed) are tied to the submission's
    billed lines (_attribute: line control number, the code billed once, the unit-making modifiers):
    - zero-paid, and the item's own line was paid on or after its remittance (another line of the claim was the one
      denied): closed with that payment as proof, unless detection found that the payer, in the same role, paid under half
      of what the service brings (evidence 'paid_short', DN2): the denial stays listed at the rest;
    - zero-paid, and the payer paid other lines of the submission but not this one: the item is the unit (or units)
      denied, sized at the payer's own rate per unit, never above its own expected amount;
    - zero-paid, payments that cannot be tied to a line: by units, every unit paid with a paid line on the same claim
      closes it, some units paid makes it the units left;
    - paid short while another line of the code on the claim was paid: measured over the lines together (a line the payer
      split into pieces, or the payer spreading its allowed amount over the units); at the expected amount together it
      is not short.
    A line the payer itself restated as paid before (B13), and a restatement piece itself, are rule 1's."""
    from .detect import is_surgical, PRICING_MODIFIERS      # at call time, as _still_short
    items = list(items)
    arch = archive or load_archive(conn, items, standing=standing)
    out = []
    billed_837: dict = {}
    for f, a in _line_items(items, arch):
        gm = _groups(a)
        groups, mine = gm
        answered = need = _units_billed(a, gm)
        # the bill's claim file billed more of the code and date than the payer's answers show (a second lesion the payer
        # denied as the first's duplicate on an answer of its own: guard-ML D1): every unit it billed must be paid, and a
        # payment can no longer be tied to this line because the answers bill the code once
        filed = claim_file_units(conn, a.bill, a.billed_code, a.dos, component_of(a.mods), cache=billed_837) \
            if not (f.get("paid_cents") or 0) and code_category(a.billed_code or "") not in ONCE_A_DAY else 0
        need = max(need, filed)
        if (f.get("paid_cents") or 0) > 0:
            exp = f.get("expected_cents") or 0
            paid_sibs = [x for x in a.claim.lines if x.line_key != a.line_key and x.billed_code == a.billed_code and x.dos == a.dos
                         and (x.paid or 0) > 0 and x.status in PAYMENT_STATUSES]
            if not paid_sibs or not exp:
                continue
            pieces = [x for x in paid_sibs if any(y is x for y in groups[mine])]
            if pieces:
                # the payer split this one billed line into pieces on the same claim: the pieces together against the line
                paid_sibs, want = pieces, exp
            elif f.get("signal") == part_cut.SIGNAL and is_surgical(a.billed_code):
                # two lesions under one code: each is owed at its own place of the day (the first in full, a later one its half),
                # and part_cut.settle has measured them so already. The first one's payment is not the rest of the second's half
                continue
            elif any(PRICING_MODIFIERS & (set(x.mods) ^ set(a.mods)) for x in paid_sibs):
                continue                # (a line a modifier gives a price of its own, both sides or more work, pays nothing on this one)
            else:
                want = exp / max(a.billed_units, 1) * need
            total_allowed = (a.allowed or 0) + sum(x.allowed or 0 for x in paid_sibs)
            if not _still_short(total_allowed, want, exp):
                proof = [_proof(x, "payment", True) for x in paid_sibs] + [_proof(a, "payment", True)]
                note = (f"Not short: {a.payer_name or 'the payer'} allowed {_usd(total_allowed)} for {a.billed_code} on this claim, spread over "
                        f"{len(paid_sibs) + 1} lines; the expected amount is {_usd(want)}.")
                out.append(_close(R_UNITS, f, paid_sibs[0], 0, note, "units paid across lines of the same claim", proof, recovery=False))
            continue
        if f.get("category") == "downcoding":
            # its money is the level the payer cut the service to (a line swap's denied line, its replacement paid at the
            # lower code): a payment of that lower code is the cut itself and settles nothing (merge review: $41.45 a visit)
            continue
        if f.get("category") == "underpayment" and _on_patient(a):
            # a line the payer allowed below its rate and put wholly on the patient was answered, not denied: a later answer
            # is measured by the allowed amount it brings (rule 4), never as the payment of a denied unit (the check of
            # 5 Dec, problem 1: paid again at the same allowed amount, the gap was counted as recovered)
            continue
        if a.piece() or a.restated_cents():
            continue                    # a restatement piece, or the payer's word that it paid the line before (B13): rule 1
        ans = arch.answers_of(a)
        same = [x for x in ans if x.line_key != a.line_key and _same_payer(x, a)]
        tag = {x.line_key: _attribute(a, x, gm) for x in same}
        if any(x.restated_cents() and tag[x.line_key] == "own" for x in same):
            continue                    # the payer restated this line as paid before: rule 1
        pays = [x for x in same if x.standing > 0 and x.status in PAYMENT_STATUSES]
        if not pays:
            continue
        own = [x for x in pays if tag[x.line_key] == "own"]
        other = [x for x in pays if tag[x.line_key] == "other"]
        proof = [_proof(x, "payment", True) for x in pays] + [_proof(a, _kind(a), False)]
        who = pays[0].payer_name or "the payer"
        if own and _units_paid(own) >= a.billed_units and (need <= answered or _units_paid(pays) >= need):
            later = [x for x in own if not _before(x, a)]
            if not later:
                continue                # paid before: rule 1
            p = later[0]
            amt = sum(x.standing for x in later)
            # the payer answering in another role (the claim it denied as primary, paid as secondary once the primary's
            # answer came). The owner's decision 3 (2026-11-26): what arrived after the denial is the recovery, and what
            # the payer still owes for the service in that role stays listed, with its proof
            switched = (p.status in PRIMARY_STATUSES) != (a.status in PRIMARY_STATUSES)
            if not switched and _ev(f).get("paid_short"):
                # detection measured the payer's later payments of this line against what the service brings and found them
                # short (under half, or under 80% with what they put on the patient: detect._paid_short, the self-audit's
                # test): a token on the item's own line settles nothing, the denial stays listed at the rest (DN2, AW7b)
                continue
            arrived_later = (p.paid_on or "") > (a.paid_on or "")
            others_unpaid = len(groups) > 1 and not any(tag[x.line_key] == "other" and x.standing > 0 for x in same)
            role = "as secondary" if switched and p.status in SECONDARY_STATUSES else "as primary" if switched else ""
            # what actually arrived after the denial (decision 3): the payer's answers of the service after it, its takebacks
            # (reversals) included. A payment that came with the payer's takeback of an earlier payment of the service (often
            # one the archive does not hold: the payer processed again a claim it had paid before the denial) brought only
            # the difference
            arrived, taken = amt, 0
            if switched and arrived_later:
                after = [x for x in ans if x.line_key != a.line_key and _after(x, a) and _same_payer_loose(x, p)]
                taken = -sum(x.paid or 0 for x in after if x.status == REVERSAL_STATUS and (x.paid or 0) < 0)
                if taken > 0:
                    net = sum(x.paid or 0 for x in after if x.status == REVERSAL_STATUS or (x.status in PAYMENT_STATUSES and (x.paid or 0) > 0))
                    arrived = max(0, min(amt, net))
            if switched and arrived_later:
                firsts = [x for x in ans if x.line_key != a.line_key and x.standing > 0 and x.status in PAYMENT_STATUSES and not _same_payer(x, a)]
                others = sum(x.standing for x in firsts)
                due = owed_in_second_role([{"allowed": x.allowed, "charge": x.charge, "paid": x.standing, "adj": x.adj} for x in later],
                                          others, f.get("expected_cents"), sum(x.pr_cents() for x in firsts) if firsts else None)
                if due and due["left_cents"] > 0:
                    hint = second_role_words(due, p.payer_name or "The payer", role, p.paid_on)
                    # what arrived after the denial goes with it (proof; the Results tab counts the payment: review r1-8)
                    out.append(_reclass(R_UNITS, f, "second_role_short", f"Paid in part {role}", hint, due["left_cents"], "work_now",
                                        proof, "proven", second_role=dict(due, date=p.paid_on, role=role, text=hint, arrived_cents=arrived)))
                    continue
            note = (f"Paid on this line: {p.payer_name or 'the payer'} paid it {_usd(amt)}"
                    + (f" {role}" if role == "as secondary" else "") + f" on {p.paid_on}"
                    + ("; the unit it denied was another line of the claim." if others_unpaid else "."))
            if arrived < amt:
                note += (f" It took back {_usd(taken)} it had paid for the service before, so "
                         + ("nothing new arrived after the denial." if arrived <= 0 else f"{_usd(arrived)} arrived after the denial."))
            out.append(_close(R_UNITS, f, p, amt, note, "paid on the item's own line", proof, recovery=arrived_later and arrived > 0,
                              arrived_cents=arrived if arrived < amt else None))
            continue
        if any(tag[x.line_key] == "own" and _after(x, a) and x.to_patient_only() for x in same):
            continue                    # the payer answered this very line again, onto the patient's deductible: rule 5's
        got = _units_covered(a, pays, gm)
        if got >= need:
            # every billed line paid: before the item, rule 1's; on the item's own claim, the denial is of a line paid there
            same_claim = [x for x in pays if not _before(x, a) and (x.claim_key == a.claim_key or x.claim in a.claim.halves)]
            if same_claim and not own:
                p = same_claim[0]
                note = (f"Paid on another line of the same claim: {p.payer_name or 'the payer'} paid {_units_text(_units_paid(same_claim))} of "
                        f"{a.billed_code} ({_usd(sum(x.standing for x in same_claim))}) on {p.paid_on}, every unit the claim billed.")
                out.append(_close(R_UNITS, f, p, 0, note, "units paid on another line of the claim", proof, recovery=False))
            continue
        if other and not own:
            per = _per_unit([x for x in other if x.status in PRIMARY_STATUSES] or other,
                            (f.get("expected_cents") or 0) / max(a.billed_units, 1) or None)
            size = _cap(per * a.billed_units, f) if per else f.get("shortfall_cents")
            got = max(got, min(twin_lines.paid_units(f), need - a.billed_units))     # (the lines paid, whatever modifier each carries)
            hint = (f"{got:g} of {_units_text(need)} of {a.billed_code} paid by {who}, on the claim's other line"
                    f"{'s' if max(len({x.lcn or x.line_key for x in other}), len(twin_lines.of(f).get('paid') or ())) > 1 else ''}; this line is the one denied"
                    + (f", worth about {_usd(size)}{_size_words(per, a.billed_units, size)}." if per else "."))
            out.append(_reclass(R_UNITS, f, "unit_denied", "Units: another line was paid", hint, size, "work_now", proof, "proven",
                                units_billed=need, units_paid=got))
            continue
        if 0 < got < need:
            got = max(got, min(twin_lines.paid_units(f), need - a.billed_units))
            per = _per_unit([x for x in pays if x.status in PRIMARY_STATUSES] or pays,
                            (f.get("expected_cents") or 0) / max(a.billed_units, 1) or None)
            left = min(a.billed_units, need - got)
            size = _cap(per * left, f) if per else f.get("shortfall_cents")
            hint = (f"{got:g} of {_units_text(need)} of {a.billed_code} paid by {who}; this line is "
                    f"{'the unit' if left == 1 else f'{left:g} of the units'} denied"
                    + (f", worth about {_usd(size)}{_size_words(per, left, size)}." if per else "."))
            out.append(_reclass(R_UNITS, f, "unit_denied", "Units: part paid", hint, size, "work_now", proof, "proven",
                                units_billed=need, units_paid=got))
    return out


# ------------------------------------------------------------------------------------- 4. short payments topped up later
def short_pay_topped_up(conn: sqlite3.Connection, items: Iterable[Mapping], *, archive: Archive | None = None,
                        standing: Mapping[str, int] | None = None, dropped: Iterable[str] = ()) -> list[dict]:
    """The later-payment check the short payments lack (UNDERPAID_VS_OWN_RATE, MPPR_EXCESS, CODE_CHANGED, and the downcodes
    as a net over every later payment): what the same payer paid on the item's own line after its remittance (a later
    835, any check, the code the practice billed), in the same role (primary or secondary), while the item's payment
    still stands. A payment the payer reversed and answered again is rule 5's, and a shift of the patient's share is no
    top-up: a short payment is about the rate, so a later answer counts by the allowed amount it adds.
    A line the payer allowed below its rate and put wholly on the patient (paid $0, _on_patient) is measured the same way:
    a later answer that pays, or that again puts its whole allowed amount on the patient, counts by its allowed amount. At
    the expected amount with nothing paid, the payer has reprocessed it and the rest is the patient's ('done').
    - A supplemental payment (a line for part of the charge) adds its allowed amount to the item's; a whole new answer of
      the line raises the allowed amount to its own.
    - At the expected amount, or so near it that what is missing is no short payment (_still_short): closed with the later
      payment as proof.
    - Short of it still, and the newer answer has a short payment item of its own (_newer_listed: it names the allowed amount
      it raised the service to, or the difference alone): this item closes on that answer ('answered_again'), whose item asks
      for what is missing after both and whose window is the open one (P1, the owner's decision of 22 Dec 2026: the same
      $10.00 was asked for twice). An item a person works stays, and the newer one waits under it (_persons_items).
    - Some of the way, on a line with no item of its own (a supplement, or a line that names no allowed amount): the rest is
      the size ('partly_topped_up'), and the time to dispute it runs from that newer answer (Detector.window_from).
    - Both payments standing and together above what the payer owes once (its own allowed amount, less the patient's
      share): a possible overpayment to settle, size 0 (practice-manager case C05). Payments that come to no more than the
      expected amount are never that: the later one is the rest, whatever charge its line repeats (_paid_in_parts).
    A later remittance whose claim pays less than its lines (a reprocessing that repeats the earlier payment and takes it
    off at the claim level, _restated_claims) counts only for what its claim paid: a top-up when that is above $0 and
    the new allowed amount reaches the expected one, never a second payment."""
    items = list(items)
    arch = archive or load_archive(conn, items, standing=standing)
    cancelled = arch.cancelled()
    listed = _short_items(items)
    out = []
    for f, a in _line_items(items, arch, zero_paid=None, categories=("underpayment", "downcoding")):
        short = f.get("shortfall_cents") or 0
        on_pt = not (f.get("paid_cents") or 0)
        if on_pt and not _on_patient(a):
            continue        # an unpaid line is this rule's only when the payer put all it allowed on the patient
        # a payment taken back is rule 5's; a restatement (its claim paid less than its lines) repeats a payment that stands
        # elsewhere, so its own share of the claim's money may be $0
        if short <= 0 or a.line_key in cancelled or ((a.standing or 0) <= 0 and not a.restated and not on_pt):
            continue
        gm = _groups(a)
        later = _later_own(a, arch, gm, on_pt)
        if later:
            later = [x for x in later if not _other_lesions(f, a, x)]
        if not later:
            continue
        expected = f.get("expected_cents") or 0
        allowed = a.allowed or 0
        if on_pt:
            # a line on the patient (it paid $0, so only the later payments stand): the patient owes what the payer's answer of
            # the highest allowed amount puts on them now (the patient's share of the first answer, its whole allowed amount,
            # is no longer theirs once the payer pays it: read with it, a later payment was a possible overpayment the payer
            # never made)
            full = [x for x in later if (x.charge or 0) >= (a.charge or 0) - 100]
            new_allowed = max([allowed + sum(x.allowed or 0 for x in later if x not in full)] + [x.allowed or 0 for x in full])
            total = (a.standing or 0) + sum(x.standing for x in later)
            share = max(later, key=lambda x: ((x.allowed or 0), x.standing)).pr_cents(COST_SHARE_CARCS)
        else:
            new_allowed, total, share = _in_all([a] + later, expected)
        owed = _owed_once(new_allowed, expected, share)
        over = total - owed if owed else 0
        proof = [_proof(a, "payment", False)] + [_proof(x, "payment", True) for x in later]
        first = later[0]
        who = first.payer_name or "the payer"
        more = sum(x.standing for x in later)       # (the recovery: what still stands; the words say what was paid)
        gave, took = sum(_was_paid(x) for x in later), _taken_since_words([a] + later)
        short_yet = bool(expected) and _still_short(new_allowed, expected, floor=0 if on_pt else None)
        newer = _newer_listed(f, a, later, listed, dropped) if over > 100 or short_yet else []
        if newer and _persons_items(conn, {f.get("finding_id"): newer[-1].paid_on}) and not worked_ids(conn, [listed[newer[-1].line_key]]):
            newer = []                  # a person works this one: it stays, and the newer answer's item waits under it
        if newer:
            x = newer[-1]
            hint = (f"{who} answered this service again on {x.paid_on} and has now allowed {_usd(new_allowed)} in all"
                    + (f". What is still missing of the expected {_usd(expected)} ({_usd(expected - new_allowed)}) is listed once, on the item "
                       "of that newer answer." if over <= 100 else
                       ", and both payments stand: a possible overpayment, listed once, on the item of that newer answer."))
            out.append(_reclass(R_TOPPED_UP, f, "answered_again", "Answered again by the payer", hint, 0, "done",
                                proof[:1] + [_proof(y, "payment", y is x) for y in later], new_item=listed[x.line_key]))
        elif over > 100:
            after = f"(after the {_usd(_taken_since([a] + later))} it took back since) " if took else ""
            hint = (f"{who} paid this line again on {first.paid_on} ({_usd(gave)}) and both payments stand: it has now paid {_usd(total)} "
                    f"{after}for a service it owes {_usd(owed)} once, a possible overpayment of {_usd(over)}. Settle it with the payer (which plan "
                    "is primary, then a refund or an offset); do not ask for more.")
            out.append(_reclass(R_TOPPED_UP, f, "overpaid", "Paid more than the payer owes", hint, 0, "work_now", proof,
                                possible_overpayment_cents=over))
        elif expected and not short_yet and on_pt and not more:
            hint = (f"{who} answered it again on {first.paid_on} and now allows {_usd(new_allowed)}, the expected "
                    f"amount, all of it on the patient's {_share_words(max(later, key=lambda x: x.allowed or 0))}. The rest is the patient's to pay once EMA "
                    "posts that answer; nothing more to ask of the payer.")
            out.append(_reclass(R_TOPPED_UP, f, "reprocessed_on_patient", "Reprocessed at the rate, on the patient", hint, 0,
                                "done", proof))
        elif expected and not short_yet:
            note = (f"Topped up: {who} paid {_usd(gave)} more on {first.paid_on} and now allows {_usd(new_allowed)}, "
                    f"the expected amount; the short payment is paid in full.") if not on_pt else (
                    f"Reprocessed: {who} paid {_usd(gave)} on {first.paid_on} and now allows {_usd(new_allowed)}, the expected "
                    "amount; any rest is the patient's share.")
            out.append(_close(R_TOPPED_UP, f, first, more, note + took, "the same payer paid more later", proof, recovery=True))
        elif new_allowed > allowed + 100:
            left = max(expected - new_allowed, 0) if expected else short
            hint = f"{who} paid {_usd(gave)} more on {first.paid_on} (now {_usd(new_allowed)} allowed); {_usd(left)} is still short.{took}"
            out.append(_reclass(R_TOPPED_UP, f, "partly_topped_up", "Partly topped up", hint, left, "work_now", proof,
                                window_from=later[-1].paid_on))
    return out


# ------------------------------------------------------------------------------------------------ 5. same-day answers
def same_day_answers(conn: sqlite3.Connection, items: Iterable[Mapping], *, archive: Archive | None = None,
                     standing: Mapping[str, int] | None = None, let_go: Mapping[str, str] | None = None) -> list[dict]:
    """Two answers for one line, and the line's later fate on the payer's own records.
    a) The payer reversed the item's own answer (a claim status 22 that restates it negated) and answered again, on that
       remittance or later. The item's answer no longer stands; the new answer for the item's own line decides:
       - it pays every unit billed (a payment that still stands): closed with that payment as proof;
       - it pays some units: the item is the units left, at the payer's rate per unit;
       - it has its own open item: this one folds into it (the payer's newest answer is the one to work);
       - it is a payment the line rules read in this run and found nothing short on (`let_go`: the items they made none of, with why):
         a short payment of the answer it replaced is over ('done');
       - it puts the amount on the patient (a cost share and no denial reason): nothing to appeal ('done', C11, C12);
       - it pays nothing and only restates what a prior payer paid (OA-23): nothing is owed by this payer ('done');
       - it denies again with no item of its own: reclassified with the new reasons;
       - the payer's newest answer of the claim id (whatever its frequency code) bills fewer units of the code and a total
         charge lower by at least the line's charge: the practice sent the claim again without the line ('done',
         dropped_on_correction); it bills another code on the date instead: billed again under that code ('done', recoded);
       - the new answer covers other lines but not this one: on the practice's corrected claim, the line was dropped
         ('done'); otherwise the payer dropped it (the units left);
       - there is no new answer on file: the payer is reprocessing ('waiting'); a short payment taken back is then the
         whole line unpaid, sized at its expected amount.
    b) The same payer paid the line the same day on another remittance (another trace): closed when it pays every unit.
    c) The payer split the item's submission across two claims on one remittance (MA15) and answered the line on both:
       the halves are measured together (C27); at the expected amount together, closed with the other half as proof.
    d) A whole-claim denial whose codes the same remittance answered on another claim of the bill (C12's duplicate copy):
       paid on every code, closed; otherwise processed to the patient, 'done'.
    e) A denial of a line the same remittance answered on another claim (a duplicate copy denied beside the processed
       one): paid there, closed; put on the patient there, 'done'.
    f) A line the practice's later corrected claim (frequency 7, or the claim id after the payer processed the
       practice's adjustment request, CO-129/N770) no longer bills: dropped by the practice ('done').
    g) The payer answered the denied line itself again later, with no reversal, allowing it and putting the allowed amount
       on the patient's deductible, coinsurance or copay with no denial reason: settled ('done', moved_to_patient).
    h) The practice voided the item's claim afterwards: the payer answered the void (frequency 8) of the item's own claim
       id, and nothing was answered on the bill since (_voided_after). The claim is withdrawn: nothing is left to work
       ('done', voided; trace finding T-N5, whose answers to the void itself make no item). Not where EMA still charges the
       service and nothing took the claim's place (remitwatch.cancelled): detection marks that one (_voided_denials)."""
    items = list(items)
    arch = archive or load_archive(conn, items, standing=standing)
    cancelled = arch.cancelled()
    open_by_line: dict[str, list[Mapping]] = defaultdict(list)
    for f in items:
        if _is_open(f) and f.get("line_key"):
            open_by_line[f["line_key"]].append(f)
    out = []
    for f, a in _line_items(items, arch):
        void = _voided_after(a, arch)
        if void is not None and not cancelled_claims.unreplaced(conn, {a.line_key: (a.bill, a.billed_code, a.dos, component_of(a.mods), void.paid_on)}):
            who = void.payer_name or a.payer_name or "The payer"
            proof = [_void_proof(void), _proof(a, _kind(a), False)]
            hint = (f"The practice voided this claim: {who} answered its void of the claim (frequency 8) on {void.paid_on}, and nothing "
                    "was billed or answered for it since. Nothing is left to work unless the claim was voided by mistake.")
            out.append(_reclass(R_SAME_DAY, f, "voided", "Voided by the practice", hint, 0, "done", proof))
            continue
        ans = arch.answers_of(a)
        gm = _groups(a)
        need = _units_billed(a, gm)
        r = cancelled.get(a.line_key)
        if r is not None:
            act = _replaced(f, a, r, ans, cancelled, open_by_line, gm, need, arch, let_go or {})
            if act is not None:
                out.append(act)
            continue
        mine = (f.get("paid_cents") or 0) > 0
        role = PRIMARY_STATUSES if a.status in PRIMARY_STATUSES else SECONDARY_STATUSES
        # c) the submission split across two claims of one remittance (MA15), the line answered on both
        split = "MA15" in (a.claim.rem or []) or any("MA15" in (c.rem or []) for c in a.claim.halves)
        halves = [x for x in ans if split and x.claim in a.claim.halves and x.status in role and x.line_key not in cancelled
                  and _attribute(a, x, gm) == "own"]
        if halves:
            exp = f.get("expected_cents") or 0
            together = (a.allowed or 0) + sum(x.allowed or 0 for x in halves)
            proof = [_proof(a, _kind(a), True)] + [_proof(x, _kind(x), True) for x in halves]
            paid_halves = [x for x in halves if x.standing > 0]
            if not mine and paid_halves and not exp and _units_paid(paid_halves) >= a.billed_units:
                note = (f"{a.payer_name or 'The payer'} split this claim across {len(a.claim.halves) + 1} claims on the same remittance (MA15) "
                        f"and paid this line on the other one ({_usd(sum(x.standing for x in paid_halves))}).")
                out.append(_close(R_SAME_DAY, f, paid_halves[0], 0, note, "a line the payer split across two claims", proof, recovery=False))
                continue
            if exp and paid_halves and not _still_short(together, exp):
                note = (f"{a.payer_name or 'The payer'} split this line across {len(halves) + 1} claims on the same remittance (MA15): "
                        f"together it allowed {_usd(together)}, the expected amount, and paid "
                        f"{_usd(sum(x.standing for x in paid_halves) + (a.standing or 0))}.")
                out.append(_close(R_SAME_DAY, f, paid_halves[0], 0, note, "a line the payer split across two claims", proof, recovery=False))
                continue
            if exp and together > (a.allowed or 0) and exp - together >= 100:
                hint = (f"{a.payer_name or 'The payer'} split this line across {len(halves) + 1} claims on the same remittance (MA15): "
                        f"together it allowed {_usd(together)}; {_usd(exp - together)} is short of the expected {_usd(exp)}.")
                out.append(_reclass(R_SAME_DAY, f, "split_claim", "Split across two claims", hint, exp - together, "work_now", proof))
                continue
        if not mine and a.denial_reasons():
            # e) the same remittance answered this line on another claim: the denial is of a duplicate copy
            twins = [x for x in ans if x.trace == a.trace and x.claim_key != a.claim_key and _same_payer(x, a) and x.status in role
                     and x.line_key not in cancelled and _attribute(a, x, gm) == "own" and (x.standing > 0 or x.to_patient_only())]
            if twins:
                proof = [_proof(x, _kind(x), True) for x in twins] + [_proof(a, _kind(a), False)]
                paid = [x for x in twins if x.standing > 0]
                if paid and _units_paid(paid) >= a.billed_units:
                    note = (f"The same remittance paid this line on another claim ({_usd(sum(x.standing for x in paid))}): "
                            "this denial is of a duplicate copy.")
                    out.append(_close(R_SAME_DAY, f, paid[0], sum(x.standing for x in paid), note, "answered on another claim the same day",
                                      proof, recovery=False))
                    continue
                if not paid:
                    pr = sum(x.pr_cents(COST_SHARE_CARCS) for x in twins)
                    hint = (f"The same remittance answered this line on another claim and put {_usd(pr)} on the patient (deductible, "
                            "coinsurance or copay): this denial is of a duplicate copy, and nothing is owed by the payer.")
                    out.append(_reclass(R_SAME_DAY, f, "answered_same_day", "Answered on another claim the same day", hint, 0, "done", proof,
                                        patient_share_cents=pr))
                    continue
        # b) paid the same day on another remittance
        sameday = [x for x in ans if x.line_key != a.line_key and x.standing > 0 and _same_payer(x, a) and x.status in PAYMENT_STATUSES
                   and (x.paid_on or "") == (a.paid_on or "") and x.trace != a.trace and _attribute(a, x, gm) != "other"]
        if sameday and not mine:
            if _units_paid(sameday) >= a.billed_units:
                p = sameday[0]
                proof = [_proof(x, "payment", True) for x in sameday] + [_proof(a, _kind(a), False)]
                note = (f"Paid the same day on another remittance: {p.payer_name or 'the payer'} paid {_usd(sum(x.standing for x in sameday))} "
                        f"on {p.paid_on}.")
                out.append(_close(R_SAME_DAY, f, p, sum(x.standing for x in sameday), note, "paid the same day on another remittance",
                                  proof, recovery=False))
                continue
        # g) the payer answered this very line again later, onto the patient (no reversal): the denial is settled (a downcode
        #    or a short payment is about the rate, which a deductible does not settle)
        if not mine and f.get("category") not in RATE_CATEGORIES:
            again = [x for x in ans if x.line_key != a.line_key and _same_payer(x, a) and x.status != REVERSAL_STATUS and _after(x, a)
                     and x.line_key not in cancelled and not _void(x) and not _copy_denial(x) and _attribute(a, x, gm) == "own"]
            last = max(again, key=lambda x: (x.paid_on or "", x.trace or "", x.line_key)) if again else None
            if last is not None and last.to_patient_only() and not any(x.standing > 0 for x in again):
                pr = last.pr_cents(COST_SHARE_CARCS)
                proof = [_proof(last, "to_patient", True)] + [_proof(a, _kind(a), False)]
                hint = (f"{last.payer_name or 'The payer'} answered this line again on {last.paid_on}, allowed it and put {_usd(pr)} on the "
                        "patient (the plan's deductible, coinsurance or copay): the denial is settled and there is nothing to appeal; the "
                        "patient's share is collected as usual.")
                out.append(_reclass(R_SAME_DAY, f, "moved_to_patient", "Moved to the patient by the payer", hint, 0, "done", proof,
                                    patient_share_cents=pr))
                continue
        # f) the practice's later corrected claim no longer bills this line
        if not mine:
            drop = _dropped_on_correction(a, ans, gm, arch)
            if drop:
                proof = [_proof(x, _kind(x), True) for x in drop] + [_proof(a, _kind(a), False)]
                paid = [x for x in drop if x.standing > 0]
                hint = (f"The practice's corrected claim, answered on {drop[0].paid_on}, no longer bills this line"
                        + (f" ({drop[0].payer_name or 'the payer'} paid its other line {_usd(sum(x.standing for x in paid))})" if paid else "")
                        + ": the line was dropped, and nothing is left to work unless it was dropped by mistake.")
                out.append(_reclass(R_SAME_DAY, f, "dropped_on_correction", "Dropped on the corrected claim", hint, 0, "done", proof))
    out += _claim_level_same_day(items, arch)
    return out


def _is_void(cl: Claim | None) -> bool:
    """The practice's void of a claim (frequency code 8)."""
    return cl is not None and str(cl.freq or "").strip() == "8"


def _voided_after(a: Ans, arch: Archive) -> Claim | None:
    """The payer's answer to the practice's void (frequency 8) of the item's own claim id, after the item's answer (a later
    remittance, or the same day on another), when nothing on the bill was answered after it (no answer of any claim id
    that is not a void or a reversal): the practice withdrew the claim. The newest such void, else None. A void the
    practice sent before billing the service again is no withdrawal of it: the new claim's answer is."""
    if not a.pcn or a.claim is None or _is_void(a.claim):
        return None
    voids = [cl for cl in arch.by_bill.get(a.bill, []) if cl.pcn == a.pcn and _is_void(cl) and cl.claim_key != a.claim_key
             and ((cl.paid_on or "") > (a.paid_on or "") or ((cl.paid_on or "") == (a.paid_on or "") and cl.trace != a.trace))
             and _same_payer_loose(cl, a.claim)]
    if not voids:
        return None
    v = max(voids, key=lambda cl: (cl.paid_on or "", cl.trace or ""))
    if any(not _is_void(cl) and cl.status != REVERSAL_STATUS and (cl.paid_on or "") > (v.paid_on or "") for cl in arch.by_bill.get(a.bill, [])):
        return None
    return v


def _void_proof(cl: Claim) -> dict:
    """The payer's answer to the practice's void, as a proof row (a claim, not a line)."""
    return {"date": cl.paid_on or None, "source": "835", "kind": "void", "payer": cl.payer_name, "amount_cents": cl.paid or 0,
            "codes": [], "text": f"{cl.payer_name or 'The payer'} answered the practice's void of the claim (frequency 8) on {cl.paid_on}",
            "decisive": True, "line_key": None, "claim_key": cl.claim_key, "trace": cl.trace, "claim_status": cl.status,
            "code": None, "units": None, "allowed_cents": None}


def _corrective(cl: Claim | None, arch: Archive) -> bool:
    """The practice's corrected claim: a replacement or a void (frequency 7 or 8), or the payer's answer of a claim id
    whose earlier answer says the practice's adjustment request was processed (CO-129 with N770; that payer leaves the
    frequency code blank)."""
    if cl is None:
        return False
    if _freq_family(cl.freq) == "7":
        return True
    return any(q is not cl and (q.paid_on or "") <= (cl.paid_on or "") and _same_payer(q, cl)
               for q in arch.adj_requests.get(cl.pcn or "", ()))


def _newest_reanswer(a: Ans, r: Ans, arch: Archive) -> list[Claim]:
    """The payer's newest answer of the item's claim id since the reversal r (on r's remittance or later), whatever its
    frequency code: that remittance's claims of the claim id together. [] when there is none. The payer's note that an
    adjustment request was processed (CO-129/N770) is no answer of the claim; neither is a void."""
    acks = {id(q) for q in arch.adj_requests.get(a.pcn or "", ())}
    cands = [cl for cl in arch.by_bill.get(a.bill, []) if cl.pcn == a.pcn and cl.status != REVERSAL_STATUS and cl.claim_key != a.claim_key
             and id(cl) not in acks and (cl.paid_on or "") >= (r.paid_on or "") and (_same_payer(cl, a) or _same_payer_loose(cl, r))
             and any(not _void(x) and x.second_plan == a.second_plan for x in cl.lines)]
    if not cands:
        return []
    top = max(cands, key=lambda cl: (cl.paid_on or "", cl.trace or ""))
    return [cl for cl in cands if cl.trace == top.trace and (cl.paid_on or "") == (top.paid_on or "")]


def _reanswered_as(a: Ans, r: Ans, arch: Archive) -> list[Ans]:
    """The item's own line in the payer's newest answer of the claim id since the reversal, answered under another code
    with the billed code not echoed (no SVC06): the same line control number and the same charge (within $1). A payer
    that re-adjudicates a new-patient visit as established (B16), or a level it downcoded, answers the line that way; the
    practice's own recode bills a new charge. [] when there is none."""
    if not a.lcn:
        return []
    return [x for cl in _newest_reanswer(a, r, arch) for x in cl.lines
            if x.lcn == a.lcn and x.dos == a.dos and x.billed_code != a.billed_code and not _void(x)
            and abs((x.charge or 0) - (a.charge or 0)) <= 100]


def _kept_lcns(a: Ans, arch: Archive) -> set[str]:
    """The line control numbers the practice's newest corrected claim of the item's claim id bills for the item's code on its
    date (a frequency 7 or 8 claim, or the payer's CO-129/N770 note of the adjustment request, which lists the lines the
    request kept), answered after the item. Empty when no such claim lists numbered lines for the code."""
    acks = {id(q) for q in arch.adj_requests.get(a.pcn or "", ())}
    cands = [cl for cl in arch.by_bill.get(a.bill, []) if cl.pcn == a.pcn and cl.status != REVERSAL_STATUS
             and (cl.paid_on or "") > (a.paid_on or "") and (_freq_family(cl.freq) == "7" or id(cl) in acks)
             and any(x.billed_code == a.billed_code and x.dos == a.dos and x.lcn for x in cl.lines)]
    if not cands:
        return set()
    top = max(cands, key=lambda cl: (cl.paid_on or "", cl.trace or ""))
    return {x.lcn for x in top.lines if x.billed_code == a.billed_code and x.dos == a.dos and x.lcn}


def _corrected_units(a: Ans, arch: Archive) -> float | None:
    """The units the practice's newest corrected claim of the item's claim id bills for the item's code on its date (a
    frequency 7 or 8 claim, or the payer's CO-129/N770 note of the adjustment request, which lists what the request
    bills), answered after the item. None when there is no such claim."""
    acks = {id(q) for q in arch.adj_requests.get(a.pcn or "", ())}
    cands = [cl for cl in arch.by_bill.get(a.bill, []) if cl.pcn == a.pcn and cl.status != REVERSAL_STATUS
             and (cl.paid_on or "") > (a.paid_on or "") and (_freq_family(cl.freq) == "7" or id(cl) in acks)
             and any(x.billed_code == a.billed_code and x.dos == a.dos for x in cl.lines)]
    if not cands:
        return None
    top = max(cands, key=lambda cl: (cl.paid_on or "", cl.trace or ""))
    return sum(x.billed_units for x in top.lines if x.billed_code == a.billed_code and x.dos == a.dos)


def _line_fate(a: Ans, r: Ans, arch: Archive) -> tuple[str, list[Ans], int] | None:
    """What the payer's newest answer of the item's claim id since the reversal says of the item's line when it no longer
    bills it: ('dropped', rows, charge drop) when it bills fewer units of the item's code and a total charge lower by at
    least the line's charge (the practice sent the claim again without the line); ('recoded', rows, charge drop) when it
    bills, on the item's date, a code the item's submission did not (the line was billed again under that code). None when
    the newest answer still bills the line, when there is none, or when it cannot be told (a claim the payer split, MA15)."""
    new = _newest_reanswer(a, r, arch)
    old = [a.claim] + list(a.claim.halves)
    if not new or any("MA15" in (cl.rem or []) for cl in new + old):
        return None

    def units_of(claims: Sequence[Claim]) -> float:
        rows = [x for cl in claims for x in cl.lines if x.billed_code == a.billed_code and x.dos == a.dos and (x.charge or 0) > 0]
        return sum(max(x.billed_units for x in v) for v in _billed_groups(rows).values()) if rows else 0
    if units_of(new) >= units_of(old):
        return None
    drop = sum(cl.charge or 0 for cl in old) - sum(cl.charge or 0 for cl in new)
    old_codes = {x.billed_code for cl in old for x in cl.lines if x.dos == a.dos}
    added = [x for cl in new for x in cl.lines if x.dos == a.dos and x.billed_code not in old_codes and (x.charge or 0) > 0]
    if added:
        return "recoded", added, drop
    if drop >= (a.charge or 0) - 100:
        return "dropped", [x for cl in new for x in cl.lines if not _void(x)], drop
    return None


def _dropped_on_correction(a: Ans, ans: Sequence[Ans], gm: tuple, arch: Archive) -> list[Ans]:
    """The same payer's answers to a later corrected claim (_corrective: frequency 7, or after the payer processed the
    practice's adjustment request) that bills the item's code on its date with no line of its own: the practice dropped
    the line. [] when there is none, or when the corrected claim keeps the line."""
    if _corrective(a.claim, arch) and a.claim.status != REVERSAL_STATUS:
        later_fix = [x for x in ans if _corrective(x.claim, arch) and x.status != REVERSAL_STATUS and _same_payer(x, a)
                     and x.claim_key != a.claim_key and (x.paid_on or "") > (a.paid_on or "")]
    else:
        later_fix = [x for x in ans if _corrective(x.claim, arch) and x.status != REVERSAL_STATUS and _same_payer(x, a)
                     and not _before(x, a) and x.claim_key != a.claim_key]
    if not later_fix:
        return []
    by_claim: dict[str, list[Ans]] = defaultdict(list)
    for x in later_fix:
        by_claim[x.claim_key].append(x)
    newest = max(by_claim.values(), key=lambda v: (v[0].paid_on or "", v[0].trace or ""))
    if any(_attribute(a, x, gm) != "other" for x in newest):
        return []
    return newest


# Why the line rules made no item of a payment below the payer's usual rate, where the reason says that it was paid as it should be. Every other
# reason (no price to compare it with, or another item that holds the money) says nothing of the payment, and an item it could close stays.
FOUND_RIGHT = frozenset({
    "mppr_paid_its_share", "mppr_other_claim", "mppr_day_nets_out", "mppr_day_total_paid", "mppr_own_product_rate", "mppr_at_facility_rate",
    "short_beside_refused_first", "part_cut_at_usual",                                                          # its place among the day's procedures
    "np_level_medicare_85", "paid_np_rate_by_837",                                                              # the clinician's own price
    "paid_its_settings_rate", "short_at_facility_price",                                                        # the place's
    "paid_product_own_amount", "physician_at_np_price_own_product", "on_patient_plan_amount", "small_short_plan_price", "short_at_plan_price",
    "short_at_class_price", "short_at_new_price"})                                                              # the plan's


def _found_right(x: Ans, let_go: Mapping[str, str]) -> bool:
    """Whether the line rules read the payer's answer `x` in this run and found it paid as it should be (FOUND_RIGHT)."""
    from .detect import _fid            # at call time: detect.py is loaded (it calls this)
    return any(let_go.get(_fid(sig, x.line_key)) in FOUND_RIGHT for sig in ("UNDERPAID_VS_OWN_RATE", "MPPR_EXCESS"))


def _replaced(f: Mapping, a: Ans, r: Ans, ans: list[Ans], cancelled: dict, open_by_line: dict, gm: tuple,
              need: float, arch: Archive, let_go: Mapping[str, str]) -> dict | None:
    """5a: the payer reversed the item's answer; what its new answer for the item's own line says (its answers on the
    reversal's remittance and any it sent later). None when a zero-paid item's line was paid before and that payment
    still stands (rule 1's case: the reversal of a denied copy changes nothing). When the payer's newest answer of the
    claim id no longer bills the line (_line_fate, whatever its frequency code), the practice dropped it or billed it
    again under another code: 'done'."""
    who = r.payer_name or "The payer"

    def live(x: Ans) -> bool:
        # the payer that reversed may answer under its new name (it reversed under the id it shares with the answer); a
        # line with no charge, no payment and no adjustment is the payer voiding the claim it replaced, not an answer
        return (x.status != REVERSAL_STATUS and x.line_key != a.line_key and x.line_key not in cancelled
                and (_same_payer(x, a) or _same_payer_loose(x, r)) and x.second_plan == a.second_plan and not _void(x))
    def paying(x: Ans) -> bool:
        # a payment of the payer's that still stands, whichever reversal the ledger netted (its standing is the money)
        return (x.line_key != a.line_key and x.status in PAYMENT_STATUSES and x.standing > 0
                and (_same_payer(x, a) or _same_payer_loose(x, r)) and x.second_plan == a.second_plan)
    tag = {x.line_key: _attribute(a, x, gm) for x in ans if x.line_key != a.line_key and x.status != REVERSAL_STATUS}
    if not (f.get("paid_cents") or 0):
        before = [x for x in ans if paying(x) and _same_payer(x, a) and _before(x, a) and tag[x.line_key] != "other"]
        before_own = [x for x in before if tag[x.line_key] == "own"]
        if before and ((before_own and _units_paid(before_own) >= a.billed_units) or _units_covered(a, before, gm) >= need):
            return None                 # the payer's earlier payment of the line still stands: rule 1's (paid before)
    # the payer's answers since the reversal: on its remittance, and any it sent later (a re-answer a week on), but not a
    # later denial of a copy (a duplicate submission denied as such is about the copy, not the service: C11, C12, C57)
    newer = [x for x in ans if live(x) and (x.trace == r.trace or ((x.paid_on or "") > (r.paid_on or "") and not _copy_denial(x)))]
    if not newer:
        newer = [x for x in ans if (x.paid_on or "") >= (r.paid_on or "") and live(x)]
    mine = [x for x in newer if tag[x.line_key] == "own"] or [x for x in newer if tag[x.line_key] == ""]
    others = [x for x in newer if tag[x.line_key] == "other"]
    proof = [_proof(a, _kind(a), False), _proof(r, "reversal", True, f"{who} reversed this answer on {r.paid_on}")]
    if not mine:
        # the payer answered the item's own line again under another code (same line number and charge): its answer
        same_line = [x for x in _reanswered_as(a, r, arch) if x.line_key not in cancelled]
        if same_line:
            ans = list(ans) + same_line
            for x in same_line:
                tag[x.line_key] = "own"
            mine = same_line
    if not mine:
        fate = _line_fate(a, r, arch)
        if fate is not None:
            what, rows, drop = fate
            proof += [_proof(x, _kind(x), True) for x in rows[:6]]
            if what == "recoded":
                codes = ", ".join(sorted({x.billed_code or "" for x in rows}))
                paid = [x for x in rows if x.standing > 0]
                hint = (f"{who} reversed this answer on {r.paid_on} and answered the claim again: it no longer bills {a.billed_code} on this date "
                        f"but {codes}" + (f" (paid {_usd(sum(x.standing for x in paid))})" if paid else "") + ". The line was billed again "
                        "under the new code: that code's answer is the one to work, if it is listed; nothing is left on this one.")
                return _reclass(R_SAME_DAY, f, "recoded", "Billed again under another code", hint, 0, "done", proof)
            hint = (f"{who} reversed this answer on {r.paid_on} and answered the claim again without this line (the claim it answered bills "
                    f"{_usd(drop)} less): the practice dropped the line, and nothing is left to work unless it was dropped by mistake.")
            return _reclass(R_SAME_DAY, f, "dropped_on_correction", "Dropped on the corrected claim", hint, 0, "done", proof)
    proof += [_proof(x, _kind(x), True) for x in mine or others]
    # the payer's processed re-answer decides; a denied copy on the same remittance (a duplicate submission, or CO-129 "the
    # adjustment request was processed" on a corrected claim) is about the copy, not the service (C12, C57)
    mine = [x for x in mine if x.status in PAYMENT_STATUSES] or mine
    pays = [x for x in ans if paying(x) and not _before(x, a)]
    own_pays = [x for x in pays if tag[x.line_key] == "own"]
    other_pays = [x for x in pays if tag[x.line_key] == "other"]
    unknown_pays = [x for x in pays if tag[x.line_key] == ""]
    carriers = [g for x in mine for g in open_by_line.get(x.line_key, []) if g.get("finding_id") != f.get("finding_id")]
    exp = f.get("expected_cents") or 0
    if (f.get("paid_cents") or 0) > 0 or f.get("category") in RATE_CATEGORIES:
        # a short payment (or a downcode the deductible absorbed) the payer reversed: its new answer decides, measured by
        # the allowed amount against the expected one, not as "paid"
        if not mine:
            if (f.get("paid_cents") or 0) > 0:
                # the payment was taken back and nothing replaced it: the whole line is unpaid now, from the latest takeback's
                # remittance (a payment the payer made in its place and took back too counts: the newest takeback dates it)
                later = [cancelled[x.line_key] for x in ans if x.line_key in cancelled and x.line_key != a.line_key and (x.paid or 0) > 0
                         and tag.get(x.line_key) != "other" and (_same_payer(x, a) or _same_payer_loose(x, r)) and x.second_plan == a.second_plan
                         and not _before(x, a)]
                last = max([r] + later, key=lambda y: (y.paid_on or "", y.trace or "", y.line_key))
                if last is not r:
                    proof.append(_proof(last, "reversal", True, f"{who} took back the payment it made in its place on {last.paid_on}"))
                whole = exp or ((f.get("shortfall_cents") or 0) + (f.get("paid_cents") or 0))
                hint = (f"{who} took this payment back on {r.paid_on} ({_usd(-(r.paid or 0))})"
                        + (f", paid the line again and took that back too on {last.paid_on} ({_usd(-(last.paid or 0))})" if last is not r else "")
                        + f"; no new answer for this line is on file: the whole line is unpaid now ({_usd(whole)}). The payer may be "
                        "reprocessing it; if no new answer comes, dispute the takeback.")
                return _reclass(R_SAME_DAY, f, "reversed_no_answer", "Payment taken back, no new answer yet", hint, whole, "waiting", proof,
                                taken_back_cents=-(r.paid or 0) - (0 if last is r else (last.paid or 0)))
            hint = f"{who} reversed this answer on {r.paid_on} and no new answer for this line is on file: the payer is reprocessing it."
            return _reclass(R_SAME_DAY, f, "reversed_no_answer", "Reversed by the payer, no new answer yet", hint, f.get("shortfall_cents"),
                            "waiting", proof)
        best = max(mine, key=lambda x: ((x.allowed or 0), x.standing))
        if best.standing > 0 and exp and not _still_short(best.allowed or 0, exp):
            note = f"{who} reversed this payment on {r.paid_on} and paid the service again at {_usd(best.allowed)} allowed, the expected amount."
            return _close(R_SAME_DAY, f, best, max(best.standing - (f.get("paid_cents") or 0), 0), note,
                          "the payer reversed its answer and paid the expected amount", proof, recovery=True)
        if exp and best.to_patient_only() and not _still_short(best.allowed or 0, exp, floor=0):
            hint = (f"{who} reversed this answer on {r.paid_on} and allowed the service again at {_usd(best.allowed)}, the expected amount, "
                    f"all on the patient's deductible, coinsurance or copay: nothing is short; the patient's share is collected as usual.")
            return _reclass(R_SAME_DAY, f, "moved_to_patient", "Allowed in full, on the patient", hint, 0, "done", proof,
                            patient_share_cents=best.pr_cents(COST_SHARE_CARCS))
        if carriers:
            same_sig = [g for g in carriers if g.get("signal") == f.get("signal")]
            return _act("fold_into", R_SAME_DAY, f, "proven", proof, into=(same_sig or carriers)[0]["finding_id"],
                        note=f"{who} reversed this payment on {r.paid_on} and paid again; the new payment is listed on its own.")
        if best.billed_code == a.billed_code and _found_right(best, let_go):
            # (30 Dec 2026: a surgery paid at half beside a dearer one that this answer refused; the next one paid that one in full, so the
            # half was right, and the item still asked for the other half)
            hint = (f"{who} reversed this payment on {r.paid_on} and answered the claim again ({_says(best)}). That is its usual amount for the "
                    "service as it answered the whole day then, so nothing is short.")
            return _reclass(R_SAME_DAY, f, "replaced", "Replaced by a new answer", hint, 0, "done", proof)
        left = (exp - (best.allowed or 0)) if exp else f.get("shortfall_cents")
        hint = (f"{who} reversed this payment on {r.paid_on} and answered again ({_says(best)})"
                + (f": {_usd(left)} is still short of the expected {_usd(exp)}." if exp else "."))
        return _reclass(R_SAME_DAY, f, "replaced", "Replaced by a new answer", hint, left, "work_now", proof)
    covering = own_pays if own_pays and _units_paid(own_pays) >= a.billed_units else \
        unknown_pays if not own_pays and not other_pays and unknown_pays and _units_paid(unknown_pays) >= need else []
    if covering:
        p = covering[0]
        amt = sum(x.standing for x in covering)
        as_code = f" as {p.code}" if p.code and p.code != a.billed_code else ""
        note = f"{who} reversed this answer on {r.paid_on} and paid this line{as_code} {_usd(amt)} on {p.paid_on}."
        return _close(R_SAME_DAY, f, p, amt, note, "the payer reversed its answer and paid", proof, recovery=True)
    if not mine and others:
        if _corrective(r.claim, arch) or any(_corrective(x.claim, arch) for x in others):
            paid = [x for x in others if x.standing > 0]
            hint = (f"{who} reversed this answer on {r.paid_on} for the practice's corrected claim, which no longer bills this line"
                    + (f" (it paid the other line {_usd(sum(x.standing for x in paid))})" if paid else "")
                    + ": the line was dropped, and nothing is left to work unless it was dropped by mistake.")
            return _reclass(R_SAME_DAY, f, "dropped_on_correction", "Dropped on the corrected claim", hint, 0, "done", proof)
        if other_pays:
            per = _per_unit([x for x in other_pays if x.status in PRIMARY_STATUSES] or other_pays,
                            exp / max(a.billed_units, 1) or None)
            size = _cap(per * a.billed_units, f) if per else f.get("shortfall_cents")
            n_other = len({x.lcn or x.line_key for x in other_pays})
            hint = (f"{who} reversed this answer on {r.paid_on} and answered the claim again: it paid "
                    + (f"the other line of {a.billed_code}" if n_other == 1 else
                       f"{n_other} other lines of {a.billed_code} ({_units_text(_units_paid(other_pays))} of {need:g})")
                    + ", not this one" + (f", worth about {_usd(size)} at its own rate per unit." if per else "."))
            return _reclass(R_SAME_DAY, f, "units_on_reanswer", "Reversed, the other line paid", hint, size, "work_now", proof)
    if not mine:
        hint = (f"{who} reversed this answer on {r.paid_on} and no new answer for this line is on file: the payer is reprocessing it. "
                "Check the claim's status with the payer before working it.")
        return _reclass(R_SAME_DAY, f, "reversed_no_answer", "Reversed by the payer, no new answer yet", hint, f.get("shortfall_cents"),
                        "waiting", proof)
    own_new = [x for x in mine if x.standing > 0 and tag[x.line_key] == "own"]
    loose_new = [x for x in mine if x.standing > 0 and tag[x.line_key] == ""]
    if own_new or loose_new:
        paid = own_new or loose_new
        got = _units_paid(paid)
        per = _per_unit([x for x in paid if x.status in PRIMARY_STATUSES] or paid, exp / max(a.billed_units, 1) or None)
        corrected = _corrective(r.claim, arch) or any(_corrective(x.claim, arch) for x in paid)
        billed_now = _corrected_units(a, arch) if corrected else None
        # the practice's corrected claim billed fewer units of the code than this line did: the units it left out are not owed
        fewer = billed_now is not None and billed_now < a.billed_units
        if own_new and fewer and got >= billed_now:
            hint = (f"{who} reversed this answer on {r.paid_on} for the practice's corrected claim, which bills {_units_text(billed_now)} of "
                    f"{a.billed_code} where this line billed {a.billed_units:g}, and paid them ({_usd(sum(x.standing for x in paid))}): the units "
                    "left out were dropped, and nothing is left to work unless one was dropped by mistake.")
            return _reclass(R_SAME_DAY, f, "dropped_on_correction", "Dropped on the corrected claim", hint, 0, "done", proof)
        if own_new:
            units = billed_now if fewer else a.billed_units
            left = max(units - got, 0) or units
            size = _cap(per * left, f) if per else f.get("shortfall_cents")
            hint = (f"{who} reversed this answer on {r.paid_on} and paid {got:g} of the {_units_text(units)} "
                    + ("the practice's corrected claim bills" if fewer else "this line billed")
                    + f"; what is left is {'the unit' if left == 1 else f'{left:g} units'}"
                    + (f", worth about {_usd(size)} at its own rate per unit." if per else "."))
            return _reclass(R_SAME_DAY, f, "units_on_reanswer", "Reversed and partly paid", hint, size, "work_now", proof)
        if corrected:
            if a.lcn and a.lcn in _kept_lcns(a, arch) and got >= a.billed_units:
                # the corrected claim kept this very line (its line number), and the payer paid the units it kept
                amt = sum(x.standing for x in paid)
                note = (f"{who} reversed this answer on {r.paid_on} for the practice's corrected claim, which kept this line, and paid it "
                        f"{_usd(amt)} on {paid[0].paid_on}.")
                return _close(R_SAME_DAY, f, paid[0], amt, note, "the corrected claim kept the line and the payer paid it", proof,
                              recovery=True)
            hint = (f"{who} reversed this answer on {r.paid_on} for the practice's corrected claim, which bills {_units_text(got)} of "
                    f"{a.billed_code} where this claim billed {need:g}, and paid it ({_usd(sum(x.standing for x in paid))}): the units left "
                    "out were dropped, and nothing is left to work unless one was dropped by mistake.")
            return _reclass(R_SAME_DAY, f, "dropped_on_correction", "Dropped on the corrected claim", hint, 0, "done", proof)
        # which billed line the new payment is for cannot be told: this line's share of the units left
        left = max(need - got, 0)
        size = _cap(per * left * a.billed_units / max(need, 1), f) if per else f.get("shortfall_cents")
        hint = (f"{who} reversed this answer on {r.paid_on} and paid {got:g} of the {_units_text(need)} the claim billed, on a line that "
                f"cannot be told from this one; {left:g} {'unit is' if left == 1 else 'units are'} left"
                + (f", this line's share worth about {_usd(size)} at the payer's own rate per unit." if per else "."))
        return _reclass(R_SAME_DAY, f, "units_on_reanswer", "Reversed and partly paid", hint, size, "work_now", proof)
    if carriers:
        same_sig = [g for g in carriers if g.get("signal") == f.get("signal")]
        into = (same_sig or carriers)[0]
        return _act("fold_into", R_SAME_DAY, f, "proven", proof, into=into["finding_id"],
                    note=f"{who} reversed this answer on {r.paid_on} and answered again; the new answer is listed on its own.")
    if all(x.to_patient_only() for x in mine):
        pr = sum(x.pr_cents(COST_SHARE_CARCS) for x in mine)
        hint = (f"{who} reversed this denial on {r.paid_on} and put {_usd(pr)} on the patient (the plan's deductible, coinsurance or "
                "copay): there is nothing to appeal; the patient's share is collected as usual.")
        return _reclass(R_SAME_DAY, f, "moved_to_patient", "Moved to the patient by the payer", hint, 0, "done", proof,
                        patient_share_cents=pr)
    if all(not (x.paid or 0) and not x.denial_reasons() and x.amount_of("OA", "23") > 0 for x in mine):
        prior = max(x.amount_of("OA", "23") for x in mine)
        hint = (f"{who} reversed this answer on {r.paid_on} and answered again with nothing to pay: its new answer says a prior payer "
                f"settled {_usd(prior)} of this service (OA-23). Nothing is owed by this payer; the patient's share, if any, is billed as usual.")
        return _reclass(R_SAME_DAY, f, "settled_by_prior_payer", "Settled by the prior payer", hint, 0, "done", proof, prior_payer_cents=prior)
    says = "; ".join(dict.fromkeys(_says(x) for x in mine))
    hint = f"{who} reversed this answer on {r.paid_on} and answered again ({says}): work the new answer."
    return _reclass(R_SAME_DAY, f, "replaced", "Replaced by a new answer", hint, f.get("shortfall_cents"), "work_now", proof)


def _claim_level_same_day(items: Sequence[Mapping], arch: Archive) -> list[dict]:
    """5d: a whole-claim denial whose codes the same remittance answered on another claim of the bill."""
    out, gone = [], arch.cancelled()
    for f in items:
        if not _is_open(f) or f.get("line_key") or not f.get("claim_key") or f.get("signal") != "CLAIM_DENIED_UNPAID":
            continue
        cl = arch.claims.get(f["claim_key"])
        if cl is None:
            continue
        ev = _ev(f)
        pairs = [tuple(p) for p in ev.get("unpaid") or [] if isinstance(p, (list, tuple)) and len(p) == 2]
        if not pairs:
            continue
        # (an answer its payer turned round settles nothing, but beside its note that it processed the practice's correction: detect's rule for whole
        # refused claims reads both so. Turned round later, it still made this a copy where the payer called it one: the money it took is an item of its own)
        note = any(q is cl for q in arch.adj_requests.get(cl.pcn or "", ()))
        copy = str(f.get("carc") or "") in COPY_CARCS
        others = [x for c2 in arch.by_bill.get(cl.bill, []) if c2.claim_key != cl.claim_key and c2.trace == cl.trace
                  and _same_payer(c2, cl) for x in c2.lines if x.status != REVERSAL_STATUS
                  and (note or not ((r := gone.get(x.line_key)) and (not copy or (r.paid_on or "") <= (cl.paid_on or ""))))]
        found: dict[tuple, list[Ans]] = {}
        for code, dos in pairs:
            hit = [x for x in others if x.billed_code == code and (x.dos == dos or dos is None)
                   and ((x.paid or 0) > 0 or x.to_patient_only())]
            if hit:
                found[(code, dos)] = hit
        if len(found) != len(pairs):
            continue
        rows = [x for v in found.values() for x in v]
        proof = [_proof(x, _kind(x), True) for x in rows]
        paid = [x for x in rows if x.standing > 0]
        if all(any(x.standing > 0 for x in v) for v in found.values()):
            amt = sum(x.standing for x in paid)
            note = (f"The same remittance paid {', '.join(sorted({c for c, _d in found}))} on another claim of this bill "
                    f"({_usd(amt)}): this denial is of a duplicate copy.")
            out.append(_close(R_SAME_DAY, f, paid[0], amt, note, "answered on another claim the same day", proof, recovery=False))
        else:
            hint = ("The same remittance answered these codes on another claim of this bill (paid, or put on the patient): this denial is of "
                    "a duplicate copy, and nothing is owed by the payer.")
            out.append(_reclass(R_SAME_DAY, f, "answered_same_day", "Answered on another claim the same day", hint, 0, "done", proof))
    return out


# ----------------------------------------------------------------------------------------------- 6. second payer share
def second_payer_share(conn: sqlite3.Connection, items: Iterable[Mapping], *, archive: Archive | None = None,
                       standing: Mapping[str, int] | None = None) -> list[dict]:
    """A zero-paid denial by a payer answering as primary, after which another payer paid the line as secondary for less
    than half the expected amount and its remittance reports what a prior payer settled (OA-23), while no primary payment
    of the service is on file. As secondary: with claim status 2, 3, 20 or 21, or with claim status 1 or 19 and CARC 22
    or 23 on its line or its claim (processed after another payer's answer: a supplement paying its share, fx-ledger-r1-3,
    _after_other_payer), which is no primary payment on file either; so a share sent with claim status 1 reads as the
    same share sent with claim status 2 (DN2 third review). detect.paid_cover counts a secondary payment only at half the
    expected amount (detect.later_payment the status 1 share alike), so the item stays a full denial; but a secondary that
    says a prior payer settled an amount has seen a primary payment this archive lacks. Never when a payer took back a
    payment of the service, even one whose original answer is not on file or came from another Medicare contractor
    (Medicare reversed its payment and denied: the secondary paid on the answer that was taken back, and the denial is
    real), never when a primary payment is on file before the secondary's, and never when the item's payer answered the
    line again since (its newest answer counts). The item keeps its size, with the secondary's word as a hint to look up
    the primary's payment before appealing: always 'likely'."""
    items = list(items)
    arch = archive or load_archive(conn, items, standing=standing)
    out = []
    for f, a in _line_items(items, arch, zero_paid=True):
        if a.status not in PRIMARY_STATUSES:
            continue
        if _on_patient(a):
            continue                    # it allowed the service and put it on the patient: this is the first payer's answer
        ans = arch.answers_of(a)
        gm = _groups(a)
        if any(x.status == REVERSAL_STATUS and (x.paid or 0) < 0 for x in ans):
            continue                    # a payer took a payment of the service back (the payment itself may predate the
            #                             archive, or sit under another Medicare contractor): the secondary paid on that answer
        if any(_same_payer(x, a) and x.line_key != a.line_key and x.status != REVERSAL_STATUS and _after(x, a)
               and _attribute(a, x, gm) != "other" for x in ans):
            continue                    # the payer answered again since: its newest answer counts
        # another payer's answer as secondary: by its claim status, or a status 1 or 19 answer processed after another
        # payer's (a supplement's share, fx-ledger-r1-3), as the same share sent with claim status 2 (DN2 third review)
        sec = [x for x in ans if not _same_payer(x, a) and (x.status in SECONDARY_STATUSES
                                                            or (x.status in PRIMARY_STATUSES and _after_other_payer(x)))
               and x.standing > 0 and _after(x, a) and _attribute(a, x, gm) != "other"]
        if not sec:
            continue
        first_sec = min((x.paid_on or "") for x in sec)
        if any(x.line_key != a.line_key and (x.paid or 0) > 0 and x.status in PRIMARY_STATUSES and not _after_other_payer(x)
               and (x.paid_on or "") <= first_sec for x in ans):
            continue                    # a primary payment is on file (standing: rules 1 to 3; taken back: the secondary
            #                             paid on the answer that was taken back); a share sent with claim status 1 after
            #                             another payer's answer is none
        exp = f.get("expected_cents") or 0
        paid = sum(x.standing for x in sec)
        if exp and paid >= 0.5 * exp:
            continue                    # detect.paid_cover counts it already
        prior = sum(y.amount_of("OA", "23") for cl in {id(x.claim): x.claim for x in sec}.values() for y in cl.lines
                    if y.billed_code == a.billed_code and y.dos == a.dos)
        if prior <= 0:
            continue
        s = sec[0]
        proof = [_proof(a, _kind(a), False)] + [_proof(x, "payment", True) for x in sec]
        hint = (f"{_named(s)} paid {_usd(paid)} as secondary on {s.paid_on}, and its remittance says a prior payer settled {_usd(prior)} "
                "of this service: no such payment is on file. Look it up before appealing this denial; the secondary's share is not an underpayment.")
        out.append(_reclass(R_SECOND, f, "secondary_paid", "Paid by a secondary; the primary's payment not on file", hint, None,
                            "work_now", proof, "likely", prior_payer_cents=prior, secondary_paid_cents=paid))
    return out


# ------------------------------------------------------------------------------------------------ 7. repeat denials
def worked_ids(conn: sqlite3.Connection, ids: Iterable[str]) -> set[str]:
    """The items a person has worked (a status other than open, a note, an appeal date, a fax sent or being prepared for
    it), from the store's findings and faxes tables: those are never folded away."""
    ids = sorted(set(i for i in ids if i))
    have = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name IN ('findings', 'faxes', 'meta')")}
    if "findings" not in have or not ids:
        return set()
    cols = {r[1] for r in conn.execute("PRAGMA table_info(findings)")}
    # as detect.save's worked(): a status a person set (a closure by the analysis is not one), a note, an appeal date, a fax
    auto = "auto_note IS NULL" if "auto_note" in cols else "1=1"
    worked = (f"status IN ('in_progress', 'appealed', 'lost', 'dismissed') OR (status = 'resolved' AND {auto}) OR notes IS NOT NULL"
              + (" OR appealed_at IS NOT NULL" if "appealed_at" in cols else ""))
    out: set[str] = set()
    for part in _chunks(ids):
        q = ','.join('?' * len(part))
        out |= {r[0] for r in conn.execute(f"SELECT finding_id FROM findings WHERE finding_id IN ({q}) AND ({worked})", part)}
        if "faxes" in have:
            out |= {r[0] for r in conn.execute(f"SELECT DISTINCT finding_id FROM faxes WHERE direction = 'out' AND finding_id IN ({q})", part)}
        if "meta" in have:
            out |= {r[0][len("fax:prep:"):] for r in conn.execute(f"SELECT key FROM meta WHERE key IN ({q})", [f"fax:prep:{i}" for i in part])}
    return out


def _wrong_payer(a: Ans) -> bool:
    """The payer says the service is not its to pay and must go to the correct payer or contractor (CARC 109)."""
    return any(r == "109" for _g, r, _c in a.denial_reasons())


def _kept_words(holds: str | None, noted: bool, answer: str) -> str:
    """What the hint of an item a person worked says about the payer's newer answer of the same service (once.listed_once lists the two once)."""
    if noted:
        return " A person wrote a note on this item, so it is kept; the new answer's own item is the one to work."
    return " This item stays listed because a person worked it" + (
        ", and the new answer is worked here: its own item waits under this one." if holds else f": carry the work over to {answer}.")


def fold_repeat_denials(conn: sqlite3.Connection, items: Iterable[Mapping], *, archive: Archive | None = None,
                        standing: Mapping[str, int] | None = None, worked: set[str] | None = None) -> list[dict]:
    """One item per service (trace finding T-N2): a payer's denials of one billed line (bill, billed code, date of service,
    the line among the code's lines that day) on several remittances fold into the payer's newest answer, whatever reason
    each gives: the newest answer is the one to work, and the older listings are listed in its evidence. A denial of a
    copy (its only reasons CO-18 or B13: a duplicate claim, or paid before) is never the answer to work while the payer's
    own answer of the line is listed: it folds into the newest listing of that answer, earlier or later. (A second lesion refused as the
    first one's copy, twin_lines, is an answer like any other: 1 Jan 2027, its item had gone into the payer's older "bill the other insurer",
    settled since by the payment of the first lesion.) A denial saying
    the service is not this payer's to pay (CARC 109: send it to the correct payer or contractor) folds into the newest
    listing of the same line by a payer that answered it since. The lines of the newest remittance stay as they are (each
    is a unit of that answer). Nothing is hidden: the newest denial stays. A listing a person has worked (worked_ids: a
    status, a note, a fax) is never folded: it stays with the newer answer named on it (reclassify 'replaced'), and one of the
    two is listed (once.listed_once): the person's where they started, sent or decided it ('holds' names the newer answer's
    item, which waits under it), the newer answer's where they only wrote a note ('noted').
    Where the payer only reprocessed the same claim number, the dispute window runs from its first decision (C26): the
    fold carries the older listing's deadlines, and apply_actions puts the earliest on the item that stays."""
    items = list(items)
    arch = archive or load_archive(conn, items, standing=standing)
    groups: dict[tuple, list[tuple[Mapping, Ans]]] = defaultdict(list)
    for f, a in _line_items(items, arch, zero_paid=True, categories=("denial", "bundling", "downcoding")):
        # one billed line: two lines of one code on a claim (77401 and 77401-59) are two units, never repeats of each other
        # (an insurer's two plans are two payers: _two_plans)
        groups[(a.bill, a.billed_code, a.dos, _line_identity(a, arch), a.group or a.payer, bool(a.second_plan))].append((f, a))
    # each payer's newest answer of each line: its newest listings that are not a copy's denial (else its newest). The same
    # answer delivered again the same day on another remittance (the very same claim id, status, code, date, modifiers,
    # charge, payment and reasons) is no unit of that answer: it folds into the first delivery, a worked one first (review
    # money-11; detect._answer_copies passes most such deliveries by, under one payer id)
    if worked is None:
        worked = worked_ids(conn, [f["finding_id"] for v in groups.values() if len(v) > 1 for f, _a in v])
    heads: dict[tuple, tuple[list, str]] = {}
    again: dict[int, tuple] = {}            # id(item) of a delivery again -> the first delivery it folds into
    for k, v in groups.items():
        # (a line refused as the copy of another line of its own claim, a second lesion, is refused for that alone: no other answer stands behind it)
        pool = [p for p in v if not _copy_denial(p[1]) or twin_lines.of(p[0])] or v
        newest = max((a.paid_on or "") for _f, a in pool)
        first: dict[tuple, tuple] = {}
        for p in sorted((p for p in pool if (p[1].paid_on or "") == newest),
                        key=lambda p: (p[0]["finding_id"] not in worked, p[1].txn or "", p[1].trace or "", p[1].line_key)):
            sig = _answer_sig(p[1])
            if sig in first and first[sig][1].txn != p[1].txn:
                again[id(p[0])] = first[sig]
            else:
                first.setdefault(sig, p)
        heads[k] = (sorted((p for p in pool if (p[1].paid_on or "") == newest and id(p[0]) not in again),
                           key=lambda p: (p[1].trace or "", p[1].line_key)), newest)
    # a payer that said the line is not its to pay hands it to the payer that answered it since
    moved: dict[tuple, tuple] = {}
    for k, (carriers, newest) in heads.items():
        if not all(_wrong_payer(a) for _f, a in carriers):
            continue
        later = [(k2, h) for k2, h in heads.items() if k2[:4] == k[:4] and k2 != k and h[1] > newest
                 and not any(_same_payer_loose(a2, a) for _f2, a2 in h[0] for _f, a in carriers)]
        if later:
            moved[k] = max(later, key=lambda kh: (kh[1][1], str(kh[0][4] or "")))[1][0][0]
    lone = [f["finding_id"] for k, v in groups.items() if len(v) < 2 and k in moved for f, _a in v]
    if lone:
        worked = set(worked) | set(worked_ids(conn, lone))
    # the items a person holds against the payer's newest answer: worked, or decided on its day or later (_persons_items). A note alone holds
    # nothing: the newest answer is the one to work, and the item with the note waits under it (once.listed_once)
    since = {f["finding_id"]: heads[k][1] for k, v in groups.items() if len(v) > 1 and k not in moved for f, _a in v if f["finding_id"] in worked}
    held = _persons_items(conn, since) if since else set()
    noted = _noted_only(conn, held)
    held -= noted
    out = []
    for k, v in groups.items():
        if len(v) < 2 and k not in moved:
            continue
        carriers, _newest = heads[k]
        here = k not in moved
        # the newest answer's own items nobody works: each waits under one earlier item a person works (once.listed_once), unit for unit,
        # the one of the same money first (a second lesion is worth half)
        free = {c["finding_id"]: int(c.get("shortfall_cents") or 0) for c, _x in carriers if c["finding_id"] not in worked} if here else {}
        for f, a in sorted(v, key=lambda p: (p[1].paid_on or "", p[1].line_key)):
            if here and any(f is c for c, _x in carriers):
                continue                # the lines of the payer's newest answer stay as they are
            carrier, carrier_ans = (again[id(f)] if id(f) in again else moved[k] if not here else carriers[0])
            what = f"{_reasons_text(a)} on {a.paid_on}"
            if id(f) in again:
                note = (f"The payer delivered this same answer ({what}) twice the same day, on two remittances: it is one answer, "
                        f"and this listing is part of the first delivery's item.")
            elif not here:
                note = (f"{a.payer_name or 'The payer'} said this service is not its to pay ({what}); {carrier_ans.payer_name or 'another payer'} "
                        f"answered it since, on {carrier_ans.paid_on}: that answer is the one to work, and this listing is part of its item.")
            elif _copy_denial(a) and not _copy_denial(carrier_ans):
                note = (f"This denial ({what}) is of a copy of the claim; the payer's answer of the service of {carrier_ans.paid_on} "
                        f"({_reasons_text(carrier_ans)}) is the one to work, and this listing is part of its item.")
            elif f.get("signal") == carrier.get("signal"):
                note = f"The same service was denied again for the same reason on {carrier_ans.paid_on}; this earlier listing is part of that item."
            else:
                note = (f"The payer answered this service again on {carrier_ans.paid_on} ({_reasons_text(carrier_ans)}): its newest answer is "
                        f"the one to work; this earlier listing ({what}) is part of that item.")
            proof = [_proof(a, _kind(a), True, f"Denied before on {a.paid_on} ({_reasons_text(a)})")]
            if f["finding_id"] in worked:
                # a person's work is never folded away: the item stays listed with the newer answer named on it, and that answer's own
                # item, which nobody works, waits under it: the same money, on the list once (25 Dec 2026: every appeal a person marked
                # Sent was listed twice once the payer had refused it again)
                holds = min(free, key=lambda x: (abs(free[x] - int(f.get("shortfall_cents") or 0)), x)) \
                    if free and f["finding_id"] in held and id(f) not in again else None
                free.pop(holds, None)
                only_noted = here and f["finding_id"] in noted
                out.append(_reclass(R_FOLD, f, "replaced", "Replaced by a new answer", note + _kept_words(holds, only_noted, "that answer"),
                                    None, "work_now", proof + [_proof(carrier_ans, _kind(carrier_ans), True)], new_item=holds or carrier["finding_id"],
                                    **({"holds": holds} if holds else {"noted": True} if only_noted else {})))
                continue
            # a reprocessing under the payer's same claim number: its dispute clock may run from this first decision (C26)
            same_number = bool(here and a.claim.pccn and a.claim.pccn == carrier_ans.claim.pccn)
            out.append(_act("fold_into", R_FOLD, f, "proven", proof, into=carrier["finding_id"], note=note,
                            folded={"finding_id": f["finding_id"], "payment_date": a.paid_on, "carc": f.get("carc"),
                                    "shortfall_cents": f.get("shortfall_cents"), "appeal_deadline": f.get("appeal_deadline"),
                                    "legal_deadline": f.get("legal_deadline"), "same_claim_number": same_number}))
    return out


# ------------------------------------------------------------------------------- 8. PR-group denials and CO-147
# The patient-group reasons follow the owner's decision 2 of 2026-11-26: the payer put the service on the patient, so the patient is billed
# (Medicare's and Medicaid's alike: the payer itself assigned the amount to the patient), and the fix names what else can still be done. What each
# reason says, and which ones are no refusal or a fault of the claim, is remitwatch/on_patient.py's. CO-147 is no patient-group reason:
CO_147 = ("DENIED_CONTRACT_RATE", "high", "the payer, at the contracted rate, once the clinician is loaded on the agreement",
          "Ask the payer to link the clinician to the practice's agreement (credentialing), then to reprocess the claim.")


def _pr_words(reason: str, kind: str | None) -> tuple[str, str]:
    """Who should pay and what to fix. A Medicaid plan's member is never billed for a missing referral (the owner's decision
    2, its follow-up, as the states, the drawer and the flags read it: the plan's payment is payment in full, and the
    referral is the practice's to fix): its referral answer names the plan, once the member's assigned primary care office's
    referral is on the claim, and never offers a bill (the judge's reads of 11 Dec 2026)."""
    _signal, _sev, who, fix = CO_147 if reason == "147" else (None, None, on_patient.of(reason).who, on_patient.of(reason).fix)
    if kind == "medicaid" and reason in on_patient.REFERRALS:
        who = "the plan, once a referral is on the claim (a Medicaid member is never billed for it)"
        fix = ("Get a referral from the member's assigned primary care office (a retroactive one if needed) and send a corrected "
               "claim with the referral number. Do not bill the member: a Medicaid plan's payment is payment in full.")
    return who, fix


def patient_share_of(a: Ans, svc: Sequence[Ans]) -> tuple[int, int]:
    """(what the payer put on the patient for the line: every PR amount on it, never more than the charge less what any
    payer paid for the service; what the payers paid). The size of a patient-group denial (the owner's decision 2)."""
    paid = sum(x.standing for x in svc if x.line_key != a.line_key and x.standing > 0 and x.status in PAYMENT_STATUSES)
    share = max(min(a.pr_cents(), (a.charge or 0) - paid), 0)
    # a payer that answered the service after this one (the next payer) set the patient's part itself: never more than the
    # patient share it left, its contractual part being no one's to bill (review r1-5; states.patient_share the same). One that only asks for
    # something set nothing
    later = [x for x in svc if x.line_key != a.line_key and _after(x, a) and x.status != REVERSAL_STATUS and not _void(x) and not x.asks_only()]
    if later:
        nxt = max(later, key=lambda x: (x.paid_on or "", x.line_key or ""))
        if nxt.pr_cents() > 0:
            share = min(share, nxt.pr_cents())
    return share, paid


COVERAGE_CODES = on_patient.NOT_ITS_MEMBER        # no cover with this plan that day: the fix is to bill the plan that covered it


def _pr_candidates(conn: sqlite3.Connection, listed: set) -> dict[str, tuple[str, str, int]]:
    """{line_key: (group, reason, amount)} of the lines a payer answered with a patient-group refusal (on_patient.kind: never the patient's own part
    of a price, nor a fault of the claim, which detection lists as the same reason under CO) or with CO-147, that no item lists: one pass over
    the adjustments."""
    from .states import PATIENT_ASKS
    none = sorted(on_patient.SHARES | on_patient.CLAIMS | PATIENT_ASKS)
    cand: dict[str, tuple[str, str, int]] = {}
    for lk, grp, reason, amt in conn.execute(
            f"""SELECT a.line_key, a.group_code, a.reason_code, a.amount_cents FROM adjustments a
                WHERE a.amount_cents > 0 AND a.line_key IS NOT NULL
                  AND (a.reason_code = '147' OR a.group_code = 'PR' AND a.reason_code NOT IN ({','.join('?' * len(none))}))""", none):
        g, r = (grp or "").upper(), (reason or "").strip().upper()
        if lk in listed or not r:
            continue
        if lk not in cand or amt > cand[lk][2]:
            cand[lk] = (g, r, amt or 0)
    return cand


def _rate_units(a: Ans) -> float:
    """The units a raised line is sized for, as detect.billed_units sizes a denial: the units billed, at least 1; a drug or a
    skin substitute (its units are doses, priced per line by the usual rate) and a count past 20 (a misread quantity) once."""
    if code_category(a.code or "") in DRUG_FAMILIES:
        return 1
    u = abs(a.orig_units or a.units or 1)
    return u if 1 < u <= 20 else 1


def _rate_for(rate: Callable | None, a: Ans, year: str, reason: str) -> tuple[int | None, str | None, float]:
    """(cents per unit, basis, units) to size a raised line: the Detector's own reading of the line where the rate carries
    one (rate.by_line: the line's payer group, provider tier, place of service, year, rank and units), else
    rate(payer group, code, year) per unit for the units the line billed. Only a patient-group denial is
    read as the gate's `own_only` copy; a CO-147 line, often a paid line priced without the contract, is read as detection
    reads it (the merge review of 14 Dec 2026, L1)."""
    by_line = getattr(rate, "by_line", None) if rate else None
    if by_line is not None:
        got = by_line(a.claim_key, a.line_key, a.code, own_only=reason != "147")
        if got is not None:
            return got
    got = rate(a.group, a.code, year) if rate else None
    cents, basis = got if isinstance(got, tuple) else (got, None)
    return cents, basis, _rate_units(a)


def _raised_fid(signal: str, line_key: str) -> str:
    """The finding id Detector._emit gives the item a raise_item makes (detect._fid of the signal and the line), so a
    fold can name it before it exists. Imported at call time: detect.py imports this module."""
    from .detect import _fid
    return _fid(signal, line_key)


def pr_group_denials(conn: sqlite3.Connection, items: Iterable[Mapping], *, archive: Archive | None = None,
                     standing: Mapping[str, int] | None = None, rate: Callable[..., Any] | None = None,
                     worked: set[str] | None = None, candidates: Mapping[str, tuple] | None = None) -> list[dict]:
    """Lines whose payer answered with a patient-group refusal (on_patient.kind: not the patient's own part of a price, nor a fault of the claim), or
    with CO-147 (the clinician's contracted rate is not on file), that no item lists. detect.py
    reads every PR amount as the patient's share, so such a line raises nothing (C14, C50). One raise_item per line: the
    payer answered as primary and no other insurer before it (_followed), paid nothing (CO-147: or less than it allows), no item lists the line, the payer has not
    reversed or answered the line again, no payer has paid the service since, and the payments that stand do not already
    pay every unit billed (another payer paid it as primary: the patient's share is rule 2's question). A coverage-date
    answer (PR-27, PR-26, PR-200) raises nothing once another payer has answered the service as primary since: the plan
    that covered the day was billed already.
    One service, one listing: an open item on an older answer of the same payer to the same billed line (C14's CO-16
    before the PR-288) folds into the raised item (fold_into); where a person worked that older item, nothing is raised
    and the worked item stays the listing, reclassified with the payer's new answer ('replaced').
    Sized as detect.py sizes a denied line: the amount the payer would allow for the line (the Detector's reading of the
    line through rate.by_line: its payer group, tier, place of service, year and rank, times its units; a Medicaid plan
    only from its own rates, never from Medicare's fee schedule), or `rate(payer_group, code, year)` per unit times the
    units billed (cents or (cents, basis)), never above the line's charge; else the line's own allowed amount when it is
    below the charge (a priced amount); else nothing. A CO-147 line the payer priced (paid, or put the allowed amount on
    the patient's deductible) is sized at the gap between that amount and its allowed amount, and left out when there is
    none; with no usual rate its size is unknown."""
    items = list(items)
    listed = {f.get("line_key") for f in items if f.get("line_key")}
    cand = dict(candidates) if candidates is not None else _pr_candidates(conn, listed)
    cand = {lk: v for lk, v in cand.items() if lk not in listed}
    if not cand:
        return []
    # the candidates' own bills (the items' open listings on them come with them): the run's archive view, which evaluate
    # loads with the candidates' bills; a line it does not hold (on a superseded remittance) is no answer and is skipped
    own = archive is None
    arch = load_archive(conn, [], standing=standing, line_keys=cand) if own else archive
    try:
        return _pr_actions(conn, items, arch, cand, rate, worked)
    finally:
        if own:
            arch.release()


def _followed(a: Ans, svc: Sequence[Ans], cancelled: Container[str]) -> bool:
    """Whether another insurer had answered the same service before this one, as the insurer that pays first, and its answer stands: that answer is the
    one that is worked, or the one that left the patient their part, and this insurer only followed it, whatever claim status it printed (a supplement after
    Medicare). What Medicare put on the practice is never the patient's by the supplement's word (1 Jan 2027). An earlier insurer that said the claim is
    not its own (its cover had ended, another plan pays first) is no first insurer."""
    kind = _claim_kind(a) or payer_group_kind(a.payer_name, None)[1]
    for x in svc:
        if x.line_key == a.line_key or x.line_key in cancelled or x.status not in PRIMARY_STATUSES or _void(x) or _same_payer_loose(x, a):
            continue
        if (x.paid or 0) > 0 and x.standing <= 0:
            continue                        # its payment went back: nothing of that answer stands
        if not (_before(x, a) or (x.paid_on or "") == (a.paid_on or "") and (kind in ("supplement", "medicaid") or _after_other_payer(a))):
            continue
        if not {r for _g, r, c in x.adj or [] if c} & WRONG_PAYER_CARCS and not set(x.rem or []) & WRONG_PAYER_RARCS:
            return True
    return False


def _changed_its_mind(a: Ans, svc: Sequence[Ans], cancelled: Container[str]) -> bool:
    """Whether this answer, given as the second payer, is from the insurer that had answered the service as the one that pays first and took that answer back
    (reversed, or its payment gone), with nobody else before it. It is one plan that has changed its mind, and its refusal is what stands."""
    firsts = [x for x in svc if x.line_key != a.line_key and x.status in PRIMARY_STATUSES and not _void(x)]
    return a.status in SECONDARY_STATUSES and bool(firsts) and all(
        _same_payer_loose(x, a) and not _after(x, a) and (x.line_key in cancelled or (x.paid or 0) > 0 and x.standing <= 0) for x in firsts)


def _claim_units(a: Ans) -> float:
    """The units this answer's own claim bills for the code and date, each billed line once: the claim as the payer answered it here (with the claims it
    says it split it into, MA15), without the lines of its other answers to the same claim, a copy it refused on the same remittance included (a payer may
    number the line anew each time it answers)."""
    halves = a.claim.halves if "MA15" in (a.claim.rem or []) else ()
    rows = [x for cl in [a.claim, *halves] for x in cl.lines if x.billed_code == a.billed_code and x.dos == a.dos and ((x.charge or 0) > 0 or x is a)]
    return sum(max(x.billed_units for x in v) for v in _billed_groups(rows).values()) or a.billed_units


def _less_the_other_lines(a: Ans, svc: Sequence[Ans], billed: float) -> list[Ans]:
    """The answers of a service that can be about this line, where the claim bills the code on other lines too (`billed`: the units of them all): each
    payer's payments pay those other lines first, oldest first, and only what it paid beyond them can be this line's. The first lesion's payment, or a
    second payer's share of it, never answers the second one, which the payer put on the patient (1 Jan 2027)."""
    others = billed - a.billed_units
    if others <= 0:
        return list(svc)
    left: dict[tuple, float] = {}
    out = []
    for x in sorted(svc, key=lambda x: (x.paid_on or "", x.line_key or "")):
        if x.line_key != a.line_key and x.standing > 0:
            who = (x.group if x.group and x.group not in MANY_PAYER_GROUPS else _name_key(x.payer_name) or x.payer, x.second_plan)
            if left.setdefault(who, others) > 0:
                left[who] -= x.unit_count
                continue
        out.append(x)
    return out


def _pr_actions(conn: sqlite3.Connection, items: list, arch: Archive, cand: Mapping[str, tuple], rate: Callable | None,
                worked: set[str] | None) -> list[dict]:
    cancelled = arch.cancelled()
    # the open listings of each service on these bills, to keep one listing per service
    by_service: dict[tuple, list[tuple[Mapping, Ans]]] = defaultdict(list)
    for f in items:
        x = arch.lines.get(f.get("line_key")) if _is_open(f) and f.get("line_key") else None
        if x is not None and x.dos:
            by_service[(x.bill, x.billed_code, x.dos)].append((f, x))
    if worked is None:
        worked = worked_ids(conn, [f["finding_id"] for v in by_service.values() for f, _x in v])
    out, billed_837 = [], {}
    for lk in sorted(cand):
        a = arch.lines.get(lk)
        g, reason, amt = cand[lk]
        if a is None or not a.dos or a.code in NO_CODE or (a.charge or 0) <= 100 or lk in cancelled:
            continue
        put = reason != "147"               # a refusal put on the patient; CO-147 is the payer's own
        if a.status not in PRIMARY_STATUSES and not (put and _changed_its_mind(a, arch.answers_of(a), cancelled)):
            continue
        if put and ((a.paid or 0) > 0 or a.asks_only()):
            continue                        # (an answer that only asks for something put nothing on anybody: detection lists it)
        if reason == "147" and (a.paid or 0) > 0 and not (a.allowed or 0):
            continue
        svc = arch.answers_of(a)
        mine = _less_the_other_lines(a, svc, max(_claim_units(a), claim_file_units(conn, a.bill, a.billed_code, a.dos, component_of(a.mods), cache=billed_837)))
        if any(x.line_key != lk and x.standing > 0 and _after(x, a) for x in mine):
            continue                        # paid since, by this payer or another
        pays = [x for x in mine if x.line_key != lk and x.standing > 0 and x.status in PAYMENT_STATUSES]
        if pays and _units_paid(pays) >= a.billed_units:
            # every unit paid already (another payer as primary, or a repeat submission): an item made of it before that was known leaves by this name
            out.append(_act("leave_out", R_PR, {"finding_id": _raised_fid(on_patient.of(reason).signal if put else CO_147[0], lk)}, "proven", [], counter="pr_paid_already"))
            continue
        if any(x.line_key != lk and _same_payer(x, a) and _after(x, a) and x.status != REVERSAL_STATUS for x in mine):
            continue                        # the payer answered again: its newest answer counts
        if put and _followed(a, svc, cancelled):
            # another insurer answered it first: that answer is the one to work (an item made of this one before that was known leaves by this name)
            out.append(_act("leave_out", R_PR, {"finding_id": _raised_fid(on_patient.of(reason).signal, lk)}, "proven", [], counter="pr_followed_another"))
            continue
        if reason in COVERAGE_CODES and any(x.line_key != lk and _after(x, a) and x.status not in SECONDARY_STATUSES
                                            and x.status != REVERSAL_STATUS and not _void(x) and not _same_payer_loose(x, a)
                                            for x in svc):
            continue                        # another plan answered the service as primary since: that plan was billed
        kind = _claim_kind(a) or payer_group_kind(a.payer_name, None)[1]
        said = on_patient.of(reason)
        signal, severity = (said.signal, said.severity) if put else CO_147[:2]
        actionable = "correct_and_resubmit" if reason == "288" else "review"
        who, fix = _pr_words(reason, "medicaid" if names_medicaid_plan(a.payer_name) else kind)        # (a company's Medicaid plan under its brand too)
        year = (a.dos or "")[:4]
        per, usual_basis, units = _rate_for(rate, a, year, reason)
        usual = int(round(min(per * units, a.charge))) if per else None
        if usual is not None:
            # a payer allows the lesser of the charge and its rate, for every unit billed (detect.py's own sizing)
            usual_basis = ((usual_basis or f"{a.group}'s usual {year} rate for {a.code}") + (f" x {units:g} units billed" if units > 1 else "")
                           + (", capped at the line's charge" if per * units > a.charge else ""))
        # the line's own allowed amount is a price only below the charge: a payer that denies PR-204 often reports the
        # whole charge as allowed (the patient's), which is no amount it would pay
        priced = (a.allowed or 0) if 0 < (a.allowed or 0) < (a.charge or 0) - 100 else None
        if reason == "147":
            # priced without the clinician's contract: the line's own allowed amount is the non-contract one, so only the
            # payer's usual rate is a baseline, and a line it priced (paid, or the allowed amount on the patient's
            # deductible) is short by the gap between the two
            priced = None
            expected = usual
            shortfall = (max(usual - (a.allowed or 0), 0) if (a.allowed or 0) > 0 else usual) if usual else None
            if shortfall is not None and shortfall <= 0:
                continue
        else:
            # the owner's decision 2 (2026-11-26): the payer put the service on the patient, so the item is worth what the
            # patient owes as the payer set it (patient_share_of); the payer's usual rate stays in the evidence for the
            # other ways out (a retroactive referral, the plan that covered the day)
            share, _paid_by = patient_share_of(a, mine)
            if share <= ROUNDING_CENTS:
                continue                    # the payers paid the whole charge, or all but a rounding: the patient owes nothing
            expected = shortfall = share
            if priced and (getattr(rate, "few_sized", None) or (lambda _lk: False))(lk):
                usual = None        # the plan priced this very line: that comes before the middle of its few other payments
        label = said.label if put else "clinician not on the payer's contract"
        rarc = ",".join(a.rem) if a.rem else None
        # the open listings of the same billed line from the payer's earlier answers: one service, one listing
        gm = _groups(a)
        older = [(f, x) for f, x in by_service.get((a.bill, a.billed_code, a.dos), []) if x.line_key != lk and _same_payer_loose(x, a)
                 and (_before(x, a) or ((x.paid_on or "") == (a.paid_on or "") and x.trace != a.trace)) and _attribute(a, x, gm) != "other"]
        kept = [(f, x) for f, x in older if f["finding_id"] in worked]
        if kept:
            carrier = max(kept, key=lambda p: (p[1].paid_on or "", p[0]["finding_id"]))[0]
            for f, x in older:
                if f["finding_id"] in worked:
                    hint = (f"{a.payer_name or 'The payer'} answered this service again on {a.paid_on}: {g}-{reason} ({label}). This item stays "
                            f"listed because a person worked it. Who should pay: {who}. What to fix: {fix}")
                    out.append(_reclass(R_PR, f, "replaced", f"Answered again: {label}", hint, None, "work_now",
                                        [_proof(a, "denial", True), _proof(x, _kind(x), False)], new_reason=f"{g}-{reason}",
                                        who_should_pay=who, what_to_fix=fix))
                elif f["finding_id"] != carrier["finding_id"]:
                    out.append(_act("fold_into", R_PR, f, "proven", [_proof(x, _kind(x), True, f"Answered before on {x.paid_on} ({_reasons_text(x)})")],
                                    into=carrier["finding_id"], note=f"The payer answered this service again on {a.paid_on} ({g}-{reason}); "
                                                                     "this earlier listing is part of the item a person worked.",
                                    folded=_fold_info(f, x, a)))
            continue
        title = f"{a.code} {label} ({g}-{reason}, {a.group})"
        ev = {"basis": (usual_basis if usual else "the payer's allowed amount on the line" if priced else
                        usual_basis or "no baseline for this code"),
              "carc_group": g, "who_should_pay": who, "what_to_fix": fix,
              "archive_rule": {"rule": R_PR, "action": "raise_item", "strength": "proven"}}
        if put:
            pr = [[f"{gg}-{rr}", c] for gg, rr, c in (a.adj or []) if gg == "PR" and c]
            ev["basis"] = (f"what the payer put on the patient on its 835 ({', '.join(f'{k} {_usd(c)}' for k, c in pr)}), at most the "
                           "charge less what any payer paid")
            ev["patient_share"] = {"cents": shortfall, "pr": pr, "charge_cents": a.charge, "payers_paid_cents": _paid_by}
            if usual or priced:
                ev["payer_rate_cents"], ev["payer_rate_basis"] = usual or priced, (usual_basis if usual else "the payer's allowed amount on the line")
        if older:
            ev["replaces"] = [f["finding_id"] for f, _x in older]
        hint = f"Who should pay: {who}. What to fix: {fix}"
        out.append(_act("raise_item", R_PR, None, "proven", [_proof(a, "denial", True)], line_key=lk, claim_key=a.claim_key,
                        signal=signal, category="denial", severity=severity, actionable=actionable, title=title,
                        expected_cents=expected, shortfall_cents=shortfall, carc=reason, carc_group=g, rarc=rarc, evidence=ev,
                        hint=hint, who_should_pay=who, what_to_fix=fix, payer_group=a.group, payment_date=a.paid_on,
                        service_date=a.dos, procedure_code=a.code))
        new_fid = _raised_fid(signal, lk)
        for f, x in older:
            out.append(_act("fold_into", R_PR, f, "proven", [_proof(x, _kind(x), True, f"Answered before on {x.paid_on} ({_reasons_text(x)})")],
                            into=new_fid, note=f"The payer answered this service again on {a.paid_on} ({g}-{reason}, {label}); this earlier "
                                               "listing is part of that item.",
                            folded=_fold_info(f, x, a)))
    return out


def _fold_info(f: Mapping, x: Ans, carrier: Ans) -> dict:
    """What the item that stays lists of a folded listing (evidence['folded']): its id, date, reason, size and deadlines,
    and whether the payer answered under the same claim number (its dispute window then runs from this first decision)."""
    return {"finding_id": f["finding_id"], "payment_date": x.paid_on, "carc": f.get("carc"), "shortfall_cents": f.get("shortfall_cents"),
            "appeal_deadline": f.get("appeal_deadline"), "legal_deadline": f.get("legal_deadline"),
            "same_claim_number": bool(x.claim.pccn and x.claim.pccn == carrier.claim.pccn)}


def _claim_kind(a: Ans) -> str | None:
    """The payer kind as the claim filing indicator refines it (a Medicaid plan run by a commercial company)."""
    g = a.group or ""
    if "Medicaid" in g:
        return "medicaid"
    if "Medicare Advantage" in g:
        return "medicare_advantage"
    return None


# ------------------------------------------------------------------------------------------------------- 9. hide rules
HIDE_ANY = ("", "*", None)
HIDE_DIMENSIONS = ("payer_group", "signal", "code", "modifier", "reason")


def hide_rule(payer_group: str, signal: str | None = None, code: str | None = None, modifier: str | None = None,
              reason: str | None = None, **extra: Any) -> dict:
    """A hide rule at payer x code x modifier x reason grain, in its canonical form. Each dimension but the payer may be
    left open ('*'). `code` is a code, a comma list of codes, or a code family from codes.code_category with an '@'
    ('@em' for office visits, '@drug', '@skin_substitute', ...). `modifier` is one modifier the line must carry, or 'none'
    for a line with none. `reason` is a reason code, with or without its group ('97' or 'CO-97'). A rule with only the
    payer and a signal is the old payer x signal rule."""
    def norm(v: Any) -> str:
        return "*" if v in HIDE_ANY else str(v).strip()
    out = {"payer_group": str(payer_group or "").strip(), "signal": norm(signal).upper() if norm(signal) != "*" else "*",
           "code": norm(code).upper() if not norm(code).startswith("@") else norm(code).lower(),
           "modifier": norm(modifier).upper() if norm(modifier).lower() != "none" else "none",
           "reason": norm(reason).upper().replace(" ", "")}
    out.update({k: v for k, v in extra.items() if k not in out})
    return out


def hide_key(rule: Mapping) -> str:
    """One string per rule (payer|signal|code|modifier|reason): what a journal entry and the table's key can carry."""
    r = hide_rule(**{k: rule.get(k) for k in HIDE_DIMENSIONS})
    return "|".join(r[k] for k in HIDE_DIMENSIONS)


# The owner's rule for a code from every payer (the owner's decision of 1 Dec 2026: "Just ignore all the 77600s. We are not
# supposed to chase any of those."): a hide rule whose payer is '*' (ANY_PAYER) and that names its codes, one or a comma
# list, and nothing else. A rule for every payer by a reason, a modifier or a code family alone would let go far more than
# the owner looked at, so it is never one (code_rule_ok). It covers the money the practice would chase on those codes from
# any payer: an item whose money is wholly on them (code_rule_covers). A claim's item that holds them among other lines
# keeps the other lines' money: the analysis leaves the rule's lines out of its amount (evidence 'not_pursued', remitwatch.
# detect). Money owed back is never the rule's: a credit balance to refund, an 835 payment EMA never posted, an item whose
# next step is a refund or a posting (states.SKIN_OWE_RULES, kept here as a copy: states imports this module).
ANY_PAYER = "*"
OWED_BACK_SIGNALS = frozenset({"CREDIT_BALANCE", "REMIT_NOT_POSTED"})
OWED_BACK_RULES = frozenset({"credit_refund", "credit_unposted_takeback", "credit_posting_gap", "possible_overpayment", "post_payment",
                             "patient_paid_co", "overpaid_wait", "overpaid_refund", "patient_side_credit", "insurer_has_to_ask"})
# an item about one code that names it nowhere else (a payer's G2211 denials, counted per year)
SIGNAL_CODES = {"G2211_DENIED": "G2211"}
_CODE_SHAPE = re.compile(r"[A-Z0-9]{3,7}")


def every_payer(rule: Mapping) -> bool:
    """Whether a hide rule is for every payer (the owner's rule for a code)."""
    return str(rule.get("payer_group") or "").strip() == ANY_PAYER


def rule_codes(rule: Mapping) -> frozenset[str]:
    """The codes a rule names: one or a comma list. Empty for any code ('*') or a code family ('@...')."""
    code = str(rule.get("code") or "").strip()
    if not code or code == "*" or code.startswith("@"):
        return frozenset()
    return frozenset(c.strip().upper() for c in code.split(",") if _CODE_SHAPE.fullmatch(c.strip().upper()))


def code_rule_ok(rule: Mapping) -> bool:
    """A rule for every payer as the owner may make one: it names its codes and narrows nothing else (any reason, modifier
    and payer's reason code)."""
    r = hide_rule(**{k: rule.get(k) for k in HIDE_DIMENSIONS})
    return every_payer(r) and bool(rule_codes(r)) and r["signal"] == "*" and r["modifier"] == "*" and r["reason"] == "*"


def listed_codes(item: Mapping) -> frozenset[str]:
    """The codes an item that is not one line lists as its money, from its evidence: a claim's codes and lines (a claim's
    procedure_code names one of them only), a pattern's per-code table, a reason's codes EMA posts as contractual. Empty
    when its evidence lists none."""
    ev = _ev(item)
    ev = ev if isinstance(ev, dict) else {}
    got: set[str] = set()
    codes = ev.get("codes")
    if isinstance(codes, (list, dict)):
        got |= {str(c).upper() for c in codes}
    for key in ("unpaid", "lines"):
        rows = ev.get(key)
        if isinstance(rows, list):
            got |= {str(x[0]).upper() for x in rows if isinstance(x, (list, tuple)) and x and isinstance(x[0], str)}
    if not got and isinstance(ev.get("top_codes"), list):
        got |= {str(x[0]).upper() for x in ev["top_codes"] if isinstance(x, (list, tuple)) and x}
    return frozenset(c for c in got if _CODE_SHAPE.fullmatch(c))


def code_rule_covers(rule: Mapping, item: Mapping) -> bool:
    """Whether the owner's rule for a code from every payer covers an item: its money is wholly on the rule's codes and is
    money the practice would chase. A line is on a code when the code it was billed under, answered under or billed as is
    one of them (_item_codes, as a payer's rule reads it); an item that lists its services (a claim, a pattern) when every
    code it lists is; an item about one code that lists none (a contract question on a code) by that code. Never money owed
    back (OWED_BACK_SIGNALS, OWED_BACK_RULES), never an item about no code."""
    if not code_rule_ok(rule):
        return False
    codes = rule_codes(rule)
    if item.get("signal") in OWED_BACK_SIGNALS or str(item.get("state_rule") or "") in OWED_BACK_RULES:
        return False
    if item.get("line_key"):
        return bool(_item_codes(item) & codes)
    listed = listed_codes(item)
    if listed:
        return listed <= codes
    own = {SIGNAL_CODES[item["signal"]]} if item.get("signal") in SIGNAL_CODES else _item_codes(item)
    return bool(own) and own <= codes


def _reason_code(v: str) -> tuple[str, str]:
    m = re.match(r"^(CO|PR|OA|PI|CR)-?(.+)$", v or "")
    return (m.group(1), m.group(2)) if m else ("", v or "")


def _item_codes(item: Mapping) -> set[str]:
    return {str(c).upper() for c in (item.get("procedure_code"), item.get("original_procedure_code"), item.get("billed_code")) if c}


def _item_mods(item: Mapping) -> set[str]:
    m = item.get("modifiers")
    if isinstance(m, (list, tuple)):
        return {str(x).upper() for x in m if x}
    return {x.strip().upper() for x in str(m or "").split(",") if x.strip()}


def hide_match(rule: Mapping, item: Mapping) -> bool:
    """Whether a hide rule covers an item (a finding dict or a findings row): same payer group, and each dimension the
    rule names. Never an unanswered claim (NO_ANSWER, REJECTED_PRE_PAYER: money nobody has asked for yet)."""
    r = hide_rule(**{k: rule.get(k) for k in HIDE_DIMENSIONS})
    if every_payer(r):
        return code_rule_covers(r, item)        # the owner's rule for a code: its own test, whatever the item's signal
    if item.get("signal") in ("NO_ANSWER", "REJECTED_PRE_PAYER") or not r["payer_group"]:
        return False
    if (item.get("payer_group") or "") != r["payer_group"]:
        return False
    if r["signal"] != "*" and (item.get("signal") or "").upper() != r["signal"]:
        return False
    if r["code"] != "*":
        if r["code"].startswith("@"):
            # a code family is the family of the code the payer answered (the row's code_category), as hide_sql reads it:
            # a line answered under another code (an NDC for a J code) is not hidden by its billed code's family
            fam = r["code"][1:]
            if (item.get("code_category") or code_category(item.get("procedure_code"))) != fam:
                return False
        elif not (_item_codes(item) & {c.strip() for c in r["code"].split(",") if c.strip()}):
            return False
    if r["modifier"] != "*":
        mods = _item_mods(item)
        if (r["modifier"] == "none" and mods) or (r["modifier"] != "none" and r["modifier"] not in mods):
            return False
    if r["reason"] != "*":
        grp, code = _reason_code(r["reason"])
        if (item.get("carc") or "").upper() != code:
            return False
        own_grp = (item.get("carc_group") or _ev(item).get("carc_group") or "").upper()
        if grp and own_grp and own_grp != grp:
            return False
    return True


def hide_sql(rule: Mapping, alias: str = "f") -> tuple[str, list]:
    """The SQL condition (and its parameters) for the findings rows a hide rule covers, for actions._hide_matching:
    one condition on the row's own columns, no subquery. A code family compares code_category, the family of the code
    the payer answered, as hide_match does: the two cover exactly the same rows. A rule for every payer is not one condition
    (what a claim's evidence lists decides it): it is matched in Python (actions.code_rule_rows), and asking for its SQL is
    a mistake that must not pass silently."""
    r = hide_rule(**{k: rule.get(k) for k in HIDE_DIMENSIONS})
    if every_payer(r):
        raise ValueError("a rule for every payer is matched by code_rule_covers (actions.code_rule_rows), never by SQL alone")
    a = alias
    cond, params = [f"{a}.payer_group = ?", f"{a}.signal NOT IN ('NO_ANSWER', 'REJECTED_PRE_PAYER')"], [r["payer_group"]]
    if r["signal"] != "*":
        cond.append(f"{a}.signal = ?")
        params.append(r["signal"])
    if r["code"] != "*":
        if r["code"].startswith("@"):
            cond.append(f"{a}.code_category = ?")
            params.append(r["code"][1:])
        else:
            codes = [c.strip() for c in r["code"].split(",") if c.strip()]
            q = ",".join("?" * len(codes))
            cond.append(f"({a}.procedure_code IN ({q}) OR {a}.original_procedure_code IN ({q}) OR {a}.billed_code IN ({q}))")
            params += codes * 3
    if r["modifier"] != "*":
        if r["modifier"] == "none":
            cond.append(f"COALESCE({a}.modifiers, '') = ''")
        else:
            cond.append(f"(',' || REPLACE(COALESCE({a}.modifiers, ''), ' ', '') || ',') LIKE ?")
            params.append(f"%,{r['modifier']},%")
    if r["reason"] != "*":
        cond.append(f"{a}.carc = ?")
        params.append(_reason_code(r["reason"])[1])
    return " AND ".join(cond), params


def read_hide_rules(conn: sqlite3.Connection) -> list[dict]:
    """The hide rules in force from the store's hide_rules table, at whatever grain its columns hold (payer x signal
    today; code, modifier and reason once the wiring adds them)."""
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='hide_rules'").fetchone():
        return []
    cols = [r[1] for r in conn.execute("PRAGMA table_info(hide_rules)")]
    want = [c for c in ("payer_group", "signal", "code", "modifier", "reason", "note", "at") if c in cols]
    where = "WHERE removed_at IS NULL" if "removed_at" in cols else ""
    return [hide_rule(**dict(zip(want, r))) for r in conn.execute(f"SELECT {', '.join(want)} FROM hide_rules {where}")]


def hide_matches(conn: sqlite3.Connection, items: Iterable[Mapping], *, rules: Sequence[Mapping] | None = None) -> list[dict]:
    """The open items each hide rule covers (the first rule that covers an item names it)."""
    rules = list(rules) if rules is not None else read_hide_rules(conn)
    if not rules:
        return []
    canon = [(hide_rule(**{k: r.get(k) for k in HIDE_DIMENSIONS}), r) for r in rules]
    out = []
    for f in items:
        if not _is_open(f):
            continue
        for c, raw in canon:
            if hide_match(c, f):
                out.append(_act("hide_match", R_HIDE, f, "proven", [], hide_rule=c, hide_key=hide_key(c), note=raw.get("note")))
                break
    return out


def hide_patterns(items: Iterable[Mapping], *, min_items: int = 1) -> list[dict]:
    """The patterns a person can decide on, at the hide grain (payer group x code x modifier x reason), with how many items
    each has open, their dollars, and how many of all its zero-paid items (open and closed) the archive later saw paid:
    the column the owner reads before accepting a pattern (amendment 8.2)."""
    pat: dict[tuple, dict] = {}
    for f in items:
        if not f.get("line_key") or (f.get("paid_cents") or 0) > 0 or f.get("category") not in ("denial", "bundling"):
            continue
        mods = sorted(_item_mods(f) & {"25", "57", "24", "59", "XS", "XE", "XU", "XP", "76", "79"})
        key = (f.get("payer_group") or "", f.get("billed_code") or f.get("procedure_code") or "", mods[0] if mods else "none", f.get("carc") or "")
        p = pat.setdefault(key, {"payer_group": key[0], "code": key[1], "modifier": key[2], "reason": key[3], "open": 0, "open_cents": 0,
                                 "all": 0, "paid_later": 0})
        p["all"] += 1
        if f.get("auto_status"):
            p["paid_later"] += 1
        else:
            p["open"] += 1
            p["open_cents"] += f.get("shortfall_cents") or 0
    out = [dict(p, share_paid_later=round(p["paid_later"] / p["all"], 3) if p["all"] else None) for p in pat.values() if p["open"] >= min_items]
    return sorted(out, key=lambda p: (-p["open_cents"], -p["open"], p["payer_group"], p["code"]))


# ---------------------------------------------------------------------------------- 10. drugs and skin substitutes
DRUG_FAMILIES = ("drug", "skin_substitute")


def drug_rates(conn: sqlite3.Connection, codes: Iterable[str]) -> dict[tuple, list[tuple[float, str]]]:
    """(payer group, code) -> [(allowed per unit, date of service)] over every primary payment of these codes in the
    archive (paid and allowed above $0). A payment for part of a line is left out: a payer that splits a line into pieces
    (the amount paid before as B13, the new payment) repeats the full units on each piece, so a piece's charge per unit is
    far below the practice's fee for the code that year (under half its median). One pass over the lines of these codes."""
    codes = sorted({c for c in codes if c})
    out: dict[tuple, list[tuple[float, str]]] = defaultdict(list)
    if not codes:
        return out
    conn.execute("DROP TABLE IF EXISTS temp.b2_codes")
    conn.execute("CREATE TEMP TABLE b2_codes (code TEXT PRIMARY KEY)")
    rows = []
    try:
        conn.executemany("INSERT OR IGNORE INTO temp.b2_codes VALUES (?)", [(c,) for c in codes])
        for code, payer, cfi, allowed, charge, units, ounits, day in conn.execute(
                """SELECT l.procedure_code, t.payer_name, c.claim_filing_indicator, l.allowed_cents, l.charge_cents, l.paid_units,
                          l.original_units, substr(COALESCE(l.service_date, l.payment_date, t.payment_date), 1, 10)
                   FROM lines l JOIN claims c ON c.claim_key = l.claim_key JOIN transactions t ON t.transaction_key = l.transaction_key
                   WHERE l.procedure_code IN (SELECT code FROM temp.b2_codes) AND COALESCE(t.superseded, 0) = 0
                     AND l.claim_status_code IN ('1', '19') AND l.paid_cents > 0 AND l.allowed_cents > 0"""):
            u = abs(units or ounits or 1) or 1
            rows.append((payer_group_kind(payer, cfi)[0], code, day or "", allowed / u, (charge or 0) / u))
    finally:
        conn.execute("DROP TABLE IF EXISTS temp.b2_codes")
    fee: dict[tuple, list[float]] = defaultdict(list)
    for _g, code, day, _a, c in rows:
        if c > 0:
            fee[(code, day[:4])].append(c)
    typical = {k: median(v) for k, v in fee.items()}
    for grp, code, day, per, c in rows:
        if c > 0 and c < 0.5 * typical.get((code, day[:4]), 0):
            continue                # a piece of a split line
        out[(grp, code)].append((per, day))
    return out


def _quarter(day: str) -> str:
    """'2025-Q3' for a date of service in July to September 2025; '' when the date has no month."""
    if len(day) >= 7 and day[:4].isdigit() and day[5:7].isdigit() and 1 <= int(day[5:7]) <= 12:
        return f"{day[:4]}-Q{(int(day[5:7]) - 1) // 3 + 1}"
    return ""


def _drug_rate(points: Sequence[tuple[float, str]], dos: str, min_lines: int) -> tuple[float, list[float], str] | None:
    """The payer's median allowed per unit in the quarter of the item's date of service (drug and skin-substitute prices
    move each quarter), else its year, else the years next to it: the first with `min_lines` paid lines."""
    year = (dos or "")[:4]
    if not year.isdigit():
        vals = [p for p, _d in points]
        return (median(vals), vals, "all years") if len(vals) >= min_lines else None
    q = _quarter(dos or "")
    steps = [((lambda d: _quarter(d) == q), q.replace("-Q", " quarter "))] if q else []
    near = {str(int(year) - 1), year, str(int(year) + 1)}
    steps += [((lambda d: d[:4] == year), year), ((lambda d: d[:4] in near), f"{int(year) - 1} to {int(year) + 1}")]
    for keep, label in steps:
        vals = [p for p, d in points if keep(d)]
        if len(vals) >= min_lines:
            return median(vals), vals, label
    return None


def _own_line_price(a: "Ans", arch: "Archive") -> tuple[float, "Ans"] | None:
    """The payer's own price for this very line: its newest payment of the service as primary (standing, or taken back
    since) for the whole line, as allowed per unit; a payment of a line billed at the item's own charge comes first. The
    most exact baseline there is, where the payer paid the line once."""
    paid = [x for x in arch.answers_of(a) if x.line_key != a.line_key and _same_payer(x, a) and x.status in PRIMARY_STATUSES
            and (x.paid or 0) > 0 and (x.allowed or 0) > 0 and not x.piece()
            and (x.charge or 0) >= (a.charge or 0) - 100]
    if not paid:
        return None
    exact = [x for x in paid if abs((x.charge or 0) - (a.charge or 0)) <= 100]
    x = (exact or paid)[-1]
    return (x.allowed or 0) / x.billed_units, x


def drug_expected(conn: sqlite3.Connection, items: Iterable[Mapping], *, archive: Archive | None = None,
                  standing: Mapping[str, int] | None = None, min_lines: int = MIN_DRUG_LINES,
                  rates: Mapping[tuple, list] | None = None) -> list[dict]:
    """A fair expected amount for open drug and skin-substitute items that have none (their units keep them out of every
    baseline, so they are valued at $0): the same payer group's own median allowed per unit for the code, over its primary
    payments in the item's service year (else the years next to it, at least `min_lines` lines), times the units the item
    billed. Where the payer paid this very line before (a payment it took back since, or one that stands), its own price
    for the line comes first; a rate is read for the quarter of the date of service when that quarter has `min_lines`
    paid lines (drug and skin-substitute prices move each quarter). A whole-claim denial gets it for each drug code it
    lists unpaid. No such payments: no amount (never a guess).
    One service is valued once: a restatement piece, a line the payer restated as paid before (B13), a duplicate copy's
    denial (18, B13: _copy_denial) and a wrong-payer denial (109, 22, B11, ...) of a service another payer has answered
    get none, and of several open items on one billed line of a service only the payer's newest answer is valued."""
    items = list(items)
    want = []
    for f in items:
        if not _is_open(f) or (f.get("expected_cents") or 0) > 0:
            continue
        if f.get("line_key"):
            if any(code_category(c) in DRUG_FAMILIES for c in _item_codes(f)):
                want.append(f)
        elif f.get("claim_key") and any(code_category(p[0]) in DRUG_FAMILIES for p in _ev(f).get("unpaid") or []
                                        if isinstance(p, (list, tuple)) and p):
            want.append(f)
    if not want:
        return []
    own = archive is None
    arch = archive or load_archive(conn, want, standing=standing)
    try:
        return _drug_actions(conn, want, arch, rates, min_lines)
    finally:
        if own:
            arch.release()


def _drug_actions(conn: sqlite3.Connection, want: list, arch: Archive, rates: Mapping[tuple, list] | None, min_lines: int) -> list[dict]:
    codes = {c for f in want for c in _item_codes(f)} | {p[0] for f in want for p in _ev(f).get("unpaid") or [] if isinstance(p, (list, tuple)) and p}
    table = rates if rates is not None else drug_rates(conn, [c for c in codes if code_category(c) in DRUG_FAMILIES])
    listed: Counter = Counter()             # the open listings of each service among these items
    for f in want:
        a = arch.lines.get(f.get("line_key")) if f.get("line_key") else None
        if a is not None and a.dos:
            listed[(a.bill, a.billed_code, a.dos)] += 1

    def passed_over(a: Ans | None) -> bool:
        """A listing that carries no value of its own: a restatement piece (rule 1); a duplicate copy's denial while
        another listing or a standing answer carries the service (a copy that is the service's only live answer, its
        payment taken back, is valued); a wrong payer's 'not our claim' once another payer has answered the service."""
        if a is None:
            return False
        if a.piece() or a.restated_cents():
            return True
        if _copy_denial(a) and (listed[(a.bill, a.billed_code, a.dos)] > 1 or any(
                x.line_key != a.line_key and x.standing > 0 for x in arch.answers_of(a))):
            return True
        rs = a.denial_reasons()
        return bool(a.dos and rs and all(r in WRONG_PAYER_CARCS for _g, r, _c in rs) and any(
            x.line_key != a.line_key and x.status != REVERSAL_STATUS and not _same_payer_loose(x, a) for x in arch.answers_of(a)))

    # one valued item per billed line of a service, among the listings that carry a value: the payer's newest answer of
    # it (two answers of the line on one remittance, two submissions the payer answered together: the one billing more
    # units, the fuller version)
    newest: dict[tuple, tuple] = {}
    for f in want:
        a = arch.lines.get(f.get("line_key")) if f.get("line_key") else None
        if a is not None and a.dos and not passed_over(a):
            k = (a.bill, a.billed_code, a.dos, _line_identity(a, arch))
            rank = (a.paid_on or "", a.trace or "", a.billed_units, f.get("finding_id") or "")
            if k not in newest or rank > newest[k][0]:
                newest[k] = (rank, f.get("finding_id"))
    out = []
    for f in want:
        grp = f.get("payer_group") or ""
        parts = []          # (code, units, per unit, lines, years label, values)
        own = None
        if f.get("line_key"):
            a = arch.lines.get(f["line_key"])
            if passed_over(a):
                continue                    # valued on the service's own answer, or a restatement (rule 1)
            if a is not None and a.dos:
                if newest.get((a.bill, a.billed_code, a.dos, _line_identity(a, arch)), (None, f.get("finding_id")))[1] != f.get("finding_id"):
                    continue                # an older listing of the same billed line: the newest one carries its value
            code = next((c for c in (f.get("billed_code"), f.get("original_procedure_code"), f.get("procedure_code"))
                         if c and code_category(c) in DRUG_FAMILIES), None)
            units = a.billed_units if a else 1
            own = _own_line_price(a, arch) if a is not None and code else None
            # an unlisted drug code (J3490) can be any drug: only the payer's own price for this very line values it
            pick = _drug_rate(table.get((grp, code), []), f.get("service_date") or "", min_lines) \
                if code and not own and not is_unlisted(code) else None
            if own:
                parts.append((code, units, own[0], 1, "own", [own[0]]))
            elif pick:
                parts.append((code, units, pick[0], len(pick[1]), pick[2], pick[1]))
        else:
            cl = arch.claims.get(f.get("claim_key"))
            for code, dos in [tuple(p) for p in _ev(f).get("unpaid") or [] if isinstance(p, (list, tuple)) and len(p) == 2]:
                if code_category(code) not in DRUG_FAMILIES or is_unlisted(code):
                    continue
                units = sum(x.billed_units for x in (cl.lines if cl else []) if x.code == code and x.dos == dos) or 1
                pick = _drug_rate(table.get((grp, code), []), dos or f.get("service_date") or "", min_lines)
                if pick:
                    parts.append((code, units, pick[0], len(pick[1]), pick[2], pick[1]))
        if not parts:
            continue
        added = int(round(sum(u * p for _c, u, p, _n, _y, _v in parts)))
        charge = f.get("charge_cents") or 0
        if f.get("line_key") and charge > 0:
            added = min(added, charge)          # a payer allows the lesser of the charge and its rate
        if added <= 0:
            continue
        expected = (f.get("expected_cents") or 0) + added
        paid = f.get("allowed_cents") or 0 if f.get("line_key") else 0
        shortfall = max(expected - paid, 0)
        own_text = None
        if own:
            x = own[1]
            own_text = (x.payer_name or grp, x.paid_on, (x.standing or 0) <= 0)

        def says(c, u, p, n, y, v):
            if y == "own":
                return (f"{own_text[0]}'s own allowed amount for this line, {_usd(p)} a unit on its payment of {own_text[1]}"
                        + (" (taken back since)" if own_text[2] else "") + f", times {u:g} units billed")
            return (f"{grp}'s own median allowed for {c} in {y}: {_usd(p)} a unit on {n} paid lines "
                    f"({_usd(min(v))} to {_usd(max(v))}), times {u:g} units billed")
        basis = "; ".join(says(*part) for part in parts)
        proof = [{"date": own_text[1] if y == "own" else None, "source": "835", "kind": "baseline", "payer": grp,
                  "amount_cents": int(round(p)), "codes": [{"code": c, "meaning": code_category(c).replace("_", " ")}],
                  "decisive": True,
                  "text": (f"{grp} allowed this line at {_usd(p)} a unit" if y == "own" else
                           f"{grp} allowed {c} at a median of {_usd(p)} a unit on {n} paid lines ({y})")}
                 for c, u, p, n, y, v in parts]
        out.append(_act("expected_cents", R_DRUG, f, "proven", proof, expected_cents=expected, shortfall_cents=shortfall, basis=basis,
                        added_cents=added))
    return out


# ----------------------------------------------------------------------------------------------- the combined plan
RULE_FUNCS: dict[str, Callable] = {
    R_SAME_DAY: same_day_answers, R_TOPPED_UP: short_pay_topped_up, R_UNITS: units_split, R_PAID_BEFORE: same_payer_paid_before,
    R_OTHER_PAYER: other_payer_paid_first, R_SECOND: second_payer_share, R_FOLD: fold_repeat_denials, R_PR: pr_group_denials,
    R_DRUG: drug_expected, R_HIDE: hide_matches,
}


def evaluate(conn: sqlite3.Connection, items: Iterable[Mapping], *, standing: Mapping[str, int] | None = None,
             rate: Callable[..., Any] | None = None, rules: Iterable[str] | None = None,
             hide_rules: Sequence[Mapping] | None = None, worked: set[str] | None = None, dropped: Iterable[str] = (),
             second_plans: Container[str] = (), let_go: Mapping[str, str] | None = None) -> dict:
    """Run the rules on the run's items and settle what happens to each:
      - one primary action per item, by PRECEDENCE (a closure the archive proves, then the payer's replacement of the
        item's answer, then what happened before it, then the size of what is left);
      - fold_into for repeat listings (rule 7), for answers the payer replaced (rule 5) and for older listings of a
        service rule 8 raises an item for, unless the item closes; a fold into an item that itself folds goes on to the
        item that carries it;
      - never a fold of an item a person worked (worked_ids, read once here for every rule): rules 5 and 7 keep it listed
        as 'replaced', the newer answer named on it; rule 8 leaves it;
      - expected_cents (rule 10) and hide_match (rule 9) for items that stay;
      - raise_item (rule 8) for lines no item lists.
    The archive is read once, for the items' bills and the bills of the lines rule 8 looks at, and released before this
    returns (the actions hold no reference to it). `dropped`: the items the save will not make (hook_archive_rules). `second_plans`: load_archive's.
    `let_go`: the items this run made none of, with why (Detector.retired).
    Returns {'actions': [...] (what to apply, in order), 'by_rule': {rule: [actions each rule returned]}, 'summary':
    {rule: {action: count}}}."""
    items = [f for f in items]
    wanted = [r for r in RULES if rules is None or r in set(rules)]
    claim_items = [f for f in items if _is_open(f) and (f.get("line_key") or f.get("claim_key"))]
    cand = _pr_candidates(conn, {f.get("line_key") for f in items if f.get("line_key")}) if R_PR in wanted else {}
    if worked is None:
        worked = worked_ids(conn, [f["finding_id"] for f in claim_items if f.get("finding_id")])
    arch = load_archive(conn, claim_items, standing=standing, line_keys=cand, second_plans=second_plans)
    by_rule: dict[str, list[dict]] = {}
    try:
        for r in wanted:
            if r == R_HIDE:
                continue
            fn = RULE_FUNCS[r]
            if r == R_PR:
                by_rule[r] = fn(conn, items, archive=arch, standing=standing, rate=rate, worked=worked, candidates=cand)
            elif r == R_FOLD:
                by_rule[r] = fn(conn, items, archive=arch, standing=standing, worked=worked)
            elif r in (R_PAID_BEFORE, R_TOPPED_UP):
                by_rule[r] = fn(conn, items, archive=arch, standing=standing, dropped=set(dropped))
            elif r == R_SAME_DAY:
                by_rule[r] = fn(conn, items, archive=arch, standing=standing, let_go=let_go)
            else:
                by_rule[r] = fn(conn, items, archive=arch, standing=standing)
    finally:
        arch.release()
    by_id = {f.get("finding_id"): f for f in items if f.get("finding_id")}
    primary: dict[str, dict] = {}
    order = {k: i for i, k in enumerate(PRECEDENCE)}

    def rank(act: dict) -> tuple:
        # closures and the payer's own replacement of the answer first; then what happened before the answer, a 'proven'
        # reading ahead of a 'likely' one (Medicare paid as primary outranks a Medigap's own secondary payment)
        i = order[(act["rule"], act["action"])]
        return (0 if i <= order[(R_SAME_DAY, "reclassify")] else 1, 0 if act.get("strength") == "proven" else 1, i)
    for r, acts in by_rule.items():
        for act in acts:
            k = (r, act["action"])
            if act.get("finding_id") and k in order:
                cur = primary.get(act["finding_id"])
                if cur is None or rank(act) < rank(cur):
                    primary[act["finding_id"]] = act
    # a person's work is never folded away: the payer's new answer is named on the worked item, which stays listed, and that answer's own
    # item waits under it (rule 7 pairs them, unit for unit: an appeal is mostly turned down by a reversal and a new refusal)
    paired = {a["finding_id"]: {k: a[k] for k in ("holds", "noted") if a.get(k)} for a in by_rule.get(R_FOLD, ()) if a["action"] == "reclassify"}
    for fid, act in list(primary.items()):
        if act["action"] == "fold_into" and fid in worked:
            f = by_id.get(fid) or {"finding_id": fid}
            pair = paired.get(fid) or {}
            primary[fid] = _reclass(act["rule"], f, "replaced", "Replaced by a new answer",
                                    act.get("note", "") + _kept_words(pair.get("holds"), bool(pair.get("noted")), "the payer's new answer"),
                                    None, "work_now", act["proof"], act.get("strength") or "proven",
                                    new_item=pair.get("holds") or act.get("into"), **pair)
    closed = {fid for fid, a in primary.items() if a["action"] == "close_with_proof"}
    folds: dict[str, dict] = {fid: a for fid, a in primary.items() if a["action"] == "fold_into"}
    for act in [a for a in by_rule.get(R_FOLD, []) + by_rule.get(R_PR, []) if a["action"] == "fold_into"]:
        fid = act["finding_id"]
        if fid in closed or fid in folds or fid in worked:
            continue
        cur = primary.get(fid)
        if cur is not None and cur["action"] == "reclassify":
            act = dict(act, folded=dict(act.get("folded") or {}, reclass=cur.get("reclass"), label=cur.get("label")))
        folds[fid] = act
    # a fold into an item that folds itself goes on to its carrier; a fold into a closed item stays a fold (it disappears into
    # the closed carrier's evidence)
    def carrier(fid: str, seen: set) -> str:
        nxt = folds.get(fid)
        if nxt is None or fid in seen:
            return fid
        seen.add(fid)
        return carrier(nxt["into"], seen)
    for fid in list(folds):
        if carrier(folds[fid]["into"], {fid}) == fid:
            del folds[fid]              # a cycle: keep the item
    # (only then the chains: one that led into a cycle goes on to the item kept. An answer the payer reversed and gave again as a copy's
    # refusal is such a cycle; an older listing sent to the member that folds stayed on the list or not by the order of the ids)
    for fid, act in list(folds.items()):
        folds[fid] = dict(act, into=carrier(act["into"], {fid}))
    gone = closed | set(folds)
    actions: list[dict] = []
    for fid in sorted(primary):
        a = primary[fid]
        if a["action"] in ("close_with_proof", "reclassify") and fid not in folds:
            actions.append(a)
    actions += [folds[fid] for fid in sorted(folds)]
    for a in by_rule.get(R_DRUG, []):
        if a["finding_id"] in gone:
            continue
        cur = primary.get(a["finding_id"])
        if cur is not None and cur["action"] == "reclassify" and cur.get("shortfall_cents") is not None and cur.get("strength") == "proven":
            a = dict(a, shortfall_cents=cur["shortfall_cents"])        # the reclassification's size stands
        actions.append(a)
    actions += [a for a in by_rule.get(R_PR, []) if a["action"] == "leave_out"]
    raised = [a for a in by_rule.get(R_PR, []) if a["action"] == "raise_item"]
    actions += raised
    if R_HIDE in wanted:
        stay = [f for f in items if f.get("finding_id") not in gone]
        hides = hide_matches(conn, stay, rules=hide_rules)
        by_rule[R_HIDE] = hides
        actions += hides
    summary = {r: dict(Counter(a["action"] for a in acts)) for r, acts in by_rule.items()}
    summary["applied"] = dict(Counter(f"{a['rule']}:{a['action']}" for a in actions))
    return {"actions": actions, "by_rule": by_rule, "summary": summary}


# --------------------------------------------------------------------------------------------- applying to a Detector
def _det_rate(det) -> Callable[..., tuple[int, str] | None]:
    """The Detector's usual rate, for sizing what rule 8 raises. rate(payer_group, code, year) reads an office visit of an
    unknown provider tier; rate.by_line(claim_key, line_key, code) reads the line itself as detect.py sizes its own
    denials: Detector.expected_allowed for the line (its payer group, provider tier, place of service, year, rank), per
    unit, with Detector.billed_units. A Medicaid plan is sized only from its own rates (usual_rate's record, or its own
    agreeing amounts too few for one: Detector.own_amounts), never from Medicare's fee schedule or the cross-payer typical
    amount: then (None, why, units). A denial the plan put on the patient (own_only, the default: rule 8's patient-group
    reasons, a missing referral among them) is read as a copy marked `own_only`, the one line which the middle of five or
    more of the plan's own lines of the year sizes too, and on which the plan's own agreeing amounts of another year come
    before the middle of the year's own three or four (Detector._medicaid_other_year_first). Without them the middle of the
    one to four sizes it, of the year or of the nearest other year (Detector._few_middle, the owner's decision of 22 Dec
    2026: before that the item was listed at the full charge). A
    CO-147 line (own_only=False) keeps detection's order, the year's middle first, so with three or more of the year's
    lines that agree on no amount the gate refuses that middle and its size is not known: it is often a line the plan paid,
    priced without the contract, and another year's amounts would call it short where the year's own lines show the plan
    pays less (the merge review of 14 Dec 2026, L1). With two or fewer of the year's lines (no middle) own_amounts still
    takes the nearest other year's agreeing amounts for it, an older path left as it is, or the middle of the plan's five or
    more lines of the year beside it. A lookup that fails says so in
    the basis, is logged with its stack in the run's error log and is counted in rate.errors by its kind only (the hook's
    summary shows them). Both read the Detector's rates as it sizes a denial (Detector.denial_sizing: a rate record of lines
    that agree on no amount is no usual rate there)."""
    errors: list[str] = []
    sizing = getattr(det, "denial_sizing", None) or nullcontext

    def rate(group: str, code: str, year: str) -> tuple[int, str] | None:
        try:
            with sizing():
                cents, basis, _r = det.usual_rate({"payer_group": group, "year": year or "", "provider_tier": "unknown",
                                                   "pos_class": "office"}, code)
        except Exception as e:                  # counted and shown, never silent
            # in the run's error log with its stack; the summary names its kind only, never its message (which can hold a
            # value read from a file: the release review's amounts-7)
            runlog.caught(e, "archive_rules.det_rate")
            errors.append(f"usual_rate {type(e).__name__}")
            return None
        return (cents, basis) if cents else None

    def by_line(claim_key: str, line_key: str, code: str, own_only: bool = True) -> tuple[int | None, str, float] | None:
        line = next((x for x in det.lines_by_claim.get(claim_key, []) if x.get("line_key") == line_key), None)
        if line is None:
            return None
        if own_only and line.get("payer_kind") == "medicaid":
            # the gated denial, marked on a copy: the plan's own agreeing amounts of another year come before the middle of the
            # year's own few lines that do not agree (Detector._medicaid_other_year_first), and without them that middle sizes
            # it (Detector._few_middle, the owner's decision of 22 Dec 2026); every other denial of the plan, which no gate
            # reads, keeps the year's middle first (the merge review of 14 Dec 2026, B), and so does a CO-147 line
            # (own_only=False): often a paid line, which another year's amounts would call short where the year's own lines
            # show the plan pays less (L1)
            line = dict(line, own_only=True)
        try:
            with sizing():
                units = det.billed_units(line)
                cents, basis, own = det.usual_rate(line, code)
                if not cents:
                    return None, basis, units
                # the plan's own agreeing amounts, too few for a rate record, are its own money (the judge's reads of 11 Dec
                # 2026: a Medicaid plan's few new-patient visits, all allowed alike, left its missing-referral denial at the charge)
                mine = getattr(det, "own_amounts", None)
                if own is None and line.get("payer_kind") == "medicaid" and not (mine and mine(line, code)):
                    return None, (f"no rate of {line.get('payer_group')}'s own for {code} (a Medicaid plan is not sized from "
                                  f"another payer's rates; {basis} would be)"), units
                exp, basis = det.expected_allowed(line, code)
                return exp, basis, units
        except Exception as e:                  # counted and shown, never silent
            runlog.caught(e, "archive_rules.det_rate")
            errors.append(f"expected_allowed {type(e).__name__}")
            return None, f"no size: the rate lookup failed ({type(e).__name__})", 1
    rate.by_line = by_line
    # the lines the middle of the plan's few payments sizes (Detector._few_middle): what the plan itself allowed on the denied
    # line, below its charge, is the better figure (the review of release 3)
    rate.few_sized = lambda line_key: line_key in (getattr(det, "few_sized", None) or ())
    rate.errors = errors
    return rate


# The Detector's hook points (detect.py: hook_expected, hook_archive_rules, hook_fold; hook_hide is after save and
# calls hide_match through actions.apply_hide_rules). Each takes the Detector and returns what it applied.
def hook_expected(det) -> dict:
    """Detector.hook_expected, after the line and claim rules: rule 10, the payer's own price for drug and
    skin-substitute items that have no expected amount."""
    acts = drug_expected(det.conn, list(det.findings.values()), standing=getattr(det, "standing", None))
    return apply_actions(det, acts)


def _not_made(det) -> set[str]:
    """The run's short payment items the save will not make: new, and found past their due date (Detector.too_late, T-N4). An
    earlier answer's item never closes on one of them, or its money would be on no list."""
    late = {fid for fid, f in det.findings.items() if det.too_late(f)}
    if late:
        for part in _chunks(sorted(late)):
            late -= {r[0] for r in det.conn.execute(f"SELECT finding_id FROM findings WHERE finding_id IN ({','.join('?' * len(part))})", part)}
    return late


def _second_plans(det) -> Container[str]:
    """The answers the patients' second plans with an insurer gave (detect._two_plans_facts), or none where the detector has no such reading."""
    facts = getattr(det, "_two_plans_facts", None)
    return facts()["second"] if facts else ()


def hook_archive_rules(det) -> dict:
    """Detector.hook_archive_rules, between emit_second_rates and resolve_elsewhere (amendment 4.5 step 9: the archive
    branches first, before every EMA closure): rules 1 to 8 on the items still open. Closures with proof,
    reclassifications and raised items apply now; the folds wait for hook_fold (det.archive_folds, without their proof
    rows: the item that stays lists them in evidence['folded']), so the closures and EMA outcomes in between see every
    item. Returns the evaluation's summary with what was applied."""
    rules = [r for r in RULES if r not in (R_DRUG, R_HIDE)]
    rate = _det_rate(det)
    res = evaluate(det.conn, list(det.findings.values()), standing=getattr(det, "standing", None), rate=rate, rules=rules,
                   hide_rules=[], dropped=_not_made(det), second_plans=_second_plans(det), let_go=getattr(det, "retired", None))
    det.archive_folds = [dict(a, proof=[]) for a in res["actions"] if a["action"] == "fold_into"]
    res["summary"]["applied_counts"] = apply_actions(det, [a for a in res["actions"] if a["action"] != "fold_into"])
    if rate.errors:
        res["summary"]["rate_errors"] = rate.errors[:20]
    det.archive_summary = res["summary"]
    return res["summary"]


def hook_fold(det) -> dict:
    """Detector.hook_fold, before save: the folds hook_archive_rules found, for items still open whose carrier is still
    listed (an item closed in between keeps its own closure), and never an item a person worked (read again here: a
    status set while the run was going counts)."""
    pending = list(getattr(det, "archive_folds", None) or [])
    det.archive_folds = []
    worked = worked_ids(det.conn, [a.get("finding_id") for a in pending])
    folds = []
    for a in pending:
        f, into = det.findings.get(a.get("finding_id")), det.findings.get(a.get("into"))
        if f is None or into is None or f.get("auto_status") or a.get("finding_id") in worked:
            continue
        folds.append(a)
    return apply_actions(det, folds)


def _merge_evidence(f: dict, key: str, value: Any) -> None:
    ev = _ev(f)
    ev[key] = value
    f["evidence"] = json.dumps(ev, default=str)


ARCHIVE_RULE_KEYS = ("rule", "reclass", "label", "state_hint", "strength", "proof", "possible_overpayment_cents", "paid_by",
                     "units_billed", "units_paid", "patient_share_left_cents", "patient_share_cents", "prior_payer_cents",
                     "secondary_paid_cents", "taken_back_cents", "new_item", "held_by", "holds", "noted", "new_reason", "who_should_pay", "what_to_fix")


def _kept_proof(proof: Sequence[dict] | None) -> list[dict]:
    """The proof rows an item keeps in its evidence: every decisive row, and the first other row (the item's own answer,
    for context). The rest only repeats what the item's story shows."""
    rows = list(proof or [])
    keep = [r for r in rows if r.get("decisive")]
    rest = [r for r in rows if not r.get("decisive")]
    return keep + rest[:1]


def apply_actions(det, actions: Iterable[Mapping]) -> dict:
    """Apply evaluate()'s actions to a Detector's in-memory items before save (raised items first, so a fold can go into
    one):
      close_with_proof  Detector._mark_paid with the action's payment; not counted as a recovery where the money was paid
                        with the answer itself (counts_as_recovery False); the hint is cleared. A 'likely' closure never
                        closes an item (orchestrator decision 4): it stays listed with the reading as its hint, 'done' to
                        check first
      reclassify        the hint and evidence['archive_rule'] (reclass, label, state_hint, strength, proof); a 'proven'
                        reading sets the new size (shortfall_cents) and records the old one (size_before_cents); a 'likely'
                        one changes no dollars: its size waits in proposed_shortfall_cents until a person confirms it. The
                        signal and id stay, so the item keeps its history and its status
      fold_into         the item leaves the run; the carrier's evidence['folded'] lists it with its date and reason; where
                        the payer only reprocessed the same claim number, the carrier takes the earliest dispute deadline
                        (counted from the payer's first decision, C26)
      raise_item        Detector._emit on the line, then the hint and the rule's evidence
      leave_out         an answer that makes no item (another insurer had answered before it): an item made of it once leaves by that name
      expected_cents    expected_cents and shortfall_cents, with evidence['expected_basis']
      hide_match        nothing here: hides apply after save (actions.apply_hide_rules)
    Returns counts by action."""
    from .detect import _fid            # at call time: detect.py is loaded (it calls this), and this module never imports it at load
    acts = sorted(actions, key=lambda a: 0 if a["action"] == "raise_item" else 1)
    n: Counter = Counter()
    for act in acts:
        kind = act["action"]
        fid = act.get("finding_id")
        f = det.findings.get(fid) if fid else None
        if kind == "close_with_proof" and f is not None and not f.get("auto_status"):
            if act.get("strength") != "proven":
                f["hint"] = act.get("note")
                _merge_evidence(f, "archive_rule", {"rule": act["rule"], "action": kind, "reclass": "likely_paid", "label": "Likely paid: check first",
                                                    "hint": act.get("note"), "state_hint": "done", "strength": act.get("strength"),
                                                    "proof": _kept_proof(act.get("proof"))})
                n["likely_close_kept_open"] += 1
                continue
            det._mark_paid(f, act["paid_date"], act["paid_cents"], act["note"], dict(act["detail"]), counts=bool(act.get("counts_as_recovery")))
            if not act.get("counts_as_recovery"):
                f["recovered_cents"] = 0
            f["hint"] = None
            info = {k: act.get(k) for k in ("rule", "action", "strength", "possible_overpayment_cents") if act.get(k) is not None}
            info["proof"] = _kept_proof(act.get("proof"))
            _merge_evidence(f, "archive_rule", info)
            n[kind] += 1
        elif kind == "reclassify" and f is not None and not f.get("auto_status"):
            f["hint"] = act["hint"]
            # the rule's sentence is kept with its label: a state the reading decides shows it (remitwatch.states), whatever
            # a later step writes on the item's hint
            info = {k: act.get(k) for k in ARCHIVE_RULE_KEYS + ("hint",) if act.get(k) is not None}
            info["proof"] = _kept_proof(act.get("proof"))
            new = act.get("shortfall_cents")
            if new is not None and new != f.get("shortfall_cents"):
                if act.get("strength") == "proven":
                    info["size_before_cents"] = f.get("shortfall_cents")
                    f["shortfall_cents"] = new
                else:
                    info["proposed_shortfall_cents"] = new      # a likely reading changes no dollars until a person confirms it
            _merge_evidence(f, "archive_rule", info)
            if act.get("window_from") and hasattr(det, "window_from"):
                det.window_from(f, act["window_from"])
            if act.get("second_role"):
                # what the payer owes in the role it paid in, and what is left (the owner's decision 3): the item's state
                # and next step read it from here, as they read the settled-as-secondary closure's (detect.py). What arrived
                # (arrived_cents, dated) is kept with it as proof; the Results tab counts that payment as money returned on
                # the item, while recovered_cents stays a closure's amount (the save clears it on an item still open)
                _merge_evidence(f, "second_role", act["second_role"])
            n[kind] += 1
        elif kind == "leave_out" and f is None and hasattr(det, "_retire"):
            det._retire(fid, act["counter"])
        elif kind == "fold_into" and f is not None:
            into = det.findings.get(act["into"])
            if into is None:
                continue
            ev = _ev(into)
            folded = ev.get("folded") or []
            info = dict(act.get("folded") or {"finding_id": fid, "payment_date": f.get("payment_date"), "carc": f.get("carc"),
                                              "shortfall_cents": f.get("shortfall_cents"), "appeal_deadline": f.get("appeal_deadline"),
                                              "legal_deadline": f.get("legal_deadline")},
                        rule=act["rule"], signal=f.get("signal"), note=act.get("note"))
            folded.append(info)
            ev["folded"] = folded
            first = info.get("appeal_deadline")
            if info.get("same_claim_number") and first and first < (into.get("appeal_deadline") or "~"):
                # the payer only reprocessed the same claim number: its dispute window runs from the first decision (C26)
                legal = info.get("legal_deadline")
                # an appeal's item that keeps its payer's corrected-claim limit (states.legal_route) hands on its own
                # request's last day, never that limit: the carrier's appeal would read it as its own
                from .states import legal_route
                later, own = legal_route(f), legal_route(into)
                if later and later.get("process") == "corrected" and into.get("actionable") != "correct_and_resubmit":
                    legal = later.get("own_limit")
                legal = legal if legal and legal > first else None
                into["appeal_deadline"], into["legal_deadline"] = first, legal
                if own and own.get("process") == "corrected" and str(own["date"]) > (legal or first):
                    # the carrier's own corrected-claim limit counts from the date of service: an answer given again moves only
                    # the appeal's days, so that limit stays its last day, beside the appeal's own, the first answer's. Without
                    # it a claim that could still be corrected for months was closed as expired
                    ev["legal_route"] = dict(own, own_limit=legal)
                    into["legal_deadline"] = own["date"]
                into["deadline_basis"] = ((into.get("deadline_basis") or "").rstrip(". ") + ". " if into.get("deadline_basis") else "") + (
                    f"Counted from the payer's first decision of {info.get('payment_date')}: it reprocessed the same claim number later, "
                    "which does not start the window again")
                ev["first_decision_deadline"] = first
            into["evidence"] = json.dumps(ev, default=str)
            del det.findings[fid]
            n[kind] += 1
        elif kind == "raise_item":
            line = next((x for x in det.lines_by_claim.get(act["claim_key"], []) if x["line_key"] == act["line_key"]), None)
            if line is None:
                continue
            det._emit(act["signal"], act["category"], act["severity"], act["actionable"], act["title"], line, act["expected_cents"],
                      act["shortfall_cents"], act["carc"], act["rarc"], dict(act["evidence"], proof=_kept_proof(act["proof"])))
            new = det.findings.get(_fid(act["signal"], act["line_key"]))
            if new is not None:
                new["hint"] = act["hint"]
            n[kind] += 1
        elif kind == "expected_cents" and f is not None and not f.get("auto_status"):
            f["expected_cents"], f["shortfall_cents"] = act["expected_cents"], act["shortfall_cents"]
            _merge_evidence(f, "expected_basis", act["basis"])
            n[kind] += 1
    return dict(n)
