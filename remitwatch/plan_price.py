"""Is a payment that looks short the plan's own price? (24 Dec 2026)

The rules for short payments hold a line to what the company behind the plan usually allows. Where the plan has a price of its
own, that line was paid right. The answers are read here, from the payments on file alone:

- a PA or NP at 85 percent of the physician price, at a plan whose PAs and NPs are paid so on that day: nearly every plan's rule,
  and one it can bring in from one month to the next;
- the price the company pays the line's own PA or NP: insurers set each one up at a share of the physician price (80, 85 or 100
  percent), and one plan's payments to several of them mix those shares;
- the plan's own price list: a product of the company (the Federal Employee Program, an HMO, a high-performance network, a
  traditional plan) or an employer behind an administrator, whose lines of the code agree on another amount;
- a Federal Employee Program claim priced from Medicare's fees, the most the law lets it pay for a retired member of 65 or older
  without Medicare's Part B (5 U.S.C. 8904(b)): to the cent where the year's fees are on file (Detector._at_medicare_fee), else by the
  share of its charges the claim's other lines were allowed, as other claims of the program were (_Index.one_list);
- a plan that priced the whole claim from Medicare's fees: two or more other services of the claim have a published fee, and each was
  allowed it to the cent (claim_at_the_fees);
- the plan's new price: its newest payments of the code all sit at the amount paid;
- no price known for the plan: it has too few payments of the code to say what it pays, and pays its other codes no price the
  company's plans share. Nothing proves the line short;
- the price for a surgery center or a hospital, for a visit billed from one;
- a limit on units: a company that allows 11, 12 and 13 units of an add-on code the same money pays at most that many a day.

A line of one of the first five is on no list: it is counted by its reason with the money the item would have asked for. A line the
plan pays by a lower price of its own, and paid less than that, is asked for up to that price. Detection reads its lines here
(settle), and the weekly check its own (judge), so both give one answer. Nothing here is a person's work to undo: an item a person
worked stays theirs.

The second half sizes a refused or lowered line where the payer's usual price does not fit its plan: a plan that pays a share of each
charge (by_the_charge), two specimens refused as one (units_by_charge), one price for physicians and one for PAs and NPs (class_price),
a code the plan priced only on answers it left to the patients (priced_for_the_patient), a visit answered at a lower level where the
plan never priced the billed one (lowered_level). And default_shares says what went wrong on a short payment whose amount shows it."""
from __future__ import annotations

import datetime as dt
import json
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping
from itertools import groupby
from typing import Any, NamedTuple

from . import fee_share, part_cut

SIGNAL = "UNDERPAID_VS_OWN_RATE"
_USUAL = re.compile(r"usual \$[\d,]+\.\d\d")        # the amount in a short payment's title
NP_SHARE = 0.85         # what most plans pay a PA or NP of the physician price
LEVEL_MIN = 0.75        # the lowest share of the physician price read as what a payer pays one PA or NP
SAME = 0.01             # one price: within one percent, or a cent
OWN_MIN, OWN_SHARE = 3, 0.6         # a plan's own price: this many other claims of the code, this share of them at one amount
KNOWN_MIN = 2           # a plan that pays the company's usual price: this many other claims of the code at it
FEES_MIN = 2            # a claim priced from Medicare's fees: this many of its other services at the fee, and none off it
NEW_MIN, NEW_DAYS = 3, 2            # a new price: the newest payments, this many claims on this many days, all at one amount
CLASS_MIN, CLASS_NEAR, CLASS_DAYS = 3, 5, 120      # PAs' and NPs' payments nearest the line's day that say what the plan pays them
LIMIT_MIN = 2           # a limit on units: this many other claims above it, all allowed exactly that many units
FOLLOW_MIN, FOLLOW_CODES, FOLLOW_SHARE = 10, 4, 0.9          # a plan that pays the company's prices: claims, codes, share of them
FACILITY_SAME = 0.02    # a visit at the fee schedule's facility share of the office price: within two percent
CENTER_POS = "24"       # a surgery center's place of service
UNITS_HELD = ("9.99", "99.99")      # the most units a payer's system holds on one line, where the field has two decimals
WHOLE_SAME = 0.001      # a claim priced whole at one share of its charges: its lines' shares, within a tenth of a percent
# administrators: a plan behind one is an employer's own, with a price list of its own
ADMINISTRATORS = ("UMR",)

# the reasons a line is on no list, by the name the run counts them under (meta ema:wiring, each with its _cents)
CLASS_PRICE = "short_at_class_price"
PLAN_PRICE = "short_at_plan_price"
NEW_PRICE = "short_at_new_price"
NO_PRICE = "short_no_plan_price"
FACILITY_PRICE = "short_at_facility_price"
NO_FACILITY = "short_no_facility_price"
UNIT_LIMIT = "short_at_unit_limit"
PATIENT_PRICE = "on_patient_price_only"     # several units, all on the patient, at no count of them: a gap in price alone (settle)
REFUSED_FIRST = "short_beside_refused_first"        # paid at half beside a dearer procedure of the day that is on the list as refused


class Point(NamedTuple):
    """One payment of a code: its service day, what it allowed for one unit, its claim, its share of the company's physician
    price that year (None where none is known) and whether a PA or NP gave the service."""
    day: str
    per: int
    claim: str
    share: float | None
    np: bool


def same(a: float, b: float) -> bool:
    """Whether two amounts are one price (SAME, a cent at least)."""
    return abs(a - b) <= max(1, SAME * abs(b))


def plan_key(p: Any, commonest: str | None = None) -> tuple:
    """The plan whose price list a product's lines follow, as the insurer map tells products apart: (rate base) alone for the
    company's own network plans (and a BlueCard member's, priced by the local network); else the product. `commonest` is the
    commonest plan type of the rate base: a line of that type with no contract class is the company's own network."""
    from . import insurer_key as ik
    base = p.rate_base
    if p.lob == "bluecard":
        # (a member of a traditional plan is priced from the local insurer's traditional list, never its network's)
        return (base, "indemnity", p.cc_label or "") if p.ptype == "indemnity" else (base,)
    if p.lob == "fep":
        return (base, "fep")
    if base.startswith(ik.MANY_PAYER_GROUPS):
        return (base, "payer", p.family, p.employer_label or "")
    if base in ADMINISTRATORS:
        return (base, "employer", p.employer_label or "")
    kind = ik.local_type(p)
    if not p.cc_label and (kind is None or kind == commonest):
        return (base,)
    return (base, kind or "", p.cc_label or "")


def everyone(base: str) -> tuple:
    """The key every line of a company is read under, whatever its plan: where a plan of it has too few lines of its own."""
    return (base, "*")


def judge(points: Iterable[Point], day: str, per: float, usual: float, claim: str, np: bool, share: float | None = None,
          base: bool = False) -> tuple[str, int | None]:
    """What the plan's other payments of the code say of one allowed `per` a unit where `usual` was expected:
    ('new', None) the plan's newest payments all sit at it; ('price', None) it is the plan's own price, or more;
    ('short', price) it is under the plan's own price; ('known', None) the plan pays the usual price, so the line is short;
    ('unknown', None) nothing says what the plan pays for the code. `np`: the line is a PA's or NP's, judged on theirs.
    `share`: what `usual` is of the physician price. `base`: the plan is the company's own network, whose price the usual price
    is: never unknown."""
    others = [p for p in points if p.claim != claim]
    mine = sorted((p for p in others if p.np == np), key=lambda p: p.day)
    after = [p for p in mine if p.day >= day]
    if all(same(p.per, per) for p in after):
        run = list(after)       # (nothing since the line's day: the newest payments before it, day by day while all of a day's sit at it)
        for _d, of_day in groupby(reversed([p for p in mine if p.day < day]), key=lambda p: p.day):
            got = list(of_day)
            if not all(same(p.per, per) for p in got):
                break
            run += got
        if len({p.claim for p in run}) >= NEW_MIN and len({p.day for p in run} | {day}) >= NEW_DAYS:
            return ("new" if any(same(p.per, usual) for p in mine) else "price"), None
    year = [p for p in mine if p.day[:4] == day[:4]]
    pool = year if len({p.claim for p in year}) >= OWN_MIN else mine
    claims_at: dict[int, set] = defaultdict(set)
    for p in pool:
        claims_at[p.per].add(p.claim)
    total = len({p.claim for p in pool})
    if total >= OWN_MIN:
        top = max(claims_at, key=lambda a: (len(set().union(*(c for b, c in claims_at.items() if same(b, a)))), a))
        n = len(set().union(*(c for b, c in claims_at.items() if same(b, top))))
        # (the company's own network, whose price the usual price is, shows a lower one of its own on OWN_MIN claims at it, never on two)
        if n >= OWN_SHARE * total and (not base or n >= OWN_MIN or same(top, usual)):
            if same(per, top) or per > top:
                return "price", None
            if same(top, usual):
                return "known", None
            if top < usual:
                return "short", top
    shares = {1.0} | ({share} if share else set())
    # (claims of the code it paid the company's price, or more: it has no lower price of its own for it)
    follows = {p.claim for p in others if (p.np == np and p.per >= (1 - SAME) * usual) or (p.share is not None
               and any(abs(p.share - s) <= SAME * max(s, 1) for s in (shares | ({NP_SHARE} if p.np else set()))))}
    if len(follows) >= KNOWN_MIN or base:
        return "known", None
    return "unknown", None


