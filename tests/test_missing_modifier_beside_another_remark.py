"""
A line refused for a missing modifier (remark N822) says so, whatever else the payer names beside it (remitwatch/answer_steps.py).

The answers of 25 Dec 2026: Medicare returned a drug's line three times over with "a modifier is missing" (N822) beside "the drug's name,
strength or dose is missing" (M123), as a claim it could not process (MA130). The step read the second remark alone: put the drug's name on the
line and send a new claim. Medicare had paid the same drug every time it went out with JZ and returned it every time it went out without, so
the claim as the step had it would have come back again.

What a biller has to be told, on the page, in the list's row, in the export, in the packet and by Ask alike: nothing of a single-dose vial was
thrown away, add JZ; something was, bill that part on a line of its own with JW; look at the drug's name too; and send it as a new claim, for
Medicare decided nothing and there is nothing to appeal. Another payer may ask for another modifier, so there the step says to check. And no
remark that asks for something drops out because another one stands beside it.

Every claim, patient, payer, code pairing and amount here is invented. The steps are told on the server's store and on the dashboard's copy;
the whole runs go through the server's store file and the compact in-memory store the serverless cycle builds.
"""
from __future__ import annotations

import csv
import io
import json

import pytest

from remitwatch import answer_steps, appeals, codes, insights, routes, story
from tests.review3.r3helpers import clm, sv
from tests.test_dispute_after_corrected_limit import _send_site
from tests.test_expected_amounts import World, usual, who
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_step_by_answer import ANT, HOSTS, HUM, KYM, MED, dd, refused, row_words, told, words
from tests.test_story import _env, ledger  # noqa: F401  (fixtures, as the suite imports them)

DRUG = "J9190"
ADD_JZ = f"Add JZ to {DRUG} if the drug came from a single-dose vial and none of it was thrown away"
BILL_JW = f"or bill the part thrown away on a line of its own as {DRUG}-JW"
NAME_TOO = "check the drug's name, strength and dose on that line too"
# what no page may offer on a claim Medicare returned: it takes no corrected claim, and there is no decision to reopen or appeal
NOT_FOR_A_RETURNED_CLAIM = ("corrected claim, frequency 7", "send a corrected claim", "for a reopening", "file a redetermination", "dispute the denial")


def item_of(store) -> dict:
    return dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())


def missing(store, code: str, rarc: str, payer: dict, **kw) -> dict:
    kw = dict(dict(signal="DENIED_MISSING_MODIFIER", actionable="correct_and_resubmit"), **kw)
    refused(store, code, kw.pop("carc", "16"), rarc, payer=payer, **kw)
    return item_of(store)


# ----------------------------------------------------------------------------------------- a drug Medicare returned
@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("rarc, signal", [("M123,MA130,N822", "DENIED_MISSING_MODIFIER"), ("MA130,N822", "DENIED_MISSING_MODIFIER"),
                                          ("M123,MA130,N822", "DENIED_MISSING_INFO")])
def test_a_drug_medicare_returned_is_told_jz_or_jw_and_a_new_claim(store, ledger, tmp_path, host, rarc, signal):
    f = missing(store, DRUG, rarc, MED, signal=signal)
    out = told(store, ledger, tmp_path, host, dd(60))
    act, all_ = out["next_step"]["action"], words(out)
    # what to do, in its order: the modifier, both ways; the drug's name where Medicare names it; the new claim and its last day
    want = [ADD_JZ, BILL_JW] + ([NAME_TOO] if "M123" in rarc else []) + ["then send Medicare KY (CGS J15) a new claim by Mar 2, 2027"]
    at = [act.find(w) for w in want]
    assert -1 not in at and at == sorted(at), (at, act)
    # and why: what Medicare says is missing, by its codes, and that it decided nothing
    assert "Medicare KY (CGS J15) returned this one without a decision (MA130): a modifier is missing (N822)" in act, act
    assert ("the drug's name, strength or dose is missing or not valid (M123)" in act) == ("M123" in rarc), act
    assert "nothing can be appealed or reopened" in all_ and "new claim (frequency 1)" in all_, all_
    assert "the first line carries only the units given, with no JZ" in all_ and "used for several patients takes neither JZ nor JW" in all_, all_
    assert out["next_step"]["deadline"] == dd(365) and out["next_step"]["who"] == "Coder, then the biller", out["next_step"]
    assert any("how much of the drug was given and how much was thrown away" in n for n in out["next_step"]["needs"]), out["next_step"]["needs"]
    for w in NOT_FOR_A_RETURNED_CLAIM:
        assert w not in all_, (w, all_)
    # the list's row, the export and Ask: the same change in one sentence, from the item alone
    line = answer_steps.one_line(f, dd(60))
    assert line == appeals.next_step(f) and line in row_words(store) and len(line) < 330, (len(line), line)
    for w in [ADD_JZ, BILL_JW, "send Medicare a new claim within a year of the service", "(MA130)"] + ([NAME_TOO] if "M123" in rarc else []):
        assert w in line, (w, line)


