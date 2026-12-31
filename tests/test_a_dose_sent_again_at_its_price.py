"""A dose billed at a token charge whose claim went out again at the drug's price: what becomes of it until it is settled.

The review of 25 Dec 2026 found that the owner's question let go of a dose on the day its new claim went out. A payer that then refused the
claim, or never answered it, left $11,999.20 on no list: the refusal was closed by the 80 cents of the first claim. Now a dose that was sent
again waits, comes back when the answer is late, and a refusal is worth what a dose is paid.

Every payer's answer, claim number, drug code and amount here is invented."""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import os
import re
import shutil
import subprocess

import pytest

from remitwatch import appeals, ema_reports as er, insights, states, story, token_drug
from tests import ema_fixtures as F
from tests.test_837_sends import _remits, clm837, send
from tests.test_a_drug_at_a_token_charge_and_at_its_price import (  # noqa: F401
    DRUG, HUM, KINDS, KYM, MEDICARE, PRICE, SECOND, TOKEN, _no_step_fails_quietly, _store, answer, by_signal, clock, clp, ev, hosts,
    line, pcn, prices, questions, run, usd)
from tests.test_rv_corrected_claim_refused import _line
from tests.test_states import _env, ledger, load  # noqa: F401  (fixtures, as the suite imports them)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORTH = 1_199_920                       # what a dose is paid, less the 80 cents its first claim brought
HUMANA = "Humana Medicare Advantage"
D = dt.date


def again(s, tmp_path, n: int, dos: str, on: str = "20261010", who: dict = KYM, cents: int = PRICE) -> None:
    """The dose's claim goes out once more, at the drug's price."""
    send(s, tmp_path, [clm837(pcn(n, "C024"), [(DRUG, usd(cents), dos.replace("-", ""))], payer=(who["payer"], who["payer_id"]), freq="7")], on)


def refused(reason: str, remark: str = "", *, status: str = "1", claim_level: bool = False) -> str:
    """The payer's answer to the claim at the price of the dose of Aug 10, 2026: nothing."""
    if claim_level:                 # (such an answer names no service at all)
        return clp(pcn(5, "C024"), "W0000500", "", status=status, cfi="16", dos="20260810", charge="15000.00", paid="0.00").replace(
            "NM1*QC", f"CAS*CO*{reason}*15000.00~NM1*QC", 1)
    return clp(pcn(5, "C024"), "W0000500", _line("15000.00", "0.00", "CO", reason, "15000.00", remark), status=status, cfi="16", dos="20260810",
               charge="15000.00", paid="0.00")


def corrected(tmp_path, kind: str, *refusal: str, who: dict = HUM, cfi: str = "16"):
    """A dose paid 80 cents on Aug 28, 2026, sent again at its price on Oct 10 and answered on Nov 10."""
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    answer(s, tmp_path, 5, TOKEN, 80, "2026-08-28", dos="2026-08-10", who=who, cfi=cfi)
    again(s, tmp_path, 5, "2026-08-10", who=who)
    if refusal:
        _remits(s, tmp_path, list(refusal), "20261110", **who)
    return s


def on_the_lists(rows: dict) -> list[tuple]:
    """(signal, state, dollars) of the drug's items with work to do or to wait for."""
    return sorted((r["signal"], r["work_state"], r["shortfall_cents"]) for r in rows.values()
                  if r["procedure_code"] == DRUG and r["work_state"] in ("work_now", "waiting"))


