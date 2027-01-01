"""A line refused as a duplicate (OA-18, CO-18) of another line of its own claim: the second or third lesion of one code (the read
of the billers' list against its raw rows, 24 Dec 2026).

A claim that bills one code on two or three lines (three destructions, two biopsies) can have one of them refused as an exact
copy of another. No earlier payment stands behind that refusal, so there is nothing to look for: the payer could not tell the
lines apart. What gets it paid is the note, which shows separate sites, and a request that sets the lines apart: a reopening for
Original Medicare within a year of its answer (or a redetermination by its day), a corrected claim for any other payer. Where the note shows one site, the
line was billed twice and is written off.

Rules only. What the claim billed is read from the claim file, what became of its other lines from the bill's answers, and the
specimens the laboratory read from the patient's pathology of that day. Its own evidence key (KEY) on DENIED_DUPLICATE_UNPAID;
the item's step, its row, its export line and its letter all read it here.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any, Iterable, Mapping

from .codes import item_payer
from .patient_days import _day

KEY = "twin"
COST_SHARE = ("1", "2", "3")            # the patient's deductible, coinsurance and copay
SIGNAL = "DENIED_DUPLICATE_UNPAID"
# what sets two lines of one code apart: a separate site or lesion (59, or the narrower XS), or the service done again (76)
SITE, REPEAT = ("59", "XS"), "76"
# the procedures whose tissue goes to the laboratory: a biopsy, a shave or an excision is one specimen each
BIOPSIES = frozenset({"11102", "11103", "11104", "11105", "11106", "11107", "69100", "11755", "40490", "67810", "30100", "54100",
                      "56605", "56606", "41100", "41108", "40808"})
SPECIMEN_RANGES = ((11300, 11313), (11400, 11471), (11600, 11646))


def takes_specimen(code: Any) -> bool:
    c = str(code or "")
    return c in BIOPSIES or (len(c) == 5 and c.isdigit() and any(a <= int(c) <= b for a, b in SPECIMEN_RANGES))


def paid_units(f: Mapping | None) -> float:
    """The units of the code paid on the claim's other lines, whatever their modifiers (0 for any other item)."""
    return sum(p.get("units") or 1 for p in of(f).get("paid") or ())


def shares(f: Mapping | None) -> int:
    """What the payer left to the patient on the claim's other lines of the code, in cents: a supplement that pays it pays those
    lines. EMA holds the lines of one code together, so its payment is never read as one of this line."""
    return sum(int(p.get("share") or 0) for p in of(f).get("paid") or ())


def of(f: Mapping | None) -> dict:
    """The item's twin record (its evidence, parsed or as the store keeps it), {} for any other item."""
    if not f or f.get("signal") != SIGNAL:
        return {}
    from .states import _ev
    got = _ev(f).get(KEY)
    return got if isinstance(got, dict) and got.get("lines") else {}


# ------------------------------------------------------------------------------------------------ what the archive holds
def _refused_as_copy(det: Any, x: Mapping) -> bool:
    """Whether the payer refused the line as a duplicate. (One insurer prints the whole charge as allowed beside that: 30 Dec 2026.)"""
    from .detect import DUP_CARCS
    took = [a or 0 for g, rc, a in det.adj.get(x["line_key"], ()) if rc in DUP_CARCS and g != "PR"]
    return not (x.get("paid_cents") or 0) and bool(took) and sum(took) >= (x.get("allowed_cents") or 0)


