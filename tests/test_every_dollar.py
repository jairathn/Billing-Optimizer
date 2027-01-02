"""
Every dollar on the remittances, in one named place (remitwatch/every_dollar.py; plans/progress/every-dollar.md).

The pass starts from the raw rows, so its tests write raw rows: each place, each holder, each proved reason and the gap,
and a random book of invented claims whose four accounts must close to the cent whatever is in them. Every patient, claim,
payer and amount is invented; each test runs on the server's file store and on the compact in-memory one.
"""
from __future__ import annotations

import itertools
import json
import random

import pytest

from remitwatch import every_dollar as ed
from remitwatch import selfcheck as sc
from remitwatch.store import Store
from tests import ema_fixtures as F

TODAY = "2026-06-30"
PAYER, SECOND, MEDICARE = "BLUE CROSS TEST", "TESTGAP SUPPLEMENT", "MEDICARE TEST"
_N = itertools.count(1)


@pytest.fixture(params=["file", "compact"])
def store(request, tmp_path):
    from remitwatch import detect
    from remitwatch import ema_reports as er
    from remitwatch import x12_837
    s = Store(str(tmp_path / "store.sqlite")) if request.param == "file" else Store(":memory:", compact=True)
    er.ensure_schema(s.conn)
    detect.ensure_schema(s.conn)
    x12_837.ensure_schema(s.conn)
    sc.ensure_tables(s.conn)
    yield s
    s.close()


# ------------------------------------------------------------------------------------------------------- builders
def ln(code="99213", charge=20000, paid=0, adj=(), *, svc="2026-01-05", units=1, mods=None, billed=None, allowed=None):
    """One 835 service line, in cents; adjustments as (group, reason, cents)."""
    return dict(code=code, charge=charge, paid=paid, adj=list(adj), svc=svc, units=units, mods=mods, billed=billed, allowed=allowed)


def person(pcn) -> tuple[str, str]:
    """An invented patient for each bill (the claims of one bill are one patient's)."""
    bill = sc.bill_of(pcn)
    return "TESTPATIENT", "ALPHA" if bill in (None, F.bill_id(1)) else "BETA" + "".join(chr(65 + int(d)) for d in bill[-4:])


def claim(pcn, *lines, st="1", charge=None, paid=None, cadj=(), cfi="12", freq="1", icn=None, svc=None, name=None, pos="11"):
    name = name or person(pcn)
    return dict(pcn=pcn, lines=list(lines), st=st, charge=charge, paid=paid, cadj=list(cadj), cfi=cfi, freq=freq, icn=icn, svc=svc,
                name=name, pos=pos)


def remit(store, *claims, on="2026-02-01", payer=PAYER, plb=(), check=None, method="ACH", superseded=0) -> str:
    """One 835 payment written straight into the store. plb: (reason, reference, cents). `check`: the check's own amount
    where it is not what the claims and the adjustments make."""
    c, n = store.conn, next(_N)
    tk = f"EDX{n:06d}"
    totals = [cl["paid"] if cl["paid"] is not None else sum(x["paid"] for x in cl["lines"]) for cl in claims]
    amount = sum(totals) - sum(a for _r, _f, a in plb) if check is None else check
    c.execute("INSERT INTO transactions (transaction_key, trace_number, payment_date, payer_name, superseded, payment_method, "
              "claim_paid_total_cents, payment_amount_cents, plb_total_cents) VALUES (?,?,?,?,?,?,?,?,?)",
              (tk, f"T{n}", on, payer, superseded, method, sum(totals), amount, sum(a for _r, _f, a in plb)))
    for i, (cl, paid) in enumerate(zip(claims, totals)):
        ck = f"{tk}-{i}"
        svc = cl["svc"] or (cl["lines"][0]["svc"] if cl["lines"] else "2026-01-05")
        charge = cl["charge"] if cl["charge"] is not None else sum(x["charge"] for x in cl["lines"])
        c.execute("""INSERT INTO claims (claim_key, transaction_key, patient_control_number, patient_last, patient_first, payment_date,
                     statement_from, claim_status_code, charge_cents, paid_cents, payer_name, claim_filing_indicator, claim_frequency_code,
                     payer_claim_control_number, facility_type_code) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (ck, tk, cl["pcn"], *cl["name"], on, svc, cl["st"], charge, paid, payer, cl["cfi"], cl["freq"], cl["icn"], cl["pos"]))
        for g, r, a in cl["cadj"]:
            c.execute("INSERT INTO adjustments (transaction_key, claim_key, line_key, level, group_code, reason_code, amount_cents) "
                      "VALUES (?,?,NULL,'claim',?,?,?)", (tk, ck, g, r, a))
        for j, x in enumerate(cl["lines"]):
            lk = f"{ck}-{j}"
            c.execute("""INSERT INTO lines (line_key, claim_key, transaction_key, line_seq, procedure_code, original_procedure_code, modifiers,
                         service_date, charge_cents, paid_cents, allowed_cents, paid_units, patient_control_number, payment_date, payer_name,
                         claim_status_code) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                      (lk, ck, tk, j, x["code"], x["billed"], x["mods"], x["svc"], x["charge"], x["paid"], x["allowed"], x["units"],
                       cl["pcn"], on, payer, cl["st"]))
            for g, r, a in x["adj"]:
                c.execute("INSERT INTO adjustments (transaction_key, claim_key, line_key, level, group_code, reason_code, amount_cents) "
                          "VALUES (?,?,?,'line',?,?,?)", (tk, ck, lk, g, r, a))
    for reason, ref, amt in plb:
        c.execute("INSERT INTO plb (transaction_key, reason_code, reference, amount_cents, payer_name, payment_date) VALUES (?,?,?,?,?,?)",
                  (tk, reason, ref, amt, payer, on))
    c.commit()
    return tk


def files_until(store, day) -> None:
    """The remittances on file reach this day: another payer's notice, with no claim and no money on it."""
    remit(store, on=day, payer="FEEDGAP LIFE", method="NON")


def ema(store, n, code="99213", *, svc="2026-01-05", charges=20000, ins_paid=0, pat=0, balance=None, answers=None, second=None,
        group="Blue Cross Blue Shield", cls=None, first="2026-01-06", as_of="2026-06-28", ins_charges=None, link=None, twin=None, bill=None):
    """One of EMA's own claim lines (the summary Production makes)."""
    store.conn.execute(
        """INSERT INTO ema_lines (link, svc, cpt, bill, payer_group, payer_kind, primary_payer, secondary_payer, charges, ins_charges,
           ins_paid, pat_paid_joined, balance, ins_answer_rows, status_class, facility, first_charge_posted, as_of, twin_link)
           VALUES (?,?,?,?,?,'commercial',?,?,?,?,?,?,?,?,?,0,?,?,?)""",
        (link or F.link_no(n), svc, code, bill if bill is not None else F.bill_id(n), group, F.PAYERS["bcbs"], second, charges,
         charges if ins_charges is None else ins_charges, ins_paid, pat, charges - ins_paid - pat if balance is None else balance,
         (1 if ins_paid else 0) if answers is None else answers, cls, first, as_of, twin))
    store.conn.commit()


def send(store, pcn, *lines, on="2026-01-06", freq="1", payer=PAYER, resp="P", name=None):
    """One claim of an 837 file: lines as (code, charge) on 5 January 2026."""
    name = name or person(pcn)
    k = f"EDS{next(_N):06d}"
    store.conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, frequency_code, payer_name, payer_resp, "
                       "patient_last, patient_first, service_date) VALUES (?,?,?,?,?,?,?,?, '2026-01-05')", (k, pcn, on, freq, payer, resp, *name))
    for i, (code, charge) in enumerate(lines):
        store.conn.execute("INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code, charge_cents, "
                           "service_date) VALUES (?,?,?,?,?,?, '2026-01-05')", (f"{k}-{i}", k, pcn, i, code, charge))
    store.conn.commit()


def item(store, pcn, code="99213", *, state="work_now", status="open", signal="DENIED_OTHER", category="denial", svc="2026-01-05",
         auto=None, group="Blue Cross Blue Shield", **more):
    fid = f"{next(_N):024x}"
    cols = dict(finding_id=fid, signal=signal, category=category, patient_control_number=pcn, service_date=svc, procedure_code=code,
                payer_group=group, status=status, work_state=state, auto_note=auto, stale=0, payment_date="2026-02-01", **more)
    store.conn.execute(f"INSERT INTO findings ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", tuple(cols.values()))
    store.conn.commit()
    return fid


def look(store, **kw):
    """The account, with every one of its four accounts closed."""
    a = ed.account(store.conn, TODAY, **kw)
    assert a["checks"] == {}, a["checks"]
    raw_totals(store, a)
    return a


def raw_totals(store, a):
    """The account's totals worked out again from the raw rows, by none of its code."""
    q = lambda sql: store.conn.execute(sql).fetchone()[0] or 0      # noqa: E731
    live = "JOIN transactions t ON t.transaction_key = c.transaction_key WHERE COALESCE(t.superseded, 0) = 0"
    ch = a["charges"]
    assert q(f"SELECT SUM(c.charge_cents) FROM claims c {live}") == sum(ch[k][1] for k in ("services", "again", "undone", "whole", "claim_level"))
    assert ch["services"][1] == sum(v[1] for k, v in a["places"].items() if k != "claim_level")
    paid = q(f"SELECT SUM(c.paid_cents) FROM claims c {live}")
    assert a["remits"]["claims_paid"][1] == paid
    assert a["remits"]["checks"][1] == paid - a["remits"]["adjustments"][1] + a["remits"]["off"][1] + a["remits"]["quiet"][1]
    beside = {k: v[1] for k, v in a["beside"].items()}
    assert paid == sum(a["places"][k][1] for k in ed.PAID_PLACES) + sum(
        beside.get(k, 0) for k in ("over_same", "over_next", "copies", "plb_taken", "unfiled", "paid_claim_level"))


def places(a) -> dict:
    return {k: v[1] for k, v in a["places"].items() if v[1]}


def gap(a) -> list:
    return [(g["part"], g["reason"], g["cents"]) for g in a["gap"]]


C1, C2 = F.claim_id(1), F.claim_id(1, 2)


# ------------------------------------------------------------------------------------------------ one service, one answer
@pytest.mark.parametrize("order", list(itertools.permutations(range(3))), ids=lambda o: "".join(map(str, o)))
@pytest.mark.parametrize("undone", ["the refusal", "the deductible"])
def test_a_reversal_undoes_the_answer_whose_reasons_it_turns_round(store, order, undone):
    """30 Dec 2026: an insurer refused a visit, took that back and left a deductible, all on one remittance; the account read the refusal as the last
    word, since the file named it last, and listed the contract's reduction as money nobody works."""
    says = {"the refusal": ln(adj=[("PR", "227", 20000)]), "the deductible": ln(adj=[("CO", "45", 9000), ("PR", "1", 11000)])}
    back = ln(charge=-20000, adj=[(g, r, -a) for g, r, a in says[undone]["adj"]])
    three = [claim(C1, says["the refusal"], st="4"), claim(C1, says["the deductible"]), claim(C1, back, st="22")]
    remit(store, *(three[i] for i in order))
    a = look(store)
    if undone == "the refusal":
        assert places(a) == {"price": 9000, "share_unknown": 11000} and a["gap"] == []
    else:
        assert places(a) == {"refused": 20000} and gap(a) == [("refused", "PR-227", 20000)]


def test_a_paid_service_is_split_into_its_places(store):
    remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 9000), ("CO", "253", 160), ("PR", "2", 2840)])))
    a = look(store)
    assert places(a) == {"paid_ema_silent": 8000, "price": 9000, "law": 160, "share_unknown": 2840}
    assert a["gap"] == [] and a["charges"]["services"] == (1, 20000)


def test_a_refused_service_is_money_nobody_is_working_until_an_item_holds_it(store):
    remit(store, claim(C1, ln(adj=[("CO", "197", 20000)])))
    a = look(store)
    assert places(a) == {"refused": 20000}
    assert gap(a) == [("refused", "CO-197", 20000)]
    assert a["gap"][0]["payer_group"] == sc._group_kind(PAYER, "12")[0]
    assert a["gap_lines"][0]["line_key"].startswith("EDX") and a["gap_lines"][0]["claim_key"]
    item(store, C1)
    a = look(store)
    assert a["gap"] == [] and a["open"][("refused", "work_now")][:2] == (1, 20000)


@pytest.mark.parametrize("state, status, auto, holder", [
    ("work_now", "open", None, "work_now"), ("waiting", "open", None, "waiting"), ("waiting", "appealed", None, "waiting"),
    ("accepted", "open", None, "accepted"), ("done", "dismissed", None, "accepted"), ("done", "resolved", None, "accepted"),
    ("done", "resolved", "closed by itself", "done"), ("done", "open", None, "done"), ("expired", "open", None, "expired"),
    ("cant_check", "open", None, "cant_check")])
def test_who_holds_a_refusal_is_the_items_own_state(store, state, status, auto, holder):
    remit(store, claim(C1, ln(adj=[("CO", "197", 20000)])))
    item(store, C1, state=state, status=status, auto=auto)
    a = look(store)
    assert {k: v[:2] for k, v in a["open"].items()} == {("refused", holder): (1, 20000)} and a["gap"] == []


def test_an_item_held_until_a_newer_ema_report_cannot_be_checked_yet(store):
    """Its answer was due after EMA's reports end (remitwatch.silence): nobody is asked to work it, and it is never money nobody holds."""
    remit(store, claim(C1, ln(adj=[("CO", "197", 20000)])))
    item(store, C1, state="cant_check", state_rule="cant_check_files_end")
    a = look(store)
    assert {k: v[:2] for k, v in a["open"].items()} == {("refused", "cant_check"): (1, 20000)} and a["gap"] == []


def test_the_item_with_work_left_names_the_holder_where_a_service_has_several(store):
    remit(store, claim(C1, ln(adj=[("CO", "197", 20000)])))
    item(store, C1, state="expired")
    item(store, C1, state="waiting")
    item(store, C1, state="done", status="resolved", auto="x")
    assert list(look(store)["open"]) == [("refused", "waiting")]


def test_an_item_about_another_service_holds_nothing(store):
    remit(store, claim(C1, ln(adj=[("CO", "197", 20000)])))
    item(store, C1, code="11102")
    item(store, F.claim_id(2))
    item(store, C1, svc="2026-01-06")
    assert gap(look(store)) == [("refused", "CO-197", 20000)]


def test_a_cut_on_a_paid_line_is_refused_money_and_the_price_is_not(store):
    remit(store, claim(C1, ln(paid=5000, adj=[("CO", "45", 9000), ("CO", "97", 6000)])))
    a = look(store)
    assert places(a) == {"paid_ema_silent": 5000, "price": 9000, "refused": 6000}
    assert gap(a) == [("refused", "CO-97", 6000)]


def test_a_whole_charge_called_above_the_price_is_a_refusal(store):
    remit(store, claim(C1, ln(adj=[("CO", "45", 20000)])))
    assert gap(look(store)) == [("refused", "CO-45", 20000)]


def test_a_refusal_put_on_the_patient_is_the_patients_only_for_the_reasons_the_owner_named(store):
    remit(store, claim(C1, ln(adj=[("PR", "204", 20000)])))
    a = look(store)
    assert places(a) == {"put_on_patient": 20000}
    assert a["gap"] == [] and a["proved"][("put_on_patient", "patient_side")][:2] == (1, 20000)
    # another insurer covers it, a missing referral of a Medicaid member (never billed): work, not the patient's
    remit(store, claim(F.claim_id(2), ln(charge=7000, adj=[("PR", "22", 7000)])))
    remit(store, claim(F.claim_id(3), ln(charge=3000, adj=[("PR", "288", 3000)]), cfi="MC"), payer="MEDICAID TEST")
    assert sorted(gap(look(store))) == [("put_on_patient", "PR-288", 3000), ("refused", "PR-22", 7000)]


def test_a_line_whose_figures_do_not_add_up_is_a_visible_row_both_ways(store):
    remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 9000)])),
          claim(F.claim_id(2), ln(paid=8000, adj=[("CO", "45", 14000)])))
    a = look(store)
    assert places(a)["unexplained"] == 3000 - 2000
    assert a["beside"]["services_off_less"] == (1, 3000) and a["beside"]["services_off_more"] == (1, 2000)


def test_nothing_paid_and_no_reason_given_is_refused_with_no_reason(store):
    remit(store, claim(C1, ln(), st="4"))
    assert gap(look(store)) == [("refused", "no reason given", 20000)]


# ---------------------------------------------------------------------------------------------------- answered several times
def test_a_service_answered_again_is_counted_once_and_the_paid_answer_stands(store):
    remit(store, claim(C1, ln(adj=[("CO", "16", 20000)])), on="2026-02-01")
    remit(store, claim(C2, ln(paid=11000, adj=[("CO", "45", 9000)])), on="2026-03-01")
    remit(store, claim(C2, ln(adj=[("CO", "18", 20000)])), on="2026-03-10")
    a = look(store)
    assert places(a) == {"paid_ema_silent": 11000, "price": 9000} and a["gap"] == []
    assert a["charges"]["services"] == (1, 20000) and a["charges"]["again"][1] == 40000


