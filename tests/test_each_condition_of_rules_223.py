"""
Rules 2.23, condition by condition (29 Dec 2026). Every condition of the release was put out of action on purpose, one at a
time, and the tests that reach it were run. Where none of them noticed, the case the condition is there for stands here: a
rule nobody would see break is a rule nobody can trust. Small calls of the functions themselves, with invented rows.
"""
from __future__ import annotations

import json
import sqlite3
from types import SimpleNamespace

import pytest

from remitwatch import answer_steps as A, detect, hindsight, once, second_payer as SP, settled as G, silence, states as S, unanswered
from tests.test_guard_ci import decided, row

DOS = "2026-03-02"


# ------------------------------------------------------------------- an answer that asks for a paper
@pytest.mark.parametrize("codes,remarks,asks", [
    (["PR-16"], ["N479"], True),
    (["22", None], ["n479"], True),                 # (a reason missing beside it says nothing)
    ([], ["N479"], False),                          # no reason: no request
    (["PR-22", "PR-29"], ["N479"], False),          # one of its reasons refuses for good
    (["PR-16"], [], False),                         # it does not say which paper
    (["PR-16"], ["N130"], False)])
def test_an_answer_asks_for_a_paper_only_where_all_of_it_says_so(codes, remarks, asks):
    assert S.asks_for_paper(codes, remarks) is asks


def test_the_paper_asked_for_is_read_from_that_answers_own_remarks(monkeypatch):
    """The payer's answer to a person's work: a remark it gave weeks before, on another claim of the day or on another service of the
    claim is no part of it."""
    seen = []
    monkeypatch.setattr(S, "asks_for_paper", lambda codes, remarks: seen.append(sorted(remarks)) or True)
    x = {"line_key": "L", "code": "99213", "ocode": None, "svc": DOS, "date": "2026-05-04", "claim_key": "C2", "rmk": ["N1"], "crmk": ["MA1"], "adj": [], "status": "1"}
    rows = [x, dict(x, date="2026-04-01", rmk=["OLD"], crmk=[]), dict(x, code="17110", rmk=["OTHER"], crmk=[]), dict(x, claim_key="C1", rmk=["CLAIM"], crmk=[])]
    fx = {"item": {"line_key": "L0", "procedure_code": "99213", "service_date": DOS}, "r835": {"rows": rows}, "ema": {"lines": []}}
    a = {"date": "2026-05-04", "codes": ["PR-16"], "claim_key": "C2"}
    assert G.patient_answer(fx, a, "text", [], None) is None and seen == [["MA1", "N1"]], seen
    G.patient_answer(fx, dict(a, claim_key=None), "text", [], None)         # (an answer whose claim is not known: all of that day)
    assert seen[1] == ["CLAIM", "MA1", "N1"], seen


# ------------------------------------------------------------------- a refusal the payer only ran again
def settled(*answers, cob=True):
    """Detector._settled_by_answer on the bill's answers: (key, claim id, status, day, {(group, reason)})."""
    lines, adj = [], {}
    for key, pcn, status, day, why in answers:
        lines.append({"line_key": key, "claim_key": "K" + key, "patient_control_number": pcn, "claim_status_code": status, "payment_date": day,
                      "procedure_code": "99213", "service_date": DOS, "paid_cents": 0, "payer_group": "G", "payer_name": "N", "modifiers_list": []})
        adj[key] = [(g, c, 100) for g, c in why]
    det = SimpleNamespace(adj=adj, standing={}, _second_plan=lambda key: False, _one_payer=lambda o, who: True, _applied_primary=lambda o: False,
                          _to_patient=lambda o: {g for g, _c, _a in adj[o["line_key"]]} == {"PR"})
    got = detect.Detector._settled_by_answer(det, lines, "99213", DOS, ("P", "G", "N"), "2026-04-01", "B1", cob)
    return got and (got[0], [o["line_key"] for o in got[1]])


FIRST = ("r1", "B1", "1", "2026-04-01", {("CO", "22")})         # refused: another payer first
AS_SECOND = ("a", "B1", "2", "2026-05-01", {("PR", "1")})       # then answered as second payer: the deductible is the patient's
AGAIN = ("r2", "B1", "1", "2026-05-02", {("CO", "22")})         # and its first refusal, run again


def back(why, day="2026-05-02", key="v", pcn="B1"):
    return (key, pcn, "22", day, why)


def test_a_reversal_takes_back_the_answer_whose_reasons_it_carries():
    assert settled(FIRST, AS_SECOND, back({("CO", "22")}), AGAIN) == ("to_patient", ["a"])


@pytest.mark.parametrize("answers", [
    # the reversal carries the answer's own reasons
    (FIRST, AS_SECOND, back({("PR", "1")}), AGAIN),
    # an earlier answer had the same reasons as this one: the reversal of a day after both is the newer one's
    (("a0", "B1", "1", "2026-03-20", {("PR", "1")}), FIRST, AS_SECOND, back({("PR", "1")})),
    # its reasons are no earlier answer's
    (FIRST, AS_SECOND, back({("CO", "45")})),
    # it names no reason at all, beside an earlier answer that had none
    (("a0", "B1", "1", "2026-03-20", set()), FIRST, AS_SECOND, back(set())),
    # the answer with those reasons was of another claim id
    (("r1", "B9", "1", "2026-04-01", {("CO", "22")}), AS_SECOND, back({("CO", "22")})),
    # it came only after this one
    (AS_SECOND, AGAIN, back({("CO", "22")}, day="2026-05-03")),
    # it was a reversal itself
    (back({("CO", "22")}, day="2026-04-02", key="v0"), AS_SECOND, back({("CO", "22")}))],
    ids=["its_own_reasons", "two_alike", "nobodys_reasons", "no_reasons", "another_claim_id", "only_later", "only_a_reversal"])
def test_any_other_reversal_takes_this_answer_back(answers):
    assert settled(*answers) is None


# ------------------------------------------------------------------- two refusals of one whole claim, the newest not to be checked yet
def whole(fid, paid_on, codes, payer="Medicare KY (CGS J15)"):
    return row(fid * 24, "CLAIM_DENIED_UNPAID", code=None, line=False, paid_on=paid_on, cents=9000, payer=payer, ev={"codes": codes})


def listed(rows, states):
    got = {r["finding_id"]: dict(decided(rule="open"), **states.get(r["finding_id"][0], {})) for r in rows}
    n = once.listed_once(rows, got)
    return n, {k[0]: (v["listed_under"][0] if v.get("listed_under") else v["work_state"]) for k, v in got.items()}


UNSURE = {"9": decided(state="cant_check", rule="cant_check_patient")}


def test_an_older_refusal_waits_only_under_a_newer_one_that_holds_all_of_it():
    newest = whole("9", "2027-04-05", ["14301", "14041"])
    assert listed([whole("1", "2026-04-28", ["14301"]), newest], UNSURE) == (1, {"1": "9", "9": "cant_check"})
    # a service the newest does not name, another payer's answer, and a person's work are left where they are
    assert listed([whole("1", "2026-04-28", ["14301", "17000"]), newest], UNSURE) == (0, {"1": "work_now", "9": "cant_check"})
    assert listed([whole("1", "2026-04-28", ["14301"], payer="Aetna"), newest], UNSURE) == (0, {"1": "work_now", "9": "cant_check"})
    assert listed([whole("1", "2026-04-28", ["14301"]), newest], dict(UNSURE, **{"1": decided(person=True)})) == (0, {"1": "work_now", "9": "cant_check"})


@pytest.mark.parametrize("newest", [dict(stale=1), dict(line_key="L-9"), dict(signal="DENIED_OTHER")], ids=["stale", "one line", "another kind"])
def test_an_older_refusal_waits_under_no_item_that_is_none_of_a_whole_claim(newest):
    """What left the lists, and one line's own refusal, hold no whole claim that an older refusal could wait under."""
    old, new = whole("1", "2026-04-28", ["14301"]), dict(whole("9", "2027-04-05", ["14301"]), **newest)
    assert listed([old, new], UNSURE) == (0, {"1": "work_now", "9": "cant_check"})