@pytest.mark.parametrize("host", HOSTS)
def test_a_drug_returned_with_jz_on_it_is_never_told_to_add_it_again(store, ledger, tmp_path, host):
    """JZ or JW went out on the line, so the missing one is another: the step names what the line carried and the ones a drug takes, and
    never a surgery's."""
    f = missing(store, DRUG, "M123,MA130,N822", MED, mods="JZ")
    out = told(store, ledger, tmp_path, host, dd(60))
    act, all_ = out["next_step"]["action"], words(out)
    assert "Add JZ" not in all_ and "add JZ" not in all_, all_
    assert act.startswith(f"Add or correct the modifier on {DRUG} (billed with JZ)") and "a modifier is missing (N822)" in act and NAME_TOO in act, act
    assert "JA for a drug given into a vein" in all_ and "another lesion" not in all_ and "surgery" not in all_, all_
    assert "Add or correct the modifier on" in answer_steps.one_line(f, dd(60)), answer_steps.one_line(f, dd(60))


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("service", ["2025-12-31", "2026-01-01"])
def test_a_skin_substitute_is_a_piece_and_since_2026_a_supply(store, ledger, tmp_path, host, service):
    """A piece is no vial. Since January 1, 2026 Medicare pays most skin substitutes as supplies and takes neither JZ nor JW on them, so no step
    may send either."""
    missing(store, "Q4186", "MA130,N822", MED)
    store.conn.execute("UPDATE findings SET service_date=? WHERE finding_id='F1'", (service,))
    store.conn.commit()
    out = told(store, ledger, tmp_path, host, dd(60))
    act, all_ = out["next_step"]["action"], words(out)
    line = answer_steps.one_line(item_of(store), dd(60))
    jz = "Add JZ to Q4186 if all of the piece was used and none of it was thrown away, or bill the part thrown away on a line of its own as Q4186-JW"
    if service < "2026":
        assert jz in act and jz in line, (act, line)
    else:
        assert act.startswith("Add or correct the modifier on Q4186, then send") and "takes neither JZ nor JW" in all_, all_
        assert "JC for a skin substitute used as a graft" in all_ and "JZ" not in act + line and "JW" not in act + line, (act, line)
    assert "vial" not in all_ and "several patients" not in all_, all_


@pytest.mark.parametrize("code", ["Q0112", "Q3014", "Q4010", "Q0091"])
def test_a_q_code_that_is_no_drug_is_never_told_to_add_jz(store, ledger, tmp_path, code):
    """A KOH slide, a telehealth room, a cast and a smear have Q codes too, and no vial."""
    f = missing(store, code, "N822", HUM)
    out = told(store, ledger, tmp_path, "server", dd(60))
    all_ = words(out) + answer_steps.one_line(f, dd(60))
    assert out["next_step"]["action"].startswith(f"Add or correct the modifier on {code}, then send") and "a modifier is missing (N822)" in all_, all_
    assert not any(w in all_ for w in ("JZ", "JW", "vial", "thrown away")), all_


