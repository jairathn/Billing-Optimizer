"""
A page names the payer a biller can call: the company on the remittance, never RemitWatch's own label for many companies.

The read of 28 Dec 2026: eight pages told the biller to ask "Self-funded plan TPAs" for something, fifteen named "Medicaid (other)", and
lists showed claims with "no answer from Self-funded plan TPAs". Those are names of groups RemitWatch made for payers its rules do not
know one by one; no portal, no phone number and no remittance carries them. Invented data only.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json

import pytest

from remitwatch import ask_items, codes, detect, ema_checks, fax, runtime, selfcheck, settled, states, story
from tests import ema_fixtures as F
from tests.test_837_sends import clm837, send
from tests.test_answered_again_says_the_request import SAME, _again, _marked
from tests.test_detect_second_payer_more import (S as DOS, SUP, W, _env, ema_claim,  # noqa: F401  (_env: strict steps, as the suite imports it)
                                                 first_payer, late)
from tests.test_ema_wiring import charge, load
from tests.test_never_answered_says_where_it_is import _item, _name, _paid_codes, _who, _world, activity, run
from tests.test_nothing_came_back import list_step
from tests.test_owner_work import hosts
from tests.test_scoreboard_year import store  # noqa: F401  (the file store and the compact image)
from tests.test_step_by_answer import ANSWERS, HOSTS, dd, refused, told, words
from tests.test_story import ledger  # noqa: F401
from tests.test_the_appeal_ends_first import World, _refused, after
from tests.test_the_appeal_ends_first import _item as the_visit

D = dt.date
TPA = dict(payer_name="TESTCARE BENEFIT ADMINISTRATORS", payer_group="Self-funded plan TPAs", payer_kind="commercial")
PLAN = dict(payer_name="TESTCARE HEALTH PLAN MEDICAID", payer_group="Medicaid (other)", payer_kind="medicaid")
GAP = dict(payer_name="TESTGAP LIFE MEDICARE SUPPLEMENT", payer_group="Medicare Supplement carriers", payer_kind="supplement")
LABELS = ("Self-funded plan TPAs", "Medicaid (other)", "Medicare Supplement carriers", "Medicare (other)")
OWN = [n for n, a in ANSWERS.items() if "payer" not in a[0]]          # (the refusals told of a plan with rules of no one's own)


def everything(out: dict) -> str:
    """All a page says of an item: what to do, the verdict, the state's sentence, its proof and the story's rows (their `payer` field is the
    group, for the rules: no page shows it)."""
    nx, st = out["next_step"], out["state"]
    return " | ".join([words(out), str(st.get("state_basis")), str(nx.get("basis")), str(nx.get("expected_basis")), str((nx.get("recovery") or {}).get("basis")), str(nx.get("headline")), str(nx.get("why")), str(nx.get("instructions")),
                       json.dumps({k: v for k, v in (st.get("proof") or {}).items() if k != "payer"}), json.dumps(st.get("silence") or {}), *[str(r.get("text")) for r in out["story"]["rows"]]])


def test_a_group_of_many_companies_is_named_by_the_company():
    say = codes.payer_words
    assert say("Humana", "HUMANA TEST") == "Humana", "a company's own group is what billers call it"
    assert say(TPA["payer_group"], TPA["payer_name"]) == "TESTCARE BENEFIT ADMINISTRATORS"
    assert say("Self-funded plan TPAs Medicaid", "TESTCARE  BENEFIT ADMINISTRATORS ") == "TESTCARE BENEFIT ADMINISTRATORS", "a product of the group, blanks tidied"
    assert say("Medicare (other)", "MEDICARE TEST REGION") == "MEDICARE TEST REGION"
    # no name on file, or the label itself as the name: words that say what it is, never the label
    assert [say(g, n) for g in LABELS for n in (None, g)] == ["the plan's administrator"] * 2 + ["the Medicaid plan"] * 2 + ["the Medicare supplement insurer"] * 2 + ["Medicare"] * 2
    assert say("Medicaid (other)", None, "The payer") == "The Medicaid plan", "at the start of a sentence"
    assert (say(None, None), say("", "TESTCARE LIFE"), say("Unknown", None, "The payer")) == ("the payer", "TESTCARE LIFE", "The payer")
    assert (codes.whose(TPA["payer_name"]), codes.whose("UMWA Health & Retirement Funds"), codes.whose("Humana"), codes.whose(None), codes.whose("", "")) == (
        "TESTCARE BENEFIT ADMINISTRATORS'", "UMWA Health & Retirement Funds'", "Humana's", "the payer's", "'s"), "in capitals as remittances write them"
    assert (codes.whose("Anthem / BCBS"), codes.whose("CGS"), codes.whose("TEST HEALTH PLANS")) == ("Anthem / BCBS's", "CGS's", "TEST HEALTH PLANS'"), "letters are no plural"
    assert all(codes.shared_group(g) and fax.shared_group(g) and fax.shared_group(g + " Medicare Advantage") for g in LABELS) and not codes.shared_group("Humana")


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("payer", [TPA, PLAN, GAP], ids=["administrator", "Medicaid plan", "supplement"])
@pytest.mark.parametrize("name", OWN)
def test_the_page_of_a_refusal_names_the_company_that_refused_it(store, ledger, tmp_path, host, payer, name):  # noqa: F811
    facts = ANSWERS[name][0]
    refused(store, **dict(facts, payer=payer))
    said = everything(told(store, ledger, tmp_path, host, dd(40)))
    assert not [x for x in LABELS if x in said], [said[max(0, said.find(x) - 90):said.find(x) + 60] for x in LABELS if x in said]
    assert payer["payer_name"] in said, said[:600]


# ============================================================ a whole run: the lists' titles and hints, and every page of them
KINDS = ["file", "compact"]


@pytest.fixture(params=KINDS)
def w(request, tmp_path, monkeypatch):
    got = W(request.param, tmp_path, monkeypatch)
    yield got
    got.close()


def page(w, f: dict, today: str) -> dict:
    got = story.explain(w.conn, f["finding_id"], today=today)
    return got.get("explain") or got


def test_a_run_writes_the_companys_name_in_the_title_the_hint_and_the_lists_line(w):
    """An administrator said the patient's coverage had ended (PR-27): the row of the list, what its export says to do, and the page."""
    first_payer(w, 8, payer=TPA["payer_name"], lines=[(DOS, "99213", 150, 0, [("PR", "27", 150)])])
    w.load(ema_claim(8, paid=0, co45=0, second=None, primary=TPA["payer_name"], payer=TPA["payer_name"]) + [late(D(2026, 6, 5))])
    w.run("2026-06-10")
    (f,) = w.items("signal = 'DENIED_COVERAGE_DATES'")
    assert (f["payer_group"], f["payer_name"]) == (TPA["payer_group"], TPA["payer_name"]), f["payer_group"]
    step = list_step(f, "2026-06-10")
    said = " | ".join([f["title"], str(f["hint"]), f["state_basis"], step, everything(page(w, f, "2026-06-10"))])
    assert not [x for x in LABELS if x in said], said[:900]
    assert f["title"].endswith(f"(PR-27, {TPA['payer_name']})") and TPA["payer_name"] in step, (f["title"], step)


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_with_no_answer_names_the_plan_to_look_it_up_at(tmp_path, kind, monkeypatch):
    s, lg = _world(tmp_path, kind, monkeypatch)
    name = "Testcare Health Plan Medicaid"
    _paid_codes(s, tmp_path, [("99214", "223.65", "90.00")], pay_date="20260227", start=500, payer="TESTCARE HEALTH PLAN MEDICAID")
    _paid_codes(s, tmp_path, [("99214", "223.65", "90.00")], pay_date="20260604", payer="TESTCARE HEALTH PLAN MEDICAID")
    load(s, lg, tmp_path, [charge(F.link_no(573), cpt="99214", amount=223.65, patient=_name(573), svc=D(2026, 3, 2), posted=D(2026, 3, 4),
                                  status="Payment Pending", payer=name, primary=name)] + activity(D(2026, 3, 25), 631, lag=10) + activity(D(2026, 6, 5), 632, lag=20))
    send(s, tmp_path, [clm837(F.claim_id(573), [("99214", "223.65", "20260302")], payer=("TESTCARE HEALTH PLAN MEDICAID", "THP01"), who=_who(573))], "20260305")
    run(s, lg)
    f = _item(s, 573)
    assert (f["signal"], f["payer_group"], f["work_state"]) == ("NO_ANSWER", "Medicaid (other)", "work_now"), (f["signal"], f["payer_group"], f["state_basis"])
    step = list_step(f, "2026-06-10")
    said = " | ".join([f["title"], str(f["hint"]), f["state_basis"], step, everything(drawer_page(s, f))])
    assert not [x for x in LABELS if x in said], [said[max(0, said.find(x) - 90):said.find(x) + 60] for x in LABELS if x in said]
    assert f"no answer from {f['payer_name']} in" in f["title"] and f["payer_name"] in step, (f["title"], step)
    lg.close()
    s.close()


