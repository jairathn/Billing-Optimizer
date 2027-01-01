"""
The letter an item's own page asks for.

appeals.build_packet wrote one letter for each signal: that signal's general argument, about one line. The page beside it works out what the
payer's answer asks for (answer_steps.kind): one letter for every session of a course, the record a remark names, the payment the payer took back.
Read beside their pages on 31 Dec 2026, 306 of the 935 letters on the billers' list said something else than the page. Each kind of answer that has
an argument of its own has its letter here, from the very facts its page reads (facts), so the two cannot drift apart. What no file on hand can
tell stays a prompt in brackets, and a letter with one is never faxed until a person fills it (fax.letter_blanks).

The rules of a letter: the payer's reason and every remark in their own words; every line the page asks for, each with its claim; the payer's own
payments and answers quoted by their day; no amount nobody knows ("$0.00"); nothing the page tells the biller not to say.
"""
from __future__ import annotations

from itertools import zip_longest
from typing import Any

from . import answer_steps as A
from . import states as S
from .activity import clinician_sent
from .codes import CARC, RARC

day, usd = S.day, S.usd

# a course of treatment as a letter names it (answer_steps.COURSE_NAMES is the page's)
COURSE = {"radiation": "course of radiation treatment", "light": "course of light treatments", "drug": "drug treatment given over several visits",
          "product": "series of applications"}


# ------------------------------------------------------------------------------------------------------- the facts
COUNTED_IN = ("PROCEDURE_BUNDLED", "ADDON_BUNDLED")             # a service refused as part of another one


def facts(conn: Any, f: dict, today: str | None = None) -> dict:
    """What an item's letter reads beside the item: 'fx', the facts its page reads (story._gather); 'answer', the item under the payer's newest
    answer, as its page works it (story.worked_answer), with that answer's own remittance ('latest'); 'course', the sessions the page counts, each
    with its claim; 'sizes', what each line of the letter is worth by its own item; 'clinician', whom the claim as sent names where the remittance
    names nobody or the practice."""
    from . import ema_only, story
    fx = story._gather(conn, dict(f), today)
    g = story.worked_answer(conn, fx, today)
    # (the letters read an item's evidence as a dictionary; the store keeps it as text)
    out: dict = {"fx": fx, "answer": dict(g, evidence=S._ev(g)) if g is not fx["item"] else None}
    if str(g.get("payment_date") or "")[:10] != str(f.get("payment_date") or "")[:10] or str(g.get("carc") or "") != str(f.get("carc") or ""):
        out["latest"] = _latest(conn, f, fx)
    k = A.kind(g, fx)
    rows = _sessions(conn, g, fx) if k == "course" and not A.INJECTION.match(A._code(g)) else _same_refusal(g, fx) if k == "repeat" else \
        _unpriced_lines(g, fx) if k == "unpriced" else []
    out["together"] = rows
    out["sizes"] = _sizes(conn, [x["line_key"] for x in rows if x.get("line_key")])
    who = clinician_sent(conn, f, fx.get("ctx"))
    if who:
        out["clinician"] = who
    if f.get("category") in S.SHORT:
        S.short_check(conn, fx)         # (kept on the facts: why a short payment is wrong, as its page argues it: day_order)
    line = ema_only.line_read(g, fx, k)
    if line.get("signal") in COUNTED_IN:
        # (the payer's own payment of the code on a day like this one: its page tells the biller to ask for the same)
        out["paid_like"] = story._payer_paid_like(conn, line)
    return out


def _latest(conn: Any, f: dict, fx: dict) -> dict | None:
    """The remittance of the payer's newest answer of the service: {'trace_number', 'payment_date', 'payer_claim_control_number'}."""
    from .settled import same_company
    keys = set(S._service_keys(f))
    rows = [x for x in fx["r835"]["rows"] if x.get("line_key") and (x.get("svc"), x.get("code")) in keys and x.get("status") != "22"
            and same_company(S.row_group(x)[0], f.get("payer_group"))]
    x = max(rows, key=lambda x: str(x.get("date") or ""), default=None)
    got = conn.execute("SELECT t.trace_number, t.payment_date, c.payer_claim_control_number FROM claims c JOIN transactions t ON t.transaction_key = c.transaction_key "
                       "WHERE c.claim_key = ?", (x["claim_key"],)).fetchone() if x else None
    return dict(zip(("trace_number", "payment_date", "payer_claim_control_number"), tuple(got))) if got else None


def _own_line(f: dict, fx: dict | None) -> dict:
    """The item's own line as a row of the letter's list."""
    x = next((x for x in S.own_rows(fx) if x.get("line_key") and x["line_key"] == f.get("line_key")), {}) if fx is not None else {}
    return {"svc": str(f.get("service_date") or "")[:10], "code": A._code(f), "mods": sorted(A._mods(f)), "units": A.units_billed(f, fx),
            "charge": int(x.get("charge") or f.get("charge_cents") or 0), "line_key": f.get("line_key"), "own": True, "pcn": f.get("patient_control_number"),
            "pccn": x.get("pccn"), "on": str(f.get("payment_date") or "")[:10]}


def _sessions(conn: Any, f: dict, fx: dict) -> list[dict]:
    """Every session of the course the payer refused for the same reason, the item's own among them, in the order of their days: the ones its page
    counts (surgery_days.gather_days, answer_steps.sister_days), each with its own claim."""
    own, got = _own_line(f, fx), A.other_days(f, fx)
    pairs, keys = [x for x in got.get("refused") or []], got.get("lines") or []
    held: dict[str, dict] = {}
    for k in dict.fromkeys(keys):
        r = conn.execute("""SELECT l.modifiers, l.charge_cents, c.patient_control_number, c.payer_claim_control_number, t.payment_date FROM lines l
                            JOIN claims c ON c.claim_key = l.claim_key JOIN transactions t ON t.transaction_key = c.transaction_key WHERE l.line_key = ?""", (k,)).fetchone()
        if r:
            held[k] = {"mods": sorted(A._set(r[0])), "charge": int(r[1] or 0), "pcn": r[2], "pccn": r[3], "on": str(r[4] or "")[:10], "line_key": k}
    out = [own] + [dict({"mods": []}, **held.get(k or "", {}), svc=x[0], code=x[1]) for x, k in zip_longest(pairs, keys) if x and x[:2] != [own["svc"], own["code"]]]
    return sorted(out, key=lambda x: (x["svc"], x["code"]))


def _claim_rows(f: dict, fx: dict | None) -> list[dict]:
    """The lines of the item's own claim on its remittance."""
    if fx is None:
        return []
    return list({x["line_key"]: x for k in ("rows", "day_rows", "bill_rows") for x in fx["r835"].get(k) or [] if x.get("line_key") and x.get("code")
                 and x.get("claim_key") == f.get("claim_key") and x.get("status") != "22"}.values())


