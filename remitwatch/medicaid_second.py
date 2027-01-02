"""What a Medicaid plan that comes second still owes of the share another insurer's payment left.

Medicaid pays last: up to its own price for the service, less what the first insurer paid, and its member is never billed. So until rules
2.29 such a share was only counted ("normally nothing"). The practice's own remittances say more (read on 1 Jan 2027): one plan paid its own
price less the first payment, to the cent, every time; others paid a share as often as not; and most of their refusals had one cause that no
biller can cure on a claim, a clinician who is not enrolled. So each plan is read by its own answers (left):

- it, or its state's own program, refuses this clinician's claims over enrollment (SignUps): no claim to send. It is the owner's enrollment
  question (DENIED_ENROLLMENT), and the share is counted apart, for a service the first insurer put wholly on the patient too;
- its price for the service is known, from what it paid as the only insurer or from a share it paid in part: what is left of that price
  after the first payment is asked for, and with nothing left there is no work;
- its price is not known, and it has paid next to none of the shares it answered (RARELY): counted, as before;
- else the share is billed as any second insurer's is, and every sentence says that less may come.

Rules only, from the rows one analysis holds. Never a plan's price under another plan's name, nor one of a catch-all group of many plans.
"""
from __future__ import annotations

import sqlite3
from collections import defaultdict
from typing import Any, Mapping, NamedTuple

FEW = 8                 # fewer answers than this say nothing of how often a plan pays; the newest so many say whether it takes a clinician
RARELY = 0.25           # a plan that paid something on fewer of them than this is not asked where its price is not known
CLOSE = 100             # a dollar: rounding
YEAR = 365              # days: what a program answered longer ago says nothing of a clinician's enrollment today
# the reasons a plan gives for its own price and for what the first insurer paid: nothing else was wrong with the claim
PRICE = frozenset({"45", "23", "94"})
LESS_PAID = "medicaid_less_paid"        # the evidence key of an item whose share stands beside the first insurer's payment


# the remarks that speak of the clinician alone: not linked to the practice, not enrolled with the state. N255 is about the claim: the practice's own
# specialty code is missing from it. Kentucky's program refuses with it, whatever reason stands beside it (B7, 45, 109) and with the remark that
# enrollment data is missing (N570), the claims Medicare forwards by itself, those of the clinicians it pays too
NOT_LINKED = frozenset({"N198", "N767"})
CLAIMS_OWN = "N255"


def of_the_clinician(signs: set) -> bool:
    """Whether a refusal with these signs of enrollment (answer_steps.ENROLLMENT_CARCS, ENROLLMENT_REMARKS) is about the clinician, and not about
    what the claim left out (1 Jan 2027: a program had refused 44 of a clinician's 51 claims so, and the next share it was asked for it paid)."""
    return bool(signs & (NOT_LINKED | {"208", "185"})) or bool(signs) and CLAIMS_OWN not in signs


class Left(NamedTuple):
    """What a plan can still be asked for: `why` names the counter that holds the share where nothing is (None: it is billed); `cents`
    what is left of the plan's own price, and `basis` how that price is known (None: not known); `odds`, how often it, or every Medicaid
    plan where it has too few answers of its own, paid such a share (the evidence's second_odds, which ranks the item)."""
    why: str | None
    cents: int | None = None
    basis: str | None = None
    odds: dict | None = None