def drawer_page(s, f: dict) -> dict:
    got = story.explain(s.conn, f["finding_id"], today="2026-06-10")
    return got.get("explain") or got


def test_a_second_payer_of_a_group_of_many_is_named_alone():
    """"TESTCARE HEALTH PLAN MEDICAID (one of the Medicaid (other))" told a biller nothing; "(one of the Medicare Supplement carriers)" does."""
    def fx(group: str, name: str | None) -> dict:
        return {"item": {"signal": "SECONDARY_NOT_BILLED", "evidence": {"second_payer": group}}, "ema": {"lines": [{"secondary_payer": name}] if name else []}}
    assert story._second_name(fx("Medicaid (other)", "Testcare Health Plan Medicaid")) == "Testcare Health Plan Medicaid"
    assert story._second_name(fx("Medicare Supplement carriers", SUP)) == f"{SUP} (one of the Medicare Supplement carriers)"
    assert story._second_name(fx("Self-funded plan TPAs", TPA["payer_name"])) == f"{TPA['payer_name']} (one of the Self-funded plan TPAs)"
    # nobody named it: what kind of payer it is, never the label as if it were a company
    assert (story._second_name(fx("Medicaid (other)", None)), story._second_name(fx("Medicare Supplement carriers", None))) == (
        "the Medicaid plan", "the Medicare supplement insurer")
    assert story._second_name(fx("Cigna", None)) == "Cigna"