def _as_row(x: dict, f: dict) -> dict:
    return {"svc": str(x.get("svc") or f.get("service_date") or "")[:10], "code": str(x["code"]), "mods": sorted(A._set(x.get("modifiers"))),
            "units": int(abs(float(x.get("ounits") or x.get("units") or 1))) or 1, "charge": int(x.get("charge") or 0), "line_key": x["line_key"],
            "own": x["line_key"] == f.get("line_key")}


def _in_order(rows: list[dict]) -> list[dict]:
    return sorted(rows, key=lambda x: (x["svc"], x["code"], len(x["mods"]), x["mods"], x.get("line_key") or ""))


def _same_refusal(f: dict, fx: dict) -> list[dict]:
    """The lines of the claim the payer refused for the item's own reason and paid nothing on (what the page of a repeat lists)."""
    return _in_order([_as_row(x, f) for x in _claim_rows(f, fx) if not (x.get("paid") or 0) and any(r == A._carc(f) for _g, r, _a in x.get("adj") or [])])


def _unpriced_lines(f: dict, fx: dict) -> list[dict]:
    """The lines of the claim whose whole charge the payer took as the contract's reduction: the item's own and answer_steps._same_answer's."""
    codes = {A._code(f), *A._same_answer(f, fx)}
    svc = str(f.get("service_date") or "")[:10]
    got = {x["line_key"]: x for k in ("rows", "day_rows") for x in fx["r835"].get(k) or [] if x.get("line_key") and x.get("code") in codes and x.get("status") != "22"
           and str(x.get("svc") or "")[:10] == svc and not (x.get("paid") or 0) and not (x.get("allowed") or 0) and (x.get("charge") or 0) > 0
           and sum(a or 0 for _g, c, a in x.get("adj") or [] if c == "45") >= x["charge"]}
    newest = max((str(x.get("date") or "") for x in got.values()), default="")
    return _in_order([_as_row(x, f) for x in got.values() if str(x.get("date") or "") == newest])


def _sizes(conn: Any, keys: list[str]) -> dict[str, int]:
    """{line key: what the payer should allow for it}, by the line's own item."""
    out = {}
    for k in dict.fromkeys(keys):
        r = conn.execute("SELECT MAX(expected_cents) FROM findings WHERE line_key = ? AND category IN ('denial', 'bundling')", (k,)).fetchone()
        if r and int(r[0] or 0) > 0:
            out[k] = int(r[0])
    return out


# ------------------------------------------------------------------------------------------------------- shared words
def reason_words(carc: Any) -> str:
    """A reason code's own words. Where they send the reader to the remarks, the letter gives the remarks themselves."""
    return CARC.get(str(carc or ""), "").replace(" (see RARC)", "")


def refusal(f: dict) -> str:
    """The payer's own words of the refusal, every remark with its meaning: 'reason code 96: Non-covered charge(s); remarks N115: ...; N386: ...'."""
    carc = A._carc(f)
    said = f"reason code {carc}: {reason_words(carc)}".rstrip(": ") if carc else "no reason code"
    rem = [r.strip() for r in str(f.get("rarc") or "").split(",") if r.strip()]
    if rem:
        said += f"; remark{'s' if len(rem) > 1 else ''} " + "; ".join(f"{r}: {RARC[r]}" if RARC.get(r) else r for r in rem)
    return said


def cpt(code: Any) -> str:
    """'CPT 17000', 'HCPCS G6001'."""
    c = str(code or "")
    base = c.split("-")[0]
    return f"{'HCPCS' if base[:1].isalpha() and base[1:].isdigit() else 'CPT'} {c}"


def _name(x: dict) -> str:
    return cpt("-".join([x["code"], *([",".join(x["mods"])] if x.get("mods") else [])]))


def _billed(f: dict) -> str:
    return cpt(A._billed(f)) if f.get("procedure_code") else "The service"


def _note(clinical: list[str] | None, said: str, prompt: str) -> str:
    """What the record shows: the reviewed note's own paragraphs, else the prompt a person fills."""
    return f"{said}:\n\n" + "\n".join("  " + p for p in clinical) if clinical else f"{said}: [{prompt}]."


def _list(rows: list[dict], apart: bool = False) -> str:
    """The lines a letter asks for, numbered. apart: each on a claim of its own, so each names its day, its claim and the remittance that refused it
    (the lines of one claim share the day the letter's head gives)."""
    out = []
    for i, x in enumerate(rows, 1):
        said = f"  {i}. {_name(x)}" + (f" on {day(x['svc'])}" if apart else "") + (f", {x['units']} units" if int(x.get("units") or 1) > 1 else "") + (f", billed {usd(x['charge'])}" if x.get("charge") else "")
        where = [f"account number {x['pcn']}" if x.get("pcn") else "", f"payer claim number {x['pccn']}" if x.get("pccn") else "",
                 f"remittance of {day(x['on'])}" if x.get("on") else ""] if apart else []
        out.append(said + (f" ({', '.join(w for w in where if w)})" if any(where) else ""))
    return "\n".join(out)


def _worth(rows: list[dict], sizes: dict, f: dict) -> int | None:
    """What the letter's lines come to together, where every one of them has its price; None where one has none."""
    got = [int(sizes.get(x.get("line_key") or "") or (f.get("expected_cents") if x.get("own") else 0) or 0) for x in rows]
    return sum(got) if got and all(c > 0 for c in got) else None


def _what(f: dict, fx: dict | None) -> tuple[str, bool]:
    """(what was refused, by name; whether it is several services): every service of a whole claim, else the line."""
    whole = _whole(f, fx)
    return whole or _billed(f), bool(whole and " and " in whole)


def _ask(f: dict, rows: list[dict], sizes: dict, how: str = "", verb: str = "reprocess", fx: dict | None = None) -> str:
    """'Requested action: ...', with the amount where every line's is known and never an amount nobody knows. fx: a letter about a whole claim names
    every service of it, because the amount is the whole claim's."""
    if len(rows) > 1:
        total = _worth(rows, sizes, f)
        return f"Requested action: {verb} the {len(rows)} services listed above{how} and pay " + (
            f"the allowed amount of each, {usd(total)} in all." if total else "the plan's allowed amount for each.")
    one, (what, many) = int(f.get("expected_cents") or 0), _what(f, fx)
    if one > 0 and not many and fx is not None:
        # (a plan that pays second owes what the payer before it left, never an allowed amount of its own: 1 Jan 2027)
        from . import second_payer
        before = second_payer.behind(fx) or {}
        if before.get("share") == one:
            return f"Requested action: {verb} {what}{how} and pay the {usd(one)} that {before['first']} left."
    return f"Requested action: {verb} {what}{how} and pay " + ((f"the allowed amount of each, {usd(one)} in all." if many else f"the allowed amount of {usd(one)}.") if one > 0 else
                                                              f"the plan's allowed amount{' for each' if many else ''}.")