def test_whole_refusals_with_no_claim_number_are_never_one_claim():
    """Two items with no claim number say nothing of being about one claim."""
    old, new = (dict(whole(k, d, ["14301"]), patient_control_number=None) for k, d in (("1", "2026-04-28"), ("9", "2027-04-05")))
    assert listed([old, new], {}) == (0, {"1": "work_now", "9": "work_now"})


def test_what_does_not_wait_under_it_is_still_listed_once():
    """Two answers of another payer beside it: the older of them waits under the newer, as any two do. One alone stays."""
    newest, mine = whole("9", "2027-04-05", ["14301"]), whole("1", "2026-04-28", ["14301"])
    other = [whole("2", "2026-04-20", ["14301"], payer="Aetna"), whole("3", "2026-06-01", ["14301"], payer="Aetna")]
    assert listed([mine, other[0], newest], UNSURE) == (1, {"1": "9", "2": "work_now", "9": "cant_check"})
    assert listed([mine, *other, newest], UNSURE) == (2, {"1": "9", "2": "3", "3": "work_now", "9": "cant_check"})


# ------------------------------------------------------------------- a share that went to another insurer than EMA lists
def share(*sends, second="Humana", **ev):
    """went_elsewhere for a share whose second payer in EMA is `second`; sends: (day, 837 payer, its place on the claim)."""
    return SP.went_elsewhere({"item": {"signal": "SECONDARY_NOT_BILLED", "payer_group": "Medicare KY (CGS J15)", "evidence": json.dumps(dict({"second_payer": second}, **ev))},
                              "s837": [{"date": d, "payer": p, "resp": r, "payer_id": ""} for d, p, r in sends], "ema": {"lines": []}})


def test_a_share_went_elsewhere_only_where_the_newest_claim_to_a_second_payer_says_so():
    assert share(("2026-04-02", "CIGNA TEST PLAN", "S")) and "cigna" in share(("2026-04-02", "CIGNA TEST PLAN", "S")).lower()
    assert share(("2026-04-02", "HUMANA TEST", "S")) is None                                           # the one EMA lists
    assert share(("2026-04-02", "CIGNA TEST PLAN", "S"), ("2026-05-02", "HUMANA TEST", "S")) is None    # sent on to it since
    assert share(("2026-04-02", "CIGNA TEST PLAN", "P")) is None                                       # a claim to a first payer
    assert share((None, "CIGNA TEST PLAN", "S")) is None and share(("2026-04-02", None, "S")) is None   # no day, or nobody named
    assert share(("2026-04-02", "CIGNA TEST PLAN", "S"), second=None) is None                          # EMA lists nobody
    # the first payer's own remittance says where it sent the claim: that name is in every sentence already
    assert share(("2026-04-02", "CIGNA TEST PLAN", "S"), second_differs=True, forwarded_to="CIGNA TEST PLAN") is None


# ------------------------------------------------------------------- second payers: small conditions
def test_a_second_payer_paid_as_if_first_only_beyond_a_share_it_owes():
    f = {"shortfall_cents": 2000}
    assert SP._paid_as_if_first({"second_paid": 9000}, f) and not SP._paid_as_if_first({"second_paid": 2000 + S.SLACK_CENTS}, f)
    assert not SP._paid_as_if_first({"second_paid": 9000}, {"shortfall_cents": 0})      # (what it owes is not known)


def test_the_words_of_a_second_payers_duplicate_refusal_name_the_day_only_where_it_is_known():
    got = {"kind": "restore", "first": "Medicare", "on": "2026-03-20", "second_paid": 9000, "second_on": "2026-04-20"}
    f = {"shortfall_cents": 2000}
    assert "took it back on May 4, 2026 and calls" in SP._dup_why(dict(got, took_on="2026-05-04"), "Cigna", f)
    assert "took it back and calls" in SP._dup_why(got, "Cigna", f)


def test_the_label_of_a_second_payers_share_is_for_such_a_share_that_is_open():
    f = {"signal": "SECONDARY_NOT_BILLED", "state_rule": SP.LEFT_OUT, "work_state": "work_now"}
    assert SP.label(f)
    assert SP.label(dict(f, signal="TAKEBACK")) is None and SP.label(dict(f, work_state="done")) is None


def test_a_plan_left_the_deductible_to_the_patient_only_where_it_paid_nothing_of_it():
    key, own = (DOS, "99213"), {"line_key": "S1", "paid_cents": 0}
    def left(own, why, owed=10000):
        det = SimpleNamespace(adj={"S1": why})
        return SP.left_it_all(det, "Cigna", {key: (("2026-03-20",), {})}, {key: (("2026-04-20",), own)}, {}, "B1", lambda x: (owed,))
    assert left(own, [("OA", "1", 10000)]) == "2026-04-20"
    assert left(own, [("OA", "1", 4000), ("CO", "45", 6000)]) is None                   # it left only part of it
    assert left(dict(own, paid_cents=2500), [("OA", "1", 10000)]) is None               # it paid some


@pytest.mark.parametrize("points,second", [({"rmk": ["MA04"]}, True), ({"crmk": ["n4"]}, True), ({"adj": [("CO", "22", 100)]}, True), ({"rmk": ["N130"]}, False)],
                         ids=["a_remark_of_the_line", "a_remark_of_the_claim", "reason_22", "another_remark"])
def test_a_payer_is_second_where_an_answer_of_its_own_says_another_comes_first(monkeypatch, points, second):
    monkeypatch.setattr(SP, "listed_second", lambda fx, grp: False)
    x = dict({"payer": "CIGNA TEST PLAN", "adj": [], "rmk": [], "crmk": []}, **points)
    assert SP.answers_second({"item": {}, "r835": {"rows": [x]}}, x) is second


# ------------------------------------------------------------------- what EMA's postings say a payer allows
def test_the_dearest_procedure_of_a_day_prices_it_whichever_row_comes_first():
    """The day's second procedure may be paid at half: only the dearest one's allowed amount is the payer's price."""
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE ema_lines (link, svc, cpt, person, name_key, units, charges, facility)")
    c.execute("CREATE TABLE ema_line_payments (link, svc, cpt, name_key, payer_group, allowed, role)")
    for link, svc, codes in ((1, DOS, (("11402", 9000), ("12031", 21000))), (2, "2026-04-02", (("12031", 21000), ("11402", 9000)))):
        for cpt, allowed in codes:
            c.execute("INSERT INTO ema_lines VALUES (?,?,?,?,?,1,50000,0)", (link, svc, cpt, 7, None))
            c.execute("INSERT INTO ema_line_payments VALUES (?,?,?,?,'Cigna',?,'primary')", (link, svc, cpt, None, allowed))
    by_person, by_group = detect.Detector._load_ema_allowed(SimpleNamespace(conn=c))
    assert by_person == {(("p", 7), "Cigna", "12031"): [("2026", 21000)] * 2} and set(by_group) == {("Cigna", "12031")}, (by_person, by_group)


# ------------------------------------------------------------------- the page's words, where a condition picks them
def test_the_page_says_which_eob_answer_is_missing():
    says = lambda r: A.asked({"carc": "16", "rarc": r, "procedure_code": "99213"})[0]["says"]        # noqa: E731
    assert "(its EOB) is missing" in says("N4") and "does not know which insurer pays first" in says("MA04"), (says("N4"), says("MA04"))