def _index(det: Any) -> dict:
    """Once a run: every answer of the bills with a line refused as a copy, and each such claim as it was sent."""
    got = det.__dict__.get("_twin_lines")
    if got is not None:
        return got
    from .detect import bill_of
    hit = [x for x in det.lines if x.get("claim_status_code") != "22" and _refused_as_copy(det, x)]
    bills, claims = {bill_of(x["patient_control_number"]) for x in hit}, sorted({x["patient_control_number"] for x in hit} - {None})
    answers: dict[str, list] = defaultdict(list)
    for x in det.lines if hit else ():
        b = bill_of(x["patient_control_number"])
        if b in bills and x.get("claim_status_code") != "22" and x["claim_key"] not in det.void_claims:
            answers[b].append(x)
    sends: dict[str, dict] = defaultdict(dict)
    c = det.conn
    if claims and not {"claims_837", "lines_837"} - {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}:
        for i in range(0, len(claims), 500):
            part = claims[i:i + 500]
            for key, pcn, made, whole, seq, code, mods, units, day, charge, number in c.execute(
                    f"""SELECT c.claim_837_key, l.patient_control_number, c.bht_created, c.service_date, l.line_seq, l.procedure_code,
                               l.modifiers, l.units, l.service_date, l.charge_cents, l.line_control_number
                        FROM lines_837 l JOIN claims_837 c ON c.claim_837_key = l.claim_837_key
                        WHERE l.patient_control_number IN ({','.join('?' * len(part))})""", part):
                if code and (charge or 0) > 0:
                    sends[pcn].setdefault(key, (_day(made), []))[1].append(
                        (seq or 0, code, [m.strip() for m in str(mods or "").split(",") if m.strip()], abs(units or 0) or 1, _day(day or whole), charge,
                         str(number or "")))
    numbers: dict[str, str] = {}
    keys = [x["line_key"] for rows in answers.values() for x in rows]
    for i in range(0, len(keys), 500):
        part = keys[i:i + 500]
        numbers.update(c.execute("SELECT line_key, line_control_number FROM lines WHERE line_control_number IS NOT NULL "
                                 f"AND line_key IN ({','.join('?' * len(part))})", part).fetchall())
    got = det._twin_lines = {"answers": answers, "sends": sends, "numbers": numbers}
    return got


def _as_sent(det: Any, l: Mapping) -> list[tuple]:
    """The claim's lines as its newest send on or before the answer billed them: (line, code, modifiers, units, day, charge, the line's number)."""
    by_key = _index(det)["sends"].get(l.get("patient_control_number")) or {}
    if not by_key:
        return []
    at = _day(l.get("payment_date") or l.get("txn_payment_date"))
    before = [(made, k) for k, (made, _ls) in by_key.items() if not at or made <= at]
    return sorted(by_key[max(before or [(made, k) for k, (made, _ls) in by_key.items()])[1]][1])


def _said_again(det: Any, x: Mapping, mine: list[Mapping], charged: set) -> bool:
    """Whether a line refused as already answered is the payer's own payment said again, not a line of the claim. A plan can answer a claim again in one
    line for each part of its first answer: what it had paid, the write-down and the patient's share, each on a line that charges only that part. Such a
    line charges what the payer paid on a line billed at another charge, and nothing the claim billed. (1 Jan 2027: of 1,300 lines of that shape 1,121
    were B13 at one plan, and ten had been read as second lesions nobody paid.)"""
    c, who = x.get("charge_cents") or 0, det._who_answered(x)
    return c > 0 and c not in charged and any((y.get("paid_cents") or 0) == c != (y.get("charge_cents") or 0) and det._who_answered(y) == who for y in mine)


def _the_line_it_paid(det: Any, l: Mapping, sent: list[tuple], paid: list[Mapping]) -> bool:
    """Whether the refusal names, by its number, the very line the payer paid: a copy of that one, never the claim's other lesion. The practice gives every
    line a number of its own, which it keeps when the claim is sent again (not one of 314,000 stood for two services). A payer that numbers the lines
    itself begins again with each claim, so such a number tells something on one claim alone."""
    numbers, pcn = _index(det)["numbers"], l.get("patient_control_number")
    own = numbers.get(l["line_key"])
    ours = bool(own) and own in {t[6] for t in sent}
    return bool(own) and any(numbers.get(x["line_key"]) == own and (ours or x.get("patient_control_number") == pcn) for x in paid)