@pytest.mark.parametrize("code", ["Q0112", "Q4010"])
def test_nor_where_the_reason_alone_is_the_modifier(store, ledger, tmp_path, code):
    """Reason 4 with no remark reads as a drug's missing JZ on a drug alone: the slide and the cast keep the reason's own step."""
    f = missing(store, code, "", HUM, carc="4", signal="DENIED_CODING")
    all_ = words(told(store, ledger, tmp_path, "server", dd(60))) + " " + row_words(store)
    assert not answer_steps.names_a_modifier(f) and "a modifier is missing" not in all_, all_
    assert not any(w in all_ for w in ("JZ", "JW", "vial", "thrown away")), all_


@pytest.mark.parametrize("host", HOSTS)
def test_a_drug_refused_over_its_modifier_and_returned_names_jz_too(store, ledger, tmp_path, host):
    """Reason 4 (the code does not go with the modifier) on a drug that carried neither: the same change as with the remark."""
    f = missing(store, DRUG, "MA130", MED, carc="4", signal="DENIED_CODING")
    act = told(store, ledger, tmp_path, host, dd(60))["next_step"]["action"]
    assert ADD_JZ in act and BILL_JW in act and "the modifier does not go with the code (CO-4)" in act and "a new claim by Mar 2, 2027" in act, act
    assert ADD_JZ in answer_steps.one_line(f, dd(60))


# --------------------------------------------------------------------------------------------- the same drug at another payer
@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("rarc", ["N822", "M123,N822"])
@pytest.mark.parametrize("payer", [HUM, ANT, KYM], ids=["Medicare Advantage", "commercial", "Medicaid"])
def test_another_payer_gets_a_corrected_claim_and_the_step_says_to_check(store, ledger, tmp_path, host, payer, rarc):
    f = missing(store, DRUG, rarc, payer)
    out = told(store, ledger, tmp_path, host, dd(60))
    act, all_ = out["next_step"]["action"], words(out)
    grp = payer["payer_group"]
    assert ADD_JZ in act and BILL_JW in act and "then send a corrected claim" in act and f"{grp} says a modifier is missing (N822)" in act, act
    assert (NAME_TOO in act and "(M123)" in act) == ("M123" in rarc), act
    assert f"Medicare asks for JZ or JW on these drugs. Another plan may ask for something else, and {grp} does not say which one it wants" in all_, all_
    assert "compare the line with one of the same code it paid, or ask it" in all_, all_
    assert "new claim" not in act and "MA130" not in all_, all_
    line = answer_steps.one_line(f, dd(60))
    assert ADD_JZ in line and BILL_JW in line and "send a corrected claim" in line and len(line) < 330, (len(line), line)
    assert appeals.next_step(f) == answer_steps.one_line(f), appeals.next_step(f)


def test_medicare_itself_is_not_doubted_over_jz(store, ledger, tmp_path):
    missing(store, DRUG, "MA130,N822", MED)
    assert "Another plan may ask" not in words(told(store, ledger, tmp_path, "server", dd(60)))


