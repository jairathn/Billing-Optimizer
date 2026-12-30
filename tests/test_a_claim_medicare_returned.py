"""
A claim Medicare will not decide on, and an answer that carries our claim number misread.

Medicare returns a claim it cannot process with the remark MA130, and refuses one sent on paper with M117: no appeal goes, a new claim is all that mends it,
within a year of the service. The list dated such a claim by the 120 days of an appeal where the reason was "not covered" (CO-96), and gave it up early.

A payer that reads a claim off paper often reads our number's zeros as the letter O. Its answer then belonged to a claim nobody knew: a refusal of a paper
copy stood on the list though the visit had been paid, and a second insurer's answer was never seen (30 Dec 2026). The practice's own numbers hold neither O
nor I, so the number is read again at the start of each analysis.

Invented patients, claims and amounts only.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from remitwatch import claim_numbers, codes, ema_ledger, ema_reports, store, story
from remitwatch import selfcheck as sc
from tests import ema_fixtures as F
from tests.review3.r3helpers import clm, sv
from tests.test_837_sends import send
from tests.test_expected_amounts import World, usual, who
from tests.test_fx_837 import clm837
from tests.test_states import adj, charge, later, load, patient_pay, pay
from tests.test_the_group_an_answer_is_filed_under import LINK, OF

RAIL, CODE, SERVED = ("RAILROAD MEDICARE TEST", "00882"), "99213", "20260310"
OURS, MISREAD = "CB0000900C024", "CBOO009OOCO24"          # the practice's claim number, and the same one read off paper
WHY = {"on paper": "CAS*CO*96*150.00~LQ*HE*M117~LQ*HE*MA44~LQ*HE*MA130~", "on paper, not returned": "CAS*CO*96*150.00~LQ*HE*M117~LQ*HE*MA44~", "not covered": "CAS*CO*96*150.00~LQ*HE*N425~LQ*HE*MA130~",
       "incomplete": "CAS*CO*16*150.00~LQ*HE*N245~LQ*HE*MA130~"}


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


def _world(folder, kind: str = "file") -> World:
    folder.mkdir(parents=True, exist_ok=True)
    w = World(folder, kind)
    w.remit(usual(CODE, "150.00", "90.00", 300, n=6, payer_cfi="MB"), "20260205", *RAIL)
    return w


def _returned(w: World, why: str, on: str = "20260410", pcn: str = OURS, patient=None) -> None:
    w.remit([clm(pcn, "1", "150.00", "0", sv(CODE, "150.00", "0", 1, WHY[why], SERVED), who=patient or who(900), payer_ctl="RR1", dos=SERVED)], on, *RAIL)


def _item(w: World, pcn: str = OURS) -> dict:
    f, = w.rows("substr(patient_control_number, 1, 9) = ? AND category = 'denial'", pcn[:9])
    return dict(f)


@pytest.mark.parametrize("why", list(WHY))
@pytest.mark.parametrize("today, state", [("2026-06-20", "work_now"), ("2026-11-20", "work_now"), ("2027-03-10", "work_now"), ("2027-03-12", "expired")])
def test_a_returned_claim_stays_on_the_list_for_a_year_from_the_service(tmp_path, why, today, state, kind):
    w = _world(tmp_path, kind)
    _returned(w, why)
    w.run("r1", today)
    f = _item(w)
    assert (f["work_state"], f["appeal_deadline"]) == (state, "2027-03-10"), f["state_basis"]
    assert "MA130" in f["deadline_basis"]


@pytest.mark.parametrize("why, says", [("on paper", "returned this one without a decision (MA130): it"), ("on paper, not returned", "refused this one: it")])
def test_a_claim_that_came_on_paper_goes_electronically(tmp_path, why, says, kind):
    w = _world(tmp_path, kind)
    _returned(w, why)
    w.run("r1", "2026-11-20")
    f = _item(w)
    step = story.explain(w.store.conn, f["finding_id"], today="2026-11-20")["next_step"]
    words = " ".join([step["action"], *step["steps"]])
    assert step["action"].startswith(f"Send Railroad Medicare a new claim electronically by Mar 10, 2027. Railroad Medicare {says} came on paper, and Medicare "
                                     "takes claims electronically only (M117)."), step["action"]
    assert "M117" in words and "Send it from EMA through the clearinghouse as a new claim" in words and "remark codes name" not in words
    assert "appeal" not in step["action"].lower() and not step.get("appeal_ok")


NOT_COVERED = "CAS*CO*96*150.00~LQ*HE*N425~"


def _said_on_the_claim(w: World, payer: tuple, *, first=None) -> None:
    """The remark stands on the claim itself (MOA), not on its line. `first`: an insurer that answered the visit before."""
    if first:
        w.remit([clm("CB0000900C017", "1", "150.00", "39.00", sv(CODE, "150.00", "39.00", 1, "CAS*PR*2*51.00~CAS*CO*45*60.00~", SERVED), who=who(900), payer_ctl="PA1", dos=SERVED)],
                "20260326", *first)
    w.remit([clm(OURS, "2" if first else "1", "150.00", "0", sv(CODE, "150.00", "0", 1, NOT_COVERED, SERVED), who=who(900), payer_ctl="RR1", dos=SERVED)
             .replace("~SVC*", "~MOA***MA130~SVC*", 1)], "20260410", *payer)


def test_the_remark_counts_wherever_it_stands_and_only_as_medicares(tmp_path, kind):
    """On the claim or on the line, it is Medicare's word that a new claim is needed. A commercial plan's refusal keeps its own window to dispute it."""
    for name, payer, act, medicares in (("medicare", RAIL, "correct_and_resubmit", True), ("anthem", ("ANTHEM", "ANTHM"), "review", False)):
        w = _world(tmp_path / name, kind)
        w.remit(usual(CODE, "150.00", "90.00", 400, n=6), "20260205")
        _said_on_the_claim(w, payer)
        w.run("r1", "2026-11-20")
        f = _item(w)
        assert (f["actionable"], f["appeal_deadline"] == "2027-03-10", "MA130" in f["deadline_basis"]) == (act, medicares, medicares), (name, f["deadline_basis"])


@pytest.mark.parametrize("first, category, cents", [(None, "denial_in_window", 9000), (("ANTHEM", "ANTHM"), "second_payer_denied", 5100)], ids=["alone", "after another insurer"])
def test_the_weekly_check_gives_a_returned_claim_its_year(tmp_path, first, category, cents, kind):
    """In November the 120 days of an appeal are long over and the claim is still work: the check says so with the list and without it."""
    w = _world(tmp_path, kind)
    _said_on_the_claim(w, RAIL, first=first)
    w.run("r1", "2026-11-20")
    seen = lambda lst: [(x["category"], int(x["cents"]), x["deadline"]) for x in sc.audit_lists(w.store.conn, lst, limit=100)]      # noqa: E731
    for lst, other in (("listed", "gap"), ("gap", "listed")):
        sc.self_audit(w.store.conn, today="2026-11-20", force=True)
        assert (seen(lst), seen(other), seen("past_window")) == ([(category, cents, "2027-03-10")], [], []), lst
        w.store.conn.execute("DELETE FROM findings")
        w.store.conn.commit()


# an answer under our claim number, misread ------------------------------------------------------------------------------------------
@pytest.mark.parametrize("said, own", [
    ("CBOO00900C024", "CB0000900C024"), ("CBOO009OOCO24", "CB0000900C024"), ("CB0000900CO24", "CB0000900C024"), ("CB000090IC024", "CB0000901C024"),
    ("FCBOO00900C024", "FCB0000900C024"), ("CB0000900C024", None), ("CB00DVS5BC024", None), ("CBOO009C024", None), ("OLD-CLAIM-OO1", None),
    ("cboo00900c024", None), ("", None), (None, None), ("IOOO00900C024", "IO0000900C024")])
def test_a_number_read_with_letters_for_digits_is_our_own(said, own):
    """The first two are letters of the number itself. Nothing is changed that would not be a number of ours."""
    assert codes.own_claim_number(said) == own


def _by_patient(dollars: float) -> list:
    return [patient_pay(dollars, CODE, posted=dt.date(2026, 4, 20), **OF)]


PATIENT_PAID = _by_patient(51.0)


def _in_ema(w: World, *more) -> None:
    """Anthem answered the visit under the practice's own number and put $51.00 on the deductible; EMA holds that claim, and what `more` posts of it."""
    ema_reports.ensure_schema(w.store.conn)
    w.remit([clm("CB0000900C017", "1", "150.00", "0", sv(CODE, "150.00", "0", 1, "CAS*PR*1*51.00~CAS*CO*45*99.00~", SERVED), who=who(900), payer_ctl="PA1", dos=SERVED)], "20260326")
    both = dict(primary=F.PAYERS["bcbs"], secondary="Railroad Medicare Test")
    rows = [charge(LINK, CODE, 150.0, status="Resolved/Other", **both, **OF), pay(LINK, f"TRACE{w.n:09d}", 0, CODE, posted=dt.date(2026, 3, 28), payer=F.PAYERS["bcbs"], **both, **OF),
            adj(LINK, "CO-45", 99.0, CODE, posted=dt.date(2026, 3, 28), contractual=True, payer=F.PAYERS["bcbs"], **both, **OF), *more]
    load(w.store, ema_ledger.Ledger.open(str(w.tmp / "ema_ledger.sqlite")), w.tmp, [*rows, later(posted=dt.date(2026, 6, 15))], None)