def pays_alike(codes: Mapping, but: str, plan: tuple = ("",)) -> bool:
    """Whether a plan pays its codes the company's prices: `codes` is {code: [its claims at them, its claims at another price]}, `but`
    the code being judged, left out (FOLLOW_MIN claims of FOLLOW_CODES codes, FOLLOW_SHARE of them at the company's; or OWN_MIN claims at
    them and none at another price). `plan`, its key (plan_key): a Medicare Advantage or Medicaid plan prices by the government's list as its
    company's other ones do, and a POS plan with no name of its own uses the company's network, so each follows them until a payment
    of its own says otherwise."""
    rows = [v for c, v in codes.items() if c != but]
    at, off = sum(len(v[0]) for v in rows), sum(len(v[1] - v[0]) for v in rows)
    if not off and (at >= OWN_MIN or "Medicare Advantage" in plan[0] or "Medicaid" in plan[0] or plan[1:] == ("POS", "")):
        return True
    return at + off >= FOLLOW_MIN and len(rows) >= FOLLOW_CODES and at >= FOLLOW_SHARE * (at + off)


def class_sits(points: Iterable[tuple[str, str, bool]], day: str, claim: str) -> bool:
    """Whether a plan pays its PAs and NPs 85 percent on `day`: of their claims nearest it (CLASS_NEAR of them, no further than
    CLASS_DAYS), CLASS_MIN or more, OWN_SHARE of them so, on NEW_DAYS days at least (one day's batch shows no rule). Where its newest
    claim since is paid in full again, that share is read on all their claims of those days: a few low ones between two times in
    full are short. `points`: (service day, claim, paid at 85 percent) of their lines."""
    try:
        at = dt.date.fromisoformat(day)
    except ValueError:
        return False
    by: dict[str, list] = {}
    for d, c, low in points:
        if c == claim:
            continue
        try:
            away = abs((dt.date.fromisoformat(d) - at).days)
        except ValueError:
            continue
        got = by.setdefault(c, [away, 0, 0, d])
        got[0] = min(got[0], away)
        got[1 if low else 2] += 1

    def at_85(rows: list) -> list:
        return [v for v in rows if v[1] and v[1] >= v[2]]
    known = [v for v in by.values() if v[0] <= CLASS_DAYS]
    near = sorted(known, key=lambda v: v[0])[:CLASS_NEAR]
    since = max((v for v in known if v[3] > day), key=lambda v: v[3], default=None)
    if len(near) < CLASS_MIN or len({v[3] for v in at_85(near)} | {day}) < NEW_DAYS or len(at_85(near)) < OWN_SHARE * len(near):
        return False
    return since is None or bool(at_85([since])) or len(at_85(known)) >= OWN_SHARE * len(known)


def own_level(points: Iterable[tuple[str, str, float]], day: str, claim: str, share: float) -> bool | None:
    """Whether a company pays one PA or NP `share` of its physician price on `day` (class_sits, read for that share on their own claims,
    whatever the code): True; False where it has paid them another share since; None where nothing near that day says (their claims of
    before the day show no price a plan has changed since), and for a share under LEVEL_MIN, which is no PA's or NP's price but a
    clinician the payer has not set up right. `points`: (service day, claim, share)."""
    if share < LEVEL_MIN:
        return None
    if class_sits([(d, c, abs(s - share) <= SAME) for d, c, s in points], day, claim):
        return True
    return False if any(d >= day and c != claim and abs(s - share) > SAME for d, c, s in points) else None


def one_list(whole: Mapping[str, Mapping[str, float]], claim: str, code: str) -> bool:
    """Whether another code of a Federal Employee Program claim was allowed the share of its charge at which KNOWN_MIN claims of the
    program or more were priced whole, two codes or more: a practice's charges are one multiple of Medicare's fees, so a claim at one
    share throughout was priced from them, and so was this one, `code` too. `whole`: {claim: {code: the share of its charge allowed}}."""
    others = [s for c, s in (whole.get(claim) or {}).items() if c != code]
    at = [min(v.values()) for c, v in whole.items() if c != claim and len(v) > 1 and max(v.values()) - min(v.values()) <= WHOLE_SAME
          and max(v.values()) < 1 - WHOLE_SAME] if others else []
    return any(sum(1 for a in at if abs(a - s) <= WHOLE_SAME) >= KNOWN_MIN for s in others)


def fee_on_file(year: str, code: str) -> bool:
    """Whether Medicare's fee for a code in a year is on file, in either state (mpfs.py starts at 2025)."""
    from .detect import STATE_NAMES
    from .mpfs import medicare_amount
    return any(medicare_amount(year, st, code) for st in STATE_NAMES)


def center_bills(conn: Any) -> set[tuple]:
    """The clinicians' own bills of what the surgery center billed too: (bill, day) of the claims that carry a service EMA's reports hold a
    bill of the center for (ema_lines.facility), the same person, day and code. Empty without EMA's reports. (24 Dec 2026: a repair paid
    half of the payer's facility price was listed short of its office price, because its remittance named no place and the claim as sent
    was not on file.)"""
    if not {"facility", "person", "bill"} <= {r[1] for r in conn.execute("PRAGMA table_info(ema_lines)")}:
        return set()
    return {(b, d) for b, d in conn.execute(
        """SELECT DISTINCT p.bill, p.svc FROM ema_lines f JOIN ema_lines p ON p.person = f.person AND p.svc = f.svc AND p.cpt = f.cpt
           WHERE f.facility = 1 AND f.person IS NOT NULL AND COALESCE(p.facility, 0) = 0 AND p.bill IS NOT NULL""")}


class Limits:
    """The most units of an add-on code a company pays in a day, from its lines of several units: `lines` (claim, units, allowed) and
    `prices`, what it allows for one unit at its plans. N is a limit where LIMIT_MIN claims or more billed more than N units and were
    allowed exactly N at one of those prices, those are most of the claims above N, and none was allowed more than N units. Read once,
    then asked for each line with its own claim left out (`most`)."""

    def __init__(self, lines: Iterable[tuple[str, int, int]], prices: Iterable[int]):
        ps = sorted({p for p in prices if p > 0})
        self.found: list[tuple[int, set, set, set]] = []       # (N, claims allowed more than N, claims allowed N, claims billed above N)
        units = [(c, int(u), a, _units_at(a, int(u), ps)) for c, u, a in lines if u and a > 0] if ps else []
        for n in sorted({k for _c, u, _a, k in units if k and 1 < k < u}):      # (one a day: detection's never-paid rule)
            above = [(c, a, k) for c, u, a, k in units if u > n]
            more = {c for c, a, k in above if (k or 0) > n or (k is None and a > n * ps[-1] + n)}
            at = {c for c, _a, k in above if k == n}
            if len(more) < 2 and len(at) >= LIMIT_MIN:
                self.found.append((n, more, at, {c for c, _a, _k in above}))

    def most(self, but: str | None = None) -> int | None:
        """The limit the other claims show; `but`: the claim left out (the one being judged)."""
        me, best = {but}, None
        for n, more, at, above in self.found:
            if not more - me and len(at - me) >= LIMIT_MIN and len(at - me) >= OWN_SHARE * len(above - me):
                best = n
        return best