# ------------------------------------------------------------------------- no remark drops out beside another, whatever the code
BESIDE = {
    "a visit Medicare returned, its clinician's NPI missing too": (
        dict(code="99213", rarc="MA130,N290,N822", payer=MED),
        ["Add or correct the modifier on 99213", "put the name and own NPI of the clinician who did 99213 on the claim", "a new claim by Mar 2, 2027",
         "a modifier is missing (N822)", "(N290)"]),
    "a procedure Medicare returned for the modifier alone": (
        dict(code="17110", rarc="MA130,N822", payer=MED),
        ["Add or correct the modifier on 17110", "a new claim by Mar 2, 2027", "a modifier is missing (N822)"]),
    "a diagnosis and a modifier, returned by Medicare": (
        dict(code="17110", rarc="M76,MA130,N822", payer=MED),
        ["Correct the diagnosis for 17110", "add or correct the modifier on 17110", "a new claim by Mar 2, 2027", "(M76)", "a modifier is missing (N822)"]),
    "a visit a plan refused, its clinician's NPI missing too": (
        dict(code="99213", rarc="N290,N822", payer=HUM),
        ["Add or correct the modifier on 99213", "put the name and own NPI of the clinician who did 99213 on the claim", "send a corrected claim",
         "a modifier is missing (N822)", "(N290)"]),
    "a diagnosis and a modifier at a plan": (
        dict(code="17110", rarc="M76,N822", payer=HUM),
        ["Correct the diagnosis for 17110", "add or correct the modifier on 17110", "send a corrected claim", "M76)", "a modifier is missing (N822)"]),
    "a modifier not valid, and the referring provider": (
        dict(code="97597", rarc="N286,N823", payer=HUM),
        ["Add or correct the modifier on 97597", "put the referring provider's full name and own NPI on the claim", "a modifier is incomplete or not valid (N823)",
         "(N286)"]),
    "a modifier missing where the reason is the code itself": (
        dict(code="99213", rarc="N822", payer=HUM, carc="4", signal="DENIED_CODING"),
        ["Add or correct the modifier on 99213", "send a corrected claim", "a modifier is missing (N822)"]),
}


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("name", BESIDE)
def test_every_remark_that_asks_for_something_is_in_the_step(store, ledger, tmp_path, name, host):
    kw, want = BESIDE[name]
    kw = dict(kw)
    f = missing(store, kw.pop("code"), kw.pop("rarc"), kw.pop("payer"), **kw)
    act = told(store, ledger, tmp_path, host, dd(60))["next_step"]["action"]
    for w in want:
        assert w.lower() in act.lower(), (w, act)
    # (a row names no last day and no codes: the changes themselves, in its one sentence)
    line = answer_steps.one_line(f, dd(60))
    for w in want:
        if ")" not in w and " by " not in w:
            assert w.lower().replace(" for 17110", "") in line.lower().replace(" for 17110", ""), (w, line)
    assert "that the remark names" not in line and "remark codes name" not in line and appeals.next_step(f) == answer_steps.one_line(f), line


def test_a_visit_with_57_beside_small_procedures_keeps_its_own_change_when_medicare_returned_it(store, ledger, tmp_path):
    """The item's own facts name the modifier: 25 in place of 57. The general words never take their place, on the page or in the row."""
    f = missing(store, "99213", "MA130,N290,N822", MED, mods="57", evidence={"same_day_codes": ["17000"]})
    act = told(store, ledger, tmp_path, "server", dd(60))["next_step"]["action"]
    line = answer_steps.one_line(f, dd(60))
    for said in (act, line):
        assert "hange modifier 57 to 25 on 99213" in said and "put the name and own NPI" in said and "add or correct the modifier" not in said.lower(), said
    assert "a modifier is missing (N822)" in act and "a new claim by Mar 2, 2027" in act, act


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("payer, then", [(HUM, "then send a corrected claim"), (MED, "a new claim by Mar 2, 2027")], ids=["a plan", "returned by Medicare"])
def test_a_diagnosis_that_does_not_go_with_the_procedure_and_a_missing_modifier(store, ledger, tmp_path, host, payer, then):
    """Reason 11 is the diagnosis, with or without a remark that says so: the modifier named beside it never takes its place, nor the other way."""
    f = missing(store, "17110", "MA130,N822" if payer is MED else "N822", payer, carc="11", signal="DENIED_CODING")
    act = told(store, ledger, tmp_path, host, dd(60))["next_step"]["action"]
    for w in ("Correct the diagnosis for 17110", "add or correct the modifier on 17110", then, "the diagnosis does not go with the procedure", "(CO-11",
              "a modifier is missing (N822)"):
        assert w in act, (w, act)
    line = answer_steps.one_line(f, dd(60))
    assert "Correct the diagnosis" in line and "add or correct the modifier on 17110" in line, line