def _paid_another_day(f: dict, fx: dict | None, rest: str = "") -> str | None:
    """The payer's own payment of the same code for the same patient on another day (answer_steps.paid_day)."""
    p = A.paid_day(f, fx)
    return f"The plan paid {cpt(A._code(f))} of {day(p['svc'])} for the same patient on its remittance of {day(p['on'])}{rest}." if p else None


def _paid_page(f: dict, fx: dict | None) -> list[str]:
    p = A.paid_day(f, fx)
    return [f"The plan's remittance of {day(p['on'])}, on which it paid {A._code(f)} of {day(p['svc'])}"] if p else []


def _body(*parts: str | None) -> str:
    return "\n\n".join(p for p in parts if p)


def _plural(n: int, one: str, many: str) -> str:
    return one if n == 1 else many


# ------------------------------------------------------------------------------------------------------- the letters
def _course(f: dict, fx: dict | None, d: dict, clinical: list[str] | None) -> dict:
    """No authorization for one day of a treatment given over many: the course has one, and one letter asks for every session refused so."""
    from . import surgery_days
    if A.INJECTION.match(A._code(f)):
        return _injection(f, fx, d, clinical)
    rows = d.get("together") or [_own_line(f, fx)]
    name, n, many = COURSE[surgery_days.course(A._code(f)) or "drug"], len(rows), len(rows) > 1
    codes = " and ".join(sorted({x["code"] for x in rows}))
    p = A.paid_day(f, fx)
    said = (f"The {n} services listed here were denied for one and the same reason, {refusal(f)}. They belong to one {name} for the same patient, and this one letter "
            f"asks for all of them:\n\n{_list(rows, apart=True)}" if many else
            f"{_billed(f)} on the date of service above was denied with {refusal(f)}. It is one session of a {name}.")
    prompt = f"authorization number, which has to list {codes} and " + ("each date above" if many else "this date")
    return {"subject": f"Request for reconsideration of denial: {f'{n} services of one' if many else A._code(f) + ' of a'} {name} ({A._carc(f)} {reason_words(A._carc(f))})",
            "body": _body(said, f"The whole course was authorized under [{prompt}].",
                          _paid_another_day(f, fx, ": it knew of the course") if p else None,
                          _note(clinical, "The treatment record of the course, attached, shows", "") if clinical else "The treatment record of the course is attached.",
                          f"We ask that {'every service listed' if many else 'the service'} be reprocessed with that authorization and paid."),
            "ask": _ask(f, rows, d.get("sizes") or {}), "rows": rows,
            "attachments": ["The authorization of the course, with its number, its codes and its dates", "The treatment record of the course"] + _paid_page(f, fx)}


def _injection(f: dict, fx: dict | None, d: dict, clinical: list[str] | None) -> dict:
    drugs = A._listed(A.drugs_given(f, fx)) or "[the drug]"
    return {"subject": f"Request for reconsideration of denial: {A._code(f)}, the injection of {drugs} ({A._carc(f)} {reason_words(A._carc(f))})",
            "body": _body(f"{_billed(f)} on the date of service above was denied with {refusal(f)}.",
                          f"{cpt(A._code(f))} is the injection of {drugs}. The authorization belongs to the drug, and the injection has none of its own.",
                          "The drug was authorized under [authorization number, with the drug and the dates it covers].",
                          _note(clinical, "The note, attached, shows", "") if clinical else "The note of the visit, attached, shows the drug and its dose.",
                          "We ask that the injection, and every line of the visit denied for the same reason, be reprocessed with that authorization and paid."),
            "ask": _ask(f, [], {}), "attachments": ["The authorization of the drug, with its number, its codes and its dates", "The visit note with the drug and its dose"]}


def _repeat(f: dict, fx: dict | None, d: dict, clinical: list[str] | None) -> dict:
    """Several lines or units of one code refused as too many: one letter for every line of the claim refused so."""
    from .codes import ADD_ON_PRIMARIES
    code, rows = A._code(f), d.get("together") or [_own_line(f, fx)]
    n, units, many = len(rows), A.units_billed(f, fx), len(rows) > 1
    twice = sum(1 for x in rows if x["code"] == code) > 1 or bool(A._mods(f) & (A.SEPARATE_MODIFIERS | {"76"}))
    said = (f"The {n} services listed here, all on the claim named above, were denied for one and the same reason, {refusal(f)}:\n\n{_list(rows)}" if many else
            f"{_billed(f)} on the date of service above{f', billed for {units} units,' if units > 1 else ''} was denied with {refusal(f)}.")
    papers = ["The note and the procedure or treatment record of the date of service, with each lesion's site and size"]
    if code in A.MOHS_STAGES:
        stages = f"each of the {units} extra stages billed" if units > 1 else "the extra stage billed"
        why = _note(clinical, f"{cpt(code)} counts the stages after the first of each tumor. The operative note and the maps, attached, show {stages}",
                    "how many stages after the first each tumor took, and where each tumor was")
        papers = ["The Mohs operative note and the maps of the date of service"]
    elif units > 1 and not A.DRUG.match(code):
        biopsy = code in A.BIOPSY_ADD_ONS
        first = f" The day's first biopsy is billed as {' or '.join(sorted(ADD_ON_PRIMARIES[code]))}, and every other one is a unit of {code}." if biopsy else ""
        why = _note(clinical, f"{cpt(code)} was billed for {units} units, and each unit is {'a biopsy' if biopsy else 'a service'} of its own.{first} The record, attached, "
                    "shows each unit", f"the site and size of each {'biopsy' if biopsy else 'lesion'}, and how the number comes to {units}"
                    + ("; which line stands for which lesion" if many else ""))
        papers = ["The note and the pathology report of the date of service"] if biopsy else papers
    elif twice or many:
        why = _note(clinical, "Each line is a lesion of its own, treated that day, as the record, attached, shows",
                    "each lesion by its site and size, which line stands for which, and why each was treated that day")
    else:
        why = _note(clinical, f"{cpt(code)} was needed on that day, as the record, attached, shows", "what was found that day, what was done, and why it was needed again")
    return {"subject": f"Request for reconsideration of denial: {f'{n} services of one claim' if many else A._billed(f)} ({A._carc(f)} {reason_words(A._carc(f))})",
            "body": _body(said, why, _paid_another_day(f, fx), f"We ask that {'every line listed' if many else 'the line'} be reprocessed and paid."),
            "ask": _ask(f, rows if many else [], d.get("sizes") or {}), "attachments": papers + _paid_page(f, fx)}