def test_the_newest_refusal_is_the_payers_word_but_never_a_refusal_of_a_copy(store):
    remit(store, claim(C1, ln(adj=[("CO", "16", 20000)])), on="2026-02-01")
    remit(store, claim(C2, ln(adj=[("CO", "197", 20000)])), on="2026-03-01")
    remit(store, claim(C2, ln(adj=[("OA", "18", 20000)])), on="2026-04-01")
    assert gap(look(store)) == [("refused", "CO-197", 20000)]


def test_a_reversal_and_its_redo_leave_the_redo(store):
    remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 12000)])), on="2026-02-01")
    remit(store, claim(C1, ln(charge=-20000, paid=-8000, adj=[("CO", "45", -12000)]), st="22"),
          claim(C1, ln(paid=9500, adj=[("CO", "45", 10500)])), on="2026-03-01")
    a = look(store)
    assert places(a) == {"paid_ema_silent": 9500, "price": 10500}
    assert a["charges"]["undone"][1] == 0 and a["charges"]["again"][1] == 0


def test_a_payment_reversed_with_nothing_in_its_place_is_taken_back(store):
    remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 12000)])), on="2026-02-01")
    remit(store, claim(C1, ln(charge=-20000, paid=-8000, adj=[("CO", "45", -12000)]), st="22"), on="2026-03-01")
    a = look(store)
    assert places(a) == {"taken_back": 8000, "price": 12000}
    assert gap(a) == [("taken_back", "reversal", 8000)]


def test_a_payment_reversed_and_then_refused_is_refused(store):
    remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 12000)])), on="2026-02-01")
    remit(store, claim(C1, ln(charge=-20000, paid=-8000, adj=[("CO", "45", -12000)]), st="22"),
          claim(C1, ln(adj=[("CO", "50", 20000)])), on="2026-03-01")
    a = look(store)
    assert places(a) == {"refused": 20000} and gap(a) == [("refused", "CO-50", 20000)]


def test_a_reversal_of_a_payment_not_on_file_takes_nothing_from_what_is(store):
    remit(store, claim(C1, ln(charge=-20000, paid=-8000, adj=[("CO", "45", -12000)]), st="22"),
          claim(F.claim_id(2), ln(paid=5000, adj=[("CO", "45", 15000)])))
    a = look(store)
    assert places(a) == {"paid_ema_silent": 5000, "price": 15000}
    assert a["beside"]["unfiled"] == (1, -8000) and a["charges"]["undone"][1] == -20000


# a payer takes an answer back and answers again at once: what stands is the new answer (`old`: the first payment is on file)
def back(charge, paid, *adj, **kw):
    """The reversal of an answer: its figures turned round."""
    return ln(charge=-charge, paid=-paid, adj=[(g, r, -a) for g, r, a in adj], **kw)


@pytest.mark.parametrize("old", [False, True])
def test_an_answer_reversed_and_given_again_the_same_day_is_the_new_answer(store, old):
    if old:
        remit(store, claim(C1, ln(charge=100000, paid=50000, adj=[("CO", "45", 50000)])), on="2026-01-20")
    remit(store, claim(C1, back(100000, 50000, ("CO", "45", 50000)), st="22"),
          claim(C1, ln(charge=100000, paid=50000, adj=[("CO", "45", 50100), ("CO", "144", -100)])), on="2026-03-01")
    a = look(store)
    assert places(a) == {"paid_ema_silent": 50000, "price": 50100, "law": -100} and a["gap"] == []
    assert a["beside"].get("unfiled", (0, 0)) == ((0, 0) if old else (1, -50000))


@pytest.mark.parametrize("old, again", [(False, "2026-03-01"), (True, "2026-03-01"), (False, "2026-04-15"), (True, "2026-04-15")])
def test_an_answer_given_again_for_less_is_lowered_by_the_difference(store, old, again):
    first = [ln(charge=100000, paid=50000, adj=[("CO", "45", 50000)])]
    if old:
        remit(store, claim(C1, *first), on="2026-01-20")
    remit(store, claim(C1, back(100000, 50000, ("CO", "45", 50000)), st="22"), on="2026-03-01")
    remit(store, claim(C1, ln(charge=100000, paid=30000, adj=[("CO", "45", 70000)])), on=again)
    a = look(store)
    assert places(a) == {"paid_ema_silent": 30000, "price": 50000, "lowered": 20000}
    assert gap(a) == [("lowered", "CO-45", 20000)] and a["gap"][0]["value_cents"] == 20000


@pytest.mark.parametrize("why, want", [
    (("PR", "1", 20000), {"price": 50000, "share_unknown": 20000}),        # the patient's deductible grew
    (("CO", "97", 20000), {"price": 50000, "refused": 20000}),              # a part was refused: it is counted there
    (("CO", "253", 20000), {"price": 50000, "law": 20000})])
def test_a_new_answer_that_pays_less_for_another_reason_is_not_lowered(store, why, want):
    remit(store, claim(C1, back(100000, 50000, ("CO", "45", 50000)), st="22"),
          claim(C1, ln(charge=100000, paid=30000, adj=[("CO", "45", 50000), why])), on="2026-03-01")
    assert places(look(store)) == {"paid_ema_silent": 30000, **want}


def test_a_claim_corrected_to_fewer_units_is_compared_at_its_new_charge(store):
    remit(store, claim(C1, back(100000, 50000, ("CO", "45", 50000)), st="22"),
          claim(C1, ln(charge=60000, paid=30000, adj=[("CO", "45", 30000)]), freq="7"), on="2026-03-01")
    a = look(store)
    assert places(a) == {"paid_ema_silent": 30000, "price": 30000} and a["gap"] == []


@pytest.mark.parametrize("again, lowered", [(10000, 0), (6000, 4000)])
def test_a_second_payer_that_reverses_and_pays_again_is_read_the_same_way(store, again, lowered):
    remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 2000), ("PR", "2", 10000)])), on="2026-02-01")
    redo = [("OA", "23", 10000)] + ([("CO", "45", lowered)] if lowered else [])
    remit(store, claim(C1, back(20000, 10000, ("OA", "23", 10000)), st="22"), claim(C1, ln(paid=again, adj=redo), st="2"),
          on="2026-03-01", payer=SECOND)
    a = look(store)
    assert places(a) == {"paid_ema_silent": 8000 + again, "price": 2000, **({"lowered": lowered} if lowered else {})}
    assert gap(a) == ([("lowered", "CO-45", 4000)] if lowered else [])


def test_a_payment_older_than_the_files_taken_back_with_nothing_in_its_place_is_named(store):
    remit(store, claim(C1, back(20000, 8000, ("CO", "45", 12000)), st="22"), on="2026-06-01")
    a = look(store)
    assert gap(a) == [("taken_unfiled", "its payment is not on file", 8000)] and a["gap"][0]["deadline"] == "inside"
    # another insurer pays the service first since: the money is that one's
    remit(store, claim(C1, ln(paid=9000, adj=[("CO", "45", 11000)])), on="2026-06-10", payer=MEDICARE)
    a = look(store)
    assert a["gap"] == [] and places(a) == {"paid_ema_silent": 9000, "price": 11000}


@pytest.mark.parametrize("old", [False, True])
def test_an_answer_changed_twice_in_a_day_leaves_the_last_one(store, old):
    if old:
        remit(store, claim(C1, ln(charge=100000, paid=50000, adj=[("CO", "45", 50000)])), on="2026-01-20")
    remit(store, claim(C1, back(100000, 50000, ("CO", "45", 50000)), st="22"),
          claim(C1, ln(charge=100000, paid=40000, adj=[("CO", "45", 60000)])),
          claim(C1, back(100000, 40000, ("CO", "45", 60000)), st="22"),
          claim(C1, ln(charge=100000, paid=50000, adj=[("CO", "45", 50000)])), on="2026-03-01")
    a = look(store)
    assert places(a) == {"paid_ema_silent": 50000, "price": 50000} and a["gap"] == []


def test_two_claims_of_one_bill_given_again_the_same_day_both_stand(store):
    ema(store, 1, charges=40000, ins_paid=17000)
    remit(store, claim(C1, back(20000, 8000, ("CO", "45", 12000)), st="22"), claim(C1, ln(paid=8000, adj=[("CO", "45", 12000)])),
          claim(C2, back(20000, 9000, ("CO", "45", 11000)), st="22"), claim(C2, ln(paid=9000, adj=[("CO", "45", 11000)])), on="2026-03-01")
    a = look(store)
    assert places(a) == {"paid_posted": 17000, "price": 23000} and a["gap"] == []


@pytest.mark.parametrize("signal, category", [("TAKEBACK", "fees"), ("UNDERPAID", "underpayment")])
def test_a_lowered_payment_is_held_by_the_item_that_works_it(store, signal, category):
    remit(store, claim(C1, back(100000, 50000, ("CO", "45", 50000)), st="22"),
          claim(C1, ln(charge=100000, paid=30000, adj=[("CO", "45", 70000)])), on="2026-03-01")
    item(store, C1, signal=signal, category=category)
    a = look(store)
    assert a["gap"] == [] and a["open"][("lowered", "work_now")][:3] == (1, 20000, 20000)


def test_the_days_of_a_lowered_payment_count_from_the_new_answer(store):
    for n, on in ((1, "2024-02-01"), (2, "2026-06-01")):
        remit(store, claim(F.claim_id(n), back(100000, 50000, ("CO", "45", 50000), svc="2024-01-05"), st="22"),
              claim(F.claim_id(n), ln(charge=100000, paid=30000, adj=[("CO", "45", 70000)], svc="2024-01-05")), on=on)
    assert sorted(g["deadline"] for g in look(store)["gap"]) == ["inside", "past"]


def test_a_recoupment_naming_the_claim_takes_its_payment_back(store):
    remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 12000)])), on="2026-02-01")
    remit(store, claim(F.claim_id(2), ln(paid=9000, adj=[("CO", "45", 11000)])), on="2026-03-01", plb=[("WO", C1, 8000)])
    a = look(store)
    assert places(a) == {"paid_ema_silent": 9000, "price": 23000, "taken_back": 8000}
    assert gap(a) == [("taken_back", "PLB", 8000)]
    assert a["beside"]["plb_taken"] == (1, 8000) and a["plb"]["recouped"] == (1, 8000)
    assert a["plb_at"]["taken off a payment on file"] == (1, 8000)


def test_a_reversal_of_money_never_undoes_an_answer_that_paid_nothing(store):
    """1 Jan 2027, two real visits: the insurer refused, paid on a remittance that never reached us, and reversed that payment. The reversal was read
    as undoing the refusal, the only answer on file, and its money as taken back from us a second time. The refusal is what stands."""
    remit(store, claim(C1, ln(adj=[("CO", "16", 20000)]), icn="TESTICN0001"), on="2026-02-01")
    remit(store, claim(C1, ln(charge=-20000, paid=-8000, adj=[("CO", "45", -12000)]), st="22", icn="TESTICN0001"), on="2026-03-01")
    a = look(store)
    assert places(a) == {"refused": 20000} and gap(a) == [("refused", "CO-16", 20000)]
    assert a["beside"]["unfiled"] == (1, -8000)


def test_a_reversal_of_a_zero_never_undoes_a_payment(store):
    """One real claim: a service paid once; then the claim's other line was reversed on a copy of the claim that had called this service paid before
    (B13, $0), and later the whole first claim was reversed and given again. The copy's reversal was read as taking the payment's place, and the payment
    as made twice, once not posted."""
    ema(store, 1, ins_paid=8000, balance=0)
    paid = ln(paid=8000, adj=[("CO", "45", 12000)])
    remit(store, claim(C1, paid, icn="TESTICN0001"), on="2026-02-01")
    remit(store, claim(C1, ln(charge=-20000, adj=[("CO", "B13", -20000)]), st="22", icn="TESTICN0002"),
          claim(C1, ln(adj=[("CO", "B13", 20000)]), icn="TESTICN0003"), on="2026-03-01")
    remit(store, claim(C1, back(20000, 8000, ("CO", "45", 12000)), st="22", icn="TESTICN0001"), claim(C1, paid, icn="TESTICN0004"), on="2026-03-08")
    a = look(store)
    assert places(a) == {"paid_posted": 8000, "price": 12000} and a["gap"] == []


TWO_PAID = [("99213", 8000, 0), ("17000", 4900, 100), ("11102", 3000, 0)]


@pytest.mark.parametrize("entries, service, cents, over", [
    ([3000], "11102", 3000, 0), ([8000], "99213", 8000, 0), ([5000], "17000", 4900, 100), ([2000, 1000], "11102", 3000, 0), ([2000, 999], "11102", 2999, 0),
    ([2500, 2501], "17000", 4900, 101)],
    ids=["a smaller service's payment", "the largest one's", "what was allowed for one", "in two pieces", "in two pieces a cent short", "what was allowed, in two, a cent over"])
@pytest.mark.parametrize("turned", [False, True])
def test_a_recoupment_of_one_services_payment_is_that_services(store, entries, service, cents, over, turned):
    """An entry names the claim, never the service: one that is a service's payment to the cent or two, or what the insurer had allowed for it before
    its own federal cut, took that payment. It was taken off whichever service the file named last (1 Jan 2027: four real ones sat on a visit)."""
    lines = [ln(code, 20000, paid, [("CO", "45", 20000 - paid - kept)] + ([("CO", "253", kept)] if kept else [])) for code, paid, kept in TWO_PAID]
    remit(store, claim(C1, *(lines[::-1] if turned else lines)), on="2026-02-01")
    for i, c in enumerate(entries):
        remit(store, claim(F.claim_id(20 + i), ln(paid=9000, adj=[("CO", "45", 11000)])), on=f"2026-03-{1 + 7 * i:02d}", plb=[("WO", C1, c)])
    a = look(store)
    assert [(g["part"], g["code"], g["cents"]) for g in a["gap_lines"]] == [("taken_back", service, cents)], gap(a)
    assert a["plb_at"].get("more than the claim's payments on file", (0, 0))[1] == over


def test_every_recoupment_is_placed_once_whatever_it_names(store):
    remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 12000)]), icn="TESTICN0001"), on="2026-02-01")
    remit(store, claim(F.claim_id(2), ln(paid=9000, adj=[("CO", "45", 11000)])), on="2026-03-01",
          plb=[("WO", f"{C1} TESTICN0001", 5000), ("WO", "TESTICN0001", 4500), ("WO", F.claim_id(9), 700), ("FB", "", 60), ("WO", "", -60)])
    a = look(store)
    assert places(a)["taken_back"] == 8000                  # 95.00 asked of a payment of 80.00
    assert {k: v[1] for k, v in a["plb_at"].items() if v[1]} == {
        "taken off a payment on file": 8000, "more than the claim's payments on file": 1500, "names no claim of that payer on file": 700}


def test_a_recoupment_of_what_a_reversal_already_took_is_one_takeback(store):
    remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 12000)])), on="2026-02-01")
    remit(store, claim(C1, ln(charge=-20000, paid=-8000, adj=[("CO", "45", -12000)]), st="22"),
          claim(C1, ln(paid=7000, adj=[("CO", "45", 13000)])), on="2026-03-01")
    remit(store, claim(F.claim_id(2), ln(paid=9000, adj=[("CO", "45", 11000)])), on="2026-04-01", plb=[("WO", C1, 8000)])
    a = look(store)
    assert places(a) == {"paid_ema_silent": 16000, "price": 23000, "lowered": 1000}
    assert gap(a) == [("lowered", "CO-45", 1000)]           # what the new answer pays less, and no takeback beside it


def test_one_payers_reversal_or_recoupment_never_takes_another_payers_payment(store):
    remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 12000)])), on="2026-02-01", payer=MEDICARE)
    remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 9000), ("PR", "1", 3000)])), on="2026-02-20")
    remit(store, claim(C1, ln(charge=-20000, paid=-8000, adj=[("CO", "45", -12000)]), st="22"), on="2026-03-01", payer=MEDICARE)
    a = look(store)
    assert places(a) == {"paid_ema_silent": 8000, "price": 9000, "share_unknown": 3000} and a["gap"] == []
    remit(store, claim(F.claim_id(2), ln(paid=9000, adj=[("CO", "45", 11000)])), on="2026-04-01", payer=SECOND, plb=[("WO", C1, 8000)])
    a = look(store)
    assert a["gap"] == [] and a["plb_at"] == {"names no claim of that payer on file": (1, 8000)}


def test_a_recoupment_the_payer_cancels_itself_takes_nothing(store):
    remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 12000)])), on="2026-02-01")
    remit(store, claim(F.claim_id(2), ln(paid=9000, adj=[("CO", "45", 11000)])), on="2026-03-01",
          plb=[("WO", C1, 8000), ("WO", C1, -8000)])
    assert places(look(store)) == {"paid_ema_silent": 17000, "price": 23000}


