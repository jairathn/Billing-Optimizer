"""A line the payer paid in part and cut the rest of as "bundled" (the owner's decision of 22 Dec 2026, question 3: count them,
list them, "and explain the cuts clearly for a biller to read it and not think it was just 'fine'").

The payer prices a service, then takes an amount off it under a bundling reason (CARCS below): a part of it was paid already, on
another line or another claim. On a remittance that reads like the usual write-down, and the line is paid, so nobody looks. Most of
the time the amount is exactly what the payer allowed another service of that patient that day (a visit billed without modifier 25,
a pathology reading billed without 59), so the payer paid the day once instead of twice. Where the two were separate services, the
cut is owed.

Rules only. This file holds the whole of it: what a cut is (amount), what it is worth and which service it was bundled with (read,
called by detect's line rules), and every word a person reads about it (the title, the verdict, the step, the letter, the next step
in a row or an export). The item is a short payment (category 'underpayment') under the id a short payment of the line has, so
every rule that closes one (paid since, answered again, another insurer paid the rest) closes it too.
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from typing import Any, Callable, Iterable, Mapping

from .codes import item_payer

SIGNAL = "BUNDLED_IN_PART"
# B10: the allowed amount was reduced because a component of the basic procedure was paid. 97: included in the payment of another
# service already decided. 234: not paid separately. 236: not compatible with another service or modifier of that day (NCCI)
CARCS = ("97", "B10", "234", "236")
PLAIN = {"97": "included in the payment for another service", "B10": "a part of it was already paid",
         "234": "not paid separately", "236": "not paid together with another service of that day"}
# the modifiers that say a service was apart from another of the same day; since July 2019 Medicare reads them on either code
DISTINCT = frozenset({"59", "XE", "XP", "XS", "XU"})
MOHS = frozenset({"17311", "17312", "17313", "17314", "17315"})
BIOPSIES = frozenset({"11102", "11103", "11104", "11105", "11106", "11107"})
SAME_CENTS = 2                  # the cut and the other service's allowed amount are the same money within this
AT_PRICE = "part_cut"           # the key that marks a line as read() hands it on, at its price before the cut (its value: the cut's record)
LET_GO = "Let it go with the reason \"part of the procedure\""


# ------------------------------------------------------------------------------------------------------- what a cut is
def amount(adj: Iterable) -> tuple[int, str] | None:
    """(cents, reason) of what a payer took off a line as bundled: its CO, PI and OA amounts under CARCS together, above zero,
    and the reason that took the most. None for a line with no such cut."""
    by: dict[str, int] = defaultdict(int)
    for group, reason, cents in adj or ():
        if group in ("CO", "PI", "OA") and reason in CARCS:
            by[reason] += cents or 0
    total = sum(by.values())
    return (total, max(sorted(by), key=lambda r: by[r])) if total > 0 else None


# what a cut beside a payment may say without refusing a part of the service: the price (one for a specialty included), the law's own cuts, the
# patient's share, another insurer's money, a copy; a lower level of the visit has a rule of its own (DOWNCODE_LEVEL_REDUCED)
NOT_REFUSED = frozenset({"45", "42", "59", "131", "94", "B6", "A2", "P1", "W1", "P12", "P24", "172", "147", "253", "144", "237", "1", "2", "3", "66", "187",
                         "209", "23", "22", "24", "100", "18", "B13", "150", "186", *CARCS})


SAID_WHY = "payer_says_why"     # the evidence key of a short payment whose whole difference the payer gave a reason of its own for
LATE_AUTHORIZATION = "210"


def said_why(adj: Iterable, short: int) -> dict | None:
    """{'group', 'reason', 'cents'} a payer gives itself for paying `short` cents less than it usually does: a reason of no price and no bundling,
    whose amount is the whole of the difference (a 30 percent penalty for a late authorization, CO-210: 1 Jan 2027). Such lines are refusals to
    answer, never a second price."""
    by: dict[tuple, int] = defaultdict(int)
    for group, reason, cents in adj or ():
        if group in ("CO", "PI", "OA") and reason not in NOT_REFUSED:
            by[(group, reason)] += cents or 0
    return next(({"group": g, "reason": r, "cents": a} for (g, r), a in sorted(by.items()) if a > 0 and abs(a - short) <= SAME_CENTS), None)


def said_words(said: Mapping) -> str:
    """The reason in a person's words: 'CO-210, prior authorization not received in time'."""
    from .codes import CARC
    text = ("prior authorization not received in time" if said["reason"] == LATE_AUTHORIZATION else
            CARC.get(said["reason"], "").partition(" (see ")[0])
    return f"{said['group']}-{said['reason']}" + (f", {text[:1].lower()}{text[1:]}" if text else "")


def said_step(said: Mapping, code: Any, who: str, usd: Callable[[Any], str]) -> tuple[str, list[str]]:
    """What to do about a cut the payer gives its own reason for: (the action, its steps)."""
    cut, why = usd(said["cents"]), said_words(said)
    if said["reason"] == LATE_AUTHORIZATION:
        return (f"Look up when the authorization for {code} was asked for. In time: send {who} the proof and ask it to pay the {cut} it took off ({why}). "
                "Late: let it go with that reason.",
                ["The proof is the day and number of the request: a fax confirmation, or the portal's page.",
                 "One request can list every claim it took this off of."])
    return (f"Ask {who} why it took {cut} off {code} ({why}). Send what it asks for, and ask it to pay the {cut}.",
            ["Look at the claim as sent first: if something is missing or wrong on it, send a corrected claim instead.",
             "One request can list every claim it took this off of."])


def kind(code: Any) -> str:
    """'visit' (an office visit), 'pathology' (a specimen read, 88302 to 88309) or 'service' (anything else)."""
    from .codes import EM_CODES
    c = str(code or "")
    return "visit" if c in EM_CODES else "pathology" if c.isdigit() and 88302 <= int(c) <= 88309 else "service"


def missing(code: Any, mods: Iterable[str], other: Any, other_mods: Iterable[str]) -> dict | None:
    """The modifier the pair went out without, and the service it belongs on: 25 on the visit (57 is for the visit where a major
    surgery was decided, so beside a procedure with no 90-day global period it does not do), 59 or XS on the pathology reading,
    else on the other procedure. None where the pair carried it: the payer had what it needs, and only the note argues now."""
    from .codes import GLOBAL_DAYS
    a, b = set(mods or ()), set(other_mods or ())
    if "visit" in (kind(code), kind(other)):
        visit, had, beside = (code, a, other) if kind(code) == "visit" else (other, b, code)
        enough = {"25", "57"} if GLOBAL_DAYS.get(str(beside)) == 90 else {"25"}
        return None if had & enough else {"add": "25", "to": visit}
    if (a | b) & DISTINCT:
        return None
    return {"add": "59 or XS", "to": code if kind(code) == "pathology" else other}