def _unpriced(f: dict, fx: dict | None, d: dict, clinical: list[str] | None) -> dict | None:
    """The whole charge written down as the contract's reduction, nothing allowed, no other reason: the plan has to price it."""
    from . import surgery_days
    if surgery_days._is_visit(f) and surgery_days.calls_for(f, surgery_days._around(f, fx)):
        return _visit_at_nothing(f, fx, clinical)
    from .appeals import own_payments, usual_words
    rows, second = d.get("together") or [_own_line(f, fx)], first_payer(d)
    many, code, ev = len(rows) > 1, A._code(f), S._ev(f)
    # the plan's rate is told where its own other payments show it: never a price other plans pay, never the share a first plan left, never a whole claim's amount
    never = not own_payments(ev) or bool(ev.get("payer_has_no_rate"))
    codes = A._listed(list(dict.fromkeys(x["code"] for x in rows)))
    was = A._changed_from(f)
    sizes, one = d.get("sizes") or {}, int(f.get("expected_cents") or 0)
    total = None if never and not second else (_worth(rows, sizes, f) if many else one or None)
    said = (f"The remittance wrote down the whole charge of {cpt(codes)}{f', billed as {cpt(was)},' if was else ''} on the date of service above as the contract's reduction "
            f"({refusal(f)}). It allowed nothing and gave no other reason" + (f":\n\n{_list(rows)}" if many else "."))
    known = f"The plan has a rate for {cpt(code)}, {usual_words(ev)}." if one and not never else None
    named = f"the {len(rows)} services listed above" if many else cpt(code)
    if second:
        # (the plan pays second: what it owes is what the first one left, by no rate of its own)
        return {"subject": f"Request for reconsideration: {codes} written down to $0 with no reason but the contract's reduction ({A._carc(f)})",
                "body": _body(said, "A contract's reduction cannot be the whole charge of a service the first plan covered and paid, and no denial was stated.",
                              f"Please process {'these codes' if many else 'this code'} as the plan that pays second, by what the first plan allowed and left."),
                "ask": f"Requested action: process {named} as the second payer and pay " + (f"the {usd(total)} the first plan left." if total else "what the first plan left."),
                "attachments": []}
    act = f"price {named}"
    return {"subject": f"Request for reconsideration: {codes} priced at $0 with no reason but the contract's reduction ({A._carc(f)})",
            "body": _body(said, "A contract's reduction is what the charge exceeds the plan's rate by. It cannot be the whole charge of a covered service, and no denial was stated.",
                          known, f"Please price {'these codes' if many else 'this code'} by the fee schedule in effect on the date of service, for this clinician and this place, and pay "
                          f"{'them' if many else 'it'}. If no rate is loaded, name the provision of the agreement that says how a code with no rate is paid, and pay by it."),
            "ask": f"Requested action: {act} " + (f"and pay the allowed amount{' of each, ' if many else ' of '}{usd(total)}{' in all' if many else ''}." if total else f"at the plan's rate and pay {'them' if many else 'it'}."),
            "attachments": ([f"A remittance on which the plan paid {code}"] if one and not never else ["The plan's fee schedule for the code, or the page of the agreement on codes with no rate"])}


def _visit_at_nothing(f: dict, fx: dict | None, clinical: list[str] | None) -> dict:
    """A visit beside a surgery whose whole charge went as the contract's reduction, with every modifier the day calls for on it: the plan counted
    it in the surgery, or has no price for it. The letter answers both, as the page does."""
    from . import surgery_days
    want = surgery_days.calls_for(f, surgery_days._around(f, fx))
    mods, beside = A._listed([x["mod"] for x in want]), surgery_days.for_payer(surgery_days._and(x["for"] for x in want))
    shows = surgery_days.for_payer(surgery_days._and(x["shows"] for x in want))
    return {"subject": f"Request for reconsideration: {A._billed(f)} written down to $0 beside {beside} ({A._carc(f)})",
            "body": _body(f"The remittance wrote down the whole charge of {_billed(f)} on the date of service above as the contract's reduction ({refusal(f)}). It allowed nothing and "
                          "gave no other reason.",
                          _note(clinical, f"If the plan counted the visit in {beside}: the visit was a service of its own. Modifier {mods}, on the claim, says so, and the note, attached, "
                                f"shows {shows}", "the problem, and what was found, decided and done about it"),
                          "If it did not: a contract's reduction cannot be the whole charge of a covered visit. Please price it by the fee schedule in effect on the date of service.",
                          "We ask that the visit be reprocessed and paid."),
            "ask": _ask(f, [], {}), "attachments": ["Complete progress note for the date of service, signed", f"The procedure note of {beside}"]}


def _document(f: dict, fx: dict | None, d: dict, clinical: list[str] | None) -> dict:
    """The plan pays nothing until a paper comes: the paper it asked for goes, and nothing is argued."""
    r = A.remarks(f)
    codes = sorted(r & (A.DOCUMENT_RARCS | A.EOB_RARCS))
    goes_by = A.lacks_the_answer(f, fx)         # (a supplement that names no paper goes by the answer of the payer before it, as its page says)
    eob = goes_by or bool(r & A.EOB_RARCS) and not r & A.DOCUMENT_RARCS
    medicare, (what, many) = A._medicare(f), _what(f, fx)
    if eob:
        first = first_payer(d) if fx is not None else None
        known = f.get("_eob") or {}
        seen = A.first_payers_answer(f, fx) if not first and not known else None
        if first:
            asked, paper, encl = "the other insurer's answer", first[0], [first[1]]
        elif seen:
            # (the page names it: the answer of the payer before this one, whichever way the claim went on)
            whose = A._poss(seen["payer"]) + (f" remittance of {day(seen['on'])}" if seen["on"] and not seen.get("posted") else " explanation of benefits")
            asked, paper, encl = "the other insurer's answer", f"Attached: {whose}, its answer for this service.", [A._cap(whose)]
        elif known.get("group") and known.get("date"):
            asked, paper = "the other insurer's answer", f"Attached: {A.eob_words(f)}."
            encl = [A.eob_words(f)]
        else:
            name = _plan_named(f, fx) or "[the insurer that pays first]"
            asked, paper = "the other insurer's answer", f"Attached: {A._poss(name)} explanation of benefits for this service, [with what it allowed, paid and left]."
            encl = [f"{A._poss(name)} explanation of benefits for this service"]
        lacks = A.PAPER_SAID.get(A._carc(f)) if goes_by else None
    else:
        named = [A.DOCUMENT_WORDS[c] for c in sorted(r & A.DOCUMENT_RARCS)]
        bills = [A.CLAIM_PAPERS[c] for c in sorted(r & set(A.CLAIM_PAPERS))]
        note = not bills or bool(r & A.DOCUMENT_RARCS - set(A.CLAIM_PAPERS))
        asked = A._listed(named) if named else "a document"
        lacks = A.PAPER_SAID.get(A._carc(f)) if not named else None
        if r & A.DOCUMENT_RARCS == {"N706"}:
            # (it names no paper: the plan's own request does, and it was the other insurer's EOB as often as the note)
            papers = "[the paper its request letter or its portal names: the record of the service, or the other insurer's explanation of benefits]"
        else:
            papers = A._listed([*([A.record_words(f) + (", with the photos" if "N929" in r else "")] if note else []), *bills])
        paper, encl = f"Attached: {papers}.", [papers[:1].upper() + papers[1:]]
    wrong = A.diagnosis_remarks(f)
    fix = (f"The remittance also says that {' and '.join(A.DIAGNOSIS_WORDS[c] for c in wrong)} ({', '.join(wrong)}). The diagnosis of this service is [the code and what it "
           "stands for, as the note has it]." if wrong else None)
    return {"subject": (f"Request for reconsideration: {what} with the record asked for ({A._carc(f)})" if medicare else f"Records the plan asked for: {what} ({', '.join([A._carc(f), *codes])})"),
            "body": _body(f"The plan answered {what} on the date of service above with {refusal(f)}." + (f" In plain words, {lacks}." if lacks else ""),
                          f"{'It did not say which paper it needs: if it is another one, please name it.' if goes_by else f'It asked for {asked}.'} {paper}", _note(clinical, "The record shows", "") if clinical and not eob else None, fix,
                          ("Please add it to the claim, finish the review and pay the claim." if not medicare else
                           f"We ask that {'the services' if many else 'the service'} be reviewed with it and paid.")),
            "ask": _ask(f, [], {}, verb="process", how=" with the record attached" if not eob else " with that answer", fx=fx), "attachments": encl,
            **({} if medicare else {"desk": "Claims, Medical Records", "process": "This is the answer to the plan's request for records on the claim named above. It is not a corrected claim: "
                                    "nothing on the claim has changed."})}


