"""
NA1 (the critic's reproduction of 16 Dec 2026): a line the payer's remittance leaves out.

A payer answers a claim on an 835 and names some of its lines only. The line it leaves out has no payment, no denial and
no reason anywhere, and it was on no list: every never-answered check worked a whole claim at a time, so one answer to
the claim stood for all of it (Production's check left out any bill with an 835, the 837 pass any bill a payer answered
as its primary, and the check for a line left unpaid any visit with a remittance).

The rule: the lines a remittance left out are listed as never answered, one item per claim that names them, 60 days after
that answer. The guards, each with its own test below: the line answered on another remittance, under CO-97, by its
original code, by a one-day service period, on another date, by its charge alone, at the claim's level; a line a period of
several days hides (nothing can tell); a G2211 beside a visit billed with modifier 25, a 99024, a code the payer never
pays, a code the owner does not pursue; an answer under 60 days old; a line billed to the patient; a person's decision on
the same service; a newer bill that carries it.

Every test runs on the server's store file and on the compact in-memory store the serverless cycle builds, and most run
three ways: a claim only EMA's reports know ("ema"), one only the 837s know ("837"), and one both know ("both").

Every name, claim id, EMA claim number, check number, amount and date here is invented (tests/ema_fixtures.py,
tests/test_ema_wiring, tests/test_837_sends, tests/test_detect_unanswered_more).
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import ema_ledger as el  # noqa: E402
from remitwatch.detect import OPEN_837_ID, UNSEEN_KEY, WAITING_837_META, Detector, _fid  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests.limits import every_limit_confirmed
from tests.test_837_sends import clm837, member_of, send  # noqa: E402
from tests.test_detect_unanswered_more import BCBS, KINDS, TC, TODAY, _decide, _name, _rates, _world, activity  # noqa: E402
from tests.test_ema_wiring import Log, adj, charge, load, pay, remit  # noqa: E402

D = dt.date
SVC, SVD = "2026-03-02", D(2026, 3, 2)      # the visit
SENT = "20260304"                           # the day its claim went out (an 837's BHT04)
ANS = "2026-03-28"                          # the day Blue Cross's remittance answered it, 74 days before TODAY
NEXT = "2026-04-05"                         # a second remittance, its 60 days over by June 5 too: only its lines settle anything
BC = ("BLUE CROSS TEST", "BCT01")           # Blue Cross as the 837s and the remittances name it
WAYS = ["ema", "837", "both"]               # what knows the claim: EMA's reports, the 837s, or both
VISIT = [("99214", 180), ("17110", 130)]    # the services billed, (code, dollars)
PAID = (SVC, "99214", 180, 90, [("CO", "45", 90)])      # Blue Cross's answer to the visit's 99214: $90 of $180


def _who(n: int) -> tuple[str, str]:
    """Claim n's invented patient as a remittance or an 837 names them: last name, first name."""
    last, first = _name(n).split(", ")
    return last.upper(), first.upper()


def _answer(s, n: int, lines: list, *, on: str = ANS, trace: int | None = None, status: str = "1", sub: int = 1, payer: str = BC[0],
            who: tuple | None = None) -> str:
    """The remittance of `on` that answers claim n on `lines` [(date, code, charge, paid, [(group, reason, dollars)], {more})].
    `who`: the patient as this one names them, where not as the others do."""
    last, first = who or _who(n)
    return remit(s, trace=F.check_no(trace or n), paid_on=on, payer=payer,
                 claims=[{"pcn": F.claim_id(n, sub), "last": last, "first": first, "member": f"MEMBER{n:06d}", "status": status, "lines": lines}])


def _on_another_bill(s, n: int, other: int, lines: list, on: str) -> str:
    """The remittance of `on` that answers `lines` for claim n's patient on another bill, claim `other`."""
    last, first = _who(n)
    return remit(s, trace=F.check_no(other), paid_on=on, payer=BC[0],
                 claims=[{"pcn": F.claim_id(other), "last": last, "first": first, "member": f"MEMBER{n:06d}", "status": "1", "lines": lines}])


def _reach(s, day: str) -> None:
    """Blue Cross pays another patient on `day`: its remittances reach that day."""
    remit(s, trace=F.check_no(990), paid_on=day, payer=BC[0],
          claims=[{"pcn": F.claim_id(990), "last": "REACHES", "first": "PAT", "member": "MEMBER000990", "status": "1",
                   "lines": [("2026-05-20", "99212", 100, 70, [("CO", "45", 30)])]}])


def _posted(n: int, posted: dict, *, billed: list = VISIT, on: dt.date = D(2026, 3, 31), status: str = "Payment Pending",
            payer: str = F.PAYERS["bcbs"], ins: dict | None = None) -> list:
    """Claim n in EMA's Production report: the charges of March 4 and the payer's payments of `on` on the lines of `posted`
    ({code: dollars}), the rest of each charge written down."""
    lk, amounts = F.link_no(n), dict(billed)
    kw = {"patient": _name(n), "svc": SVD, "status": status, "payer": payer, "primary": payer}
    rows = [charge(lk, cpt=c, amount=a, posted=D(2026, 3, 4), **({"ins_charges": ins[c]} if ins and c in ins else {}), **kw)
            for c, a in billed]
    for c, usd in posted.items():
        rows += [pay(lk, F.check_no(n), usd, cpt=c, posted=on, **kw),
                 adj(lk, "CO-45", amounts[c] - usd, cpt=c, posted=on, contractual=True, **kw)]
    return rows


def _visit(s, lg, tmp_path, way: str, n: int, *, billed: list = VISIT, posted: dict | None = None, reach: str = "2026-06-05",
           status: str = "Payment Pending", ins: dict | None = None, extra: list | None = None, sent: str = SENT, mods: dict | None = None,
           payer: str = F.PAYERS["bcbs"], in_ema: list | None = None, ema_sub: int = 1) -> int:
    """Claim n: the visit of March 2, billed to Blue Cross on `billed`. EMA's reports ("ema", "both"): the charges of March 4,
    Blue Cross's payments posted on the lines of `posted` ({code: dollars}, the rest of each charge written down; the 99214 at
    $90 by default), nothing on the others, the A/R pairing EMA's claim n with its claim id, and Blue Cross's other postings
    to June 5. The 837 ("837", "both"): sent March 4. `ins`: {code: dollars billed to insurance}, where not the charge;
    `mods`: {code: its modifiers on the 837}; `in_ema`: the lines EMA holds, where not the ones billed; `ema_sub`: the
    submission number EMA's A/R gives the claim."""
    lk, day = F.link_no(n), D.fromisoformat(reach)
    posted = {"99214": 90} if posted is None else posted
    if way in ("ema", "both"):
        rows = _posted(n, posted, billed=in_ema or billed, status=status, payer=payer, ins=ins)
        still = [(c, a) for c, a in (in_ema or billed) if c not in posted] or billed[:1]
        rows += list(extra or []) + activity(day, n + 50, payer=payer) + activity(day - dt.timedelta(days=16), n + 60, payer=payer)
        load(s, lg, tmp_path, rows, [F.ar_row(claim=F.claim_id(n, ema_sub), link=lk, status=status, current=still[0][1], svc=SVD,
                                              patient=_name(n), cpt=still[0][0], aging=day - dt.timedelta(days=4))])
    if way in ("837", "both"):
        send(s, tmp_path, [clm837(F.claim_id(n), [(c, f"{a:.2f}", "20260302", (mods or {}).get(c, "")) for c, a in billed], payer=BC,
                                  who=_who(n))], sent)
        _reach(s, reach)
    return lk


def run(s, lg, today: str = TODAY) -> Detector:
    """One day's cycle: EMA's summaries read against the remittances on file by then, and the detection run."""
    if s.conn.execute("SELECT 1 FROM ema_lines LIMIT 1").fetchone():
        el.refresh(s, lg, parts="AB", log=Log())
    det = Detector(s, run_id=f"r{today}", today=today)
    det.run()
    assert det.ema_errors == [], det.ema_errors
    return det


def _items(s, n: int) -> list[dict]:
    """Every item of claim n (by its claim id or EMA's number) that is not stale."""
    s.conn.row_factory = None
    cols = [r[1] for r in s.conn.execute("PRAGMA table_info(findings)")]
    return [dict(zip(cols, r)) for r in s.conn.execute(
        """SELECT * FROM findings WHERE COALESCE(stale, 0) = 0 AND (ema_link = ? OR SUBSTR(patient_control_number, 1, 9) = ?)
           ORDER BY signal, finding_id""", (F.link_no(n), F.bill_id(n)))]


def _chased(s, n: int) -> list[dict]:
    """Claim n's never-answered items."""
    return [f for f in _items(s, n) if f["signal"] == "NO_ANSWER"]


def _ev(f: dict) -> dict:
    return json.loads(f["evidence"])


def _waiting(s) -> list[list]:
    row = s.conn.execute("SELECT value FROM meta WHERE key = ?", (WAITING_837_META,)).fetchone()
    return (json.loads(row[0]) if row else {}).get("claims") or []