NUMBERS = pytest.mark.parametrize("pcn", (OURS, MISREAD), ids=("our number", "misread"))


@NUMBERS
@pytest.mark.parametrize("posted, state", [(PATIENT_PAID, "done"), ([], "work_now")], ids=("the patient paid", "open"))
def test_the_visit_decides_whatever_number_the_answer_carries(tmp_path, pcn, posted, state, kind):
    w = _world(tmp_path, kind)
    _returned(w, "on paper", pcn=pcn)
    _in_ema(w, *posted)
    w.run("r1", "2026-06-20")
    f = _item(w)
    assert (f["work_state"], f["patient_control_number"]) == (state, OURS), (f["state_rule"], f["state_basis"])


@pytest.mark.parametrize("why", list(WHY))
@pytest.mark.parametrize("dollars", (51.0, 80.0, 45.0, 0.0))
def test_what_the_first_insurer_left_the_patient_is_theirs_to_pay(tmp_path, dollars, why):
    """All of it paid: nothing is left for the second insurer, and nothing goes back. What they paid beyond it is a credit of its own. Less: the refusal is work."""
    w = _world(tmp_path)
    _returned(w, why)
    _in_ema(w, *(_by_patient(dollars) if dollars else []))
    w.run("r1", "2026-06-20")
    f = _item(w)
    credit = w.rows("signal = 'CREDIT_BALANCE' AND patient_control_number LIKE 'CB0000900%'")
    if dollars == 51.0:
        assert (f["work_state"], f["state_rule"], credit) == ("done", "moved_to_patient", []), (f["state_rule"], f["state_basis"])
        assert "That is what Anthem / BCBS left to them on Mar 26, 2026 ($51.00), so nothing is left for Railroad Medicare to pay" in f["state_basis"], f["state_basis"]
    elif dollars == 80.0:
        assert f["state_rule"] == "listed_under" and [abs(x["shortfall_cents"]) for x in credit] == [2900], (f["state_basis"], credit)
    else:
        assert (f["work_state"], credit) == ("work_now", []) and f["state_rule"] != "patient_paid_co", (f["state_rule"], f["state_basis"])