def _plan_named(f: dict, fx: dict | None) -> str | None:
    """The insurer a request for another insurer's answer means, where the payer's remittance or EMA names it (answer_steps._document's own order)."""
    if fx is None:
        return None
    others, told = A._plans_seen(f, fx)
    if told:
        return S.name_words(told, told)
    listed, before = A._plan_listed(f, fx) if others else (None, False)
    return A._plan_said(fx, listed) if listed and before else None


def _taken_back(f: dict, fx: dict | None, d: dict, clinical: list[str] | None) -> dict | None:
    """The plan paid the service, took the payment back and left it refused: its own payment is the heart of the letter."""
    from . import surgery_days
    tb = A.taken_back(f, fx)
    if not tb:
        return None
    said = tb.get("said")
    if said:
        f = dict(f, carc=said["carc"], carc_group=said["grp"], rarc=",".join(said["rarc"]) or None)
    r, code, all_ = A.remarks(f), A._code(f), A.claim_taken_back(f, fx)
    # of a whole claim, the services the plan had paid and their payments together; a service it never paid is asked for in a sentence of its own
    what, paid, many = (A._listed(_names(f, fx, set(all_["codes"]))), all_["paid"], True) if all_ else (_billed(f), tb["paid"], False)
    never = _names(f, fx, without=set(all_["codes"]) if all_ else {code})
    also = f"The plan denied {A._listed(never)} of the same claim with it. We ask that {'they' if len(never) > 1 else 'it'} be reprocessed as well." if never else None
    reason = A._carc(f) not in ("", "45", "253")        # (the contract's own reductions are no reason to take a payment back: the page's own test)
    done = "The services were done" if many else "The service was done"
    under = f" (under the name {tb['as']})" if tb.get("as") else ""
    then = "left it denied" if tb.get("kept") else "denied it"
    lead = (f"The plan paid {usd(paid)} for {what} of the date of service above on its remittance of {day(tb['on'])}{under}. It took the payment back"
            f"{', in parts, the last of it' if tb['parts'] else ''} on {day(tb['back_on'])} and {then}" + (f", with {refusal(f)}." if reason else f", and gave no reason but {refusal(f)}." if A._carc(f) else ", and gave no reason for it."))
    how, papers = "", [A.record_words(f)[:1].upper() + A.record_words(f)[1:]] if f.get("procedure_code") else ["The record of the date of service"]
    want = surgery_days.modifier_for(f, fx) if reason else None
    if A._carc(f) == "29":
        got = f", and that remittance shows the claim received on {day(tb['received'])}" if tb.get("received") else ""
        why = (f"The plan had the claim when it paid it{got}. Its own payment is the proof of timely filing: the limit counts from the date of service to the first claim, never to a "
               "later one.")
        papers = []
    elif r & {"N421", "N432"}:
        who = "a recovery audit" if "N432" in r else "a review organization"
        why = _note(clinical, f"The remark says that {who} decided it. The attached record answers what it found", "what its decision says, and what the note shows instead")
    elif not reason:
        why = _note(clinical, f"{done} as billed, as the attached record shows", "") if clinical else (
            f"No written notice of the takeback reached us [or: name the notice, the reason it gives, and why that reason is wrong]. {done} as billed, as the attached record shows.")
    elif want and want.get("mods"):
        mods = A._listed(want["mods"])
        why = _note(clinical, f"The claim went out without modifier {mods}, which belongs on {cpt(code)} beside {want['for']}. The note, attached, shows it",
                    "the problem or the work of its own the modifier stands for")
        how = f" with modifier {mods}"
    else:
        why = _note(clinical, f"{done} and billed correctly, as the attached record shows", "what the note shows that answers the reason given")
    return {"subject": f"Dispute of a payment taken back: {what}, paid on {day(tb['on'])} and denied since" + (f" ({A._carc(f)})" if reason else ""),
            "body": _body(lead, why, "The payment was right when it was made. We ask that it be restored" + (f", and the service reprocessed{how}" if how else "")
                          + (", and that the reason for the takeback be sent to us in writing, with the policy or the contract provision it rests on." if A._carc(f) != "29" else "."), also),
            "taken_back": True,     # (Kentucky's law on taking a payment back goes with it: appeals._closing)
            "ask": f"Requested action: restore the payment of {usd(paid)} for {what}{how}" + ("." if A._carc(f) == "29" else " and give the reason for the takeback in writing."),
            "attachments": [f"The plan's remittance of {day(tb['on'])}, which paid the service", f"The plan's remittance of {day(tb['back_on'])}, which took the payment back", *papers]}


