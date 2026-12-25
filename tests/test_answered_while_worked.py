"""
A service refused again while a person works its first refusal is on the list once.

25 Dec 2026: a biller marks a refused visit Sent (the appeal went out). Weeks later the payer refuses it again. The item they worked came back to
Work now ("the payer answered: work its answer"), and the new remittance made an item of its own for the same $150, so the list held $300 for one
visit, and would have for every appeal that was turned down. The person's item keeps the work and its history, so it stays; the new answer's own
item waits under it, unit for unit, and comes back by itself if that item leaves the lists.

Every claim, patient, payer and amount here is invented. Each test runs detection on the server's store file and on the compact in-memory
store the serverless cycle builds.
"""
from __future__ import annotations

import pytest

from remitwatch import actions, story
from tests.review3.r3helpers import clm, sv
from tests.test_expected_amounts import World, usual, who
from tests.test_the_appeal_ends_first import AETNA, KINDS, MEDICARE, PLAN, VISIT, _refused, after

DOS = "20260302"


def _answer(w: World, payer: tuple, n: int, lines: str, total: str = "260.00", ctl: str = "UH900B") -> None:
    """The payer's answer to the claim n days after its first one."""
    one = clm(VISIT, "1", total, "0.00", lines, who=who(900), payer_ctl=ctl, dos=DOS).replace("*0.00*12*", f"*0.00*{payer[1]}*", 1)
    w.remit([one], after(n).replace("-", ""), **payer[0])


def _mark(w: World, fid: str, status: str, n: int) -> None:
    actions.apply(w.store.conn, {"kind": "status", "finding_id": fid, "status": status, "reason": "The note does not support it", "actor": "Biller",
                                 "at": after(n) + "T15:00:00"})


def _items(w: World, code: str = "99215") -> dict[str, dict]:
    return {r["finding_id"]: r for r in w.rows("patient_control_number=? AND procedure_code=?", VISIT, code)}


CAS = {"97": "CAS*CO*97*260.00~", "16": "CAS*CO*16*260.00~LQ*HE*N822~"}


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("payer, carc", [(AETNA, "97"), (MEDICARE, "97"), (PLAN, "16")], ids=["Aetna", "Medicare", "a Medicaid plan"])
@pytest.mark.parametrize("status", ["appealed", "in_progress"])
def test_a_refusal_answered_again_while_worked_is_listed_once(tmp_path, kind, payer, carc, status):
    w = World(tmp_path, kind)
    _refused(w, payer, CAS[carc], mods="25")
    w.run(today=after(20))
    (mine, first), = _items(w).items()
    assert (first["work_state"], first["shortfall_cents"]) == ("work_now", 15000), first["state_basis"]
    _mark(w, mine, status, 21)
    _answer(w, payer, 50, sv("99215", "260.00", "0.00", 1, CAS[carc], DOS, mods="25"))
    for run, n in (("r2", 60), ("r3", 61)):                 # (and it stays so, run after run)
        w.run(run_id=run, today=after(n))
        now = _items(w)
        assert len(now) == 2 and (now[mine]["status"], now[mine]["work_state"], now[mine]["shortfall_cents"]) == (status, "work_now", 15000), (n, now[mine]["state_basis"])
        new, = (r for fid, r in now.items() if fid != mine)
        assert (new["work_state"], new["state_rule"], new["payment_date"]) == ("waiting", "listed_under", after(50)), (n, new["state_basis"])
        assert mine in new["state_basis"] and "which a person is working" in new["state_basis"], new["state_basis"]
        # the page of the person's item says what the newer answer was, and that it is worked there
        assert "its own item waits under this one" in now[mine]["hint"], now[mine]["hint"]
        page = story.explain(w.store.conn, mine, today=after(n))
        assert "May 26, 2026" in str(page), page
    w.store.close()