def units_held(allowed: int, price: int, units: float) -> str | None:
    """The units a payer's claim system held on one line, '9.99' or '99.99', where the amount is that many times the price of one for a
    line of more: its field takes no more digits. (24 Dec 2026: 11 to 13 treated spots priced as 9.99, on plans that had paid 13 in
    full.) None for any other amount, and where a hundredth of the price is too little to tell it from a whole number of units."""
    return next((n for n in UNITS_HELD if units > float(n) and price >= 300 and abs(allowed - float(n) * price) <= 1), None)


def units_title(code: str, units: int, allowed: int, due: int, price: int, who: str, *, counted: int = 0, held: str | None = None,
                limit: int | None = None, own: bool = False) -> str:
    """The title of a short payment on a line of several units, at `price` a unit: how many of the units billed, or of those the company
    pays in a day (`limit`), its amount makes (`counted`, or `held`: units_held), or both amounts where it makes no whole number.
    `own`: the price is the plan's own, which is never called the usual price of its company (`who`)."""
    whose, a_unit = "its plan's own" if own else f"{who}'s usual", f"${price / 100:.2f} a unit"
    named = f" ({who})" if own else ""
    if held:
        return f"{code}: priced as {held} units of the {units} billed, at {whose} {a_unit}{named}"
    if counted and limit:
        return f"{code}: allowed {counted} of the {limit} units {who} pays in a day, at {whose if own else 'its usual'} {a_unit}"
    if counted:
        return f"{code}: allowed {counted} of the {units} units billed at {whose} {a_unit}{named}"
    of, cap = f" for the {limit} units {who} pays in a day" if limit else "", ", capped at the line's charge" if due < (limit or units) * price else ""
    return f"{code} x {units}: allowed ${allowed / 100:.2f}, {whose + ' price' if own else 'usual'} ${due / 100:.2f} ({a_unit}{of}{cap})"


def _units_at(allowed: int, billed: int, prices: list[int]) -> int | None:
    """Whole units an amount makes at a price (the most, where two prices make one), none of them more than billed."""
    got = [k for p in prices for k in {round(allowed / p)} if 1 <= k <= billed and abs(allowed - k * p) <= max(1, k)]
    return max(got) if got else None


def limit_of(lines: Iterable[tuple[str, int, int]], prices: Iterable[int], but: str | None = None) -> int | None:
    """The limit a company's lines of a code show (Limits), asked once."""
    return Limits(lines, prices).most(but)


# =========================================================================================== detection's own reading
def unit_limit(det: Any, l: Any, code: str) -> int | None:
    """The most units of the code the line's company pays in a day (limit_of), read on every claim of it but this one: every plan
    of a company keeps one such rule, and one plan has too few claims of many units to show it. One pass a run, and one reading for
    each company and code (24 Dec 2026: read again for every line, it was most of the analysis's time). None for a procedure cut as
    the day's second: three units of it at a full price and two halves are no limit of two."""
    from .detect import is_surgical
    if not code or is_surgical(code):
        return None
    known = det.__dict__.get("_unit_lines")
    if known is None:
        known = det._unit_lines = {}
        for x in det.lines:
            cd = x.get("procedure_code")
            if not cd:
                continue
            u = det.paid_units_of(x)
            got = det._rate_line(x, on_patient=True)
            if not got or u < 1 or u != int(u):
                continue
            of = known.setdefault((det._base(x), cd), [[], Counter(), None])
            if u == 1:
                of[1][got[0]] += 1
            else:
                of[0].append((x.get("claim_key") or x.get("line_key"), int(u), x.get("allowed_cents") or 0))
    of = known.get((det._base(l), code))
    if not of or len(of[0]) <= LIMIT_MIN:
        return None
    if of[2] is None:
        of[2] = Limits(of[0], [a for a, n in of[1].items() if n >= KNOWN_MIN])
    return of[2].most(l.get("claim_key") or l.get("line_key"))


def clinician(det: Any, l: Any) -> str:
    """'np' for a line a PA or NP gave, 'md' for a physician's, '' where nothing says: detection's type, else the clinician the
    practice's own claim names (Detector._tier_from_837)."""
    tier = l.get("provider_tier")
    if tier in ("nonphysician", "physician"):
        return "np" if tier == "nonphysician" else "md"
    key = l.get("line_key")
    if key in (det.__dict__.get("_np_by_837") or {}):
        return "np"
    return "md" if key in (det.__dict__.get("_physician_by_837") or ()) else ""


def physician_price(det: Any, l: Any, code: str, comp: str, pos: str) -> int | None:
    """What the line's plan, else its company, usually allows a physician for the code that year."""
    year = str(l.get("year") or "")
    for g in dict.fromkeys((det._rate_group(l), det._base(l))):
        r = det.yard.get((g, year, code, pos, comp))
        if r:
            return r["mode"]
    return None


def medicare_fee(det: Any, l: Any, code: str, comp: str, pos: str) -> float | None:
    """Medicare's fee for a line of a Medicare Advantage plan, which prices from it (mpfs.py: 2025 on), in its own office's state. None
    for any other plan, for a component, and where nothing says where the office is."""
    st = det._office_state(l)
    if comp or not st or det._rate_kind(l) != "medicare_advantage":
        return None
    from .mpfs import medicare_amount
    return medicare_amount(str(l.get("year") or ""), st, code, facility=pos == "facility")


def claim_at_the_fees(others: Iterable[tuple[str, float]], year: str, state: str | None, facility: bool | None) -> bool:
    """Whether a plan that is none of Medicare's kinds priced a claim from Medicare's fees: two or more of its other services (`others`: code, cents allowed a
    unit) have a fee published for that year, and each of those was allowed it to the cent: whole, 85 percent of it (a PA or NP), or half of either for a
    procedure billed beside another one. All by one state's fees and one setting's, either where nothing says which. Another state's Blue Cross plan comes
    through the local one under its name, and the local plan's usual price says nothing of it (1 Jan 2027: one surgery of four services priced so was listed)."""
    from .codes import ADD_ON_CODES, MPPR_CODES
    from .mpfs import MPFS, medicare_amount
    seen = [(c, a) for c, a in others if c and a > 0]

    def cuts(code: str) -> tuple:
        return (1, NP_SHARE, 0.5, 0.5 * NP_SHARE) if code in MPPR_CODES and code not in ADD_ON_CODES else (1, NP_SHARE)
    for st in (state,) if state else tuple(MPFS.get(year, ())):
        for fac in (False, True) if facility is None else (facility,):
            at = [any(abs(a - fee * k) <= 1 for k in cuts(c)) for c, a in seen if (fee := medicare_amount(year, st, c, facility=fac))]
            if len(at) >= FEES_MIN and all(at):
                return True
    return False


def _visit(code: str | None) -> bool:
    return str(code or "").startswith("99")