# ------------------------------------------------------------------------------------------------------------ detection
def _days(det: Any) -> dict:
    """The lines of every day a line was cut in part, by date of service and payer group, built once a run."""
    idx = det.__dict__.get("_part_cut_days")
    if idx is None:
        cut = {lk for lk, adj in det.adj.items() if amount(adj)}
        want = {(l.get("service_date"), l.get("payer_group")) for l in det.lines if l["line_key"] in cut and l.get("service_date")}
        idx = det._part_cut_days = defaultdict(list)
        for l in det.lines if want else ():
            key = (l.get("service_date"), l.get("payer_group"))
            if key in want and l.get("procedure_code") and l.get("claim_status_code") in ("1", "19"):
                idx[key].append(l)
    return idx


def _answered(x: Mapping) -> str:
    return x.get("payment_date") or x.get("txn_payment_date") or ""


def _day(det: Any, l: Mapping, at_cut: bool = False) -> list[dict]:
    """The other lines of the patient's day at this payer, each bill as its newest answer has it; `at_cut`: as the answer the payer
    had when it cut the line has it (the bill's newest of that day or before; one answered only since, its first). One person by
    the member id and the name (detect._day_person), never by the name alone."""
    from .states import bill_of
    rows = [x for x in _days(det).get((l.get("service_date"), l.get("payer_group")), ()) if x["line_key"] != l["line_key"]]
    answers: dict[str, set] = defaultdict(set)
    for x in rows:
        answers[bill_of(x.get("patient_control_number"))].add((_answered(x), x["claim_key"]))
    pick = {}
    for b, every in answers.items():
        then = {a for a in every if a[0] <= _answered(l)} if at_cut else every
        pick[b] = (max(then) if then else min(every))[1]
    me = det._ident_of(l.get("claim_key"))
    return [x for x in rows if x["claim_key"] == l["claim_key"]
            or (x["claim_key"] == pick[bill_of(x.get("patient_control_number"))] and det._day_person(me, det._ident_of(x["claim_key"])))]


def _same(det: Any, l: Mapping, code: str, cents: int) -> list[dict]:
    """The services of that day the payer allowed exactly the cut (or one reason's part of it), a visit before a pathology reading
    before another procedure: as it had their bills when it made the cut, else as their newest answers have them. Read once."""
    got, key = det.__dict__.setdefault("_part_cut_same", {}), (l["line_key"], cents)
    if key not in got:
        rank, hits = {"visit": 0, "pathology": 1, "service": 2}, []
        for at_cut in (True, False):
            hits = hits or sorted((x for x in _day(det, l, at_cut) if x["procedure_code"] != code and (x.get("allowed_cents") or 0) > 0
                                   and abs(x["allowed_cents"] - cents) <= SAME_CENTS), key=lambda x: (rank[kind(x["procedure_code"])], x["line_key"]))
        got[key] = hits
    return got[key]


def _since(det: Any, l: Mapping, x: Mapping) -> Mapping | None:
    """The answer that stands today for service `x` (_same): the newest of its bill that allows the code and was not taken back; None
    where the payer took its payment back since the cut, so that it pays nothing for the service now."""
    from .states import bill_of
    b = bill_of(x.get("patient_control_number"))
    rows = [y for y in _days(det).get((l.get("service_date"), l.get("payer_group")), ())
            if y["procedure_code"] == x["procedure_code"] and bill_of(y.get("patient_control_number")) == b and (y.get("allowed_cents") or 0) > 0
            and ((y.get("paid_cents") or 0) <= 0 or (det.standing.get(y["line_key"]) or 0) > 0)]
    return max(rows, key=lambda y: (_answered(y), y["claim_key"], y["line_key"] == x["line_key"]), default=None)


def _pair(det: Any, l: Mapping, code: str, cents: int, reason: str) -> dict:
    """What the item keeps of the cut (evidence 'part_cut'): its cents and reason (`group`: whose, where it is not CO); `with`, the
    service it was bundled with: the
    one of that day the payer allowed exactly the cut (_same), `gone` where the payer took its payment back since; `fix`, the
    modifier that pair lacked when the payer made the cut (missing), with the day an answer since carried it (`done`) and that
    answer's modifiers (`as`): the visit was corrected as the step asks, and the cut line's own claim still has to be; `biopsy`, a
    biopsy of that day a pathology reading may belong to; `twice`, another line the same amount was taken out of; `parts`, where the payer
    gave several amounts and each has a service of its price, or no service has the price of the whole: each with its service, if one is."""
    from .states import bill_of
    out: dict = {"cents": cents, "carc": reason}
    cuts = [(group, rc, a) for group, rc, a in det.adj.get(l["line_key"]) or () if group in ("CO", "PI", "OA") and rc in CARCS and (a or 0) > 0]
    whose = Counter()
    for group, rc, a in cuts:
        whose[group] += a if rc == reason else 0
    if whose and whose.most_common(1)[0][0] != "CO":
        out["group"] = whose.most_common(1)[0][0]
    day = _day(det, l)
    mine = bill_of(l.get("patient_control_number"))
    own: list[tuple[int, Any]] = []
    if len(cuts) > 1 and sum(a for _g, _rc, a in cuts) == cents:
        named: set[str] = set()
        for a in sorted((a for _g, _rc, a in cuts), reverse=True):
            x = next((x for x in _same(det, l, code, a) if x["line_key"] not in named), None)
            named.update([x["line_key"]] if x else ())
            own.append((a, x))
    # (each reason's own amount says more than their sum, which a third service can have the price of by chance)
    same = [] if own and all(x for _a, x in own) else _same(det, l, code, cents)
    if same:
        x = same[0]
        mods = [m for m in x.get("modifiers_list") or [] if m]
        out["with"] = {"code": x["procedure_code"], "modifiers": ",".join(mods), "allowed": x.get("allowed_cents") or 0,
                       "bill": x.get("patient_control_number"), "same_bill": bill_of(x.get("patient_control_number")) == mine}
        paid_on = _answered(x)
        if paid_on and paid_on != _answered(l):
            out["with"]["paid_on"] = paid_on
        now, fix = _since(det, l, x), missing(code, l.get("modifiers_list"), x["procedure_code"], mods)
        if now is None:
            out["with"]["gone"] = True          # (nothing is left to bundle the line with, and no modifier to add)
        elif fix:
            out["fix"] = fix
            late = [m for m in now.get("modifiers_list") or [] if m]
            if now["claim_key"] != x["claim_key"] and not missing(code, l.get("modifiers_list"), x["procedure_code"], late):
                out["fix"] = dict(fix, done=_answered(now), **{"as": ",".join(late)})
        if kind(x["procedure_code"]) == "pathology":
            b = next((y for y in sorted(day, key=lambda y: y["line_key"]) if y["procedure_code"] in BIOPSIES), None)
            if b:
                out["biopsy"] = {"code": b["procedure_code"], "modifiers": ",".join(m for m in b.get("modifiers_list") or [] if m),
                                 "bill": b.get("patient_control_number")}
    elif own:
        out["parts"] = []
        for a, x in own:
            out["parts"].append({"cents": a})
            if x:
                out["parts"][-1].update(code=x["procedure_code"], modifiers=",".join(m for m in x.get("modifiers_list") or [] if m),
                                        bill=x.get("patient_control_number"), same_bill=bill_of(x.get("patient_control_number")) == mine)
    twice = sorted({y["procedure_code"] for y in day if y["procedure_code"] != code
                    and abs((amount(det.adj.get(y["line_key"])) or (0, ""))[0] - cents) <= SAME_CENTS})
    if twice:
        out["twice"] = twice
    return out


