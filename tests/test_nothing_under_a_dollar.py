"""Nothing under a dollar is on a list, whatever the item (the owner's decision of 22 Dec 2026: every dollar is listed, "chasing even $1
is worth it"; less than a dollar is rounding).

The rules held a dollar against what the payer refused, and an item asks for less than that at times: a drug charged $1.50 and refused
whole is worth the payer's usual 90 cents, and a biller was handed 90 cents to appeal. Every item is held to the dollar by what it asks
for now, once its state and its size are settled. What is held here:

- each kind of item, on both kinds of store: from $1.00 it is listed, under it it is counted with its cents (under_a_dollar);
- one an earlier release listed leaves by that name: the self-check does not put it back, and the decision log says why;
- a person's own item stays, theirs by a note, a status, a fax, a call or a bill they wrote in its history or a status set back to
  To do, whichever id its line has now;
- one that is settled, one whose amount nobody knows and one that carries another item's dollars stay as they are;
- the weekly check does not ask for the cents the lists leave out.

Everything here is invented: payers' amounts, claim ids, patients, member numbers."""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import detect  # noqa: E402
from remitwatch import selfcheck as sc  # noqa: E402
from tests.test_sizes_and_rates import World, clean, clm, denied, kind, sv  # noqa: E402,F401

TODAY = "2026-05-20"


def usual_drug(w, usual="0.90"):
    """The payer allows this drug `usual` a unit (thirty lines)."""
    w.remit(clean(100, 30, "J1100", "1.50", usual), "20260301")


def small_drug(w, usual="0.90"):
    """The payer allows a drug `usual`; one claim of it, charged $1.50, is refused whole."""
    usual_drug(w, usual)
    w.remit([denied(901, "J1100", "1.50")], "20260415")


def counts(det) -> tuple:
    return det.ema_counts["under_a_dollar"], det.ema_counts["under_a_dollar_cents"]


@pytest.mark.parametrize("usual,cents", [("0.90", 90), ("0.99", 99), ("1.00", 100), ("1.10", 110)])
def test_an_item_is_listed_from_a_dollar_of_what_it_asks_for(tmp_path, kind, usual, cents):  # noqa: F811
    """Charged $1.50 and refused whole. It is worth the payer's usual payment: at 90 cents it was on Work now."""
    w = World(tmp_path, kind)
    small_drug(w, usual)
    det = w.run(TODAY)
    listed = cents >= 100
    assert [(f["signal"], f["shortfall_cents"], f["work_state"]) for f in w.rows()] == \
        ([("DENIED_MISSING_INFO", cents, "work_now")] if listed else [])
    assert counts(det) == ((0, 0) if listed else (1, cents))
    # the run's own figures say the same: how many items it made, and of which kind
    (n, made), = [tuple(r) for r in w.store.conn.execute("SELECT findings, summary FROM detection_runs")]
    assert (n, json.loads(made)) == ((1, {"DENIED_MISSING_INFO": 1}) if listed else (0, {}))
    assert det.ema_counts["state_work_now"] == (1 if listed else 0)
    kept = json.loads(w.store.conn.execute("SELECT value FROM meta WHERE key = 'ema:wiring'").fetchone()[0])["counts"]
    assert (kept.get("under_a_dollar", 0), kept.get("under_a_dollar_cents", 0)) == counts(det)      # on record with the run
    w.store.close()


def as_item(monkeypatch, signal, category, cents):
    """The run's one item becomes one of another kind that asks for `cents`, as a rule of that kind would have made it."""
    def remade(self):
        for f in self.findings.values():
            f.update(signal=signal, category=category, shortfall_cents=cents, expected_cents=cents)
    monkeypatch.setattr(detect.Detector, "hook_fold", remade)


@pytest.mark.parametrize("signal,category", [
    ("DENIED_AUTH", "denial"), ("CLAIM_DENIED_UNPAID", "denial"), ("EMA_DENIED", "denial"), ("BUNDLED_CHECK", "bundling"),
    ("CODE_CHANGED", "downcoding"), ("UNDERPAID_VS_OWN_RATE", "underpayment"), ("MPPR_EXCESS", "underpayment"),
    ("BUNDLED_IN_PART", "underpayment"), ("SECOND_RATE", "underpayment"), ("REJECTED_PRE_PAYER", "denial"), ("NOT_SENT", "denial"),
    ("SECONDARY_NOT_BILLED", "denial"), ("TAKEBACK", "takeback"), ("FEE_SKIM", "fee"), ("CREDIT_BALANCE", "credit"),
    ("REMIT_NOT_POSTED", "posting"), ("OLD_FEE_SCHEDULE", "underpayment")])
