"""Money paid beyond what a claim was owed: whose it is, and so what is left to do about it (24 Dec 2026). Rules only.

RemitWatch never sends money. An overpayment is one of two kinds, and the plan it came from decides which:

- An insurer's own money (a commercial plan, a Medicare supplement, a marketplace or self-funded plan). Nothing is sent: an
  insurer that wants money back asks for it, or takes it out of a later payment. The item is done (INSURER_ASKS): on no list,
  with no day and no task. All of them make one total, on the Data tab, that opens to its claims, so a takeback that comes
  later can be checked against what was really overpaid.
- A government program's money (Medicare, Medicaid, Medicare Advantage, TRICARE, the VA, a federal employees' plan) and a
  patient's own money: the refunds list, for whoever handles refunds. Money of Medicare and Medicaid is due back 60 days
  after it is found (42 U.S.C. 1320a-7k(d); for Medicare also 42 CFR 401.305). That law sets no day for the others.

Which plan paid is read in this order (plan_of): the payer's own name and kind, then the filing indicator (CLP06) and the
plan (REF*CE) on its remittances for the claim, then what stands beside it (a plan that pays after Medicare is no Medicare
Advantage plan: a member has one or the other). Where none of them says, the plan is not known, and the item goes to the
refunds list with that question first, never into the insurers' total."""
from __future__ import annotations

import re
import sqlite3
from typing import Any, Iterable

from .codes import FEP_PLAN, GEHA_MATCH, names_medicaid_plan, normalize_payer

# the state rule of an overpayment an insurer has to ask for, a done item's
INSURER_ASKS = "insurer_has_to_ask"
# the state rules of the refunds list: money that goes back to a government program or a patient, or whose plan is not known
REFUND_RULES = ("credit_refund", "overpaid_refund", "possible_overpayment", "patient_side_credit", "patient_paid_co")
# what decides whether a patient who paid for a service the payer's refusal put on the practice gets it back (patient_paid_co)
PATIENT_AGREED = ("Look for the patient's signed agreement to pay for this service: if there is one, close it; if not, the patient is "
                  "owed this back")
# a credit that is only a posting to fix in EMA (a takeback, or an adjustment, it holds wrong): nobody is owed it
POSTING_RULES = ("credit_unposted_takeback", "credit_posting_gap")

# the days Medicare and Medicaid give an overpayment, from the day it is found
RETURN_DAYS = 60

INSURER = "insurer"
UNKNOWN = "unknown"
MEDICARE, MEDICAID = "medicare", "medicaid"
MEDICARE_ADVANTAGE, TRICARE, VA, FEDERAL = "medicare_advantage", "tricare", "va", "federal"
DATED = (MEDICARE, MEDICAID)
# programs that pay after a member's other insurance: where another plan paid too, the money to look at first is theirs
PAYS_LAST = (MEDICAID, TRICARE)
GOVERNMENT = (MEDICARE, MEDICAID, MEDICARE_ADVANTAGE, TRICARE, VA, FEDERAL)

# how a page names each plan's money
PLAN_WORDS = {MEDICARE: "Medicare's money", MEDICAID: "Medicaid's money", MEDICARE_ADVANTAGE: "a Medicare Advantage plan's money",
              TRICARE: "TRICARE's money", VA: "the VA's money", FEDERAL: "a federal employees' plan's money",
              UNKNOWN: "a plan the remittances do not name", INSURER: "the insurer's own money"}

_VA_NAME = re.compile(r"\bCHAMP ?VA\b|\bVETERANS?\b|\bVHA\b", re.I)
_TRICARE_NAME = re.compile(r"\bCHAMPUS\b|\bTRI ?CARE\b", re.I)
# the federal employees' health plans under the names remittances and EMA give them
_FEDERAL_NAME = re.compile(
    r"FEDERAL EMPLOYEE|\bFEP\b|\bGEHA\b|\bNALC\b|LETTER CARRIERS|\bAPWU\b|POSTAL WORKERS|\bMHBP\b|MAIL ?HANDLERS|\bSAMBA\b|"
    r"RURAL CARRIER|FOREIGN SERVICE|COMPASS ROSE|POSTAL SERVICE HEALTH", re.I)
# companies whose name alone is mostly a Medicaid plan's, or a plan's for people with both programs: nothing but their own
# remittance tells whose money it is
_MOSTLY_MEDICAID = re.compile(r"\bMOLINA\b|\bCARE ?SOURCE\b|\bMDWISE\b|\bAMERIGROUP\b|MANAGED HEALTH SERVICES|\bPASSPORT\b|"
                              r"\bMERIDIAN\b|\bCENTENE\b|\bDUAL\b|\bD-?SNP\b", re.I)