def _matched(det: Any, l: Mapping, code: str, cents: int) -> bool:
    """Whether the cut is exactly what the payer allowed another service of that day (_same)."""
    return bool(_same(det, l, code, cents))


def _rate_key(det: Any, l: Mapping, code: str) -> tuple:
    """The code, in the year, setting and part of the service the line bills, as detect.yard_obs keeps the payer's own answers."""
    from .detect import component_of
    return (det._rate_group(l), str(l.get("year") or ""), code, l.get("pos_class") or "office", component_of(l.get("modifiers_list")))


def _cut_answers(det: Any) -> dict[tuple, dict[int, int]]:
    """What the payer's cut lines were left at, per unit, how many bills each (_rate_key), built once a run: the standing answers
    of a first procedure whose cut is no service's price that day. One that is, is a cut, however often the same visit stands beside it."""
    idx = det.__dict__.get("_part_cut_left")
    if idx is None:
        from .codes import is_unlisted
        from .states import bill_of
        bills: dict[tuple, dict[int, set]] = defaultdict(lambda: defaultdict(set))
        for l in det.lines:
            adj = det.adj.get(l["line_key"]) or ()
            cut, code = amount(adj), l.get("procedure_code")
            if not cut or not code or (l.get("allowed_cents") or 0) <= 0 or l.get("claim_status_code") not in ("1", "19") \
                    or l.get("original_procedure_code") or l["pricing_mod"] or (l.get("surg_rank") or 0) > 1 or is_unlisted(code) \
                    or any(rc == "59" for _g, rc, _a in adj) or det._gone(l) or _matched(det, l, code, cut[0]):
                continue
            per = int(round(l["allowed_cents"] / max(det.paid_units_of(l), 1)))
            bills[_rate_key(det, l, code)][per].add((bill_of(l.get("patient_control_number")), l.get("service_date")))
        idx = det._part_cut_left = {k: {per: len(v) for per, v in by.items()} for k, by in bills.items()}
    return idx


def _its_price(det: Any, l: Mapping, code: str, allowed: int, units: float) -> bool:
    """Whether what the line was allowed is simply what the payer allows the code: more than half of its own answers of that year
    agree on it, the ones it cut as bundled counted with the others (two, one of them with no cut on it, else three; a later
    procedure's halves left out), or its product's do (detect._own_product_amount). Some payers put their whole usual write-down,
    or a part of it, under CO-97 every time: that is their price, and nothing is short."""
    per = int(round(allowed / max(units, 1)))
    key = _rate_key(det, l, code)
    plain = det.yard_obs.get(key) or {}
    every = det._halves_dropped(Counter(plain) + Counter(_cut_answers(det).get(key) or {}), code)
    n = every.get(per, 0)
    if n >= (2 if plain.get(per) else 3) and n * 2 > sum(every.values()):
        return True
    return units == 1 and not _matched(det, l, code, amount(det.adj.get(l["line_key"]) or ())[0]) \
        and det._own_product_amount(l, code, allowed, 0)


def _own_usual(det: Any, l: Mapping, code: str, r: Mapping | None) -> bool:
    """Whether what the payer usually allows for the code is known from its own answers: a clear majority of them, or the few it
    has where they agree (detect._few_own). Never another year's, another plan's or another payer's amounts."""
    from .detect import FULL_SHARE, professional_service
    if l["pricing_mod"]:
        return False
    if r:
        return r["share"] >= FULL_SHARE and not r.get("plan_unknown") and not r.get("later_year")
    key = _rate_key(det, l, code)
    theirs = l.get("provider_tier") == "nonphysician" and professional_service(code)
    return any(det._few_own(key[0], det._base(l), *key[1:], np) for np in ((True, False) if theirs else (False,)))


def _place(det: Any, c: Mapping, units: float) -> tuple[int, str, int]:
    """(place, words, back) of a reducible procedure among the patient's procedures of that day at this payer, the highest-valued
    first, in detect's order (Detector._rank_day: what each is worth, then what the payer priced it at before any cut, then the line;
    of two at one price, the one with more of it left: a payer calls a later procedure's half bundled too). The day is its own
    claim's procedures and the clinician's other bills (Detector._day_procedures: denied ones too), with those detect adds for a
    day of split claims: a bill that names no clinician, by its payee, and one seen only on the practice's claim file
    (Detector._settle_mppr_candidates left them in `day`). `back`: what the payer paid the others above their own places, which a
    right order of the day takes back."""
    from .states import bill_of
    l = c["line"]
    rows = list(det._day_procedures(l))
    have = {(bill_of(x.get("patient_control_number")), x.get("procedure_code")) for x in rows}
    bills = {b for b, _code in have}
    newest: dict[str, tuple] = {}
    for x in c["day"]:
        if x.get("claim_key"):
            b = bill_of(x.get("patient_control_number"))
            newest[b] = max(newest.get(b, ("", "")), (_answered(x), x["claim_key"]))
    for x in c["day"]:
        b = bill_of(x.get("patient_control_number"))
        if (b, x.get("procedure_code")) not in have and (not x.get("claim_key") or (b not in bills and (_answered(x), x["claim_key"]) == newest[b])):
            rows.append(x)
    worth = {x["line_key"]: det._procedure_worth(x, c["fac"])[0] for x in rows}
    rows = [x for x in rows if worth[x["line_key"]]]
    n_of = {x["line_key"]: det._day_units(x) for x in rows}

    def order(x: Mapping) -> tuple:
        n = n_of[x["line_key"]]
        return -worth[x["line_key"]], -int(round(priced(det, x) / n)), -int(round((x.get("allowed_cents") or 0) / n)), x["line_key"]
    n_me = int(units) if units == int(units) else 1
    me = (-det._procedure_worth(l, c["fac"])[0], -int(round(c["price"] / n_me)), -int(round(c["allowed"] / n_me)), l["line_key"])
    above = sorted((x for x in rows if order(x) < me), key=order)
    n, why = sum(n_of[x["line_key"]] for x in above), ""
    if n:
        top = above[0]
        where = "on this claim" if top.get("claim_key") == l.get("claim_key") else "on the patient's other claim that day"
        why = (f": the day's {top.get('procedure_code')} {where} is worth more (${worth[top['line_key']] / 100:,.2f})"
               + (f" and {n - 1} more" if n > 1 else ""))
    back, at = 0, 0
    for _o, x in sorted([(me, None)] + [(order(x), x) for x in rows], key=lambda t: t[0]):
        if x is None:
            at += n_me
            continue
        w, due = worth[x["line_key"]], 0
        for _k in range(n_of[x["line_key"]]):
            due += w if not at else int(w * det.mppr_pct({"rate_base": det._base(l), "surg_rank": 2 if at == 1 else 3})[0] + 0.5)
            at += 1
        got = x.get("allowed_cents")                # (its answer not on file: counted as paid in full, as detect's day does)
        back += max(0, (w * n_of[x["line_key"]] if got is None else got) - due)
    return 1 if not n else 2 if n == 1 else 3, why, back