def test_two_payers_the_second_pays_the_share_the_first_left(store):
    remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 9000), ("PR", "2", 3000)])), on="2026-02-01")
    remit(store, claim(C1, ln(paid=2500, adj=[("OA", "23", 17000), ("PR", "2", 500)]), st="2"), on="2026-02-20", payer=SECOND)
    a = look(store)
    assert places(a) == {"paid_ema_silent": 10500, "price": 9000, "share_unknown": 500}
    assert a["gap"] == [] and a["charges"]["again"][1] == 20000


def test_a_second_payers_payment_settles_a_first_payers_refusal(store):
    remit(store, claim(C1, ln(adj=[("CO", "22", 20000)])), on="2026-02-01")
    remit(store, claim(C1, ln(paid=9000, adj=[("CO", "45", 10000), ("PR", "3", 1000)])), on="2026-03-01", payer=MEDICARE)
    a = look(store)
    assert places(a) == {"paid_ema_silent": 9000, "price": 10000, "share_unknown": 1000} and a["gap"] == []


def test_the_same_payer_paying_twice_is_money_beyond_the_charge(store):
    remit(store, claim(C1, ln(paid=20000)), on="2026-02-01")
    remit(store, claim(C2, ln(paid=20000)), on="2026-03-01")
    a = look(store)
    assert places(a) == {"paid_ema_silent": 20000} and a["beside"]["over_same"] == (1, 20000)


def test_a_line_answered_in_parts_is_one_service(store):
    remit(store, claim(C1, ln(charge=14000, paid=6000, adj=[("CO", "45", 8000)]), ln(charge=6000, adj=[("CO", "B13", 6000)])))
    a = look(store)
    assert a["charges"]["services"] == (1, 20000)
    assert places(a) == {"paid_ema_silent": 6000, "price": 8000, "refused": 6000}


def test_a_second_lesion_refused_on_a_claim_of_its_own_is_counted_when_ema_billed_both(store):
    remit(store, claim(C1, ln("11102", 15000, 9000, [("CO", "45", 6000)])), on="2026-02-01")
    remit(store, claim(C2, ln("11102", 15000, 0, [("CO", "97", 15000)])), on="2026-02-08")
    a = look(store)
    assert gap(a) == []                     # one charge, answered twice: the paid answer stands
    ema(store, 1, "11102", charges=30000, ins_paid=9000)
    a = look(store)
    assert gap(a) == [("refused", "CO-97", 15000)] and a["charges"]["services"] == (1, 30000)


def test_a_remittance_delivered_again_counts_nothing_twice(store):
    for old in (1, 0):
        remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 12000)])), superseded=old)
    a = look(store)
    assert places(a) == {"paid_ema_silent": 8000, "price": 12000}
    assert a["charges"]["delivered_again"] == (1, 20000, 8000) and a["remits"]["again"] == (1, 8000)


def test_a_notice_that_moved_no_money_repeats_a_payment_and_adds_none(store):
    remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 12000)])), on="2026-02-01")
    remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 12000)])), on="2026-02-02", check=0, method="NON")
    a = look(store)
    assert places(a) == {"paid_ema_silent": 8000, "price": 12000}
    assert a["beside"]["copies"] == (1, 8000) and a["remits"]["quiet"] == (1, -8000)


def test_a_check_of_zero_whose_reversal_and_redo_even_out_is_a_payment_not_a_notice(store):
    remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 12000)])), on="2026-02-01")
    remit(store, claim(C1, ln(charge=-20000, paid=-8000, adj=[("CO", "45", -12000)]), st="22"),
          claim(C1, ln(paid=8000, adj=[("CO", "45", 12000)])), on="2026-03-01", check=0)
    a = look(store)
    assert places(a) == {"paid_ema_silent": 8000, "price": 12000} and a["gap"] == [] and "copies" not in a["beside"]


def test_a_payment_only_a_notice_shows_is_named_so(store):
    remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 12000)])), check=0, method="NON")
    assert places(look(store)) == {"paid_notice": 8000, "price": 12000}


# ---------------------------------------------------------------------------------------------------- the claim's own level
def test_a_claim_with_no_lines_is_a_service_of_its_own(store):
    remit(store, claim(C1, st="4", charge=30000, paid=0, cadj=[("CO", "16", 30000)]))
    a = look(store)
    assert gap(a) == [("refused", "CO-16", 30000)] and a["charges"]["services"] == (1, 30000)


def test_a_claim_refused_whole_and_then_paid_by_its_lines_is_the_same_services(store):
    remit(store, claim(C1, st="4", charge=30000, paid=0, cadj=[("CO", "16", 30000)]), on="2026-02-01")
    remit(store, claim(C2, ln(charge=20000, paid=20000), ln("11102", 10000, 10000)), on="2026-03-01")
    a = look(store)
    assert a["gap"] == [] and places(a) == {"paid_ema_silent": 30000} and a["charges"]["whole"][1] == 30000


def test_a_whole_claims_reversal_takes_back_each_of_its_services(store):
    remit(store, claim(C1, ln(charge=20000, paid=8000, adj=[("CO", "45", 12000)]), ln("11102", 10000, 6000, [("CO", "45", 4000)])))
    remit(store, claim(C1, st="22", charge=-30000, paid=-14000, cadj=[("CO", "45", -16000)]), on="2026-03-01")
    a = look(store)
    assert places(a) == {"taken_back": 14000, "price": 16000}
    assert sorted(g["cents"] for g in a["gap_lines"]) == [6000, 8000]


def test_a_reason_written_on_the_claim_goes_to_the_lines_it_explains(store):
    remit(store, claim(C1, ln(charge=20000), ln("11102", 10000), paid=0, cadj=[("PI", "22", 30000)]))
    a = look(store)
    assert gap(a) == [("refused", "PI-22", 30000)] and a["gap"][0]["n"] == 2


def test_money_kept_at_the_claims_level_comes_off_its_lines_payments(store):
    remit(store, claim(C1, ln(charge=20000, paid=8000, adj=[("CO", "45", 12000)]), paid=3000, cadj=[("PI", "22", 5000)]))
    a = look(store)
    assert places(a) == {"paid_ema_silent": 3000, "price": 12000, "refused": 5000}
    assert gap(a) == [("refused", "PI-22", 5000)]


def test_interest_paid_on_the_claim_is_beside_its_lines(store):
    remit(store, claim(C1, ln(charge=20000, paid=20000), paid=20123, cadj=[("CO", "225", -123)]))
    a = look(store)
    assert places(a) == {"paid_ema_silent": 20000} and a["beside"]["paid_claim_level"] == (1, 123)


def test_a_claims_charge_its_lines_do_not_hold_is_a_row(store):
    remit(store, claim(C1, ln(charge=20000, paid=20000), charge=26000, paid=20000))
    a = look(store)
    assert a["places"]["claim_level"] == (1, 6000) and a["beside"]["claims_off"] == (1, 6000)


# ---------------------------------------------------------------------------------------------------- the checks
def test_every_adjustment_of_a_payment_has_a_kind_and_a_check_that_does_not_add_up_is_a_row(store):
    remit(store, claim(C1, ln(paid=20000)), plb=[("CS", "CHECK FEE", 150), ("L6", "", -75), ("FB", "BALANCE", -4000), ("90", "", 10)])
    remit(store, claim(F.claim_id(2), ln(paid=20000)), check=19000)
    a = look(store)
    assert a["plb"] == {"fee": (1, 150), "interest": (1, -75), "returned": (1, -4000), "other 90": (1, 10)}
    assert a["remits"]["off"] == (1, -1000) and a["remits"]["checks"][1] == 20000 - 150 + 75 + 4000 - 10 + 19000


# ---------------------------------------------------------------------------------------------------- beside EMA's own lines
def test_a_payment_is_posted_or_not_or_newer_than_emas_report(store):
    remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 12000)])), on="2026-02-01")
    ema(store, 1, ins_paid=8000)
    assert places(look(store)) == {"paid_posted": 8000, "price": 12000}
    store.conn.execute("UPDATE ema_lines SET ins_paid = 3000, balance = 5000")
    a = look(store)
    assert places(a) == {"paid_posted": 3000, "paid_not_posted": 5000, "price": 12000}
    assert gap(a) == [("paid_not_posted", "in part", 5000)] and a["gap"][0]["deadline"] == "none"
    store.conn.execute("UPDATE transactions SET payment_date = '2026-06-20'")
    assert places(look(store)) == {"paid_posted": 3000, "paid_too_new": 5000, "price": 12000}


def test_a_payment_posted_on_another_line_of_the_claim_is_posted(store):
    remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 12000)]), ln("11102", 10000, 6000, [("CO", "45", 4000)])))
    ema(store, 1, ins_paid=0)
    ema(store, 1, "11102", charges=10000, ins_paid=14000, balance=-4000)
    assert places(look(store)) == {"paid_posted": 14000, "price": 16000}


def test_the_payment_never_posted_is_held_by_its_payments_item(store):
    tk = remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 12000)])))
    ema(store, 1)
    fid = item(store, C1, code="", signal="REMIT_NOT_POSTED", category="info")
    store.conn.execute("UPDATE findings SET transaction_key = ? WHERE finding_id = ?", (tk, fid))
    a = look(store)
    assert a["gap"] == [] and a["open"][("paid_not_posted", "work_now")][:2] == (1, 8000)


@pytest.mark.parametrize("kw, want", [
    (dict(ins_paid=8000, pat=3000), {"patient_paid": 3000}),
    (dict(ins_paid=8000, pat=1000, balance=2000), {"patient_paid": 1000, "share_open": 2000}),
    (dict(ins_paid=8000, balance=0), {"share_closed": 3000}),
    (dict(ins_paid=10500, balance=500), {"paid_on_paper": 2500, "share_open": 500})])
def test_the_patients_share_is_followed_in_ema(store, kw, want):
    remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 9000), ("PR", "1", 3000)])))
    ema(store, 1, **kw)
    a = look(store)
    assert places(a) == {"paid_posted": 8000, "price": 9000, **want} and a["gap"] == []


def test_a_share_a_second_insurer_on_file_was_never_asked_for_is_a_gap(store):
    remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 9000), ("PR", "1", 3000)])))
    ema(store, 1, ins_paid=8000, balance=3000, second="Testgap Supplement")
    a = look(store)
    assert gap(a) == [("share_unasked", "never asked", 3000)] and a["gap"][0]["ema"] == {"open in EMA": 3000}
    item(store, C1, signal="SECONDARY_NOT_BILLED")
    a = look(store)
    assert a["gap"] == [] and a["open"][("share_unasked", "work_now")][:2] == (1, 3000)


@pytest.mark.parametrize("case", ["one plan", "sent later", "another insurer", "a real refusal", "not answered"])
def test_a_plan_ema_lists_twice_was_asked_and_the_share_is_the_patients(store, case):
    """The insurer took the claim sent to its "second" plan for a copy of the first, in the first insurer's place: there is one plan
    (1 Jan 2027). Not where no claim went to that plan before, nor where the answer says anything else."""
    remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 9000), ("PR", "3", 3000)])))
    other = case == "another insurer"
    send(store, C1, ("99213", 20000), on="2026-03-20" if case == "sent later" else "2026-02-10", resp="S", payer="OTHER PLAN" if other else PAYER)
    if case != "not answered":
        remit(store, claim(F.claim_id(1, sub=2), ln(adj=[("CO", "197" if case == "a real refusal" else "18", 20000)])), on="2026-03-01")
    ema(store, 1, ins_paid=8000, balance=3000, second="Other Plan" if other else PAYER)
    files_until(store, TODAY)
    a = look(store)
    assert gap(a) == ([] if case == "one plan" else [("share_unasked", "claim sent, no answer", 3000)]), a["gap_lines"]


@pytest.mark.parametrize("took", ["an entry", "a reversal"])
@pytest.mark.parametrize("no_835, want", [
    (0, {"taken_back": 8000}),                                       # EMA shows the payment the insurer took back, and not that it went
    (None, {"an entry": {"taken_back": 8000}, "a reversal": {"paid_on_paper": 8000}}),      # EMA's side does not say on which check
    (8000, {"paid_on_paper": 8000}),                                 # paid again by a check of another insurer, on paper
    (3000, {"paid_on_paper": 3000, "taken_back": 5000})])
def test_a_payment_taken_back_is_not_paid_because_ema_still_shows_it(store, took, no_835, want):
    """EMA posts what a remittance says of its claims, not always the entry or the reversal that took the money. "Paid by an insurer with no
    remittance on file" is only what stands on a check no remittance here explains."""
    remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 12000)])), claim(C2, ln("11102", 30000, 9000, [("CO", "45", 21000)])))
    if took == "an entry":
        remit(store, claim(F.claim_id(9), ln(paid=8000, adj=[("CO", "45", 12000)])), on="2026-03-01", plb=[("WO", C1, 8000)])
    else:
        remit(store, claim(C1, ln(charge=-20000, paid=-8000, adj=[("CO", "45", -12000)]), st="22"), on="2026-03-01")
    ema(store, 1, ins_paid=8000, balance=0)
    ema(store, 1, "11102", charges=30000, ins_paid=9000, balance=0)
    store.conn.execute("UPDATE ema_lines SET ins_paid_no835 = ? WHERE cpt = '99213'", (no_835,))
    store.conn.commit()
    got = places(look(store))
    want = want.get(took, want) if no_835 is None else want
    assert {k: got.get(k, 0) for k in ("taken_back", "paid_on_paper")} == {"taken_back": 0, "paid_on_paper": 0, **want}, got


@pytest.mark.parametrize("no_835, want", [(0, {"refused": 20000}), (3000, {"refused": 17000, "paid_on_paper": 3000}), (None, {"refused": 12000, "paid_on_paper": 8000})])
def test_a_payment_reversed_and_then_refused_is_a_refusal_though_ema_still_shows_it(store, no_835, want):
    """The insurer reversed its payment and refused the service on the same remittance. EMA still shows the payment, on a check whose remittance
    is on file: the refusal is the whole charge, and nothing of it is money of an insurer on paper."""
    remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 12000)])))
    remit(store, claim(C1, ln(charge=-20000, paid=-8000, adj=[("CO", "45", -12000)]), st="22"), claim(C1, ln(adj=[("CO", "50", 20000)])), on="2026-04-01")
    ema(store, 1, ins_paid=8000, balance=0)
    store.conn.execute("UPDATE ema_lines SET ins_paid_no835 = ?", (no_835,))
    store.conn.commit()
    assert places(look(store)) == want


@pytest.mark.parametrize("second", ["stands", "answered again"])
def test_a_service_the_first_insurer_refused_since_is_no_money_of_another_insurer(store, second):
    """The first insurer paid, the second one paid the share, and the first took its payment back and refused the service. The second one's answer
    still says that another insurer paid the rest: that insurer's own word on file is a refusal, and a refusal has somebody to work it."""
    remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 10000), ("PR", "2", 2000)]), st="19"), on="2026-02-01")
    remit(store, claim(C1, ln(paid=2000, adj=[("OA", "23", 18000)]), st="2"), on="2026-02-10", payer=SECOND)
    remit(store, claim(C1, ln(charge=-20000, paid=-8000, adj=[("CO", "45", -10000), ("PR", "2", -2000)]), st="22"),
          claim(C1, ln(adj=[("CO", "50", 20000)]), st="19"), on="2026-04-01")
    if second == "answered again":
        remit(store, claim(C1, ln(charge=-20000, paid=-2000, adj=[("OA", "23", -18000)]), st="22"),
              claim(C1, ln(adj=[("OA", "23", 20000)])), on="2026-04-10", payer=SECOND)
    a = look(store)
    kept = 2000 if second == "stands" else 0
    assert places(a) == {**({"paid_ema_silent": kept} if kept else {}), "refused": 20000 - kept}
    group, = {g["payer_group"] for g in a["gap"]}
    assert gap(a) == [("refused", "CO-50", 20000 - kept)] and "supplement" not in group.lower(), group


@pytest.mark.parametrize("first", ["allowed", "not on file", "called it a copy"])
def test_what_another_insurer_paid_or_cut_stays_so_where_it_did_not_refuse(store, first):
    if first != "not on file":
        remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 10000), ("PR", "2", 2000)]) if first == "allowed" else ln(adj=[("OA", "18", 20000)]),
                           st="19"), on="2026-02-01")
    remit(store, claim(C1, ln(adj=[("OA", "23", 20000)])), on="2026-02-10", payer=SECOND)
    got = places(look(store))
    assert "refused" not in got
    assert got == ({"other_insurer": 20000} if first != "allowed" else {"paid_ema_silent": 8000, "price": 10000, "share_unknown": 2000}), got


@pytest.mark.parametrize("st", ["1", "2"])
def test_what_an_insurer_refused_beside_its_payment_is_its_own_whatever_the_next_one_calls_it(store, st):
    """The first insurer paid $80.00, cut $50.00 by its price and refused $50.00 (CO-96). The next one says that $100.00 is another insurer's, under
    claim status 1 or 2: the refusal stays the first one's (until 1 Jan 2027 nobody heard of it again where the next one said status 1)."""
    remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 5000), ("CO", "96", 5000), ("PR", "2", 2000)])), on="2026-02-01")
    remit(store, claim(C1, ln(paid=1000, adj=[("OA", "23", 10000), ("CO", "45", 8000), ("PR", "2", 1000)]), st=st), on="2026-02-10", payer=SECOND)
    a = look(store)
    assert places(a)["price"] == places(a)["refused"] == 5000
    assert [(g["part"], g["reason"], g["cents"], g["payer_group"]) for g in a["gap_lines"]] == [("refused", "CO-96", 5000, sc._group_kind(PAYER, "12")[0])]