def test_the_eob_is_named_by_its_insurer_and_day_only_where_both_are_known():
    got = {"group": "Medicare KY (CGS J15)", "date": "2026-03-20"}
    general = "the first insurer's EOB for this service (what it allowed, paid and left)"
    named = A.eob_words({"_eob": dict(got, codes="PR-1")}, "the first insurer")
    assert "answer of Mar 20, 2026" in named and "paid nothing, PR-1" in named, named
    assert "paid nothing" not in A.eob_words({"_eob": got}, "the first insurer")
    for half in ({"group": got["group"]}, {"date": got["date"]}, {}):
        assert A.eob_words({"_eob": half}, "the first insurer") == general, half


def test_a_plan_pays_only_behind_medicare_where_ema_lists_it_there_and_nowhere_else():
    f = {"payer_kind": "medicare", "payer_group": "Medicare KY (CGS J15)", "payer_name": "KY MEDICARE TEST"}
    def lines(*pairs):
        return {"ema": {"lines": [{"primary_payer": p, "secondary_payer": s} for p, s in pairs]}}
    med, plan, ma = "KY MEDICARE TEST", "CIGNA TEST PLAN", "HUMANA TEST MEDICARE ADVANTAGE"
    grp, adv = S._grp_kind(plan)[0], S._grp_kind(ma)[0]
    assert A._only_behind_medicare(f, lines((med, plan)), grp) is True
    assert A._only_behind_medicare(f, None, grp) is False                                           # nothing on file to say so
    assert A._only_behind_medicare(dict(f, payer_kind="commercial", payer_group="Aetna", payer_name="AETNA"), lines((med, plan)), grp) is False
    assert A._only_behind_medicare(f, lines((med, None)), grp) is False                             # not listed at all
    assert A._only_behind_medicare(f, lines((med, plan), (plan, None)), grp) is False               # first on another line of the visit
    assert A._only_behind_medicare(f, lines((med, ma)), adv) is False                               # it stands in for Medicare


def test_a_review_still_open_names_the_day_the_number_and_the_dispute_only_where_known(monkeypatch):
    f = {"procedure_code": "17110", "service_date": DOS, "payment_date": "2026-04-02", "carc": "133", "payer_group": "Aetna", "payer_name": "AETNA",
         "evidence": "{}", "signal": "DENIED_OTHER"}
    monkeypatch.setattr(A, "dispute_day", lambda f, fx, t: "2026-10-01")
    monkeypatch.setattr(A, "_claim_number", lambda fx: "PC1")
    got = A._under_review(f, None, "2026-06-01")
    assert "its answer on Apr 2, 2026 says" in got["do"] and "(PC1)" in got["steps"][0] and "before Oct 1, 2026 ends" in got["steps"][-1], got
    monkeypatch.setattr(A, "dispute_day", lambda f, fx, t: None)
    monkeypatch.setattr(A, "_claim_number", lambda fx: "")
    got = A._under_review(dict(f, payment_date=None), None, "2026-06-01")
    assert "its answer says" in got["do"] and "gave: what" in got["steps"][0] and "dispute" not in " ".join(got["steps"]), got


# ------------------------------------------------------------------- a payer's newer answer that only EMA shows
def newer_answer(reasons=None, pays=None, rows=(), balance=6000, person=False):
    """hindsight._priced_again for a refusal of Apr 1 whose payer answered again on Apr 20, as EMA posted it: $0 under a check no
    remittance on file has, with OA-23 of $90.00 written down that day. Returns (state, rule, text) or None."""
    on = "2026-04-20"
    cut = {"grp": "OA", "code": "23", "cls": "routine", "contr": 9000, "nonc": 0, "first": on, "last": on}
    pay = {"posted": on, "cents": 0, "group": "Anthem / BCBS", "trace_key": "T9", "in_835": False}
    fx = {"item": {"finding_id": "F1", "signal": "DENIED_MISSING_INFO", "line_key": "L", "payment_date": "2026-04-01", "payer_group": "Anthem / BCBS",
                   "service_date": DOS, "procedure_code": "99213", "evidence": "{}"},
          "r835": {"rows": list(rows)},
          "ema": {"pays": [dict(pay, **p) for p in (pays or [{}])], "reasons": [dict(cut, **r) for r in (reasons if reasons is not None else [{}])],
                  "lines": [{"svc": DOS, "cpt": "99213", "link": 1, "balance": balance, "charges": 15000, "ins_paid": 0, "contractual": 9000,
                             "noncontractual": 0, "pat_paid_joined": 0, "pat_adj_joined": 0}]}}
    res = {"person": True} if person else {}
    return hindsight._priced_again(fx, res, "2026-05-03", lambda state, rule, text, rows: (state, rule, text))


def test_a_newer_answer_only_ema_shows_is_looked_up_first_where_it_reads_as_a_plain_price():
    got = newer_answer()
    assert got and got[:2] == ("work_now", hindsight.RULE_ANSWERED) and "$90.00 written down (OA-23)" in got[2], got
    # a reason of another day, and what it left to the patient, are no part of the write-down
    got = newer_answer([{}, {"code": "45", "contr": 1000, "first": "2026-04-03", "last": "2026-04-03"}, {"grp": "PR", "code": "1", "contr": 0, "nonc": 6000}])
    assert got and "$90.00 written down (OA-23)" in got[2], got


@pytest.mark.parametrize("shape", [
    dict(pays=[{"in_835": True}]),                                                          # EMA itself says its remittance is on file
    dict(rows=[{"tk": "T9", "line_key": "L9"}]),                                            # and so does the remittance
    dict(pays=[{}, {"cents": 500, "posted": "2026-04-10"}]),                                # it paid something since
    dict(reasons=[]), dict(reasons=[{"first": "2026-04-03", "last": "2026-04-03"}]),        # nothing was written down with it
    dict(reasons=[{}, {"grp": "CO", "code": "16", "cls": "denial", "contr": 0, "nonc": 6000}]),     # it refuses again
    dict(reasons=[{"nonc": -9000}]),                                                        # a write-down and its undoing
    dict(reasons=[{"first": "2026-04-03"}]),                                                # one from before, corrected that day
    dict(balance=0), dict(person=True)],
    ids=["on_file_by_ema", "on_file_by_its_check", "paid_since", "no_reason", "reasons_of_another_day", "refused_again", "nets_to_nothing",
         "a_correction", "nothing_open", "a_person_works_it"])
def test_any_other_posting_after_the_refusal_is_no_plain_price(shape):
    assert newer_answer(**shape) is None


# ------------------------------------------------------------------- the plan a claim went to
@pytest.mark.parametrize("name,place,answered,want", [
    # most claims under the name were the company's Medicaid plan's, and the name says Medicaid: that plan
    ("HUMANA TEST MEDICAID", None, ("Humana Medicaid", "medicaid"), ("Humana Medicaid", "medicaid")),
    # ... a claim to it as second payer too, whatever claims under that name were answered as first
    ("HUMANA TEST MEDICAID", "S", ("Humana Medicaid", "medicaid"), ("Humana Medicaid", "medicaid")),
    # a plain name whose answers were mostly Medicaid's stays what the name says
    ("HUMANA TEST", None, ("Humana Medicaid", "medicaid"), None),
    # and so does one whose answers were mostly another kind of plan of the company
    ("HUMANA TEST", None, ("Humana Medicare Advantage", "medicare_advantage"), None),
    ("HUMANA TEST", None, ("Humana", "commercial"), ("Humana", "commercial")),
    ("HUMANA TEST", "S", ("Humana", "commercial"), ("Humana", "commercial"))])
def test_the_plan_behind_a_payers_name(name, place, answered, want):
    from collections import Counter
    votes = {unanswered.name_key("61101", name): Counter({answered: 12, ("Aetna", "commercial"): 1})}
    assert unanswered._by_its_name("61101", name, votes, place == "S") == want
    assert unanswered._by_its_name("61101", name, {unanswered.name_key("61101", name): Counter({answered: 9})}, place == "S") is None    # too few