def _worth(det: Any, c: Mapping, units: float, r: Mapping | None, own: bool, place: int, why: str) -> tuple[int | None, str]:
    """What the line should have brought by the cut alone, and the words that say why: never more than its price (what the payer
    itself allowed it before the cut), nor than the payer's usual amount for the units billed where its own answers show one
    (`own`), at the payer's share for a later procedure (the same payer also calls that half "bundled" where the first procedure
    is on another claim: its usual price, no cut to ask about). The share is taken once: a price already at the half is what the
    line was owed, and what was cut off it is owed.
    Where nothing of the payer's says what the code brings, its own price is all there is: what it allowed and what it cut,
    together under the charge, or with its later-procedure reduction (CARC 59) on the line; a later procedure's at the share of
    what it priced the service at before both, which the two together can be. Where the cut took all the rest of the charge, the
    reason took the usual write-down as well and no price was named: the payer's own answers for the code bound it, as they
    size a denial, and with none there is nothing to say (None: what another payer allows is not this one's price). (A reason
    that comes off the payment, as Medicare's 2 percent does, says nothing of the price.)"""
    l, code, price, later = c["line"], c["code"], c["price"], c["later"]
    before = "what the payer allowed before the cut"
    if own:
        due, basis = det.line_expected(dict(l, allowed_cents=0, surg_rank=place), code, units)
        return (due, f"{basis}{why}") if due and due < price else (price, before)
    if later or place >= 2:
        # its place is a later one, by the payer's own word or by the day's: the share of what it priced the whole service at
        pct, _whose = det.mppr_share({"rate_base": det._base(l), "payer_group": l.get("payer_group"), "surg_rank": max(place, 2)})
        share = int(round((price + later) * pct))
        if share < price:
            return share, f"{int(pct * 100)}% of the ${(price + later) / 100:,.2f} the payer priced it at, as a later procedure of the day"
    if later or price < (l.get("charge_cents") or 0) - SAME_CENTS:
        return price, before
    if r and not r.get("plan_unknown") and not r.get("later_year") and not l["pricing_mod"]:
        due, basis = det.line_expected(dict(l, allowed_cents=0, surg_rank=place), code, units)      # (its own answers, that do not agree)
        if due:
            return min(due, price), basis
    return None, ""


def read(det: Any, l: dict, code: str, adj: list, paid: int, allowed: int, orig: Any, rarc: str | None, copies: set,
         to_pt: dict | None) -> dict | bool:
    """detect's line rules hand each line the payer answered as primary. False: nothing was cut as bundled, or too little to ask for
    by itself (the owner's 3 percent and $1, detect.short_enough): the rule for short payments reads the line as it stands. True:
    nothing more to read on it (a copy of an answer, a second payer's share). Else the line as the payer priced it before the cut:
    the rule for short payments reads that, with every check it has, and what it finds the price short joins the cut's own item
    (join), one item for the line (settle). A line the payer put wholly on the patient (paid $0; `to_pt`, as the line rules read
    it: detect._rate_on_patient) is read as a paid one: the difference is then the patient's or the payer's to pay."""
    from .detect import short_enough
    cut = amount(adj)
    if not cut or allowed <= 0 or orig or not (paid or to_pt):
        return False
    if l["line_key"] in copies:
        return True
    if det._second_payers_answer(l):
        det.ema_counts["after_other_payer_not_rated"] += 1
        return True
    det.ema_counts["part_cut_n"] += 1
    cents, reason = cut
    price = allowed + cents
    if not short_enough(cents, price, 0 if to_pt else None):
        return False
    c = {"line": l, "code": code, "allowed": allowed, "cents": cents, "reason": reason, "price": price, "rarc": rarc, "to_pt": to_pt,
         "under": 0, "under_basis": "", "day": [], "fac": frozenset(),
         "later": sum(a or 0 for g, rc, a in adj if rc == "59" and g in ("CO", "PI", "OA") and (a or 0) > 0)}
    det.__dict__.setdefault("_part_cuts", {})[l["line_key"]] = c
    return dict(l, allowed_cents=price, **{AT_PRICE: c})


def priced(det: Any, x: Mapping) -> int:
    """What the payer priced a line at, the part it then called bundled with it (read), else what it allowed. The day's order of
    procedures goes by it from every line of the day (detect._rank_day, _place): of two procedures of equal worth one is the first,
    never each in its own reading, which asked for the day's missing half twice."""
    c = (det.__dict__.get("_part_cuts") or {}).get(x["line_key"])
    return c["price"] if c else x.get("allowed_cents") or 0


def came_first(det: Any, x: Mapping, l: Mapping) -> bool:
    """Whether the payer had priced `x` above `l`, on the same claim, until it cut part of `x` as bundled. The claim's own order goes
    by what was allowed (surg_rank), so `l`, rightly at its half, then reads as the claim's first: the day has to hold `x` too."""
    return x["line_key"] in (det.__dict__.get("_part_cuts") or {}) and priced(det, x) > (l.get("allowed_cents") or 0)


def price_in_use(det: Any, l: Mapping, allowed: int, r: Mapping) -> bool:
    """Whether the price before the cut (`l` as read() handed it on) is one the payer uses: its last year's schedule, a level of the
    clinician's own, a lower amount it allows routinely (the lists detect._emit_underpaid keeps). Those are asked for once for a
    payer and year, or are the owner's question: no part of one line's item, and the line joins no list for it. Counted."""
    from .detect import SECOND_RATE_MIN_LINES
    key, disc = r.get("key"), r.get("discount")
    full, level = det.yard.get(r.get("payer_key")), (det.__dict__.get("np_level") or {}).get((det._base(l), l.get("rendering_provider_npi")))
    used = bool(det._old_schedule_of(l, allowed, r) is not None
                or (disc and abs(allowed - disc["mode"]) <= 1)
                or (level and full and level["q"] < 1 and abs(allowed - full["mode"] * level["q"]) <= 100)
                or (key and key[1] == l["year"] and (det.yard_obs.get(r.get("payer_key")) or {}).get(allowed, 0) >= SECOND_RATE_MIN_LINES))
    det.ema_counts["part_cut_price_in_use"] += used
    return used