def find(det: Any, l: Mapping, code: str | None) -> dict | None:
    """The twin record of a line refused as a copy, or None: its claim billed the code, day and part on two lines or more, and the
    payer did not refuse them all as copies (that is a whole claim called a duplicate of an earlier one). {'lines', 'units' it
    billed, 'paid': the other lines paid, each {'date', 'cents', 'allowed', 'units', 'mods', 'claim'}, 'open': how many of them no
    remittance on file answers, 'rest_open': the claim's lines of other codes no remittance answers, 'mods', 'twins': the
    modifiers of this line and of the others, 'every': True where as many lines were paid or put on the patient as it billed,
    'specimens'}."""
    from .codes import component_of
    from .detect import bill_of
    if not code or code in getattr(det, "once_codes", ()):
        return None
    dos, part = _day(l.get("service_date")), component_of(l.get("modifiers_list"))
    names, pcn = {code, l.get("original_procedure_code") or code}, l.get("patient_control_number")
    copies = det.__dict__.get("answer_copies") or set()
    answers = _index(det)["answers"].get(bill_of(pcn)) or []
    mine = [x for x in answers if {x.get("procedure_code"), x.get("original_procedure_code")} & names and _day(x.get("service_date")) == dos
            and component_of(x.get("modifiers_list")) == part and x["line_key"] not in copies]
    here = [x for x in mine if x["claim_key"] == l["claim_key"] and (x.get("charge_cents") or 0) > 0]
    sent = _as_sent(det, l)
    asked = [t for t in sent if t[1] in names and component_of(t[2]) == part and t[4] == dos]
    billed, charged = [(t[2], t[3]) for t in asked], {t[5] for t in asked}
    if _said_again(det, l, mine, charged):
        return None
    if len(billed) < len(here) and not any(_said_again(det, x, mine, charged) for x in here if _refused_as_copy(det, x)):
        # no claim file, or one that bills the code on fewer lines than the answer: the answer's own lines
        billed = [(list(x.get("modifiers_list") or ()), det.billed_units_of(x)) for x in here]
    n = len(billed)
    if n < 2:
        return None
    who = det._who_answered(l)
    paid = [x for x in mine if x["line_key"] != l["line_key"] and x.get("claim_status_code") not in ("2", "3", "20", "21")
            and det._who_answered(x) == who and (x.get("allowed_cents") or 0) + (x.get("paid_cents") or 0) > 0 and not det._gone(x)
            and not _refused_as_copy(det, x)]
    if _the_line_it_paid(det, l, sent, paid):
        return None
    refused = [x for x in mine if x["patient_control_number"] == pcn and _refused_as_copy(det, x)]
    if len([x for x in refused if x["claim_key"] == l["claim_key"]]) >= n or (not paid and len(refused) >= n):
        return None
    every = len(paid) >= n                  # as many lines paid, or put on the patient, as the claim billed: this one is among them
    paid = sorted(paid, key=lambda x: (_day(x.get("payment_date") or x.get("txn_payment_date")), x["line_key"]))[:n - 1]
    others = [x for x in mine if x["line_key"] != l["line_key"] and x["claim_key"] == l["claim_key"] and x not in paid]
    out = {"lines": n, "units": _whole(sum(u for _m, u in billed)),
           "paid": [{"date": _day(x.get("payment_date") or x.get("txn_payment_date")), "cents": x.get("paid_cents") or 0,
                     "allowed": x.get("allowed_cents") or 0, "units": _whole(det.billed_units_of(x)), "mods": list(x.get("modifiers_list") or ()),
                     "claim": x.get("patient_control_number"), "line": x["line_key"],
                     "share": sum(a for g, rc, a in det.adj.get(x["line_key"], ()) if g == "PR" and rc in COST_SHARE)} for x in paid],
           "open": max(0, n - 1 - len(paid) - len(others)), "rest_open": _unanswered(sent, answers, names, dos),
           "mods": list(l.get("modifiers_list") or ()), "twins": _less_one([m for m, _u in billed], list(l.get("modifiers_list") or ()))}
    if every:
        out["every"] = True
    proof = _specimens(det, l, sent, billed, code)
    if proof:
        out["specimens"] = proof
    return out


def another_lines(f: Mapping | None) -> bool:
    """Whether an answer of the payer that settled the code may be that of the claim's other line: the item is a second lesion refused as the first
    one's copy, and fewer lines were paid or put on the patient than the claim billed (1 Jan 2027: the first lesion's share, put on the patient's
    deductible, had closed the second's item)."""
    t = of(f)
    return bool(t) and not t.get("every")


def others(f: Mapping | None) -> frozenset:
    """The keys of the payer's answers that are those of the claim's other lines, for a second lesion that has none of its own (another_lines)."""
    return frozenset(p["line"] for p in of(f)["paid"] if p.get("line")) if another_lines(f) else frozenset()


def _whole(n: float) -> float | int:
    return int(n) if n == int(n) else n