class SignUps:
    """Which clinicians the Medicaid plans take claims of, by their own answers on the remittances on file, first insurer or second.

    `said`: (plan, NPI) -> [(day, whether it paid or priced the claim)], oldest first; an answer that says neither (a missing document, a
    referral, a claim without the practice's own specialty code: of_the_clinician) is left out. A Medicaid remittance gives the practice's own number in place of the clinician's, or none (Kentucky's always
    do), so the claim as we sent it says whose it was; a claim no file of ours holds is nobody's. A managed plan may pay only a clinician
    enrolled with the state's own program (42 CFR 438.602(b)), so that program's refusals speak for the state's other plans too: of ten
    clinicians, the plans of one state paid the two its program pays and no other."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        from .answer_steps import ENROLLMENT_CARCS, ENROLLMENT_REMARKS
        from .codes import payer_group_kind
        from .ema_reports import bill_of_claim
        self.bill_of = bill_of_claim
        self.sent, self.people = self._sent(conn)
        plans = {(n, cfi): g for n, cfi in conn.execute("SELECT DISTINCT payer_name, claim_filing_indicator FROM claims")
                 for g, kind in (payer_group_kind(n, cfi),) if kind == "medicaid"}
        names = sorted({n for n, _cfi in plans if n})
        mine = (f"SELECT c.claim_key FROM claims c JOIN transactions t ON t.transaction_key = c.transaction_key WHERE COALESCE(t.superseded, 0) = 0 "
                f"AND COALESCE(c.claim_status_code, '') <> '22' AND c.payer_name IN ({','.join('?' * len(names))})")
        claims = {ck: (plans[n, cfi], pcn, npi, str(on or "")[:10]) for ck, n, cfi, pcn, npi, on in conn.execute(
            "SELECT claim_key, payer_name, claim_filing_indicator, patient_control_number, rendering_provider_npi, payment_date FROM claims "
            f"WHERE claim_key IN ({mine})", names) if (n, cfi) in plans} if names else {}
        why: dict[str, set] = defaultdict(set)          # a line's key, or its claim's own -> its reasons
        signs: dict[str, set] = defaultdict(set)        # the same -> the reasons and remarks among them that speak of enrollment
        for ck, lk, g, rc in (conn.execute(f"SELECT claim_key, line_key, group_code, reason_code FROM adjustments WHERE amount_cents > 0 AND claim_key IN ({mine})",
                                           names) if claims else ()):
            why[lk or ck].add(rc)
            if rc in ENROLLMENT_CARCS and g != "PR":
                signs[lk or ck].add(rc)
        for ck, lk, code in conn.execute(f"SELECT claim_key, line_key, code FROM remarks WHERE claim_key IN ({mine})", names) if claims else ():
            if code in ENROLLMENT_REMARKS:
                signs[lk or ck].add(code)
        said: dict[tuple, list] = defaultdict(list)
        listed = set()
        for ck, lk, paid, npi in (conn.execute(f"SELECT claim_key, line_key, COALESCE(paid_cents, 0), rendering_provider_npi FROM lines WHERE claim_key IN ({mine})",
                                               names) if claims else ()):
            if ck in claims:
                listed.add(ck)
                self._answer(said, claims[ck], npi, paid, why[lk], signs[lk] | signs[ck])
        for ck, claim in claims.items():
            if ck not in listed:                        # a whole claim refused, with no service listed
                self._answer(said, claim, None, 0, why[ck], signs[ck])
        newest = max((on for rows in said.values() for on, _took in rows), default="")
        self.said = {k: sorted(x for x in rows if _days(x[0], newest) <= YEAR) for k, rows in said.items()}

    def _answer(self, said: dict, claim: tuple, npi: str | None, paid: int, why: set, signs: set) -> None:
        plan, pcn, its, on = claim
        who = self.who(pcn, npi or its)
        took = paid > 0 or bool(why) and why <= PRICE and not signs
        if who and on and (took or of_the_clinician(signs)):
            said[plan, who].append((on, took))

    def _sent(self, conn: sqlite3.Connection) -> tuple[dict[str, str], set[str]]:
        """({bill: the one clinician the practice's claims of it name}, every clinician its claims name)."""
        if "rendering_npi" not in {r[1] for r in conn.execute("PRAGMA table_info(claims_837)")}:
            return {}, set()
        named: dict[str, set] = defaultdict(set)
        for pcn, npi in conn.execute("SELECT patient_control_number, rendering_npi FROM claims_837 WHERE COALESCE(rendering_npi, '') <> ''"):
            named[self.bill_of(pcn) or ""].add(npi)
        return {bill: next(iter(npis)) for bill, npis in named.items() if len(npis) == 1}, {n for npis in named.values() for n in npis}

    def who(self, pcn: str | None, npi: str | None) -> str:
        """The clinician of an answer: the one on the claim as sent, else the one its remittance names, where that is a number our claims
        give a clinician and not the practice's own; '' where nobody is named."""
        return self.sent.get(self.bill_of(pcn) or "") or (npi if npi in self.people else "") or ""

    def _own(self, plan: str, who: str) -> list:
        """A plan's own answers to a clinician's claims; none of a catch-all group, whose answers are of many plans."""
        from .codes import shared_group
        return [] if shared_group(plan) else self.said.get((plan, who), [])

    def _turned(self, plan: str, who: str) -> bool:
        """Whether a program's newest FEW answers that speak of a clinician's enrollment are refusals, but for next to none."""
        rows = self._own(plan, who)[-FEW:]
        return bool(rows) and sum(took for _on, took in rows) < RARELY * len(rows)

    def refuses(self, plan: str, who: str, name: str | None = None) -> bool:
        """Whether `plan` (EMA's `name` for it, which may say its state) takes no claim of clinician `who`: it refuses them over enrollment;
        or it never paid or priced one of theirs, and its state's own program refuses them."""
        from . import codes
        if not who or self._turned(plan, who):
            return bool(who)
        home = f"Medicaid {codes.plan_state(None, name) or ''}"
        return (home != plan and codes.rule_kind(home) == "medicaid" and not any(took for _on, took in self._own(plan, who))
                and self._turned(home, who))


def _days(a: str, b: str) -> int:
    from datetime import date
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def _at(x: Mapping) -> str:
    return str(x.get("payment_date") or x.get("txn_payment_date") or "")[:10]


def _code(x: Mapping) -> str:
    return x.get("original_procedure_code") or x.get("procedure_code") or ""


def _units(det: Any, x: Mapping) -> float:
    return max(det.paid_units_of(x), 1)


def _place(x: Mapping, plan: str) -> tuple:
    """Where a plan's price holds: the code and the part of it billed (26, TC), the clinician's tier (a PA or an NP has a price of their
    own) and the setting."""
    from .codes import component_of
    return plan, x.get("procedure_code") or "", component_of(x.get("modifiers_list")), x.get("provider_tier") or "", x.get("pos_class") or "office"


def not_enrolled(det: Any, x: Mapping) -> bool:
    """Whether the plan refused line `x` because the clinician or the practice is not enrolled with it, or not linked."""
    from .answer_steps import ENROLLMENT_CARCS, ENROLLMENT_REMARKS
    said = {rc for g, rc, a in (*det.adj.get(x["line_key"], ()), *det.claim_adj.get(x["claim_key"], ())) if g != "PR" and (a or 0) > 0}
    remarks = {*det.rem.get(x["line_key"], ()), *det.claim_rem.get(x["claim_key"], ())}
    return bool(said & ENROLLMENT_CARCS or remarks & ENROLLMENT_REMARKS)


def _reasons(det: Any, x: Mapping) -> set[str]:
    return {rc for _g, rc, a in det.adj.get(x["line_key"], ()) if (a or 0) > 0}


class Record:
    """How every Medicaid plan answered such shares on the remittances of one run: `said` (plan, the first insurer's kind) -> [shares it
    answered, shares it paid something on], the refusals over enrollment left out; `exact` and `most`, by plan, code, part, tier and
    setting: its price of one unit as a share paid in part shows it (with its day), and the least a first insurer had paid where it found
    nothing left to pay; `past` (plan, the first insurer's kind) -> [shares its known price left nothing of, those it paid all the same];
    `ups`, the clinicians it takes claims of (SignUps)."""

    def __init__(self, det: Any) -> None:
        from .ema_reports import bill_of_claim
        self.ups = SignUps(det.conn)
        self.said: dict[tuple, list] = defaultdict(lambda: [0, 0])
        self.exact: dict[tuple, tuple] = {}
        self.most: dict[tuple, float] = {}
        self.past: dict[tuple, list] = defaultdict(lambda: [0, 0])
        answers: dict[tuple, list] = defaultdict(list)
        for x in det.lines:
            if x.get("payer_kind") == "medicaid" and x.get("claim_status_code") != "22" and x.get("service_date"):
                answers[bill_of_claim(x["patient_control_number"]), x["service_date"], _code(x)].append(x)
        for key, rows in answers.items():
            first = [x for x in det._snb_service_lines(key) if x.get("claim_status_code") in ("1", "19") and (det.standing.get(x["line_key"]) or 0) > 0
                     and x.get("payer_kind") not in ("medicaid", "supplement") and det._snb_share(x) > CLOSE]
            if first:
                self._beside(det, max(first, key=lambda x: (_at(x), x["line_key"])), len(first), rows)

    def _beside(self, det: Any, first: Mapping, lines: int, rows: list) -> None:
        """One service another insurer paid and left a share of, and the Medicaid plans' answers to it since."""
        had, share, kind = det.standing[first["line_key"]], det._snb_share(first), first.get("payer_kind")
        for plan in {x.get("payer_group") for x in rows}:
            told = [x for x in rows if x.get("payer_group") == plan and _at(x) >= _at(first)]
            paid = sum(det.standing.get(x["line_key"]) or 0 for x in told)
            if not told or not paid and not_enrolled(det, max(told, key=lambda x: (_at(x), x["line_key"]))):
                continue
            count = self.said[plan, kind]
            count[0] += 1
            count[1] += paid > 0
            if lines != 1 or len(told) != 1 or _units(det, told[0]) != _units(det, first):
                continue                        # (which answer is whose line is not known: it prices nothing)
            units, at = _units(det, first), _place(first, plan)
            price = det._snb_own_price(first, plan)
            if price and price[0] - had <= CLOSE:
                self.past[plan, kind][0] += 1
                self.past[plan, kind][1] += paid > 0
            reasons = _reasons(det, told[0])
            if 0 < paid < share - CLOSE:
                self.exact[at] = max(self.exact.get(at, ("", 0.0)), (_at(told[0]), (had + paid) / units))
            elif not paid and reasons and reasons <= PRICE:
                self.most[at] = min(self.most.get(at, float("inf")), had / units)


def record(det: Any) -> Record:
    """The run's record, read once."""
    got = det.__dict__.get("_medicaid_second")
    if got is None:
        got = det._medicaid_second = Record(det)
    return got


def _odds(rec: Record, plan: str, kind: str | None) -> dict | None:
    """How often a Medicaid plan paid something of the share an insurer of this kind left beside its payment: this plan's own record, else
    that of every one of them; None with too few answers of any (FEW)."""
    from .codes import shared_group
    own, paid = (0, 0) if shared_group(plan) else rec.said.get((plan, kind)) or (0, 0)
    every = [v for (_plan, k), v in rec.said.items() if k == kind]
    n, hits, level = (own, paid, "payer") if own >= FEW else (sum(v[0] for v in every), sum(v[1] for v in every), "medicaid")
    return {"own_n": own, "level": level, "n": n, "paid_n": hits, "rate": round(hits / n, 4), "by": "answers"} if n >= FEW else None


def _left_of_price(det: Any, rec: Record, x: Mapping, plan: str, more: int = 0) -> tuple[int | None, str | None]:
    """(what the plan's own price leaves after the first payment of line `x` and the `more` it paid since, at most the line's share, and
    how that price is known); (None, None) where it is not known. What it paid on a share like this one comes before what it pays as the
    only insurer."""
    paid = x["ema_paid_cents"] if "ema_paid_cents" in x else det.standing.get(x["line_key"])       # (EMA's own posting, where no remittance holds it)
    had, units, at = (paid or 0) + more, _units(det, x), _place(x, plan)
    if at in rec.exact:
        price, basis = int(round(rec.exact[at][1] * units)), f"what {plan} paid on another patient's share of this service shows its price"
    elif had / units >= rec.most.get(at, float("inf")):
        return 0, f"{plan} found nothing left to pay where the first insurer had paid as much"
    else:
        own = det._snb_own_price(x, plan)
        over = rec.past.get((plan, x.get("payer_kind"))) or [0, 0]
        if not own or (over[1] * 2 >= over[0] > 0 and own[0] - had <= CLOSE):
            return None, None                   # (a plan that pays such shares past its own price is not read by it)
        price, basis = own
    return max(0, min(det._snb_share(x), price - had)), basis


def turned_away(det: Any, x: Mapping, plan: str, name: str | None) -> bool:
    """Whether Medicaid plan `plan` (EMA's `name` for it) takes no claim of the clinician of the first insurer's line `x` (SignUps.refuses)."""
    ups = record(det).ups
    return ups.refuses(plan, ups.who(x.get("patient_control_number"), x.get("rendering_provider_npi")), name)


def medicaids_alone(conn: sqlite3.Connection, line_keys: list) -> str | None:
    """The Medicaid plan the first insurer's remittance of these lines sent the claim on to, where it also says that the patient is a Qualified
    Medicare Beneficiary (N781, N782, N783): Medicaid alone can owe such a share, whatever other insurer EMA lists."""
    from .ema_reports import medicaid_payer
    keys = [k for k in line_keys if k]
    for (name,) in conn.execute(f"""SELECT DISTINCT TRIM(cl.crossover_carrier_name) FROM lines l JOIN claims cl ON cl.claim_key = l.claim_key
                                    WHERE l.line_key IN ({",".join("?" * len(keys))}) AND TRIM(COALESCE(cl.crossover_carrier_name, '')) <> ''
                                      AND EXISTS (SELECT 1 FROM remarks r WHERE r.claim_key = cl.claim_key AND r.code IN ('N781', 'N782', 'N783'))""",
                                keys).fetchall() if keys else ():
        if medicaid_payer(conn, name):
            return name
    return None


def left(det: Any, mine: list, plan: str, since: int = 0) -> Left:
    """What Medicaid plan `plan` can still be asked for, beside the first insurer's payment, on lines `mine` of one service (`since`: what
    that insurer paid on the service since, on another claim). Whether it takes the clinician's claims at all is turned_away's."""
    from .codes import shared_group
    rec = record(det)
    odds = _odds(rec, plan, mine[0].get("payer_kind"))
    if not shared_group(plan):
        prices = [_left_of_price(det, rec, x, plan, 0 if i else since) for i, x in enumerate(mine)]
        if all(cents is not None for cents, _basis in prices):
            total = sum(cents for cents, _basis in prices)
            return Left("snb_medicaid_pays_nothing") if total <= CLOSE else Left(None, total, prices[0][1])
        if odds and odds["level"] == "payer" and odds["paid_n"] < RARELY * odds["n"]:
            return Left("snb_medicaid_second")
    return Left(None, odds=odds)