def join(l: Mapping, category: str, shortfall: int | None, evidence: Mapping | None) -> None:
    """What the rule for short payments finds the price before the cut short of (detect._emit, `l` as read() handed it on): kept for
    the cut's own item, never an item beside it."""
    if category == "underpayment" and (shortfall or 0) > 0:
        ev = evidence or {}
        l[AT_PRICE]["under"] = int(shortfall)
        l[AT_PRICE]["under_basis"] = str(ev.get("basis") or "") + (f"; {ev['policy_pct']:.0%} of it as a later procedure of the day"
                                                                   if ev.get("policy_pct") else "")


def hold(det: Any) -> None:
    """A visit with modifier 25 allowed at half beside a minor procedure, its other half called bundled, is one of the payer's
    halved visits whatever the reason: held as those are (stakes.em25_hold). Where the payer does it as a practice, the owner has one
    question about it and the line no item of its own; else it is an item like any other cut (settle)."""
    from . import stakes
    from .detect import FULL_SHARE
    for c in (det.__dict__.get("_part_cuts") or {}).values():
        l = c["line"]
        if kind(c["code"]) != "visit" or "25" not in (l.get("modifiers_list") or []):
            continue
        rate, _basis, r = det.usual_rate(l, c["code"])
        if rate and r and r["share"] >= FULL_SHARE and not r.get("plan_unknown") and not r.get("later_year"):
            thin = not det._backed(r)
            if not thin or stakes.em25_thin(det, l, r):
                c["held"] = stakes.em25_hold(det, l, c["allowed"], min(rate, l.get("charge_cents") or rate), r, None, thin=thin)


def _bonus_and_withheld(adj: Iterable) -> tuple[int, int]:
    """(a bonus the payer added to the line's payment: CO-144 below zero; what it kept of the payment as sequestration, CO-253), in cents."""
    rows = list(adj)
    return (-sum(a for _g, rc, a in rows if rc == "144" and (a or 0) < 0), sum(a for g, rc, a in rows if g in ("CO", "OA") and rc == "253" and (a or 0) > 0))


def settle(det: Any) -> None:
    """After the line rules and the day's order of procedures: the item of each line cut in part as bundled, or none where what was
    left is what the line was owed. It asks for all that is missing: the cut, and what the price before it was short of by the
    rule for short payments (join). Never a line at its own plan's amount, or at what the payer allows the code anyway
    (_its_price). A cut that is no visit's or reading's price can be the payer's order of the day's procedures: it is owed no more
    than the day as a whole."""
    from .detect import ADD_ON_CODES, _fid, _on_pt_words, _usd, is_surgical, short_enough
    asked = det.__dict__.pop("_em25_lines", None) or ()

    def none(c: Mapping, counter: str) -> None:
        """No item: counted, and one an earlier release listed for the line leaves by the route the self-check knows."""
        det.ema_counts[counter] += 1
        det.ema_counts[counter + "_cents"] += c["cents"]
        fid = _fid("UNDERPAID_VS_OWN_RATE", c["line"]["line_key"])
        if fid not in det.findings:
            det._retire(fid, counter)
    for lk, c in (det.__dict__.get("_part_cuts") or {}).items():
        if c.get("held") and lk in asked:
            continue                                    # the owner's one question about the payer's halved visits has it
        l, code, allowed, price, cents, to_pt = (c[k] for k in ("line", "code", "allowed", "price", "cents", "to_pt"))
        units = max(det.paid_units_of(l), det.billed_units(l))
        if det._own_plan_amount(l, code, allowed) or _its_price(det, l, code, allowed, units):
            none(c, "part_cut_at_usual")
            continue
        _rate, _basis, r = det.usual_rate(l, code)
        own, reducible = _own_usual(det, l, code, r), is_surgical(code) and code not in ADD_ON_CODES
        place, why, back = _place(det, c, units) if reducible else (0, "", 0)
        if c["later"] and reducible:
            place = max(place, 2)
        ev = dict(_pair(det, l, code, cents, c["reason"]), price=price)
        w = ev.get("with")
        bonus, withheld = _bonus_and_withheld(det.adj.get(lk) or ())
        if c["under"] and bonus:
            # a payer's bonus shown apart on the line (a negative CO-144) is on the amounts its usual price is read on, never money the
            # line's price is short of (24 Dec 2026): what is missing is the cut
            left = c["under"] - bonus
            c["under"] = left if left > 0 and short_enough(left, price + left, 0 if to_pt else None) else 0
        if c["under"]:
            expected, basis = price + c["under"], c["under_basis"]
        else:
            expected, basis = _worth(det, c, units, r, own, place, why)
        if not expected:
            none(c, "part_cut_no_price")
            continue
        if back and own and not c["under"] and (not w or is_surgical(w["code"])):
            due, _basis = det.line_expected(dict(l, allowed_cents=0, surg_rank=place), code, units)
            if due and due - back < expected:
                expected, basis = due - back, f"{basis}, less {_usd(back)} the payer paid the day's other procedures above their places"
        short = expected - allowed
        off = int(round(short * withheld / allowed)) if short > 0 and withheld else 0
        if off:
            # the 2 percent Medicare (and a Medicare Advantage plan that does as it does) keeps of what it pays comes off this money too
            short, expected, ev["withheld"] = short - off, expected - off, off
            basis = f"{basis}, less the 2 percent the payer keeps of what it pays (sequestration)"
        if not short_enough(short, expected, 0 if to_pt else None):
            none(c, "part_cut_at_usual")
            continue
        if c["under"]:
            ev["under_usual"] = c["under"]
        who = det._plan_label(l, "short") or l["payer_group"]
        title = (f"{code} {'allowed' if to_pt else 'paid'} in part: {_usd(cents)} cut as bundled" + (f" with {w['code']}" if w else "")
                 + (f", and {_usd(c['under'])} below its usual amount" if c["under"] else
                    f", {_usd(short)} of it owed" if abs(cents - short) > SAME_CENTS else "") + f" ({who}){_on_pt_words(to_pt)}")
        (det.__dict__.get("retired") or {}).pop(_fid("UNDERPAID_VS_OWN_RATE", lk), None)      # (its price's own rules may have let it go)
        det._emit(SIGNAL, "underpayment", "medium", "correct_and_resubmit" if ev.get("fix") else "appeal", title, l, expected, short,
                  c["reason"], c["rarc"], {"basis": basis, "part_cut": ev, **({"to_patient": to_pt} if to_pt else {})},
                  id_signal="UNDERPAID_VS_OWN_RATE")
    det.__dict__.pop("_part_cuts", None)


# ------------------------------------------------------------------------------------------------------------ the words
def of(f: Mapping) -> dict:
    """The item's cut (evidence 'part_cut'), {} for any other item."""
    if f.get("signal") != SIGNAL:
        return {}
    ev = f.get("evidence")
    if isinstance(ev, str):
        try:
            ev = json.loads(ev or "{}")
        except ValueError:
            return {}
    got = (ev or {}).get("part_cut")
    return got if isinstance(got, dict) else {}


def clerical(f: Mapping) -> bool:
    """Whether the claim itself can still be put right (Medicare: by a reopening, for a year): the pair lacked a modifier when the
    payer made the cut, or no service is named, so one still can be missing, or the payer has taken back what it paid for the other
    service since. Never with the pair billed right and both paid: that is a dispute."""
    c = of(f)
    return bool(c.get("fix") or not c.get("with") or c["with"].get("gone"))