def test_a_payment_reversed_and_made_again_with_its_recovery_put_off_is_paid_once(store):
    """The insurer paid $80.00, and reversed and paid it again twice, each time on one remittance. It put the recovery off each time by an
    entry below zero, and took the last reversal at once. The service was paid $80.00, and the patient paid the $30.00 left to them: the
    entries are no payment of their own."""
    paid = ln(paid=8000, adj=[("CO", "45", 9000), ("PR", "1", 3000)])
    back = ln(charge=-20000, paid=-8000, adj=[("CO", "45", -9000), ("PR", "1", -3000)])
    remit(store, claim(C1, paid))
    for on, plb in (("2026-03-19", [("WO", C1, -8000)]), ("2026-08-02", [("WO", C1, -8000)]), ("2026-12-19", [])):
        remit(store, claim(C1, back, st="22"), claim(C1, paid), on=on, plb=plb)
    ema(store, 1, ins_paid=8000, pat=3000)
    assert places(look(store)) == {"paid_posted": 8000, "price": 9000, "patient_paid": 3000}


def paper(store, n, code="99213", *, role="secondary", paid=0, svc="2026-01-05"):
    """An insurer's answer EMA posted on a claim line, whatever the remittances here hold."""
    store.conn.execute("INSERT INTO ema_line_payments (link, svc, cpt, check_no, posted, payer, payer_group, role, ins_paid) "
                       "VALUES (?,?,?,?, '2026-03-01', 'Testgap Supplement', 'Testgap Supplement', ?, ?)",
                       (F.link_no(n), svc, code, F.check_no(next(_N)), role, paid))
    store.conn.commit()


@pytest.mark.parametrize("answered", ["835", "paid on paper", "refused on paper"])
def test_a_second_insurer_that_answered_is_no_gap(store, answered):
    remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 9000), ("PR", "1", 3000)])))
    ema(store, 1, ins_paid=8000 + (3000 if answered == "paid on paper" else 0), balance=3000, second="Testgap Supplement")
    if answered == "835":
        remit(store, claim(C1, ln(adj=[("OA", "23", 17000), ("PR", "1", 3000)]), st="2"), on="2026-02-20", payer=SECOND)
    elif answered == "refused on paper":
        paper(store, 1)
    a = look(store)
    assert a["gap"] == [], gap(a)


@pytest.mark.parametrize("grp, code, who, answered", [("OA", "274", "Testgap Supplement", True), ("CO", "45", "Testgap Supplement", True),
                                                      ("PR", "1", "Testgap Supplement", False), ("OA", "274", F.PAYERS["bcbs"], False),
                                                      ("OA", "274", "Another Supplement", False)],
                         ids=["its own refusal", "its own price", "the patient's share", "the first insurer's", "another insurer's"])
def test_what_ema_took_off_under_the_second_insurers_name_is_its_answer(store, grp, code, who, answered):
    """The second insurer paid another line of the visit and $0 of this one. EMA has no payment row here, only what it took off for that insurer."""
    remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 9000), ("PR", "1", 3000)])))
    ema(store, 1, ins_paid=8000, balance=0, second="Testgap Supplement")
    store.conn.execute("INSERT INTO ema_line_reasons (link, svc, cpt, grp, code, payer, noncontractual, rows, first_posted, last_posted) "
                       "VALUES (?, '2026-01-05', '99213', ?, ?, ?, 3000, 1, '2026-03-01', '2026-03-01')", (F.link_no(1), grp, code, who))
    store.conn.commit()
    assert gap(look(store)) == ([] if answered else [("share_unasked", "never asked", 3000)])


def test_what_the_first_insurer_took_off_is_no_answer_of_a_second_plan_of_the_same_name(store):
    """EMA names one insurer twice, as first and as second: its own write-down says nothing of the second plan."""
    remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 9000), ("PR", "1", 3000)])))
    ema(store, 1, ins_paid=8000, balance=3000, second=PAYER)
    store.conn.execute("UPDATE ema_lines SET primary_payer = ?, secondary_payer = ?", (PAYER, PAYER))
    store.conn.execute("INSERT INTO ema_line_reasons (link, svc, cpt, grp, code, payer, contractual, rows, first_posted, last_posted) "
                       "VALUES (?, '2026-01-05', '99213', 'CO', '45', ?, 9000, 1, '2026-03-01', '2026-03-01')", (F.link_no(1), PAYER))
    store.conn.commit()
    assert gap(look(store)) == [("share_unasked", "never asked", 3000)]


@pytest.mark.parametrize("case", ["its check", "a check on file", "a check that paid nothing", "the first insurer's check", "another visit's line"])
def test_a_check_that_paid_the_visits_other_line_answered_this_one(store, case):
    """EMA posted $0.00 for the visit under the check by which the supplement paid the lesion. EMA spells its name another way on the charge."""
    remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 9000), ("PR", "1", 3000)])))
    ema(store, 1, ins_paid=8000, balance=3000, second="Testgap Supplement")
    who = "Testgap Supplement" if case != "the first insurer's check" else "Blue Cross Blue Shield"
    row = lambda svc, cpt, check, name, role, cents, on_file: store.conn.execute(      # noqa: E731
        "INSERT INTO ema_line_payments (link, svc, cpt, check_no, posted, payer, payer_group, role, ins_paid, in_835) VALUES (?,?,?,?, '2026-03-01', ?, ?, ?, ?, ?)",
        (F.link_no(1), svc, cpt, check, name + " of Ohio", name, role, cents, on_file))
    row("2026-01-05", "99213", F.check_no(70), "Blue Cross Blue Shield", "primary", 8000, 1)
    row("2026-01-05", "99213", F.check_no(71), who, "other", 0, int(case == "a check on file"))
    row("2026-01-06" if case == "another visit's line" else "2026-01-05", "11402", F.check_no(71), who, "other", 0 if case == "a check that paid nothing" else 2500,
        int(case == "a check on file"))
    store.conn.commit()
    assert gap(look(store)) == ([] if case == "its check" else [("share_unasked", "never asked", 3000)])


@pytest.mark.parametrize("balance, named", [(0, []), (1000, [("share_unasked", "never asked", 1000)])])
def test_a_line_ema_closed_with_a_payment_no_remittance_shows_asks_nobody_for_the_rest(store, balance, named):
    """EMA shows $20.00 of the $30.00 share paid by a check no remittance here carries. Where it closed the line with that payment, the rest was the
    payer's own price; where it still holds $10.00 open, the second insurer on file was never asked for it."""
    remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 9000), ("PR", "1", 3000)])))
    ema(store, 1, ins_paid=10000, balance=balance, second="Testgap Supplement")
    assert gap(look(store)) == named


@pytest.mark.parametrize("case", ["both plans paid", "sent the day the first one answered", "the same claim again", "nothing was sent to the second plan",
                                  "sent the day the last one came", "it refused"])
def test_a_second_plan_that_answers_as_a_first_one_does_has_answered(store, case):
    """Two plans of one insurer: the first paid $11.00 and left $40.00, the second paid $40.80 as if it came first and put $10.20 on the patient. Nobody
    owes those $10.20: the two paid more than the price."""
    remit(store, claim(C1, ln(paid=1100, adj=[("CO", "45", 14900), ("PR", "3", 4000)])), on="2026-02-01")
    if case != "nothing was sent to the second plan":
        send(store, F.claim_id(1, sub=2), ("99213", 20000), on={"sent the day the last one came": "2026-03-01", "sent the day the first one answered": "2026-02-01"}.get(
            case, "2026-02-10"), resp="S", payer=PAYER)
    second = ln(adj=[("CO", "197", 20000)]) if case == "it refused" else ln(paid=4080, adj=[("CO", "45", 14900), ("PR", "2", 1020)])
    remit(store, claim(C1 if case == "the same claim again" else F.claim_id(1, sub=2), second), on="2026-03-01")
    ema(store, 1, ins_paid=1100 if case == "it refused" else 5180, balance=0, second=PAYER)
    files_until(store, TODAY)
    got = gap(look(store))
    assert (not got) == (case in ("both plans paid", "sent the day the first one answered")) and all(g[0] == "share_unasked" for g in got), got


@pytest.mark.parametrize("how, reason", [("837", "claim sent, no answer"), ("19", "sent on by the first insurer, no answer"),
                                         ("", "never asked")])
def test_a_second_insurer_asked_and_silent_is_a_gap_once_its_answer_is_due(store, how, reason):
    remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 9000), ("PR", "1", 3000)]), st=how if how == "19" else "1"), on="2026-02-01")
    ema(store, 1, ins_paid=8000, balance=3000, second="Testgap Supplement")
    if how == "837":
        send(store, C1, ("99213", 20000), payer=SECOND, resp="S", on="2026-02-10")
    files_until(store, TODAY)
    assert gap(look(store)) == [("share_unasked", reason, 3000)]
    store.conn.execute("UPDATE transactions SET payment_date = '2026-06-01'")
    if how != "837":
        a = look(store)
        assert (gap(a) == []) == (how == "19")          # sent on four weeks ago: not due yet; never asked: due at once


def test_a_share_the_second_insurer_refused_is_a_gap_and_one_above_its_price_is_not(store):
    first = ln(paid=8000, adj=[("CO", "45", 9000), ("PR", "1", 3000)])
    remit(store, claim(C1, first), claim(F.claim_id(2), first), claim(F.claim_id(3), first))
    remit(store, claim(C1, ln(adj=[("OA", "23", 17000), ("CO", "197", 3000)]), st="2"),
          claim(F.claim_id(2), ln(adj=[("OA", "23", 17000), ("CO", "45", 3000)]), st="2"),
          claim(F.claim_id(3), ln(paid=1000, adj=[("OA", "23", 17000), ("CO", "45", 500), ("PR", "2", 1500)]), st="2"),
          on="2026-02-20", payer=SECOND)
    a = look(store)
    assert gap(a) == [("share_refused", "CO-197", 3000)]
    assert places(a) == {"paid_ema_silent": 25000, "price": 27000, "share_refused": 3000, "share_priced": 3500, "share_unknown": 1500}
    item(store, C1, group=sc._group_kind(SECOND, "12")[0])
    a = look(store)
    assert a["gap"] == [] and a["open"][("share_refused", "work_now")][:2] == (1, 3000)


MEDICAID = "TESTSTATE MEDICAID"


def shared(store, n, *second, payer=SECOND, code="99213", second_name=None, svc="2026-01-05", share=3000):
    """A service its first payer paid 80.00 of and left `share` of, and a second payer's answer to it."""
    remit(store, claim(F.claim_id(n), ln(code, paid=8000, adj=[("CO", "45", 12000 - share), ("PR", "2", share)], svc=svc)))
    remit(store, claim(F.claim_id(n), ln(code, adj=[("OA", "23", 20000 - share), *second], svc=svc), st="2", cfi="MC" if payer == MEDICAID else "12"),
          on="2026-02-20", payer=payer)
    if second_name:
        ema(store, n, code, ins_paid=8000, balance=share, second=second_name)


def test_medicaid_as_the_second_payer_owes_no_more_than_its_own_rate(store):
    """Its own usual payment of the code is 85.00, and the first payer paid 80.00: of a 30.00 share it owes 5.00. At 60.00 a
    visit it owes nothing, whatever reason it gives; with no usual payment of its own on file, nobody can say."""
    shared(store, 3, ("CO", "96", 3000), payer=MEDICAID)
    a = look(store)
    assert gap(a) == [("share_refused", "CO-96", 3000)] and (a["gap"][0]["value_cents"], a["gap"][0]["unsized_n"]) == (0, 1)
    own_rate(store, 8500)
    a = look(store)
    assert gap(a) == [("share_refused", "CO-96", 3000)] and a["gap"][0]["value_cents"] == 500
    own_rate(store, 6000)
    a = look(store)
    assert a["gap"] == [] and a["proved"][("share_refused", "medicaid_rate")][:3] == (1, 3000, 0)
    # a commercial second payer owes the share its first payer left: no such ceiling
    shared(store, 4, ("CO", "96", 3000))
    assert gap(look(store)) == [("share_refused", "CO-96", 3000)]


def own_rate(store, cents, code="99213"):
    """Medicaid's own payments of the code as a first payer, `cents` each."""
    store.conn.execute("DELETE FROM transactions WHERE payer_name = ? AND trace_number LIKE 'OWN%'", (MEDICAID,))
    store.conn.execute("DELETE FROM lines WHERE claim_key IN (SELECT claim_key FROM claims WHERE transaction_key NOT IN "
                       "(SELECT transaction_key FROM transactions))")
    store.conn.execute("DELETE FROM claims WHERE transaction_key NOT IN (SELECT transaction_key FROM transactions)")
    tk = [remit(store, claim(F.claim_id(100 + i), ln(code, paid=cents, adj=[("CO", "45", 20000 - cents)]), cfi="MC"), payer=MEDICAID,
                on="2026-01-20") for i in range(8)]
    store.conn.executemany("UPDATE transactions SET trace_number = 'OWN' || trace_number WHERE transaction_key = ?", [(t,) for t in tk])
    store.conn.commit()


@pytest.mark.parametrize("reason, second, why", [
    ("204", None, "patient_side"), ("204", SECOND, "patient_side"), ("27", None, "patient_side"), ("204", "TESTGAP OTHER PLAN", None),
    ("22", None, None), ("109", None, None), ("16", None, None)])
def test_a_share_the_second_plan_does_not_cover_is_the_patients(store, reason, second, why):
    """The first payer left it to the patient, and the supplement's plan does not cover it. Not where EMA names another
    insurer to ask, nor where the supplement wants something, or says another payer is to be billed."""
    shared(store, 3, ("PI", reason, 3000), second_name=second)
    a = look(store)
    if why:
        assert a["gap"] == [] and a["proved"][("share_refused", why)][:2] == (1, 3000)
    else:
        assert gap(a) == [("share_refused", f"PI-{reason}", 3000)]


def test_a_medicaid_members_share_is_never_the_patients(store):
    shared(store, 3, ("CO", "204", 3000), payer=MEDICAID)
    assert gap(look(store)) == [("share_refused", "CO-204", 3000)]


def test_a_code_the_second_payer_never_pays_needs_no_item(store):
    """Thirty answers of the year as the second payer, not one paid: its own record is the proof. Thirty of the first payer's
    say nothing of it, and one more it paid makes no difference to twenty-nine."""
    for n in range(3, 32):
        shared(store, n, ("CO", "96", 3000), code="77436")
    a = look(store)
    assert [g[:2] for g in gap(a)] == [("share_refused", "CO-96")] and a["gap"][0]["n"] == 29 and a["gap"][0]["value_cents"] == 87000
    shared(store, 32, ("CO", "96", 3000), code="77436")
    a = look(store)
    assert a["gap"] == [] and a["proved"][("share_refused", "never_pays")][:3] == (30, 90000, 0)
    assert a["never_pays"][0]["payer"].startswith(ed.AS_SECOND) and a["never_pays"][0]["answered"] == 30


def test_an_earlier_payment_within_the_share_the_newest_answer_leaves_is_part_of_that_price(store):
    remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 9000), ("PR", "1", 3000)])), on="2026-02-01")
    remit(store, claim(C1, ln(adj=[("CO", "45", 9000), ("PR", "1", 11000)])), on="2026-03-01")
    assert places(look(store)) == {"paid_ema_silent": 8000, "price": 9000, "share_unknown": 3000}


def test_a_refusal_paid_on_paper_or_by_the_patient_is_not_open(store):
    remit(store, claim(C1, ln(adj=[("CO", "197", 20000)])))
    ema(store, 1, ins_paid=9000, pat=1000)
    a = look(store)
    assert places(a) == {"paid_on_paper": 9000, "patient_paid": 1000, "refused": 10000}


# ---------------------------------------------------------------------------------------------------- sent, never answered
def test_a_claim_sent_with_no_answer_is_a_gap_and_its_claim_item_holds_it(store):
    send(store, C1, ("99213", 20000), ("11102", 10000))
    ema(store, 1)
    ema(store, 1, "11102", charges=10000)
    a = look(store)
    assert sorted(gap(a)) == [("no_answer", "sent, no answer", 30000)] and a["no_answer"]["no_answer"] == (2, 30000)
    item(store, C1, code="99213", signal="NO_ANSWER")
    a = look(store)
    assert a["gap"] == [] and a["open"][("no_answer", "work_now")][:2] == (2, 30000)


def test_a_line_emas_books_say_was_billed_and_no_file_answers_is_a_gap(store):
    ema(store, 1)
    assert gap(look(store)) == [("no_answer", "billed in EMA, no claim file", 20000)]