def _reversed_and_refused(w: World, payer: tuple, n: int, code: str, charge: str, carc: str, units: int = 1, mods: str = "") -> None:
    """One remittance takes the payer's first answer back (claim status 22, every amount negated) and refuses the service again."""
    cfi = payer[1]
    back = "".join(sv(code, f"-{charge}", "0.00", 1, f"CAS*CO*{carc}*-{charge}~", DOS, mods=mods) for _ in range(units))
    again = "".join(sv(code, charge, "0.00", 1, f"CAS*CO*{carc}*{charge}~", DOS, mods=mods) for _ in range(units))
    total = f"{float(charge) * units:.2f}"
    w.remit([clm(VISIT, "22", f"-{total}", "0.00", back, who=who(900), payer_ctl="UH900A", dos=DOS).replace("*0.00*12*", f"*0.00*{cfi}*", 1),
             clm(VISIT, "1", total, "0.00", again, who=who(900), payer_ctl="UH900B", dos=DOS).replace("*0.00*12*", f"*0.00*{cfi}*", 1)],
            after(n).replace("-", ""), **payer[0])


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("status", [None, "appealed", "in_progress"])
def test_a_refusal_the_payer_took_back_and_gave_again_is_listed_once_too(tmp_path, kind, status):
    """How an appeal is most often turned down: the payer reverses its first answer and prints the same refusal again."""
    w = World(tmp_path, kind)
    w.remit(usual("99215", "260.00", "150.00", 100, dos="20260202", payer_cfi="MB"), "20260216", **MEDICARE[0])
    _answer(w, MEDICARE, 0, sv("99215", "260.00", "0.00", 1, CAS["97"], DOS, mods="25"), ctl="UH900A")
    w.run(today=after(20))
    (mine, first), = _items(w).items()
    if status:
        _mark(w, mine, status, 21)
    _reversed_and_refused(w, MEDICARE, 50, "99215", "260.00", "97", mods="25")
    w.run(run_id="r2", today=after(60))
    now = _items(w)
    work = {fid for fid, r in now.items() if r["work_state"] == "work_now"}
    if not status:
        assert len(now) == len(work) == 1 and mine not in now, [(r["status"], r["state_rule"]) for r in now.values()]
        return w.store.close()
    assert work == {mine} and len(now) == 2, [(r["status"], r["work_state"], r["state_rule"], r["hint"]) for r in now.values()]
    new, = (r for fid, r in now.items() if fid != mine)
    assert (new["work_state"], new["state_rule"], new["payment_date"]) == ("waiting", "listed_under", after(50)), new["state_basis"]
    assert mine in new["state_basis"] and "its own item waits under this one" in now[mine]["hint"], (new["state_basis"], now[mine]["hint"])
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("how", ["refused again", "taken back and refused again"])
@pytest.mark.parametrize("fax", [False, True], ids=["only a note", "a note and a fax being prepared"])
def test_a_note_alone_leaves_the_newest_answer_as_the_one_to_work(tmp_path, kind, how, fax):
    """A biller wrote a note and nothing more. The newest answer has the day and the reason to work, so it stays, and the item with the note
    waits under it, never lost. A fax being prepared for the older item is work, so that one stays."""
    w = World(tmp_path, kind)
    w.remit(usual("99215", "260.00", "150.00", 100, dos="20260202", payer_cfi="MB"), "20260216", **MEDICARE[0])
    _answer(w, MEDICARE, 0, sv("99215", "260.00", "0.00", 1, CAS["97"], DOS, mods="25"), ctl="UH900A")
    w.run(today=after(20))
    mine, = _items(w)
    w.store.conn.execute("UPDATE findings SET notes = 'Called the payer' WHERE finding_id = ?", (mine,))
    if fax:
        w.store.conn.execute("INSERT INTO meta (key, value) VALUES (?, '{}')", (f"fax:prep:{mine}",))
    w.store.conn.commit()
    if how == "refused again":
        _answer(w, MEDICARE, 50, sv("99215", "260.00", "0.00", 1, CAS["97"], DOS, mods="25"))
    else:
        _reversed_and_refused(w, MEDICARE, 50, "99215", "260.00", "97", mods="25")
    for run, n in (("r2", 60), ("r3", 61)):
        w.run(run_id=run, today=after(n))
        now = _items(w)
        new, = (r for fid, r in now.items() if fid != mine)
        stays, waits = (now[mine], new) if fax else (new, now[mine])
        assert (stays["work_state"], waits["work_state"], waits["state_rule"]) == ("work_now", "waiting", "listed_under"), (stays["state_basis"], waits["state_basis"])
        assert stays["finding_id"] in waits["state_basis"], waits["state_basis"]
        said = "its own item waits under this one" if fax else "the new answer's own item is the one to work"
        assert said in now[mine]["hint"] and now[mine]["notes"] == "Called the payer", now[mine]["hint"]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("worked", [1, 2])