# --------------------------------------------------------------------------------------------- the line is listed
@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_a_line_the_remittance_leaves_out_is_listed_as_never_answered(tmp_path, kind, way, monkeypatch):
    """Claim 401: Blue Cross's remittance of March 28 pays the 99214 and does not name the 17110 ($130, which Blue Cross
    usually pays at $100). Nothing on file answers the 17110. It is one item, never answered, for the 17110 alone, at $100
    in the list and in the drawer, and its words say what the remittance answered, that it does not name the 17110, and
    what to do."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _rates(s, {"17110": (130, 100)})
    _visit(s, lg, tmp_path, way, 401)
    _answer(s, 401, [PAID])
    run(s, lg)
    got = _items(s, 401)
    assert [f["signal"] for f in got] == ["NO_ANSWER"], f"the 17110 is on no list: {[(f['signal'], f['title']) for f in got]}"
    f, ev = got[0], _ev(got[0])
    assert (ev["codes"], f["procedure_code"], f["charge_cents"], f["work_state"]) == (["17110"], "17110", 13000, "work_now"), (
        ev["codes"], f["charge_cents"], f["work_state"], f["state_basis"])
    assert (f["expected_cents"], f["shortfall_cents"]) == (10000, 10000), (f["expected_cents"], f["shortfall_cents"], ev["line_basis"])
    ip = ev["answered_in_part"]
    assert (ip["source"], ip["codes"], ip["on"], ip["check_tail"], ip["paid_cents"]) == ("835", ["99214"], ANS, "0401", 9000), ip
    assert f"answered 99214 on {ANS}" in f["title"] and f["title"].endswith(": 17110"), f["title"]
    assert "does not name 17110" in f["hint"] and "99214" in f["hint"] and ANS in f["hint"], f["hint"]
    assert f["state_basis"].startswith("No answer from the payer on file for 17110; act by "), f["state_basis"]
    from remitwatch import story
    s.conn.row_factory = None
    told = story.explain(s.conn, f["finding_id"], today=TODAY)
    nxt, why = told["next_step"], told["verdict"]["sentence"]
    assert nxt["expected_cents"] == f["shortfall_cents"], (nxt["expected_cents"], f["shortfall_cents"])
    assert why.startswith("Unanswered in part: ") and "answers 99214 and does not name 17110" in why and "no answer from any payer" not in why, why
    said = " ".join([nxt["action"], nxt["instructions"] if isinstance(nxt["instructions"], str) else " ".join(nxt["instructions"])])
    assert "does not name 17110" in said and "corrected claim" in said, said
    # the drawer's balance and its trace speak of the 17110 too, never of a claim with no answer on file
    if way == "837":
        assert "no payer's answer to 17110 is on file" in told["story"]["balance"]["text"], told["story"]["balance"]["text"]
    if way != "ema":
        assert json.loads(f["trace"])["text"].startswith("The trace found nothing for 17110 since the claim sent of Mar 4, 2026"), f["trace"]
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA1_a_g2211_the_remittance_leaves_out_is_listed_when_the_visit_has_no_modifier_25(tmp_path, kind, monkeypatch):
    """The critic's first case: Blue Cross paid the 99214 of claim 402 and its remittance names no G2211 ($40). The visit was
    billed with no modifier 25, so the G2211 can be paid: it is listed."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _visit(s, lg, tmp_path, "ema", 402, billed=[("99214", 180), ("G2211", 40)])
    _answer(s, 402, [PAID])
    run(s, lg)
    got = _chased(s, 402)
    assert [(_ev(f)["codes"], f["charge_cents"], f["work_state"]) for f in got] == [(["G2211"], 4000, "work_now")], (
        [(f["signal"], f["title"]) for f in _items(s, 402)])
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA1_two_lines_left_out_are_one_item_that_names_both(tmp_path, kind, monkeypatch):
    """Claim 403 billed a 99214, a 17110 and an 11102; the remittance names the 99214 alone. One item, for the 17110 and the
    11102 together: one call to the payer settles both. Its amount is what Blue Cross pays for the two on one day: the 11102
    at $110 and the 17110, the day's second procedure, at half of its $100."""
    for way in WAYS:
        s, lg = _world(tmp_path / way, kind, monkeypatch)
        _rates(s, {"17110": (130, 100), "11102": (200, 110)})
        _visit(s, lg, tmp_path / way, way, 403, billed=VISIT + [("11102", 200)])
        _answer(s, 403, [PAID])
        run(s, lg)
        got = _items(s, 403)
        assert [(f["signal"], _ev(f)["codes"], f["charge_cents"], f["shortfall_cents"]) for f in got] == [
            ("NO_ANSWER", ["11102", "17110"], 33000, 16000)], (way, [(f["signal"], f["title"], f["shortfall_cents"]) for f in got])
        lg.close()
        s.close()


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_a_line_left_out_stays_listed_beside_the_denial_of_another_line_of_its_claim(tmp_path, kind, way, monkeypatch):
    """Claim 404: the remittance denies the 99214 (CO-50, $0) and does not name the 17110. The denial is the 99214's alone:
    its item and the never-answered 17110 are both on Work now, each for its own service."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _rates(s, {"17110": (130, 100)})
    _visit(s, lg, tmp_path, way, 404, posted={})
    _answer(s, 404, [(SVC, "99214", 180, 0, [("CO", "50", 180)])])
    run(s, lg)
    got = [f for f in _items(s, 404) if f["work_state"] == "work_now"]
    chased = [f for f in got if f["signal"] == "NO_ANSWER"]
    others = {f["procedure_code"] for f in got if f["signal"] != "NO_ANSWER"}
    assert [_ev(f)["codes"] for f in chased] == [["17110"]], [(f["signal"], f["title"], f["work_state"]) for f in _items(s, 404)]
    assert others == {"99214"}, [(f["signal"], f["title"]) for f in got]
    lg.close()
    s.close()


# ----------------------------------------------------------------------------- guards: the payer answered the line
def _period(s, lk_like: str, start: str, end: str) -> None:
    """The remittance's 17110 is dated by a service period (DTM*150 and 151), and its claim's statement covers those days."""
    s.conn.execute("UPDATE lines SET service_date = NULL, service_period_start = ?, service_period_end = ? "
                   "WHERE procedure_code = '17110' AND patient_control_number LIKE ?", (start, end, lk_like))
    s.conn.execute("UPDATE claims SET statement_from = ?, statement_to = ? WHERE patient_control_number LIKE ?", (start, end, lk_like))
    s.conn.commit()


ANSWERED = {
    # the remainder, on a second remittance: paid, or denied (then the denial is the item)
    "a_later_remittance_pays_it": lambda s, n: _answer(s, n, [(SVC, "17110", 130, 100, [("CO", "45", 30)])], on=NEXT, trace=n + 30),
    "a_later_remittance_denies_it": lambda s, n: _answer(s, n, [(SVC, "17110", 130, 0, [("CO", "50", 130)])], on=NEXT, trace=n + 30),
    # a line the payer bundled is answered (CO-97): the bundling checks read it
    "bundled_co97": (SVC, "17110", 130, 0, [("CO", "97", 130)]),
    # the payer paid it under another code and says which code was billed (SVC06)
    "its_original_code": (SVC, "17000", 130, 60, [("CO", "45", 70)], {"original_procedure_code": "17110"}),
    # dated by its claim's one-day statement, having no date of its own
    "the_claims_day": (None, "17110", 130, 60, [("CO", "45", 70)]),
    # on another date: the same claim's 17110, on a day the claim never billed (NA10)
    "another_date": ("2026-03-03", "17110", 130, 60, [("CO", "45", 70)]),
    # under another code with nothing said of the billed one, at the billed line's own charge
    "its_charge_under_another_code": (SVC, "17000", 130, 60, [("CO", "45", 70)]),
    # the same beside one more code the claim never billed: each line's own charge is read, not only their sum
    "its_charge_beside_an_added_code": lambda s, n: _answer(s, n, [(SVC, "17000", 130, 60, [("CO", "45", 70)]), (SVC, "A4550", 25, 0, [("CO", "97", 25)])],
                                                            on=NEXT, trace=n + 30),
    # put into the line it names: the 99214 comes back at $310, its own $180 and the 17110's $130
    "its_charge_in_the_answered_line": [(SVC, "99214", 310, 150, [("CO", "45", 160)])],
    # on a remittance that spells the patient's name otherwise: the claim id says whose line it is
    "a_remittance_under_another_name": lambda s, n: _answer(s, n, [(SVC, "17110", 130, 100, [("CO", "45", 30)])], on=NEXT, trace=n + 30,
                                                            who=("REMARRIED", "PAT")),
    "its_original_code_under_another_name": lambda s, n: _answer(
        s, n, [(SVC, "17000", 130, 60, [("CO", "45", 70)], {"original_procedure_code": "17110"})], on=NEXT, trace=n + 30,
        who=("REMARRIED", "PAT")),
}


@pytest.mark.parametrize("way", WAYS[:2])
@pytest.mark.parametrize("case", sorted(ANSWERED))
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_guard_a_line_some_remittance_answers_is_never_unanswered(tmp_path, kind, case, way, monkeypatch):
    """Claim 410: the 17110 is answered after all, in each of the ways a remittance can say so. No never-answered item."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _visit(s, lg, tmp_path, way, 410)
    what = ANSWERED[case]
    _answer(s, 410, what if isinstance(what, list) else [PAID] + ([] if callable(what) else [what]))
    if callable(what):
        what(s, 410)
    run(s, lg)
    assert _chased(s, 410) == [], (case, [(f["title"], f["hint"]) for f in _chased(s, 410)])
    lg.close()
    s.close()


@pytest.mark.parametrize("way", WAYS[:2])
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_guard_a_one_day_period_dates_the_line_and_a_period_of_days_cannot_tell(tmp_path, kind, way, monkeypatch):
    """Claims 411 and 412: the remittance's 17110 has no date of its own. A service period of one day is that day, so the
    line is answered. A period of several days says which claim but not which day: nothing can tell whether it is this
    17110, so nothing is listed, and the run counts the line with its dollars as one it cannot tell."""
    for n, end in ((411, SVC), (412, "2026-03-05")):
        s, lg = _world(tmp_path / str(n), kind, monkeypatch)
        _visit(s, lg, tmp_path / str(n), way, n)
        _answer(s, n, [PAID, (SVC, "17110", 130, 60, [("CO", "45", 70)])])
        _period(s, F.claim_id(n), SVC, end)
        det = run(s, lg)
        assert _chased(s, n) == [], (n, [(f["title"], f["hint"]) for f in _chased(s, n)])
        assert (det.ema_counts.get("left_out_undated"), det.ema_counts.get("left_out_undated_cents")) == (
            (None, None) if end == SVC else (1, 13000)), (n, {k: v for k, v in det.ema_counts.items() if "left_out" in k})
        lg.close()
        s.close()


@pytest.mark.parametrize("reason", ["16", None])
@pytest.mark.parametrize("way", WAYS[:2])
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_guard_a_whole_claim_answer_covers_every_line(tmp_path, kind, way, reason, monkeypatch):
    """Claim 413: a second remittance answers the claim as a whole, with no service line (denied at the claim's level, with a
    reason or with none). That answer covers every line of it, the 17110 too."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _visit(s, lg, tmp_path, way, 413)
    _answer(s, 413, [PAID])
    tk = _answer(s, 413, [(SVC, "17110", 130, 0, [])], on="2026-04-20", trace=443, status="4")
    s.conn.execute("DELETE FROM lines WHERE transaction_key = ?", (tk,))
    if reason:
        s.conn.execute("INSERT INTO adjustments (transaction_key, claim_key, level, group_code, reason_code, amount_cents) VALUES (?, ?, 'claim', 'CO', ?, 13000)",
                       (tk, f"{tk}-0", reason))
    s.conn.commit()
    run(s, lg)
    assert _chased(s, 413) == [], [(f["title"], f["hint"]) for f in _chased(s, 413)]
    lg.close()
    s.close()


@pytest.mark.parametrize("case", ["adjusted", "paid"])
@pytest.mark.parametrize("way", WAYS[:2])
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_guard_money_the_claim_answers_beyond_the_lines_it_names(tmp_path, kind, way, case, monkeypatch):
    """Claim 414: the remittance names the 99214 alone, and its claim's own figures go further. Its charge is the whole $310,
    and a claim-level reason (CO-16) takes $130 off: the 17110's own charge, answered at the claim's level. Or it paid $150
    where its line shows $90: $60 went to a line it does not name. The 17110 is not unanswered."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _visit(s, lg, tmp_path, way, 414)
    tk = _answer(s, 414, [PAID])
    s.conn.execute("UPDATE claims SET charge_cents = 31000, paid_cents = ? WHERE transaction_key = ?",
                   (9000 if case == "adjusted" else 15000, tk))
    s.conn.execute("INSERT INTO adjustments (transaction_key, claim_key, level, group_code, reason_code, amount_cents) VALUES (?, ?, 'claim', 'CO', ?, ?)",
                   (tk, f"{tk}-0", "16" if case == "adjusted" else "45", 13000 if case == "adjusted" else 7000))
    s.conn.commit()
    run(s, lg)
    assert _chased(s, 414) == [], (case, [(f["title"], f["hint"]) for f in _chased(s, 414)])
    lg.close()
    s.close()