# the mine workers' funds pay for members with Medicare and without it under one name and one filing indicator
_NEVER_SAYS = re.compile(r"\bUMWA\b|MINE ?WORKERS", re.I)
# the large companies' groups that sell commercial and Medicare Advantage plans under one name
_BOTH_KINDS = frozenset({"Humana", "UnitedHealthcare", "Optum (UHC)", "Anthem / BCBS", "Aetna", "Cigna"})
# Ambetter is a marketplace plan whatever its claims are filed as (codes.PAYER_RULES); WellCare's groups carry both names and
# are its Medicare Advantage and Medicaid plans
_MARKETPLACE = re.compile(r"^(?!.*WELLCARE).*AMBETTER", re.I | re.S)
# a claim filing indicator (CLP06) that names a government program. MA and MB on a payer that is not Medicare itself name no
# plan: a supplement sends Medicare's own code back, so they are read apart (plan_of)
_INDICATOR = {"16": MEDICARE_ADVANTAGE, "MC": MEDICAID, "CH": TRICARE, "TV": TRICARE, "VA": VA, "OF": FEDERAL, "FI": FEDERAL}
_MEDICARE_CODES = ("MA", "MB")
# an indicator that says nothing: none sent, or 'mutually defined'
_SAYS_NOTHING = ("", "ZZ")


def plan_of(name: Any, group: Any = None, kind: Any = None, answers: Iterable[tuple] = (), after_medicare: bool = False) -> str:
    """Whose money a payer's payment is: one of GOVERNMENT, INSURER or UNKNOWN.

    `name`, `group`, `kind`: the payer as the item names it (its kind from the payer table where none is given).
    `answers`: (filing indicator, plan) of each of its own remittances for the claim. `after_medicare`: traditional Medicare
    paid on the claim, so this payer paid after it."""
    said = [(str(a or "").strip().upper(), str(p or "")) for a, p in answers]
    words = f"{name or ''} {group or ''}"
    table_group, table_kind = normalize_payer(str(name or group or ""))
    group = str(group or table_group or "")
    kind = str(kind or table_kind or "other")
    if _MARKETPLACE.search(words):
        return INSURER
    if _VA_NAME.search(words) or kind == VA:
        return VA
    if _TRICARE_NAME.search(words) or kind == TRICARE:
        return TRICARE
    if _FEDERAL_NAME.search(words) or re.search(GEHA_MATCH, str(name or "")) or any(re.search(FEP_PLAN, p, re.I) for _a, p in said):
        return FEDERAL
    if kind == MEDICAID or names_medicaid_plan(name):
        return MEDICAID
    if kind == MEDICARE_ADVANTAGE:
        return MEDICARE_ADVANTAGE
    if kind == MEDICARE and re.match(r"(?:Railroad )?Medicare\b", group):
        return MEDICARE
    codes = {a for a, _p in said if a not in _SAYS_NOTHING}
    for code, plan in _INDICATOR.items():
        if code in codes:
            return plan
    if kind == "supplement" or table_kind == "supplement":
        return INSURER                     # by its name, also where it sends Medicare's own code back
    if kind == MEDICARE or codes & set(_MEDICARE_CODES):
        return UNKNOWN                     # Medicare's code on a payer that is not Medicare: its remittance names no plan
    if _NEVER_SAYS.search(words):
        return UNKNOWN
    if codes:
        return INSURER                     # its own remittance files the claim as no government program's
    if _MOSTLY_MEDICAID.search(words):
        return UNKNOWN
    if after_medicare:
        return INSURER                     # a plan that pays after Medicare is a supplement, a retiree or an employer plan
    return UNKNOWN if group in _BOTH_KINDS or kind == "other" else INSURER


def is_insurers(plan: Any) -> bool:
    """Whether a payment's plan is an insurer's own, which has to ask for its money back."""
    return plan == INSURER


def due_on(plan: Any, found_on: Any) -> str | None:
    """The day an overpayment of `plan`'s money is due back, counted from the day it was found; None where the law sets none."""
    if plan not in DATED or not found_on:
        return None
    import datetime as dt
    try:
        return (dt.date.fromisoformat(str(found_on)[:10]) + dt.timedelta(days=RETURN_DAYS)).isoformat()
    except ValueError:
        return None