def test_the_dollar_holds_for_every_kind_of_item(tmp_path, kind, monkeypatch, signal, category):  # noqa: F811
    """A rule that finds 99 cents to ask for lists nothing, whichever rule it is; at a dollar its item is listed."""
    w = World(tmp_path, kind)
    small_drug(w, "1.10")
    as_item(monkeypatch, signal, category, 100)
    det = w.run(TODAY)
    (f,) = w.rows()
    assert (f["signal"], f["shortfall_cents"], f["work_state"] in ("work_now", "waiting"), counts(det)) == (signal, 100, True, (0, 0)), f
    as_item(monkeypatch, signal, category, 99)
    det = w.run(TODAY)
    assert (w.rows(), counts(det)) == ([], (1, 99))
    w.store.close()


def listed_before(w, monkeypatch, usual="0.90"):
    """The 90 cents as an earlier release listed them, before anything was held to the dollar by what it asks for."""
    with monkeypatch.context() as m:
        m.setattr(detect, "ITEM_MIN_CENTS", 1)
        small_drug(w, usual)
        w.run(TODAY)
    (f,) = w.rows()
    assert (f["shortfall_cents"], f["work_state"]) == (90, "work_now")
    return f["finding_id"]


def test_one_an_earlier_release_listed_leaves_by_name(tmp_path, kind, monkeypatch):  # noqa: F811
    """Nobody touched it: it leaves the list, the self-check reads why and puts nothing back, and the decision log names the rule."""
    w = World(tmp_path, kind)
    fid = listed_before(w, monkeypatch)
    det = w.run(TODAY)
    assert (w.rows(), counts(det), det.retired.get(fid)) == ([], (1, 90), "under_a_dollar")
    van = next(c for c in det.selfcheck["checks"] if c["id"] == "vanished")
    assert (van["status"], det.selfcheck["kept"]) == ("ok", 0), van
    logged = [tuple(r) for r in w.store.conn.execute("SELECT kind, rule FROM item_decisions WHERE finding_id = ? ORDER BY rowid", (fid,))]
    assert logged[-1] == ("gone", "detect:under_a_dollar"), logged
    w.store.close()


def test_the_older_ids_it_stands_for_leave_with_it(tmp_path, kind, monkeypatch):  # noqa: F811
    """The item an earlier run listed is folded into another of this run, which asks for 90 cents and is not listed: both left by that
    name, so the self-check does not put the older one back as lost."""
    w = World(tmp_path, kind)
    old = listed_before(w, monkeypatch)

    def folded(self):
        f = self.findings.pop(old)
        new = dict(f, finding_id="f" * 24, line_key=None, claim_key=None, patient_control_number=None)
        self.findings[new["finding_id"]] = new
        self._fold_into(new["finding_id"], old, "review_replaced", "invented: listed under a newer id", signal=f["signal"], gone_item=f)
    monkeypatch.setattr(detect.Detector, "hook_fold", folded)
    det = w.run(TODAY)
    assert (w.rows(), counts(det), det.retired.get(old), det.selfcheck["kept"]) == ([], (1, 90), "under_a_dollar", 0)
    w.store.close()


@pytest.mark.parametrize("did", ["note", "note_of_an_older_release", "started", "sent", "back_to_do", "let_go", "faxed", "asked", "billed", "outcome"])
def test_a_persons_own_item_stays(tmp_path, kind, monkeypatch, did):  # noqa: F811
    """A biller is on it, or decided it: it stays with their word on it, whatever it asks for (a note kept with no line in the item's
    history too, as an older release kept it)."""
    w = World(tmp_path, kind)
    fid = listed_before(w, monkeypatch)
    person_does(w, fid, did)
    det = w.run(TODAY)
    (f,) = w.rows()
    want = {"started": "in_progress", "sent": "appealed", "let_go": "dismissed"}.get(did, "open")
    assert (f["finding_id"], f["status"], f["shortfall_cents"], counts(det)) == (fid, want, 90, (0, 0))
    assert f["notes"] == ("called, waiting" if did.startswith("note") else None)
    w.store.close()