def test_a_medicaid_plan_billed_second_is_never_read_as_the_plan_that_answered_first():
    from collections import Counter
    name, advantage = "HUMANA TEST MEDICAID", ("Humana Medicare Advantage", "medicare_advantage")
    votes = {unanswered.name_key("61101", name): Counter({advantage: 12})}
    assert unanswered._by_its_name("61101", name, votes, True) is None
    assert unanswered.sent_to("61101", name, {"61101": Counter({advantage: 40})}, "S", votes)[1] == "medicaid"
    assert unanswered.sent_to("61101", "HUMANA TEST", {"61101": Counter({advantage: 40})}, "S")[1] == "medicare_advantage"      # (no Medicaid in its name)


# ------------------------------------------------------------------- what a lowered visit is worth
@pytest.mark.parametrize("full,fits,known,want", [
    (11000, (11000, ""), True, 11000), (11000, (9350, ""), True, "own"), (11000, None, True, "own"), (11000, (11000, ""), False, "own"),
    (9000, (9000, ""), True, "own"), (0, (9350, ""), True, "own")],
    ids=["the_full_price_fits", "the_np_price_fits", "nothing_to_measure_by", "no_full_price_on_file", "the_full_price_is_the_lower", "no_price"])
def test_a_lowered_visit_takes_the_full_price_only_where_that_fits_its_answer(monkeypatch, full, fits, known, want):
    from remitwatch import plan_price
    monkeypatch.setattr(plan_price, "lowered_level", lambda *a: fits)
    det = SimpleNamespace(usual_rate=lambda l, code: (9350, "Cigna's own", {"tier": "pa_np"}), _rate_lookup=lambda *a: (full, "Cigna's own", {} if known else None),
                          _at_same_day_share=lambda l, rate, basis: (rate, basis), expected_allowed=lambda l, code: ("own", ""))
    assert detect.Detector.downcode_expected(det, {}, "99214", "99213", 7600)[0] == want


# ------------------------------------------------------------------- whose part a payment sent to the patient is
@pytest.mark.parametrize("kind,proof,never", [("medicare", {"sent_cents": 4000}, True), ("medicaid", {"sent_cents": 4000}, True),
                                              ("medicare", {"sent_cents": 4000, "not_assigned": True}, False), ("commercial", {"sent_cents": 4000}, False),
                                              ("medicare", {"sent_cents": 0}, False), ("medicaid", {}, False)])
def test_who_is_never_billed_for_what_the_payer_sent_the_patient(kind, proof, never):
    assert S.never_billed_the_payers_part({"payer_kind": kind}, proof) is never


# ------------------------------------------------------------------- the step of an item nobody can check yet
def test_only_an_item_that_waits_for_a_newer_report_says_to_wait_for_one():
    from remitwatch import insights
    say = lambda rule, state: insights.due_now("SECONDARY_NOT_BILLED", "review", None, rule, "Look for it.", state)          # noqa: E731
    assert say(silence.RULE, "cant_check") == silence.STEP
    assert say("cant_check_patient", "cant_check") != silence.STEP and say(silence.RULE, "work_now") != silence.STEP


# ------------------------------------------------------------------- a copy of a claim the payer answered elsewhere
@pytest.mark.parametrize("copy,said,proof", [
    ({"by": "835", "claim": "B2", "how": "paid", "paid_cents": 8000, "allowed_cents": 9000, "charge_cents": 15000},
     "on claim B2 on Mar 20, 2026 and paid $80.00. ", "charge $150.00, allowed $90.00; it paid $80.00"),
    ({"by": "ema", "how": "paid", "paid_cents": 8000, "share_cents": 1000, "charge_cents": 15000},
     "on another claim in EMA on Mar 20, 2026 and paid $80.00 (EMA has $10.00 left beside it). ", "charge $150.00; it paid $80.00 (EMA has $10.00 left"),
    ({"by": "835", "claim": "B2", "how": "to_patient", "share_cents": 9000}, "and put all $90.00 it allowed on the patient, paying nothing. ", "; it put all"),
    ({"by": "835", "claim": "B2", "how": "other_plan_paid"}, "and took its whole price off for what the other plan had paid (CO-22)", "; it took"),
    ({"by": "835", "claim": "B2", "how": "applied"}, "and applied the first payer's result and paid nothing (OA-23)", "; it applied")],
    ids=["paid", "paid_as_ema_shows_it", "to_the_patient", "the_other_plan_paid", "applied"])
def test_a_copys_refusal_names_the_claim_and_what_it_brought(monkeypatch, copy, said, proof):
    monkeypatch.setattr(S, "_carcs_text", lambda fx: "CO-18")
    f = {"carc": "18", "payer_group": "Aetna", "payer_name": "AETNA", "procedure_code": "99213", "payment_date": "2026-04-20",
         "evidence": json.dumps({"copy_of": dict(copy, date="2026-03-20")})}
    state, rule, text, rows = G.copy_on_another_claim({"item": f}, lambda *a: a)
    assert (state, rule) == ("done", "copy_of_an_answered_claim") and said in text and proof in rows[0]["text"], (text, rows[0]["text"])
    assert {r["source"] for r in rows} == {copy["by"]}
    # another reason, or an answer whose claim nobody can name, is no copy
    assert G.copy_on_another_claim({"item": dict(f, carc="16")}, lambda *a: a) is None
    assert G.copy_on_another_claim({"item": dict(f, evidence=json.dumps({"copy_of": {"by": "835", "how": "paid", "date": "2026-03-20"}}))}, lambda *a: a) is None


# ------------------------------------------------------------------- whose posting one of EMA's write-downs is
def priced(z=None, rows=None, pays=(), answers=None, cents=4000):
    """hindsight._priced_by_an_answer for a CO-45 of `cents` on 99213, posted on Apr 10, beside the remittance lines `rows` (the changes to
    one of Apr 1 whose CO-45 is $40.00)."""
    z = dict({"grp": "CO", "code": "45", "cpt": "99213", "first": "2026-04-10", "last": "2026-04-10"}, **(z or {}))
    row = {"line_key": "L1", "status": "1", "code": "99213", "ocode": None, "date": "2026-04-01", "tk": "T1", "trace": "", "adj": [("CO", "45", 4000)]}
    fx = {"r835": {"rows": [dict(row, **r) for r in ([{}] if rows is None else rows)]}, "ema": {"pays": list(pays)}}
    return hindsight._priced_by_an_answer(fx, z, cents, answers or {})


@pytest.mark.parametrize("shape,answers_own", [
    (dict(), True), (dict(cents=2500), False),                                                          # to the cent, or it is somebody's work
    (dict(rows=[{"adj": [("CO", "45", 1500)]}, {"adj": [("CO", "45", 2500)]}]), True),                   # two answers together
    (dict(rows=[{"status": "22"}]), False), (dict(rows=[{"date": "2026-04-20"}]), False),                 # a reversal; an answer of later
    (dict(rows=[{"date": None}]), False), (dict(rows=[{"code": "17110"}]), False),                        # no day; another service
    (dict(rows=[{"code": "99212", "ocode": "99213"}]), True), (dict(z={"cpt": None}, rows=[{"code": "17110"}]), True),
    (dict(rows=[{"adj": [("CO", "253", 4000)]}]), False),                                                 # another reason
    (dict(z={"first": None}), False), (dict(z={"last": None}), False), (dict(cents=0, rows=[{"adj": []}]), False),
    # an answer whose remittance is not on file, posted that very day; and one posted on another day
    (dict(rows=[], pays=[{"posted": "2026-04-10"}]), True), (dict(rows=[], pays=[{"posted": "2026-04-12"}]), False),
    (dict(rows=[{"adj": []}], pays=[{"posted": "2026-04-10", "trace_key": "T1"}]), False),                # (its remittance is on file)
    # a row over two days, one of them of a remittance on file
    (dict(z={"last": "2026-04-15"}, rows=[], pays=[{"posted": "2026-04-10"}], answers={"2026-04-15": {}}), True),
    (dict(z={"last": "2026-04-15"}, rows=[], pays=[{"posted": "2026-04-10"}]), False),
    (dict(z={"last": "2026-04-15"}, rows=[], answers={"2026-04-10": {}, "2026-04-15": {}}), False)])