def due_basis(plan: Any, amount: str, since: str = "the report that shows it") -> str | None:
    """Where the day comes from, as the item's deadline names it. `since`: what the days are counted from."""
    if plan == MEDICARE:
        return (f"Medicare expects its overpayment ({amount}) back within 60 days of finding it (42 CFR 401.305); counted from "
                f"{since}")
    if plan == MEDICAID:
        return (f"Medicaid expects its overpayment ({amount}) back within 60 days of finding it (42 U.S.C. 1320a-7k(d)); counted from "
                f"{since}")
    return None


def clock_of(parts: Iterable[Any]) -> str | None:
    """The program whose 60 days run on a credit: Medicare's or Medicaid's, for a payer that is named (nobody's name, nobody's
    day). `parts`: [payer or None, cents, plan], as detection saves them (evidence owed_to)."""
    got = {str(p) for n, _c, p in _parts(parts) if n and p in DATED}
    return next((p for p in DATED if p in got), None)


def _parts(parts: Iterable[Any]) -> list[list]:
    """The parts an item carries, those that are parts: [payer or None, cents, plan]."""
    return [[x[0] or None, int(x[1] or 0), str(x[2] or UNKNOWN)] for x in parts or []
            if isinstance(x, (list, tuple)) and len(x) == 3 and int(x[1] or 0) > 0]


def split(parts: Iterable[Any], theirs: int, took: dict[str, int] | None = None) -> tuple[list[list], list[list]]:
    """What the payers of a credit are owed now (`theirs`, less than the whole once a takeback EMA never posted is taken off), by
    whose money it is: ([[payer, cents]], the insurers' own, which each has to ask for; [[payer or None, cents, plan]], what
    goes back, or has to be looked at first). `parts`: the credit's payers as detection read them (evidence owed_to). `took`:
    {payer company: the takebacks EMA never posted of it}, which come off that payer's own part first. What is still over comes
    off the insurers' own parts, so a doubt never makes a government program's part smaller. A government part of a dollar
    or less beside an insurer's is rounding, as everywhere else in the credits."""
    from .once import TOLERANCE_CENTS, company_shown
    left = _parts(parts)
    theirs = max(0, int(theirs or 0))
    over = sum(c for _n, c, _p in left) - theirs
    if over > 0 and took:
        for x in left:
            cut = min(over, x[1], int(took.get(company_shown(x[0]), 0))) if x[0] else 0
            x[1], over = x[1] - cut, over - cut
    for x in sorted(left, key=lambda x: (not is_insurers(x[2]), -x[1])) if over > 0 else ():
        cut = min(over, x[1])
        x[1], over = x[1] - cut, over - cut
    if over < 0 and left:
        max(left, key=lambda x: x[1])[1] -= over        # the patient's cents within the dollar, which stay with the payer's part
    asks = [[n, c] for n, c, p in left if is_insurers(p) and c > 0]
    back = [[n, c, p] for n, c, p in left if not is_insurers(p) and c > 0]
    if asks and 0 < sum(c for _n, c, _p in back) <= TOLERANCE_CENTS:
        back = []
    return asks, back


def less(asks: list, cents: int) -> list[list]:
    """The insurers' parts of an item with `cents` taken off them, the largest first."""
    left, off = [[n, int(c or 0)] for n, c in asks], int(cents or 0)
    for x in sorted(left, key=lambda x: -x[1]):
        cut = min(off, x[1])
        x[1], off = x[1] - cut, off - cut
    return [x for x in left if x[1] > 100]


# ------------------------------------------------------------------------ which list an item is on, as SQL over its row
# the names the lists take (`state=`): money to send back, credits that are only a posting to fix in EMA, and the one total of
# what insurers have to ask for themselves
LISTS = ("refunds", "credit_postings", "insurer_asks")
# where such an item can stand: a credit or a payment made twice (category refund), and an item of a claim's own work that turned out
# to be paid too much
LIST_CATEGORIES = "refund,denial,bundling,downcoding,underpayment,fees"


def _rules(rules: Iterable[str]) -> str:
    return "(" + ",".join(f"'{r}'" for r in rules) + ")"


def refund_sql(a: str = "") -> str:
    """'Money to send back' as SQL over a findings row: a refund rule's item, and any other of the category (one a person sent)
    that is neither a posting to fix nor an insurer's own to ask for."""
    rule = f"COALESCE({a}state_rule,'')"
    return (f"({rule} IN {_rules(REFUND_RULES)} OR (COALESCE({a}category,'') = 'refund' AND {rule} NOT IN "
            f"{_rules(POSTING_RULES + (INSURER_ASKS,))}))")


def posting_sql(a: str = "") -> str:
    """'A credit that is only a posting to fix in EMA' as SQL over a findings row."""
    return f"(COALESCE({a}state_rule,'') IN {_rules(POSTING_RULES)})"