@pytest.mark.parametrize("way", WAYS[:2])
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_a_code_the_claim_never_billed_is_named_when_it_may_be_the_answer(tmp_path, kind, way, monkeypatch):
    """Claim 415: the remittance answers the 99214 and a 17000 at $75, which the claim never billed. The charge is not the
    17110's $130, so it is not taken for its answer, and it may be: the 17110 is listed, and the first thing the item says
    to check is that 17000."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _visit(s, lg, tmp_path, way, 415)
    _answer(s, 415, [PAID, (SVC, "17000", 75, 40, [("CO", "45", 35)])])
    run(s, lg)
    got = _chased(s, 415)
    assert [_ev(f)["codes"] for f in got] == [["17110"]], [(f["signal"], f["title"]) for f in _items(s, 415)]
    assert "17000 ($75.00)" in got[0]["hint"] and "did not bill" in got[0]["hint"], got[0]["hint"]
    lg.close()
    s.close()


@pytest.mark.parametrize("way", WAYS[:2])
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_guard_another_bills_remittance_that_answers_the_service(tmp_path, kind, way, monkeypatch):
    """Claim 416, and the same patient's 17110 of that day on another bill (claim 446), which Blue Cross denied: that denial
    is the service's answer and its item, so claim 416's 17110 is no second item."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _visit(s, lg, tmp_path, way, 416)
    _answer(s, 416, [PAID])
    _on_another_bill(s, 416, 446, [(SVC, "17110", 130, 0, [("CO", "50", 130)])], "2026-04-10")
    run(s, lg)
    assert _chased(s, 416) == [], [(f["title"], f["hint"]) for f in _chased(s, 416)]
    lg.close()
    s.close()


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_a_line_answered_on_another_bill_leaves_the_claims_other_line_listed(tmp_path, kind, way, monkeypatch):
    """Claim 417 billed a 99214, a 17110 and an 11102, and its remittance names the 99214 alone. Blue Cross denied that day's
    17110 on another bill (claim 447). The 11102 is still unanswered: the claim's item is for it alone, at its own $110."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _rates(s, {"17110": (130, 100), "11102": (200, 110)})
    _visit(s, lg, tmp_path, way, 417, billed=VISIT + [("11102", 200)])
    _answer(s, 417, [PAID])
    _on_another_bill(s, 417, 447, [(SVC, "17110", 130, 0, [("CO", "50", 130)])], "2026-04-10")
    run(s, lg)
    assert [(_ev(f)["codes"], f["charge_cents"], f["shortfall_cents"]) for f in _chased(s, 417)] == [(["11102"], 20000, 11000)], (
        [(f["signal"], f["title"], f["shortfall_cents"]) for f in _items(s, 417)])
    lg.close()
    s.close()


# ------------------------------------------------------------------------------- guards: a line no payer would pay
@pytest.mark.parametrize("way", WAYS[:2])
@pytest.mark.parametrize("case", ["g2211_beside_25", "99024", "token"])
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_guard_a_line_that_is_never_paid_is_no_item(tmp_path, kind, case, way, monkeypatch):
    """Claims 420 to 422: the remittance leaves out a G2211 beside a visit billed with modifier 25 (Medicare's rule, which
    payers follow: never paid), a 99024 (a visit inside a surgery's global period: no fee of its own), or a line billed at
    one cent. Nothing is owed on any of them."""
    n, code, amount = {"g2211_beside_25": (420, "G2211", 40), "99024": (421, "99024", 60), "token": (422, "17110", 0.01)}[case]
    s, lg = _world(tmp_path, kind, monkeypatch)
    m25 = {"modifiers": json.dumps(["25"])} if case == "g2211_beside_25" else {}
    _visit(s, lg, tmp_path, way, n, billed=[("99214", 180), (code, amount)], mods={"99214": "25"} if m25 else None)
    _answer(s, n, [PAID + (m25,)])
    run(s, lg)
    assert _chased(s, n) == [], (case, [(f["title"], f["hint"]) for f in _chased(s, n)])
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA1_guard_a_g2211_the_837_shows_beside_a_modifier_25_the_remittance_does_not_repeat(tmp_path, kind, monkeypatch):
    """Claim 423: the claim went out as 99214-25 and G2211; the remittance pays the 99214 and repeats no modifier. The claim
    itself says the visit had modifier 25, so the G2211 is never paid: no item, by either pass."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _visit(s, lg, tmp_path, "both", 423, billed=[("99214", 180), ("G2211", 40)], mods={"99214": "25"})
    _answer(s, 423, [PAID])
    run(s, lg)
    assert _chased(s, 423) == [], [(f["title"], f["hint"]) for f in _chased(s, 423)]
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA1_guard_a_g2211_its_payer_pays_on_half_or_fewer_of_its_answers(tmp_path, kind, monkeypatch):
    """Claims 424 and 425: Blue Cross answered twelve other G2211s this year. It denied eight of them (its policy: the owner's
    question for that payer and year), so the one its remittance leaves out is not chased, and the run counts it with its
    dollars. Where it paid eight of the twelve, the one left out is listed."""
    for n, paid in ((424, 4), (425, 8)):
        s, lg = _world(tmp_path / str(n), kind, monkeypatch)
        for i in range(12):
            ok = i < paid
            remit(s, trace=F.check_no(800 + i), paid_on="2026-05-01", payer=BC[0],
                  claims=[{"pcn": F.claim_id(800 + i), "last": "ADDON", "first": "PAT" + chr(65 + i), "member": f"MEMBER8{i:05d}",
                           "lines": [("2026-04-02", "99214", 180, 90, [("CO", "45", 90)]),
                                     ("2026-04-02", "G2211", 40, 16 if ok else 0, [("CO", "45", 24)] if ok else [("CO", "97", 40)],
                                      {"allowed_cents": 1600 if ok else 0})]}])
        _visit(s, lg, tmp_path / str(n), "ema", n, billed=[("99214", 180), ("G2211", 40)])
        _answer(s, n, [PAID])
        det = run(s, lg)
        got = [_ev(f)["codes"] for f in _chased(s, n)]
        assert got == ([["G2211"]] if paid == 8 else []), (n, got)
        assert (det.ema_counts.get("left_out_g2211_policy"), det.ema_counts.get("left_out_g2211_policy_cents")) == (
            (None, None) if paid == 8 else (1, 4000)), {k: v for k, v in det.ema_counts.items() if "left_out" in k}
        lg.close()
        s.close()


@pytest.mark.parametrize("way", WAYS[:2])
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_guard_a_line_ema_shows_answered_settled_or_the_patients(tmp_path, kind, way, monkeypatch):
    """Claims 426 to 429: EMA's own postings settle the line the remittance leaves out. A second check posted by hand paid
    it, the payer's reason is posted on it, the practice took its balance off, or it was billed to the patient alone (a
    cosmetic one). None is the payer's to answer now."""
    if way == "837":
        way = "both"            # (the 837 pass reads EMA's postings on the claim's own EMA claim)
    for n in (426, 427, 428, 429):
        s, lg = _world(tmp_path / str(n), kind, monkeypatch)
        lk, kw = F.link_no(n), {"cpt": "17110", "patient": _name(n), "svc": SVD, "status": "Payment Pending"}
        extra = {426: [pay(lk, "PAPER-426", 100, posted=D(2026, 4, 20), **kw), adj(lk, "CO-45", 30, posted=D(2026, 4, 20), contractual=True, **kw)],
                 427: [adj(lk, "CO-97", 130, posted=D(2026, 4, 20), **kw)],
                 428: [F.production_row(link=lk, noncontractual=130, posted=D(2026, 4, 20), payer=F.PAYERS["bcbs"], **kw)],
                 429: []}[n]
        if n == 429 and way == "both":
            lg.close()
            s.close()
            continue            # (an 837 bills the insurer: a line on it is never the patient's alone)
        _visit(s, lg, tmp_path / str(n), way, n, extra=extra, ins={"17110": 0} if n == 429 else None)
        _answer(s, n, [PAID])
        run(s, lg)
        assert _chased(s, n) == [], (n, [(f["title"], f["hint"]) for f in _chased(s, n)])
        lg.close()
        s.close()


# ---------------------------------------------------------------------------------- the payer's policy and the owner's
def _in_the_exports(s, n: int, *rows, ids: bool = True) -> None:
    """EMA's weekly exports of claim n, the newest pulled on June 9: its visit's two charges (with their bill item ids unless
    `ids` is off, as one layout lists them), the ERA line EMA holds for the 99214, and `rows` about its 17110 (columns of
    ema_rows; an ERA line where one names no family). "older.xlsx" was pulled on May 1."""
    mine = {"claim_id": F.claim_id(n), "service_date": SVC, "payer": "BLUE CROSS TEST", "source_name": "weekly.xlsx"}
    first = [dict(mine, family="charge_lines", activity_type="Charge", cpt=code, charges_cents=usd * 100,
                  bill_item_id=f"{n}{code}" if ids else None, claim_status="Payment Pending", claim_submission_date="2026-03-04")
             for code, usd in VISIT]
    first.append(dict(mine, family="era_lines", cpt="99214", carc="CO-45", adjustments_cents=9000, payments_cents=9000, transaction_date="2026-03-31"))
    s.ingest_ema_rows([dict(r, row_fingerprint=f"{n}-{i}-{r.get('transaction_date')}", source_sha256=r["source_name"], row_index=i)
                       for i, r in enumerate(first + [{**mine, "family": "era_lines", "cpt": "17110", **row} for row in rows])])
    s.conn.executemany("INSERT OR REPLACE INTO ema_sources (source_name, sha256, created_at) VALUES (?, ?, ?)",
                       [("older.xlsx", "older.xlsx", "2026-05-01T08:00:00Z"), ("weekly.xlsx", "weekly.xlsx", "2026-06-09T08:00:00Z")])
    s.conn.commit()


BY_ERA = {"carc": "CO-97", "adjustments_cents": 13000, "payments_cents": 0}
CHARGE = {"family": "charge_lines", "activity_type": "Charge", "charges_cents": 13000, "bill_item_id": "48017110"}
VOID = {**CHARGE, "activity_type": "Void Charge", "charges_cents": -13000}
BY_EFT = {"family": "charge_lines", "activity_type": "Insurance Payment", "payments_cents": 7000, "payment_method": "EFT"}
ALLOWED = {"carc": "CO-45", "adjustments_cents": 6000, "payments_cents": 7000}          # what it paid and left to the patient
SHOWN = {"paid": ALLOWED, "payment": BY_EFT, "on_its_charge": {**CHARGE, "insurance_payments_cents": 7000},
         "on_the_patient": {"carc": "PR-1", "adjustments_cents": 7000}, "voided": VOID, "voided_with_no_id": {**VOID, "bill_item_id": None}}


@pytest.mark.parametrize("way,shown", [("837", x) for x in SHOWN] + [("ema", "paid"), ("both", "paid"), ("both", "on_the_patient"), ("both", "voided")])
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_guard_an_answer_only_emas_weekly_exports_show(tmp_path, kind, way, shown, monkeypatch):
    """Claim 480: the remittance of March 28 leaves the 17110 out, and its own answer never reached this store: EMA's weekly
    exports of June 9 show it (an ERA line of June 8 that pays it or leaves it to the patient's deductible, or a payment of
    the insurer's), or the practice voided its charge since. EMA's Production report is of June 5, or there is none. No item:
    nothing is owed. The line is counted with its dollars."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _rates(s, {"17110": (130, 100)})
    _visit(s, lg, tmp_path, way, 480)
    _answer(s, 480, [PAID])
    _in_the_exports(s, 480, dict(SHOWN[shown], transaction_date="2026-06-08"), ids=shown != "voided_with_no_id")
    det = run(s, lg)
    assert _chased(s, 480) == [], [(f["work_state"], f["title"], f["hint"]) for f in _chased(s, 480)]
    assert (det.ema_counts.get("left_out_in_exports"), det.ema_counts.get("left_out_in_exports_cents")) == (1, 13000), (
        {k: v for k, v in det.ema_counts.items() if "left_out" in k})
    lg.close()
    s.close()


DENIALS = {"bundled": BY_ERA, "information": dict(BY_ERA, carc="CO-16"), "no authorization": dict(BY_ERA, carc="CO-197"),
           "a reduction to nothing": dict(BY_ERA, carc="CO-45"), "not covered, on the patient": dict(BY_ERA, carc="PR-96", payments_cents=13000)}


@pytest.mark.parametrize("way,why", [("837", x) for x in DENIALS] + [("ema", "information"), ("both", "information")])
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_a_denial_only_emas_weekly_exports_show_stays_listed(tmp_path, kind, way, why, monkeypatch):
    """Claim 480: EMA's weekly exports of June 9 show the payer's denial of the 17110, and its remittance never reached this
    store. No other list holds that denial: the line stays, worth what it was, and its item says to read the denial in EMA
    first. It left the list, and on a host with no Production report nothing named it again."""
    from remitwatch import story
    s, lg = _world(tmp_path, kind, monkeypatch)
    _rates(s, {"17110": (130, 100)})
    _visit(s, lg, tmp_path, way, 480)
    _answer(s, 480, [PAID])
    _in_the_exports(s, 480, dict(DENIALS[why], transaction_date="2026-06-08"))
    det = run(s, lg)
    f, = _chased(s, 480)
    said = f"EMA's weekly export shows the payer's answer on 17110 of 2026-06-08 ({DENIALS[why]['carc']}, $0.00 paid): read it in EMA first"
    assert (f["work_state"], _ev(f)["codes"], f["shortfall_cents"]) == ("work_now", ["17110"], 10000)
    assert said in f["hint"] and "left_out_in_exports" not in det.ema_counts, f["hint"]
    nxt = story.explain(s.conn, f["finding_id"], today=TODAY)["next_step"]
    step = nxt["instructions"] if isinstance(nxt["instructions"], str) else " ".join(nxt["instructions"])
    assert f"1. EMA's weekly export shows the payer's answer on 17110 of Jun 8, 2026 ({DENIALS[why]['carc']}, $0 paid): read it in EMA first." in step, step
    lg.close()
    s.close()


OWED = {"taken_back": [dict(BY_EFT, transaction_date="2026-06-02"),
                       dict(BY_EFT, activity_type="Void Insurance Payment", payments_cents=-7000, transaction_date="2026-06-08")],
        "the_newest_figure": [dict(CHARGE, insurance_payments_cents=7000, source_name="older.xlsx"), dict(CHARGE, insurance_payments_cents=0)],
        "charged_again": [dict(VOID, transaction_date="2026-06-02"), dict(CHARGE, bill_item_id="48017111", transaction_date="2026-06-02")],
        "charged_again_with_no_id": [dict(VOID, bill_item_id=None, transaction_date="2026-06-02"),
                                     dict(CHARGE, bill_item_id=None, transaction_date="2026-06-05")],
        "the_patients_payment": [dict(BY_EFT, activity_type="Patient Payment", transaction_date="2026-06-08"),
                                 dict(BY_EFT, activity_type="Payment", payment_method="CARD", transaction_date="2026-06-08")],
        "another_part": [dict(BY_ERA, modifiers="26", transaction_date="2026-06-08")],
        "a_bare_row": [{"adjustments_cents": 0, "payments_cents": 0, "transaction_date": "2026-06-08"}]}


@pytest.mark.parametrize("shown", list(OWED))
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_what_the_weekly_exports_show_that_answers_nothing_keeps_the_item(tmp_path, kind, shown, monkeypatch):
    """Claim 480 again: the insurer's payment on the 17110 was taken back, or the newest export no longer shows one, or its
    charge was voided and entered again, or the money is the patient's, or the ERA line is the professional part's alone or a
    bare $0 with no reason. No payer answered the 17110: it stays listed, and its item names no answer in the exports."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _rates(s, {"17110": (130, 100)})
    _visit(s, lg, tmp_path, "837", 480)
    _answer(s, 480, [PAID])
    _in_the_exports(s, 480, *OWED[shown], ids="no_id" not in shown)
    run(s, lg)
    got = _chased(s, 480)
    assert [(_ev(f)["codes"], f["shortfall_cents"], "weekly export" in f["hint"]) for f in got] == [(["17110"], 10000, False)], [
        (f["title"], f["hint"]) for f in got]
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA1_a_payment_the_exports_show_taken_back_keeps_the_item_and_is_read_first(tmp_path, kind, monkeypatch):
    """Claim 480 again: EMA holds the ERA line that allowed the 17110 $70 on June 2, and its payment was taken back on June 8.
    Nothing stands on it: it stays listed, and the item says what the exports show."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _rates(s, {"17110": (130, 100)})
    _visit(s, lg, tmp_path, "837", 480)
    _answer(s, 480, [PAID])
    _in_the_exports(s, 480, dict(ALLOWED, transaction_date="2026-06-02"), *OWED["taken_back"])
    run(s, lg)
    f, = _chased(s, 480)
    assert "on 17110 of 2026-06-08 (CO-45, $70.00 allowed, taken back since): read it in EMA first" in f["hint"], f["hint"]
    lg.close()
    s.close()


BEFORE = {"denied": (BY_ERA, "CO-97, $0.00 paid"), "paid": (ALLOWED, "CO-45, $70.00 allowed"), "voided": (VOID, None), "nothing": (None, None)}


@pytest.mark.parametrize("shown", list(BEFORE))
@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_the_weekly_exports_beside_the_other_files_leave_one_item(tmp_path, kind, way, shown, monkeypatch):
    """Claim 480 again: the weekly exports list the visit, and the ERA line EMA holds for the 99214 alone. The 17110 is one
    item, whichever other files know the claim. Where EMA's Production report of June 5 shows the 17110 open with nothing
    posted, an ERA line of April 20 in the exports is an answer nobody posted, paid or not: the item stays, and says to read
    it first. A charge voided before that report, which still shows it open, was billed again: it stays too."""
    if way == "837" and shown != "nothing":
        return                                      # (no report of EMA's to show it open: the guard above)
    s, lg = _world(tmp_path, kind, monkeypatch)
    _rates(s, {"17110": (130, 100)})
    _visit(s, lg, tmp_path, way, 480)
    _answer(s, 480, [PAID])
    row, said = BEFORE[shown]
    _in_the_exports(s, 480, *([dict(row, transaction_date="2026-04-20")] if row else []))
    run(s, lg)
    got = [f for f in _items(s, 480) if f["work_state"] == "work_now"]
    assert [(f["signal"], _ev(f)["codes"], f["shortfall_cents"]) for f in got] == [("NO_ANSWER", ["17110"], 10000)], [
        (f["signal"], f["title"]) for f in _items(s, 480)]
    from remitwatch import story
    nxt = story.explain(s.conn, got[0]["finding_id"], today=TODAY)["next_step"]
    step = nxt["instructions"] if isinstance(nxt["instructions"], str) else " ".join(nxt["instructions"])
    words = "EMA's weekly export shows the payer's answer on 17110 of "
    assert (f"{words}2026-04-20 ({said}): read it in EMA first" in got[0]["hint"],
            f"1. {words}Apr 20, 2026 ({str(said).replace('$0.00', '$0')}): read it in EMA first." in step) == (bool(said),) * 2, (got[0]["hint"], step)
    lg.close()
    s.close()


@pytest.mark.parametrize("day,listed", [("2026-04-20", True), ("2026-06-08", False)])
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_emas_own_check_reads_the_weekly_exports_without_the_detector(tmp_path, kind, day, listed, monkeypatch):
    """Claim 480 again, asked of EMA's check alone (ema_checks.unanswered_claims, with no rule of the detector's): the ERA line
    of June 8 is newer than Production's report and pays the 17110; the one of April 20 is read first."""
    from remitwatch import ema_checks as ec
    s, lg = _world(tmp_path, kind, monkeypatch)
    _visit(s, lg, tmp_path, "ema", 480)
    _answer(s, 480, [PAID])
    _in_the_exports(s, 480, dict(ALLOWED, transaction_date=day))
    run(s, lg)
    got = [p for p in ec.unanswered_claims(s.conn, today=TODAY) if (p["evidence"].get("answered_in_part") or {}).get("source") == "835"]
    said = f"EMA's weekly export shows the payer's answer on 17110 of {day} (CO-45, $70.00 allowed): read it in EMA first"
    assert [(p["evidence"]["codes"], said in p["hint"]) for p in got] == ([(["17110"], True)] if listed else []), got
    json.dumps([p["evidence"] for p in got])
    lg.close()
    s.close()


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_an_item_a_person_works_stays_and_names_the_answer_the_exports_show(tmp_path, kind, way, monkeypatch):
    """Claim 481: a biller called about the 17110. The weekly exports of June 12 then show the payer's denial of it, whose
    remittance never came. The item stays, started, and says to read that answer first: a person's work never leaves with
    no item to take it."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _rates(s, {"17110": (130, 100)})
    _visit(s, lg, tmp_path, way, 481)
    _answer(s, 481, [PAID])
    run(s, lg)
    _decide(s, _chased(s, 481)[0]["finding_id"], "in_progress", "Called the payer; it is looking into it")
    _in_the_exports(s, 481, dict(BY_ERA, transaction_date="2026-06-12"))
    run(s, lg, today="2026-06-13")
    got = _chased(s, 481)
    assert [(f["status"], "Called the payer" in (f["notes"] or "")) for f in got] == [("in_progress", True)], [
        (f["signal"], f["status"], f["title"]) for f in _items(s, 481)]
    assert "EMA's weekly export shows the payer's answer on 17110 of 2026-06-12 (CO-97, $0.00 paid)" in got[0]["hint"], got[0]["hint"]
    lg.close()
    s.close()


def _owner_decides(s, key: str, decision: str) -> None:
    """The owner's choice for one pattern on the policy page: "pursue" or "accept"."""
    from remitwatch import ema_checks as ec
    s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (ec.POLICY_KEY, json.dumps(
        {key: {"decision": decision, "by": "Owner One", "at": "2026-05-01T00:00:00+00:00"}})))
    s.conn.commit()