def test_a_write_down_is_an_answers_own_only_where_the_answer_carries_it(shape, answers_own):
    assert priced(**shape) is answers_own


def test_a_posting_is_paired_with_the_remittance_of_its_own_check_alone():
    rows = [{"tk": "T1", "trace": "TESTCHECK100"}, {"tk": None, "trace": None}]
    found = lambda p: [x["tk"] for x in hindsight._remitted_as({"r835": {"rows": rows}}, p)]        # noqa: E731
    assert found({"trace_key": "T1"}) == found({"trace_835": "T1"}) == found({"check": "TESTCHECK100"}) == ["T1"]
    assert found({}) == found({"trace_key": "T2", "trace_835": "T2", "check": "TESTCHECK200"}) == []


@pytest.mark.parametrize("change", [
    lambda fx: fx["item"].update(line_key=None), lambda fx: fx["item"].update(signal="SECONDARY_NOT_BILLED"),
    lambda fx: fx["ema"]["pays"][0].update(group="Cigna"), lambda fx: fx["ema"]["pays"][0].update(posted="2026-04-01"),
    lambda fx: fx["ema"]["lines"].append(dict(fx["ema"]["lines"][0], link=2))],
    ids=["a_whole_claim", "a_second_payers_share", "another_payers_posting", "the_refusals_own_day", "two_lines_in_ema"])
def test_the_newer_answer_is_the_items_own_payers_on_its_one_line(monkeypatch, change):
    seen = {}
    real = hindsight._priced_again
    def with_change(fx, *a):
        change(fx)
        seen["got"] = real(fx, *a)
        return seen["got"]
    monkeypatch.setattr(hindsight, "_priced_again", with_change)
    newer_answer()
    assert seen["got"] is None


# ------------------------------------------------------------------- the day a refusal was first given
def first_given(*others):
    """Detector._first_given for a refusal of Jun 1 (CO-16 on 99213): the bill's other answers as changes to one of Apr 1 like it."""
    line = {"line_key": "L", "procedure_code": "99213", "service_date": DOS, "patient_control_number": "B1", "claim_status_code": "1", "payment_date": "2026-06-01",
            "mine": True, "why": [("CO", "16", 100)]}
    all_ = [line, *({**line, "line_key": f"L{n}", "payment_date": "2026-04-01", **o} for n, o in enumerate(others))]
    det = SimpleNamespace(adj={o["line_key"]: o["why"] for o in all_}, _one_payer=lambda o, who: o["mine"])
    return detect.Detector._first_given(det, all_, line, ("P", "G", "N"))


def rerun(**o):
    """The refusal as first given on Apr 1, and its reversal on May 1, both changed as `o` says."""
    return [dict(o), dict(o, claim_status_code="22", payment_date="2026-05-01")]


@pytest.mark.parametrize("others,day", [
    (rerun(), "2026-04-01"), ([{}], "2026-06-01"),                                                     # reversed and given again; only given twice
    (rerun(procedure_code="17110"), "2026-06-01"), (rerun(service_date="2026-03-03"), "2026-06-01"), (rerun(patient_control_number="B2"), "2026-06-01"),
    (rerun(mine=False), "2026-06-01"), (rerun(why=[("CO", "50", 100)]), "2026-06-01"),
    (rerun(why=[("CO", "16", 100), ("CO", "45", 0)]), "2026-04-01"),                                    # (a reason of $0.00 says nothing)
    ([{"payment_date": "2026-05-15"}, {"claim_status_code": "22", "payment_date": "2026-05-01"}], "2026-06-01"),      # given only after that reversal
    ([{}, {"claim_status_code": "22", "payment_date": "2026-06-05"}], "2026-06-01")],                  # reversed only since
    ids=["run_again", "never_reversed", "another_code", "another_day", "another_claim", "another_payer", "another_reason", "a_reason_of_nothing",
         "after_the_reversal", "reversed_since"])
def test_a_refusal_run_again_is_as_old_as_its_first(others, day):
    assert first_given(*others) == day


def test_a_refusal_with_no_reason_is_never_older_than_itself():
    line = {"line_key": "L", "procedure_code": "99213", "service_date": DOS, "patient_control_number": "B1", "claim_status_code": "1", "payment_date": "2026-06-01"}
    rows = [line, dict(line, line_key="L1", payment_date="2026-04-01"), dict(line, line_key="L2", payment_date="2026-05-01", claim_status_code="22")]
    det = SimpleNamespace(adj={}, _one_payer=lambda o, who: True)
    assert detect.Detector._first_given(det, rows, line, ("P", "G", "N")) == "2026-06-01"


# ------------------------------------------------------------------- what is looked at before a bill goes to the patient
@pytest.mark.parametrize("carc,share,member,ask", [
    ("27", None, "no", "plan"), ("242", None, "no", "network"), ("288", None, "unclear", "coverage"), ("288", None, "no", None), ("204", None, "no", None),
    ("204", {"by": {"carc": "27"}}, "no", "plan"), ("27", {"by": {"carc": "204"}}, "no", None)],
    ids=["no_coverage", "network", "referral_of_an_unclear_member", "referral", "not_covered", "the_bills_own_answer", "not_the_refusals"])
def test_what_is_looked_at_before_a_bill_is_by_the_reason_of_the_answer_it_is_from(monkeypatch, carc, share, member, ask):
    monkeypatch.setattr(S, "referral_member", lambda fx: member)
    fx = {"item": {"carc": carc, "procedure_code": "99213", "payer_group": "Aetna", "payer_kind": "commercial", "evidence": "{}"}, "dx": None,
          "r835": {"rows": []}}
    assert (S.ask_before_bill(fx, share) or {}).get("ask") == ask


# ------------------------------------------------------------------- which kind of answer a refusal is
@pytest.mark.parametrize("carc,rarc,signal,kind", [
    ("133", "", "DENIED_OTHER", "under_review"),
    ("252", "", "DENIED_OTHER", "document"), ("226", "", "DENIED_OTHER", "document"), ("16", "N706", "DENIED_OTHER", "document"),
    # N4 asks for the first insurer's EOB beside a reason that says something is missing, or that another plan pays first
    ("16", "N4", "DENIED_MISSING_INFO", "document"), ("22", "N4", "DENIED_MISSING_INFO", "document"),
    ("50", "N4", "DENIED_MISSING_INFO", None), ("16", "N4", "DENIED_OTHER", None),
    # A1 says only that a remark says why
    ("A1", "N480", "DENIED_OTHER", "document"), ("A1", "MA04", "DENIED_OTHER", "document"), ("50", "N480", "DENIED_OTHER", None), ("A1", "", "DENIED_OTHER", None),
    ("16", "N362", "DENIED_OTHER", "units"), ("16", "", "DENIED_OTHER", None)])
def test_the_kind_of_a_refusal_is_read_from_its_reason_and_remark_together(carc, rarc, signal, kind):
    f = {"signal": signal, "category": "denial", "carc": carc, "rarc": rarc, "procedure_code": "17110", "payer_kind": "commercial", "payer_group": "Aetna",
         "payer_name": "AETNA", "evidence": "{}", "line_key": "L", "service_date": DOS, "payment_date": "2026-04-01", "modifiers": "[]", "actionable": "review"}
    assert A.kind(f, None) == kind