def _late(f: dict, fx: dict | None, d: dict, clinical: list[str] | None) -> dict | None:
    """A claim refused as filed too late: the ground its page names (answer_steps._late), and no other."""
    before, other = A.filed_before(f, fx), A.filed_elsewhere(f, fx)
    tp = S.timely_proof(f, fx) if fx is not None else {}
    lim, (what, many) = tp.get("limit"), _what(f, fx)
    lead = f"{what} on the date of service above {'were' if many else 'was'} denied with {refusal(f)}."
    had = (before["received"] or before["on"]) if before else None
    if before and (not lim or had <= lim):
        num = f", claim number {before['pccn']}" if before.get("pccn") else ""
        why = (f"The plan answered an earlier claim for {'these services' if many else 'this service'} itself on its remittance of {day(before['on'])}{num}"
               + (f", which shows that claim received on {day(before['received'])}" if before["received"] else "") + ". That remittance, attached, is the proof of timely filing.")
        want = f"The claim now denied is for the same service{'s' if many else ''}, and the filing limit counts to the first claim. We ask that it be processed as filed in time and paid."
        encl = [f"The plan's remittance of {day(before['on'])}, which answered the first claim"]
    elif other:
        why = (f"The claim was first filed with {other['payer']}" + (f" on {day(other['filed'])}" if other["filed"] else "") + f", which refused it on {day(other['on'])}. That remittance is attached. "
               "The practice sent the claim to this plan once it knew that the plan covered the patient: [the day the right plan was found].")
        want = "We ask the plan to count its filing limit from that day, to process the claim and to pay it."
        encl = [f"{A._poss(other['payer'])} remittance of {day(other['on'])}"]
    else:
        from .detect import payer_company
        ours, svc = payer_company(f.get("payer_group")), str(f.get("service_date") or "")[:10]
        sends = sorted({s["date"] for s in (fx or {}).get("s837") or [] if s.get("date") and s["date"] >= svc and S._837_payer(s)[1] in ("", ours)})
        went = min([x for x in (sends[:1] + [tp.get("submitted")]) if x], default=None)
        got = tp.get("received")
        inside = bool(went and lim and went <= lim)
        by = f"[the day the report shows, which has to be {day(lim)} or before]" if lim else "[the day the report shows]"
        why = ((f"The claim was first sent on {day(went)}, inside the filing limit, which ended on {day(lim)}. " if inside and not (got and got > lim) else
                f"The claim was first sent on {day(went)}. " if inside else "")
               + f"The clearinghouse's acceptance report (277CA), attached, shows that the plan took the claim on {by}.")
        want = "We ask that the denial be reversed and the claim processed and paid."
        encl = ["The clearinghouse's acceptance report (277CA) of the first claim, with the day the plan took it"]
    return {"subject": f"Request for reconsideration of denial: {what} denied as filed late ({A._carc(f)})", "body": _body(lead, why, want), "ask": _ask(f, [], {}, fx=fx), "attachments": encl}


def _units(f: dict, fx: dict | None, d: dict, clinical: list[str] | None) -> dict:
    """More units or days than the plan accepts: why the day was needed, or what each unit was. Never whether the plan covers the service."""
    code, n = A._code(f), A.units_billed(f, fx)
    if n > 1 and not A.one_a_day(f, fx):
        why = _note(clinical, f"{cpt(code)} was billed for {n} units, and the record, attached, shows each of them",
                    "how many tests, lesions, doses or square centimeters, where, and why that many were needed")
    else:
        why = _note(clinical, f"{cpt(code)} was needed again on that day", "what was found that day, what was done, and why it could not wait or be left out")
    again = A.paid_again(f, fx)
    since = (f"The plan refused {cpt(code)} of {A._listed([day(x[0]) for x in again])} for this patient at first, and paid it on {day(again[0][1])}." if again else None)
    return {"subject": f"Request for reconsideration of denial: {A._billed(f)} denied as more units or days than the plan accepts ({', '.join([A._carc(f), *sorted(A.remarks(f) & {'N362'})])})",
            "body": _body(f"{_billed(f)} on the date of service above was denied with {refusal(f)}.", why, _paid_another_day(f, fx), since, "We ask that the service be reprocessed and paid."),
            "ask": _ask(f, [], {}), "attachments": [A.record_words(f)[:1].upper() + A.record_words(f)[1:]] + _paid_page(f, fx)}


def _place(f: dict, fx: dict | None, d: dict, clinical: list[str] | None) -> dict:
    """Paid to the facility, says the plan: the patient was in none that day."""
    return {"subject": f"Request for reconsideration of denial: {A._billed(f)} denied as paid to a facility ({A._carc(f)})",
            "body": _body(f"{_billed(f)} on the date of service above was denied with {refusal(f)}.",
                          "The patient was not staying in a hospital or a nursing facility that day: [what the eligibility check for the date of service shows]. No facility was paid for this "
                          "service.",
                          _note(clinical, "The service was done in the office, as the note, attached, shows", "") if clinical else "The service was done in the office, as the note, attached, shows.",
                          "We ask that the service be reprocessed and paid."),
            "ask": _ask(f, [], {}), "attachments": ["The eligibility check for the date of service, which shows no facility stay", A.record_words(f)[:1].upper() + A.record_words(f)[1:]]}


def _main(f: dict, fx: dict | None, d: dict, clinical: list[str] | None) -> dict | None:
    """An add-on refused for want of the service it goes with, which the plan paid."""
    m = A.paid_main(f, fx)
    if not m:
        return None
    where = "on the same claim" if m.get("here") else "on another claim of the day"
    what = "the day's other surface radiation service" if m.get("course") else f"the service {A._code(f)} adds to"
    return {"subject": f"Request for reconsideration of denial: the add-on {A._billed(f)}, whose main service was paid ({A._carc(f)})",
            "body": _body(f"{_billed(f)} on the date of service above was denied with {refusal(f)}.",
                          f"The plan paid {cpt(m['code'])}, {what}, {where}, on its remittance of {day(m['on'])}.",
                          _note(clinical, f"The record, attached, shows {cpt(A._code(f))} itself", "what was done and seen, as the code asks"),
                          "We ask that the service be reprocessed and paid."),
            "ask": _ask(f, [], {}), "attachments": [f"The plan's remittance of {day(m['on'])}, on which it paid {m['code']}", A.record_words(f)[:1].upper() + A.record_words(f)[1:]]}


def _unnamed_drug(f: dict, fx: dict | None, d: dict, clinical: list[str] | None) -> dict:
    """A drug under an unlisted code: the plan can price it only by its name, dose, drug code and invoice."""
    code = A._code(f)
    did = "allowed nothing for it" if A._carc(f) == "45" else "counted it in another service"
    return {"subject": f"Request for reconsideration: the drug billed as {A._billed(f)} ({A._carc(f)})",
            "body": _body(f"The plan answered {_billed(f)} on the date of service above with {refusal(f)}, and {did}.",
                          f"{cpt(code)} stands for a drug that has no code of its own. The drug given was [name and strength], [the dose given], National Drug Code [the 11 digits on the package]. "
                          "The invoice, attached, shows its price.",
                          _note(clinical, "The note shows", "") if clinical else None, "We ask that it be priced by the invoice and paid."),
            "ask": f"Requested action: price {cpt(code)} by the invoice attached and pay it.",
            "attachments": ["The drug's invoice", "The record of the injection: the drug, its strength, the dose and the lot"]}


