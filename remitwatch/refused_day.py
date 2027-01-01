"""What a procedure the payer refused is worth beside the patient's other procedures of that day (the read of the billers' list
against its raw rows, 24 Dec 2026: some refused second procedures were counted at half and others whole).

A payer pays the day's dearest procedure in full and every other one at its share for a later procedure, usually half. So a
refused procedure is worth what the day's right total would be with it, less what the payer already allowed, whatever the
reason it was refused for:

- beside a dearer one (paid, refused too, or only on a claim as sent, whose answer is not on file) it is a later procedure:
  the payer's later-procedure share of its price;
- as the day's dearest it is worth its full price, less what the payer then takes off the one it had paid in full as the first.

The same size measures a payment that comes later (detect.later_payment): a refused second procedure paid at half is settled,
and the day's dearest one paid at half is not, as its other half is still owed (paid_as_later).

Rules only. This file holds the whole of it: the day (day), the place in it (place), its price (total) and every word a person
reads about it (words, told, estimate, short_words). detect sizes with it (_expected_allowed, _line_expected); story says it.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any, Iterable, Mapping

KEY = "day_rank"                # the evidence key an item carries it under
NOT_ON_FILE = "its answer is not on file"


def _usd(cents: Any) -> str:
    return f"${int(cents or 0) / 100:,.2f}"


def _digits(v: Any) -> str:
    """A date as eight digits, however it is written ('' for none)."""
    return "".join(ch for ch in str(v or "") if ch.isdigit())[:8]


def _on(x: Mapping) -> str:
    return x.get("payment_date") or x.get("txn_payment_date") or ""


# ------------------------------------------------------------------------------------------------------------- the day
class _People:
    """The patients of the claims on file, as Detector._billed_lines asks for them, each read when it is asked for."""

    def __init__(self, det: Any) -> None:
        self.det = det

    def get(self, claim_key: Any, default: Any = None) -> Any:
        return self.det._ident_of(claim_key) or default


def _index(det: Any) -> dict:
    """What the days of the refused procedures are read from, gathered once a run for all of them together:
    'answers': {(bill, day): the reducible lines of every answer to that bill}, for the bills with a refused procedure;
    'missing': {claim key: the procedures its claim as sent holds and its answer does not} (_missing);
    'billed': {line key: the procedures the claim files show on the patient's other bills that day} (Detector._billed_same_day)."""
    idx = det.__dict__.get("_refused_days")
    if idx is not None:
        return idx
    from .detect import bill_of, is_surgical
    refused = [x for x in det.lines if not (x.get("allowed_cents") or 0) and not (x.get("paid_cents") or 0) and x.get("claim_key")
               and x.get("service_date") and x.get("claim_status_code") != "22" and is_surgical(x.get("procedure_code"))]
    days = {(bill_of(x["patient_control_number"]), x["service_date"]) for x in refused}
    bills = {b for b, _day in days}
    answers: dict[tuple, list] = defaultdict(list)
    for x in det.lines if refused else ():
        if x.get("service_date") and x.get("claim_status_code") != "22" and is_surgical(x.get("procedure_code")):
            b = bill_of(x["patient_control_number"])
            if b in bills and (b, x["service_date"]) in days:
                answers[(b, x["service_date"])].append(x)
    idx = det._refused_days = {"answers": answers, "missing": _missing(det, refused),
                               "billed": det._billed_same_day([(x,) for x in refused], count="refused_billed_837") if refused else {}}
    return idx


def _missing(det: Any, refused: list) -> dict[str, list[tuple]]:
    """The procedures of each refused line's claim as sent (its 837) that its answer does not hold, as (code, modifiers, units,
    place of service, date): a payer answers one line of a claim and the others on a remittance that is not on file, or not
    at all. Read on the claim's newest send on or before the answer. None where the answer holds as many lines as the claim
    billed: every line was answered then, under whatever code."""
    from .detect import is_surgical
    c = det.conn
    if {"claims_837", "lines_837"} - {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}:
        return {}
    claims: dict[str, dict] = defaultdict(dict)
    for x in refused:
        claims[x["patient_control_number"]][x["claim_key"]] = _digits(_on(x))
    out: dict[str, list[tuple]] = {}
    ids = sorted(k for k in claims if k)
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        sends: dict[str, dict] = defaultdict(dict)
        for key, pcn, made, pos, whole_day, seq, code, mods, units, day, charge in c.execute(
                f"""SELECT c.claim_837_key, l.patient_control_number, c.bht_created, TRIM(c.place_of_service), c.service_date,
                           l.line_seq, l.procedure_code, l.modifiers, l.units, l.service_date, l.charge_cents
                    FROM lines_837 l JOIN claims_837 c ON c.claim_837_key = l.claim_837_key
                    WHERE l.patient_control_number IN ({','.join('?' * len(part))})""", part):
            if code and (charge or 0) > 0:          # (a $0.00 line bills nothing: T-N7)
                sends[pcn].setdefault(key, (_digits(made), []))[1].append((seq or 0, code, mods, units, pos, day or whole_day))
        for pcn, by_key in sends.items():
            for ck, at in claims[pcn].items():
                before = [(made, k) for k, (made, _ls) in by_key.items() if not at or made <= at]
                billed = sorted(by_key[max(before or [(made, k) for k, (made, _ls) in by_key.items()])[1]][1], key=lambda t: (t[0], t[1]))
                held = [x for x in det.lines_by_claim.get(ck, ()) if (x.get("charge_cents") or 0) or det.adj.get(x["line_key"])]
                room = len(billed) - len(held)
                if room <= 0:
                    continue
                theirs: dict[str, list] = defaultdict(list)
                for x in held:
                    theirs[x.get("original_procedure_code") or x.get("procedure_code") or ""].append(sorted(x.get("modifiers_list") or ()))
                got = []
                for code in dict.fromkeys(t[1] for t in billed if is_surgical(t[1])):
                    rows = [t for t in billed if t[1] == code]
                    left = max(0, len(rows) - len(theirs.get(code, ())))
                    # the answered lines are the ones that carry their modifiers; which of two alike is no matter
                    for mods in theirs.get(code, ()):
                        same = next((t for t in rows if sorted(_mods(t[2])) == mods), None)
                        if same and len(rows) > left:
                            rows.remove(same)
                    got += [(t[1], _mods(t[2]), t[3], t[4], t[5]) for t in rows[:left]]
                if got:
                    out[ck] = got[:room]
    return out


def _mods(v: Any) -> list[str]:
    return [m.strip() for m in str(v or "").split(",") if m.strip()]


def day(det: Any, l: Mapping) -> list:
    """The patient's other procedures of a refused line's day that the payer ranks with it: those its answers hold
    (Detector._day_procedures: the claim's own, the other part of a split claim, the clinician's other bills to this payer, paid
    or refused), a refused one of the claim that was paid since on the bill as that payment has it, and those only a claim as
    sent holds: the claim's own lines its answer leaves out, and the procedures of the patient's other bills of that day by
    the same clinician. A procedure only sent has no allowed amount (None), never 0: nothing says it was refused."""
    from .detect import bill_of
    rows = list(det._day_procedures(l))
    dos = l.get("service_date")
    if not dos or not l.get("claim_key"):
        return rows
    idx = _index(det)
    bill = bill_of(l.get("patient_control_number"))
    copies = det.__dict__.get("answer_copies") or set()
    used = {x["line_key"] for x in rows} | {l.get("line_key")}
    pool = [x for x in idx["answers"].get((bill, dos), ()) if x["claim_key"] != l["claim_key"] and x["line_key"] not in used
            and x["line_key"] not in copies and x.get("payer_group") == l.get("payer_group") and not det._gone(x)]
    pool.sort(key=lambda x: (0 if (x.get("allowed_cents") or 0) > 0 else 1, -int(_digits(_on(x)) or 0), x["line_key"]))
    # a refused procedure of the claim that the payer allowed since on the bill: as it stands now. The first such answer of
    # this line's own code is this line's (what paid it since is no other procedure of its day), unless the claim as sent holds another
    # line of the code that this answer leaves out: then it is that lesion's, and this one comes after it at the same price
    missing = idx["missing"].get(l["claim_key"], ())
    mine = next((x for x in pool if x.get("procedure_code") == l.get("procedure_code") and (x.get("allowed_cents") or 0) > 0), None)
    if mine is not None and not any(m[0] == l.get("procedure_code") and m[4] == dos for m in missing):
        pool.remove(mine)
    for i, x in enumerate(rows):
        if x["claim_key"] == l["claim_key"] and not (x.get("allowed_cents") or 0):
            since = next((p for p in pool if p.get("procedure_code") == x.get("procedure_code") and (p.get("allowed_cents") or 0) > 0
                          and _on(p) >= _on(x)), None)
            if since is not None:
                pool.remove(since)
                rows[i] = since
    # the claim's own lines its answer does not hold: another answer of the bill to them, else the line as sent
    split = Counter(x.get("procedure_code") for x in rows if x["claim_key"] != l["claim_key"]
                    and x.get("patient_control_number") == l.get("patient_control_number"))
    for i, (code, mods, units, _pos, at) in enumerate(missing):
        if at != dos:
            continue
        if split[code] > 0:
            split[code] -= 1            # (on the other part of a split claim: _day_procedures holds it)
            continue
        other = next((x for x in pool if x.get("procedure_code") == code), None)
        if other is not None:
            pool.remove(other)
            rows.append(other)
        else:
            rows.append(_as_sent(l, f"837:own:{l['claim_key']}:{code}:{i}", code, mods, units))
    # the patient's other bills of the day that no remittance on file answers, by their claim files
    billed = idx["billed"].get(l.get("line_key")) or ()
    if billed:
        mine = ({x.get("procedure_code") for x in idx["answers"].get((bill, dos), ())} | {l.get("procedure_code")}
                | {m[0] for m in missing})
        again = _entered_again(mine, billed)
        rows += det._billed_lines(l, [b for b in billed if bill_of(b[0]) not in again], rows, det._ident_of(l["claim_key"]), _People(det))
    return rows


def _entered_again(mine: set, billed: Iterable[tuple]) -> set:
    """The bills among `billed` (Detector._billed_same_day's rows) that look like this very claim entered again under a new
    number: no remittance answers them, and their procedures are this bill's (`mine`), all of them or with some added or left
    out. No second procedure of the day is read from such a bill; one that shares a code with this bill while each holds a
    procedure of its own is another claim."""
    from .detect import bill_of
    codes: dict[str, set] = defaultdict(set)
    for b in billed:
        if not b[5]:
            codes[bill_of(b[0])].add(b[1])
    return {b for b, theirs in codes.items() if theirs & mine and (theirs <= mine or mine <= theirs)}


def _as_sent(l: Mapping, key: str, code: str, mods: list[str], units: Any) -> dict:
    """A line of the claim as sent, as the day's ranking prices one: the claim's payer, plan, clinician, setting and date."""
    from .detect import PRICING_MODIFIERS
    return dict(l, line_key=key, claim_key=None, procedure_code=code, original_procedure_code=None, modifiers_list=mods, units=units,
                pricing_mod=next((m for m in mods if m in PRICING_MODIFIERS), None), allowed_cents=None, paid_cents=None, surg_rank=0)


# ----------------------------------------------------------------------------------------------------- the place in it
def _only_sent(x: Mapping) -> bool:
    """A procedure from a claim as sent whose answer is not on file. (An answer that allows nothing often leaves the allowed
    amount out altogether: that procedure was refused, not left unanswered.)"""
    return not x.get("claim_key") and x.get("allowed_cents") is None


def _worth(det: Any, x: Mapping) -> int:
    """What a procedure of the day is worth per unit, as the payer ranks it: its own rate for it, or what it allowed where more
    (Detector._procedure_worth). Where no rate of the payer's own prices it, what the payer's level makes of it (no_rate_size):
    one refused, or allowed at half, is no cheap procedure for that. One allowed near that estimate was paid as the day's first:
    the allowed amount is its price."""
    cents, own, _year = det._procedure_worth(x)
    got = int(round((x.get("allowed_cents") or 0) / det._day_units(x)))
    if own or (cents or 0) > got:
        return cents
    code = x.get("procedure_code") or ""
    from .plan_price import priced_for_the_patient
    few = priced_for_the_patient(det, x, code) if code and x.get("service_date") else None
    if few:
        # the payer priced the code on a claim or two: its price alone, as a refused line of it is sized (Detector._line_expected), never
        # the half it was allowed as the day's second
        return max(few[0], det._own_floor(x, code) or 0, got)
    est, _why = det.no_rate_size(x, x.get("procedure_code"), x.get("charge_cents"), 1)
    return max(cents or 0, est or 0) if 4 * got < 3 * (est or 0) else cents or 0


def place(det: Any, l: Mapping, code: str, rate: int, units: float = 1) -> dict:
    """The place of a refused procedure among the patient's procedures of that day, each worth what the payer pays for it
    alone, the dearest first; at one price a procedure the payer allowed, or one only sent, comes before a refused one, then
    the claim's order. {'rank': 1, 2, or 3 for the third and later; 'at': the place itself; 'price_cents'; 'share', 'whose': the
    payer's share at that rank (Detector.mppr_share); 'back_cents', 'off': what the payer takes off the procedures below it
    that it already allowed, once this one is paid, and their codes; 'beside', 'beside_cents', 'where', 'more': the day's
    dearest one above it, and how many more are; 'others': how many procedures the day holds beside it}."""
    n_me = int(units) if units and units == int(units) and units >= 1 else 1
    base, grp = det._base(l), l.get("payer_group")

    def share(k: int) -> float:
        return 1.0 if k <= 1 else det.mppr_share({"rate_base": base, "payer_group": grp, "surg_rank": 2 if k == 2 else 3})[0]
    rows = []
    for x in day(det, l):
        # the same procedure in the same setting has this one's price, however that was found (a rate that few lines back, the
        # payer's level against the fee schedule): two refused lines of one code are the day's first and second, never both its second
        twin = x.get("procedure_code") == code and x.get("pricing_mod") == l.get("pricing_mod") and x.get("pos_class") == l.get("pos_class")
        w = max(rate, int(round((x.get("allowed_cents") or 0) / det._day_units(x)))) if twin else _worth(det, x)
        if w:
            rows.append((-w, 0 if _only_sent(x) or (x.get("allowed_cents") or 0) > 0 else 1, x["line_key"], x, det._day_units(x)))
    rows.sort(key=lambda t: t[:3])
    me = (-rate, 1, l.get("line_key") or "")
    above = [t for t in rows if t[:3] < me]
    at = sum(t[4] for t in above) + 1
    rank = min(at, 3)
    back, off, was = 0, [], 0
    for t in rows:
        w, x, n = -t[0], t[3], t[4]
        got = x.get("allowed_cents") or 0
        # what this procedure loses by having the refused one before it, of what the payer allowed it: nothing where its answer
        # already shows the later procedure's cut (CO-59), was taken back, or is not on file
        if t[:3] > me and got > 0 and not det._gone(x) and not any(rc == "59" for _g, rc, _a in det.adj.get(x["line_key"], ())):
            alone = sum(int(w * share(was + 1 + j) + 0.5) for j in range(n))
            due = sum(int(w * share(was + n_me + 1 + j) + 0.5) for j in range(n))
            cents = max(0, min(got, alone) - due)
            if cents:
                back += cents
                off.append(x.get("procedure_code"))
        was += n
    pct, whose = det.mppr_share({"rate_base": base, "payer_group": grp, "surg_rank": rank}) if rank > 1 else (1.0, None)
    out = {"rank": rank, "at": at, "price_cents": rate, "share": pct, "whose": whose, "back_cents": back,
           "off": sorted({c for c in off if c}), "others": sum(t[4] for t in rows), "said": ""}
    if back:
        out["later_share"] = share(2) if share(2) < 0.995 else share(3)
    if above:
        top = above[0]
        x = top[3]
        same_claim = x.get("claim_key") == l.get("claim_key")
        same_id = x.get("patient_control_number") == l.get("patient_control_number")
        where = ("on this claim" if same_claim else f"on this claim as it was sent ({NOT_ON_FILE})" if same_id and not x.get("claim_key") else
                 "on the other part of this claim (the payer split the claim, MA15)" if same_id else "on the patient's other claim that day"
                 + (f" (sent, {NOT_ON_FILE})" if _only_sent(x) else ""))
        out.update(beside=x.get("procedure_code"), beside_cents=-top[0], where=where, more=at - 2)
    return out


def total(det: Any, l: Mapping, p: Mapping, units: float = 1, price: int | None = None) -> int:
    """What the refused line adds to the day at its place `p`: its units one by one, each at the share of its own place (`price`
    for one, else the place's own), less what the payer then takes off the others."""
    n = int(units) if units and units == int(units) and units >= 1 else 1
    price, base, grp, cents = price or p["price_cents"], det._base(l), l.get("payer_group"), 0
    for k in range(p["at"], p["at"] + n):
        cents += price if k == 1 else int(round(price * det.mppr_share({"rate_base": base, "payer_group": grp, "surg_rank": 2 if k == 2 else 3})[0]))
    return max(0, cents - p["back_cents"])


def units_words(det: Any, l: Mapping, p: Mapping, units: float) -> str:
    """The basis of a refused line of several units: each is a procedure of the day."""
    later = "" if p["at"] > 1 else f", the first in full and every other at {_share(_later_share(det, l))}: the payer pays each as a procedure of the day"
    return f" x {units:g} units billed{later}"


# ----------------------------------------------------------------------------------------------------------- the words
def _share(pct: float) -> str:
    return "half" if abs(pct - 0.5) < 0.001 else f"{pct:.0%}"


def _nth(rank: int) -> str:
    return "second" if rank == 2 else "third or later"


def _beside(p: Mapping) -> str:
    """The dearer procedure of the day, as a biller finds it."""
    same = p["beside_cents"] <= p["price_cents"]
    return (f"the day's {p['beside']} {p['where']} is worth {'as much' if same else 'more'} ({_usd(p['beside_cents'])})"
            + (f" and {p['more']} more {'procedure comes' if p['more'] == 1 else 'procedures come'} before it" if p.get("more", 0) > 0 else ""))


def words(p: Mapping, note: str = "") -> str:
    """What a refused procedure's place adds to the basis of its size ('' where it is the day's first and takes nothing off
    the others): the reason in a biller's words, then the rank as the payer's rule names it."""
    if p["rank"] >= 2:
        if p["share"] >= 0.995:
            return f"; the payer pays later procedures of a day in full (multiple-procedure rank {p['rank']} -> 100%{note})"
        return (f"; counted at {_share(p['share'])}: the payer pays the {_nth(p['rank'])} procedure of a day at {_share(p['share'])}, and "
                f"{_beside(p)} (multiple-procedure rank {p['rank']} -> {int(p['share'] * 100)}%{note})")
    if p["back_cents"]:
        return f"; {_less(p)}"
    return ""


def _less(p: Mapping) -> str:
    """Why the day's dearest procedure is not worth its whole price beside one the payer already paid as the first."""
    return (f"less the {_usd(p['back_cents'])} the payer then takes off the {_and(p['off'])} it already allowed: this is the day's dearest "
            f"procedure, and the payer pays the second procedure of a day at {_share(p.get('later_share') or 0.5)}")


def _and(codes: Iterable[str]) -> str:
    codes = list(codes)
    return codes[0] if len(codes) == 1 else ", ".join(codes[:-1]) + " and " + codes[-1] if codes else "other procedure"


def told(det: Any, l: Mapping | None, basis: Any) -> dict | None:
    """The place an item's size rests on, for its evidence (KEY) and its hint, or None: the words the size was given are in the
    basis it is listed with, the last place asked for first (Detector._refused_place). A size the payer's own price on the answer
    replaced ('; below ...') rests on that price."""
    got = (det.__dict__.get("_day_places") or {}).get((l or {}).get("line_key")) if l is not None else None
    said = str(basis or "").split("; below ", 1)[0]
    return next((p for p in reversed(got or ()) if p["said"] and p["said"] in said), None)


def evidence(p: Mapping) -> dict:
    """The place as the item keeps it."""
    keep = ("rank", "share", "price_cents", "back_cents", "off", "later_share", "beside", "beside_cents", "where", "more")
    return {k: p[k] for k in keep if p.get(k) not in (None, [], 0) or k == "rank"}


def hint(p: Mapping) -> str:
    """The item's hint: why its amount is not the payer's full price."""
    if p["rank"] >= 2:
        return f"Counted at {_share(p['share'])}: the payer pays the {_nth(p['rank'])} procedure of a day at {_share(p['share'])}, and {_beside(p)}"
    return f"Counted at the payer's {_usd(p['price_cents'])} {_less(p)}"


def estimate(code: str | None, p: Mapping) -> str | None:
    """How the drawer says what the item's amount is, from the place its evidence keeps, or None."""
    if not isinstance(p, Mapping) or not p.get("price_cents"):
        return None
    if (p.get("rank") or 0) >= 2:
        if not p.get("beside") or (p.get("share") or 0) >= 0.995:
            return None
        return (f"{_share(p['share'])} of the payer's usual {_usd(p['price_cents'])} for {code}: it pays the {_nth(p['rank'])} procedure of a day "
                f"at {_share(p['share'])}, and {_beside(p)}")
    return f"the payer's usual {_usd(p['price_cents'])} for {code}, {_less(p)}" if p.get("back_cents") and p.get("off") else None


# ------------------------------------------------------------------------------------------ a price that is not the year's own
STEADY = 0.015                  # the claim's other lines show one share of those prices when they are this near each other


def _whose_price(basis: str, r: Mapping | None, year: str) -> tuple[str, str] | None:
    """Where a refused line's price comes from when the payer shows none of its own for the service's year: ('own', '2025'), its price of
    another year; ('medicare', '2026'), Medicare's fee; else None (Detector._yardstick's words say which)."""
    if r is not None:
        y = str((r.get("key") or ("", ""))[1])
        return ("own", y) if y.isdigit() and y != year else None
    m = re.match(r"Medicare (\d{4}) rate for ", basis) or re.match(r".*'s own (\d{4}) amount for ", basis)
    if m is None or (m.group(1) == year) != basis.startswith("Medicare "):
        return None
    return ("medicare" if basis.startswith("Medicare ") else "own"), m.group(1)


def at_the_claims_share(det: Any, l: Mapping, code: str, rate: int, basis: str, r: Mapping | None) -> tuple[int, str]:
    """(price, basis) of a refused line. Its payer shows no price of its own for the code in the service's year, so the price is another
    year's or Medicare's fee; where the payer allowed the claim's other lines at one steady share of the same prices (two codes or
    more, STEADY), this one is worth that share of its own (the hand read of the billers' list, 24 Dec 2026). A drug's or a skin
    substitute's price moves by its market, not by the year's fees: it takes no such share and shows none."""
    from .codes import ADD_ON_CODES, DRUG_RE, SKIN_SUBSTITUTE_RE
    year = str(l.get("year") or "")
    source = _whose_price(basis, r, year)
    if source is None or not l.get("claim_key") or DRUG_RE.match(code or "") or SKIN_SUBSTITUTE_RE.match(code or "") \
            or det._same_day_policy_claim(l):
        return rate, basis
    from .detect import NP_TIER, component_of, is_surgical, professional_service
    seen: dict[str, tuple[float, int]] = {}
    for o in det.lines_by_claim.get(l.get("claim_key"), ()):
        other, allowed = o.get("procedure_code") or "", o.get("allowed_cents") or 0
        if o["line_key"] == l.get("line_key") or allowed <= 0 or str(o.get("year") or "") != year or det._gone(o):
            continue
        if DRUG_RE.match(other) or SKIN_SUBSTITUTE_RE.match(other):
            continue
        if (o.get("surg_rank") or 0) >= 2 and other not in ADD_ON_CODES and is_surgical(other):
            continue            # a later procedure of the day is cut for its place, not for the year
        pos, comp = o.get("pos_class") or "office", component_of(o.get("modifiers_list"))
        if source[0] == "medicare":
            price = det.medicare_yard.get((year, other, pos, comp))
            if price and o.get("provider_tier") == "nonphysician" and professional_service(other):
                price = int(round(price * NP_TIER))
        else:
            price, said, own = det._yardstick(dict(o, year=source[1]), other, pos, comp)
            if own is None and f"'s own {source[1]} amount for " not in said or own is not None and str(own["key"][1]) != source[1]:
                price = None
        if price:
            seen[other] = (allowed / max(det.paid_units_of(o), 1), price)
    shares = [a / p for a, p in seen.values()]
    if len(shares) < 2 or max(shares) - min(shares) > STEADY:
        return rate, basis
    share = sum(a for a, _p in seen.values()) / sum(p for _a, p in seen.values())
    if abs(share - 1) <= 0.005 or not 0.5 <= share <= 1.5:
        return rate, basis
    said = f"{share * 100:.1f}".removesuffix(".0") + "%"
    prices = f"Medicare's {year} fees" if source[0] == "medicare" else f"its {source[1]} prices"
    return int(round(rate * share)), f"{basis}; the payer allowed this claim's other lines at {said} of {prices}, so this one is counted at {said} too"


# ----------------------------------------------------------------------------------------------- a payment that came later
def paid_as_later(det: Any, l: Mapping, events: list, expected: int) -> bool:
    """Whether what the payer paid for a refused line since (`events`, Detector._paid_short's) paid it as a later procedure of its
    day though it is the dearest one: it allowed about its later-procedure share of the item's size (`expected`), and it
    answered every other procedure of that day with no more than that share of its price, or with nothing. The day has no
    first procedure then: the other part of this one is still owed, however near half of its price the payment came. A
    procedure whose answer is not on file may have been that first one, so nothing is said beside it."""
    p = next((p for p in reversed((det.__dict__.get("_day_places") or {}).get(l.get("line_key"), ())) if p["rank"] == 1), None)
    if p is None or p["back_cents"] or not p["others"] or not expected or expected <= 0:
        return False
    from .detect import HALF_BAND
    pct = _later_share(det, l)
    wide = HALF_BAND[1] - 0.5
    allowed = sum((det._line_of(e[8]) or {}).get("allowed_cents") or 0 for e in events)
    if pct > 0.9 or abs(allowed / expected - pct) > wide:
        return False
    for x in day(det, l):
        w, got = _worth(det, x), x.get("allowed_cents") or 0
        if _only_sent(x) or (w and got > 0 and not det._gone(x) and got > det._day_units(x) * w * (pct + wide)):
            return False
    return True


def _later_share(det: Any, l: Mapping) -> float:
    return det.mppr_share({"rate_base": det._base(l), "payer_group": l.get("payer_group"), "surg_rank": 2})[0]


def short_words(det: Any, l: Mapping) -> str:
    """What an item says where the payment it got since paid it as a later procedure (paid_as_later)."""
    how = _share(_later_share(det, l))
    return (f"The payer paid every procedure of that day at {how}: {l.get('procedure_code')} is the dearest of them, so it is owed in full and "
            f"the others at {how}")