class _Index:
    """The payments of the companies whose lines look short, by plan, code and place, and their PAs' and NPs' (one pass)."""

    def __init__(self, det: Any, bases: set, codes: set):
        from .detect import professional_service
        self.det, self.bases, self.codes = det, bases, codes
        self.points: dict[tuple, list[Point]] = defaultdict(list)
        self.classes: dict[tuple, list] = defaultdict(list)
        self.levels: dict[tuple, list] = defaultdict(list)          # {own_key: the shares of the physician price that PA or NP is paid}
        self.of_fee: dict[tuple, list] = defaultdict(list)          # the same as shares of Medicare's own fee (medicare_fee)
        self.follow: dict[tuple, dict[str, list]] = {}
        self.keys: dict[int, tuple] = {}
        self.whole: dict[str, dict] = {}            # a Federal Employee Program claim: {code: the share of its charge allowed}
        commonest = det.__dict__.get("_base_type") or {}
        fac = det._facility_claims()
        for l in det.lines:
            base = det._base(l)
            if base not in bases:
                continue
            code = l.get("procedure_code")
            got = self.price(l)
            if not got or not code:
                continue
            per, comp = got
            plan = self.plan_of(l, commonest)
            pos = "facility" if l.get("pos_class") == "facility" or (_visit(code) and l.get("patient_control_number") in fac) else \
                (l.get("pos_class") or "office")
            np = clinician(det, l) == "np"
            full = physician_price(det, l, code, comp, pos) or (physician_price(det, l, code, comp, "office") if _visit(code) else None)
            share = per / full if full else None
            day = str(l.get("service_date") or "")[:10]
            claim = l.get("claim_key") or l.get("line_key")
            own = self.own_key(l, base) if np else None
            fee = medicare_fee(det, l, code, comp, pos) if own else None
            if fee and professional_service(code) and not is_later(det, l):
                self.of_fee[own].append((day, claim, per / fee))
            if (base, code) in codes:
                point = Point(day, per, claim, share, np)
                for key in (plan, everyone(base), *([own] if own else [])):
                    self.points[(key, code, comp, pos)].append(point)
            if is_later(det, l):
                continue
            if plan[1:] == ("fep",) and (l.get("charge_cents") or 0) > 0:
                self.whole.setdefault(claim, {})[code] = (l.get("allowed_cents") or 0) / l["charge_cents"]
            if share is None:
                continue
            low = np and abs(share - NP_SHARE) <= SAME
            if plan != (base,):
                seen = self.follow.setdefault(plan, {}).setdefault(code, [set(), set()])
                seen[0 if abs(share - 1) <= SAME or low else 1].add(claim)
            if np and professional_service(code) and (low or abs(share - 1) <= SAME):
                for key in (plan, everyone(base)):
                    self.classes[key].append((day, claim, low))
            if own and professional_service(code):
                self.levels[own].append((day, claim, share))

    def own_key(self, l: Any, base: str) -> tuple | None:
        """The key one PA's or NP's payments are read under: the company, the clinician and their office's state (a company pays each
        state's offices its own list, so one who works in two is paid two ways). None where the remittance names no clinician."""
        npi = l.get("rendering_provider_npi")
        return (base, "clinician", npi, self.det._office_state(l) or "") if npi else None

    def follows(self, plan: tuple, but: str) -> bool:
        """Whether a plan pays its other codes the company's prices (FOLLOW_MIN claims of FOLLOW_CODES codes, FOLLOW_SHARE of them): a
        code it has too few payments of is then held to the company's price too. `but`: the code being judged, left out."""
        return pays_alike(self.follow.get(plan, {}), but, plan)

    def plan_of(self, l: Any, commonest: Mapping) -> tuple:
        i = l.get("iprod")
        if i is None:
            return (self.det._base(l),)
        got = self.keys.get(i)
        if got is None:
            p = self.det.products[i]
            got = self.keys[i] = plan_key(p, commonest.get(p.rate_base))
        return got

    def price(self, l: Any) -> tuple[int, str] | None:
        """What a line shows of its plan's price for one unit: a clean paid line, or one the plan priced and left to the patient."""
        return self.det._rate_line(l, on_patient=True)


def is_later(det: Any, l: Any) -> bool:
    """A procedure cut as the day's second: its amount says nothing of what the plan pays a PA."""
    return (l.get("surg_rank") or 0) > 1


def _own_physician_price(points: Iterable[Point], claim: str, usual: float) -> int | None:
    """What a plan's own lines show it pays a physician for the code, where that is another price than the company's: KNOWN_MIN
    claims or more, OWN_SHARE of them at it."""
    at: dict[int, set] = defaultdict(set)
    for p in points:
        if not p.np and p.claim != claim:
            at[p.per].add(p.claim)
    if not at:
        return None
    top = max(at, key=lambda a: (len(at[a]), a))
    n = len(set().union(*at.values()))
    return top if len(at[top]) >= KNOWN_MIN and len(at[top]) >= OWN_SHARE * n and not same(top, usual) else None


def _own_price(idx: _Index, l: Any, plan: tuple, comp: str, day: str, usual: float, np: bool, full: float) -> int | None:
    """The plan's own price for one unit of a line's code, lower than the company's `usual`, as its other payments agree on it (judge:
    what a payment of next to nothing is short of). None where they show none."""
    points = idx.points.get((plan, l["procedure_code"], comp, l.get("pos_class") or "office"), ())
    verdict, own = judge(points, day, 0, usual, l.get("claim_key") or l.get("line_key"), np, usual / full, base=plan == (idx.det._base(l),))
    return own if verdict == "short" else None