def _visit_auth(f: dict, fx: dict | None, d: dict, clinical: list[str] | None) -> dict:
    """An office visit refused for no authorization: plans want one for the day's drug or procedure, seldom for the visit."""
    beside = sorted({x.split("-")[0] for x in A.refused_beside(f, fx)} - {A._code(f)} | set(A.drugs_given(f, fx)))
    return {"subject": f"Request for reconsideration of denial: the office visit {A._billed(f)} ({A._carc(f)} {reason_words(A._carc(f))})",
            "body": _body(f"{_billed(f)} on the date of service above was denied with {refusal(f)}.",
                          f"An office visit needs no authorization of its own: {cpt(A._code(f))} is not on the plan's list of services that need one [check the list first]."
                          + (f" {A._listed(beside)}, given or done the same day, {_plural(len(beside), 'is a question', 'are questions')} apart from the visit." if beside else ""),
                          _note(clinical, "The visit was a service of its own, as the note, attached, shows", "the problem evaluated and managed at the visit"),
                          "We ask that the visit be reprocessed and paid."),
            "ask": _ask(f, [], {}), "attachments": [A.record_words(f)[:1].upper() + A.record_words(f)[1:], "The plan's list of services that need an authorization, with the visit's code looked up"]}


def _laboratory(f: dict, fx: dict | None, d: dict, clinical: list[str] | None) -> dict:
    """A test refused for want of the laboratory's certificate number (MA120): the number is the whole answer."""
    return {"subject": f"Request for reconsideration of denial: {A._billed(f)}, with the laboratory's certificate number ({A._carc(f)}, MA120)",
            "body": _body(f"{_billed(f)} on the date of service above was denied with {refusal(f)}.",
                          "The test was done in the practice's own laboratory, whose certificate number is [the laboratory's CLIA certificate number]. The certificate is attached.",
                          "We ask that the test be reprocessed with that certificate number and paid."),
            "ask": _ask(f, [], {}, how=" with that certificate number"), "attachments": ["The laboratory's CLIA certificate"]}


def _apart(f: dict, fx: dict | None, d: dict, clinical: list[str] | None) -> dict:
    """The main line of a whole claim, refused as part of another service: why it stands alone, in words that fit its code."""
    words, code = A.separate_words(f, fx), A._code(f)
    said = f"{cpt(code)}{words[len(code):]}" if words.startswith(code) else words
    what, many = _what(f, fx)
    beside = [c for c in A._other_codes(f, fx) if c != code and c not in what]
    shown = "each lesion by its site and size, and how this service was apart from the day's others"
    return {"subject": f"Request for reconsideration of denial: {A._billed(f)} denied as part of another service ({A._carc(f)})",
            "body": _body(f"{what} on the date of service above {'were' if many else 'was'} denied with {refusal(f)}." + (f" The day's other services: {A._listed(beside)}." if beside else ""),
                          # (what a slide is, its report says; what a procedure was apart from, only the note)
                          f"{said}." if A.PATHOLOGY.match(code) and not clinical else _note(clinical, f"{said}. The note, attached, shows", shown),
                          f"We ask that {'the services' if many else 'the service'} be reprocessed and paid."),
            "ask": _ask(f, [], {}, fx=fx), "attachments": [A.record_words(f)[:1].upper() + A.record_words(f)[1:]]}


def _no_reason(f: dict, fx: dict | None, d: dict, clinical: list[str] | None) -> dict:
    """A claim refused with no reason on file anywhere: the reason is what is asked for first."""
    what, many = _what(f, fx)
    done = f"The service{'s were' if many else ' was'} done as billed, as the record, attached, shows"
    return {"subject": f"Request for reconsideration of denial: {what}, denied with no reason",
            "body": _body(f"{what} on the date of service above {'were' if many else 'was'} denied, and the remittance gives no reason.",
                          _note(clinical, done, "") if clinical else f"{done}.",
                          "We ask that the claim be reprocessed and paid, or that the reason be sent to us in writing, with the policy or the contract provision it rests on."),
            "ask": _ask(f, [], {}, fx=fx), "attachments": ["The complete record of the date of service"]}


# the kinds of answer (answer_steps.kind) whose letter is its own; every other kind keeps the letter of its signal (appeals.build_packet)
LETTERS = {"course": _course, "repeat": _repeat, "unpriced": _unpriced, "document": _document, "taken_back": _taken_back, "late": _late, "units": _units, "place": _place,
           "main": _main, "unnamed_drug": _unnamed_drug, "visit_auth": _visit_auth, "no_reason": _no_reason}


def _whole(f: dict, fx: dict | None) -> str | None:
    """The services of a whole claim's refusal, by name: 'CPT 99213, CPT 11102 and CPT 17000'. None for the refusal of one line."""
    names = _names(f, fx)
    return A._listed(names) if names else None