def person_does(w, fid, did):
    from remitwatch import actions
    at = "2026-05-20T15:00:00+00:00"
    if did == "faxed":
        actions.ensure_fax_tables(w.store.conn)
        w.store.conn.execute("INSERT INTO faxes (fax_key, direction, status, finding_id, created_at) VALUES ('fx-1', 'out', 'sent', ?, ?)", (fid, at))
    if did in ("asked", "billed", "outcome"):       # work written in its history that changes no status (api.finding_event)
        assert actions.apply(w.store.conn, {"kind": "event", "finding_id": fid, "event": did, "note": "Asked the payer: in process",
                                            "actor": "A biller", "at": at})
    if did == "note_of_an_older_release":
        w.store.conn.execute("UPDATE findings SET notes = 'called, waiting' WHERE finding_id = ?", (fid,))
    for status in {"note": ["open"], "started": ["in_progress"], "sent": ["appealed"], "back_to_do": ["in_progress", "open"],
                   "let_go": ["dismissed"]}.get(did, []):
        assert actions.apply(w.store.conn, {"kind": "status", "finding_id": fid, "status": status, "actor": "A biller", "at": at,
                                            "notes": "called, waiting" if did == "note" else None})
    w.store.conn.commit()


@pytest.mark.parametrize("did", ["note", "sent", "faxed"])
def test_a_persons_work_keeps_the_item_its_line_has_now(tmp_path, kind, monkeypatch, did):  # noqa: F811
    """The line's signal changed since (and so its item's id): the work moves to the new one, which stays for it."""
    w = World(tmp_path, kind)
    old = listed_before(w, monkeypatch)
    person_does(w, old, did)

    def renamed(self):
        f = self.findings.pop(old)
        f.update(finding_id=detect._fid("DENIED_CODING", f["line_key"]), signal="DENIED_CODING")
        self.findings[f["finding_id"]] = f
    monkeypatch.setattr(detect.Detector, "hook_fold", renamed)
    det = w.run(TODAY)
    (f,) = w.rows()
    assert (f["signal"], f["shortfall_cents"], f["status"], counts(det)) == \
        ("DENIED_CODING", 90, "appealed" if did == "sent" else "open", (0, 0))
    w.store.close()


def test_one_the_payer_paid_since_keeps_its_record(tmp_path, kind, monkeypatch):  # noqa: F811
    """It asks for nothing any more: its 90 cents stay with the money recovered."""
    w = World(tmp_path, kind)
    fid = listed_before(w, monkeypatch)
    w.remit([clm("CB0000901C017", "1", "1.50", "0.90", sv("J1100", "1.50", "0.90", "0.90", cas="CAS*CO*45*0.60~"), i=901)], "20260505")
    det = w.run(TODAY)
    (f,) = w.rows()
    assert (f["finding_id"], f["status"], f["work_state"], f["recovered_cents"], counts(det)) == (fid, "resolved", "done", 90, (0, 0))
    w.store.close()


@pytest.mark.parametrize("usual,units,charge,whole_claim,left", [
    ("0.60", "10", "15.00", False, [600]), ("0.60", "10", "15.00", True, [600]), ("0.50", "2", "3.00", False, [100]),
    ("0.60", "30", "45.00", False, [1800]), ("0.45", "2", "3.00", False, []), ("0.45", "2", "3.00", True, []), ("0.60", "1", "1.50", False, []),
    ("0.60", "2.5", "4.00", False, [60])])
def test_a_drug_of_many_units_is_no_rounding_for_the_price_of_one(tmp_path, kind, usual, units, charge, whole_claim, left):  # noqa: F811
    """A denied drug was sized at the payer's price for one unit whatever the line billed. Ten units paid 60 cents each are $6.00 the payer
    owes, and the item left the lists as 60 cents of rounding. Every whole dose counts now (Detector.billed_units); a part of one is still
    sized as one, and stays where all it billed comes to a dollar."""
    w = World(tmp_path, kind)
    usual_drug(w, usual)
    w.remit([clm("CB0000901C017", "4", charge, "0.00", sv("J1100", charge, "0.00", None, units), i=901) if whole_claim else
             denied(901, "J1100", charge, units=units)], "20260415")
    det = w.run(TODAY)
    assert [r["shortfall_cents"] for r in w.rows()] == left
    assert counts(det) == ((0, 0) if left else (1, int(round(float(usual) * float(units) * 100))))
    w.store.close()