MOLES = "17110"                         # (a second service of the visit, billed at $140.00)


def _two_services(w: World, left: tuple, *, whole: bool) -> None:
    """Anthem put `left` of two services on the deductible (None: it never answered that one), and Medicare refused both: `whole`, as one claim."""
    n = lambda code, charge_, share: sv(code, charge_, "0", 1, f"CAS*PR*1*{share:.2f}~CAS*CO*45*{float(charge_) - share:.2f}~", SERVED)      # noqa: E731
    w.remit([clm("CB0000900C017", "1", "290.00", "0", "".join(n(c, ch, x) for (c, ch), x in zip(((CODE, "150.00"), (MOLES, "140.00")), left) if x), who=who(900),
                 payer_ctl="PA1", dos=SERVED)], "20260326")
    no = lambda code, charge_: sv(code, charge_, "0", 1, NOT_COVERED.replace("150.00", charge_) + "LQ*HE*MA130~", SERVED)      # noqa: E731
    w.remit([clm(OURS, "4" if whole else "1", "290.00", "0", no(CODE, "150.00") + no(MOLES, "140.00"), who=who(900), payer_ctl="RR1", dos=SERVED)], "20260410", *RAIL)


@pytest.mark.parametrize("whole", [False, True], ids=["line by line", "the whole claim"])
@pytest.mark.parametrize("left, paid, off, want", [
    ((51.0, 30.0), (51.0, 30.0), (0, 0), ("done", "done")), ((51.0, 30.0), (51.0, 0), (0, 0), ("done", "work_now")),
    ((51.0, 30.0), (51.0, 0), (0, 30.0), ("done", "work_now")), ((51.0, None), (51.0, 0), (0, 0), ("done", "work_now")),
    ((51.0, None), (51.0, 0), (0, 140.0), ("done", "work_now"))],
    ids=["both paid", "one paid", "one paid, the other written off", "one never answered", "one never answered and written off"])