def _never_pays_17110(s, decision: str | None) -> str:
    """25 of Blue Cross's own denials of a 17110 (CO-50, $0) on file, each another patient's: it pays the code on none of
    them. `decision`: what the owner chose for that payer and code on the policy page, or None. Returns the pattern's key."""
    from remitwatch import rarely_paid as rp
    for i in range(25):
        remit(s, trace=F.check_no(700 + i), paid_on="2026-01-20", payer=BC[0],
              claims=[{"pcn": F.claim_id(700 + i), "last": "POLWORLD", "first": "PAT" + chr(65 + i), "member": f"MEMBER9{i:05d}",
                       "lines": [("2026-01-05", "17110", 130, 0, [("CO", "50", 130)])]}])
    key = rp.pattern_key(BCBS, "17110", SVC)
    if decision:
        _owner_decides(s, key, decision)
    return key


@pytest.mark.parametrize("way", ["ema", "both"])
@pytest.mark.parametrize("decision", [None, "pursue", "accept"])
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_guard_a_code_the_payer_never_pays_is_an_item_only_when_the_owner_pursues_it(tmp_path, kind, decision, way, monkeypatch):
    """Claim 430: Blue Cross pays no 17110 (25 denials on file), and its remittance leaves this one out. There is no denial to
    appeal, only a call about a code it never pays: no item while nobody has decided, none once the owner accepted it, one
    where the owner chose to pursue it. It is never silent: the owner's table counts the line with its dollars beside the
    denials."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    key = _never_pays_17110(s, decision)
    _visit(s, lg, tmp_path, way, 430)
    _answer(s, 430, [PAID])
    run(s, lg)
    got = [_ev(f)["codes"] for f in _chased(s, 430) if f["work_state"] == "work_now"]
    assert got == ([["17110"]] if decision == "pursue" else []), (decision, [(f["signal"], f["title"]) for f in _items(s, 430)])
    pat = json.loads(s.conn.execute("SELECT value FROM meta WHERE key = 'ema:payer_policy'").fetchone()[0])["patterns"][key]
    # (45% of its $130: with no 17110 it ever paid, the share it leaves unpaid is sized as a line left unpaid is)
    want = {"accept": (26, None), None: (25, 1), "pursue": (25, None)}[decision]
    assert (pat["n"], pat.get("left_out_n")) == want, pat
    assert decision is not None or pat["left_out_cents"] == 5850, pat
    lg.close()
    s.close()


# The policy page's own code (policy.js) with the scripts it stands on, in node, on the table the site gives it: what the
# row, the phone card, the totals and the Accept question say, and what pressing Pursue sends.
POLICY_PAGE_JS = r"""
const fs = require('fs'), vm = require('vm'), path = require('path');
const read = f => fs.readFileSync(path.join(process.argv[2], f), 'utf8'), html = read('index.html');
const grab = re => { const m = html.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/, /function qs\([^\n]*\n/].map(grab).join('\n');
const calls = [];
const ctx = {console, state: {}, $: () => null, window: {}, document: {querySelector: () => null, querySelectorAll: () => []},
  localStorage: {getItem: () => '', setItem() {}}, setTimeout: () => 0, RWShell: {ask: async () => true},
  api: async (p, o) => { const b = JSON.parse(o.body); calls.push([p, b.pattern, b.decision]); return {decision: b.decision, by: 'Owner Test', at: '2026-06-10T15:00:00+00:00'}; }};
vm.createContext(ctx);
vm.runInContext(helpers + read('today.js') + read('policy.js') + read('data.js'), ctx);
const t = JSON.parse(fs.readFileSync(process.argv[3], 'utf8')), p = t.patterns[0], out = {};
const say = () => ({row: ctx.polRow(p, 0), card: ctx.polCard(p, 0), totals: ctx.polTotalsHtml(t, t.patterns), segs: ctx.polSegs(p, 0), decide: t.totals.decide});
const press = async dec => { const b = {dataset: {i: '0', dec}}; ctx.polBindSegs({querySelector: () => null}, {querySelectorAll: () => [b]}, t.patterns, t); await b.onclick(); };
(async () => {
  out.before = say(); out.accept = ctx.polAcceptWords(p); out.data = ctx.dtPolicyHtml({policy: Object.assign({patterns: 1}, t.totals)});
  await press('pursue'); out.calls = calls.slice(); out.after = say();
  calls.length = 0; await press('pursue'); out.again = calls.length;
  console.log(JSON.stringify(out));
})().catch(e => { console.error(e); process.exit(1); });
"""


def _owners_table(s) -> dict:
    from remitwatch import api_ema
    s.conn.row_factory = None
    return api_ema.policy_table(s.conn)


@pytest.mark.parametrize("kind", KINDS)
def test_NA1_the_owners_policy_page_holds_the_lines_left_out_until_someone_decides(tmp_path, kind, monkeypatch):
    """Claim 430 again, a 17110 Blue Cross never pays. The line is on no list, so the page that decides it says so: the row
    waits for a decision, first in the table, with the line and its dollars, and so do the page's totals, the counts Today
    and the Data tab show, and Ask. Once the owner chooses to pursue the code the line is an item, and no page counts it."""
    import shutil
    import subprocess
    from remitwatch import api_ema, ask_money
    s, lg = _world(tmp_path, kind, monkeypatch)
    key = _never_pays_17110(s, None)
    _visit(s, lg, tmp_path, "ema", 430)
    _answer(s, 430, [PAID])
    run(s, lg)
    t = _owners_table(s)
    row = t["patterns"][0]
    assert (row["pattern"], row["decision"], row["decided_by"], row["left_out_n"], row["left_out_cents"], row["items"]) == (
        key, "pursue", None, 1, 5850, 25), row
    assert t["totals"]["decide"] == {"patterns": 1, "items": 1, "cents": 5850, "left_out_n": 1}, t["totals"]["decide"]
    today = api_ema.decide_totals(s.conn)           # (Today counts the code's 25 denials too, each in the Worklist at no price)
    assert (today["patterns"], today["left_out_n"], today["cents"]) == (1, 1, 5850), today
    monkeypatch.setattr(ask_money, "_policy_table", lambda: t)
    said = ask_money._rarely_paid({})
    assert said["waiting_for_your_decision"] == {"codes": 1, "denials": 0, "lines_a_remittance_left_out": 1, "dollars": 58.5}, said
    assert said["rows"][0]["lines_a_remittance_left_out"] == {"lines": 1, "dollars": 58.5, "on_no_list_until_pursue": True}, said["rows"][0]
    assert "on no list until someone presses Pursue" in said["how"], said["how"]
    node = shutil.which("node")
    if node:                                        # (the four environments all have it; a bare one still checks the rest)
        js, data = tmp_path / "page.js", tmp_path / "table.json"
        js.write_text(POLICY_PAGE_JS, encoding="utf-8")
        data.write_text(json.dumps(t), encoding="utf-8")
        static = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "remitwatch", "static")
        res = subprocess.run([node, str(js), static, str(data)], capture_output=True, text=True, timeout=60)
        assert res.returncode == 0, res.stderr[-1500:]
        page = json.loads(res.stdout)
        for where in ("row", "card"):
            assert "1 line a remittance left out, $59 est.: on no list until you press Pursue" in page["before"][where], page["before"][where]
            assert "Waits for your decision. Its denials stay in the Worklist meanwhile" in page["before"][where], page["before"][where]
        for text in (page["before"]["totals"], page["data"]):
            assert "1 code a payer almost never pays" in text and "(1 line a remittance left out, " in text, text
        assert "The 1 line a remittance left out ($59, est.) is counted with them" in page["accept"], page["accept"]
        assert 'data-dec="pursue" data-i="0" aria-pressed="false"' in page["before"]["segs"], page["before"]["segs"]
        assert page["calls"] == [["/api/ema/policy", key, "pursue"]], page["calls"]     # (an explicit Pursue is sent, though it is the default)
        assert (page["after"]["decide"]["patterns"], page["after"]["decide"]["items"], page["after"]["decide"]["cents"], page["again"]) == (0, 0, 0, 0), page
        assert "listed at the next run" in page["after"]["row"] and "for your decision" not in page["after"]["totals"], page["after"]
    _owner_decides(s, key, "pursue")
    run(s, lg, today="2026-06-11")
    t = _owners_table(s)
    assert (t["patterns"][0].get("left_out_n"), t["totals"]["decide"], api_ema.decide_totals(s.conn)) == (
        None, {"patterns": 0, "items": 0, "cents": 0}, {"patterns": 0, "items": 0, "cents": 0}), (t["patterns"][0], t["totals"]["decide"])
    assert [_ev(f)["codes"] for f in _chased(s, 430)] == [["17110"]], [(f["signal"], f["title"]) for f in _items(s, 430)]
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA1_a_code_never_paid_is_listed_where_the_owner_has_no_table_to_decide_on(tmp_path, kind, monkeypatch):
    """Claim 433, at a practice with no report of EMA's on file: the owner's table of payers' policies is built from those
    reports, so there is nowhere to count the line or to decide it. The 17110 Blue Cross never pays is listed as any other
    line its remittance leaves out, as its denials are: never dropped where nobody could see it."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _never_pays_17110(s, None)
    _visit(s, lg, tmp_path, "837", 433)
    _answer(s, 433, [PAID])
    run(s, lg)
    assert s.conn.execute("SELECT COUNT(*) FROM meta WHERE key = 'ema:payer_policy'").fetchone()[0] == 0
    assert [_ev(f)["codes"] for f in _chased(s, 433)] == [["17110"]], [(f["signal"], f["title"]) for f in _items(s, 433)]
    lg.close()
    s.close()


@pytest.mark.parametrize("worked", [None, "in_progress"])
@pytest.mark.parametrize("way", ["ema", "both"])
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_an_item_on_the_list_follows_the_owners_later_decision(tmp_path, kind, way, worked, monkeypatch):
    """Claim 432: the owner pursues Blue Cross's 17110, so the one its remittance left out is listed on June 10. The owner
    then accepts the code as the payer's policy. An item nobody worked leaves by the count on the owner's table, and the
    self-check for items that vanish stays green. One a biller started stays on Work now: work is never taken away."""
    from remitwatch import selfcheck as sc
    s, lg = _world(tmp_path, kind, monkeypatch)
    key = _never_pays_17110(s, "pursue")
    _visit(s, lg, tmp_path, way, 432)
    _answer(s, 432, [PAID])
    run(s, lg)
    was = _chased(s, 432)
    assert [_ev(f)["codes"] for f in was] == [["17110"]], [(f["signal"], f["title"]) for f in _items(s, 432)]
    if worked:
        _decide(s, was[0]["finding_id"], worked, "Called the payer")
    _owner_decides(s, key, "accept")
    det = run(s, lg, today="2026-06-11")
    assert [(f["finding_id"], f["status"], f["work_state"]) for f in _chased(s, 432)] == (
        [(was[0]["finding_id"], worked, "work_now")] if worked else []), [(f["signal"], f["status"], f["title"]) for f in _items(s, 432)]
    checks = {c["id"]: c for c in sc.meta_get(s.conn, sc.K_LAST)["checks"]}
    assert checks["vanished"]["status"] == "ok", (checks["vanished"], det.retired.get(was[0]["finding_id"]))
    pat = json.loads(s.conn.execute("SELECT value FROM meta WHERE key = 'ema:payer_policy'").fetchone()[0])["patterns"][key]
    assert (pat["n"], pat.get("left_out_n")) == (25 if worked else 26, None), pat
    lg.close()
    s.close()


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_guard_the_owners_rule_for_a_code_from_every_payer(tmp_path, kind, way, monkeypatch):
    """Claim 431 billed a 99214, a 17110 and an 88305; the remittance names the 99214 alone, and the owner does not pursue
    88305 from any payer. The item is for the 17110, and says that the 88305 was left out of it by the owner's rule."""
    from remitwatch import actions
    s, lg = _world(tmp_path, kind, monkeypatch)
    _rates(s, {"17110": (130, 100)})
    s.conn.row_factory = None
    actions.apply(s.conn, {"kind": "hide_rule", "op": "add", "payer_group": "*", "signal": "*", "code": "88305", "modifier": "*",
                           "reason": "*", "actor": "Owner Test (owner's password)", "note": "Another office bills these.",
                           "at": "2026-05-19T15:00:00+00:00"})
    s.conn.commit()
    _visit(s, lg, tmp_path, way, 431, billed=VISIT + [("88305", 190)])
    _answer(s, 431, [PAID])
    run(s, lg)
    got = [f for f in _chased(s, 431) if f["work_state"] == "work_now"]
    assert [(_ev(f)["codes"], f["charge_cents"], f["shortfall_cents"]) for f in got] == [(["17110"], 13000, 10000)], (
        [(f["title"], f["work_state"], f["shortfall_cents"]) for f in _items(s, 431)])
    assert _ev(got[0])["not_pursued"]["codes"] == ["88305"], _ev(got[0]).get("not_pursued")
    lg.close()
    s.close()


# ---------------------------------------------------------------------------------------------- the wait and the days
@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_guard_an_answer_under_60_days_old_waits_and_is_named_on_the_waiting_view(tmp_path, kind, way, monkeypatch):
    """Claim 440: the remittance of April 20 pays the 99214 and leaves the 17110 out. On June 10 that answer is 51 days old,
    and a payer may still answer the rest (it may hold one line for its records): nothing is listed, and the waiting view
    names the claim, its $130 and June 19, the day it comes due. On June 20, with remittances and postings to June 19, it is
    listed."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _visit(s, lg, tmp_path, way, 440)
    _answer(s, 440, [PAID], on="2026-04-20")
    run(s, lg)
    assert _chased(s, 440) == [], [(f["title"], f["hint"]) for f in _chased(s, 440)]
    row = [r for r in _waiting(s) if r[0] == F.claim_id(440)]
    assert [(r[1], r[3], r[4]) for r in row] == [(BCBS, "2026-06-19", 13000)], _waiting(s)
    from remitwatch import insights
    s.conn.row_factory = None
    said = insights._waiting_837(s.conn)[0]["detail"]
    assert "left some of their lines out" in said, said
    if way != "837":
        load(s, lg, tmp_path, _posted(440, {"99214": 90}) + activity(D(2026, 6, 19), 480))
    _reach(s, "2026-06-19")
    run(s, lg, today="2026-06-20")
    assert [_ev(f)["codes"] for f in _chased(s, 440)] == [["17110"]], [(f["signal"], f["title"]) for f in _items(s, 440)]
    assert not [r for r in _waiting(s) if r[0] == F.claim_id(440)], _waiting(s)
    lg.close()
    s.close()


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_an_item_a_person_works_stays_when_the_payer_answers_another_line(tmp_path, kind, way, monkeypatch):
    """Claim 441: nothing answered it, so on April 25 the whole claim is listed and a biller started it. On May 1 Blue Cross
    pays the 99214 and leaves the 17110 out. The same item stays on Work now for the 17110, started, with the biller's note:
    it does not leave the list for 60 days and come back as new."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _visit(s, lg, tmp_path, way, 441, posted={}, reach="2026-04-24")
    run(s, lg, today="2026-04-25")
    was = _chased(s, 441)
    assert [_ev(f)["codes"] for f in was] == [["17110", "99214"]], [(f["signal"], f["title"]) for f in _items(s, 441)]
    _decide(s, was[0]["finding_id"], "in_progress", "Called; the payer is looking for it", at="2026-04-25T15:00:00+00:00")
    _answer(s, 441, [PAID], on="2026-05-01")
    if way != "837":
        load(s, lg, tmp_path, _posted(441, {"99214": 90}, on=D(2026, 5, 4)) + activity(D(2026, 5, 8), 485))
    _reach(s, "2026-05-08")
    run(s, lg, today="2026-05-10")
    now = _chased(s, 441)
    assert [(f["finding_id"], f["status"], _ev(f)["codes"], f["charge_cents"]) for f in now] == [
        (was[0]["finding_id"], "in_progress", ["17110"], 13000)], [(f["signal"], f["status"], f["title"]) for f in _items(s, 441)]
    lg.close()
    s.close()


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_the_last_day_is_the_never_answered_claims_own(tmp_path, kind, way, monkeypatch):
    """Claim 442: its item is dated as any claim sent on time that the payer never answered (the first-filing limit, and the
    payer's window to dispute a late one after it), from the visit and the day it first went out; the answer to the other
    line moves neither."""
    from remitwatch import ema_checks as ec
    s, lg = _world(tmp_path, kind, monkeypatch)
    _visit(s, lg, tmp_path, way, 442)
    _answer(s, 442, [PAID])
    run(s, lg)
    f = _chased(s, 442)[0]
    limit = ec._filing(BCBS, f["payer_kind"], SVC, None)[0]
    assert limit and _ev(f).get("file_by", limit) == limit and f["appeal_deadline"] > limit, (limit, f["appeal_deadline"], f["deadline_basis"])
    lg.close()
    s.close()


@pytest.mark.parametrize("answered", [False, True])
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_a_late_replacement_keeps_the_day_its_bill_first_went_out(tmp_path, kind, answered, monkeypatch):
    """Claim 443 went out on March 4, on time: Blue Cross's first-filing limit for the visit is May 31. The practice sent it
    again, corrected, as submission C002 on June 8, and Blue Cross's remittance of June 20 pays its 99214 and leaves the
    17110 out. In August the 17110 is on Work now, dated past that limit by the send of March 4, and the item says so: dated
    by the send of June 8 alone it had expired on May 31, on no list. `answered`: Blue Cross had answered the first send too
    (its 99214 denied for a missing record), so the item does not say that no payer answered it."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _visit(s, lg, tmp_path, "837", 443)
    if answered:
        _answer(s, 443, [(SVC, "99214", 180, 0, [("CO", "16", 180)])])
    send(s, tmp_path, [clm837(F.claim_id(443, 2), [("99214", "180.00", "20260302"), ("17110", "130.00", "20260302")], payer=BC, freq="7",
                              who=_who(443))], "20260608")
    _answer(s, 443, [PAID], on="2026-06-20", trace=473, sub=2)
    _reach(s, "2026-08-25")
    run(s, lg, today="2026-08-26")
    got = _chased(s, 443)
    assert [(f["patient_control_number"], _ev(f)["codes"], f["work_state"]) for f in got] == [(F.claim_id(443, 2), ["17110"], "work_now")], (
        [(f["patient_control_number"], f["title"], f["work_state"], f["state_basis"]) for f in _items(s, 443)])
    says = got[0]["deadline_basis"]
    assert f"First sent on time (2026-03-04, as claim {F.claim_id(443)}" in says and got[0]["appeal_deadline"] > "2026-08-26", (got[0]["appeal_deadline"], says)
    assert ("which no payer answered" in says) != answered, says
    lg.close()
    s.close()


@pytest.mark.parametrize("added", [False, True])
@pytest.mark.parametrize("way", ["837", "both"])
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_a_line_sent_again_past_the_filing_limit_keeps_the_day_it_first_went_out(tmp_path, kind, way, added, monkeypatch):
    """Claim 444: Blue Cross's remittance of March 28 leaves the 17110 out, and the practice does what the item says to do: it
    sends the whole visit again, on June 11. Blue Cross's first-filing limit for the visit was May 31, and the 17110 first
    went out on March 4, on time. In August, with no answer to the resend, it is on Work now, dated past that limit by the
    send of March 4. By the resend's day alone it had expired on May 31, on no list. `added`: the 17110 was not on the claim
    of March 4. It first went out on June 11, past the limit, so no earlier send keeps its filing: dated by the limit, as before."""
    every_limit_confirmed(monkeypatch)
    s, lg = _world(tmp_path, kind, monkeypatch)
    _visit(s, lg, tmp_path, way, 444, billed=VISIT[:1] if added else VISIT, in_ema=VISIT)
    _answer(s, 444, [PAID])
    send(s, tmp_path, [clm837(F.claim_id(444), [("99214", "180.00", "20260302"), ("17110", "130.00", "20260302")], payer=BC, freq="7",
                              who=_who(444))], "20260611")
    _reach(s, "2026-08-25")
    if way == "both":
        load(s, lg, tmp_path, _posted(444, {"99214": 90}) + activity(D(2026, 8, 24), 488))
    run(s, lg, today="2026-08-26")
    got = _chased(s, 444)
    assert [(_ev(f)["codes"], _ev(f)["sent"], f["work_state"]) for f in got] == [(["17110"], "2026-06-11", "expired" if added else "work_now")], (
        [(f["title"], f["work_state"], f["state_basis"]) for f in _items(s, 444)])
    says = got[0]["deadline_basis"]
    assert ("First sent on time (2026-03-04" in says and got[0]["appeal_deadline"] > "2026-08-26") != added, (got[0]["appeal_deadline"], says)
    assert "which no payer answered" not in says, says
    lg.close()
    s.close()


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_a_remittance_that_gives_no_payment_date_does_not_hold_the_line_for_ever(tmp_path, kind, way, monkeypatch):
    """Claim 445: Blue Cross's remittance gives no payment date. It pays the 99214 and leaves the 17110 out. Sixty days counted
    from a day nobody knows never end, so the claim's own due day decides: the 17110 is on Work now, and the item says that
    the remittance gives no date."""
    from remitwatch import story
    s, lg = _world(tmp_path, kind, monkeypatch)
    _visit(s, lg, tmp_path, way, 445)
    tk = _answer(s, 445, [PAID])
    for table in ("transactions", "claims", "lines"):
        s.conn.execute(f"UPDATE {table} SET payment_date = NULL WHERE transaction_key = ?", (tk,))
    s.conn.commit()
    run(s, lg)
    got = _chased(s, 445)
    assert [(_ev(f)["codes"], f["work_state"]) for f in got] == [(["17110"], "work_now")], ([(f["signal"], f["title"]) for f in _items(s, 445)], _waiting(s))
    s.conn.row_factory = None
    told = story.explain(s.conn, got[0]["finding_id"], today=TODAY)
    nxt = told["next_step"]
    said = [got[0]["title"], got[0]["hint"], told["verdict"]["sentence"], nxt["action"], *([nxt["instructions"]] if isinstance(nxt["instructions"], str) else nxt["instructions"])]
    assert not [x for x in said if "None" in x or "of  " in x or " on ," in x], said
    assert "a day it does not give" in got[0]["hint"], got[0]["hint"]
    lg.close()
    s.close()


# ------------------------------------------------------------------------------- a person's decision, one claim once
@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("status", ["dismissed", "lost"])
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_a_line_a_person_decided_never_comes_back_as_new_work(tmp_path, kind, status, way, monkeypatch):
    """Claim 450: a biller lets the 17110's item go, or marks it lost. The next run changes neither: the decision stands, on
    the one item, and the line is on Work now nowhere."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _visit(s, lg, tmp_path, way, 450)
    _answer(s, 450, [PAID])
    run(s, lg)
    f = _chased(s, 450)[0]
    _decide(s, f["finding_id"], status)
    run(s, lg, today="2026-06-11")
    got = _items(s, 450)
    assert [(x["finding_id"], x["status"]) for x in got if x["signal"] == "NO_ANSWER"] == [(f["finding_id"], status)], (
        [(x["signal"], x["status"], x["title"]) for x in got])
    assert [x for x in got if x["work_state"] == "work_now"] == [], [(x["signal"], x["title"]) for x in got if x["work_state"] == "work_now"]
    lg.close()
    s.close()


@pytest.mark.parametrize("way", ["ema", "both"])
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_a_persons_decision_on_the_lines_denial_item_carries_it(tmp_path, kind, way, monkeypatch):
    """Claim 451: Blue Cross's paper check paid the 99214 and left the 17110 unpaid, so the check for a line left unpaid
    listed it (the denial only EMA saw), and a biller let it go. Then the remittance itself reaches the site and, as EMA said,
    does not name the 17110. The line is not new work: it waits under the biller's own decision (NEW-1)."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    lk = _visit(s, lg, tmp_path, way, 451)
    run(s, lg)
    first = {f["signal"]: f for f in _items(s, 451)}
    assert "EMA_DENIED" in first, {k: f["title"] for k, f in first.items()}
    _decide(s, first["EMA_DENIED"]["finding_id"], "dismissed", "The payer will not pay this line")
    _answer(s, 451, [PAID])
    run(s, lg, today="2026-06-11")
    open_ = [f for f in _items(s, 451) if f["work_state"] == "work_now"]
    assert open_ == [], [(f["signal"], f["status"], f["title"], f["state_basis"]) for f in open_]
    d = s.conn.execute("SELECT status, stale FROM findings WHERE finding_id = ?", (first["EMA_DENIED"]["finding_id"],)).fetchone()
    assert d[0] == "dismissed", (d, lk)
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA1_a_line_the_practice_billed_again_is_chased_on_the_newer_bill_alone(tmp_path, kind, monkeypatch):
    """Claims 452 and 453: the practice billed the 17110 again, alone, on a new bill (May 4), because the first remittance had
    left it out. While the new bill has no answer it is the one chased (from its own send), and once Blue Cross pays it
    nothing is left to chase. The older claim is no second item either time."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _visit(s, lg, tmp_path, "837", 452, reach="2026-06-20")
    _answer(s, 452, [PAID])
    send(s, tmp_path, [clm837(F.claim_id(453), [("17110", "130.00", "20260302")], payer=BC, who=_who(452),
                              member=member_of(F.claim_id(452)))], "20260504")
    run(s, lg, today="2026-06-22")
    assert ([_ev(f)["codes"] for f in _chased(s, 453)], _chased(s, 452)) == ([["17110"]], []), (
        [(f["patient_control_number"], f["title"]) for n in (452, 453) for f in _items(s, n)])
    last, first = _who(452)
    remit(s, trace=F.check_no(453), paid_on="2026-06-22", payer=BC[0],
          claims=[{"pcn": F.claim_id(453), "last": last, "first": first, "member": member_of(F.claim_id(452)), "status": "1",
                   "lines": [(SVC, "17110", 130, 100, [("CO", "45", 30)], {"allowed_cents": 10000})]}])
    run(s, lg, today="2026-06-23")
    left = [f for n in (452, 453) for f in _items(s, n) if f["work_state"] == "work_now"]
    assert left == [], [(f["patient_control_number"], f["signal"], f["title"]) for f in left]
    lg.close()
    s.close()


@pytest.mark.parametrize("worked", [None, "in_progress"])
@pytest.mark.parametrize("way", ["837", "both"])
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_an_item_moves_to_the_bill_the_practice_made_again(tmp_path, kind, way, worked, monkeypatch):
    """Claims 456 and 457: the 17110 of claim 456 is listed on June 10, and on June 11 the practice bills it again, alone, on
    claim 457. That claim is the one that can be paid now, and it waits for its answer: an item nobody worked leaves the list
    with its reason on record, and one a biller started stays, so the work is not lost. In July claim 457 is due with no
    answer: one item, on claim 457, with the biller's work, dated by the visit's first send (March 4, on time), and it says
    what claim 456's remittance left out."""
    from remitwatch import selfcheck as sc
    s, lg = _world(tmp_path, kind, monkeypatch)
    _rates(s, {"17110": (130, 100)})
    _visit(s, lg, tmp_path, way, 456)
    _answer(s, 456, [PAID])
    run(s, lg)
    was = _chased(s, 456)[0]
    if worked:
        _decide(s, was["finding_id"], worked, "Sent it again")
    send(s, tmp_path, [clm837(F.claim_id(457), [("17110", "130.00", "20260302")], payer=BC, who=_who(456),
                              member=member_of(F.claim_id(456)))], "20260611")
    det = run(s, lg, today="2026-06-12")
    now = [(f["finding_id"], f["status"]) for n in (456, 457) for f in _chased(s, n)]
    assert now == ([(was["finding_id"], worked)] if worked else []), [(f["patient_control_number"], f["title"]) for n in (456, 457) for f in _items(s, n)]
    checks = {c["id"]: c for c in sc.meta_get(s.conn, sc.K_LAST)["checks"]}
    assert checks["vanished"]["status"] == "ok", (checks["vanished"], det.retired)
    assert [w[0] for w in _waiting(s) if w[0] == F.claim_id(457)] == [F.claim_id(457)], _waiting(s)
    if not worked:
        log = s.conn.execute("SELECT rule, change FROM item_decisions WHERE finding_id = ? ORDER BY id DESC LIMIT 1", (was["finding_id"],)).fetchone()
        assert log and "837_left_out_under_newer_bill" in " ".join(str(x) for x in log), log
    if way == "both":           # (EMA's Production report is weekly: the July run reads a July one)
        load(s, lg, tmp_path, _posted(456, {"99214": 90}) + activity(D(2026, 7, 18), 486))
    _answer(s, 995, [("2026-06-20", "99212", 100, 70, [("CO", "45", 30)])], on="2026-07-20")
    run(s, lg, today="2026-07-21")
    got = [f for n in (456, 457) for f in _chased(s, n)]
    assert [(f["finding_id"], f["status"], _ev(f)["codes"], f["work_state"], f["shortfall_cents"]) for f in got] == [
        (_fid(OPEN_837_ID, F.claim_id(457)), worked or "open", ["17110"], "work_now", 10000)], [
        (f["patient_control_number"], f["status"], f["work_state"], f["title"]) for f in got]
    assert f"claim {F.claim_id(456)}, whose remittance of {ANS} answers 99214 and leaves 17110 out" in got[0]["hint"], got[0]["hint"]
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA1_a_claim_sent_again_after_the_answer_is_one_item_by_its_newer_send(tmp_path, kind, monkeypatch):
    """Claim 454: the remittance of March 28 left the 17110 out, and the practice sent the claim again on April 15. The resend
    is what is chased (the 837 pass's own rule: the services no remittance answered), once. Blue Cross then answers the
    resend on May 1 on the 99214 alone, a duplicate: the 17110 is left out again, and it is still one item."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _visit(s, lg, tmp_path, "both", 454)
    _answer(s, 454, [PAID])
    send(s, tmp_path, [clm837(F.claim_id(454), [("99214", "180.00", "20260302"), ("17110", "130.00", "20260302")], payer=BC, freq="7",
                              who=_who(454))], "20260415")
    run(s, lg)
    got = _chased(s, 454)
    assert [_ev(f)["codes"] for f in got] == [["17110"]], [(f["signal"], f["title"]) for f in _items(s, 454)]
    _answer(s, 454, [(SVC, "99214", 180, 0, [("CO", "18", 180)])], on="2026-05-01", trace=484)
    _reach(s, "2026-07-10")
    run(s, lg, today="2026-07-11")
    now = _chased(s, 454)
    assert [(f["finding_id"], _ev(f)["codes"]) for f in now] == [(got[0]["finding_id"], ["17110"])], (
        [(f["signal"], f["title"]) for f in _items(s, 454)])
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA1_a_line_ema_does_not_hold_is_listed_from_the_837(tmp_path, kind, monkeypatch):
    """Claim 455: the 837 billed the 99214 and the 17110; EMA's claim holds the 99214 alone (its charge for the 17110 was
    taken off after the claim went out). The payer was billed for the 17110 and never answered it: one item."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _visit(s, lg, tmp_path, "both", 455, in_ema=[("99214", 180)])
    _answer(s, 455, [PAID])
    run(s, lg)
    assert [_ev(f)["codes"] for f in _chased(s, 455)] == [["17110"]], [(f["signal"], f["title"]) for f in _items(s, 455)]
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA1_a_claim_ema_names_by_a_later_submission_is_one_item(tmp_path, kind, monkeypatch):
    """Claim 458: the 837 on hand sent it as submission C001; EMA's A/R names its claim by submission C002. The bill is one,
    and so is the 17110 its remittance left out: one item, the 837's, never one more from Production's check."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _visit(s, lg, tmp_path, "both", 458, ema_sub=2)
    _answer(s, 458, [PAID])
    run(s, lg)
    assert [(f["finding_id"], _ev(f)["codes"]) for f in _chased(s, 458)] == [(_fid(OPEN_837_ID, F.claim_id(458)), ["17110"])], (
        [(f["patient_control_number"], f["title"]) for f in _items(s, 458)])
    lg.close()
    s.close()


@pytest.mark.parametrize("again", [False, True])
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_a_charge_added_in_ema_after_the_claim_went_out_is_listed(tmp_path, kind, again, monkeypatch):
    """Claim 459: the 837 billed the 99214 alone and Blue Cross paid it; EMA's claim holds a 17110 too, added since, open and
    with nothing posted on it. The payer was never asked for it: one item, whether or not the claim was sent again as it was
    (April 15) after its answer."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _visit(s, lg, tmp_path, "both", 459, billed=[("99214", 180)], in_ema=VISIT)
    _answer(s, 459, [PAID])
    if again:
        send(s, tmp_path, [clm837(F.claim_id(459), [("99214", "180.00", "20260302")], payer=BC, who=_who(459))], "20260415")
    run(s, lg)
    assert [(_ev(f)["codes"], f["work_state"]) for f in _chased(s, 459)] == [(["17110"], "work_now")], (
        [(f["signal"], f["title"]) for f in _items(s, 459)])
    lg.close()
    s.close()