@pytest.mark.parametrize("how, key", [
    ("paper", "paid_on_paper"), ("paper_share", "answered_on_paper"), ("void", "cancelled"), ("void_837", "cancelled"), ("patient", "patient_only"),
    ("pat_paid", "patient_paid"), ("whole", "claim_answered_whole"), ("other_code", "answered_other_code"), ("zero", "no_charge")])
def test_a_service_with_no_answer_of_its_own_has_a_named_place(store, how, key):
    kw = {"paper": dict(ins_paid=5000), "paper_share": dict(answers=1), "void": dict(cls="void"), "patient": dict(ins_charges=0), "pat_paid": dict(pat=20000),
          "zero": dict(charges=0), "whole": dict(ins_paid=20000), "other_code": dict(ins_paid=20000)}.get(how, {})
    ema(store, 1, **kw)
    if how == "void_837":
        send(store, C1, ("99213", 20000), on="2026-01-06")
        send(store, C1, ("99213", 20000), on="2026-01-20", freq="8")
    elif how == "whole":
        remit(store, claim(C1, st="1", charge=20000, paid=20000))
    elif how == "other_code":
        remit(store, claim(C1, ln("99212", 20000, 20000)))
    a = look(store)
    assert a["gap"] == [], gap(a)
    assert a["no_answer"][key][0] == 1


@pytest.mark.parametrize("now", [0, 20000])
def test_a_charge_the_practice_took_off_the_visit_is_no_open_claim(store, now):
    """Billed on the first claim, then taken off: EMA charges nothing for it any more, and the claim sent again leaves it out."""
    send(store, C1, ("99213", 20000), ("17313", 50000), on="2026-01-06")
    send(store, C1, ("17313", 50000), on="2026-03-20")
    ema(store, 1, charges=now, balance=now)
    ema(store, 1, "17313", charges=50000, ins_paid=50000)
    remit(store, claim(C1, ln("17313", 50000, 50000)), on="2026-04-01")
    files_until(store, TODAY)
    a = look(store)
    if now:
        assert gap(a) == [("no_answer", "the payer's answer leaves the line out", 20000)]
    else:
        assert a["gap"] == [] and a["no_answer"] == {"cancelled": (1, 20000)}


@pytest.mark.parametrize("charge, together", [(30000, True), (29000, False)])
def test_one_line_at_the_charges_of_two_services_answers_both(store, charge, together):
    """A payer that answers two services of a day on one line, at their two charges together."""
    send(store, C1, ("17311", 20000), ("17312", 10000))
    remit(store, claim(C1, ln("17312", charge, 15000, [("CO", "45", charge - 15000)])))
    files_until(store, TODAY)
    a = look(store)
    if together:
        assert a["gap"] == [] and a["no_answer"] == {"answered_other_code": (1, 20000)}
    else:
        assert gap(a) == [("no_answer", "the payer's answer leaves the line out", 20000)]


def test_a_claim_sent_last_week_is_not_due_yet(store):
    send(store, C1, ("99213", 20000), on="2026-06-25")
    store.conn.execute("UPDATE lines_837 SET service_date = '2026-06-24'")
    a = look(store)
    assert a["gap"] == [] and a["proved"][("no_answer", "not_due")][:2] == (1, 20000)


# while no new files arrive, an answer that came since cannot be seen here: the figure must not grow by itself each day
@pytest.mark.parametrize("reach, due", [("2026-03-17", False), ("2026-03-18", True)])
def test_a_second_insurers_answer_is_due_by_the_day_the_files_reach(store, reach, due):
    """The first insurer sent the claim on, on 1 February; its answer is due 45 days later. Today is 30 June."""
    remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 9000), ("PR", "1", 3000)]), st="19"), on="2026-02-01")
    ema(store, 1, ins_paid=8000, balance=3000, second="Testgap Supplement")
    files_until(store, reach)
    a = look(store)
    assert gap(a) == ([("share_unasked", "sent on by the first insurer, no answer", 3000)] if due else [])
    assert (("share_unasked", "not_due") in a["proved"]) is not due


@pytest.mark.parametrize("sent", [True, False])
def test_a_claims_answer_is_due_by_the_day_the_files_reach(store, sent):
    """A claim sent, or billed in EMA with no claim file here, that no payer answered: today is long past the day its answer is due."""
    from remitwatch.ema_checks import g8_due, sent_due
    if sent:
        send(store, C1, ("99213", 20000), on="2026-01-06")
        day = sent_due({}, sc._group_kind(PAYER, "12")[0], "2026-01-05", "2026-01-06")
    else:
        ema(store, 1, balance=20000)
        day = g8_due({}, "Blue Cross Blue Shield", "2026-01-06")[1]
    assert "2026-01-06" < day < "2026-06-01"
    files_until(store, sc._add(day, -1))
    a = look(store)
    assert a["gap"] == [] and a["proved"][("no_answer", "not_due")][:2] == (1, 20000)
    files_until(store, day)
    assert [(p, c) for p, _why, c in gap(look(store))] == [("no_answer", 20000)]


def test_with_no_remittance_on_file_at_all_the_calendar_counts(store):
    send(store, C1, ("99213", 20000), on="2026-01-06")
    assert [(p, c) for p, _why, c in gap(look(store))] == [("no_answer", 20000)]


def test_a_remittance_dated_in_the_future_makes_nothing_due(store):
    send(store, C1, ("99213", 20000), on="2026-06-25")
    store.conn.execute("UPDATE lines_837 SET service_date = '2026-06-24'")
    files_until(store, "2027-06-30")
    assert look(store)["gap"] == []


def test_a_line_closed_in_ema_with_no_answer_is_a_gap_of_its_own(store):
    ema(store, 1, balance=0)
    assert gap(look(store)) == [("no_answer_closed", "billed in EMA, no claim file", 20000)]


def test_a_remittances_day_beside_the_files_is_the_same_service_on_another_day(store):
    send(store, C1, ("99213", 20000))
    remit(store, claim(C1, ln(svc="2026-01-06", paid=9000, adj=[("CO", "45", 11000)])))
    files_until(store, TODAY)
    a = look(store)
    assert a["gap"] == [] and a["no_answer"] == {"answered_other_day": (1, 20000)}
    send(store, C1, ("99213", 20000))                           # (the bill's one answer speaks for one service, never two)
    send(store, C1, ("11102", 20000))
    assert gap(look(store)) == [("no_answer", "the payer's answer leaves the line out", 20000)]


def test_a_refusal_only_emas_postings_show_is_a_part_of_its_own(store):
    ema(store, 1, answers=1, balance=15000, pat=5000)
    link = store.conn.execute("SELECT link FROM ema_lines").fetchone()[0]
    store.conn.execute("UPDATE ema_lines SET denial_first_posted = '2026-02-10'")
    store.conn.execute("INSERT INTO ema_line_reasons (link, svc, cpt, grp, code, noncontractual, rows) VALUES (?, '2026-01-05', '99213', 'CO', '197', 15000, 1)",
                       (link,))
    a = look(store)
    assert gap(a) == [("refused_on_paper", "CO-197", 15000)] and a["gap"][0]["deadline"] == "inside"
    assert a["no_answer"] == {"answered_on_paper": (1, 5000), "refused_on_paper": (1, 15000)}
    item(store, C1, signal="EMA_DENIED")
    a = look(store)
    assert a["gap"] == [] and a["open"][("refused_on_paper", "work_now")][:2] == (1, 15000)


# ---------------------------------------------------------------------------- what detection decided on a claim never answered
def decided(store, claim_id, verdict, why="x", *, services=None, link=None, due=None) -> None:
    from remitwatch import claim_verdicts as cv
    for sql in cv.DDL:
        store.conn.execute(sql)
    if claim_id:
        store.conn.execute(f"INSERT INTO {cv.TABLE} (claim, bill, link, verdict, why, due, services) VALUES (?, ?, ?, ?, ?, ?, ?)",
                           (claim_id, sc.bill_of(claim_id) or claim_id, link, verdict, why, due,
                            json.dumps([list(x) for x in services]) if services else None))
    store.conn.commit()


def test_a_claim_nothing_judged_is_the_gap_and_says_so(store):
    """Three services sent months ago to a Medicare Advantage plan, on no remittance, not in EMA, with no item: once the
    run's decisions are on file, a claim without one is one nothing judged, whatever its size."""
    send(store, C1, ("99214", 25000), ("11102", 12000), ("88305", 9000), payer="TESTGAP MEDICARE ADVANTAGE", on="2026-03-29")
    assert gap(look(store)) == [("no_answer", "sent, no answer", 46000)]
    decided(store, None, None)
    a = look(store)
    assert gap(a) == [("no_answer", "nothing judged it: sent, no answer", 46000)] and a["verdicts"]["on"] and a["gap"][0]["n"] == 3


@pytest.mark.parametrize("verdict, why", [("waiting", "not_due"), ("answered_in_ema", "answered_in_ema"), ("newer_bill", "another_bill"),
                                          ("another_bill", "another_bill"), ("cancelled", "cancelled"), ("nothing_owed", "nothing_owed"),
                                          ("policy", "never_pays")])
def test_a_claim_detection_judged_settled_needs_no_item(store, verdict, why):
    send(store, C1, ("99213", 20000), ("11102", 10000))
    decided(store, C1, verdict)
    a = look(store)
    assert a["gap"] == [] and a["proved"][("no_answer", why)][:2] == (2, 30000)
    store.conn.execute("DELETE FROM claim_verdicts")            # one of its services only: the other is still nobody's
    decided(store, C1, verdict, services=[("2026-01-05", "11102")])
    a = look(store)
    assert gap(a) == [("no_answer", "nothing judged it: sent, no answer", 20000)] and a["proved"][("no_answer", why)][:2] == (1, 10000)


@pytest.mark.parametrize("verdict, reason", [("listed", "listed, and no item holds the line"),
                                             ("status_only", "EMA calls it denied or closed, no answer on file"),
                                             ("answered", "the payer's answer leaves the line out")])
def test_a_decision_that_settles_nothing_leaves_the_claim_in_the_gap_by_its_name(store, verdict, reason):
    send(store, C1, ("99213", 20000))
    decided(store, C1, verdict)
    assert gap(look(store)) == [("no_answer", reason, 20000)]


def test_a_claim_nothing_on_file_can_answer_is_held_apart_with_its_why(store):
    """Counted by why, never proved settled and never a gap; a payment of the same service on another claim explains it first."""
    send(store, C1, ("99213", 20000))
    send(store, F.claim_id(5), ("99213", 10000), name=("TESTPATIENT", "GAMMA"))
    decided(store, C1, "unseen", "payer_remittances_stop")
    decided(store, F.claim_id(5), "unseen", "production_stale")
    a = look(store)
    assert a["gap"] == [] and a["open"][("no_answer", "cant_check")][:2] == (2, 30000)
    assert a["unseen"] == {"payer_remittances_stop": (1, 20000), "production_stale": (1, 10000)}
    remit(store, claim(F.claim_id(9), ln(charge=10000, paid=6000, adj=[("CO", "45", 4000)]), name=("TESTPATIENT", "GAMMA")))
    a = look(store)
    assert a["unseen"] == {"payer_remittances_stop": (1, 20000)} and a["proved"][("no_answer", "another_bill")][:2] == (1, 10000)
    assert "payer_remittances_stop" in ed.words(a)


@pytest.mark.parametrize("said, how, proved", [
    (dict(ins_paid=11000, balance=0), None, True), (dict(ins_paid=0, answers=1, pat=20000, balance=0), None, True),
    (dict(ins_paid=0, answers=1, balance=5000), None, True),                                # the patient's share is open, nothing of the payer's
    (dict(ins_paid=0, answers=1, balance=20000), "refused", False),                         # refused, with all of it open
    (dict(ins_paid=0, answers=0, balance=0), None, False), (dict(ins_paid=0, answers=0, balance=20000), None, False),
    (dict(ins_paid=11000, balance=0), "the center's", False), (dict(ins_paid=11000, balance=0), "another day", False),
    (dict(ins_paid=11000, balance=0), "another patient", False)])
def test_an_answer_on_emas_visit_that_has_no_claim_number_answers_the_claim(store, said, how, proved):
    """EMA's export calls the claim closed, and its visit has no claim number: the claim file names the patient, the day and the charge, so the
    visit and the answer posted on it are found."""
    c = store.conn
    send(store, C1, ("99213", 20000))
    c.execute("UPDATE claims_837 SET person_key = '77'")
    ema(store, 1, bill="", link=8801, svc="2026-01-06" if how == "another day" else "2026-01-05", **said)
    c.execute("UPDATE ema_lines SET bill = NULL, person = ?, facility = ?, denial_first_posted = ?",
              ("78" if how == "another patient" else "77", int(how == "the center's"), "2026-02-10" if how == "refused" else None))
    decided(store, C1, "status_only", "exports_closed")
    a = look(store)
    if proved:
        assert a["gap"] == [] and a["proved"][("no_answer", "answered_in_ema")][:2] == (1, 20000)
    else:
        assert [g for g in gap(a) if g[1].startswith("EMA calls it")] == [("no_answer", "EMA calls it denied or closed, no answer on file", 20000)]


def test_the_surgery_centers_own_claims_wait_where_nobody_can_see_their_answer(store):
    """Its remittances go to another payee: what EMA shows no answer for is not a claim somebody forgot."""
    cid = F.claim_id(8, facility=True)
    send(store, cid, ("11102", 5000))
    a = look(store)
    assert a["gap"] == [] and a["open"][("no_answer", "cant_check")][:2] == (1, 5000) and a["unseen"] == {"surgery_center": (1, 5000)}
    decided(store, cid, "cancelled")                                                        # what somebody decided stands before it
    a = look(store)
    assert a["unseen"] == {} and a["proved"][("no_answer", "cancelled")][:2] == (1, 5000)
    from remitwatch.insights import UNSEEN_WORDS
    assert "surgery center" in UNSEEN_WORDS["surgery_center"]


def test_a_decision_on_emas_claim_is_found_by_its_number(store):
    ema(store, 1)
    link = store.conn.execute("SELECT link FROM ema_lines").fetchone()[0]
    decided(store, f"link:{link}", "another_bill", link=link)
    a = look(store)
    assert a["gap"] == [] and a["proved"][("no_answer", "another_bill")][:2] == (1, 20000)


GAMMA = ("TESTPATIENT", "GAMMA")


@pytest.mark.parametrize("parts, state, held", [
    (("26", "TC"), "work_now", True), (("26", "TC"), "waiting", True), (("26", "TC"), "expired", True), (("26", "TC"), "done", False), (("26", "TC"), None, False),
    (("26",), "work_now", False), (("",), "work_now", True), (("",), "done", False)])
def test_a_payment_taken_back_for_a_service_billed_again_is_worked_on_the_new_claim(store, parts, state, held):
    """1 Jan 2027, one real pathology service: paid whole, billed again in its two parts on another claim, the parts refused, then the first payment
    taken back. Both refused parts had their row, whose page says the payment went back; the account asked who works the payment. It is worked there, as
    long as the new claim stands for the whole service and its refusal has an item: one closed because the first claim had paid holds nothing."""
    remit(store, claim(C1, ln("88305", 20000, 8000, [("CO", "45", 12000)]), name=GAMMA), on="2026-01-20")
    remit(store, *(claim(F.claim_id(9, n), ln("88305", 10000, 0, [("CO", "B20", 10000)], mods=json.dumps([part]) if part else None), name=GAMMA) for n, part in enumerate(parts, 1)),
          on="2026-02-20")
    remit(store, claim(C1, ln("88305", -20000, -8000, [("CO", "45", -12000)]), st="22", name=GAMMA), on="2026-03-20")
    if state:
        item(store, F.claim_id(9), "88305", state=state, status="resolved" if state == "done" else "open", auto="Paid on another claim" if state == "done" else None)
    a = look(store)
    assert a["proved"].get(("taken_back", "another_bill"), (0, 0))[:2] == ((1, 8000) if held else (0, 0)), (gap(a), a["proved"])
    assert (("taken_back", "reversal", 8000) in gap(a)) is not held


def test_a_claim_refused_under_another_bill_is_accounted_there(store):
    """The same service of the same patient on a claim made again: its payer refused that one, so the first is no claim never
    answered; the refusal itself is still the gap's."""
    send(store, C1, ("99213", 20000), name=("TESTPATIENT", "GAMMA"))
    remit(store, claim(F.claim_id(9), ln(adj=[("CO", "197", 20000)]), name=("TESTPATIENT", "GAMMA")))
    files_until(store, TODAY)
    a = look(store)
    assert gap(a) == [("refused", "CO-197", 20000)] and a["proved"][("no_answer", "another_bill")][:2] == (1, 20000)


# ---------------------------------------------------------------------------------------------------- the proved reasons
@pytest.mark.parametrize("line, why", [
    (ln("3074F", 1, 0, [("CO", "96", 1)]), "no_charge"), (ln("99213", 100, 0, [("CO", "97", 100)]), "no_charge"),
    (ln("99024", 5000, 0, [("CO", "97", 5000)]), "no_charge"), (ln("G9999", 5000, 0, [("CO", "246", 5000)]), "no_charge")])