def test_each_service_is_settled_by_its_own_share(tmp_path, left, paid, off, want, whole, kind):
    """The patient paid what the first insurer left them of a service: nothing is left of that one, whatever Medicare's own price is. A claim refused whole
    is settled only when every service is."""
    w = _world(tmp_path, kind)
    _two_services(w, left, whole=whole)
    ema_reports.ensure_schema(w.store.conn)
    both, rows, by = dict(primary=F.PAYERS["bcbs"], secondary="Railroad Medicare Test"), [], F.PAYERS["bcbs"]
    for code, full, share, cash, gone in zip((CODE, MOLES), (150.0, 140.0), left, paid, off):
        rows += [charge(LINK, code, full, status="Resolved/Other", **both, **OF)]
        if share:
            rows += [pay(LINK, f"TRACE{w.n - 1:09d}", 0, code, posted=dt.date(2026, 3, 28), payer=by, **both, **OF),
                     adj(LINK, "CO-45", full - share, code, posted=dt.date(2026, 3, 28), contractual=True, payer=by, **both, **OF)]
        rows += [patient_pay(cash, code, posted=dt.date(2026, 4, 20), **OF)] if cash else []
        if gone:            # (with the refusal's own check: nobody decided it)
            rows += [pay(LINK, f"TRACE{w.n:09d}", 0, code, posted=dt.date(2026, 4, 11), payer="Railroad Medicare Test", **both, **OF),
                     adj(LINK, "CO-96", gone, code, posted=dt.date(2026, 4, 11), contractual=True, payer="Railroad Medicare Test", **both, **OF)]
    load(w.store, ema_ledger.Ledger.open(str(w.tmp / "ema_ledger.sqlite")), w.tmp, [*rows, later(posted=dt.date(2026, 6, 15))], None)
    w.run("r1", "2026-06-20")
    got = {f["procedure_code"]: f["work_state"] for f in w.rows("substr(patient_control_number, 1, 9) = 'CB0000900' AND category = 'denial'")}
    assert got == ({None: "done" if want == ("done", "done") else "work_now"} if whole else dict(zip((CODE, MOLES), want)))


def test_the_page_says_how_the_payer_has_the_number(tmp_path, kind):
    """It is what the payer's portal finds the claim under."""
    w = _world(tmp_path, kind)
    _returned(w, "on paper", pcn=MISREAD)
    w.run("r1", "2026-06-20")
    f = _item(w)
    said = " ".join(r["text"] for r in story.explain(w.store.conn, f["finding_id"], today="2026-06-20")["story"]["rows"])
    assert f"the payer has the claim number as {MISREAD}, the letter O for a zero" in said