def test_two_services_taken_back_and_refused_again_stay_two(tmp_path, kind, worked):
    w = World(tmp_path, kind)
    w.remit(usual("88305", "200.00", "70.00", 100, dos="20260202"), "20260216", **AETNA[0])
    _answer(w, AETNA, 0, sv("88305", "200.00", "0.00", 1, "CAS*CO*197*200.00~", DOS) * 2, "400.00", "UH900A")
    w.run(today=after(20))
    mine = set(sorted(_items(w, "88305"))[:worked])
    for fid in mine:
        _mark(w, fid, "appealed", 21)
    _reversed_and_refused(w, AETNA, 50, "88305", "200.00", "197", units=2)
    w.run(run_id="r2", today=after(60))
    now = _items(w, "88305")
    work = {fid: r for fid, r in now.items() if r["work_state"] == "work_now"}
    assert len(work) == 2 and mine <= set(work), [(fid[:4], r["status"], r["work_state"], r["state_rule"], r["payment_date"]) for fid, r in now.items()]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("worked", [(0,), (1,), (0, 1)], ids=["one of the two worked", "the other one worked", "both worked"])
def test_two_lesions_refused_twice_stay_two_whoever_works_them(tmp_path, kind, worked):
    """One unit for each item a person works, never the whole answer: the second lesion is worth half, and stays so."""
    w = World(tmp_path, kind)
    price = usual("99215", "260.00", "150.00", 100, dos="20260202") + usual("17110", "200.00", "120.00", 200, dos="20260202")
    w.remit(price, "20260216", **AETNA[0])
    two = sv("17110", "200.00", "0.00", 1, "CAS*CO*97*200.00~", DOS) + sv("17110", "200.00", "0.00", 1, "CAS*CO*97*200.00~", DOS)
    _answer(w, AETNA, 0, two, "400.00", "UH900A")
    w.run(today=after(20))
    first = _items(w, "17110")
    assert sorted(r["shortfall_cents"] for r in first.values()) == [6000, 12000]
    mine = {sorted(first, key=lambda x: first[x]["shortfall_cents"])[i] for i in worked}
    for fid in mine:
        _mark(w, fid, "appealed", 21)
    _answer(w, AETNA, 50, two, "400.00")
    w.run(run_id="r2", today=after(60))
    now = _items(w, "17110")
    work = [r for r in now.values() if r["work_state"] == "work_now"]
    assert sorted(r["shortfall_cents"] for r in work) == [6000, 12000], [(r["status"], r["work_state"], r["state_rule"], r["payment_date"], r["shortfall_cents"]) for r in now.values()]
    assert {r["finding_id"] for r in work} >= mine
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_two_equal_services_both_worked_hold_one_new_answer_each(tmp_path, kind):
    """Two slides of one price, both appealed, both refused again: each item holds one of the two new ones, never both the same."""
    w = World(tmp_path, kind)
    w.remit(usual("88305", "200.00", "70.00", 100, dos="20260202"), "20260216", **AETNA[0])
    two = sv("88305", "200.00", "0.00", 1, "CAS*CO*197*200.00~", DOS) + sv("88305", "200.00", "0.00", 1, "CAS*CO*197*200.00~", DOS)
    _answer(w, AETNA, 0, two, "400.00", "UH900A")
    w.run(today=after(20))
    mine = set(_items(w, "88305"))
    assert len(mine) == 2, mine
    for fid in mine:
        _mark(w, fid, "appealed", 21)
    _answer(w, AETNA, 50, two, "400.00")
    w.run(run_id="r2", today=after(60))
    now = _items(w, "88305")
    assert {fid for fid, r in now.items() if r["work_state"] == "work_now"} == mine, [(r["status"], r["work_state"], r["state_rule"]) for r in now.values()]
    waiting = [r for fid, r in now.items() if fid not in mine]
    assert len(waiting) == 2 and {fid for fid in mine if any(fid in r["state_basis"] for r in waiting)} == mine, [r["state_basis"] for r in waiting]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_new_answer_a_person_works_too_is_never_said_to_wait(tmp_path, kind):
    """Both items worked by a person: each stays as they left it, and the older one's page sends them to the newer answer."""
    w = World(tmp_path, kind)
    _refused(w, MEDICARE, CAS["97"], mods="25")
    w.run(today=after(20))
    mine, = _items(w)
    _mark(w, mine, "appealed", 21)
    _answer(w, MEDICARE, 50, sv("99215", "260.00", "0.00", 1, CAS["97"], DOS, mods="25"))
    w.run(run_id="r2", today=after(52))
    new, = set(_items(w)) - {mine}
    _mark(w, new, "in_progress", 53)
    w.run(run_id="r3", today=after(60))
    now = _items(w)
    assert (now[new]["status"], now[new]["work_state"], now[new]["state_rule"]) == ("in_progress", "work_now", "person_started"), now[new]["state_basis"]
    assert "waits under this one" not in now[mine]["hint"] and "carry the work over to that answer" in now[mine]["hint"], now[mine]["hint"]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("day, state", [(55, "waiting"), (30, "work_now")], ids=["let go after the new answer", "let go before it"])