def test_the_time_a_group_of_many_answers_in_is_never_told_as_one_companys():
    assert ema_checks.turnaround_text("Humana", 45) == "Humana answers 95% of claims within 45 days"
    assert ema_checks.turnaround_text("Self-funded plan TPAs", 45) == "payers like it answer 95% of claims within 45 days"
    assert ema_checks.turnaround_text(None, 45) == "This payer answers 95% of claims within 45 days"


def test_the_list_its_export_the_page_and_ask_name_the_company(tmp_path, monkeypatch):
    """The Payer column said "Self-funded plan TPAs": a biller could not tell from the list whom to call. Both hosts."""
    x = W("file", tmp_path, monkeypatch)
    first_payer(x, 8, payer=TPA["payer_name"], lines=[(DOS, "99213", 150, 0, [("CO", "197", 150)])])
    first_payer(x, 9, payer="HUMANA TEST", trace=F.check_no(109), last="OTHER", lines=[(DOS, "99213", 150, 0, [("CO", "197", 150)])])
    x.run("2026-06-10")
    ids = {f["payer_group"]: f["finding_id"] for f in x.items("category = 'denial'")}
    x.close()
    (tmp_path / "ema_ledger_file.sqlite").rename(tmp_path / "ema_ledger.sqlite")
    monkeypatch.setattr(runtime, "_utc_now", lambda: dt.datetime(2026, 6, 10, 15, tzinfo=dt.timezone.utc))
    for host, c in hosts(monkeypatch, str(tmp_path / "store.sqlite"), tmp_path):
        rows = {r["finding_id"]: r for r in c.get("/api/findings", params={"state": "todo", "status": "all", "limit": 200}).json()["items"]}
        text = c.get("/api/findings.csv", params={"view": "worklist", "state": "todo", "status": "all"}).text.lstrip("\ufeff")
        payers = {r["Payer"] for r in csv.DictReader(io.StringIO(text))}
        assert payers == {TPA["payer_name"], "Humana"}, (host, payers)
        for group, name in ((TPA["payer_group"], TPA["payer_name"]), ("Humana", None)):
            page = c.get(f"/api/findings/{ids[group]}?story=1").json()["finding"]
            got = [rows[ids[group]].get("payer_said"), page.get("payer_said"), ask_items.item_answer(ids[group]).get("payer_name")]
            assert got == [name] * 3 and rows[ids[group]]["payer_group"] == group, (host, group, got)