# ----------------------------------------------------------------------------------- who answered, and EMA's status
@pytest.mark.parametrize("way", WAYS[:2])
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_a_second_payers_answer_alone_is_never_the_answer_in_part(tmp_path, kind, way, monkeypatch):
    """Claim 460: only a second payer's remittance is on file (claim status 2). It says nothing of what the first payer left
    out: the claim is chased as before (the 837 pass lists the whole claim, its primary's remittance missing; Production's
    check reads no first payer's answer in it), never as a claim answered in part."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _visit(s, lg, tmp_path, way, 460)
    _answer(s, 460, [(SVC, "99214", 180, 20, [("OA", "23", 160)])], status="2", payer="TESTCARE HEALTH")
    run(s, lg)
    assert not any("answered_in_part" in _ev(f) and _ev(f)["answered_in_part"].get("source") == "835" for f in _chased(s, 460)), (
        [(f["title"], f["hint"]) for f in _chased(s, 460)])
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA1_another_companys_answer_is_counted_as_one_the_run_cannot_tell(tmp_path, kind, monkeypatch):
    """Claim 461: EMA bills Testcare Health, and the remittance on file for the bill is Blue Cross's. Whose answer the
    17110 waits for cannot be told: nothing is listed, and the run counts the line with its dollars."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _visit(s, lg, tmp_path, "ema", 461, payer=TC)
    _answer(s, 461, [PAID])
    det = run(s, lg)
    assert _chased(s, 461) == [], [(f["title"], f["hint"]) for f in _chased(s, 461)]
    assert (det.ema_counts.get("left_out_other_payer"), det.ema_counts.get("left_out_other_payer_cents")) == (1, 13000), (
        {k: v for k, v in det.ema_counts.items() if "left_out" in k})
    lg.close()
    s.close()