def test_a_code_that_only_reports_needs_no_item(store, line, why):
    remit(store, claim(C1, line))
    a = look(store)
    assert a["gap"] == [] and list(a["proved"]) == [("refused", why)]


def test_a_refusal_of_a_claim_the_practice_cancelled_needs_no_item(store):
    remit(store, claim(C1, ln(adj=[("CO", "197", 20000)])))
    files_until(store, TODAY)                                   # (an answer to either claim would be on file by now)
    send(store, C1, ("99213", 20000), on="2026-01-06")
    send(store, C1, ("99213", 20000), on="2026-03-06", freq="8")
    a = look(store)
    assert a["gap"] == [] and list(a["proved"]) == [("refused", "cancelled")]
    send(store, C2, ("99213", 20000), on="2026-03-06")          # sent again the same day under a new claim id: it stands
    assert gap(look(store)) == [("refused", "CO-197", 20000)]


def test_a_service_paid_on_another_claim_of_the_patient_needs_no_item(store):
    remit(store, claim(C1, ln(adj=[("CO", "18", 20000)])))
    remit(store, claim(F.claim_id(7), ln(paid=9000, adj=[("CO", "45", 11000)]), name=person(C1)))
    a = look(store)
    assert a["gap"] == [] and list(a["proved"]) == [("refused", "another_bill")]
    # the other claim's payment taken back since: it pays nothing
    remit(store, claim(F.claim_id(7), ln(charge=-20000, paid=-9000, adj=[("CO", "45", -11000)]), st="22", name=person(C1)),
          on="2026-04-01")
    assert ("refused", "CO-18", 20000) in gap(look(store))


def test_the_readers_half_is_not_paid_by_the_laboratorys(store):
    remit(store, claim(C1, ln("88305", adj=[("CO", "197", 20000)], mods="26")))
    remit(store, claim(F.claim_id(7), ln("88305", paid=9000, adj=[("CO", "45", 11000)], mods="TC"), name=person(C1)))
    assert gap(look(store)) == [("refused", "CO-197", 20000)]
    remit(store, claim(F.claim_id(8), ln("88305", paid=9000, adj=[("CO", "45", 11000)], mods="26"), name=person(C1)))
    assert gap(look(store)) == []


def test_the_surgery_centers_claim_proves_nothing_of_the_practices_own(store):
    remit(store, claim(C1, ln("11102", adj=[("CO", "197", 20000)])))
    remit(store, claim(F.claim_id(7, facility=True), ln("11102", paid=9000, adj=[("CO", "45", 11000)]), name=person(C1)))
    a = look(store)
    assert gap(a) == [("refused", "CO-197", 20000)] and not a["gap"][0]["facility"]
    remit(store, claim(F.claim_id(8, facility=True), ln("11102", charge=5000, adj=[("CO", "197", 5000)])))
    assert {(g["facility"], g["cents"]) for g in look(store)["gap"]} == {(False, 20000), (True, 5000)}


def test_another_patients_claim_of_the_same_day_and_code_proves_nothing(store):
    remit(store, claim(C1, ln(adj=[("CO", "18", 20000)])),
          claim(F.claim_id(7), ln(paid=9000, adj=[("CO", "45", 11000)]), name=("TESTPATIENT", "BETA")))
    assert gap(look(store)) == [("refused", "CO-18", 20000)]


def test_the_twin_of_an_ema_claim_that_was_answered_needs_no_item(store):
    ema(store, 1, link=F.link_no(1), twin=F.link_no(2))
    ema(store, 2, link=F.link_no(2), twin=F.link_no(1), ins_paid=9000)
    a = look(store)
    assert a["gap"] == [] and a["proved"][("no_answer", "another_bill")][:2] == (1, 20000)


# ---------------------------------------------------------------------------------------------------- the payer's usual price
def usual(store, code="99213", cents=11000, *, share=0.9, n=40, year="2026"):
    store.conn.execute("INSERT INTO payer_rates (payer_group, payer_kind, year, code, tier, mode_cents, median_cents, n, mode_share, pos_class) "
                       "VALUES (?, 'commercial', ?, ?, 'unknown', ?, ?, ?, ?, 'office')",
                       (sc._group_kind(PAYER, "12")[0], year, code, cents, cents, n, share))
    store.conn.commit()


def test_a_refusal_is_valued_at_what_the_payer_usually_pays(store):
    usual(store)
    remit(store, claim(C1, ln(adj=[("CO", "197", 20000)])))
    g = look(store)["gap"][0]
    assert (g["cents"], g["value_cents"], g["unsized_n"]) == (20000, 11000, 0)
    remit(store, claim(F.claim_id(2), ln("11102", 9000, 0, [("CO", "197", 9000)])))
    g = look(store)["gap"][0]
    assert (g["cents"], g["value_cents"], g["unsized_n"], g["unsized_cents"]) == (29000, 11000, 1, 9000)