def test_an_item_that_stands_for_the_whole_group_keeps_the_groups_name():
    one = {"signal": "DENIED_OTHER", "title": "99213 refused (CO-A1, Self-funded plan TPAs)", "hint": "Self-funded plan TPAs paid it before", **TPA}
    detect.own_name(one)
    assert (one["title"], one["hint"]) == ("99213 refused (CO-A1, TESTCARE BENEFIT ADMINISTRATORS)", "TESTCARE BENEFIT ADMINISTRATORS paid it before")
    many = {"signal": "EMA_DENIAL_AS_CONTRACTUAL", "title": "Self-funded plan TPAs: CO-252 denials posted as contractual in 2026", "hint": None, **TPA}
    assert detect.own_name(many) is None and many["title"].startswith("Self-funded plan TPAs:")
    own = {"signal": "DENIED_OTHER", "title": "99213 refused (CO-A1, Humana)", "hint": None, "payer_group": "Humana", "payer_name": "HUMANA TEST"}
    detect.own_name(own)
    assert own["title"] == "99213 refused (CO-A1, Humana)"


def test_the_first_payer_of_a_second_payers_item_is_named_the_same_way():
    f = {"evidence": {"first_payer": "Self-funded plan TPAs"}, **TPA}
    assert states.first_words(f) == "TESTCARE BENEFIT ADMINISTRATORS"
    assert states.first_words(dict(f, evidence={"first_payer": "Humana"})) == "Humana"
    assert states.first_words(dict(f, evidence={"first_payer": "Medicare (other)"})) == "Medicare", "another payer than the item's own, its name not kept"
    assert states.first_words({"evidence": {}}, "the first payer") == "the first payer"


def test_a_count_or_a_price_of_a_whole_group_is_never_told_as_one_companys():
    """The chance of an item and its price come from every company of the group: "The second payer's own record: Medicare Supplement
    carriers paid ..." stood on 40 pages (29 Dec 2026)."""
    v = {"paid_n": 3, "n": 14, "rate": 0.21}
    assert selfcheck._level_words("gc", v, TPA["payer_group"], "99213", "97", "") == \
        "payer group x code: payers of its kind later paid 3 of 14 of their denials of 99213 (21% of their dollars)"
    assert "Humana later paid 3 of 14 of its denials of 99213" in selfcheck._level_words("gc", v, "Humana", "99213", "97", "")
    assert selfcheck._own_words(GAP["payer_group"], [("99213", 2)]) == f"payers of its kind have 2 denials of 99213 on file, fewer than {selfcheck.RATE_MIN_CASES}"
    assert selfcheck._own_words("Humana", [], "97", 1) == f"Humana has 1 denial for reason 97 on file, fewer than {selfcheck.RATE_MIN_CASES}"

    def odds(level: str, group: str, name: str | None, **more) -> str:
        ev = {"second_odds": {"level": level, "n": 9, "paid_n": 5, "rate": 0.5, **more}, "second_payer": group, "second_name": name}
        return selfcheck._second_odds({"evidence": ev})[1]
    kind, name = GAP["payer_group"], GAP["payer_name"]
    assert odds("payer", kind, name).startswith("The record of second payers of its kind: they paid on 5 of the 9 bills like this one they answered")
    assert odds("payer", "Humana", None).startswith("The second payer's own record: Humana paid on 5 of the 9 bills")
    assert f"{name} left the share to the patient on the last bill like this one" in odds("patient", kind, name, last="nothing")
    assert "those of its kind have 2 on file" in odds("all", kind, name, own_n=2) and "Humana has none of its own on file" in odds("all", "Humana", None)
    price = story._whose_price(TPA, "Self-funded plan TPAs's own 2026 median for 99213 (physician): the middle of its 14 lines that year")
    assert price == "For payers of its kind, the 2026 median for 99213 (physician): the middle of their 14 lines that year"
    assert story._whose_price({"payer_group": "Humana"}, "Humana's own 2026 amount") == "Humana's own 2026 amount" and story._whose_price(TPA, None) is None