def still_open(f: Mapping, today: str) -> bool:
    """Whether a cut first found after its item's own window can still be asked for: a later one is open (states.windows: Medicare
    reopens a claim for a year; another payer's corrected-claim limit), so it is an item as one found in time is."""
    from .states import windows
    return f.get("signal") == SIGNAL and any(x["date"] >= today for x in windows(dict(f)))


def reopened_from(f: Mapping) -> str | None:
    """The day a reopening's year runs from, where the claim to reopen is not the cut line's own: the missing modifier belongs on the
    other service, on a claim Medicare answered on another day. None where it is the line's own claim, or the other was corrected since."""
    fix, w = of(f).get("fix") or {}, of(f).get("with") or {}
    if not fix or fix.get("done") or w.get("same_bill") or str(fix.get("to")) != str(w.get("code")) or str(fix.get("to")) == str(f.get("procedure_code")):
        return None
    return w.get("paid_on")


def _mode(f: Mapping, late: str | None) -> str:
    """The request that gets the money back: a missing modifier goes as Medicare's reopening or a corrected claim, a pair billed
    right as a dispute (Medicare: a redetermination; a payer that hears no dispute of an ordinary claim, Kentucky Medicaid: the
    claim again with the note), and past the item's own window what the later one takes (`late`: states.windows' process)."""
    from .states import no_appeal           # (states reads this module too)
    fix, medicare = bool(of(f).get("fix")), f.get("payer_kind") == "medicare"
    if late == "reopening" and not fix:
        return "modifier only: reopening"
    if late == "corrected" and not fix:
        return "modifier only: corrected claim"
    if fix:
        return "reopening" if medicare else "dispute" if late == "appeal" else "corrected claim"
    return "redetermination" if medicare else "claim again" if no_appeal(f) else "dispute"


def _reason(f: Mapping) -> str:
    """The cut's reason as the remittance has it, with its own group: CO-97, PI-97, OA-97."""
    return f"{of(f).get('group') or f.get('carc_group') or 'CO'}-{of(f).get('carc')}"


def _named(f: Mapping) -> list[dict]:
    """The services a cut made of several amounts was taken for, where every amount is the price of one of that day; else []."""
    parts = of(f).get("parts") or []
    return parts if all(p.get("code") for p in parts) else []


def _tag(code: Any, mods: Any) -> str:
    m = [x for x in str(mods or "").split(",") if x]
    return f"{code}-{'-'.join(m)}" if m else str(code)


def decided(f: Mapping) -> tuple[str, str] | None:
    """(visit, surgery) where the pair is a visit billed with modifier 57 and a procedure with a 90-day global period. The surgery's
    payment takes in every visit of that day but the one where it was decided, so the note has to show that decision; a separate
    problem is not the question."""
    from .codes import GLOBAL_DAYS
    w = of(f).get("with") or {}
    pair = ((str(f.get("procedure_code")), f.get("modifiers")), (str(w.get("code")), w.get("modifiers")))
    return next(((visit, other) for (visit, mods), (other, _m) in (pair, pair[::-1])
                 if kind(visit) == "visit" and "57" in str(mods or "").split(",") and GLOBAL_DAYS.get(other) == 90), None)


def head(f: Mapping, usd: Any, refs: str = "", left: str = "") -> str:
    """The verdict's words: what was allowed, what was due, what was taken off and for which service, and why it is no ordinary
    write-down. left: why less than the whole difference is counted (story._sum_words), said right after it."""
    c, code, grp = of(f), f.get("procedure_code"), item_payer(f)
    cents, short, w, fix = int(c.get("cents") or 0), int(f.get("shortfall_cents") or 0), c.get("with") or {}, c.get("fix") or {}
    under = int(c.get("under_usual") or 0)
    gap = int(f.get("expected_cents") or 0) - int(f.get("allowed_cents") or 0)
    out = (f"Paid in part, and the rest cut as bundled: {grp} allowed {usd(f.get('allowed_cents'))} for {code} where "
           f"{usd(f.get('expected_cents'))} was due{f' {refs}' if refs else ''}, {usd(max(gap, short))} less.{left} It looks like a normal write-down, "
           f"but it is money taken off this service: {_reason(f)} says "
           f"\"{PLAIN.get(str(c.get('carc')), 'bundled')}\"")
    out += f", {usd(cents)} in all." if abs(cents - short) > SAME_CENTS else "."
    owed = f"the {usd(short)} is owed."
    if under:
        out += (f" The other {usd(under)} is the price: before the cut {grp} allowed {usd(c.get('price'))}, below what it usually "
                "allows.")
        owed = f"the {usd(cents)} is owed too; the {usd(under)} is owed either way."
    parts = _named(f)
    if parts:
        return (out + f" The {usd(cents)} is exactly what {grp} allowed the same day for "
                + " and ".join(f"{_tag(p['code'], p.get('modifiers'))} ({usd(p['cents'])})" for p in parts)
                + f". If they were separate services from the {code}, {owed}")
    if not w:
        return out + f" The remittance does not say which service. If {code} was separate from the other service of that day, {owed}"
    out += (f" {usd(cents)} is exactly what {grp} allowed the same day for {_tag(w.get('code'), w.get('modifiers'))} on "
            f"{'the same bill' if w.get('same_bill') else 'another bill'}")
    if w.get("gone"):
        return out + (f". It took that payment back since and pays nothing for the {w.get('code')} now, so the {usd(short)} is owed whatever "
                      "the note says.")
    if fix:
        out += f", and the {fix['to']} went out without modifier {fix['add']}"
        if fix.get("done"):
            out += f" at the time (it was answered again since as {_tag(w.get('code'), fix.get('as'))})"
    at = decided(f)
    return out + (f". If the {at[1]} was decided at that visit (modifier 57), {owed}" if at else f". If the two were separate services, {owed}")


def _separate(f: Mapping, c: Mapping) -> tuple[str, str]:
    """(the question the note answers, when the cut is right), by what the two services are."""
    code, w = str(f.get("procedure_code")), str((c.get("with") or {}).get("code"))
    at = decided(f)
    if at:
        return f"was the {at[1]} decided at the {at[0]}, the visit of that day?", f"If the {at[1]} was already planned before that visit"
    if "visit" in (kind(code), kind(w)):
        visit, beside = (code, w) if kind(code) == "visit" else (w, code)
        return (f"was the {visit} about a problem separate from the {beside}, or more than the usual check before it?",
                f"If the {visit} was only the usual check before the {beside}")
    if "pathology" in (kind(code), kind(w)):
        path, beside = (code, w) if kind(code) == "pathology" else (w, code)
        mohs = beside in MOHS
        return (f"did the {path} read a specimen from another spot than the {beside}{' (the Mohs surgery)' if mohs else ''}?",
                f"If the {path} read {'the slides of the Mohs layers themselves' if mohs else f'the tissue of the {beside} itself'}")
    return f"were the {code} and the {w} done at different spots, or as separate procedures?", "If one of the two was a part of the other"