def _counted_again(det: Any, idx: _Index, l: Any, ev: dict, units: int) -> int | None:
    """The plan's own price for one unit where the amount of a paid line that left units out is as near to a count at that price, or to
    all its units, as to the count at the company's price: 28.98 is seven units at 4.14, and only near six at 4.87. Else None."""
    from .detect import component_of
    code, comp, each = l["procedure_code"], component_of(l.get("modifiers_list")), ev.get("unit_price_cents") or 0
    full = physician_price(det, l, code, comp, l.get("pos_class") or "office") or each
    own = _own_price(idx, l, idx.plan_of(l, det.__dict__.get("_base_type") or {}), comp, str(l.get("service_date") or "")[:10], each,
                     clinician(det, l) == "np", full) if each else None
    allowed = l.get("allowed_cents") or 0
    n = round(allowed / own) if own else 0
    return own if 1 <= n <= units and abs(allowed - n * own) <= min(abs(allowed - ev["units_allowed"] * each), own // 10) else None


def _another_list(det: Any, idx: _Index, l: Any, ratio: float) -> bool:
    """Whether another line of the claim differs from the company's price the way this one does (`ratio`, what it allowed of that
    price): the claim was priced from another list, not one line of it wrongly."""
    for x in det.lines_by_claim.get(l.get("claim_key")) or ():
        code = x.get("procedure_code")
        if x["line_key"] == l["line_key"] or not code or code == l["procedure_code"] or is_later(det, x):
            continue
        got = idx.price(x)
        full = physician_price(det, x, code, got[1], x.get("pos_class") or "office") if got else None
        if full and abs(got[0] / full - ratio) <= SAME:
            return True
    return False


def _why(det: Any, idx: _Index, l: Any, f: dict, units: float) -> tuple[str | None, int | None]:
    """(the reason a short line is on no list, None) or (None, the lower price it is owed) or (None, None): judged by settle."""
    from .detect import HALF_BAND, component_of, in_band, is_surgical, professional_service
    code, comp = l["procedure_code"], component_of(l.get("modifiers_list"))
    per, usual = (l.get("allowed_cents") or 0) / units, (f.get("expected_cents") or 0) / units
    if usual <= 0 or per <= 0:
        return None, None
    base, plan = det._base(l), idx.plan_of(l, det.__dict__.get("_base_type") or {})
    pos, day = l.get("pos_class") or "office", str(l.get("service_date") or "")[:10]
    claim = l.get("claim_key") or l.get("line_key")
    np = clinician(det, l) == "np"
    full = physician_price(det, l, code, comp, pos) or usual
    if is_surgical(code) and in_band(per / usual, HALF_BAND):
        # the day's order of procedures decides a half (_settle_mppr_candidates, refused_first): only what the whole is comes from here
        # (where most of the plan's payments are halves themselves, they show no whole price of its own)
        own = _own_price(idx, l, plan, comp, day, usual, np, full)
        return None, None if own and in_band(own / usual, HALF_BAND) else own
    if _visit(code) and pos != "facility" and l.get("patient_control_number") in det._facility_claims():
        # a visit billed from a surgery center or a hospital, on a remittance that names an office: the price for that place
        at = [p for key in (plan, everyone(base)) for p in idx.points.get((key, code, comp, "facility"), ())]
        verdict, own = judge(at, day, per, usual, claim, np, None)
        if verdict in ("price", "new"):
            return FACILITY_PRICE, None
        if verdict == "short" and own:
            return None, own
        from .mpfs import medicare_amount
        st = det._fee_state(l, l.get("payer_group"), base) or "KY"
        y = str(l.get("year") or "")
        off, fac = medicare_amount(y, st, code), medicare_amount(y, st, code, facility=True)
        if off and fac and abs(per / usual - fac / off) <= FACILITY_SAME:
            return FACILITY_PRICE, None
        if verdict == "unknown":
            return NO_FACILITY, None
        return None, None
    points, own_key = idx.points.get((plan, code, comp, pos), ()), idx.own_key(l, base) if np else None
    if np and professional_service(code):
        # exactly 85 percent of the physician price, the company's or the plan's own, for a PA or NP, at a plan whose PAs and NPs
        # are paid so now
        # (the line's own PA or NP first, on every code: an insurer that pays one of them 80 percent, one 85 and one in full set each up so)
        # (against Medicare's fee too: where only PAs and NPs bill a code, its usual price is another PA's or NP's, no physician's)
        level, fee = own_level(idx.levels.get(own_key, ()), day, claim, per / full), medicare_fee(det, l, code, comp, pos)
        if level or (fee and own_level(idx.of_fee.get(own_key, ()), day, claim, per / fee)):
            return CLASS_PRICE, None
        own_full = _own_physician_price(points, claim, full) if plan != (base,) else None
        if level is None and (same(per, NP_SHARE * full) or (own_full and same(per, NP_SHARE * own_full))):
            for key in (plan, everyone(base)):
                if class_sits(idx.classes.get(key, ()), day, claim):
                    return CLASS_PRICE, None
                if len({c for _d, c, _l in idx.classes.get(key, ()) if c != claim}) >= CLASS_MIN and key == plan:
                    break                   # the plan's own PAs and NPs say otherwise
    if own_key and per >= LEVEL_MIN * full:     # what the company pays this PA or NP for the code
        verdict, _own = judge(idx.points.get((own_key, code, comp, pos), ()), day, per, usual, claim, np, usual / full)
        if verdict in ("price", "new"):
            return (CLASS_PRICE if verdict == "price" else NEW_PRICE), None
    if plan[1:] == ("fep",) and not fee_on_file(str(l.get("year") or ""), code) and one_list(idx.whole, claim, code):
        return PLAN_PRICE, None
    verdict, own = judge(points, day, per, usual, claim, np, usual / full, base=plan == (base,))
    if verdict == "price":
        return (CLASS_PRICE if np and same(per, NP_SHARE * full) else PLAN_PRICE), None
    if verdict == "new":
        return NEW_PRICE, None
    if verdict == "unknown" and not idx.follows(plan, code):
        return (PLAN_PRICE if _another_list(det, idx, l, per / full) else NO_PRICE), None
    if verdict == "short" and own:
        return None, own
    return None, None


def _unread(det: Any, reader: str, signals: tuple = (SIGNAL,)) -> list[tuple[str, dict]]:
    """The run's items of a line, open, that `reader` (one of the three readings below) has not read yet: [(finding id, item)]. The run
    reads its short payments twice, once after the line rules and once for those its later steps list (later_items)."""
    read = det.__dict__.setdefault("_prices_read", {}).setdefault(reader, set())
    new = [(fid, f) for fid, f in det.findings.items() if fid not in read and f.get("signal") in signals and f.get("line_key")]
    read.update(fid for fid, _f in new)
    return [(fid, f) for fid, f in new if f.get("auto_status") != "resolved"]


def _leaves(det: Any, fid: str, why: str, f: dict) -> None:
    """An item leaves the list for the reason `why`, counted with the money it asked for. A later step that lists it again has it read
    again."""
    from .stakes import retire
    det.findings.pop(fid, None)
    for read in det.__dict__.get("_prices_read", {}).values():
        read.discard(fid)
    retire(det, fid, why, f.get("shortfall_cents"))


def later_items(det: Any) -> None:
    """The three readings once more, for the short payments the run's later steps list one by one: a second price, an older fee schedule
    or a clinician's gap that came to too few lines for a question of its own (24 Dec 2026: seven payments at a PA's or a facility's
    own price were listed after the first reading)."""
    settle(det)
    refused_first(det)
    default_shares(det)
    det.__dict__.pop("_prices_read", None)


def _may_be_a_price(allowed: int, usual: int) -> bool:
    """Whether an amount that makes fewer units at the usual price is as well a price of its own for all of them: eight units of ten at
    $5.00 are ten at $4.00. Half of the usual amount (`usual`, for all the units) or more: no plan pays less than that for a unit."""
    return 2 * allowed >= usual


def _nearer_np_price(allowed: int, usual: int, count: int, price: int) -> bool:
    """Whether an amount is a PA's or NP's 85 percent of the usual amount for all the units, rather than `count` whole units at the
    usual `price`: 85 percent of thirteen units at $4.87 is $53.81, and eleven units are $53.57."""
    return abs(allowed - NP_SHARE * usual) < min(abs(allowed - count * price), 1)


def _owed(own: int, units: int, l: Any) -> int:
    """What a line of so many units is owed at this price for one: never more than the line was billed at."""
    due, charge = own * units, l.get("charge_cents") or 0
    return charge if 0 < charge < due else due


def on_file(conn: Any) -> dict[str, int]:
    """The plan's own price, a unit, that the short payments a person worked or a run closed ask for on file: {line: cents}. An item
    listed at $610.00, its plan's price, is held to $610.00 once it is sent, and once the payer has paid it (25 Dec 2026: read against
    the company's usual $660.00 again, an item that closed at its plan's price opened on the next run, and closed on the one after)."""
    out = {}
    for lk, raw in conn.execute("""SELECT line_key, evidence FROM findings WHERE signal = ? AND line_key IS NOT NULL
                                   AND (status != 'open' OR notes IS NOT NULL OR appealed_at IS NOT NULL) AND evidence LIKE '%plan_price_cents%'""",
                                (SIGNAL,)):
        try:
            own = json.loads(raw).get("plan_price_cents")
        except (ValueError, AttributeError) as exc:
            from .runlog import caught
            caught(exc, "plan_price.on_file")
            continue
        if isinstance(own, int) and own > 0:
            out[lk] = own
    return out


def settle(det: Any) -> None:
    """The short payments of this run whose line the plan's own price explains leave the list, counted by reason with the money
    they would have asked for; one paid under a lower price the plan pays is asked for up to that price. A person's item, one the
    payer has since paid and a physician paid the PA price stay as they are: one that asks for its plan's own price on file keeps asking
    for it (on_file), and never leaves here. So does one that names units left out of a paid line, unless the plan's own price counts
    them better (_counted_again).
    A line of several units the payer put wholly on the patient (detect.ON_PATIENT_UNITS, 25 Dec 2026) stays only where its amount is a
    count of them, fewer than billed, at the usual price or at the plan's own. A gap in price alone leaves, counted with its money
    (on_patient_price_only), while the rest of the rule for lines on the patient is held (detect.ON_PATIENT_RATE). So does a count that
    may be a price as well, at a plan whose price nothing on file shows."""
    from .detect import ON_PATIENT_RATE, _whole_units, short_enough
    todo, held = [], det.__dict__.get("worked_plan_price") or {}
    for fid, f in _unread(det, "settle"):
        if f["line_key"] in (det.__dict__.get("worked_underpaid") or ()) and f["line_key"] not in held:
            continue
        ev = f.get("evidence")
        ev = json.loads(ev) if isinstance(ev, str) else (ev or {})
        if ev.get("clinician_by_837") or ev.get("part_cut") or ev.get("highest_valued") or ev.get(part_cut.SAID_WHY) or ev.get(fee_share.KEY):
            continue
        todo.append((fid, f, ev))
    if not todo:
        return
    keys = {f["line_key"] for _fid, f, _ev in todo}
    lines = {l["line_key"]: l for l in det.lines if l.get("line_key") in keys}
    todo = [t for t in todo if t[1]["line_key"] in lines]
    idx = _Index(det, {det._base(lines[f["line_key"]]) for _i, f, _e in todo},
                 {(det._base(lines[f["line_key"]]), lines[f["line_key"]]["procedure_code"]) for _i, f, _e in todo})
    for fid, f, ev in todo:
        l, on_pt = lines[f["line_key"]], bool(ev.get("to_patient"))
        # (the units owed: those billed, or the most the company pays in a day)
        units = max(1, int(ev.get("unit_limit") or ev.get("units_billed") or det.paid_units_of(l) or 1))
        allowed = l.get("allowed_cents") or 0
        sure = bool(ev.get("units_allowed")) and not _may_be_a_price(allowed, f.get("expected_cents") or 0)
        if f["line_key"] in held:
            due = _owed(held[f["line_key"]], units, l)
            if due <= (f.get("expected_cents") or 0):
                lower(f, ev, due, held[f["line_key"]], det._plan_label(l, "short") or l.get("payer_group") or "the payer")
            continue
        if ev.get("units_allowed") and not on_pt:
            why, own, sure = None, _counted_again(det, idx, l, ev, units), False
        else:
            why, own = _why(det, idx, l, f, units)
        if why and not sure:
            _leaves(det, fid, why, f)
            continue
        if own and (not ev.get("units_allowed") or not on_pt or _whole_units(allowed, own, units)):
            due = _owed(own, units, l)
            if not short_enough(due - allowed, due, 0 if on_pt else None):
                _leaves(det, fid, PLAN_PRICE, f)
                continue
            ev = lower(f, ev, due, own, det._plan_label(l, "short") or l.get("payer_group") or "the payer")
        if on_pt and ev.get("units_billed") and not ON_PATIENT_RATE and (not ev.get("units_allowed") or _nearer_np_price(
                allowed, f.get("expected_cents") or 0, ev["units_allowed"], ev.get("unit_price_cents") or 0)):
            _leaves(det, fid, PATIENT_PRICE, f)


def lower(f: dict, ev: dict, due: int, own: int, who: str) -> dict:
    """An item asked for up to the plan's own lower price: its size, its title and what its evidence says (returned). On a line of
    several units the count of them its amount makes, and the price of one, are the plan's own too."""
    was, units, limit, allowed = f.get("expected_cents") or 0, ev.get("units_billed"), ev.get("unit_limit"), f.get("allowed_cents") or 0
    f["expected_cents"] = due
    f["shortfall_cents"] = max(due - allowed, 0)
    basis = f"the plan's own price for the code, ${own / 100:,.2f} a unit, which its other payments agree on; the company's usual "
    if units:
        from .detect import _on_pt_words, _whole_units
        n = _whole_units(allowed, own, limit or units)
        held = units_held(allowed, own, units) if n and not limit else None
        f["title"] = units_title(f.get("procedure_code") or "", units, allowed, due, own, who, counted=n, held=held, limit=limit, own=True) \
            + _on_pt_words(ev.get("to_patient"))
        basis += f"price is ${(ev.get('unit_price_cents') or 0) / 100:,.2f} a unit"
        basis += f", for the {limit} units a day its payments show it allows at most" if limit else ""
        basis += ", capped at the line's charge" if due < (limit or units) * own else ""
        ev = {k: v for k, v in ev.items() if k not in ("units_allowed", "units_priced")}
        ev = dict(ev, unit_price_cents=own, **({"units_allowed": n} if n else {}), **({"units_priced": held} if held else {}))
    else:
        f["title"] = _USUAL.sub(f"its plan's own price ${due / 100:.2f}", f.get("title") or "", count=1)
        basis += f"amount is ${was / 100:,.2f}"
    ev = dict(ev, plan_price_cents=own, basis=basis)
    f["evidence"] = json.dumps(ev, default=str)
    return ev


def refused_first(det: Any) -> None:
    """A procedure paid at half as the day's second, where the day's dearer procedure was refused and is on the list at its full
    price: once the refusal is won, that one is paid as the first and this one was paid right, so only one of the two can be got in
    full. The refusal keeps its item and this one leaves, counted with its money (24 Dec 2026). A cheaper refused procedure explains
    nothing, nor does a refusal someone let go or marked lost: the half is asked for then, as the day's first. A person's item, and
    one the payer has paid since, stay."""
    from .detect import HALF_BAND, in_band, is_surgical
    given_up = det.__dict__.get("closed_lines") or ()
    denied: dict[Any, int] = {}
    whole: set = set()
    for f in det.findings.values():
        if f.get("auto_status") == "resolved" or f.get("category") not in ("denial", "bundling"):
            continue
        if f.get("line_key"):
            if f["line_key"] not in given_up:
                denied[f["line_key"]] = max(f.get("shortfall_cents") or 0, denied.get(f["line_key"], 0))
        elif f.get("claim_key") and (det.prev_claims.get(f["claim_key"]) or {}).get("status") not in ("dismissed", "lost"):
            whole.add(f["claim_key"])
    if not denied and not whole:
        return
    todo = [(fid, f) for fid, f in _unread(det, "refused_first") if f["line_key"] not in (det.__dict__.get("worked_underpaid") or ())]
    if not todo:
        return
    lines = {l["line_key"]: l for l in det.lines if l.get("line_key") in {f["line_key"] for _i, f in todo}}
    for fid, f in todo:
        l = lines.get(f["line_key"])
        code = (l or {}).get("procedure_code")
        if not l or not is_surgical(code):
            continue
        rate, _basis, r = det.usual_rate(l, code)
        allowed = l.get("allowed_cents") or 0
        if not rate or not r or not in_band(allowed / rate, HALF_BAND):
            continue
        for x in det._day_procedures(l):
            if (x.get("allowed_cents") or 0) > 0 or (x.get("paid_cents") or 0) > 0:
                continue
            worth = denied.get(x.get("line_key"), 0)
            if not worth and x.get("claim_key") in whole:
                worth = det._procedure_worth(x)[0]
            if worth > rate:
                _leaves(det, fid, REFUSED_FIRST, f)
                break


# =========================================================================================== a refused or lowered line at its own plan
# (24 Dec 2026, the hand read: what the claim itself, or the plan behind it, says of a refusal's worth comes before what the payer
# usually allows elsewhere)
CHARGE_STEP = 5         # a payer that prices by the charge allows a whole step of this many percent of it (80, 85, 95)
DEFAULT_MOST = 60       # the largest share of the charge read as a default: what a payer pays when it finds no fee for the code
CHARGE_MIN = 3          # a plan's claims that show the share it pays
FEE_MIN, FEE_SHARE = 5, 0.6         # what the practice charges for one unit of a code: this many paid lines, this share at one charge
CLASS_AT = 2            # a plan's two prices for a code, one 85 percent of the other: this many lines at each
CLASS_ALL = 0.8         # and this share of its lines of the code at one of the two


def charge_percent(allowed: int | None, charge: int | None, step: int = CHARGE_STEP) -> int | None:
    """The whole share of a charge, in percent, an allowed amount is to the cent (80, 85, 95); None for any other amount. `step`: 1 for any
    whole percent (93)."""
    if not allowed or not charge or not 0 < allowed < charge:
        return None
    pct = round(100 * allowed / charge / step) * step
    return pct if 0 < pct < 100 and abs(allowed - charge * pct / 100) <= 1 else None


def _drug(code: str | None) -> bool:
    """A drug or a skin substitute, priced by its own list whatever share of the charge that makes."""
    from .codes import DRUG_RE, SKIN_SUBSTITUTE_RE
    return bool(DRUG_RE.match(code or "") or SKIN_SUBSTITUTE_RE.match(code or ""))


def _charge_shares(det: Any) -> dict:
    """{(product, year, office): {percent or 0: claims}}: the share of the charge each plan's claims were allowed, all their lines at one
    (0: another way of pricing). Built once a run."""
    idx = det.__dict__.get("_plan_charge_shares")
    if idx is None:
        by: dict[str, tuple] = {}
        where = det.__dict__.get("claim_location") or {}
        for x in det.lines:
            if (x.get("allowed_cents") or 0) <= 0 or is_later(det, x) or not x.get("claim_key") or _drug(x.get("procedure_code")) \
                    or not det._rate_line(x, on_patient=True):
                continue
            pct = charge_percent(x["allowed_cents"], x.get("charge_cents"), 1) or 0
            had = by.get(x["claim_key"])
            by[x["claim_key"]] = ((x.get("iprod"), str(x.get("year") or ""), where.get(x.get("patient_control_number") or "") or ""),
                                  pct if had is None or had[1] == pct else 0)
        idx = det._plan_charge_shares = defaultdict(Counter)
        for key, pct in by.values():
            idx[key][pct] += 1
    return idx


def _later_shares(det: Any, l: Any) -> set[float]:
    """What this line's payer pays of a second and of a later procedure of one day, where that is less than all of it."""
    of = {"rate_base": det._base(l), "payer_group": l.get("payer_group")}
    return {s for s in (det.mppr_share(dict(of, surg_rank=k))[0] for k in (2, 3)) if 0 < s < 0.995}


def by_the_charge(det: Any, l: Any, usual: int | None) -> tuple[int, str] | None:
    """What a refused line is worth at a payer that allows a share of the charge: the share this claim's other lines were allowed, else
    the one its plan's other claims were (at the same office, where that has enough of them). `usual`, what the payer usually allows
    for the line, has to be such a share itself: a payer with a price list is never read so. One that reaches the whole charge is no price
    of this plan's: its own claims' share counts then, any whole percent they agree on (93). None where that says nothing else."""
    charge = l.get("charge_cents") or 0
    if _drug(l.get("procedure_code")):
        return None
    if usual is not None and usual >= charge:
        usual = None
    elif usual is not None and charge_percent(usual, charge) is None:
        return None
    step = CHARGE_STEP if usual is not None else 1
    others = [x for x in det.lines_by_claim.get(l.get("claim_key")) or ()
              if x["line_key"] != l.get("line_key") and (x.get("allowed_cents") or 0) > 0 and not is_later(det, x)
              and not _drug(x.get("procedure_code")) and det._rate_line(x, on_patient=True)]
    theirs, mine = [x["line_key"] for x in others], [charge_percent(x["allowed_cents"], x.get("charge_cents"), step) for x in others]
    # (another procedure of the claim at the payer's share for a later one, half of its usual share of the charge, was cut for its
    # place in the day: that is no other price)
    if usual is not None and mine:
        from .detect import is_surgical
        full, later = charge_percent(usual, charge), _later_shares(det, l)
        cut = {x["line_key"] for x in det.lines_by_claim.get(l.get("claim_key")) or () if is_surgical(x.get("procedure_code"))}
        mine = [p for k, p in zip(theirs, mine) if not (k in cut and p is not None and any(abs(p - full * s) <= 0.5 for s in later))]
    if mine:
        pct, why = (mine[0] if len(set(mine)) == 1 else None), "the share this claim's other lines were paid"
        if usual is None and len(mine) < 2:
            pct = None                  # (one line at a round share is no proof where nothing else says the payer prices so)
    else:
        idx, year = _charge_shares(det), str(l.get("year") or "")
        office = (det.__dict__.get("claim_location") or {}).get(l.get("patient_control_number") or "") or ""
        cnt = idx.get((l.get("iprod"), year, office)) or Counter()
        if sum(cnt.values()) < CHARGE_MIN:
            cnt = sum((c for (p, y, _o), c in idx.items() if p == l.get("iprod") and y == year), Counter())
        top, n = max(cnt.items(), key=lambda kv: (kv[1], kv[0])) if cnt else (0, 0)
        pct = top if top and top % step == 0 and n >= CHARGE_MIN and n >= OWN_SHARE * sum(cnt.values()) else None
        why = f"the share its plan paid on {n} of its {sum(cnt.values())} claims that year"
    if not pct:
        return None
    worth = int(round(charge * pct / 100))
    return (worth, f"{pct}% of the charge, {why}") if usual is None or not same(worth, usual) else None


def units_by_charge(det: Any, l: Any, code: str | None, most: int) -> int:
    """How many units a refused line was billed for, by its charge: what the practice charges for one unit of the code that year goes into
    it 2 to `most` times exactly. A refusal often counts one whatever was billed. 1 where the charge says nothing, or where the refusal
    leaves a part of it unexplained (the payer may have answered some of the units only)."""
    from .detect import component_of
    charge = l.get("charge_cents") or 0
    if not code or charge <= 0 or l.get("pricing_mod") or _drug(code) \
            or abs(charge - sum(a or 0 for _g, _rc, a in det.adj.get(l.get("line_key")) or ())) > 1:
        return 1
    idx = det.__dict__.get("_unit_charges")
    if idx is None:
        want = {(x.get("procedure_code"), x.get("year")) for x in det.lines if not (x.get("allowed_cents") or 0)}
        idx = det._unit_charges = defaultdict(Counter)
        for x in det.lines:
            k = (x.get("procedure_code"), x.get("year"))
            if k in want and (x.get("allowed_cents") or 0) > 0 and (x.get("charge_cents") or 0) > 0 and not x.get("pricing_mod") \
                    and det.billed_units_of(x) == 1:
                idx[k + (component_of(x.get("modifiers_list")),)][x["charge_cents"]] += 1
    cnt = idx.get((code, l.get("year"), component_of(l.get("modifiers_list"))))
    if not cnt:
        return 1
    fee, n = max(cnt.items(), key=lambda kv: (kv[1], kv[0]))
    if n < FEE_MIN or n < FEE_SHARE * sum(cnt.values()):
        return 1
    k = round(charge / fee)
    return k if 2 <= k <= most and abs(charge - k * fee) <= 1 else 1


def class_price(det: Any, l: Any, code: str) -> tuple[int, str] | None:
    """The price of the line's own clinician at a plan that pays the code two prices, one 85 percent of the other: its PAs and NPs at the
    lower, its physicians at the higher. The clinician's type says which, else the plan's own payments to that clinician. None where
    the plan's payments sit at no such two prices, or nothing says whose the line is."""
    from .detect import component_of, professional_service
    if not professional_service(code):
        return None
    year, pos, comp = str(l.get("year") or ""), l.get("pos_class") or "office", component_of(l.get("modifiers_list"))
    for g in dict.fromkeys((det._rate_group(l), det._base(l))):
        cnt = det.yard_obs.get((g, year, code, pos, comp)) or {}
        total = sum(cnt.values())
        best = None
        for hi in cnt:
            at = sum(n for a, n in cnt.items() if same(a, hi))
            low = [a for a in cnt if same(a, NP_SHARE * hi)]
            under = sum(cnt[a] for a in low)
            if at >= CLASS_AT and under >= CLASS_AT and at + under >= CLASS_ALL * total and (best is None or at + under > best[0]):
                best = (at + under, hi, max(low, key=lambda a: (cnt[a], a)), at, under)
        if not best:
            continue
        _n, hi, low, at, under = best
        who = clinician(det, l) or _paid_as(det, g, l.get("rendering_provider_npi"), hi, low, code, pos, comp)
        if who:
            price, n, other = (low, under, hi) if who == "np" else (hi, at, low)
            return price, (f"what {det._base(l)} pays {'its PAs and NPs' if who == 'np' else 'its physicians'} for {code} in {year}, ${price / 100:,.2f} "
                           f"on {n} of its {total} lines (the others' price is ${other / 100:,.2f})")
        return None
    return None


def _paid_as(det: Any, group: str, npi: str | None, hi: int, low: int, code: str, pos: str, comp: str) -> str:
    """'np' or 'md' for a clinician nothing types, by which of a plan's two prices of the code their own payments sit at: CLASS_AT lines or
    more, OWN_SHARE of them at one. '' where that says nothing."""
    if not npi:
        return ""
    idx = det.__dict__.setdefault("_paid_as", {})
    k = (group, code, pos, comp)
    if k not in idx:
        by: dict[str, Counter] = defaultdict(Counter)
        for x in det.lines:
            if x.get("procedure_code") == code and x.get("rendering_provider_npi") and (x.get("pos_class") or "office") == pos \
                    and group in (det._rate_group(x), det._base(x)):
                got = det._rate_line(x)
                if got and got[1] == comp:
                    by[x["rendering_provider_npi"]]["md" if same(got[0], hi) else "np" if same(got[0], low) else ""] += 1
        idx[k] = by
    cnt = idx[k].get(npi) or Counter()
    top, n = max(cnt.items(), key=lambda kv: (kv[1], kv[0])) if cnt else ("", 0)
    return top if n >= CLASS_AT and n >= OWN_SHARE * sum(cnt.values()) else ""


def priced_for_the_patient(det: Any, l: Any, code: str) -> tuple[int, str] | None:
    """What the line's own plan, else its company, allowed for one unit of a code it has no price on file for: read on every answer that
    priced the code, the ones left whole to the patient too, which the price list is not read on. The year's own first, else every year's;
    the amount most of them agree on, else their middle. Used only where nothing else sizes the line."""
    from .detect import component_of, middle_amount
    idx = det.__dict__.get("_priced_at_all")
    if idx is None:
        want = {(det._base(x), x.get("procedure_code")) for x in det.lines if not (x.get("allowed_cents") or 0) and x.get("procedure_code")}
        idx = det._priced_at_all = defaultdict(list)
        for x in det.lines:
            k = (det._base(x), x.get("procedure_code"))
            if (x.get("allowed_cents") or 0) > 0 and k in want:
                got = det._rate_line(x, on_patient=True)
                if got:
                    idx[k].append((det._rate_group(x), str(x.get("year") or ""), x.get("pos_class") or "office", got[1], got[0]))
    comp, pos, year = component_of(l.get("modifiers_list")), l.get("pos_class") or "office", str(l.get("year") or "")
    rows = [r for r in idx.get((det._base(l), code)) or () if r[3] == comp and r[2] == pos]
    for mine in ([r for r in rows if r[0] == det._rate_group(l) and r[1] == year], [r for r in rows if r[1] == year], rows):
        if mine:
            amounts = Counter(r[4] for r in mine)
            top, n = max(amounts.items(), key=lambda kv: (kv[1], kv[0]))
            total = len(mine)
            worth = top if 2 * n > total else middle_amount(amounts)
            of = ("the one answer that priced it" if total == 1 else f"{'all' if n == total else n} of its {total} answers that priced it" if worth == top
                  else f"the middle one of its {total} answers that priced it")
            return worth, f"{det._base(l)}'s own price for {code}, ${worth / 100:,.2f}: what it allowed on {of}"
    return None


def lowered_level(det: Any, l: Any, billed: str, paid_code: str, allowed: int) -> tuple[int, str] | None:
    """What a visit or service billed at one level and answered at a lower one should have been allowed, where the plan never priced the
    billed level: what it allowed for the lower one times Medicare's fee for the one over the other (the same year, state and place, and
    the same clinician: a PA's or NP's 85 percent is on both). None where Medicare does not price both, or the billed one is no higher."""
    from .mpfs import medicare_amount
    if allowed <= 0 or not billed or not paid_code or billed == paid_code:
        return None
    y, st = str(l.get("year") or ""), det._fee_state(l, l.get("payer_group"), det._base(l)) or "KY"
    there = l.get("pos_class") == "facility"
    hi, lo = (medicare_amount(y, st, c, facility=there) for c in (billed, paid_code))
    if not hi or not lo or hi <= lo:
        return None
    return int(round(allowed * hi / lo)), (f"what the plan allowed for {paid_code} (${allowed / 100:,.2f}) times Medicare's fee for {billed} over its fee for "
                                           f"{paid_code} (${hi / 100:,.2f} over ${lo / 100:,.2f}): the plan has no price of its own for {billed}")


def why_short(ev: Mapping, usd: Callable[[Any], str], day: Callable[[Any], str], letter: bool = False) -> str:
    """What went wrong on a short payment, where its amount says it (default_shares): for the item's note and drawer, or for the letter to
    the payer. '' where nothing says."""
    d, p, held = ev.get("default_share") or {}, ev.get("facility_price") or {}, ev.get("units_priced")
    said = ev.get(part_cut.SAID_WHY)
    if said:
        from .codes import CARC
        ask = (" [State the day the authorization was requested and its number, and attach the proof.]" if said["reason"] == part_cut.LATE_AUTHORIZATION else
               " [State here why this reason does not apply.]")
        return (f"The remittance takes {usd(said['cents'])} off this line under reason code {said['reason']}"
                + (f" (\"{CARC[said['reason']]}\")" if said["reason"] in CARC else "") + f", not as a price.{ask}" if letter else
                f"That is the amount it took off for a reason of its own, not as a price ({part_cut.said_words(said)}).")
    if held:
        most = ev.get("most_units_paid") or 0
        paid = f"{most} units of this code on one line" if most > float(held) else ""
        price = "its plan's own price" if ev.get("plan_price_cents") else "its usual price"
        # (an insurer that has paid more than that on one line is never said to hold no more: 25 Dec 2026)
        return (f"The amount allowed is {held} times the plan's price for one unit, which suggests the claim system held no more than {held} units on "
                f"the line." + (f" The plan has allowed {paid} in full." if paid else "") if letter else
                f"That is {held} units at {price}, the most some claim systems hold on one line."
                + (f" It has paid more than that before: {paid}, in full." if paid else ""))
    if d:
        # (the fee: the plan's own price where it pays one, else the company's usual)
        n = f"{d['n']} other claim{'s' if d['n'] != 1 else ''}"
        return (f"The amount allowed is {d['percent']}% of the billed charge, not the plan's fee for this code: it paid {usd(d['fee'])} on {n}, the last "
                f"on {day(d['paid_on'])}." if letter else
                f"That is {d['percent']}% of the charge, the share a payer uses when it finds no fee for a code. It has one: it paid {usd(d['fee'])} on {n}, "
                f"the last on {day(d['paid_on'])}.")
    if p:
        of = "" if p["share"] == 1 else f"{p['share']:.0%} of "
        return (f"The amount allowed matches {of}the plan's price for a facility ({usd(p['price'])}). The service was given in the office (place of service 11), "
                f"where the plan's price is {usd(p['office'])}." if letter else
                f"That matches {of}its price for a hospital or surgery center ({usd(p['price'])}), but the claim is for the office, where its price is "
                f"{usd(p['office'])}: check the place of service on the claim as sent (11 is the office).")
    return ""


def _at_facility_price(det: Any, f: dict, ev: dict, l: Any, code: str) -> bool:
    """An office line paid the payer's price for a facility, or its share of it as the day's later procedure (within two percent): the item
    says that is what went wrong, with the price for the office beside it. Whether it is one."""
    from .detect import STATE_NAMES, _usd, component_of
    if l.get("pos_class") == "facility" or l.get("patient_control_number") in det._facility_claims() or ev.get("part_cut"):
        return False
    comp, usual = component_of(l.get("modifiers_list")), ev.get("plan_price_cents") or det.usual_rate(l, code)[0]
    one = det._facility_figure(l, code, comp)
    # (an office no one places: either state's share of the price, as detection's own facility rule reads it)
    figures = [one] if one else [g for st in sorted(STATE_NAMES) if (g := det._facility_figure(l, code, comp, unplaced=st))]
    allowed, part = l.get("allowed_cents") or 0, det.mppr_pct({"rate_base": det._base(l), "surg_rank": 2})[0] if ev.get("rank") else 1.0
    got, share = next(((g, p) for g in figures if usual and g[0] < (1 - FACILITY_SAME) * usual for p in dict.fromkeys((1.0, part))
                       if abs(allowed - g[0] * p) <= max(100, FACILITY_SAME * g[0] * p)), (None, None))
    if not got:
        return False
    who, of = det._plan_label(l, "short") or l.get("payer_group") or "The payer", "" if share == 1 else f"{share:.0%} of "
    ev["facility_price"] = {"price": got[0], "share": share, "office": usual}
    ev["note"] = why_short(ev, _usd, str)
    f["title"] = f"{code} paid {of}the facility price in the office: {_usd(allowed)}, {_usd(f.get('expected_cents'))} was due ({who})"
    return True


def default_shares(det: Any) -> None:
    """What went wrong on a short payment, where its amount says it. A line allowed a round share of its charge, while the plan has a fee for
    the code: the share a payer uses when it finds no fee (24 Dec 2026: two lines paid 35 percent of the charge, near half of the fee, read
    as second procedures); the item names the last day the plan paid its fee. Not where the share is how the plan prices its claims. And
    an office line paid the facility's price (_at_facility_price)."""
    from .detect import _usd
    of = {f["line_key"]: f for _fid, f in _unread(det, "default_shares", (SIGNAL, "MPPR_EXCESS"))}
    for l in [x for x in det.lines if x.get("line_key") in of] if of else ():
        f, code, allowed = of[l["line_key"]], l.get("procedure_code"), l.get("allowed_cents") or 0
        ev = f.get("evidence")
        ev = json.loads(ev) if isinstance(ev, str) else dict(ev or {})
        if code and det.billed_units_of(l) == 1 and _at_facility_price(det, f, ev, l, code):
            f["evidence"] = json.dumps(ev) if isinstance(f.get("evidence"), str) else ev
            continue
        pct = charge_percent(allowed, l.get("charge_cents"))
        if not pct or pct > DEFAULT_MOST or ev.get("part_cut") or ev.get("units_allowed") or not code or det.billed_units_of(l) != 1:
            continue
        cnt = sum((c for (p, y, _o), c in _charge_shares(det).items() if p == l.get("iprod") and y == str(l.get("year") or "")), Counter())
        if cnt[pct] >= CHARGE_MIN:
            continue
        fee, _basis, r = det.usual_rate(l, code)
        fee = ev.get("plan_price_cents") or fee         # (the price its plan pays, where that is a lower one of its own: lower)
        if not fee or not r or r.get("plan_unknown") or fee <= allowed:
            continue
        paid = [x for x in det.lines if x.get("procedure_code") == code and x["line_key"] != l["line_key"] and det._rate_group(x) == det._rate_group(l)
                and (got := det._rate_line(x)) and same(got[0], fee)]
        if not paid:
            continue
        on = max(str(x.get("payment_date") or x.get("txn_payment_date") or x.get("service_date") or "")[:10] for x in paid)
        ev["default_share"] = {"percent": pct, "fee": fee, "paid_on": on, "n": len(paid)}
        who = det._plan_label(l, "short") or l.get("payer_group") or "The payer"
        ev["note"] = why_short(ev, _usd, str)
        f["title"] = f"{code} allowed {_usd(allowed)}, {pct}% of the charge, vs its fee of {_usd(fee)} ({who})"
        f["evidence"] = json.dumps(ev) if isinstance(f.get("evidence"), str) else ev