# ------------------------------------------------------------------- the paper a payer asked for, and whose it is
def paper(monkeypatch, rarc, *, kind="commercial", known=True, first=None, others=(), told=None, eob=None):
    """answer_steps._document's step for a CO-16 with `rarc`: `first` the first payer's answer on file, `others` and `told` the other plans EMA
    and the remittance name, `known` whether the claim's own files were read."""
    def of_the_eob(got):
        def look(f, fx):
            assert "M127" not in rarc and not f.get("_eob"), "no EOB was asked for, or it is at hand"
            return got
        return look
    monkeypatch.setattr(A, "first_payers_answer", of_the_eob(first))
    monkeypatch.setattr(A, "_plans_seen", of_the_eob((list(others), told)))
    monkeypatch.setattr(A, "dispute_day", lambda f, fx, t: "2026-10-01")
    monkeypatch.setattr(A, "_claim_number", lambda fx: "")
    monkeypatch.setattr(A, "_named", lambda f, fx, *codes: "(CO-16)")
    f = {"signal": "DENIED_MISSING_INFO", "category": "denial", "carc": "16", "rarc": rarc, "procedure_code": "17110", "payer_kind": kind, "evidence": "{}",
         "payer_group": "Medicare KY (CGS J15)" if kind == "medicare" else "Aetna", "payer_name": "KY MEDICARE TEST" if kind == "medicare" else "AETNA",
         "service_date": DOS, "payment_date": "2026-04-01", "appeal_deadline": "2026-09-01", "_eob": eob}
    got = A._document(f, {"s837": [], "ema": {"lines": []}} if known else None, "2026-06-01")
    return got["do"], " ".join(got["steps"])


ALONE = "The patient has no other insurance"


def test_a_note_asked_for_beside_an_eob_is_the_note(monkeypatch):
    do, steps = paper(monkeypatch, "N4,M127")
    assert "it asked for the medical record" in do and "EOB" not in do and ALONE not in steps, (do, steps)
    do, steps = paper(monkeypatch, "M127")
    assert "it asked for the medical record" in do and ALONE not in steps, (do, steps)


def test_an_eob_asked_for_is_the_first_payers_where_its_answer_is_on_file(monkeypatch):
    do, steps = paper(monkeypatch, "N4", first={"payer": "Medicare KY", "on": "2026-03-20"})
    assert "Medicare KY's remittance of Mar 20, 2026" in do and ALONE not in steps, (do, steps)
    # at hand already (the first payer's own page hands it over): nobody looks for it, and nobody says that there is none
    do, steps = paper(monkeypatch, "N4", eob={"group": "Medicare KY (CGS J15)", "date": "2026-03-20"})
    assert "Find out which plan" not in do and "answer of Mar 20, 2026" in do, (do, steps)


def test_with_no_other_plan_on_file_the_plan_is_found_first(monkeypatch):
    do, steps = paper(monkeypatch, "N4")
    assert do.startswith("Find out which plan Aetna holds as the one that pays first") and "They had no other plan that day" in steps and ALONE not in steps, (do, steps)
    # one EMA names, one the remittance names, files nobody read, and Medicare's own request: the paper itself, and the way out where there is none
    for shape in ({"others": ["Cigna"]}, {"known": False}):
        do, steps = paper(monkeypatch, "N4", **shape)
        assert do.startswith("Send Aetna") and ALONE in steps, (shape, do, steps)
    do, steps = paper(monkeypatch, "N4", kind="medicare")
    assert "with a redetermination by Oct 1, 2026" in do and ALONE in steps, (do, steps)
    do, steps = paper(monkeypatch, "N4", told="CIGNA TEST PLAN")
    assert "Cigna's EOB" in do and "as the plan that pays first" in do and "No claim to Cigna is on file here: bill it first" in steps and ALONE not in steps, (do, steps)


# ------------------------------------------------------------------- the same refusal, given again
MISSING = {"signal": "DENIED_MISSING_MODIFIER", "category": "denial", "carc": "16", "rarc": "N822", "procedure_code": "99213", "modifiers": '["25"]', "line_key": "L",
           "service_date": DOS, "payment_date": "2026-04-01", "payer_group": "Aetna", "payer_name": "AETNA", "payer_kind": "commercial", "evidence": "{}",
           "actionable": "correct_and_resubmit"}


@pytest.mark.parametrize("change,times", [
    ({}, 2), ({"status": "22"}, 1), ({"code": "99212"}, 1), ({"svc": "2026-03-03"}, 1), ({"paid": 5000}, 1), ({"payer": "CIGNA TEST PLAN"}, 1),
    ({"adj": [("CO", "50", 100)]}, 1), ({"rmk": []}, 1), ({"rmk": [], "crmk": ["N822"]}, 2), ({"modifiers": '["24"]'}, 1), ({"date": "2026-04-01", "claim_key": "C1"}, 1)],
    ids=["again", "a_reversal", "another_code", "another_day", "paid", "another_payer", "another_reason", "another_remark", "the_remark_on_the_claim",
         "another_modifier", "the_same_answer"])
def test_a_refusal_is_given_again_only_where_all_of_it_is_the_same(change, times):
    x = {"status": "1", "svc": DOS, "code": "99213", "ocode": None, "paid": 0, "payer": "AETNA", "cfi": "12", "adj": [("CO", "16", 100)], "rmk": ["N822"], "crmk": [],
         "modifiers": '["25"]', "date": "2026-04-01", "claim_key": "C1", "line_key": "L"}
    assert A.times_refused(MISSING, {"r835": {"rows": [x, dict(x, date="2026-05-01", claim_key="C2", line_key="L2", **{})
                                                       | change]}}) == times
    assert A.times_refused(MISSING, None) == 1


@pytest.mark.parametrize("times,mods,dis,way,fix,again", [
    (2, '["25"]', "2026-10-01", "corrected", A.CHECK_THE_MODIFIER + "99213", True), (3, '["25"]', "2026-10-01", "check", A.CHECK_THE_MODIFIER + "99213", True),
    (1, '["25"]', "2026-10-01", "corrected", A.CHECK_THE_MODIFIER + "99213", False),            # refused once: correct it
    (2, "[]", "2026-10-01", "corrected", A.CHECK_THE_MODIFIER + "99213", False),                # no modifier was on it: one is added
    (2, '["25"]', None, "corrected", A.CHECK_THE_MODIFIER + "99213", False),                    # no day left to dispute it
    (2, '["25"]', "2026-10-01", "reopening", A.CHECK_THE_MODIFIER + "99213", False),            # Medicare reopens it
    (2, '["25"]', "2026-10-01", "corrected", "add JZ to J3490", False)],                        # what is missing is known
    ids=["twice", "three_times", "once", "no_modifier", "too_late", "a_reopening", "the_modifier_is_known"])
def test_a_modifier_refused_again_with_it_on_is_disputed(monkeypatch, times, mods, dis, way, fix, again):
    monkeypatch.setattr(A, "to_fix", lambda f, fx: [{"key": "modifier", "codes": ["N822"], "says": "a modifier is missing", "fix": fix, "know": []}])
    monkeypatch.setattr(A, "times_refused", lambda f, fx: times)
    monkeypatch.setattr(A, "dispute_day", lambda f, fx, t: dis)
    monkeypatch.setattr(A, "correction", lambda f, fx, t: {"way": way, "clause": "send a corrected claim", "steps": [], "until": None})
    got = A._missing(dict(MISSING, modifiers=mods), None, "2026-06-01")["do"]
    assert (f"{times} times for a missing modifier" in got) is again, got


# ------------------------------------------------------------------- a payment under another of the payer's names
@pytest.mark.parametrize("paid,taken", [
    ({}, True), ({"line_key": None}, False), ({"code": "99212"}, False), ({"status": "22"}, False), ({"paid": 0}, False), ({"reversed_by": None}, False),
    ({"reversed_by": "R9"}, False)],
    ids=["reversed_by_the_payer", "a_whole_claims", "another_code", "a_reversal", "nothing_paid", "never_reversed", "reversed_by_another"])