def asks_cents_sql(a: str = "") -> str:
    """What insurers have to ask for on an item, in cents, as SQL over its row (evidence insurer_asks)."""
    return f"COALESCE(CASE WHEN json_valid({a}evidence) THEN json_extract({a}evidence, '$.insurer_asks.cents') END, 0)"


def asks_sql(a: str = "") -> str:
    """'Insurers have money of their own to ask for on this item' as SQL over its row: the one total and the claims it opens to. The
    whole item, or its part beside what stays listed. An item a person closed has left it, and so has one that carries none of the
    money: a denial of the same service, or a payment made twice whose dollars the claim's credit holds."""
    rule = f"COALESCE({a}state_rule,'')"
    return (f"(COALESCE({a}status,'open') IN ('open','in_progress','appealed') AND (COALESCE({a}category,'') = 'refund' OR "
            f"{rule} IN {_rules(REFUND_RULES + POSTING_RULES + (INSURER_ASKS,))}) AND {asks_cents_sql(a)} > 0)")


def aside_sql(a: str = "") -> str:
    """'Money paid too much, or the posting of it' as SQL over a findings row: what every list and count of money to get back leaves
    out, whatever the item's own category (a denial whose service was paid twice)."""
    return f"(COALESCE({a}state_rule,'') IN {_rules(REFUND_RULES + POSTING_RULES)})"


def usd(cents: Any) -> str:
    return f"${int(cents or 0) / 100:,.2f}"


def names_of(parts: Iterable[Any], amounts: bool = False) -> str:
    """The payers of some parts in one phrase, each once, with its amount where asked: 'UMR and Aetna'."""
    by: dict[str, int] = {}
    for x in parts:
        n = str(x[0] or "an insurer")
        by[n] = by.get(n, 0) + int(x[1] or 0)
    said = [f"{n} ({usd(c)})" if amounts else n for n, c in by.items()]
    return said[0] if len(said) == 1 else ", ".join(said[:-1]) + " and " + said[-1] if said else "the insurer"


def asked_of(asks: list) -> dict:
    """The insurers' own part of an item, as it is kept on it (evidence insurer_asks): what makes the one total."""
    return {"cents": sum(int(c or 0) for _n, c in asks), "by": [[n, int(c or 0)] for n, c in asks]}


# what to do when an insurer asks, or takes it by itself: the one thing left to check
WHEN_IT_DOES = "When it does, check that it takes the right amount, once."


# what a plan's kind decides, where its remittances do not say it
KIND_DECIDES = "A Medicare Advantage or Medicaid plan's money goes back (owner); any other insurer has to ask for it."


def asked_rows(asks: list, as_of: Any = None) -> list[dict]:
    """The proof rows of the insurers' own part of an item that stays listed for the rest of it."""
    return [{"source": "production", "kind": "insurer_asks", "date": as_of, "cents": int(c or 0),
             "text": f"{n or 'An insurer'} paid {usd(c)} too much: nothing to send, it has to ask for it"} for n, c in asks]


def beside_words(asks: list) -> str:
    """The sentence an item that stays on a list adds for the insurers' own part of it."""
    if not asks:
        return ""
    many = len({n for n, _c in asks}) > 1
    who = names_of(asks, amounts=many)
    return (f" {who[:1].upper()}{who[1:]} also paid {usd(sum(c for _n, c in asks))} too much: nothing to send for that, "
            f"{'each' if many else 'it'} has to ask.")


def no_clock(res: dict) -> None:
    """Nothing is due: no date of any kind stands on the item."""
    res["deadline"] = res["deadline_basis"] = res["last_window"] = res["late_window"] = res["legal_deadline"] = None


def asks_done(res: dict, put, lead: str, asks: list, rows: list) -> dict:
    """The state of money that is all insurers' own: done, on no list, no day, sized at what they paid too much so the one
    total holds it. `lead`: what was found, ending before the payer's name ('EMA shows a credit of $10.00 on this claim')."""
    got = asked_of(asks)
    many = len({n for n, _c in asks}) > 1
    # one insurer's amount is named where the lead does not name it already (EMA's credit can hold a posting beside it)
    more = "more than" if many or usd(got["cents"]) in lead else f"{usd(got['cents'])} more than"
    res["credit_cents"], res["insurer_asks"] = got["cents"], got
    res["size_cents"], res["size_by"] = got["cents"], INSURER_ASKS
    no_clock(res)
    # the fullest words that fit the 300 characters a state keeps
    said = [f"{lead}: {names_of(asks, amounts=many)} paid {more} {'they were' if many else 'it was'} owed. Nothing to send: "
            f"{'each' if many else 'it'} has to ask for it, or take it out of a later payment. {WHEN_IT_DOES}",
            f"{lead}: {names_of(asks)} paid {more} {'they were' if many else 'it was'} owed. Nothing to send: "
            f"{'each' if many else 'it'} has to ask for it. {WHEN_IT_DOES}",
            f"{lead}: insurers paid more than they were owed. Nothing to send: each has to ask for it. {WHEN_IT_DOES}"]
    return put("done", INSURER_ASKS, next((x for x in said if len(x) <= 300), said[-1][:300]), rows)