def day_order(d: dict, kinds: str = "") -> tuple[str, str] | None:
    """The argument and the request of a short payment whose page says the plan cut the day's dearest procedure as if it were a later one
    (states.short_check: top_cut), or None. (59 letters said that nothing explained the lower amount, which gave away the one argument there
    was, and asked for less than the two prices they named without a word on why: the plan may take back what it paid the cheaper procedure
    above its share.) `kinds`: the member's cost shares the whole allowed amount went to."""
    from .appeals import money
    f = d.get("answer") or d["finding"]
    said = (d.get("fx") or {}).get("_short_check") or {}
    if said.get("kind") != "top_cut":
        return None
    ev = S._ev(f)
    me, full, owed = cpt(A._code(f)), money(f.get("expected_cents")), int(f.get("shortfall_cents") or 0)
    seen = {x["code"]: x for x in ev.get("same_day") or [] if isinstance(x, dict) and x.get("code")}
    rule = "(CMS Claims Processing Manual, chapter 12, section 40.6)"

    def beside(x: dict) -> str:
        there = (seen.get(x["code"]) or {}).get("claim")
        more = [f"on our claim {there}"] if there and there != f.get("patient_control_number") else []
        # (an answer that is not on our files is ours to look for: the plan is told of the procedure alone)
        more += [] if x.get("unseen") else ["refused"] if not x.get("allowed") and not x.get("paid") else [f"allowed at {money(x['allowed'])}"]
        return cpt(x["code"]) + (f" ({', '.join(more)})" if more else "")

    if said.get("how") == "add_on":
        why = f"{me} is an add-on code: it is priced in full beside its primary procedure, never reduced as a later procedure. It was allowed at about half."
    elif said.get("how") == "only":
        why = (f"{me} was the only procedure of that day a multiple-procedure reduction can apply to, and it was allowed at about half. The reduction starts "
               f"with a day's second procedure {rule}.")
    else:
        why = (f"{me} was the highest-valued procedure of that day, beside {A._listed([beside(x) for x in said['others']])}, and it was allowed at about half, "
               f"as if it were a later one. A multiple-procedure reduction applies to the lower-valued procedures of a day: the highest-valued one is paid in "
               f"full {rule}.")
    if any(x.get("adj") and any(str(a[1]) == "59" for a in x["adj"]) for x in S.own_rows(d["fx"]) if x.get("line_key") == f.get("line_key")):
        why += " The remittance gives reason code 59 (multiple or concurrent procedure rules) for the cut."
    back, net = int(ev.get("back_cents") or 0), int(ev.get("net_cents") or 0)
    if back and said.get("how") == "first":
        low = cpt(said["others"][0]["code"]) if len(said["others"]) == 1 else "the lower-valued procedures"
        least = "at least " if any(x.get("unseen") for x in said["others"]) else ""
        why += (f"\n\nWith {me} allowed in full, the reduction belongs on {low} and takes {money(back)} off the amount allowed there. For the day, "
                f"{least}{money(net or owed)} is still owed.")
    # (a member the plan pays the cost share of, or who may not be billed for one: only the plan's own part counts)
    part = f" The plan's own part of {'that' if back else 'the difference'} is {money(owed)}." if net and owed < net else ""
    why += part + "\n\n" + ("Please reprocess the day in that order" if said.get("how") == "first" else "Please reprocess the line at its full amount") + \
        ("" if kinds else " and pay the difference") + ", or send the plan's written multiple-procedure policy and the order it used."
    where = ", with any reduction on the lower-valued procedure instead," if back and said.get("how") == "first" else ""
    return why, f"Requested action: allow {me} at its full amount of {full}{where} and pay the {money(owed)} still owed."


def _names(f: dict, fx: dict | None, only: set[str] | None = None, without: set[str] = frozenset()) -> list[str]:
    """The refused services of a whole claim, each by its name (only: those of these codes; without: all but these); [] for the refusal of one line."""
    from . import ema_only
    item = f.get("_item") or f
    if item.get("signal") != ema_only.WHOLE:
        return []
    return list(dict.fromkeys(_name({"code": x["code"], "mods": [m for m in str(x.get("mods") or "").split(",") if m]}) for x in ema_only.refused_lines(item, fx)
                              if (only is None or x["code"] in only) and x["code"] not in without))


def services(d: dict) -> str:
    """What a denial's letter is about, by name: every service of a whole claim's refusal, or the line's own code."""
    f = d.get("answer") or d["finding"]
    return _whole(d["finding"], d.get("fx")) or _billed(f)


def several(d: dict) -> bool:
    return " and " in services(d)


def letter(d: dict, clinical: list[str] | None = None) -> dict | None:
    """The letter of the item's own kind of answer: {'subject', 'body', 'ask', 'attachments'} and, where they differ from the usual ones, 'desk',
    'process' and 'rows' (the lines of several days it asks for). None where the letter of its signal says what its page says."""
    from . import ema_only
    fx, f = d.get("fx"), d.get("answer") or d["finding"]
    k = A.kind(f, fx)
    build = LETTERS.get(k or "")
    g = ema_only.line_read(f, fx, k)
    if not build and k == "missing" and {x["key"] for x in A.asked(g, fx)} == {"laboratory"}:
        build = _laboratory
    if not build and k is None and g.get("signal") in COUNTED_IN and (f.get("signal") == ema_only.WHOLE or A.PATHOLOGY.match(A._code(g))):
        # (a reading of the laboratory is of a specimen of its own, never "a separate lesion, site or session")
        build = _apart
    return build(g, fx, d, clinical) if build else None


# ------------------------------------------------------------------------------------- what every letter says as well
def first_payer(d: dict) -> tuple[str, str] | None:
    """Where this plan got the claim second: what the payer before it did, in a sentence, and its remittance among the enclosures. Its page says so
    of whatever goes to a second payer (second_payer.behind_step). None for a first payer's claim."""
    from . import second_payer
    fx = d.get("fx")
    got = second_payer.behind(fx) if fx is not None else None
    if not got:
        return None
    first = str(got["first"])
    parts = [f"{word} {usd(got[k])}" for word, k in (("paid", "paid"), ("left", "share")) if got.get(k)]
    # (the claim file and EMA know the day the claim went on or the payment was posted, never the day of the first payer's remittance)
    on = day(got["on"]) if got.get("on") and got["by"] == "835" else None
    said = f"{A._cap(first)} answered this claim first" + (f", on {on}" if on else "") + (f": it {' and '.join(parts)}" if parts else "") + "."
    paper = A._cap(A._poss(first)) + " remittance" + (f" of {on}" if on else " for this service")
    return f"{said} Its remittance is attached.", paper


def beside(d: dict, body: str) -> tuple[list[str], list[str]]:
    """What a letter of any kind says as well: (sentences, enclosures) of the first insurer's answer and of a payment the plan made and took back, each
    where the letter does not speak of it already."""
    said, papers = [], []
    first = first_payer(d)
    if first and first[1] not in body and "answered this claim first" not in body:
        said.append(first[0])
        papers.append(first[1])
    fx, f = d.get("fx"), d.get("answer") or d["finding"]
    like = d.get("paid_like")
    if like and "for the same patient" not in body:
        days = [day(x) for x in like["dates"]]
        said.append(f"The plan paid {cpt(A._code(f) or like.get('code'))} for the same patient on {A._listed(days)}{' and on other days' if like['n'] > len(days) else ''}, with the same "
                    "services beside it.")
        papers.append(f"The plan's remittance{'s' if like['n'] > 1 else ''} that paid {A._code(f) or like.get('code')} on {'those days' if like['n'] > 1 else 'that day'}")
    elif fx is not None and A.kind(f, fx) == "policy" and A.paid_day(f, fx) and "for the same patient" not in body:
        said.append(str(_paid_another_day(f, fx)))
        papers += _paid_page(f, fx)
    tb = A.taken_back(f, fx) if fx is not None and f.get("category") in ("denial", "bundling") else None
    if tb and "took the payment back" not in body:
        said.append(f"The plan first paid this {'claim' if _names(f, fx) else 'service'}, {usd(tb['paid'])} on its remittance of {day(tb['on'])}, and took the payment back on {day(tb['back_on'])}. Please send us its "
                    "reason in writing.")
        papers.append(f"The plan's remittance of {day(tb['on'])}, which paid the service")
    return said, papers