def test_a_short_payment_is_its_whole_line_already(tmp_path, kind):  # noqa: F811
    """What a payment falls short by is the whole line's, however many units it billed: 80 cents stay 80 cents. So does what the payer put
    on the patient at less than its price (nothing paid, and no denial), and no line is worth more than it billed."""
    w = World(tmp_path, kind)
    det = detect.Detector(w.store, run_id="r", today=TODAY)
    det.lines = [{"line_key": "l1", "claim_key": "c1", "procedure_code": "J1100", "paid_units": 2.5, "charge_cents": 1500}]
    row = {"finding_id": "x", "status": "open", "work_state": "work_now", "shortfall_cents": 80, "evidence": "{}", "line_key": "l1", "claim_key": "c1"}
    for more, gone in (({"category": "underpayment", "paid_cents": 520}, {"x"}), ({"category": "bundling", "paid_cents": 520}, {"x"}),
                       ({"category": "underpayment", "paid_cents": 0}, {"x"}),
                       ({"category": "denial", "paid_cents": 0}, set()), ({"category": "bundling", "paid_cents": None}, set())):
        assert det._let_go_under_a_dollar([dict(row, **more)], set()) == gone, more
    det.lines[0]["charge_cents"] = 90
    assert det._let_go_under_a_dollar([dict(row, category="denial", paid_cents=0)], set()) == {"x"}
    w.store.close()


def test_an_item_nobody_can_size_stays(tmp_path, kind):  # noqa: F811
    """The payer never paid this code: what the item asks for is not known, and it is work to find out."""
    w = World(tmp_path, kind)
    w.remit([denied(901, "J1100", "1.50")], "20260415")
    det = w.run(TODAY)
    (f,) = w.rows()
    assert (f["signal"], f["shortfall_cents"] or 0, counts(det)) == ("DENIED_MISSING_INFO", 0, (0, 0)), f
    w.store.close()


@pytest.mark.parametrize("line", [("unhidden", "A biller", None), ("undone", "A biller", None), ("undo", "A biller", None),
                                  ("not_applied", "A biller", None), ("signal_changed", "system", None), ("asked", "", None)])
def test_a_line_that_is_nobodys_work_keeps_nothing(tmp_path, kind, monkeypatch, line):  # noqa: F811
    """A hide rule somebody took away opened every item it had hidden, a press was undone or came too late, a run moved the item."""
    w = World(tmp_path, kind)
    fid = listed_before(w, monkeypatch)
    w.store.conn.execute("INSERT INTO finding_events (finding_id, at, kind, from_status, to_status, actor, note) VALUES (?,?,?,'open','open',?,?)",
                         (fid, "2026-05-10T15:00:00+00:00", *line))
    w.store.conn.commit()
    assert (counts(w.run(TODAY)), w.rows()) == ((1, 90), [])
    w.store.close()


def test_one_a_run_closed_and_opened_again_is_nobodys_work(tmp_path, kind, monkeypatch):  # noqa: F811
    """The payer paid the 90 cents, then its remittance was replaced by one without them. The runs moved the item, no person did."""
    w = World(tmp_path, kind)
    fid = listed_before(w, monkeypatch)
    w.remit([clm("CB0000901C017", "1", "1.50", "0.90", sv("J1100", "1.50", "0.90", "0.90", cas="CAS*CO*45*0.60~"), i=901)], "20260505")
    w.run(TODAY)
    assert w.rows()[0]["status"] == "resolved"
    w.store.conn.execute("UPDATE transactions SET superseded = 1 WHERE transaction_key IN (SELECT transaction_key FROM lines WHERE paid_cents = 90 "
                         "AND patient_control_number = 'CB0000901C017')")
    w.store.conn.commit()
    det = w.run(TODAY)
    said = [r[0] for r in w.store.conn.execute("SELECT kind FROM finding_events WHERE finding_id = ? ORDER BY id", (fid,))]
    assert (said, w.rows(), counts(det)) == (["paid_on_later_remit", "reopened"], [], (1, 90))
    w.store.close()