def _less_one(sets: list[list], mine: list) -> list[list]:
    """The modifiers of the claim's other lines of the code: all of them but one that is written as this line is."""
    left = [list(m) for m in sets]
    for i, m in enumerate(left):
        if sorted(m) == sorted(mine):
            return left[:i] + left[i + 1:]
    return left[1:]


def _unanswered(sent: list[tuple], answers: Iterable[Mapping], names: set, dos: str) -> int:
    """How many lines of the claim as sent, of other codes, no remittance on file answers. (A code answered twice counts for as
    many lines, so the figure is never too high.)"""
    billed = Counter(t[1] for t in sent if t[1] not in names)
    seen: Counter = Counter()
    for x in answers:
        for c in {x.get("procedure_code"), x.get("original_procedure_code")} - {None}:
            seen[c] += 1
    return sum(max(0, n - seen[c]) for c, n in billed.items())


def _specimens(det: Any, l: Mapping, sent: list[tuple], billed: list[tuple], code: str) -> dict | None:
    """The laboratory's reading of that day as proof of the separate sites: at least as many specimens read as the biopsies,
    shaves and excisions the patient's claims bill that day. {'read', 'billed', 'codes'}, or None."""
    if not takes_specimen(code):
        return None
    from . import patient_days
    from .detect import bill_of
    read = patient_days.specimens_read(det, l)
    if not read:
        return None
    mine, dos = bill_of(l.get("patient_control_number")), _day(l.get("service_date"))
    own = sum(t[3] for t in sent if takes_specimen(t[1]) and t[4] == dos) or sum(u for _m, u in billed)
    per: dict[tuple, float] = defaultdict(float)
    for x in patient_days.of(det).rows(l.get("claim_key")):
        if x["bill"] != mine and x["date"] == dos and takes_specimen(x["code"]):
            per[(x["bill"], x["claim_key"], x["code"])] += x["units"]
    best: dict[tuple, float] = {}
    for (bill, _ck, c), n in per.items():
        best[(bill, c)] = max(best.get((bill, c), 0), n)
    need = own + sum(best.values())
    return {"read": read["units"], "billed": _whole(need), "codes": read["codes"]} if read["units"] >= need else None


# ----------------------------------------------------------------------------------------------------------- the words
def tell_apart(t: Mapping) -> str:
    """How the request sets this line apart from the claim's others, in a biller's words: the first of 59 (or XS) and 76 the line
    does not carry. XS takes the place of 59, never beside it (CMS)."""
    mods, n = set(t.get("mods") or ()), t.get("units") or t.get("lines")
    if "59" in mods and REPEAT in mods:
        how = "put XS in place of 59 on this line"
    elif "59" in mods:
        how = "put XS in place of 59 on this line, or add 76 to it"
    elif "XS" in mods:
        how = "add modifier 76 to this line"
    else:
        how = "add modifier 59 (or XS) to this line"
    return f"{how}, or bill all {n:g} on one line with {n:g} units"


def title(code: str, carc: Any) -> str:
    return f"{code} refused as a copy of another line of its own claim ({carc})"


def _lines(n: int) -> str:
    return "1 line" if n == 1 else f"{n} lines"


def paid_words(t: Mapping) -> str:
    """The other lines paid: '2 of the 3 are paid ($40.00 on Jun 1, 2026 and $80.00 on Jun 1, 2026)', or ''."""
    from .states import day, usd            # (states reads this module too)
    rows = t.get("paid") or []
    if not rows:
        return ""
    each = [f"{usd(p['cents'])} on {day(p['date'])}" if p.get("cents") else f"{usd(p['allowed'])} allowed on {day(p['date'])}, all of it the patient's share"
            for p in rows]
    said = each[0] if len(each) == 1 else ", ".join(each[:-1]) + " and " + each[-1]
    return f"{len(rows)} of the {t['lines']} {'is' if len(rows) == 1 else 'are'} paid ({said})"


def hint(t: Mapping, code: str, grp: str) -> str:
    """The item's hint: what the refusal says, and what became of the claim's other lines of the code."""
    said = [f"This claim billed {code} on {_lines(t['lines'])}, and {grp} refused this one as a copy of another of them"]
    if t.get("paid"):
        said.append(paid_words(t))
    n = int(t.get("open") or 0)
    if n:
        said.append(f"The answer{'' if n == 1 else 's'} to {'the other one' if t['lines'] == 2 else f'the other {n}' if n == t['lines'] - 1 else f'{n} more'} "
                    f"{'is' if n == 1 else 'are'} not on file")
    return ". ".join(said) + "."