def test_a_payment_under_another_name_is_the_payers_where_it_reversed_it_itself(paid, taken):
    """Paid under one of the administrator's names, taken back and refused under the other."""
    row_ = {"svc": DOS, "code": "99213", "ocode": None, "cfi": "12", "adj": [], "rmk": [], "crmk": [], "modifiers": "[]"}
    rows = [dict(row_, line_key="P", status="1", paid=9000, payer="WAUSAU TEST", date="2026-03-20", reversed_by="R1"),
            dict(row_, line_key="R1", status="22", paid=-9000, payer="UMR TEST", date="2026-04-01", reversed_by=None),
            dict(row_, line_key="L", status="1", paid=0, payer="UMR TEST", date="2026-04-01", adj=[("CO", "16", 15000)], reversed_by=None)]
    rows[0].update(paid)
    f = {"line_key": "L", "procedure_code": "99213", "service_date": DOS, "payment_date": "2026-04-01", "carc": "16", "payer_group": "UMR", "payer_name": "UMR TEST",
         "modifiers": "[]", "evidence": "{}"}
    got = A.taken_back(f, {"r835": {"rows": rows}})
    assert bool(got) is taken and (not got or (got["paid"], got["as"]) == (9000, "UHC Integrated Services (Wausau)")), got


# ------------------------------------------------------------------- the dollars a state leaves on its item
LIVE = [("work_now", "open"), ("cant_check", silence.RULE)]       # (one that waits for a newer report keeps the dollars of its work)
OVER = [("done", "ema_resolved"), ("cant_check", "cant_check_facility"), ("expired", "expired")]


def sized(tmp_path, monkeypatch, state, rule, patient=False, **st):
    """What Detector._set_states stores for an item of $90.00 whose state is decided as given: (its dollars, its expected amount)."""
    from remitwatch.store import Store
    store = Store(tmp_path / "remitwatch.sqlite")
    det = detect.Detector(store, run_id="r1", today="2026-06-01")
    f = {"finding_id": "1" * 24, "signal": "DENIED_OTHER", "category": "denial", "status": "open", "shortfall_cents": 9000, "expected_cents": 9000, "payer_group": "Aetna",
         "payer_name": "AETNA", "payer_kind": "commercial", "procedure_code": "99213", "carc": "16", "evidence": json.dumps({"payer_rate_cents": 12000}), "title": "Denied",
         "service_date": DOS, "payment_date": "2026-04-01"}
    monkeypatch.setattr(S, "patient_denial", lambda r: patient)
    monkeypatch.setattr(S, "states_of", lambda *a, **k: {f["finding_id"]: dict({"work_state": state, "rule": rule, "state_basis": "x", "evidence": []}, **st)})
    monkeypatch.setattr(once, "listed_once", lambda *a, **k: 0)
    det._set_states([f])
    store.close()
    return f["shortfall_cents"], f["expected_cents"]


@pytest.mark.parametrize("state,rule", LIVE + OVER)
def test_a_states_own_size_is_stored_while_its_work_is_open(tmp_path, monkeypatch, state, rule):
    live = (state, rule) in LIVE
    assert sized(tmp_path, monkeypatch, state, rule, size_cents=5000) == ((5000, 5000) if live else (9000, 9000))
    # what the first payer's part leaves of Medicaid's rate, and what is left of a claim some of whose services were billed again
    assert sized(tmp_path, monkeypatch, state, rule, paid_first_partial={"owed": 3000})[0] == (3000 if live else 9000)
    assert sized(tmp_path, monkeypatch, state, rule, recoded_part={"cents": 2000})[0] == (7000 if live else 9000)
    assert sized(tmp_path, monkeypatch, state, rule, recoded_part={"cents": 2000, "in_size": True})[0] == 9000
    # a service refused on the patient, worked with the payer: what the payer pays for it
    assert sized(tmp_path, monkeypatch, state, rule, patient=True)[0] == (12000 if live else 9000)


def test_some_sizes_stay_whatever_the_state_and_some_never_become_the_payers_rate(tmp_path, monkeypatch):
    done = sorted(S.SIZED_DONE_RULES)[0]
    assert sized(tmp_path, monkeypatch, "done", done, size_cents=5000) == (5000, 5000)
    assert sized(tmp_path, monkeypatch, "done", "ema_resolved", size_cents=5000, size_by=S.CORRECTED_REST) == (5000, 9000)       # (the payer's rate stays its yardstick)
    assert sized(tmp_path, monkeypatch, "work_now", "bill_patient_denial", patient=True)[0] == 9000                               # the patient's side


# ------------------------------------------------------------------- what a whole refusal asks for
@pytest.mark.parametrize("why,act", [("29", "review"), ("204", "review"), ("96", "review"), ("18", "review"), ("B11", "review"), ("133", "review"),
                                     ("16", "correct_and_resubmit"), ("4", "correct_and_resubmit"), ("50", "appeal"), ("197", "appeal")])
def test_a_claim_refused_whole_asks_for_what_its_reason_needs(tmp_path, why, act):
    """Too late, not covered, a duplicate, forwarded or still under review: a person looks first. Something missing or miscoded: a corrected
    claim. Anything else: an appeal."""
    from tests.review3.r3helpers import clm, sv
    from tests.test_expected_amounts import World, usual, who
    from tests.test_the_appeal_ends_first import AETNA, VISIT, after
    w = World(tmp_path, "file")
    w.remit(usual("99215", "260.00", "150.00", 100, dos="20260202", payer_cfi=AETNA[1]), "20260216", **AETNA[0])
    one = clm(VISIT, "4", "260.00", "0.00", sv("99215", "260.00", "0.00", 1, f"CAS*CO*{why}*260.00~", "20260302"), who=who(900), payer_ctl="UH900N0", dos="20260302")
    w.remit([one.replace("*0.00*12*", f"*0.00*{AETNA[1]}*", 1)], after(0).replace("-", ""), **AETNA[0])
    w.run(today=after(20))
    (f,) = w.rows("patient_control_number=?", VISIT)
    assert (f["signal"], f["actionable"], f["shortfall_cents"]) == ("CLAIM_DENIED_UNPAID", act, 15000), (f["signal"], f["actionable"], f["state_basis"])
    w.store.close()


# ------------------------------------------------------------------- a share the second payer paid on the claim's other lines
def claims_share(monkeypatch, *rows, owed=1000, balance=0):
    """second_payer._paid_the_claims_share of a supplement's refusal of 17110 ($10.00 left by Medicare), with these answers of the bill."""
    monkeypatch.setattr(S, "_ema_line_totals", lambda fx: {"balance": balance})
    base = {"svc": DOS, "ocode": None, "modifiers": "[]", "charge": 9000, "allowed": 0, "units": 1, "adj": [], "cadj": [], "rmk": [], "crmk": [], "paid": 0, "tk": "T",
            "reversed_by": None, "taken": 0, "payer_id": None, "cfi": None}
    out = [dict(base, line_key=f"L{i}", **x) for i, x in enumerate(rows)]
    out = [dict(x, line_key=None) if x.pop("no_key", False) else x for x in out]
    item = {"line_key": "L0", "claim_key": "SUP1", "payer_group": "Testgap", "payer_name": "TESTGAP", "procedure_code": "17110", "service_date": DOS, "shortfall_cents": owed,
            "signal": "DENIED_OTHER", "category": "denial"}
    return SP._paid_the_claims_share({"item": item, "r835": {"rows": [x for x in out if x["claim_key"] == "SUP1"], "bill_rows": out}, "ema": {"lines": []}}, owed)