def test_a_refusal_let_go_after_the_new_answer_is_not_asked_about_again(tmp_path, kind, day, state):
    """What a person decided with the new answer in hand covers it. A decision made before it was about the money open then."""
    w = World(tmp_path, kind)
    _refused(w, MEDICARE, CAS["97"], mods="25")
    w.run(today=after(20))
    mine, = _items(w)
    _mark(w, mine, "appealed", 21)
    if day < 50:
        _mark(w, mine, "dismissed", day)
    _answer(w, MEDICARE, 50, sv("99215", "260.00", "0.00", 1, CAS["97"], DOS, mods="25"))
    w.run(run_id="r2", today=after(52))
    if day > 50:
        _mark(w, mine, "dismissed", day)
    w.run(run_id="r3", today=after(60))
    now = _items(w)
    new, = (r for fid, r in now.items() if fid != mine)
    assert new["work_state"] == state, (new["state_rule"], new["state_basis"])
    # (and the item they let go says so only where it is true)
    assert ("its own item waits under this one" in now[mine]["hint"]) == (state == "waiting"), now[mine]["hint"]
    w.store.close()


# ------------------------------------------------------------------------------------------------------------- a whole claim refused
def _whole(w: World, n: int, lines: bool, extra: str = "", payer: tuple = MEDICARE) -> None:
    """The payer's refusal of the whole claim (one reason for the claim, none on its lines) n days after its first answer."""
    on = (sv("99215", "260.00", "0.00", 1, "", DOS) + sv("17110", "200.00", "0.00", 1, "", DOS) + extra) if lines else ""
    total = "560.00" if extra else "460.00"
    one = clm(VISIT, "4", total, "0.00", on, who=who(900), payer_ctl=f"UH900N{n}", dos=DOS, claim_cas=f"CAS*CO*16*{total}~")
    w.remit([one.replace("*0.00*12*", f"*0.00*{payer[1]}*", 1)], after(n).replace("-", ""), **payer[0])


def _claim_items(w: World) -> dict[str, dict]:
    got = {r["finding_id"]: r for r in w.rows("patient_control_number=?", VISIT)}
    assert {r["signal"] for r in got.values()} == {"CLAIM_DENIED_UNPAID"}, got
    return got


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("lines", [True, False], ids=["with its lines", "claim level only"])
@pytest.mark.parametrize("status, day", [("appealed", 21), ("in_progress", 21), ("dismissed", 55), ("dismissed", 30)],
                         ids=["sent", "started", "let go since", "let go before"])