# ---------------------------------------------------------------------------------- the modifier named beside another reason
OTHER_REASONS = {
    "given too often": dict(code="88305", carc="151", signal="DENIED_FREQUENCY"),
    "its main service missing": dict(code="96401", carc="B15", signal="DENIED_MISSING_PRIMARY"),
    "not covered": dict(code="17110", carc="96", signal="DENIED_NONCOVERED"),
    "not necessary": dict(code="17110", carc="50", signal="DENIED_MEDICAL_NECESSITY", actionable="appeal"),
    "not authorized": dict(code="17110", carc="197", signal="DENIED_AUTH", actionable="appeal"),
    "a duplicate": dict(code="17110", carc="18", signal="DENIED_DUPLICATE_UNPAID"),
    "bundled, though it went out with 59": dict(code="17110", carc="97", signal="PROCEDURE_BUNDLED", actionable="appeal", category="bundling", mods="59"),
}


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("name", OTHER_REASONS)
def test_a_modifier_named_beside_another_reason_is_on_the_page_and_in_the_row(store, ledger, tmp_path, name, host):
    """The reason keeps its own step. What the payer says of the modifier stands beside it, once: whatever goes out without it comes back."""
    kw = dict(dict(actionable="review"), **OTHER_REASONS[name])
    f = missing(store, kw.pop("code"), "N822", HUM, **kw)
    code = f["procedure_code"]
    says = f"Humana also says a modifier is missing (N822). Before anything goes out, add or correct the modifier on {code}"
    all_ = words(told(store, ledger, tmp_path, host, dd(60)))
    assert all_.count(says) == 1, all_
    row = row_words(store)
    assert row.count(says) == 1 and len(row) > len(says) + 40, row
    # the same refusal with no such remark says nothing of it
    store.conn.execute("UPDATE findings SET rarc=NULL WHERE finding_id='F1'")
    store.conn.commit()
    assert "also says a modifier" not in row_words(store), row_words(store)


@pytest.mark.parametrize("name, kw", {
    "the visit's label adds 25 itself": dict(code="99213", carc="97", signal="EM_BUNDLED_NO_MODIFIER", category="bundling", evidence={"same_day_codes": ["17000"]}),
    "a line this payer pays as it was billed": dict(code="17110", carc="16", signal="DENIED_MISSING_MODIFIER", actionable="appeal",
                                                    evidence={"paid_as_billed": {"n": 4}}),
}.items(), ids=lambda x: x if isinstance(x, str) else "")
def test_a_step_that_already_deals_with_the_modifier_is_not_told_twice(store, ledger, tmp_path, name, kw):
    f = missing(store, rarc="N822", payer=HUM, **kw)
    all_ = words(told(store, ledger, tmp_path, "server", dd(60))) + row_words(store)
    assert "also says a modifier" not in all_, all_
    # and by the payer's own record, whatever the words said of the line
    assert (answer_steps.modifier_too(f, None, "Dispute it.") is None) == ("paid_as_billed" in f["evidence"]), f["evidence"]


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("carc, signal, code", [("A1", "DENIED_MEDICAL_NECESSITY", "99213"), ("B7", "DENIED_OTHER", "17110")])
def test_a_reason_that_says_nothing_itself_is_read_by_its_remark(store, ledger, tmp_path, host, carc, signal, code):
    """A1 is "denied", and says only that a remark gives the reason. The remark here is the modifier: never "not medically necessary"."""
    f = missing(store, code, "N822", HUM, carc=carc, signal=signal, actionable="review")
    out = told(store, ledger, tmp_path, host, dd(60))
    act = out["next_step"]["action"]
    assert act.startswith(f"Add or correct the modifier on {code}, then send a corrected claim. Humana says a modifier is missing (N822)"), act
    row = row_words(store)
    assert row.startswith("Denied: a modifier is missing or wrong | Add or correct the modifier on") and "medically necessary" not in row, row
    assert answer_steps.short_label(f) == "Modifier missing or wrong", answer_steps.short_label(f)


@pytest.mark.parametrize("host", HOSTS)
def test_a_bundled_line_whose_plan_says_a_modifier_is_missing_gets_it_before_an_appeal(store, ledger, tmp_path, host):
    """Any payer that names the missing modifier itself: 59 or XS on a corrected claim first, the appeal only if that is refused."""
    kw = dict(carc="97", signal="PROCEDURE_BUNDLED", actionable="appeal", category="bundling", evidence={"same_day_codes": ["17000"]})
    f = missing(store, "17110", "N822", HUM, **kw)
    out = told(store, ledger, tmp_path, host, dd(60))
    act = out["next_step"]["action"]
    assert act.startswith("Add modifier 59 or XS to 17110 and send a corrected claim if the note shows another lesion") and "a modifier is missing (N822)" in act, act
    assert "Appeal only if that is refused" in words(out) and "also says" not in words(out), words(out)
    assert "Add modifier 59 or XS to 17110" in answer_steps.one_line(f, dd(60))
    # with no such remark the plan's bundle is argued as before
    store.conn.execute("UPDATE findings SET rarc=NULL WHERE finding_id='F1'")
    store.conn.commit()
    assert answer_steps.kind(item_of(store)) is None