# --------------------------------------------------------------------------------------------------------------- sent again
@pytest.mark.parametrize("kind", KINDS)
def test_a_dose_sent_again_waits_and_the_other_is_still_asked_about(tmp_path, kind):
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    for n, dos in ((5, "2026-09-10"), (6, "2026-09-11")):
        answer(s, tmp_path, n, TOKEN, 80, "2026-09-28", dos=dos)
    again(s, tmp_path, 5, "2026-09-10")
    f, = questions(run(s, today="2026-10-20"))
    said = token_drug.step(f, "2026-10-20")
    e = ev(f)
    assert (f["work_state"], f["shortfall_cents"], e["doses"], e["open"]) == ("work_now", 2 * WORTH, 2, 2) and "waits_until" not in e
    (claim, day, made, due), = e["sent"]
    assert (claim, day, made) == (pcn(5), "2026-09-10", "2026-10-10") and "2026-11-08" < due < "2027-02-01", due
    # only the other one is asked about, and its money alone
    assert "correct the charge on 1 claim, by Sep 28, 2027" in said["line"] and said["steps"][1].count("$11,999.20") == 1, said
    assert any(x.startswith("1 claim went out again at the price (on Oct 10, 2026): nothing to do there until ") for x in said["steps"]), said["steps"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_send_at_the_token_charge_or_before_the_answer_settles_nothing(tmp_path, kind):
    """The practice sends the same cents once more, or the file at the price is older than Medicare's refusal of it: the dose is asked about."""
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    answer(s, tmp_path, 5, TOKEN, 80, "2026-09-28", dos="2026-09-10")
    again(s, tmp_path, 5, "2026-09-10", cents=TOKEN)
    f, = questions(run(s, today="2026-10-20"))
    assert (f["work_state"], "sent" in ev(f), f["shortfall_cents"]) == ("work_now", False, WORTH), ev(f)
    s.close()


def test_the_waiting_question_says_the_same_on_every_page(tmp_path, monkeypatch):
    clock(monkeypatch, "2026-10-20")
    s = _store(tmp_path, "file")
    prices(s, tmp_path)
    for n, dos in ((5, "2026-09-10"), (6, "2026-09-11")):
        answer(s, tmp_path, n, TOKEN, 80, "2026-09-28", dos=dos)
        again(s, tmp_path, n, dos, on=f"2026101{n}")
    f, = questions(run(s, today="2026-10-20"))
    fid, until, words = f["finding_id"], f["follow_up_on"], token_drug.step(f, "2026-10-20")["do"]
    assert (f["work_state"], f["state_rule"], until) == ("waiting", token_drug.WAITING, ev(f)["waits_until"])
    assert words.startswith("Nothing to do until ") and f"2 claims of {DRUG} to {MEDICARE} went out again at the price (the last on Oct 16, 2026)" in words
    s.close()
    for host, c in hosts(monkeypatch, str(tmp_path / "s.sqlite"), tmp_path):
        ask = {"category": "denial,bundling,downcoding,underpayment,owner", "live": 1, "status": "all", "limit": 500}
        assert fid not in {r["finding_id"] for r in c.get("/api/findings", params=dict(ask, state="work_now")).json()["items"]}, host
        row, = [r for r in c.get("/api/findings", params=dict(ask, state="waiting")).json()["items"] if r["finding_id"] == fid]
        x = c.get(f"/api/findings/{fid}/explain").json()["explain"]
        assert x["next_step"]["action"] == words and x["next_step"]["who"] == "Owner" and x["next_step"]["steps"] == [], (host, x["next_step"])
        assert x["verdict"]["state"] == "waiting" and "refused" not in x["verdict"]["sentence"], (host, x["verdict"])
        out = list(csv.DictReader(io.StringIO(c.get("/api/findings.csv", params=dict(ask, state="waiting", view="worklist")).text)))
        assert [r for r in out if words in r.values()] or words[:60] in str(out), (host, out)
        assert "Did the practice buy" not in str(row) and "correct the charge" not in str(out), (host, row)


def drawer(tmp_path, f: dict, day: str) -> str:
    """The item's own part of its panel, as words (static/features.js)."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    (tmp_path / "items.json").write_text(json.dumps([dict(f, evidence=ev(f))]))
    res = subprocess.run([node, os.path.join(ROOT, "tests", "pattern_dates_page_check.js"), os.path.join(ROOT, "remitwatch", "static"), day,
                          str(tmp_path / "items.json")], capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", json.loads(res.stdout)[0]["drawer"]))


def test_the_panels_table_says_which_claim_went_out_again(tmp_path):
    s = _store(tmp_path, "file")
    prices(s, tmp_path)
    for n, dos in ((5, "2026-09-10"), (6, "2026-09-11")):
        answer(s, tmp_path, n, TOKEN, 80, "2026-09-28", dos=dos)
    again(s, tmp_path, 5, "2026-09-10")
    f, = questions(run(s, today="2026-10-20"))
    got = drawer(tmp_path, f, "2026-10-20")
    assert "Claims that can still be corrected" in got and got.count("sent again at the price on 2026-10-10") == 1, got
    assert got.index(pcn(5)) < got.index("sent again at the price") < got.index(pcn(6)), got
    assert f"was paid: $9,600.00 by the insurer and $2,400.00 by the second payer" in got, got
    s.close()


def test_the_panel_says_a_price_reckoned_by_the_units(tmp_path):
    """The one paid dose is of 60 units and the dose asked about of 30: the price shown is half of what that claim was paid, and says so."""
    s = _store(tmp_path, "file")
    answer(s, tmp_path, 1, 300_000, 192_000, "2026-06-20", dos="2026-05-04", left=48_000, units=60)
    answer(s, tmp_path, 1, 300_000, 48_000, "2026-06-25", dos="2026-05-04", units=60, who=SECOND, cfi="12", status="2")
    answer(s, tmp_path, 5, 30, 30, "2026-09-28", dos="2026-09-10", units=30)
    f, = questions(run(s, today="2026-10-20"))
    got = drawer(tmp_path, f, "2026-10-20")
    assert ev(f)["price_same_size"] is False and "The price is reckoned, by the units given, from what claim" in got, got
    assert "was paid, and comes to $960.00 by the insurer and $240.00 by the second payer" in got, got
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_dose_paid_at_its_price_leaves_though_a_copy_is_refused_later(tmp_path, kind):
    """Humana pays the corrected claim, then refuses one more copy of it as a duplicate: nothing is owed on the dose any more."""
    s = corrected(tmp_path, kind)
    f, = questions(run(s, today="2026-10-20"))
    assert f["work_state"] == "waiting"
    paid = clp(pcn(5, "C024"), "W0000500", line(PRICE, 960_000, left=240_000, dos="2026-08-10"), cfi="16", dos="20260810", charge="15000.00",
               paid="9600.00")
    _remits(s, tmp_path, [paid], "20261105", **HUM)
    det_rows = run(s, "r2", today="2026-11-08")
    assert not questions(det_rows) and not [r for r in on_the_lists(det_rows) if r[0] != "SECONDARY_NOT_BILLED"], on_the_lists(det_rows)
    _remits(s, tmp_path, [refused("18").replace("C024", "C031")], "20261110", **HUM)
    rows = run(s, "r3", today="2026-11-20")
    assert not questions(rows) and not [r for r in on_the_lists(rows) if r[2] == WORTH], on_the_lists(rows)
    s.close()


# ----------------------------------------------------------------------------------------------------- refused at its price
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("reason, remark, signal", [("16", "N822", "DENIED_MISSING_MODIFIER"), ("29", "", "DENIED_TIMELY_FILING")])
def test_a_refusal_of_the_claim_at_the_price_is_a_billers_item_worth_a_dose(tmp_path, kind, reason, remark, signal):
    s = corrected(tmp_path, kind, refused(reason, remark))
    rows = run(s, today="2026-12-01")
    assert on_the_lists(rows) == [(signal, "work_now", WORTH)], on_the_lists(rows)
    f, = by_signal(rows, signal)
    assert ev(f)["basis"] == f"what a dose is paid: the middle of 3 paid doses of April to June 2026, all by other payers: {HUMANA} has paid none at the price yet"
    x = story.explain(s.conn, f["finding_id"], today="2026-12-01")
    assert "lready paid" not in str(x["verdict"]) and "lready paid" not in str(x["next_step"]), x["verdict"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("status, reason, says", [("1", "18", "send no second one"), ("4", "29", "put that right")], ids=["a duplicate", "a denied claim"])
def test_an_answer_that_names_no_service_is_an_answer_to_the_dose(tmp_path, kind, status, reason, says):
    """Humana refuses the whole claim, and its answer holds no service line. The dose does not go on waiting: the answer is there."""
    s = corrected(tmp_path, kind, refused(reason, status=status, claim_level=True))
    f, = questions(run(s, today="2026-12-01"))
    e, said = ev(f), token_drug.step(f, "2026-12-01")
    assert (f["work_state"], f["shortfall_cents"], "sent" in e) == ("work_now", WORTH, False), e
    assert e["refused"] == [[pcn(5), "2026-08-10", f"CO-{reason}", [], "2026-11-10", True]] and says in said["do"], (e["refused"], said["do"])
    s.close()


def test_an_older_refusal_of_the_whole_claim_answers_no_later_send(tmp_path):
    s = _store(tmp_path, "file")
    prices(s, tmp_path)
    answer(s, tmp_path, 5, TOKEN, 80, "2026-08-28", dos="2026-08-10", who=HUM, cfi="16")
    _remits(s, tmp_path, [refused("18", claim_level=True)], "20260915", **HUM)
    again(s, tmp_path, 5, "2026-08-10", who=HUM)
    f, = questions(run(s, today="2026-10-20"))
    assert f["work_state"] == "waiting" and "refused" not in ev(f), ev(f)
    s.close()


@pytest.mark.parametrize("who, cfi, do", [(HUM, "16", "send a corrected claim that names the first one (frequency 7)"),
                                          (KYM, "MB", "ask Medicare to reopen the first claim")], ids=["Humana", "Medicare"])
@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_at_the_price_refused_as_a_duplicate_is_never_sent_a_second_time(tmp_path, kind, who, cfi, do):
    s = corrected(tmp_path, kind, refused("18").replace("*16*P", f"*{cfi}*P"), who=who, cfi=cfi)
    rows = run(s, today="2026-12-01")
    f, = questions(rows)
    said = token_drug.step(f, "2026-12-01")
    assert on_the_lists(rows) == [("DRUG_TOKEN_CHARGE", "work_now", WORTH)] and ev(f)["refused"] == [[pcn(5, "C024"), "2026-08-10", "CO-18", [], "2026-11-10",
                                                                                                    True]], (on_the_lists(rows), ev(f))
    assert "went out again at the price and" in said["do"] and "(CO-18: Exact duplicate claim/service)" in said["do"], said["do"]
    by = states.day(ev(f)["claims"][0][3])                      # (that last chance ends on the first claim's own last day)
    assert f"send no second one, {do} by {by}." in said["do"] and "Did the practice buy" not in said["do"], said["do"]
    s.close()


# ------------------------------------------------------------------------------------------- the cents of the first claim, elsewhere
@pytest.mark.parametrize("payer", ["Humana", F.PAYERS["bcbs"]], ids=["the same payer", "a payer EMA names otherwise"])
@pytest.mark.parametrize("raised", [True, False], ids=["the charge corrected in EMA", "a report older than the correction"])
def test_the_first_claims_cents_posted_in_ema_close_no_refusal(tmp_path, ledger, monkeypatch, payer, raised):  # noqa: F811
    monkeypatch.setattr(er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    s = corrected(tmp_path, "file", refused("16", "N822"))
    check = s.conn.execute("SELECT trace_number FROM transactions WHERE payment_date='2026-08-28'").fetchone()[0]
    mine = dict(link=90_000_500, svc=D(2026, 8, 10), patient="Sample, Pat", dob=D(1970, 1, 1), payer=payer, cpt=DRUG)
    rows = [F.production_row(charges=1.0, posted=D(2026, 8, 12), **mine), F.production_row(ins_paid=0.80, check=check, posted=D(2026, 8, 30), **mine),
            F.production_row(contractual=0.20, reason="CO-45", posted=D(2026, 8, 30), **mine)]
    load(s, ledger, tmp_path, rows + ([F.production_row(charges=14_999.0, posted=D(2026, 10, 9), **mine)] if raised else []))
    assert s.conn.execute("SELECT ins_paid, balance FROM ema_lines").fetchall()[0][0] == 80, "EMA's 80 cents are on the line"
    got = run(s, today="2026-12-01")
    f, = by_signal(got, "DENIED_MISSING_MODIFIER")
    assert on_the_lists(got) == [("DENIED_MISSING_MODIFIER", "work_now", WORTH)], (f["state_rule"], f["state_basis"])
    assert "paid before this denial" not in f["state_basis"] and "lready paid" not in f["state_basis"], f["state_basis"]
    said = story.explain(s.conn, f["finding_id"], ledger=ledger, today="2026-12-01")
    assert "was paid before this denial" not in str(said), said
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_what_a_payer_paid_at_the_token_charge_is_no_usual_price_of_the_drug(tmp_path, kind):
    """Eight doses at a dollar, each paid 80 cents, and three at the price. A dose Medicare refuses is worth what a dose is paid, never 80 cents."""
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    for n in range(10, 18):
        answer(s, tmp_path, n, TOKEN, 80, "2026-09-28", dos=f"2026-09-{n}")
    _remits(s, tmp_path, [clp(pcn(30), "W0003000", _line("15000.00", "0.00", "CO", "16", "15000.00", "N822").replace("20260810", "20261001"), cfi="MB",
                              dos="20261001", charge="15000.00", paid="0.00")], "20261020", **KYM)
    rows = run(s, today="2026-12-01")
    f, = by_signal(rows, "DENIED_MISSING_MODIFIER")
    assert f["shortfall_cents"] >= 960_000 and "token_dose_lines" not in ev(f), (f["shortfall_cents"], ev(f).get("basis"))
    s.close()


# ----------------------------------------------------------------------------------------------------------- what the page says of the rest
@pytest.mark.parametrize("kind", KINDS)
def test_a_dose_corrected_down_is_said_and_not_asked_about(tmp_path, kind):
    """Medicare refused one dose at its price for a missing modifier, and the practice sent it again at a dollar: it knows that drug was not its own."""
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    answer(s, tmp_path, 5, TOKEN, 80, "2026-09-28", dos="2026-09-10")
    answer(s, tmp_path, 6, PRICE, 0, "2026-09-20", dos="2026-09-11", remark="N822")
    answer(s, tmp_path, 6, TOKEN, 80, "2026-10-20", dos="2026-09-11", claim="C024")
    f, = questions(run(s, today="2026-11-01"))
    assert (ev(f)["doses"], ev(f)["down"], f["shortfall_cents"]) == (1, 1, WORTH), ev(f)
    assert token_drug.step(f, "2026-11-01")["steps"][-1] == ("1 more dose went out at the price first and at $1.00 after that: the practice corrected it down, "
                                                             "so nothing is asked there.")
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_what_medicare_returned_goes_again_as_a_new_claim_only_where_it_was_not_sent_yet(tmp_path, kind):
    """Medicare returned one dose (MA130), and its new claim is out at the price. The other is a claim it processed: a reopening, and no new claim."""
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    answer(s, tmp_path, 5, TOKEN, 0, "2026-09-28", dos="2026-09-10", remark="MA130")
    answer(s, tmp_path, 6, TOKEN, 80, "2026-09-28", dos="2026-09-11")
    f, = questions(run(s, today="2026-10-05"))
    assert ev(f)["returned"] == 1 and "for the 1 Medicare returned, send a new claim" in " ".join(token_drug.step(f, "2026-10-05")["steps"])
    again(s, tmp_path, 5, "2026-09-10")
    f, = questions(run(s, "r2", today="2026-10-20"))
    words = " ".join(token_drug.step(f, "2026-10-20")["steps"])
    assert ev(f)["returned"] == 0 and "ask Medicare for a reopening" in words and "new claim" not in words, words
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_the_items_basis_says_what_its_dollars_are(tmp_path, kind):
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    answer(s, tmp_path, 5, TOKEN, 80, "2026-09-28", dos="2026-09-10")
    f, = questions(run(s, today="2026-10-05"))
    basis = story.explain(s.conn, f["finding_id"], today="2026-10-05")["next_step"]["expected_basis"]
    assert basis == ev(f)["basis"] == ("what the doses that can still be corrected would bring at the price of the practice's other doses, if the "
                                       "practice bought them")
    s.close()