@NUMBERS
def test_a_paper_copy_of_a_paid_visit_is_no_work(tmp_path, pcn, kind):
    """Medicare paid the visit, and later refused a copy of the claim sent on paper."""
    w = _world(tmp_path, kind)
    w.remit([clm("CB0000900C017", "1", "150.00", "72.00", sv(CODE, "150.00", "72.00", 1, "CAS*CO*45*60.00~CAS*PR*2*18.00~", SERVED), who=who(900), payer_ctl="RR0", dos=SERVED)],
            "20260326", *RAIL)
    _returned(w, "on paper", on="20260601", pcn=pcn)
    w.run("r1", "2026-06-20")
    assert [f["work_state"] for f in w.rows("category = 'denial' AND substr(patient_control_number, 1, 9) = 'CB0000900'")] in ([], ["done"])


def test_a_number_like_it_that_we_sent_is_left_alone(tmp_path, kind):
    """Where the practice's own claim files hold such letters, they are no misreading."""
    w = _world(tmp_path, kind)
    _returned(w, "on paper", pcn=MISREAD)
    send(w.store, tmp_path, [clm837(MISREAD, [(CODE, 150.0, SERVED)], payer=RAIL)], "20260312")
    w.run("r1", "2026-06-20")
    f, = w.rows("category = 'denial'")
    assert f["patient_control_number"] == MISREAD


def test_the_numbers_are_put_right_once_and_whole(tmp_path, kind):
    """The claim, its lines, EMA's visit and line tied to it and the item people had: all under one number, the payer's reading kept beside whatever else
    was on file of the claim, and a second pass finds nothing."""
    w = _world(tmp_path, kind)
    _returned(w, "on paper", pcn=MISREAD)
    w.run("r1", "2026-06-20")
    c = w.store.conn
    ema_reports.ensure_schema(c)
    # (as an older version of the app left them, the item a person had begun to work included)
    c.execute("UPDATE claims SET patient_control_number = ?, other_refs = '{\"F8\": \"KEPT1\"}' WHERE payer_claim_control_number = 'RR1'", (MISREAD,))
    c.execute("UPDATE lines SET patient_control_number = ? WHERE patient_control_number = ?", (MISREAD, OURS))
    c.execute("UPDATE findings SET patient_control_number = ? WHERE patient_control_number = ?", (MISREAD, OURS))
    c.execute("INSERT INTO ema_link_map (link, bill, claim_id, method, votes, total, conflict, facility) VALUES (77, ?, ?, 'check', 1, 1, 0, 0)", (MISREAD[:9], MISREAD))
    c.execute("INSERT INTO ema_lines (link, svc, cpt, bill, claim_id) VALUES (77, '2026-03-10', ?, ?, ?)", (CODE, MISREAD[:9], MISREAD))
    c.commit()
    assert store.own_numbers(c) == 1 and store.own_numbers(c) == 0
    assert [tuple(r) for r in c.execute("SELECT patient_control_number, json_extract(other_refs, '$.CLP01') FROM claims WHERE payer_claim_control_number = 'RR1'")] == [(OURS, MISREAD)]
    assert not c.execute("SELECT 1 FROM lines WHERE patient_control_number = ?", (MISREAD,)).fetchone()
    assert [json.loads(r[0]) for r in c.execute("SELECT other_refs FROM claims WHERE payer_claim_control_number = 'RR1'")] == [{"F8": "KEPT1", "CLP01": MISREAD}]
    for table in ("ema_link_map", "ema_lines"):
        assert [tuple(r) for r in c.execute(f"SELECT bill, claim_id FROM {table}")] == [(OURS[:9], OURS)], table
    assert [r[0] for r in c.execute("SELECT patient_control_number FROM findings WHERE category = 'denial'")] == [OURS]


def test_find_a_claim_reads_the_letter_as_the_digit(tmp_path, kind):
    w = _world(tmp_path, kind)
    _returned(w, "on paper", pcn=MISREAD)
    w.run("r1", "2026-06-20")
    assert claim_numbers.typed(MISREAD) == OURS and claim_numbers.typed("CBOO") == "CB00"
    assert claim_numbers.starting_with(w.store.conn, claim_numbers.typed("CBOO009")) == [OURS]