def test_a_whole_claim_refused_again_while_worked_is_listed_once(tmp_path, kind, lines, status, day):
    w = World(tmp_path, kind)
    w.remit(usual("99215", "260.00", "150.00", 100, dos="20260202", payer_cfi="MB") + usual("17110", "200.00", "120.00", 200, dos="20260202", payer_cfi="MB"),
            "20260216", **MEDICARE[0])
    _whole(w, 0, lines)
    w.run(today=after(20))
    (mine, first), = _claim_items(w).items()
    assert (first["work_state"], first["shortfall_cents"]) == ("work_now", 27000 if lines else None), first["state_basis"]
    _mark(w, mine, "in_progress", 21)
    if day <= 50:
        _mark(w, mine, status, day)
    _whole(w, 50, lines)
    w.run(run_id="r2", today=after(52))
    if day > 50:
        _mark(w, mine, status, day)
    w.run(run_id="r3", today=after(60))
    now = _claim_items(w)
    new, = (r for fid, r in now.items() if fid != mine)
    assert now[mine]["work_state"] == ("accepted" if status == "dismissed" else "work_now"), now[mine]["state_basis"]
    if day == 30:                                           # (a decision made before the new answer was about the money open then)
        assert (new["work_state"], new["payment_date"]) == ("work_now", after(50)), new["state_basis"]
        return w.store.close()
    assert (new["work_state"], new["state_rule"], new["payment_date"]) == ("waiting", "listed_under", after(50)), new["state_basis"]
    assert mine in new["state_basis"], new["state_basis"]
    if day == 21:                                           # refused a third time: still one row, the person's
        _whole(w, 80, lines)
        w.run(run_id="r4", today=after(90))
        now = _claim_items(w)
        assert {fid for fid, r in now.items() if r["work_state"] == "work_now"} == {mine}, [(r["state_rule"], r["state_basis"]) for r in now.values()]
        assert all(mine in r["state_basis"] for fid, r in now.items() if fid != mine), [r["state_basis"] for r in now.values()]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_another_payers_refusal_of_the_claim_does_not_wait_under_the_one_worked(tmp_path, kind):
    """The claim went to another insurer since: its refusal has its own window and its own answer, so both stay on the list."""
    w = World(tmp_path, kind)
    w.remit(usual("99215", "260.00", "150.00", 100, dos="20260202", payer_cfi="MB") + usual("17110", "200.00", "120.00", 200, dos="20260202", payer_cfi="MB"),
            "20260216", **MEDICARE[0])
    _whole(w, 0, True)
    w.run(today=after(20))
    mine, = _claim_items(w)
    _mark(w, mine, "appealed", 21)
    _whole(w, 50, True, payer=AETNA)
    w.run(run_id="r2", today=after(60))
    now = _claim_items(w)
    new, = (r for fid, r in now.items() if fid != mine)
    # (the request to the first insurer still waits for its answer)
    assert (new["work_state"], new["state_rule"], now[mine]["state_rule"]) == ("work_now", "open", "work_waiting"), (new["state_basis"], now[mine]["state_basis"])
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_newer_refusal_of_more_lines_is_listed_beside_the_one_worked(tmp_path, kind):
    """The claim went out again with one more service: that service's money is on no other item, so nothing waits."""
    w = World(tmp_path, kind)
    w.remit(usual("99215", "260.00", "150.00", 100, dos="20260202", payer_cfi="MB") + usual("17110", "200.00", "120.00", 200, dos="20260202", payer_cfi="MB")
            + usual("11102", "100.00", "80.00", 300, dos="20260202", payer_cfi="MB"), "20260216", **MEDICARE[0])
    _whole(w, 0, True)
    w.run(today=after(20))
    mine, = _claim_items(w)
    _mark(w, mine, "appealed", 21)
    _whole(w, 50, True, extra=sv("11102", "100.00", "0.00", 1, "", DOS))
    w.run(run_id="r2", today=after(60))
    now = _claim_items(w)
    assert len(now) == 2 and {r["work_state"] for r in now.values()} == {"work_now"}, [(r["state_rule"], r["state_basis"]) for r in now.values()]
    w.store.close()