@pytest.mark.parametrize("other,left,let_go", [(5000, ["lead", "other"], 0), (80, [], 170)])
def test_one_that_carries_another_items_dollars_stays(tmp_path, kind, other, left, let_go):  # noqa: F811
    """An item can be listed under another that holds the same money. Without the one of 90 cents, $50.00 would wait under nothing."""
    w = World(tmp_path, kind)
    det = detect.Detector(w.store, run_id="r", today=TODAY)
    rows = [{"finding_id": x, "status": "open", "work_state": st, "shortfall_cents": c, "evidence": "{}"}
            for x, st, c in (("lead", "work_now", 90), ("other", "waiting", other))]
    det._waits_under = {"other": "lead"}
    gone = det._let_go_under_a_dollar(rows, set())
    assert ([r["finding_id"] for r in rows if r["finding_id"] not in gone], det.ema_counts["under_a_dollar_cents"]) == (left, let_go)
    w.store.close()


def test_the_save_knows_which_item_carries_anothers_money(tmp_path, kind):  # noqa: F811
    """The takeback of a payment waits under the short payment a person was working on the same line."""
    from tests import test_taken_back_listed_once as other
    w, who = other.World(tmp_path, kind), other.ANTHEM
    other.usual(w, who)
    w.remit([other.paid(other.PCN, "100.00", who, "CTLA")], "20260520", **who)
    (short,) = other.items(w, "2026-05-30")
    other.start(w, short["finding_id"], "2026-05-31")
    w.remit([other.back(other.PCN, "100.00", who, "CTLA")], "20260610", **who)
    det = detect.Detector(w.store, run_id="r", today="2026-06-20")
    det.run()
    (tb,) = w.rows("signal = 'TAKEBACK'")
    assert det._waits_under == {tb["finding_id"]: short["finding_id"]}
    w.store.close()


def test_one_kept_on_file_off_the_lists_stays_there(tmp_path, kind):  # noqa: F811
    """An older review stays on file while a listed one names it: it is on no list already, and work recorded for it lands on it."""
    w = World(tmp_path, kind)
    det = detect.Detector(w.store, run_id="r", today=TODAY)
    row = {"finding_id": "old", "status": "open", "work_state": "work_now", "shortfall_cents": 90, "evidence": "{}", "stale": 1}
    assert (det._let_go_under_a_dollar([row], set()), counts(det)) == (set(), (0, 0))
    w.store.close()


def _checked(w):
    a = sc.self_audit(w.store.conn, today=TODAY, force=True, why="weekly")
    lines = {lst: [x["cents"] for x in sc.audit_lists(w.store.conn, lst, limit=100)] for lst in ("gap", "listed")}
    said = next(x for x in sc.money_table(w.store.conn, TODAY)["latest"]["rows"] if x["key"] == "denials")["notes"]
    return a, lines, " ".join(said)


@pytest.mark.parametrize("usual,gap,listed", [("0.90", [], []), ("1.00", [], [100])])
def test_the_weekly_check_leaves_out_what_the_lists_leave_out(tmp_path, kind, usual, gap, listed):  # noqa: F811
    """The check called the 90 cents money no list holds, a miss of the lists every week. It counts them apart, with their cents."""
    w = World(tmp_path, kind)
    small_drug(w, usual)
    w.run(TODAY)
    a, lines, said = _checked(w)
    assert lines == {"gap": gap, "listed": listed}, lines
    row = a["rows"]["denials"]
    small = usual == "0.90"
    assert (row["under_a_dollar_n"], row["under_a_dollar_cents"]) == ((1, 90) if small else (0, 0))
    assert ("less than $1" in said) is small, said
    w.store.close()


def test_the_weekly_check_keeps_a_small_line_a_person_works(tmp_path, kind, monkeypatch):  # noqa: F811
    w = World(tmp_path, kind)
    person_does(w, listed_before(w, monkeypatch), "started")
    w.run(TODAY)
    a, lines, _said = _checked(w)
    assert (lines, a["rows"]["denials"]["under_a_dollar_n"]) == ({"gap": [], "listed": [90]}, 0)
    w.store.close()