def test_finished_items_and_postings_name_the_company_too():
    """What a biller reads on the Done list and on a posting to fix: who processed, paid or took back."""
    gap, tpa = GAP["payer_name"], TPA["payer_name"]
    row = {"payer": tpa, "cfi": "12", "code": "99213", "date": "2026-04-06", "charge": 15000, "allowed": 9000, "paid": 0, "status": "1", "svc": "2026-03-02",
           "adj": [("CO", "45", 6000), ("PR", "1", 9000)], "line_key": "L1"}
    assert settled._share_row(row)["text"].startswith(f"{tpa} processed 99213 on ")
    fx = {"item": dict(GAP, signal="DENIED_OTHER", category="denial", payment_date="2026-04-10", carc="A1", carc_group="OA", evidence="{}"),
          "r835": {"rows": [row]}}
    said = settled._two_answers(fx, row, "all $90.00")
    assert said.startswith(f"{tpa} allowed the service and put all $90.00 on the patient") and f"{gap} then denied it" in said, said
    # two carriers of one group took money back: each one's part, never one sum under the group's label
    tb = {"cents": 5000, "rows": [{"cents": 3000, "date": "2026-05-01", "payer": gap, "check_tail": "1234"},
                                  {"cents": 2000, "date": "2026-05-02", "payer": "TEST MEDIGAP LIFE", "check_tail": "5678"}]}
    assert states._takeback_words(tb) == f"takebacks of $50.00 ({gap} $30.00, TEST MEDIGAP LIFE $20.00)" and states._takeback_many(tb)
    one = {"cents": 3000, "rows": tb["rows"][:1]}
    assert states._takeback_words(one).startswith(f"{gap}'s takeback of $30.00 (835 of ") and not states._takeback_many(one)
    assert states.name_words(None, "The payer") == "The payer"


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_a_plan_that_answered_the_appeal_is_named_and_so_is_its_window(tmp_path, kind):
    """"Self-funded plan TPAs's window to dispute that answer closed on ..." stood on 16 let-go items (29 Dec 2026)."""
    w, name, payer = World(tmp_path, kind), TPA["payer_name"], ({"payer": TPA["payer_name"], "payer_id": "TBA01"}, "12")
    _refused(w, payer, SAME, mods="25")
    w.run(today=after(20))
    _marked(w, the_visit(w)["finding_id"], "appealed")
    _again(w, payer, SAME, 50)
    w.run(run_id="r2", today=after(60))
    f = the_visit(w)
    page = story.explain(w.store.conn, f["finding_id"], today=after(60))
    page = page.get("explain") or page
    assert f["state_rule"] == "work_answered" and page["next_step"]["action"].startswith(f"{name} answered the appeal or claim marked Sent on "), page["next_step"]
    assert not [x for x in LABELS if x in everything(page) + f["title"] + str(f["hint"])], everything(page)
    st = states.state_of(w.store.conn, f, today=after(60))
    assert st["answer_window"]["what"] == f"the window to dispute {name}' answer", st["answer_window"]
    assert states.answer_window_words(name, st["answer_window"]) == (f"{name}' answer can be disputed until", f"{name}' window to dispute that answer")
    w.store.close()


@pytest.mark.parametrize("group", sorted({g for _p, g, _k in codes.PAYER_RULES}))
def test_a_groups_own_name_is_read_back_as_that_group(group):
    """The rules read payers' names, and a group's name handed to them came out as another group for four of them: one Medicare contractor as
    "Medicare (other)", and the Medicare supplements as Medicare itself."""
    kind = next(k for _p, g, k in codes.PAYER_RULES if g == group)
    assert codes.normalize_payer(group) == (group, kind)