def plan_price(store, lk, cents, *, source="plan", priced=1, units=1, last=None, moved=None, was=None, year="2026", day=None):
    """What the insurer map knows of the plan behind a line: its price for one unit (imap_cells), and the line itself
    (imap_lines, `priced`: a full price can be read on it)."""
    from remitwatch import insurer_map as im
    c = store.conn
    assert im.ensure_schema(c)
    c.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (im.INFO_KEY, '{"version": "%s"}' % im.VERSION))
    n = next(_N)
    c.execute("INSERT INTO imap_cells (cell_id, plan_id, code, part, place, clinician, price_year, price_cents, price_from, last_cents, "
              "moved_month, moved_from_cents) VALUES (?, ?, 'C', '', 'office', 'physician', ?, ?, ?, ?, ?, ?)",
              (n, f"plan{n}", year, cents, source, last, moved, was))
    on, allowed = c.execute("SELECT service_date, paid_cents FROM lines WHERE line_key = ?", (lk,)).fetchone()
    c.execute("INSERT INTO imap_lines (cell_id, year, per_cents, line_key, priced, day, units, beside) VALUES (?,?,?,?,?,?,?,0)",
              (n, (day or on)[:4], allowed // units, lk, priced, day or on, units))
    c.commit()


def test_an_allowed_amount_below_the_plans_own_price_is_short_and_a_small_one_is_not(store):
    usual(store, cents=99900)                   # the payer group's record says nothing of this plan's price
    tk = remit(store, claim(C1, ln(paid=7000, adj=[("CO", "45", 13000)])), claim(F.claim_id(2), ln(paid=10950, adj=[("CO", "45", 9050)])),
               claim(F.claim_id(3), ln(paid=11000, adj=[("CO", "45", 9000)])))
    for i in range(3):
        plan_price(store, f"{tk}-{i}-0", 11000)
    a = look(store)
    assert gap(a) == [("short", "below the plan's price", 4000)] and a["gap"][0]["value_cents"] == 4000
    assert places(a) == {"paid_ema_silent": 28950, "short": 4000, "price": 27050}
    assert a["price"] == {"compared": (3, 13000 + 9050 + 9000)}


def test_a_short_payment_of_several_units_is_held_against_all_of_them(store):
    tk = remit(store, claim(C1, ln(paid=20000, charge=60000, units=3, adj=[("CO", "45", 40000)])))
    plan_price(store, f"{tk}-0-0", 11000, units=3)
    assert gap(look(store)) == [("short", "below the plan's price", 13000)]


@pytest.mark.parametrize("day, gap_cents", [("2026-01-05", 0), ("2026-05-05", 4000), ("2025-11-05", 2000), ("2024-11-05", None)])
def test_the_price_is_the_one_of_the_day_of_service(store, day, gap_cents):
    """The plan paid 90.00 in 2025, 70.00 until April 2026 and 110.00 since; the line was allowed 70.00."""
    tk = remit(store, claim(C1, ln(paid=7000, adj=[("CO", "45", 13000)], svc=day)))
    plan_price(store, f"{tk}-0-0", 11000, last=9000, moved="2026-04", was=7000)
    a = look(store)
    assert [g["cents"] for g in a["gap"]] == ([gap_cents] if gap_cents else [])
    assert a["price"] == {"no_record" if gap_cents is None else "compared": (1, 13000)}


@pytest.mark.parametrize("kw, key", [({"source": "differ"}, "no_record"), ({"source": "few"}, "no_record"), ({"priced": 0}, "own_rule"), (None, "no_record")])
def test_a_price_no_record_can_be_held_against_is_counted_never_called_right(store, kw, key):
    usual(store)                                # (the payer group's record is another plan's price)
    tk = remit(store, claim(C1, ln(paid=7000, adj=[("CO", "45", 13000)])))
    if kw is not None:
        plan_price(store, f"{tk}-0-0", 11000, **kw)
    a = look(store)
    assert a["gap"] == [] and a["price"] == {key: (1, 13000)}


def test_a_later_procedure_paid_half_is_the_price_rule(store):
    tk = remit(store, claim(C1, ln("17000", 40000, 30000, [("CO", "45", 10000)]), ln("11102", 20000, 5500, [("CO", "45", 14500)])))
    plan_price(store, f"{tk}-0-0", 30000)
    plan_price(store, f"{tk}-0-1", 11000)
    a = look(store)
    assert a["gap"] == [] and a["proved"][("short", "price_rule")][:2] == (1, 5500)


# an insurer pays the first procedure of a day in full and a later one in part, whichever claim each was billed on
DAY = "2026-01-05"
BESIDE = {                      # the day's other answer: what the payer allowed it, and whether that explains a half price
    "a_dearer_one_on_another_claim": (dict(), True),
    "a_dearer_one_on_the_same_claim": (dict(same_bill=True), True),
    "nothing_else": (None, False),
    "a_cheaper_one_cut_as_well": (dict(paid=12000), False),                 # both were cut: the day's first procedure was not paid in full
    "one_allowed_as_much": (dict(paid=30000), False),
    "one_paid_in_full_that_was_worth_less": (dict(paid=35000), False),      # the cheaper one was paid in full: the day is short of the difference's half
    "one_worth_nearly_as_much": (dict(paid=59000), True),                   # (that half is under three percent)
    "one_of_another_day": (dict(svc="2026-01-06"), False),
    "another_patients": (dict(name=("OTHERPATIENT", "GAMMA")), False),
    "another_insurers": (dict(payer=SECOND), False),
    "a_visit": (dict(code="99215"), False),                                 # no insurer cuts a procedure because of a visit, a drug or the laboratory
    "one_taken_back_since": (dict(back=True), False),
    "one_cut_since": (dict(since=20000), False),
}


def other_procedure(store, *, code="14040", paid=70000, svc=DAY, name=None, payer=PAYER, same_bill=False, back=False, since=None):
    """Another answer of the insurers for a service of that day; `back`: reversed since, `since`: answered again at this amount."""
    pcn = F.claim_id(1, sub=2) if same_bill else F.claim_id(7)
    who = dict(name=name or person(C1))
    first = ln(code, 90000, paid, [("CO", "45", 90000 - paid)], svc=svc, allowed=paid)
    remit(store, claim(pcn, first, **who), on="2026-02-02", payer=payer)
    if back or since is not None:
        remit(store, claim(pcn, ln(code, -90000, -paid, [("CO", "45", paid - 90000)], svc=svc), st="22", **who),
              *([claim(pcn, ln(code, 90000, since, [("CO", "45", 90000 - since)], svc=svc, allowed=since), **who)] if since else []), on="2026-04-02", payer=payer)


@pytest.mark.parametrize("reason", ["45", "59"])
@pytest.mark.parametrize("beside", list(BESIDE))
@pytest.mark.parametrize("how", ["lowered", "short"])
def test_a_half_price_is_right_only_beside_a_dearer_procedure_of_the_day(store, how, beside, reason):
    """The service is worth 600.00 and was allowed 300.00, at once or after the insurer took a first payment back."""
    kw, right = BESIDE[beside]
    half = ln("17311", 100000, 30000, [("CO", "45", 70000)] if reason == "45" else [("CO", "45", 40000), ("CO", "59", 30000)], svc=DAY, allowed=30000)
    if how == "short":
        plan_price(store, f"{remit(store, claim(C1, half))}-0-0", 60000)
    else:
        remit(store, claim(C1, ln("17311", 100000, 60000, [("CO", "45", 40000)], svc=DAY, allowed=60000)))
        remit(store, claim(C1, ln("17311", -100000, -60000, [("CO", "45", -40000)], svc=DAY), st="22"), claim(C1, half), on="2026-03-01")
    if kw is not None:
        other_procedure(store, **kw)
    a = look(store)
    mine = [g["cents"] for g in a["gap_lines"] if (g["part"], g["code"]) == (how, "17311")]
    if right:
        assert mine == [] and a["proved"][(how, "price_rule")][:2] == (1, 30000)
    else:
        assert mine == [30000] and (how, "price_rule") not in a["proved"]


@pytest.mark.parametrize("asks, right", [(70000, True), (59000, True), (50000, False), (None, False)])
def test_where_both_were_cut_the_days_missing_half_is_the_dearer_ones_item(store, asks, right):
    """The insurer cut both procedures of the day to half. One is owed its other half: where the dearer one has its item, this one is rightly a later one."""
    tk = remit(store, claim(C1, ln("17311", 100000, 30000, [("CO", "45", 70000)], svc=DAY, allowed=30000)))
    plan_price(store, f"{tk}-0-0", 60000)
    other_procedure(store, paid=(asks or 70000) // 2)
    lk = store.conn.execute("SELECT line_key FROM lines WHERE procedure_code = '14040'").fetchone()[0]
    if asks:
        item(store, F.claim_id(7), "14040", signal="UNDERPAID_VS_OWN_RATE", category="underpayment", line_key=lk, expected_cents=asks)
    a = look(store)
    assert [g["code"] for g in a["gap_lines"]] == ([] if right else ["17311"])


@pytest.mark.parametrize("allowed, right", [(90000, True), (60000, False)], ids=["the_second_unit_at_half", "both_units_at_half"])
def test_the_units_of_one_line_are_the_days_procedures_too(store, allowed, right):
    tk = remit(store, claim(C1, ln("17311", 200000, allowed, [("CO", "45", 200000 - allowed)], svc=DAY, units=2, allowed=allowed)))
    plan_price(store, f"{tk}-0-0", 60000, units=2)
    a = look(store)
    assert [g["cents"] for g in a["gap"]] == ([] if right else [60000])


@pytest.mark.parametrize("part", [0.7, 0.9])
def test_a_price_cut_in_no_such_part_is_not_explained_by_the_day(store, part):
    tk = remit(store, claim(C1, ln("17311", 100000, int(60000 * part), [("CO", "45", 100000 - int(60000 * part))], svc=DAY)))
    plan_price(store, f"{tk}-0-0", 60000)
    other_procedure(store)
    assert [g["cents"] for g in look(store)["gap"]] == [60000 - int(60000 * part)]


# ----------------------------------------------------------------------------------- a code the payer never pays, by its own record
def answers(store, n, paid=0, *, code="G2211", payer=PAYER, frm=100, year="2026", adj=("CO", "97"), share=False, cfi="12"):
    """`n` answers of a payer to a code, `paid` of them paid (or left as the patient's share), the rest refused."""
    out = []
    for i in range(n):
        x = [] if i >= paid else ([("PR", "1", 2000)] if share else [])
        got = 0 if i >= paid or share else 2000
        out.append(claim(F.claim_id(frm + i), ln(code, 2000, got, x if i < paid else [(*adj, 2000)], svc=f"{year}-01-05"), cfi=cfi))
    remit(store, *out, on=f"{year}-02-01", payer=payer)


@pytest.mark.parametrize("n, paid, share, never", [(30, 0, False, True), (29, 0, False, False), (50, 1, False, True), (50, 2, False, False),
                                                   (50, 2, True, False)])
def test_a_refusal_of_a_code_the_payer_never_pays_is_proved_by_the_payers_own_record(store, n, paid, share, never):
    answers(store, n, paid, share=share)
    a = look(store)
    refused = n - paid
    if never:
        assert a["gap"] == [] and a["proved"][("refused", "never_pays")][:3] == (refused, refused * 2000, 0)
        assert a["never_pays"] == [{"payer_group": sc._group_kind(PAYER, "12")[0], "payer": "", "code": "G2211", "year": "2026",
                                    "answered": n, "paid": paid, "n": refused, "cents": refused * 2000}]
        assert f"answered {n}, paid {paid}" in ed.words(a)
    else:
        assert gap(a) == [("refused", "CO-97", refused * 2000)] and a["never_pays"] == []


def test_a_payers_record_is_that_years_and_that_payers_own(store):
    answers(store, 30, year="2025")                                     # last year's record says nothing of this year's
    answers(store, 5, frm=200)
    answers(store, 30, frm=300, payer="TESTGAP SUPPLEMENT")             # two payers of one group of many payers
    answers(store, 5, frm=400, payer="OTHERGAP SUPPLEMENT")
    a = look(store)
    assert a["proved"][("refused", "never_pays")][0] == 60 and a["proved"][("refused", "few_answers")][0] == 10 and a["gap"] == []
    assert {(r["payer"], r["year"]) for r in a["never_pays"]} == {("", "2025"), ("TESTGAP SUPPLEMENT", "2026")}


def test_refusals_of_copies_and_second_payers_are_no_record(store):
    answers(store, 20)
    answers(store, 20, frm=200, adj=("OA", "18"))
    assert ("refused", "never_pays") not in look(store)["proved"]


def test_a_code_the_payer_never_pays_needs_no_answer_either(store):
    answers(store, 30)
    files_until(store, TODAY)
    send(store, C1, ("G2211", 2000), on="2026-01-06")
    a = look(store)
    assert a["gap"] == [] and a["proved"][("no_answer", "never_pays")][:3] == (1, 2000, 0)


# --------------------------------------------------------------------------------------- the visit add-on G2211 (1 Jan 2027)
@pytest.mark.parametrize("group, own, year, holds", [("same", "", "2026", True), ("same", "", "2025", False), ("another", "", "2026", False)])
def test_the_owners_question_on_the_visit_add_on_holds_that_payers_refusals_of_the_year(store, group, own, year, holds):
    """One question per payer and year asks the owner whether to go on billing it: every refusal of the year is that question's."""
    grp = sc._group_kind(PAYER, "12")[0] if group == "same" else "Cigna"
    remit(store, claim(C1, ln("G2211", 2000, 0, [("CO", "16", 2000)])))
    ema(store, 3, "G2211", charges=2000, answers=1, group=sc._group_kind(PAYER, "12")[0])           # and one whose refusal only EMA holds
    store.conn.execute("UPDATE ema_lines SET denial_first_posted = '2026-02-10'")
    answers(store, 30, 30)                      # (it has answered enough of them that year to be asked about)
    item(store, None, "G2211", signal="G2211_DENIED", category="info", svc=None, group=grp, year=year, payer_name=grp)
    a = look(store)
    if holds:
        assert a["gap"] == [] and {k: v[:2] for k, v in a["open"].items()} == {("refused", "work_now"): (1, 2000), ("refused_on_paper", "work_now"): (1, 2000)}
    else:
        assert sorted(g[0] for g in gap(a)) == ["refused", "refused_on_paper"] and a["open"] == {}


def test_a_payer_of_a_group_of_many_is_held_by_its_own_question_alone(store):
    for n, payer in ((1, "TESTGAP SUPPLEMENT"), (2, "OTHERGAP SUPPLEMENT")):
        remit(store, claim(F.claim_id(n), ln("G2211", 2000, 0, [("CO", "97", 2000)])), payer=payer)
    item(store, None, "G2211", signal="G2211_DENIED", category="info", svc=None, group=sc._group_kind("TESTGAP SUPPLEMENT", "12")[0], year="2026",
         payer_name="TESTGAP SUPPLEMENT")
    a = look(store)
    assert a["open"][("refused", "work_now")][:2] == (1, 2000) and a["proved"][("refused", "few_answers")][:2] == (1, 2000) and gap(a) == []


@pytest.mark.parametrize("payer, cfi, visit, mods, day, proved", [
    (MEDICARE, "MB", "99213", '["25"]', "2026-01-05", True), ("HUMANA", "16", "99204", '["57", "25"]', "2026-01-05", True),
    (MEDICARE, "MB", "99213", None, "2026-01-05", False),               # no modifier 25: it is payable, and the refusal is somebody's to read
    (MEDICARE, "MB", "99213", '["25"]', "2026-01-12", False),           # another day's visit
    (MEDICARE, "MB", "11102", '["25"]', "2026-01-05", False),           # no visit at all
    (PAYER, "12", "99213", '["25"]', "2026-01-05", False)])             # a commercial plan makes its own rule
def test_medicare_never_pays_the_add_on_beside_a_visit_with_modifier_25(store, payer, cfi, visit, mods, day, proved):
    """Medicare's published rule (MM13473), which its Advantage plans follow: nothing anybody sends changes the answer."""
    remit(store, claim(C1, ln(visit, 20000, 20000, mods=mods, svc=day), ln("G2211", 2000, 0, [("CO", "234", 2000)]), cfi=cfi), payer=payer)
    answers(store, 30, 30, payer=payer, cfi=cfi)
    a = look(store)
    if proved:
        assert a["gap"] == [] and a["proved"][("refused", "visit_with_25")][:2] == (1, 2000)
    else:
        assert gap(a) == [("refused", "CO-234", 2000)]


@pytest.mark.parametrize("mods", ['["25"]', None])
def test_the_add_on_an_advantage_plan_took_back_beside_modifier_25_was_never_owed(store, mods):
    """A Medicare Advantage plan that paid the add-on by mistake takes it back (three real ones, 1 Jan 2027): right beside a visit with modifier 25."""
    remit(store, claim(C1, ln("99213", 20000, 20000, mods=mods), ln("G2211", 2000, 1200, [("CO", "45", 800)]), cfi="16"), payer="HUMANA")
    remit(store, claim(F.claim_id(2), ln(paid=9000, adj=[("CO", "45", 11000)]), cfi="16"), on="2026-03-01", payer="HUMANA", plb=[("WO", C1, 1200)])
    a = look(store)
    assert gap(a) == ([] if mods else [("taken_back", "PLB", 1200)])
    assert a["proved"].get(("taken_back", "visit_with_25"), (0, 0))[:2] == ((1, 1200) if mods else (0, 0))


def test_another_payers_price_is_never_the_usual_price_of_one_that_never_paid_the_code(store):
    answers(store, 6, 6, code="11102", payer="OTHERGAP SUPPLEMENT")     # one payer of the group pays the code
    answers(store, 6, code="11102", payer="TESTGAP SUPPLEMENT", frm=200)     # another refused all six it answered
    g = look(store)["gap"]
    assert [(x["reason"], x["n"], x["value_cents"], x["unsized_n"]) for x in g] == [("CO-97", 6, 0, 6)]


# ---------------------------------------------------------------------------------------------------- deadlines
def test_a_gap_is_inside_or_past_its_deadline(store):
    remit(store, claim(C1, ln(adj=[("CO", "197", 20000)])), on="2026-06-01")
    remit(store, claim(F.claim_id(2), ln(adj=[("CO", "197", 5000)], charge=5000, svc="2024-01-05")), on="2024-02-01")
    a = look(store)
    assert {(g["deadline"], g["cents"]) for g in a["gap"]} == {("inside", 20000), ("past", 5000)}


# ---------------------------------------------------------------------------------------------------- odd rows
def test_odd_rows_never_stop_the_pass_nor_lose_a_cent(store):
    big = 9 * 10 ** 11
    remit(store, claim(None, ln(paid=0, adj=[("CO", "197", 20000)])), claim("", ln(paid=20000)),
          claim("ZÜRICH-Ω", ln("", 100, 100, svc=None), name=("Ünïcode", "Ñame")),
          claim(C1, ln(charge=0, paid=0), ln("11102", big, big - 1, [("CO", "45", 1)])),
          claim(C1, ln(charge=0, paid=500), st="1"), claim(None, st="25", charge=0, paid=0))
    a = look(store)
    assert a["charges"]["services"][1] == 20000 + 20000 + 100 + big


def test_two_claims_with_no_number_are_never_one_service(store):
    remit(store, claim(None, ln(adj=[("CO", "197", 20000)])), claim(None, ln(paid=20000), name=("TESTPATIENT", "GAMMA")))
    a = look(store)
    assert a["charges"]["services"] == (2, 40000) and gap(a) == [("refused", "CO-197", 20000)]


def test_an_empty_store_is_an_account_of_nothing(store):
    a = look(store)
    assert a["gap"] == [] and places(a) == {} and "NOBODY IS WORKING" in ed.words(a)


def test_a_store_with_no_ema_and_no_837_tables_still_adds_up(tmp_path):
    from remitwatch import detect
    s = Store(str(tmp_path / "bare.sqlite"))
    detect.ensure_schema(s.conn)
    for t in ("ema_lines", "claims_837", "lines_837"):
        s.conn.execute(f"DROP TABLE IF EXISTS {t}")
    remit(s, claim(C1, ln(adj=[("CO", "197", 20000)])))
    assert gap(look(s)) == [("refused", "CO-197", 20000)]
    s.close()


def test_a_code_the_owner_never_pursues_is_the_owners_decision(store, monkeypatch):
    from remitwatch import actions
    monkeypatch.setattr(actions, "owner_codes", lambda conn: frozenset({"77600"}))
    remit(store, claim(C1, ln("77600", adj=[("CO", "197", 20000)])))
    a = look(store)
    assert a["gap"] == [] and a["open"][("refused", "accepted")][:2] == (1, 20000)


def test_the_command_reads_a_store_file_and_changes_nothing(tmp_path, capsys):
    from remitwatch import detect
    path = str(tmp_path / "one.sqlite")
    s = Store(path)
    detect.ensure_schema(s.conn)
    remit(s, claim(C1, ln(adj=[("CO", "197", 20000)])))
    s.close()
    before = open(path, "rb").read()
    assert ed.main([path, TODAY]) == 0
    out = capsys.readouterr().out
    assert "CO-197" in out and "$200.00" in out and C1 not in out
    assert open(path, "rb").read() == before
    assert ed.main([]) == 2


def test_the_words_hold_no_claim_id_name_or_key(store):
    remit(store, claim(C1, ln(adj=[("CO", "197", 20000)])))
    ema(store, 1)
    send(store, F.claim_id(3), ("99213", 20000))
    text = ed.words(look(store))
    for secret in (C1, F.bill_id(1), F.bill_id(3), "TESTPATIENT", "ALPHA", "EDX", str(F.link_no(1)), "2026-01-05"):
        assert secret not in text


# ---------------------------------------------------------------------------------------------------- a random book
def book(store, seed: int) -> None:
    """An invented book of claims with everything a remittance can hold, in no order: resends, reversals, second payers, claims
    with no lines, reasons on the claim, figures that do not add up, recoupments, notices, copies, EMA's lines, claim files."""
    r = random.Random(seed)
    codes = ["99213", "11102", "17000", "3074F", "99024", ""]
    reasons = [("CO", "45"), ("CO", "97"), ("CO", "253"), ("PR", "1"), ("PR", "204"), ("OA", "23"), ("CO", "18"), ("PI", "22"), ("OA", "209"),
               ("CO", "197"), ("CO", "237"), ("PR", "45")]
    for n in range(1, 26):
        lines = [(r.choice(codes), r.choice([0, 1, 100, 20000, 12345, 7])) for _ in range(r.randint(1, 4))]
        told: list = []
        for k in range(r.randint(0, 5)):
            on = f"2026-{r.randint(1, 6):02d}-{r.randint(1, 28):02d}"
            payer = r.choice([PAYER, PAYER, SECOND, MEDICARE])
            pcn = r.choice([F.claim_id(n), F.claim_id(n, 2), F.claim_id(n, 1, facility=True), None if r.random() < 0.05 else F.claim_id(n)])
            if told and r.random() < 0.3:
                st, was, py = r.choice(told)
                back = [dict(x, charge=-x["charge"], paid=-x["paid"], adj=[(g, c, -a) for g, c, a in x["adj"]]) for x in was["lines"]]
                cl = dict(was, lines=back, st="22", cadj=[(g, c, -a) for g, c, a in was["cadj"]],
                          charge=None if was["charge"] is None else -was["charge"], paid=None if was["paid"] is None else -was["paid"])
                payer = py
            else:
                out = []
                for code, charge in lines:
                    left, adj = charge, []
                    paid = r.choice([0, 0, charge // 2, charge, charge // 3])
                    left -= paid
                    while left > 0 and r.random() < 0.9:
                        a = left if r.random() < 0.5 else r.randint(1, left)
                        adj.append((*r.choice(reasons), a))
                        left -= a
                    if r.random() < 0.1:
                        adj.append((*r.choice(reasons), -r.randint(1, 500)))
                    out.append(ln(code, charge, paid, adj, svc=r.choice(["2026-01-05", "2026-01-05", "2026-01-06", None])))
                st = r.choice(["1", "1", "2", "4", "19", "3", "25"])
                cl = claim(pcn, *out, st=st, icn=r.choice([None, f"ICN{n:04d}X"]), freq=r.choice(["1", "7", "8"]))
                how = r.random()
                total = sum(x["paid"] for x in out)
                if how < 0.15:
                    cl.update(lines=[], charge=sum(x["charge"] for x in out), paid=total, cadj=[(*r.choice(reasons), r.randint(1, 30000))])
                elif how < 0.4:
                    cl.update(paid=total - r.randint(-300, 5000), cadj=[(*r.choice(reasons), r.randint(-300, 5000))])
                elif how < 0.45:
                    cl.update(charge=sum(x["charge"] for x in out) + r.randint(-500, 500))
                told.append((st, cl, payer))
            plb = [(r.choice(["WO", "FB", "CS", "L6", "72", "J1", "AH", "ZZ"]), r.choice([F.claim_id(n), f"ICN{n:04d}X", "", "FEE", "SOME BALANCE"]),
                    r.randint(-9000, 9000)) for _ in range(r.choice([0, 0, 0, 1, 2]))]
            remit(store, cl, on=on, payer=payer, plb=plb, superseded=int(r.random() < 0.1), method=r.choice(["ACH", "CHK", "NON"]),
                  check=r.choice([None, None, None, 0, 777]))
        for code, charge in lines:
            if r.random() < 0.6:
                try:
                    ema(store, n, code, charges=charge * r.choice([1, 1, 2]), ins_paid=r.choice([0, charge // 2, charge]), pat=r.choice([0, 0, charge // 4]),
                        balance=r.choice([None, 0, 50]), second=r.choice([None, "Testgap Supplement"]), cls=r.choice([None, None, "void"]))
                except Exception as exc:      # noqa: BLE001  (the same code twice on the claim: EMA keeps one line of it)
                    assert "UNIQUE" in str(exc)
        if r.random() < 0.6:
            send(store, F.claim_id(n), *[(c, a) for c, a in lines if c], on=f"2026-0{r.randint(1, 5)}-06", freq=r.choice(["1", "1", "8"]),
                 resp=r.choice(["P", "S"]))
        if r.random() < 0.4:
            item(store, F.claim_id(n), code=lines[0][0], state=r.choice(["work_now", "waiting", "done", "expired"]))


@pytest.mark.parametrize("seed", range(12))
def test_a_random_book_adds_up_to_the_cent(store, seed):
    book(store, seed)
    a = look(store)
    # every open part is held, proved or in the gap: nothing between
    parts = {"refused": "refused", "taken_back": "taken_back", "short": "short", "put_on_patient": "put_on_patient",
             "share_unasked": "share_unasked", "paid_not_posted": "paid_not_posted", "lowered": "lowered"}
    for part, place in parts.items():
        held = sum(v[1] for (p, _k), v in [*a["open"].items(), *a["proved"].items()] if p == part)
        assert held + sum(g["cents"] for g in a["gap"] if g["part"] == part) == a["places"][place][1], part
    held = sum(v[1] for (p, _k), v in [*a["open"].items(), *a["proved"].items()] if p == "taken_unfiled")
    assert held + sum(g["cents"] for g in a["gap"] if g["part"] == "taken_unfiled") == a["beside"].get("taken_unfiled", (0, 0))[1]
    for part in ("no_answer", "no_answer_closed"):
        held = sum(v[1] for (p, _k), v in [*a["open"].items(), *a["proved"].items()] if p == part)
        assert held + sum(g["cents"] for g in a["gap"] if g["part"] == part) == a["no_answer"].get(part, (0, 0))[1], part
    assert sum(g["cents"] for g in a["gap_lines"]) == sum(g["cents"] for g in a["gap"])


def test_both_store_kinds_give_the_same_account(tmp_path):
    from remitwatch import detect, x12_837
    from remitwatch import ema_reports as er
    got = []
    for s in (Store(str(tmp_path / "a.sqlite")), Store(":memory:", compact=True)):
        er.ensure_schema(s.conn)
        detect.ensure_schema(s.conn)
        x12_837.ensure_schema(s.conn)
        global _N
        _N = itertools.count(1)
        book(s, 99)
        a = look(s)
        a.pop("seconds")
        got.append(a)
        s.close()
    assert got[0] == got[1]


# --------------------------------------------------------------------------- a payer's answer under a code nobody billed
def _misread(store, *, billed="24316", code="Q4316", sent=(), in_ema=False, lines=()):
    """The first payer paid the product and the second one the rest; the second one's duplicate refusal of a month later says it was
    billed as another code."""
    if sent:
        send(store, C1, *sent)
    if in_ema:
        ema(store, 1, code, charges=500000, ins_paid=500000, balance=0, answers=2)
    remit(store, claim(C1, ln(code, 500000, 400000, [("PR", "2", 100000)]), cfi="MB"), payer=MEDICARE, on="2026-02-01")
    remit(store, claim(C1, ln(code, 500000, 100000, [("OA", "23", 400000)]), st="2"), payer=SECOND, on="2026-02-10")
    remit(store, claim(C1, ln(code, 500000, 0, [("OA", "18", 500000)], billed=billed), *lines, st="2"), payer=SECOND, on="2026-03-10")


@pytest.mark.parametrize("told_by", [{}, {"sent": [("Q4316", 500000)]}, {"in_ema": True}])
def test_a_code_the_payer_misread_is_no_second_service(store, told_by):
    """24316 for Q4316: nobody billed it. The product was paid in full, and nothing is left that nobody is working."""
    _misread(store, **told_by)
    a = look(store)
    assert a["gap"] == [] and a["charges"]["services"] == (1, 500000) and a["counts"]["services"] == 1


@pytest.mark.parametrize("in_ema", [False, True])
def test_a_drug_answered_under_its_package_code_is_the_drug_that_was_billed(store, in_ema):
    """The claim file says which code was billed, or EMA's own line where no claim file is here."""
    if in_ema:
        ema(store, 1, "J9190", charges=322)
    else:
        send(store, C1, ("J9190", 322))
    remit(store, claim(C1, ln("J9190", 322, 0, [("CO", "16", 322)], billed="-".join(("55555", "4444", "01")).replace("-", ""))))
    a = look(store)
    assert [(g["code"], g["cents"]) for g in a["gap_lines"]] == [("J9190", 322)] and a["counts"]["services"] == 1


# a claim corrected at a new price of its product: the payer answers it in one line for each part of its first answer (what it paid before, the
# cut, the patient's share) and names the code billed by the line's place on the claim, so a product's part carries the visit's code
REPEATED = (("Q4316", 45000, "CO", "B13", "99214"), ("Q4316", 7000, "CO", "45", "11102"), ("Q4316", 5000, "PR", "2", None),
            ("99214", 9000, "CO", "B13", None), ("99214", 3000, "PR", "3", None), ("99214", 2000, "CO", "45", None),
            ("11102", 6000, "CO", "B13", None), ("11102", 1500, "CO", "45", "Q4316"))


def _repeated(store, *, sent=False, in_ema=False, earlier=True, back=False, rows=REPEATED):
    visit, biopsy = ("99214", 14000), ("11102", 7500)
    if earlier:
        if sent:
            send(store, C1, visit, biopsy, ("Q4316", 50000))
        remit(store, claim(C1, ln("99214", 14000, 9000, [("PR", "3", 3000), ("CO", "45", 2000)]), ln("11102", 7500, 6000, [("CO", "45", 1500)]),
                           ln("Q4316", 50000, 45000, [("PR", "2", 5000)])))
    if sent:
        send(store, C1, visit, biopsy, ("Q4316", 57000), on="2026-03-01", freq="7")
    if in_ema:
        for code, charge, paid, share in (("99214", 14000, 9000, 3000), ("11102", 7500, 6000, 0), ("Q4316", 57000, 45000, 5000)):
            ema(store, 1, code, charges=charge, ins_paid=paid, pat=share, balance=0, answers=2)
    remit(store, claim(C1, *(ln(code, cents, 0, [(g, r, cents)], billed=billed) for code, cents, g, r, billed in rows), freq="7"), on="2026-03-10")
    if back:                                                            # taken back again, line by line, under the same codes
        remit(store, claim(C1, *(ln(code, -cents, 0, [(g, r, -cents)], billed=billed) for code, cents, g, r, billed in rows), st="22"), on="2026-03-20")


@pytest.mark.parametrize("back", [False, True], ids=["stands", "taken_back"])
@pytest.mark.parametrize("told_by", [{"sent": True}, {"in_ema": True}, {"sent": True, "in_ema": True}], ids=lambda t: "_".join(t))
def test_an_answer_repeated_line_by_line_under_other_services_codes_refuses_nothing(store, told_by, back):
    """Found 1 Jan 2027: "paid before" on a product's part that carried the visit's code read as the visit refused, for three times the visit's own
    charge. The claim's charges add up to what was billed by the code each line answers, and not by the one it says was billed."""
    _repeated(store, back=back, **told_by)
    a = look(store)
    assert a["gap"] == [] and a["counts"]["services"] == 3
    assert places(a)["paid_posted" if told_by.get("in_ema") else "paid_ema_silent"] == 60000


@pytest.mark.parametrize("told_by", [{}, {"sent": True}], ids=["nobody_says", "claim_file"])
def test_a_code_changed_on_a_claim_whose_charges_add_up_by_the_billed_code_stays(store, told_by):
    """The other way round: a visit and a biopsy whose codes the payer changed into each other. What was billed is what adds up, and with nothing
    on file that says what was billed the payer's own word for it stands."""
    if told_by.get("sent"):
        send(store, C1, ("99214", 14000), ("11102", 7500))
    remit(store, claim(C1, ln("11102", 14000, 0, [("CO", "197", 14000)], billed="99214"), ln("99214", 7500, 0, [("CO", "197", 7500)], billed="11102")))
    assert sorted((g["code"], g["cents"]) for g in look(store)["gap_lines"]) == [("11102", 7500), ("99214", 14000)]


def test_a_repeated_answer_is_measured_against_what_was_billed_that_day(store):
    """A claim of two days holding the same codes: the charges are added code for code on each day, so a day whose lines do not add up by either
    code keeps the payer's own word, and the other day is put right."""
    send(store, C1, ("99214", 14000), ("11102", 7500), ("Q4316", 57000))
    rows = [ln(code, cents, 0, [(g, r, cents)], billed=billed) for code, cents, g, r, billed in REPEATED]
    remit(store, claim(C1, *rows, ln("11102", 3300, 0, [("CO", "197", 3300)], billed="99214", svc="2026-01-06"), freq="7"), on="2026-03-10")
    got = {(g["svc"], g["code"]): g["cents"] for g in look(store)["gap_lines"]}
    assert got[("2026-01-06", "99214")] == 3300 and ("2026-01-05", "99214") in got and got[("2026-01-05", "99214")] == 9000


@pytest.mark.parametrize("told_by", [{"sent": [("99204", 20000)]}, {"in_ema": True}, {}])
def test_a_code_the_payer_changed_stays_the_code_that_was_billed(store, told_by):
    """A visit billed as 99204 and refused as 99203: it is looked for under the code the practice billed, whoever says so, and also
    where no source says which of the two was billed."""
    if told_by.get("sent"):
        send(store, C1, *told_by["sent"])
    if told_by.get("in_ema"):
        ema(store, 1, "99204", charges=20000)
    remit(store, claim(C1, ln("99203", 20000, 0, [("CO", "197", 20000)], billed="99204")))
    assert [g["code"] for g in look(store)["gap_lines"]] == ["99204"]


@pytest.mark.parametrize("sent", [False, True])
def test_a_code_the_claim_has_a_line_of_its_own_for_is_another_service(store, sent):
    """Two treatments of one day, one of them answered under the other's code: two services, on one answer with no claim file here,
    or on two answers where the claim file has both codes."""
    own, other = ln("77436", 9000, 0, [("CO", "197", 9000)]), ln("77436", 60000, 0, [("CO", "197", 60000)], billed="77600")
    if sent:
        send(store, C1, ("77436", 9000), ("77600", 60000))
        remit(store, claim(C1, own))
        remit(store, claim(C1, other), on="2026-02-08")
    else:
        remit(store, claim(C1, own, other))
    a = look(store)
    assert sorted((g["code"], g["cents"]) for g in a["gap_lines"]) == [("77436", 9000), ("77600", 60000)]


# ------------------------------------------------------------------------------- a second insurer that answers as if it paid first
FIRST_SAID = ln("13121", 20000, 15840, [("CO", "253", 160), ("PR", "2", 4000)], allowed=20000)


def as_if_first(store, why, *, paid=4000, on="2026-02-10", payer=SECOND, charge=20000, more=(), freq="1"):
    """A second insurer's answer under claim status 1, with what the first one paid under a reason of its own."""
    rest = charge - paid - sum(x[2] for x in more)
    return remit(store, claim(C1, ln("13121", charge, paid, [(*why, rest), *more]), cfi="15", freq=freq), on=on, payer=payer)


@pytest.mark.parametrize("why", [("OA", "22"), ("CO", "96"), ("OA", "A1"), ("CO", "45")], ids="-".join)
def test_a_second_insurer_that_answers_as_if_it_paid_first_refuses_nothing(store, why):
    """Found 1 Jan 2027: supplements that answer under claim status 1 and call what Medicare paid "not covered". Read as the first insurer's
    answer, the payment before it looked refused."""
    remit(store, claim(C1, FIRST_SAID, st="19", cfi="MB"), payer=MEDICARE)
    as_if_first(store, why)
    a = look(store)
    assert a["gap"] == [] and places(a)["paid_ema_silent"] == 19840 and "refused" not in places(a)


def test_a_second_insurer_as_if_first_follows_a_first_one_that_answered_again(store):
    """Medicare took its answer back and allowed half (a later procedure of the day); the plan did the same, each time as if it paid first."""
    half = ln("13121", 20000, 7920, [("CO", "59", 10000), ("CO", "253", 80), ("PR", "2", 2000)], mods="51", allowed=10000)
    remit(store, claim(C1, FIRST_SAID, st="19", cfi="MB"), payer=MEDICARE)
    as_if_first(store, ("CO", "96"))
    remit(store, claim(C1, ln("13121", -20000, -15840, [("CO", "253", -160), ("PR", "2", -4000)]), st="22", cfi="MB"), claim(C1, half, cfi="MB"),
          on="2026-03-01", payer=MEDICARE)
    remit(store, claim(C1, ln("13121", -20000, -4000, [("CO", "96", -16000)]), st="22", cfi="15"), on="2026-04-01", payer=SECOND)
    as_if_first(store, ("CO", "96"), paid=2000, on="2026-04-01")
    other_procedure(store, payer=MEDICARE)              # (a dearer one: the half is right)
    a = look(store)
    assert a["gap"] == [] and "refused" not in places(a)


@pytest.mark.parametrize("how", ["reversal", "kept_back"])
def test_an_insurer_that_pays_first_since_the_other_took_its_money_back_is_the_first(store, how):
    """The plan that paid first took its payment back, line by line or off a later check; what the one that pays now cut is its own refusal, and
    nothing of the first plan's is missing."""
    remit(store, claim(C1, ln("13121", 20000, 15000, [("CO", "45", 5000)])))
    if how == "reversal":
        remit(store, claim(C1, ln("13121", -20000, -15000, [("CO", "45", -5000)]), st="22"), on="2026-02-20")
    else:
        remit(store, on="2026-02-20", plb=[("WO", C1, 15000)])
    as_if_first(store, ("CO", "197"), paid=14000, on="2026-03-10", payer="CIGNA TEST PLAN")
    a = look(store)
    assert [(g["part"], g["reason"], g["cents"]) for g in a["gap_lines"]] == [("refused", "CO-197", 6000)]


def test_what_the_first_insurer_refused_stays_refused_beside_a_second_one_as_if_first(store):
    """The first insurer paid a part and refused the rest: the second one's payment of the share takes nothing off that."""
    remit(store, claim(C1, ln("13121", 20000, 10000, [("CO", "197", 6000), ("PR", "2", 4000)]), cfi="MB"), payer=MEDICARE)
    as_if_first(store, ("OA", "22"))
    assert [(g["part"], g["reason"], g["cents"], g["payer_group"]) for g in look(store)["gap_lines"]] == [("refused", "CO-197", 6000, sc._group_kind(MEDICARE, "MB")[0])]


# ------------------------------------------------------------------------------- a cut under any reason beside the insurer's own price
@pytest.mark.parametrize("allowed, left", [(11000, []), (10800, []), (9000, [9000]), (12000, [])], ids=["its_price", "two_percent_less", "less", "more"])
@pytest.mark.parametrize("why", [("OA", "A1"), ("PI", "242"), ("CO", "96")], ids="-".join)
def test_a_cut_beside_the_insurers_usual_price_is_its_price(store, why, allowed, left):
    """Found 1 Jan 2027: plans that write the charge above their price off as "denied" or "not covered" on a line they paid at that very price."""
    usual(store)
    remit(store, claim(C1, ln(paid=allowed, adj=[(*why, 20000 - allowed)], allowed=allowed)))
    a = look(store)
    assert [g["cents"] for g in a["gap"]] == ([] if not left else [20000 - allowed])
    assert (("refused", "price_rule") in a["proved"]) == (not left)


@pytest.mark.parametrize("allowed, price, short", [(12000, 9000, 0), (12000, None, 0), (6000, 9000, 3000)])
def test_no_contracted_rate_beside_an_allowed_amount_is_that_insurers_price(store, allowed, price, short):
    """1 Jan 2027. An insurer that has not loaded a clinician's contract prices the visit as if it had none (CO-147) and puts all of it on the
    patient's deductible: the rest is no refusal, whether its price lies above the contract's or nothing is known to hold it against. Under the plan's own
    price it is short of it, like any other cut."""
    tk = remit(store, claim(C1, ln(charge=20000, adj=[("CO", "147", 20000 - allowed), ("PR", "1", allowed)])))
    if price:
        plan_price(store, f"{tk}-0-0", price)
        store.conn.execute("UPDATE imap_lines SET per_cents = ?", (allowed,))
    a = look(store)
    assert [(g["part"], g["cents"]) for g in a["gap_lines"]] == ([("short", short)] if short else []), a["gap_lines"]


def test_no_contracted_rate_where_nothing_was_allowed_refuses_the_service(store):
    remit(store, claim(C1, ln(adj=[("CO", "147", 20000)])))
    assert [(g["part"], g["reason"], g["cents"]) for g in look(store)["gap_lines"]] == [("refused", "CO-147", 20000)]


def test_a_cut_beside_a_payment_with_no_price_to_compare_stays_open(store):
    remit(store, claim(C1, ln(paid=11000, adj=[("OA", "A1", 9000)], allowed=11000)))
    assert [g["cents"] for g in look(store)["gap"]] == [9000]


@pytest.mark.parametrize("why", [("CO", "97"), ("CO", "102"), ("CO", "96")], ids="-".join)
@pytest.mark.parametrize("beside", ["a_dearer_one_on_another_claim", "nothing_else", "a_visit", "another_insurers"])
def test_half_a_price_cut_under_another_reason_is_a_later_procedures_too(store, beside, why):
    """Found 1 Jan 2027: an audit that cut 17313 to half as "included" beside a flap of that day on another claim, a dearer one."""
    kw, right = BESIDE[beside]
    remit(store, claim(C1, ln("17311", 100000, 30000, [("CO", "45", 40000), (*why, 30000)], svc=DAY, allowed=30000)))
    if kw is not None:
        other_procedure(store, **kw)
    a = look(store)
    mine = [g["cents"] for g in a["gap_lines"] if (g["part"], g["code"]) == ("refused", "17311")]
    assert mine == ([] if right else [30000]) and (("refused", "price_rule") in a["proved"]) == right


# ------------------------------------------------------------------------------- lines with no charge, no day, and a first insurer nobody heard
def test_a_service_paid_on_a_line_of_no_charge_was_answered(store):
    """An insurer answers a corrected claim with the service's charge moved to another line and pays it there ($0 charged): the copies of the claim
    it refused meanwhile refuse nothing."""
    remit(store, claim(C1, ln("17000", 10000, 0, [("OA", "18", 10000)])))
    remit(store, claim(C1, ln("17000", 0, 3800, [("CO", "45", -3800)], allowed=3800)), on="2026-05-01")
    a = look(store)
    assert a["gap"] == [] and places(a)["paid_ema_silent"] == 3800


@pytest.mark.parametrize("sent", [False, True])
def test_a_copy_that_names_no_day_is_the_claims_own_service(store, sent):
    """A claim sent twice and refused as a duplicate, on an answer whose line has no day and whose claim names another: the service was answered."""
    if sent:
        send(store, C1, ("99214", 11700))
    remit(store, claim(C1, ln("99214", 11700, 9900, [("CO", "45", 1800)])))
    remit(store, claim(C1, ln("99214", 11700, 0, [("OA", "18", 11700)], svc=None), svc="2025-12-06"), on="2026-03-01")
    a = look(store)
    assert a["gap"] == [] and a["counts"]["services"] == 1


def test_a_line_with_no_day_on_a_bill_of_two_such_days_keeps_its_claims_day(store):
    remit(store, claim(C1, ln("99214", 11700, 9900, [("CO", "45", 1800)]), ln("99214", 11700, 9900, [("CO", "45", 1800)], svc="2026-01-07")))
    remit(store, claim(C1, ln("99214", 11700, 0, [("OA", "18", 11700)], svc=None), svc="2025-12-06"), on="2026-03-01")
    assert look(store)["counts"]["services"] == 3


@pytest.mark.parametrize("paid, balance, left", [(8000, 0, []), (8000, 3000, [3000]), (0, 0, [11000])], ids=["the_first_paid", "money_open", "nobody_paid"])
def test_a_second_insurers_write_down_of_all_says_nothing_of_a_first_one_ema_holds(store, paid, balance, left):
    """The first insurer's remittance never came; ModMed holds its payment, and the second one calls the whole charge above its price."""
    ema(store, 1, "11104", charges=11000, ins_paid=paid, balance=balance, answers=1)
    remit(store, claim(C1, ln("11104", 11000, 0, [("CO", "45", 11000)]), st="2"), payer=SECOND)
    assert [g["cents"] for g in look(store)["gap"]] == left