def fix_words(f: Mapping, claim: bool = True) -> str:
    """The change to the claim: 'Add modifier 25 to 99213 (claim ...)', '' where nothing is known to be missing. Where the other
    service was answered again with it since, the cut line's own claim goes again. claim=False: no claim number, for a row's or an
    export's line."""
    c = of(f)
    fix, w = c.get("fix") or {}, c.get("with") or {}
    if not fix:
        return ""
    if fix.get("done"):
        where = f" (claim {w['bill']})" if claim and w.get("bill") and not w.get("same_bill") else ""
        own = f"the {f.get('procedure_code')}'s own claim"
        return ((f"Ask Medicare to reopen {own}" if f.get("payer_kind") == "medicare" else f"Send {own} again")
                + f", now that the {w.get('code')} is on file as {_tag(w.get('code'), fix.get('as'))}{where}")
    where = f" (claim {w['bill']})" if claim and str(fix.get("to")) == str(w.get("code")) and w.get("bill") and not w.get("same_bill") else ""
    return f"Add modifier {fix['add']} to {fix['to']}{where}"


def step(f: Mapping, usd: Any, day: Any, portal: str, late: str | None = None, shut: str = "") -> tuple[str, list[str], str, list[str]]:
    """(what to do, its steps, who, the buttons): read the note first, then the request that gets the money back, by what the pair
    lacked and by payer, and when the cut is right. late: the later window's process, where the item's own has closed. shut: the
    words that say the payer's corrected-claim limit has passed, '' while it is open."""
    c, code, grp = of(f), f.get("procedure_code"), item_payer(f)
    short, w, fix = usd(f.get("shortfall_cents")), c.get("with") or {}, c.get("fix") or {}
    mode, medicare, on, gone = _mode(f, late), f.get("payer_kind") == "medicare", day(f.get("service_date")), w.get("gone")
    under = int(c.get("under_usual") or 0)
    pay = f"pay the {code} without the cut{' and at its usual amount' if under else ''}, {short} more"
    drop = f"ask for the {usd(under)} alone, the part its price is below the usual amount" if under else LET_GO
    add = fix_words(f)
    add = add[:1].lower() + add[1:]
    ask = {
        "reopening": f"ask Medicare for a reopening on {portal} or by phone: {add}, and {pay}",
        "corrected claim": f"{add}, send that as a corrected claim (frequency 7), and ask {grp} to {pay}",
        "redetermination": f"file a redetermination with the note, and ask Medicare to {pay}",
        "dispute": f"dispute the cut with the note, and ask {grp} to " + (f"read the {fix['to']} with modifier {fix['add']} and {pay}" if fix else pay),
        "claim again": f"send a corrected or new claim with the note, and ask {grp} to {pay}",
        "modifier only: reopening": f"ask Medicare for a reopening on {portal} or by phone to add the modifier that was missing, and {pay}",
        "modifier only: corrected claim": f"send a corrected claim that adds the modifier that was missing, and ask {grp} to {pay}",
    }[mode]
    if fix.get("done"):
        # the visit was corrected since, as an earlier step asked: what is left is the cut line's own claim
        since = f"the {w.get('code')} was answered again as {_tag(w.get('code'), fix.get('as'))} on {day(fix['done'])}, so "
        ask = {"reopening": f"ask Medicare for a reopening of the {code}'s own claim on {portal} or by phone: {since}{pay}",
               "corrected claim": f"send the {code}'s own claim again as a corrected claim (frequency 7): {since}ask {grp} to {pay}",
               "dispute": f"dispute the cut with the note: {since}ask {grp} to {pay}"}[mode]
    steps = []
    if gone:
        ask = {"redetermination": f"File a redetermination, and ask Medicare to {pay}", "dispute": f"Dispute the cut, and ask {grp} to {pay}",
               "claim again": f"Send a corrected or new claim, and ask {grp} to {pay}",
               "modifier only: reopening": f"Ask Medicare for a reopening on {portal} or by phone (it reopens a claim for a year), to {pay}",
               "modifier only: corrected claim": f"Send the {code}'s claim again as a corrected claim (frequency 7), and ask {grp} to {pay}"}[mode]
        action = (f"{ask}. {grp} took back what it paid for the {w['code']}, so nothing is left to bundle the {code} with: the cut is owed "
                  "whatever the note says.")
        steps.append((f"The {w['code']} is on claim {w['bill']}. " if w.get("bill") and not w.get("same_bill") else "")
                     + f"If {grp} pays it again, the note decides whether the cut is right.")
    elif w:
        (q, right), at = _separate(f, c), decided(f)
        action = f"Read the note of {on}: {q} If yes, {ask}. {right}, the cut is right: {drop}."
        if w.get("bill") and not w.get("same_bill"):
            steps.append(f"The {w['code']} is on claim {w['bill']}.")
        if not fix:
            steps.append(f"The claims say it already ({_tag(code, f.get('modifiers'))} beside {_tag(w['code'], w.get('modifiers'))})"
                         + (": " if mode == "claim again" else ", so a corrected claim changes nothing: ")
                         + f"the note has to show {f'the {at[1]} was decided at that visit' if at else 'the two were separate'}.")
    else:
        parts = c.get("parts") or []
        if _named(f):
            which = " and the ".join(f"{p['code']} ({usd(p['cents'])}{', claim ' + str(p['bill']) if p.get('bill') and not p.get('same_bill') else ''})"
                                     for p in parts)
            action = (f"Read the note of {on}: were the {which} separate services from the {code}? If every one was, {ask}. If only some were, "
                      f"ask for their amounts alone. If none was, the cut is right: {drop}.")
        else:
            at = (f"services {grp} allowed at " + " and at ".join(usd(p["cents"]) + (f" (the {p['code']})" if p.get("code") else "") for p in parts)
                  if parts else f"a service {grp} allowed at {usd(c.get('cents'))}")
            action = (f"Find what the {code} was bundled with: look in the patient's other claims of {on} for {at}, or ask {grp}. If the note "
                      f"shows the {code} was a separate service, {ask}. If it was a part of the other service, the cut is right: {drop}.")
        steps.append("If the other service went out without its modifier (25 on a visit, 59 or XS on a pathology reading or a procedure), "
                     + ("ask Medicare for a reopening to add it, within a year of the remittance." if medicare else
                        f"say so in the dispute: {shut}." if shut else "send a corrected claim that adds it (frequency 7)."))
    b = c.get("biopsy")
    if b and not gone:
        steps.append(f"The patient also had a biopsy that day, {_tag(b['code'], b.get('modifiers'))}{' (claim ' + str(b['bill']) + ')' if b.get('bill') else ''}: "
                     f"if the {w.get('code')} read its specimen, it is separate from the {code}.")
    if c.get("twice") and not gone:
        steps.append(f"The same {usd(c.get('cents'))} was also taken out of {' and '.join(c['twice'])} that day. {grp} allowed it once, so it "
                     "can come off once at most: ask for one of the two back even if the note shows nothing separate.")
    if mode == "reopening":
        steps.append("A reopening corrects a clerical error, such as a missing modifier. It takes no records, and Medicare gives it a year."
                     + (f" The year runs from the {code}'s own remittance." if fix.get("done") else
                        f" The year runs from each claim's own remittance, and the {w['code']}'s came "
                        f"{'first' if w['paid_on'] < str(f.get('payment_date') or '') else 'later'}, on {day(w['paid_on'])}."
                        if w.get("paid_on") else ""))
        steps.append("Write the reopening's reference number in Mark sent.")
    buttons = ([] if mode in ("reopening", "corrected claim", "claim again") or mode.startswith("modifier only") else ["build_packet"]) + [
        "copy_instructions", "mark_sent", "log_outcome"] + ([] if gone else ["let_go"])
    return action, steps, "Biller" if gone else "Coder, then the biller", buttons