def _sup(code, paid, **kw):
    return dict({"claim_key": "SUP1", "code": code, "paid": paid, "status": "2", "date": "2026-04-20", "payer": "TESTGAP"}, **kw)


def _med(code, share, **kw):
    return dict({"claim_key": "MED1", "code": code, "paid": 5000, "status": "1", "date": "2026-04-01", "payer": "MEDICARE TEST CONTRACTOR", "adj": [("PR", "2", share)]}, **kw)


REFUSED, LEFT_BOTH = _sup("17110", 0), (_med("17110", 1000), _med("99213", 1500))


def test_a_share_paid_on_the_claims_other_line_is_paid(monkeypatch):
    got = claims_share(monkeypatch, REFUSED, _sup("99213", 2500), *LEFT_BOTH)
    assert (got["paid"], got["left"], got["codes"], got["on"], got["first_on"]) == (2500, 2500, ["99213"], "2026-04-20", "2026-04-01"), got
    # beyond the other line's own share, at least this one's: also where a third line is still unpaid
    assert claims_share(monkeypatch, REFUSED, _sup("99213", 2600), *LEFT_BOTH, _med("11102", 700))["paid"] == 2600


@pytest.mark.parametrize("rows,owed,balance", [
    ([REFUSED, _sup("99213", 1500), *LEFT_BOTH], 1000, 0),                                     # only the other line's own share
    ([REFUSED, _sup("99213", 2500, claim_key="SUP2"), *LEFT_BOTH], 1000, 0),                   # paid on another claim: whose share is it?
    ([REFUSED, _sup("99213", 2500, no_key=True), *LEFT_BOTH], 1000, 0),                        # a claim's total is no line's payment
    ([REFUSED, _sup("99213", 2500), *LEFT_BOTH], 1000, 5000),                                  # EMA still shows the line open
    ([REFUSED, _sup("99213", 500), _med("17110", 0), _med("99213", 500)], 1000, 0),            # less was left in all than the item asks for
    ([REFUSED, _sup("99213", 2500), _med("17110", 1000, status="2"), _med("99213", 1500, status="2")], 1000, 0),   # no first payer's answer at all
    ([REFUSED, _sup("99213", 2500), _med("17110", 1000)], 1000, 0)],                           # its own price where no share was left covers no other line
    ids=["its own share", "another claim", "no service", "open in EMA", "less was left", "no first answer", "no share there"])
def test_anything_less_than_the_claims_whole_share_leaves_the_line_open(monkeypatch, rows, owed, balance):
    assert claims_share(monkeypatch, *rows, owed=owed, balance=balance) is None


def test_the_newest_answer_of_the_first_payer_names_what_was_left(monkeypatch):
    old = [_med("17110", 900, claim_key="MED0", date="2026-03-20", payer="CIGNA TEST PLAN"), _med("99213", 900, claim_key="MED0", date="2026-03-20", payer="CIGNA TEST PLAN")]
    got = claims_share(monkeypatch, REFUSED, _sup("99213", 2500), *LEFT_BOTH, *old)
    assert (got["left"], got["first_on"]) == (2500, "2026-04-01") and "Cigna" not in str(got["first"]), got


def _more(monkeypatch, *, patient=1000, insurance=(), first="Medicare", never=False, member="no", second=True, state="work_now", rule="open", owed=1000, paid_on="2026-04-20",
          got=None):
    """second_payer.nothing_more with its readings set: the refusal of a $10.00 share, which EMA's newer A/R holds on the patient's account."""
    seen = []
    monkeypatch.setattr(S, "as_second_payer", lambda fx: second)
    monkeypatch.setattr(S, "medicaid_member", lambda fx: member)
    monkeypatch.setattr(S, "ar_sides", lambda fx, since: {"patient": [{"balance_cents": patient}] if patient else [], "insurance": list(insurance)})
    monkeypatch.setattr(S, "_ar_cents", lambda a: a["balance_cents"])
    monkeypatch.setattr(S, "_ar_row", lambda a, side: a)
    monkeypatch.setattr(S, "_billed_in_ema", lambda fx, res, ar, rows, cents, on, put, left_by: seen.append((cents, on, left_by)))
    monkeypatch.setattr(SP, "never_the_patients", lambda fx: never)
    monkeypatch.setattr(SP, "behind", lambda fx: {"first": first} if first else {})
    monkeypatch.setattr(SP, "_paid_the_claims_share", lambda fx, cents: got)
    fx = {"item": {"shortfall_cents": owed, "payment_date": paid_on, "payer_name": "TESTGAP", "payer_group": "Testgap", "procedure_code": "17110"}}
    res = {"work_state": state, "rule": rule}
    SP.nothing_more(fx, res)
    return seen, res


def test_a_refused_share_on_the_patients_account_is_the_patients(monkeypatch):
    assert _more(monkeypatch)[0] == [(1000, "2026-04-20", "Medicare")]


@pytest.mark.parametrize("kw", [{"patient": 0}, {"patient": 1300}, {"insurance": [{"balance_cents": 1000}]}, {"first": None}, {"never": True}, {"member": "yes"},
                                {"second": False}, {"state": "waiting"}, {"rule": "work_answered"}, {"owed": 0}, {"paid_on": None}],
                         ids=lambda kw: next(iter(kw)))
def test_a_refused_share_is_the_payers_wherever_one_thing_is_missing(monkeypatch, kw):
    seen, res = _more(monkeypatch, **kw)
    assert seen == [] and res.get("proof") is None and res["rule"] == kw.get("rule", "open"), (seen, res)


@pytest.mark.parametrize("paid,left,words", [(2500, 2500, "all that Medicare left on the claim ($25.00)"), (2600, 2500, "more than the $25.00 Medicare left on the claim"),
                                             (2400, 2500, "more than Medicare left there")])
def test_the_proof_of_a_paid_share_says_how_the_sums_compare(monkeypatch, paid, left, words):
    _seen, res = _more(monkeypatch, got={"paid": paid, "left": left, "codes": ["99213"], "first": "Medicare", "on": "2026-04-20", "first_on": "2026-04-01"})
    assert (res["work_state"], res["rule"]) == ("done", SP.CLAIM_PAID) and words in res["proof"]["text"], res


# ------------------------------------------------------------------- a service nobody asks for on its own, written off on a claim refused whole
def alone(lines: list[dict], left=(("G2211", "2026-03-02"),)) -> set:
    return S._closed_alone({"item": {"evidence": {"not_pursued_alone": [list(p) if isinstance(p, tuple) else p for p in left]}}, "ema": {"lines": lines}})


def ema_line(**kw) -> dict:
    return {"cpt": "G2211", "svc": "2026-03-02", "balance": 0, "ins_paid": 0, "contractual": 2919, "noncontractual": 0, **kw}


@pytest.mark.parametrize("name,line,closed", [
    ("written off as contractual", {}, True), ("written off as a denial", {"contractual": 0, "noncontractual": 2919}, True),
    ("no balance is named", {"balance": None}, True), ("still open", {"balance": 2919}, False), ("paid", {"ins_paid": 1500}, False),
    ("nothing was taken off", {"contractual": 0}, False), ("nothing is said of it", {"contractual": None, "noncontractual": None}, False),
    ("taken off and put back", {"contractual": 2919, "noncontractual": -2919}, False), ("another day's", {"svc": "2026-03-09"}, False),
    ("a service the claim is asked for", {"cpt": "99213"}, False)])
def test_a_service_nobody_asks_for_alone_is_closed_only_by_a_write_off(name, line, closed):
    assert alone([ema_line(**line)]) == ({("G2211", "2026-03-02")} if closed else set()), name


@pytest.mark.parametrize("left", [(), ("G2211",), (("G2211",),), (("G2211", "2026-03-02", 1),), (None,)])
def test_a_service_is_known_only_by_its_code_and_its_day(left):
    assert alone([ema_line()], left) == set()