def _to_the_second_payer(s, tmp_path, n: int, *, answered: bool) -> None:
    """Claim n went on to Testcare Health, its second payer, on April 2, as submission C002 (SBR01 S). `answered`: Testcare
    paid $20 on the 99214 on April 20 and names no 17110. Testcare's remittances reach June 5 either way."""
    send(s, tmp_path, [clm837(F.claim_id(n, 2), [("99214", "180.00", "20260302"), ("17110", "130.00", "20260302")],
                              payer=("TESTCARE HEALTH", "TCH01"), who=_who(n), member=f"MEM2ND{n}").replace("SBR*P*", "SBR*S*")], "20260402")
    if answered:
        _answer(s, n, [(SVC, "99214", 180, 20, [("OA", "23", 160)])], on="2026-04-20", trace=n + 30, status="2", sub=2, payer="TESTCARE HEALTH")
    remit(s, trace=F.check_no(991), paid_on="2026-06-05", payer="TESTCARE HEALTH",
          claims=[{"pcn": F.claim_id(991), "last": "REACHES", "first": "SAM", "member": "MEMBER000991", "status": "1",
                   "lines": [("2026-05-20", "99212", 100, 70, [("CO", "45", 30)])]}])


@pytest.mark.parametrize("answered", [True, False])
@pytest.mark.parametrize("way", ["837", "both"])
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_a_claim_that_also_went_to_its_second_payer_is_asked_of_the_first(tmp_path, kind, way, answered, monkeypatch):
    """Claim 463: Blue Cross's remittance leaves the 17110 out, and the claim then went to the second payer too, which answered
    the 99214 (or nothing yet). The 17110 waits for its first payer's answer, so Blue Cross is the one asked for it, once:
    never a second item that asks the second payer for the same $130."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _rates(s, {"17110": (130, 100)})
    _visit(s, lg, tmp_path, way, 463)
    _answer(s, 463, [PAID])
    _to_the_second_payer(s, tmp_path, 463, answered=answered)
    run(s, lg)
    got = [f for f in _items(s, 463) if f["signal"] == "NO_ANSWER" and "17110" in _ev(f)["codes"]]
    assert [(f["finding_id"], f["payer_group"], _ev(f)["codes"], f["shortfall_cents"], f["work_state"]) for f in got] == [
        (_fid(OPEN_837_ID, F.claim_id(463)), BCBS, ["17110"], 10000, "work_now")], [(f["patient_control_number"], f["title"]) for f in got]
    lg.close()
    s.close()


@pytest.mark.parametrize("way", ["837", "both"])
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_a_claim_sent_again_to_its_first_payer_and_then_to_its_second_is_asked_of_the_first(tmp_path, kind, way, monkeypatch):
    """Claim 465: Blue Cross's remittance of March 28 leaves the 17110 out, the practice sends Blue Cross the claim again on
    April 1, and the next day sends it on to the second payer. Blue Cross owes the answer: it is asked, once, by the send of
    April 1; the second payer is not asked for the 17110's whole charge."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _visit(s, lg, tmp_path, way, 465)
    _answer(s, 465, [PAID])
    send(s, tmp_path, [clm837(F.claim_id(465), [("99214", "180.00", "20260302"), ("17110", "130.00", "20260302")], payer=BC, freq="7",
                              who=_who(465))], "20260401")
    _to_the_second_payer(s, tmp_path, 465, answered=True)
    run(s, lg)
    got = [f for f in _items(s, 465) if f["signal"] == "NO_ANSWER" and "17110" in _ev(f)["codes"]]
    assert [(f["finding_id"], f["payer_group"], _ev(f)["codes"], f["work_state"], _ev(f)["sent"]) for f in got] == [
        (_fid(OPEN_837_ID, F.claim_id(465)), BCBS, ["17110"], "work_now", "2026-04-01")], [(f["patient_control_number"], f["title"]) for f in got]
    lg.close()
    s.close()