def next_step(f: Mapping, late: str | None = None) -> str:
    """The row's and the export's "What to do", in one line."""
    code, w, under = f.get("procedure_code"), (of(f).get("with") or {}).get("code"), of(f).get("under_usual")
    mode, done = _mode(f, late), (of(f).get("fix") or {}).get("done")
    if (of(f).get("with") or {}).get("gone"):
        how = {"redetermination": "File a redetermination.", "dispute": "Dispute the cut.", "claim again": "Send a corrected or new claim.",
               "modifier only: reopening": "Ask Medicare for a reopening.",
               "modifier only: corrected claim": f"Send the {code}'s claim again as a corrected claim."}[mode]
        return f"The payer took back what it paid for {w}, so the cut is owed whatever the note says. {how}"
    how = {"reopening": fix_words(f, claim=False) + ("." if done else " by a Medicare reopening."),
           "corrected claim": f"{fix_words(f, claim=False)}{',' if done else ' on a corrected claim,'} and ask the payer to pay {code} in full.",
           "redetermination": "File a redetermination with the note.", "dispute": "Dispute the cut with the note.",
           "claim again": "Send a corrected or new claim with the note.",
           "modifier only: reopening": "Ask Medicare for a reopening to add the modifier that was missing.",
           "modifier only: corrected claim": "Send a corrected claim that adds the modifier that was missing."}[mode]
    at = decided(f)
    if at:
        owed, right = f"the {at[1]} was decided at the {at[0]}", "it was already planned before that visit"
    else:
        owed, right = f"{code} and {w or 'the service it was bundled with'} were separate services", "one was part of the other"
    return (f"Read the note: if {owed}, the cut is owed. {how} "
            + f"If {right}, {'ask only for the part its price is below the usual amount' if under else 'let it go'}.")


def letter(f: Mapping, money: Any, kinds: str = "") -> tuple[str, str, str]:
    """(subject, body, requested action): names the reason, the service it was bundled with and the modifier, and leaves what the
    note shows to the person who read it. It never says no reason was given, as the letter for a short payment does.
    kinds: the member's cost share, where the whole allowed amount went to it."""
    c, code = of(f), f.get("procedure_code")
    w, fix, short = c.get("with") or {}, c.get("fix") or {}, money(f.get("shortfall_cents"))
    under = int(c.get("under_usual") or 0)
    clerk = fix and f.get("payer_kind") == "medicare"         # a reopening takes no records
    shows = "" if clerk else ", as the enclosed note shows"
    other, at = _tag(w["code"], w.get("modifiers")) if w else "", decided(f)
    lines = [f"CPT {code} on the date of service above was allowed at {money(f.get('allowed_cents'))}. {money(c.get('cents'))} was taken off it "
             f"under reason code {_reason(f)} (\"{PLAIN.get(str(c.get('carc')), 'bundled')}\")."
             + (f" That is the amount the plan allowed the same day for {other}"
                + (f" on claim {w['bill']}." if w.get("bill") and not w.get("same_bill") else ".") if w else "")
             + (" That is the amount the plan allowed the same day for " + " and ".join(
                 f"{_tag(p['code'], p.get('modifiers'))} ({money(p['cents'])}{', claim ' + str(p['bill']) if p.get('bill') and not p.get('same_bill') else ''})"
                 for p in _named(f)) + "." if _named(f) else ""), ""]
    if w.get("gone"):
        lines.append(f"The plan has since taken back its payment for {other}, so it pays nothing for that service, and nothing is left for "
                     f"{code} to be included in.")
    elif at:
        lines.append(f"The visit, {at[0]}, was billed with modifier 57: the decision for {at[1]}, a procedure with a 90-day global period, was "
                     f"made at that visit{shows}, and the global surgical package does not include it: [describe the evaluation and the "
                     "decision for surgery].")
    elif w:
        lines.append(f"The two were separate services{shows}: [say what makes the {w['code']} separate from the {code}: another problem, "
                     "another lesion or specimen, another site or session].")
    else:
        lines.append(f"The {code} was a separate service{shows}: [say what it was reduced for and why it is separate]."
                     + ("" if _named(f) else " The remittance does not name the service it was reduced for; please name it."))
    lines.append("")
    if fix.get("done"):
        lines.append(f"Modifier {fix['add']} was missing when this was decided and has been added since ({_tag(w['code'], fix.get('as'))}). Please "
                     + (f"reopen the claim for {code} and pay it without the reduction." if clerk else
                        f"read {code} beside it again and pay it without the reduction."))
    elif fix:
        lines.append((f"Modifier {fix['add']} was left off {fix['to']}. Please reopen the claim to add it, a clerical error, and pay {code} "
                      "without the reduction.") if clerk else
                     f"Modifier {fix['add']} belongs on {fix['to']}. Please read the claim with it and pay {code} without the reduction.")
    else:
        lines.append(("The claims were billed with the modifier that says so. " if w and not w.get("gone") else "")
                     + f"Please pay {code} without the reduction.")
    if under:
        lines += ["", f"Before that reduction the plan had allowed {money(c.get('price'))} for {code}, below its usual allowed amount for this code "
                      f"and provider type, {money(f.get('expected_cents'))}. Please reconcile the allowed amount to the fee schedule in effect "
                      f"on the date of service and pay that difference too, {money(under)}."]
    ask = (f"Requested action: pay {short} more for CPT {code}: the {money(c.get('cents'))} reduction and the {money(under)} below its usual "
           "allowed amount." if under else f"Requested action: pay the {short} taken off CPT {code}.")
    if kinds:
        lines += ["", f"The whole allowed amount was applied to the member's {kinds}. Please recalculate the member's cost share and the "
                      "plan's payment on the corrected allowed amount."]
        ask = (f"Requested action: reprocess CPT {code} without the {short} reduction, with the member's cost share and the plan's payment "
               "recalculated on it.")
    return f"Request to pay CPT {code} without the reduction as bundled", "\n".join(lines), ask