def _rest(t: Mapping, grp: str) -> str:
    n = int(t.get("rest_open") or 0) + int(t.get("open") or 0)
    return (f"{'1 more line of this claim has' if n == 1 else f'{n} more lines of this claim have'} no answer on file: look up the whole claim on "
            f"{grp}'s portal before you ask, and post what it shows.") if n else ""


def _proof(t: Mapping) -> str:
    s = t.get("specimens") or {}
    return (f"The pathology of that day is on file with {s['read']:g} specimens for the {s['billed']:g} biopsies and excisions billed: it proves the "
            "separate sites. Send it with the note.") if s else ""


def mode(f: Mapping, late: str | None = None) -> str:
    """The request that sets the lines apart: Medicare's reopening, a corrected claim, or past its limit a dispute."""
    if f.get("payer_kind") == "medicare":
        return "reopening"
    return "dispute" if late == "appeal" else "corrected claim"


def step(f: Mapping, portal: str, by: str = "", late: str | None = None, until: str | None = None) -> tuple[str, list[str], str, list[str]]:
    """(what to do, its steps, who, the buttons): the note first, then the request that sets the lines apart, or the line let go. At Medicare `by`
    is the redetermination's day while that is ahead, and `until` the reopening's own last day, a year after the answer."""
    from .states import day, usd
    t, code, grp, how = of(f), f.get("procedure_code"), item_payer(f), mode(f, late)
    n, worth = t["lines"], usd(f.get("shortfall_cents"))
    ask = {"reopening": f"ask Medicare for a reopening on {portal} or by phone: {tell_apart(t)}, and pay it at {worth}",
           "corrected claim": f"send a corrected claim (frequency 7, with {grp}'s claim number): {tell_apart(t)}; repeat every other line unchanged",
           "dispute": f"dispute the refusal with the note, which shows the {n} sites, and ask {grp} to pay this line at {worth}"}[how]
    action = (f"Read the note of {day(f.get('service_date'))}: does it show {n} separate sites for {code}? If yes, {ask}. If it shows fewer, this "
              "line was billed twice: write it off (Let go).")
    steps = [f"{grp} refused this line as a copy of another line of the same claim, so there is no earlier payment to look for"
             + (f": {paid_words(t)}." if t.get("paid") else ".")]
    steps += [x for x in (_proof(t), _rest(t, grp)) if x]
    if how == "reopening":
        steps.append("A reopening corrects a clerical error, a refusal as a duplicate among them, and takes no records. "
                     + (f"If Medicare turns it down, file a redetermination with the note{by}." if by or not until else
                        f"Medicare takes one until {until}. The time for a redetermination has passed, so if Medicare turns it down, let this line go."))
        steps.append("Write the reopening's reference number in Mark sent.")
    return action, steps, "Coder, then the biller", ["copy_instructions", "mark_sent", "log_outcome", "let_go"]


def next_step(f: Mapping, late: str | None = None) -> str:
    """The row's and the export's "What to do", in one line."""
    t, code = of(f), f.get("procedure_code")
    how = {"reopening": f"ask Medicare for a reopening: {tell_apart(t)}",
           "corrected claim": f"send a corrected claim: {tell_apart(t)}", "dispute": "dispute the refusal with the note"}[mode(f, late)]
    return f"Read the note: if it shows {t['lines']} separate sites for {code}, {how}. If it shows fewer, let this line go."


def fix_words(f: Mapping) -> str:
    """The change the corrected claim, or the reopening, makes to this line."""
    how = tell_apart(of(f))
    return how[:1].upper() + how[1:]


def letter(f: Mapping) -> str:
    """The reason in the request's letter: separate lesions, never a copy; what the note shows is left to the person who read it."""
    t, code = of(f), f.get("procedure_code")
    paid = f" {len(t['paid'])} of them {'was' if len(t['paid']) == 1 else 'were'} paid; this one was not." if t.get("paid") else ""
    return (f"The claim billed CPT {code} on {_lines(t['lines'])} for {t['lines']} separate lesions treated on the same day, and this line was "
            f"refused as a duplicate of another of them.{paid} It is not a duplicate: [name the site of each lesion, as the note shows].")