@pytest.mark.parametrize("worked", [None, "in_progress", "dismissed"])
@pytest.mark.parametrize("way", ["837", "both"])
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_the_second_payers_item_a_person_works_keeps_the_line(tmp_path, kind, way, worked, monkeypatch):
    """Claim 464, listed before this rule as the second payer's (its claim went out after the first payer's answer, with a line
    no remittance answered). An item nobody worked gives way to the first payer's, folded into it. One a biller started, or
    let go, keeps the 17110: nothing new is listed beside it, by either pass."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _visit(s, lg, tmp_path, way, 464)
    _answer(s, 464, [PAID])
    _to_the_second_payer(s, tmp_path, 464, answered=False)
    with monkeypatch.context() as before:           # the release before the rule: only the resend's own check
        before.setattr(Detector, "_837_lines_left_out", lambda self: {})
        before.setattr(Detector, "_run_837_left_out", lambda self: None)
        before.setattr(Detector, "_left_out", lambda self, claims: {})
        run(s, lg)
    first, second = (_fid(OPEN_837_ID, F.claim_id(464, sub)) for sub in (1, 2))
    assert [(f["finding_id"], _ev(f)["codes"]) for f in _chased(s, 464)] == [(second, ["17110"])], [(f["signal"], f["title"]) for f in _items(s, 464)]
    if worked:
        _decide(s, second, worked, "Called Testcare")
    det = run(s, lg, today="2026-06-11")
    got = _chased(s, 464)
    assert [(f["finding_id"], f["status"], _ev(f)["codes"]) for f in got] == [
        (second, worked, ["17110"]) if worked else (first, "open", ["17110"])], [(f["patient_control_number"], f["status"], f["title"]) for f in got]
    from remitwatch import selfcheck as sc
    checks = {c["id"]: c for c in sc.meta_get(s.conn, sc.K_LAST)["checks"]}
    assert checks["vanished"]["status"] == "ok", (checks["vanished"], det.retired)
    lg.close()
    s.close()


@pytest.mark.parametrize("way", ["837", "both"])
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_guard_a_bill_answered_before_the_files_on_hand_show_it_sent(tmp_path, kind, way, monkeypatch):
    """Claim 466: the first claim file on hand that holds it went out on April 1, after Blue Cross's answer of March 28: an
    earlier send, and other answers to it, may be older than the files on hand. Nothing in the files can tell that the 17110
    was never answered, so the 837s list nothing and the run counts the line with its dollars. Where EMA's own report shows
    the 17110 open with nothing posted on it, that says it: one item, and nothing is counted as untold."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _visit(s, lg, tmp_path, way, 466, sent="20260401")
    _answer(s, 466, [PAID])
    _answer(s, 466, [(SVC, "99214", 180, 0, [("CO", "18", 180)])], on="2026-04-08", trace=496)
    det = run(s, lg)
    got = [_ev(f)["codes"] for f in _chased(s, 466)]
    n = (det.ema_counts.get("left_out_before_files") or 0, det.ema_counts.get("left_out_before_files_cents") or 0)
    assert (got, n) == (([], (1, 13000)) if way == "837" else ([["17110"]], (0, 0))), (got, {k: v for k, v in det.ema_counts.items() if "left_out" in k})
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA1_guard_a_payer_whose_remittances_stop_has_the_line_counted_not_listed(tmp_path, kind, monkeypatch):
    """Claim 469: Blue Cross answered the 99214 on March 28, and its remittances on file stop on May 10, before May 27, the day
    the 17110 comes due (60 days after that answer). Its answer may be on a remittance that never reached the site: nothing
    is listed, and the Data tab names the payer, the claim and its $130 among what the site cannot check."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _visit(s, lg, tmp_path, "837", 469, reach="2026-05-10")
    _answer(s, 469, [PAID])
    remit(s, trace=F.check_no(991), paid_on="2026-06-05", payer="TESTCARE HEALTH",
          claims=[{"pcn": F.claim_id(991), "last": "REACHES", "first": "SAM", "member": "MEMBER000991", "status": "1",
                   "lines": [("2026-05-20", "99212", 100, 70, [("CO", "45", 30)])]}])
    det = run(s, lg)
    assert _chased(s, 469) == [], [(f["title"], f["hint"]) for f in _chased(s, 469)]
    assert det.payers_behind == [{"payer": BCBS, "since": "2026-05-10", "claims": 1, "billed_cents": 13000}], det.payers_behind
    unseen = json.loads(s.conn.execute("SELECT value FROM meta WHERE key = ?", (UNSEEN_KEY,)).fetchone()[0])
    assert [(r[0], r[2], r[4], r[8]) for r in unseen["claims"]] == [(F.claim_id(469), "payer_remittances_stop", 13000, ["17110"])], unseen
    lg.close()
    s.close()


@pytest.mark.parametrize("way", ["ema", "both"])
@pytest.mark.parametrize("status", ["Rejected", "Batched for Sending", "Resolved/Paid", "Denied", "Ready for Posting"])
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_emas_word_for_an_answered_claim_never_takes_the_line_off_the_list(tmp_path, kind, status, way, monkeypatch):
    """Claim 462: EMA calls the claim Rejected, Batched for Sending, Resolved/Paid, Denied or Ready for Posting, and the
    payer's remittance answered its 99214. A status alone answers nothing: the 17110 is on Work now, once. The payer had the
    claim, so it is never said to be rejected before it reached the payer, or never sent (those checks date a claim by the
    first-filing limit it had met, and called the 17110 expired). A remittance that waits in EMA may be the very one on
    file: the item does not wait for it. What EMA calls the claim is the first thing the item says to read."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _visit(s, lg, tmp_path, way, 462, status=status)
    _answer(s, 462, [PAID])
    run(s, lg)
    got = [f for f in _items(s, 462) if f["work_state"] == "work_now"]
    assert [(f["signal"], _ev(f)["codes"]) for f in got] == [("NO_ANSWER", ["17110"])], (
        [(f["signal"], f["work_state"], f["title"]) for f in _items(s, 462)])
    assert len(_items(s, 462)) == 1, [(f["signal"], f["work_state"], f["title"]) for f in _items(s, 462)]
    assert not _ev(got[0]).get("never_reached"), _ev(got[0])
    said = {"Rejected": "EMA calls the claim Rejected", "Batched for Sending": "EMA shows the claim as Batched for Sending",
            "Denied": "EMA calls the claim Denied",
            "Ready for Posting": "EMA holds a remittance for the claim Ready for Posting"}.get(status)
    if said:
        from remitwatch import story
        s.conn.row_factory = None
        nxt = story.explain(s.conn, got[0]["finding_id"], today=TODAY)["next_step"]
        first = nxt["instructions"] if isinstance(nxt["instructions"], str) else " ".join(nxt["instructions"])
        assert said in got[0]["hint"] and said in first, (got[0]["hint"], first)
    lg.close()
    s.close()