def careful(plans: Iterable[Any]) -> str:
    """One plan for money that several payers may have paid too much: a program with a day first, then any other government
    program, then a plan not known, and the insurers' own only where every one of them is."""
    got = {str(p) for p in plans if p}
    for p in (MEDICARE, MEDICAID, MEDICARE_ADVANTAGE, TRICARE, VA, FEDERAL, UNKNOWN):
        if p in got:
            return p
    return INSURER if got else UNKNOWN


def payment_parts(det, claim: dict, ev: dict) -> list[list]:
    """The parts of a payment that was paid too much (ema_checks._overpaid_proto), as an item's owed_to: [payer, cents, plan].
    One payment can pay the members of several plans, so each claim's part is read by that claim's own remittances."""
    name, group, kind = claim.get("payer_name") or claim.get("payer_group"), claim.get("payer_group"), claim.get("payer_kind")
    left, by = int(ev.get("overpaid_cents") or 0), {}
    for b, c in ev.get("overpaid_bills") or []:
        c = min(int(c or 0), left)
        if c > 0:
            plan = claim_plans(det, [b], [(name, group, kind)]).get(str(name), UNKNOWN)
            by[plan], left = by.get(plan, 0) + c, left - c
    if left > 0:
        # an item an earlier release listed does not say which claims: the plan its payment's every paid claim answers to
        paid = payment_bills(det.conn, claim.get("transaction_key")) if not ev.get("overpaid_bills") else []
        plan = careful(claim_plans(det, [b], [(name, group, kind)]).get(str(name), UNKNOWN) for b in paid) if paid else plan_of(name, group, kind)
        by[plan] = by.get(plan, 0) + left
    return [[str(name) if name else None, c, plan] for plan, c in sorted(by.items())]


def payment_bills(conn: sqlite3.Connection, transaction_key: Any) -> list[str]:
    """The claims (as EMA numbers them) one remittance paid something on."""
    from .states import bill_of
    if not transaction_key:
        return []
    return sorted({str(bill_of(p)) for (p,) in conn.execute("SELECT DISTINCT patient_control_number FROM claims WHERE transaction_key = ? "
                                                            "AND COALESCE(paid_cents, 0) > 0", (transaction_key,)) if bill_of(p)})


def claim_plans(det, bills: Iterable[Any], holders: Iterable[tuple]) -> dict[str, str]:
    """The plan of each payer holding money on an EMA claim: {the name the credit shows it by: its plan}. `holders`: (payer
    group, payer) as EMA's postings name them, or (name, group, kind) as a remittance does. Read from the run's own 835 lines
    of the claim's bills: the filing indicators and plans the payer's company answered with, and whether Medicare paid."""
    from . import once
    idx = once._claim_index(det)
    lines = [l for b in sorted({str(b) for b in bills if b}) for l in idx.get(b, ())]
    said: dict[str, set] = {}
    medicare = False
    for l in lines:
        comp = once._company_of(l.get("payer_group"), l.get("payer_name"))
        said.setdefault(comp, set()).add((l.get("claim_filing_indicator"), l.get("contract_class")))
        medicare = medicare or (l.get("payer_kind") == MEDICARE and int(l.get("paid_cents") or 0) > 0
                                and bool(re.match(r"(?:Railroad )?Medicare\b", str(l.get("payer_group") or ""))))
    rows = []
    for h in holders:
        if len(h) == 3:
            rows.append((h[0], h[1], h[2], once._company_of(h[1], h[0])))
        else:
            n, g, k = once.payer_label(h[0], h[1])
            rows.append((n, g, k, once._company_of(h[0], h[1])))
            medicare = medicare or (k == MEDICARE and bool(re.match(r"(?:Railroad )?Medicare\b", str(g or ""))))
    out: dict[str, str] = {}
    for n, g, k, comp in rows:
        if not n:
            continue
        p = plan_of(n, g, k, sorted(said.get(comp, ()), key=str), after_medicare=medicare)
        out[str(n)] = careful([out[str(n)], p]) if str(n) in out else p
    return out