@pytest.mark.parametrize("host", HOSTS)
def test_a_returned_line_takes_the_modifier_a_paid_line_of_its_claim_carries(store, ledger, tmp_path, host):
    """79 on the claim's paid line and not on this one: the item's own facts name the modifier, so the general words never stand in for it."""
    f = missing(store, "17110", "MA130,N290,N822", MED, evidence={"global_79": {"code": "17000", "mod": "79", "remark": "M144"}})
    act, line = told(store, ledger, tmp_path, host, dd(60))["next_step"]["action"], answer_steps.one_line(f, dd(60))
    for said in (act, line):
        assert "dd modifier 79 to 17110, as 17000-79 on the same claim" in said and "put the name and own NPI" in said and "new claim" in said, said
        assert "add or correct the modifier" not in said.lower(), said


def test_each_remark_s_own_meaning_is_said(store):
    """The payer's reason on the item's page and in Ask: "M123,N822 Missing ... name, strength, or dosage" left the modifier out."""
    said = codes.rarc_text("M123, N822")
    assert said == f"{codes.RARC['M123']}; {codes.RARC['N822']}" and codes.rarc_text("N822") == codes.RARC["N822"], said
    assert codes.rarc_text(None) == codes.rarc_text("") == codes.rarc_text("ZZ9") == "" and codes.rarc_text("ZZ9,N822") == codes.RARC["N822"]


# ------------------------------------------------------------------------------------------- through a run, on every page
KY = {"payer": "KY MEDICARE", "payer_id": "MCRKY"}
CLAIM, TODAY = "CB0000931C017", "2026-06-01"