# --------------------------------------------------------------------------------- the item leaves with its reason
@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_the_item_leaves_when_a_later_remittance_answers_its_line(tmp_path, kind, way, monkeypatch):
    """Claim 470: listed on June 10. On June 12 Blue Cross pays the 17110. The item leaves the list with its reason on record
    (the decision log's), and the self-check that looks for items that vanish without a reason stays green."""
    from remitwatch import selfcheck as sc
    s, lg = _world(tmp_path, kind, monkeypatch)
    _rates(s, {"17110": (130, 100)})
    _visit(s, lg, tmp_path, way, 470)
    _answer(s, 470, [PAID])
    run(s, lg)
    fid = _chased(s, 470)[0]["finding_id"]
    _answer(s, 470, [(SVC, "17110", 130, 100, [("CO", "45", 30)], {"allowed_cents": 10000})], on="2026-06-12", trace=500)
    run(s, lg, today="2026-06-13")
    left = [f for f in _items(s, 470) if f["work_state"] == "work_now"]
    assert left == [], [(f["signal"], f["title"], f["state_basis"]) for f in left]
    checks = {c["id"]: c for c in sc.meta_get(s.conn, sc.K_LAST)["checks"]}
    assert checks["vanished"]["status"] == "ok", checks["vanished"]
    log = s.conn.execute("SELECT kind, rule, change FROM item_decisions WHERE finding_id = ? ORDER BY id DESC LIMIT 1", (fid,)).fetchone()
    assert log and log[1], ("no entry in the decision log says why the item left", log)
    lg.close()
    s.close()


@pytest.mark.parametrize("answer", ["denied", "paid_and_the_other_taken_back"])
@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_the_denial_that_answers_the_line_takes_over_the_work_on_it(tmp_path, kind, way, answer, monkeypatch):
    """Claim 477: a biller called Blue Cross about the 17110 its remittance left out and wrote a note. On June 12 Blue Cross
    denies it (CO-50): the answer the biller was after. The denial is the one item to work, started, with the note, as the
    answer to a claim nobody had answered is. Before, it came as new work with no word of the call. The other way, Blue Cross
    pays the 17110 and takes the 99214's payment back, denying it: that is another matter, and takes no note of this one."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _rates(s, {"17110": (130, 100), "99214": (180, 90)})
    _visit(s, lg, tmp_path, way, 477)
    _answer(s, 477, [PAID])
    run(s, lg)
    _decide(s, _chased(s, 477)[0]["finding_id"], "in_progress", "Called the payer; it is looking into it")
    if answer == "denied":
        _answer(s, 477, [(SVC, "17110", 130, 0, [("CO", "50", 130)])], on="2026-06-12", trace=507)
    else:
        _answer(s, 477, [(SVC, "99214", -180, -90, [("CO", "45", -90)])], on="2026-06-12", trace=507, status="22")
        _answer(s, 477, [(SVC, "99214", 180, 0, [("CO", "50", 180)]), (SVC, "17110", 130, 100, [("CO", "45", 30)], {"allowed_cents": 10000})],
                on="2026-06-12", trace=508)
    run(s, lg, today="2026-06-13")
    code = "17110" if answer == "denied" else "99214"
    got = [f for f in _items(s, 477) if f["work_state"] == "work_now" and f["signal"] != "NO_ANSWER"]
    assert [(f["procedure_code"], f["status"], "Called the payer" in (f["notes"] or "")) for f in got] == [
        (code, "in_progress", True) if answer == "denied" else (code, "open", False)], [(f["signal"], f["status"], f["title"], f["notes"]) for f in _items(s, 477)]
    assert _chased(s, 477) == [], [(f["status"], f["title"]) for f in _chased(s, 477)]
    lg.close()
    s.close()


@pytest.mark.parametrize("why", ["another_bill", "posted_in_ema", "weekly_exports"])
@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_the_item_leaves_when_its_line_is_answered_away_from_the_claims_own_remittances(tmp_path, kind, way, why, monkeypatch):
    """Claim 473: listed on June 10. On June 12 Blue Cross pays the 17110 on another bill of the visit (claim 503), or EMA's
    report of June 12 shows the 17110 paid by a paper check, or EMA's weekly exports show the payer's payment of it. The item
    leaves with its reason on record, and the self-check that looks for items that vanish without one stays green (it would
    put the whole run in safe mode)."""
    from remitwatch import selfcheck as sc
    if (way, why) == ("837", "posted_in_ema"):
        return                                      # (no report of EMA's on hand)
    s, lg = _world(tmp_path, kind, monkeypatch)
    _rates(s, {"17110": (130, 100)})
    _visit(s, lg, tmp_path, way, 473)
    _answer(s, 473, [PAID])
    run(s, lg)
    fid = _chased(s, 473)[0]["finding_id"]
    if why == "another_bill":
        _on_another_bill(s, 473, 503, [(SVC, "17110", 130, 100, [("CO", "45", 30)], {"allowed_cents": 10000})], "2026-06-12")
    elif why == "weekly_exports":
        _in_the_exports(s, 473, dict(ALLOWED, transaction_date="2026-06-12"))
    else:
        load(s, lg, tmp_path, _posted(473, {"99214": 90}) + _posted(473, {"17110": 100}, on=D(2026, 6, 11))[len(VISIT):] + activity(D(2026, 6, 12), 487))
    det = run(s, lg, today="2026-06-13")
    left = [f for f in _items(s, 473) if f["work_state"] == "work_now"]
    assert left == [], [(f["signal"], f["title"], f["state_basis"]) for f in left]
    checks = {c["id"]: c for c in sc.meta_get(s.conn, sc.K_LAST)["checks"]}
    assert checks["vanished"]["status"] == "ok", (checks["vanished"], det.retired.get(fid))
    log = s.conn.execute("SELECT kind, rule FROM item_decisions WHERE finding_id = ? ORDER BY id DESC LIMIT 1", (fid,)).fetchone()
    by = {"another_bill": "left_out_answered_elsewhere", "weekly_exports": "left_out_in_exports"}.get(why, "")
    assert log and log[0] == "gone" and by in log[1], log
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA1_an_item_whose_payer_can_no_longer_be_told_leaves_by_the_count_that_holds_it(tmp_path, kind, monkeypatch):
    """Claim 474 went to an administrator (payer id ADM01) whose claims Testcare Health answers, three of three so far: the
    17110 its remittance left out is listed. On June 12 Blue Cross answers thirteen others sent under that id, so whose
    answer the 17110 waits for can no longer be told. Its item leaves the list by the count that holds the line and its
    dollars, and the self-check for items that vanish stays green."""
    from remitwatch import selfcheck as sc
    s, lg = _world(tmp_path, kind, monkeypatch)
    adm, tc = ("ADMIN CO", "ADM01"), "TESTCARE HEALTH"

    def sent(ns, day):
        send(s, tmp_path, [clm837(F.claim_id(n), [(c, f"{a:.2f}", "20260302") for c, a in (VISIT if n == 474 else VISIT[:1])], payer=adm,
                                  who=_who(n)) for n in ns], day)
    sent([474, 475, 476], SENT)
    for n in (474, 475, 476):
        _answer(s, n, [PAID], payer=tc)
    remit(s, trace=F.check_no(991), paid_on="2026-06-05", payer=tc,
          claims=[{"pcn": F.claim_id(991), "last": "REACHES", "first": "SAM", "member": "MEMBER000991", "status": "1",
                   "lines": [("2026-05-20", "99212", 100, 70, [("CO", "45", 30)])]}])
    run(s, lg)
    was = _chased(s, 474)
    assert [_ev(f)["codes"] for f in was] == [["17110"]], [(f["signal"], f["title"]) for f in _items(s, 474)]
    sent(range(601, 614), "20260511")
    for n in range(601, 614):
        _answer(s, n, [PAID], on="2026-06-12")
    det = run(s, lg, today="2026-06-13")
    assert _chased(s, 474) == [], [(f["title"], f["hint"]) for f in _chased(s, 474)]
    assert (det.ema_counts.get("left_out_other_payer"), det.ema_counts.get("left_out_other_payer_cents")) == (1, 13000), (
        {k: v for k, v in det.ema_counts.items() if "left_out" in k})
    checks = {c["id"]: c for c in sc.meta_get(s.conn, sc.K_LAST)["checks"]}
    assert checks["vanished"]["status"] == "ok", (checks["vanished"], det.retired.get(was[0]["finding_id"]))
    lg.close()
    s.close()


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("kind", KINDS)
def test_NA1_the_weekly_audit_finds_the_line_held_by_its_item(tmp_path, kind, way, monkeypatch):
    """Claim 471: the weekly self-audit reads the 17110 as money still recoverable that nobody answered. It is held by the
    never-answered item now, so it is no coverage gap."""
    from remitwatch import selfcheck as sc
    s, lg = _world(tmp_path, kind, monkeypatch)
    _rates(s, {"17110": (130, 100)})
    _visit(s, lg, tmp_path, way, 471)
    _answer(s, 471, [PAID])
    run(s, lg)
    s.conn.row_factory = None
    f = _chased(s, 471)[0]
    facts = sc._Facts(s.conn, TODAY)
    gaps = [g for g in sc._cov_unanswered(facts, sc._item_index(s.conn)) if g["key"].startswith(F.bill_id(471))]
    assert not [g for g in gaps if not g.get("held")], gaps
    assert f["work_state"] == "work_now"
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA1_one_claim_listed_by_production_becomes_the_837_passes_item_with_its_work(tmp_path, kind, monkeypatch):
    """Claim 472: Production's check listed the 17110 before the claim's 837 was read, and a biller started it. With the 837
    on file the 837 pass holds the claim: one item, started, with the biller's work."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _visit(s, lg, tmp_path, "ema", 472)
    _answer(s, 472, [PAID])
    run(s, lg)
    f = _chased(s, 472)[0]
    assert f["finding_id"] == _fid("EMA_OPEN_CLAIM", F.claim_id(472)), f["title"]
    _decide(s, f["finding_id"], "in_progress", "Called the payer")
    send(s, tmp_path, [clm837(F.claim_id(472), [("99214", "180.00", "20260302"), ("17110", "130.00", "20260302")], payer=BC,
                              who=_who(472))], SENT)
    _reach(s, "2026-06-05")
    run(s, lg, today="2026-06-11")
    got = _chased(s, 472)
    assert [(x["finding_id"], x["status"], _ev(x)["codes"]) for x in got] == [
        (_fid(OPEN_837_ID, F.claim_id(472)), "in_progress", ["17110"])], [(x["signal"], x["status"], x["title"]) for x in got]
    lg.close()
    s.close()