def _drug_day(w: World) -> None:
    """Medicare's usual price of the drug, then one claim with the drug's line refused over its modifier and its name, the whole claim marked
    as one it could not process (MOA MA130)."""
    w.remit(usual(DRUG, "90.00", "60.00", 100, payer_cfi="MB", mods="JZ"), "20260320", **KY)
    line = sv(DRUG, "90.00", "0.00", 1, "CAS*CO*16*90.00~LQ*HE*M123~LQ*HE*N822~", "20260302")
    one = clm(CLAIM, "1", "90.00", "0.00", line, who=who(931), payer_ctl="MC931A", dos="20260302").replace("*0.00*12*", "*0.00*MB*", 1)
    w.remit([one.replace("~SVC*", "~MOA***MA130~SVC*", 1)], "20260325", **KY)


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_the_list_the_export_the_page_the_packet_and_the_card_say_one_thing(tmp_path, monkeypatch, kind):
    w = World(tmp_path, kind)
    _drug_day(w)
    w.run(today=TODAY)
    f, = w.rows("patient_control_number=?", CLAIM)
    assert (f["signal"], f["rarc"], f["modifiers"] or None, f["work_state"]) == ("DENIED_MISSING_MODIFIER", "M123,N822", None, "work_now"), f
    assert (f["appeal_deadline"], f["legal_deadline"]) == ("2027-03-02", None), f["deadline_basis"]     # Medicare's year from the service
    fid, line = f["finding_id"], appeals.next_step(f)
    assert ADD_JZ in line and BILL_JW in line and NAME_TOO in line and "a new claim within a year of the service" in line, line
    page = story.next_step(w.store.conn, fid, today=TODAY)
    assert ADD_JZ in page["action"] and BILL_JW in page["action"] and NAME_TOO in page["action"] and page["deadline"] == "2027-03-02", page
    c = _send_site(w, "server" if kind == "file" else "serverless", tmp_path, monkeypatch, TODAY)
    # the list's row and its export
    row, = [r for r in c.get("/api/findings", params={"limit": 100}).json()["items"] if r["finding_id"] == fid]
    assert row["said"]["label"] == "Medicare returned the claim: it needs a new one", row["said"]
    got, = [r for r in csv.DictReader(io.StringIO(c.get("/api/findings.csv?view=worklist").text)) if r["Claim ID"] == CLAIM]
    assert got["What to do"] == story.list_line(f, page), got
    assert all(x in got["What to do"] for x in (ADD_JZ, BILL_JW, NAME_TOO, "a new claim by Mar 2, 2027")), got
    # the item's page, its "What to do" box and its card on how to send it
    told_ = c.get(f"/api/findings/{fid}?story=1").json()
    assert told_["finding"]["next_step"] == got["What to do"] and told_["explain"]["next_step"]["action"] == page["action"], told_["finding"]["next_step"]
    # the payer's reason beside it: what each of its remarks means, not the first one's alone
    assert told_["finding"]["rarc_text"].endswith("dosage of the drug furnished; Missing procedure modifier(s)"), told_["finding"]["rarc_text"]
    card = told_["route_card"]
    assert "a new claim, not an appeal" in card["request_why"] and card["best"]["name"].startswith("New original 837P claim"), card
    # its heading, and what its "I sent it" writes of it, are the same request
    assert (card["request_label"], card["sent_words"]) == ("New claim", "a new claim"), card
    assert routes.sent_request("Sent a new claim by Send it from EMA: reference REF-TEST-1") == "corrected_claim"
    # the packet's own instructions, for whoever opens it from the item
    fix = c.get(f"/api/appeal/{fid}").json()["corrected_claim_instructions"]
    assert ADD_JZ in fix and BILL_JW in fix and NAME_TOO in fix and "new claim" in fix and "no appeal rights" in fix, fix
    assert insights.what_happened(f) == "Medicare returned the claim: it needs a new one", insights.what_happened(f)


@pytest.mark.parametrize("payer, how", [(HUM, "Submit a corrected claim (frequency code 7"), (MED, "a reopening to correct the clerical error")],
                         ids=["a plan", "Medicare, decided"])
def test_the_packets_instructions_name_the_modifier_for_every_payer(store, payer, how):
    """The packet said "add the missing modifier as indicated by the remark code": the remark indicates none."""
    f = missing(store, DRUG, "M123,N822", payer, **({"deadline": dd(385), "basis": "Medicare Part B: clerical error reopening within 1 year of the remittance "
                                                     "(42 CFR 405.980)"} if payer is MED else {}))
    fix = appeals.build_packet({"finding": dict(f, evidence=json.loads(f["evidence"] or "{}")), "lines": [], "adjustments": [], "remarks": []}
                               )["corrected_claim_instructions"]
    assert ADD_JZ in fix and BILL_JW in fix and NAME_TOO in fix and how in fix and "indicated by the remark code" not in fix, fix


@pytest.mark.parametrize("host", HOSTS)
def test_past_the_corrected_claims_limit_the_dispute_asks_for_the_modifier(store, ledger, tmp_path, host):
    """Only the dispute is left: it asks for the drug's line with its modifier, never for the claim as it was billed."""
    missing(store, DRUG, "N822", HUM, deadline=dd(365), basis="Humana: a corrected claim within one year of the date of service",
            legal_deadline=dd(567), evidence={"legal_route": {"process": "appeal", "date": dd(567), "own_limit": None}})
    out = told(store, ledger, tmp_path, host, dd(400))
    all_ = words(out)
    assert out["next_step"]["route"] == "appeal" and "Do not send a corrected claim" in all_, all_
    assert f"add JZ to {DRUG} if the drug came from a single-dose vial" in all_ and "the modifier the remark names" not in all_, all_
    # and its row, once the analysis has stored that only the dispute is left
    row = appeals.next_step(dict(item_of(store), state_rule="open_late", late_kind="appeal"))
    assert row.startswith("Do not send a corrected claim") and "Dispute its answer" in row and f"add JZ to {DRUG}" in row, row
