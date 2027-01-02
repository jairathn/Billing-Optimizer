"""A time limit nobody confirmed closes nothing by itself (remitwatch.usual_limit, 1 Jan 2027).

Where no source confirms a payer's limit, RemitWatch goes by the one usual for that kind of payer. Until rules 2.29 an item was given up on
that guess like on any other day: run again for days long past, the site had closed second payers' shares two weeks before those payers
paid them. Past a guessed limit the item now stays in Work now, says what is known, and names no day it must go by; a year after the day the
guess counts from it is closed. A confirmed limit still closes its item on its day, and an item inside its limit keeps every word it had.

Every claim, name, payer's plan, amount and date is invented. Both store kinds: the server's file and the compact in-memory image."""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import codes, usual_limit  # noqa: E402
from tests.test_837_sends import clm837, send  # noqa: E402
from tests.test_features import svc  # noqa: E402
from tests.test_payer_windows import _book, _run  # noqa: E402
from tests.test_payer_windows_review import ema_env  # noqa: E402,F401
from tests.test_scoreboard_year import store  # noqa: E402,F401  (the file store and the compact image)
from tests.test_states import ledger  # noqa: E402,F401
from tests.test_story import _env  # noqa: E402,F401

KINDS = [pytest.param(False, id="store_file"), pytest.param(True, id="compact_image")]
VISIT, PAID = "2025-12-15", "2026-01-20"            # Cigna's usual 90 days from the visit end on March 15, 2026


def share(tmp_path, compact: bool, today: str, *, second: str = "CIGNA TEST PLAN", sent_on: str | None = None, forwarded: bool = False, paid_on: str | None = None):
    """Blue Cross paid a visit and left $30 of coinsurance; EMA names `second` as the second payer. `sent_on`: the day the practice sent
    that payer its claim; `forwarded`: Blue Cross sent the claim on itself; `paid_on`: the day Blue Cross paid, PAID unless told. Returns (the
    share's item or None, the run's counts, its page)."""
    from remitwatch import ema_ledger as el, ema_reports as er, story
    from remitwatch.detect import Detector
    from remitwatch.store import Store
    from tests import ema_fixtures as F, test_ema_wiring as W
    st = Store(":memory:", compact=True) if compact else Store(str(tmp_path / "store.sqlite"))
    er.ensure_schema(st.conn)
    st.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (W.SALT_HEX,))
    st.conn.commit()
    lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))
    try:
        paid_on = paid_on or PAID
        v, posted = dt.date.fromisoformat(VISIT), dt.date.fromisoformat(paid_on) + dt.timedelta(days=2)
        W.remit(st, trace="777000941", paid_on=paid_on, status="19" if forwarded else "1",
                claims=[{"pcn": F.claim_id(41), "last": "SAMPLE", "first": "FOXTROT", "crossover": second if forwarded else None,
                         "lines": [(VISIT, "99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000})]}])
        if sent_on:
            send(st, tmp_path, [clm837(F.claim_id(41), [("99213", 150.0, VISIT.replace("-", ""))], payer=(second, "84146")).replace("SBR*P*", "SBR*S*", 1)],
                 sent_on.replace("-", ""))
        rows = [W.charge(F.link_no(41), patient=2, svc=v, posted=v, secondary=second),
                W.pay(F.link_no(41), "777000941", 90, patient=2, svc=v, posted=posted, secondary=second),
                W.adj(F.link_no(41), "CO-45", 30, patient=2, svc=v, posted=posted, contractual=True, secondary=second)]
        ar = [F.ar_row(claim=F.claim_id(41), link=F.link_no(41), status="Payment Pending", current=30, aging=posted, svc=v, patient=2, secondary=second)]
        W.denial_world(st, lg, tmp_path, rows, ar_rows=ar)
        det = Detector(st, run_id="usual", today=today)
        det.run()
        assert det.ema_errors == [], det.ema_errors
        got = [dict(r) for r in st.query("SELECT * FROM findings WHERE signal='SECONDARY_NOT_BILLED'")]
        counts = json.loads(st.query("SELECT value FROM meta WHERE key='ema:wiring'")[0]["value"]).get("counts") or {}
        assert len(got) <= 1, got
        return (got[0] if got else None), counts, (story.explain(st.conn, got[0]["finding_id"], today=today) if got else None)
    finally:
        lg.close()
        st.close()


# ------------------------------------------------------------------------------------------------------ the helper
def test_a_guessed_limit_leaves_a_year_and_a_confirmed_one_nothing():
    cigna, medicare = codes.filing_rule("Cigna", "commercial"), codes.filing_rule("Medicare KY (CGS J15)", "medicare")
    assert not cigna["verified"] and codes.unconfirmed_until("2025-12-15", cigna) == "2026-12-15"
    assert codes.unconfirmed_until("2024-02-29", cigna) == "2025-02-28"                     # (a leap day's year ends on February 28)
    assert medicare["verified"] and codes.unconfirmed_until("2025-12-15", medicare) is None
    for bad in (None, "", "not a day"):
        assert codes.unconfirmed_until(bad, cigna) is None
    stay = usual_limit.stays(cigna, "Cigna", "commercial", "CIGNA TEST PLAN", "2025-12-15", "2026-03-15")
    assert stay == {"until": "2026-12-15", "why": usual_limit.GUESSED, "guess": True}
    assert usual_limit.stays(medicare, "Medicare KY (CGS J15)", "medicare", None, "2025-12-15", "2026-12-15") is None
    # a payer that had the claim in time and never answered: as long as any claim nobody answered, a confirmed limit or not
    for rule, grp, kind in ((cigna, "Cigna", "commercial"), (medicare, "Medicare KY (CGS J15)", "medicare")):
        had = usual_limit.stays(rule, grp, kind, None, "2025-12-15", codes.window_end("2025-12-15", rule), had_on="2026-02-01")
        assert had["why"] == usual_limit.HAD_IT and had["until"] > "2026-12-15", had
    # one sent only after a confirmed limit had passed was no claim in time
    assert usual_limit.stays(medicare, "Medicare KY (CGS J15)", "medicare", None, "2025-12-15", "2026-12-15", had_on="2027-01-05") is None


# ---------------------------------------------------------------------------------------------- a second payer's share
@pytest.mark.parametrize("compact", KINDS)
def test_a_share_never_sent_stays_listed_past_a_guessed_limit(tmp_path, ema_env, compact):           # noqa: F811
    """On May 30, 2026 Cigna's usual 90 days from the visit are over for two and a half months: the share was dropped. Nobody has confirmed
    that limit, so it is still work, and no list names a day for it."""
    f, counts, page = share(tmp_path, compact, "2026-05-30")
    assert f and not counts.get("snb_past_limit"), counts
    assert (f["work_state"], f["state_rule"]) == ("work_now", usual_limit.RULE), (f["state_rule"], f["state_basis"])
    assert f["appeal_deadline"] == "2026-03-15" and "not confirmed" in f["deadline_basis"]           # the day shown before is still the guess
    assert (f["late_until"], f["late_kind"], f["closes_on"]) == (None, "first_filing", "2027-01-20")
    assert "The usual limit ended on Mar 15, 2026" in f["state_basis"] and "Nobody has confirmed Cigna's own" in f["state_basis"]
    assert "Jan 20" not in f["state_basis"]


@pytest.mark.parametrize("compact", KINDS)
def test_a_year_after_it_was_left_the_share_is_closed_and_then_counted(tmp_path, ema_env, compact):    # noqa: F811
    f, _c, page = share(tmp_path, compact, "2027-01-21")
    assert (f["work_state"], f["state_rule"]) == ("expired", "expired") and "the longest limit in common use" in f["state_basis"], f["state_basis"]
    for p in tmp_path.iterdir():
        p.unlink()
    f, counts, page = share(tmp_path, compact, "2027-02-25")
    assert f is None and counts.get("snb_past_limit") == 1 and counts.get("snb_past_limit_cents") == 3000, counts


@pytest.mark.parametrize("second", ["CIGNA TEST PLAN", "AARP SUPPLEMENTAL HEALTH"])
@pytest.mark.parametrize("compact", KINDS)
def test_a_share_left_long_after_the_visit_has_its_year_from_that_day(tmp_path, ema_env, compact, second):           # noqa: F811
    """The first payer paid nine months after the visit (an appeal it granted, say). Nobody could bill the second payer before that, and over three years
    the second payers of this practice paid 24 of the 31 shares left more than a year after the visit, and called one too late (1 Jan 2027)."""
    f, counts, said = share(tmp_path, compact, "2027-02-10", second=second, paid_on="2026-09-15")
    assert f and (f["work_state"], f["state_rule"], f["shortfall_cents"]) == ("work_now", usual_limit.RULE, 3000), (f and (f["work_state"], f["state_rule"]), counts)
    assert json.loads(f["evidence"])["stays"]["until"] == "2027-09-15" and "Sep 15, 2027" not in json.dumps(said, default=str), f["evidence"]


@pytest.mark.parametrize("compact", KINDS)
def test_a_year_after_that_day_it_is_closed(tmp_path, ema_env, compact):           # noqa: F811
    f, counts, _said = share(tmp_path, compact, "2027-09-20", paid_on="2026-09-15")
    assert f and (f["work_state"], f["state_rule"]) == ("expired", "expired"), (f and (f["work_state"], f["state_rule"]), counts)


@pytest.mark.parametrize("compact", KINDS)
def test_a_confirmed_limit_counts_from_the_visit_however_late_the_share_was_left(tmp_path, ema_env, compact):           # noqa: F811
    """CHAMPVA's own rule counts a year from the visit, for a claim it gets second too."""
    f, counts, _said = share(tmp_path, compact, "2027-02-10", second="CHAMPVA", paid_on="2026-09-15")
    assert f is None and counts.get("snb_past_limit") == 1, (f and (f["work_state"], f["state_rule"]), counts)


@pytest.mark.parametrize("compact", KINDS)
def test_inside_its_limit_the_share_reads_as_before(tmp_path, ema_env, compact):                     # noqa: F811
    f, _c, page = share(tmp_path, compact, "2026-03-10")
    assert f["work_state"] == "work_now" and f["state_rule"] == "open", (f["state_rule"], f["state_basis"])
    assert (f["appeal_deadline"], f["closes_on"], f["late_until"], f["late_kind"]) == ("2026-03-15", "2026-03-15", None, None)


@pytest.mark.parametrize("compact", KINDS)
def test_a_confirmed_limit_closes_the_share_on_its_day(tmp_path, ema_env, compact):                  # noqa: F811
    """CHAMPVA takes a claim for a year from the service (38 CFR 17.277): confirmed, so nothing is listed after it."""
    f, counts, page = share(tmp_path, compact, "2027-01-20", second="CHAMPVA TEST OFFICE")
    assert f is None and counts.get("snb_past_limit") == 1, (f and f["state_basis"], counts)


@pytest.mark.parametrize("how", ["forwarded", "sent"])
@pytest.mark.parametrize("compact", KINDS)
def test_a_payer_that_had_the_claim_in_time_is_still_asked_for_its_answer(tmp_path, ema_env, compact, how):    # noqa: F811
    """Blue Cross sent the claim on itself, or the practice sent its own in February, and CHAMPVA never answered: after its year for a first
    claim the share is not lost, for it had the claim. It stays as long as any claim no payer answered."""
    f, counts, page = share(tmp_path, compact, "2027-01-20", second="CHAMPVA TEST OFFICE", **({"forwarded": True} if how == "forwarded" else {"sent_on": "2026-02-02"}))
    assert f and not counts.get("snb_past_limit"), counts
    assert f["work_state"] == "work_now", (f["state_rule"], f["state_basis"])
    assert f["closes_on"] == codes.unanswered_until(VISIT, codes.appeal_rule(f["payer_group"] and "CHAMPVA", "other")), f["closes_on"]


# ------------------------------------------------------------------------------------------------------ a refusal
NECESSITY = svc("11102", "150.00", "0.00", None, "CAS*CO*50*150.00~", dos="20260520")


@pytest.mark.parametrize("compact", KINDS)
def test_a_refusal_stays_listed_past_a_guessed_window_to_dispute(tmp_path, compact):
    """A refusal of June 1, 2026. Cigna's 180 days to dispute it are a guess: on January 15, 2027 it is still work, until a year after the
    answer. Anthem's Medicare plans say 120 days themselves: that one is over."""
    def item(payer: str, pid: str, cfi: str, today: str) -> dict:
        got = _run(tmp_path, compact, _book(cfi, "PPO", "20260520", [NECESSITY]), "20260601", payer, pid, today=today)
        got.pop("_store").close()
        for p in tmp_path.iterdir():
            p.unlink()
        return got["DENIED_MEDICAL_NECESSITY"]
    rule = codes.appeal_rule("Cigna", "commercial")
    assert not rule["verified"] and codes.window_end("2026-06-01", rule) < "2027-01-15"
    f = item("CIGNA TEST PLAN", "62308", "12", "2027-01-15")
    assert (f["work_state"], f["state_rule"]) == ("work_now", usual_limit.RULE), (f["state_rule"], f["state_basis"])
    assert (f["late_until"], f["late_kind"], f["closes_on"]) == (None, "appeal", "2027-06-01")
    f = item("CIGNA TEST PLAN", "62308", "12", "2027-06-02")
    assert f["work_state"] == "expired", f["state_basis"]
    f = item("ANTHEM", "ANTHM", "16", "2027-01-15")
    assert f["payer_group"] == "Anthem / BCBS Medicare Advantage" and f["work_state"] == "expired", (f["state_rule"], f["state_basis"])


@pytest.mark.parametrize("how", ["paid", "let go"])
@pytest.mark.parametrize("compact", KINDS)
def test_a_finished_item_keeps_the_last_day_its_own_window_gave(tmp_path, compact, how):
    """The year a guessed limit leaves is for what still has to go out. A refusal Cigna has paid since, or one a person let go, keeps the day
    it had, and no later window stands beside it."""
    from remitwatch import actions
    from remitwatch.detect import Detector
    from tests.test_features import claim, remit
    got = _run(tmp_path, compact, _book("12", "PPO", "20260520", [NECESSITY]), "20260601", "CIGNA TEST PLAN", "62308", today="2026-07-15")
    st, f = got["_store"], got["DENIED_MEDICAL_NECESSITY"]
    assert (f["work_state"], f["closes_on"]) == ("work_now", "2026-11-28"), (f["work_state"], f["closes_on"])
    if how == "paid":
        p = tmp_path / "again.RMT"
        line = svc("11102", "150.00", "90.00", "90.00", "CAS*CO*45*60.00~", dos="20260520")
        p.write_bytes(remit(claim(300, line, cfi="12", plan="PPO", dos="20260520"), "90.00", payer="CIGNA TEST PLAN", payer_id="62308", seg_count=99,
                            isa_ctrl="000000777", pay_date="20260801"))
        st.ingest_835_paths([str(p)])
    else:
        assert actions.apply_status(st.conn, f["finding_id"], "dismissed", "Not worth an appeal", None, "Biller One", at="2026-07-16T15:00:00+00:00")
        st.conn.commit()
    Detector(st, run_id="later", today="2027-01-15").run()
    (r,) = [dict(x) for x in st.query("SELECT * FROM findings WHERE finding_id = ?", (f["finding_id"],))]
    assert r["work_state"] == ("done" if how == "paid" else "accepted"), (r["work_state"], r["state_basis"])
    assert (r["closes_on"], r["late_kind"], r["late_until"]) == ("2026-11-28", None, None), (r["closes_on"], r["late_kind"], r["late_until"])
    st.close()


# what a payer can say when it refuses a line: [code, its reason, its remarks]
REASONS = [("11102", "CO-50", ""), ("99213", "CO-16", "N822"), ("17000", "CO-16", "M76"), ("99213", "CO-97", ""), ("11102", "CO-97", "M144"),
           ("17000", "CO-96", "N115,N386"), ("17000", "CO-96", ""), ("17000", "CO-197", ""), ("99214", "CO-243", ""), ("99214", "CO-29", ""),
           ("11102", "CO-18", ""), ("17000", "CO-252", "M127"), ("17003", "CO-151", ""), ("17000", "CO-11", ""), ("11102", "CO-4", ""),
           ("99214", "CO-B7", ""), ("99214", "CO-109", ""), ("99214", "CO-22", ""), ("11104", "CO-234", ""), ("11104", "CO-236", ""),
           ("17000", "CO-167", ""), ("11102", "CO-B13", ""), ("99214", "CO-49", ""), ("17000", "CO-55", ""), ("17000", "CO-45", ""),
           ("11102", "CO-59", ""), ("99213", "CO-24", ""), ("99213", "CO-31", ""), ("99213", "CO-242", ""), ("99213", "CO-288", ""),
           ("J3301", "CO-16", "M119"), ("88305", "CO-16", "MA130"), ("99213", "CO-B16", ""), ("99213", "CO-185", ""), ("99213", "CO-A1", "N370")]


def refusals(tmp_path, compact: bool, today: str, payer: str = "CIGNA TEST PLAN", pid: str = "62308", cfi: str = "12") -> tuple[list[dict], dict[str, dict]]:
    """Every refusal of REASONS, each on its own claim of May 20, 2026, answered June 1 by `payer`, as an analysis of `today` lists them:
    (the items, {finding_id: its page})."""
    from remitwatch import story
    lines = [svc(c, "150.00", "0.00", None, f"CAS*{r.replace('-', '*')}*150.00~", dos="20260520") + "".join(f"LQ*HE*{x}~" for x in rem.split(",") if x)
             for c, r, rem in REASONS]
    got = _run(tmp_path, compact, _book(cfi, "PPO", "20260520", lines), "20260601", payer, pid, today=today)
    st = got.pop("_store")
    try:
        rows = [dict(r) for r in st.query("SELECT * FROM findings WHERE COALESCE(stale, 0) = 0 AND category IN ('denial', 'bundling')")]
        return rows, {r["finding_id"]: story.explain(st.conn, r["finding_id"], today=today) for r in rows}
    finally:
        st.close()


def said(x) -> str:
    """Every word of a page, whatever holds it."""
    return " ".join(said(v) for v in (x.values() if isinstance(x, dict) else x)) if isinstance(x, (dict, list, tuple)) else str(x if x is not None else "")


# payers whose windows nobody confirmed: a commercial plan, a plan an employer pays for, a federal employees' plan, a Medicare supplement, and
# a Medicaid plan (whose own limit for a corrected claim is on file, so its claims to correct are open until that day, one for a visit it took
# as a routine exam among them: its diagnoses go in another order)
GUESSED = [("CIGNA TEST PLAN", "62308", "12"), ("MERITAIN HEALTH", "41124", "12"), ("GEHA", "44054", "12"), ("AARP SUPPLEMENTAL HEALTH", "36273", "12"),
           ("HUMANA HEALTHY HORIZONS", "61101", "MC")]


@pytest.mark.parametrize("payer", GUESSED, ids=[p[0].split()[0].lower() for p in GUESSED])
@pytest.mark.parametrize("compact", KINDS)
def test_every_kind_of_refusal_reads_as_open_past_a_guessed_limit(tmp_path, compact, payer):
    """On January 15, 2027 the usual days to dispute an answer of June 1 are over, and nobody has confirmed them for this payer. Whatever the
    reason, the page gives the step to take now: it names no day for it (the year its item stays open is ours, not the payer's), and never says
    that the window has closed."""
    from remitwatch import api, api_chat
    rows, pages = refusals(tmp_path, compact, "2027-01-15", *payer)
    assert len(rows) >= len(REASONS) - 3, sorted((r["procedure_code"], r["carc"]) for r in rows)
    late = [r for r in rows if r["late_kind"] and not r["late_until"]]
    assert len(late) >= (12 if payer[2] == "MC" else 25), [(r["procedure_code"], r["carc"], r["work_state"], r["state_rule"]) for r in rows if r not in late]
    for r in late:
        who, page = (r["procedure_code"], r["carc"], r["rarc"]), pages[r["finding_id"]]
        assert r["work_state"] == "work_now" and r["closes_on"] == "2027-06-01", (who, r["work_state"], r["state_rule"], r["closes_on"])
        step = page["next_step"]
        assert step["deadline"] is None, (who, step["deadline"], step["action"])
        words = said({k: page.get(k) for k in ("verdict", "next_step", "what_happened", "summary")})
        assert "Jun 1, 2027" not in words, (who, words)
        for wrong in ("has closed", "have closed", "every window", "window closed", "nothing more can go", "had to go by"):
            assert wrong not in words, (who, wrong, words)
        assert "usual limit" in words, (who, words)
        assert api.file_by_day(r, "2027-01-15") == max(r["appeal_deadline"], r["legal_deadline"] or "") < "2027-01-15", who
        assert "past the usual limit" in str(api_chat.due_words(r)), (who, api_chat.due_words(r))


# ----------------------------------------------------------------------------------------- a claim rejected before the payer
def the_work(action: str) -> str:
    """A step's own work: its words without the day to do it by, and without the way a corrected claim goes (past the usual limit for one the
    payer is asked first whether it still takes it)."""
    for pattern, put in ((r" (?:by|before|until) [A-Z][a-z]{2} \d{1,2}, 20\d\d(?: ends)?", " now"), (r", or dispute the denial with it now if .*? no longer takes one", ""),
                         (r"; resubmit as a corrected claim, frequency 7, with the original claim number PC\d+", "; then send a corrected claim"),
                         (r" \(CO-\d+ with ", " (")):
        action = re.sub(pattern, put, action)
    return action


@pytest.mark.parametrize("payer", GUESSED, ids=[p[0].split()[0].lower() for p in GUESSED])
@pytest.mark.parametrize("compact", KINDS)
def test_past_a_guessed_limit_the_step_is_the_one_the_refusal_had_inside_it(tmp_path, compact, payer):
    """1 Jan 2027: a plan that had got the wrong paper (CO-250) was to be sent "the records the remark asks for" with a corrected claim, and a
    plan that missed the main code was to be told the service was needed: past a guessed limit older, general words took the place of
    the step the same answer gives inside it. Nothing about the answer has changed, so its step has not either."""
    for when in ("inside", "past"):
        (tmp_path / when).mkdir()
    rows, pages = refusals(tmp_path / "inside", compact, "2026-06-20", *payer)
    step = {(r["procedure_code"], r["carc"], r["rarc"]): the_work(pages[r["finding_id"]]["next_step"]["action"]) for r in rows}
    rows, pages = refusals(tmp_path / "past", compact, "2027-01-15", *payer)
    late = [r for r in rows if r["late_kind"] and not r["late_until"]]
    assert len(late) >= (12 if payer[2] == "MC" else 25), len(late)
    for r in late:
        who, page = (r["procedure_code"], r["carc"], r["rarc"]), pages[r["finding_id"]]["next_step"]
        if "Do not send a corrected claim" in " ".join([page["action"], *page["steps"]]) and "Do not send a corrected claim" not in step[who]:
            continue            # (the plan's own limit for a corrected claim is confirmed and over: what goes is another request)
        assert the_work(page["action"]) == step[who], (who, page["action"], step[who])


def rejected(tmp_path, compact: bool, today: str) -> tuple[dict, dict, str | None]:
    """A claim of March 5, 2026 to Blue Cross that EMA calls Rejected: it never reached the payer, whose usual 90 days for a first claim end on
    June 3. (The item, its page, the short step every list and Ask give.)"""
    from remitwatch import ema_ledger as el, ema_reports as er, story
    from remitwatch.detect import Detector
    from remitwatch.store import Store
    from tests import ema_fixtures as F, test_ema_wiring as W
    st = Store(":memory:", compact=True) if compact else Store(str(tmp_path / "store.sqlite"))
    er.ensure_schema(st.conn)
    st.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (W.SALT_HEX,))
    st.conn.commit()
    lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))
    try:
        W.remit(st, trace="777000955", paid_on="2026-04-20",
                claims=[{"pcn": F.claim_id(61), "last": "SAMPLE", "first": "GOLF", "lines": [("2026-04-01", "99213", 150, 120, [("CO", "45", 30)], {})]}])
        v = dt.date(2026, 3, 5)
        W.denial_world(st, lg, tmp_path, [W.charge(F.link_no(62), cpt="11102", amount=86.66, patient=1, svc=v, posted=v, status="Rejected")], ar_rows=[])
        send(st, tmp_path, [clm837(F.claim_id(62), [("11102", 86.66, "20260305")], who=F.x12_name(1))], "20260309")
        det = Detector(st, run_id="rejected", today=today)
        det.run()
        assert det.ema_errors == [], det.ema_errors
        (f,) = [dict(r) for r in st.query("SELECT * FROM findings WHERE signal = 'REJECTED_PRE_PAYER' AND COALESCE(stale, 0) = 0")]
        return f, story.explain(st.conn, f["finding_id"], today=today), story.short_step(f, today)
    finally:
        lg.close()
        st.close()


@pytest.mark.parametrize("compact", KINDS)
def test_a_rejected_claim_past_a_guessed_filing_limit_says_now_on_every_list(tmp_path, ema_env, compact):           # noqa: F811
    """Inside Blue Cross's usual 90 days the step names their last day. Past them the claim can still go, and nobody knows until when: the page
    and the short step of the lists say now, and neither names the year's end as a day to send it by."""
    f, page, short = rejected(tmp_path, compact, "2026-05-10")
    assert f["work_state"] == "work_now" and f["closes_on"] == f["appeal_deadline"] == "2026-06-03", (f["state_rule"], f["closes_on"])
    assert "Jun 3, 2026" in short, short
    for p in tmp_path.iterdir():
        p.unlink()
    f, page, short = rejected(tmp_path, compact, "2026-08-10")
    assert (f["work_state"], f["state_rule"]) == ("work_now", usual_limit.RULE), (f["state_rule"], f["state_basis"])
    assert (f["late_kind"], f["late_until"], f["closes_on"]) == ("first_filing", None, "2027-03-05")
    assert page["next_step"]["deadline"] is None, page["next_step"]
    for what, words in (("page", said({k: page.get(k) for k in ("verdict", "next_step")})), ("short step", short)):
        assert "Mar 5, 2027" not in words and "has closed" not in words, (what, words)
    assert "now" in short, short


@pytest.mark.parametrize("compact", KINDS)
def test_the_weekly_email_names_no_day_for_it(tmp_path, compact, monkeypatch):
    """The email's table of what is due in the next 45 days: an item open only past a usual limit is work for now, and its year's end is not
    given as the day it is due. One inside the payer's own later window keeps that day."""
    from remitwatch import report, runtime
    from remitwatch.store import Store
    from tests.test_states import item
    monkeypatch.setattr(runtime, "practice_today", lambda offset=0: (dt.date(2026, 11, 30) + dt.timedelta(days=offset)).isoformat())
    from remitwatch.detect import ensure_schema
    st = Store(":memory:", compact=True) if compact else Store(str(tmp_path / "s.sqlite"))
    ensure_schema(st.conn)
    item(st, finding_id="U1", work_state="work_now", state_rule=usual_limit.RULE, appeal_deadline="2026-07-01", closes_on="2026-12-20",
         late_kind="appeal", shortfall_cents=9000, payer_group="Cigna")
    item(st, finding_id="L1", work_state="work_now", state_rule="open_late", appeal_deadline="2026-07-01", closes_on="2026-12-21",
         late_kind="corrected", late_until="2026-12-21", shortfall_cents=8000, payer_group="Aetna")
    due = report.build_report(st, detail=True).split("## Appeals due in the next 45 days", 1)[1].split("\n## ", 1)[0]
    (one,), (two,) = ([ln for ln in due.splitlines() if g in ln] for g in ("Cigna", "Aetna"))
    assert one.startswith("| now: past the usual limit |") and "Dec 20" not in one, one
    assert two.startswith("| ") and "Dec 21" in two, two
    st.close()


@pytest.mark.parametrize("compact", KINDS)
def test_a_refusal_dated_by_another_plans_day_is_disputed_by_the_day_of_the_payer_that_gave_it(tmp_path, compact, monkeypatch):
    """Cigna does not find the patient as its member (CO-31): the item goes by the day another plan would have to get the claim. Its page named
    that day for the dispute with Cigna too. Cigna's own is 180 days from its answer: while that is ahead the page names it, and after it the
    page names none."""
    monkeypatch.setattr(sys.modules[__name__], "REASONS", [("99213", "CO-31", "")])

    def steps(today: str) -> tuple[dict, str]:
        (r,), pages = refusals(tmp_path, compact, today)
        for p in tmp_path.iterdir():
            p.unlink()
        nx = pages[r["finding_id"]]["next_step"]
        return r, " ".join([nx["action"], *nx["steps"]])
    r, words = steps("2026-09-15")
    assert r["appeal_deadline"] == "2026-11-16" and "dispute the denial with it by Nov 28, 2026" in words, (r["appeal_deadline"], words)
    r, words = steps("2027-01-15")
    assert r["work_state"] == "work_now" and r["appeal_deadline"] == "2027-05-20", (r["work_state"], r["appeal_deadline"])
    assert "dispute the denial" not in words and "send a corrected claim if Cigna's agreement still allows one" in words, words


# ------------------------------------------------------------------------------------------ a claim nobody answered because it never went
@pytest.mark.parametrize("status", ["Rejected", "Batched for Printing", "Invalid"])
@pytest.mark.parametrize("kind", ["file", "compact"])
def test_a_claim_that_never_reached_its_payer_says_now_on_its_page_and_every_list(tmp_path, kind, monkeypatch, status):
    """EMA last called a claim of April 6 Rejected, Invalid or in its print batch, and no report since shows it. Blue Cross's usual 90 days end
    on July 5: until then the step names that day. In August the claim can still go, until a day nobody knows: the page and the short step said
    "it must reach the payer by Apr 6, 2027, its first-filing limit", the day on which RemitWatch itself gives it up."""
    from remitwatch import api, api_chat, story
    from tests import test_detect_unanswered_more as N
    s, lg = N._world(tmp_path, kind, monkeypatch)
    try:
        N._rejected_world(s, lg, tmp_path, n=312, svc=N.D(2026, 4, 6), status=status)
        for today, late in (("2026-06-10", False), ("2026-08-10", True)):
            N.run(s, lg, today)
            f = N.chases(s)[f"link:{N.F.link_no(312)}"]
            s.conn.row_factory = None
            nx, short = story.explain(s.conn, f["finding_id"], today=today)["next_step"], story.short_step(f, today)
            page = " ".join([nx["action"], *nx["steps"]])
            assert (f["signal"], f["work_state"], f["state_rule"]) == ("NO_ANSWER", "work_now", usual_limit.RULE if late else "open"), f["state_basis"]
            if not late:
                assert nx["deadline"] == "2026-07-05" and "by Jul 5, 2026, its first-filing limit" in page and "by Jul 5, 2026, its first-filing limit" in short
                continue
            assert nx["deadline"] is None and "Apr 6, 2027" not in page + short, (page, short)
            assert nx["steps"][0].startswith("The usual limit ended on Jul 5, 2026. Nobody has confirmed"), nx["steps"]
            assert short.endswith(" Send it now: the usual first-filing limit ended on Jul 5, 2026, and nobody has confirmed Anthem / BCBS's own."), short
            assert api.file_by_day(f, today) == "2026-07-05" and "now" in api_chat.due_words(f), api_chat.due_words(f)
    finally:
        lg.close()
        s.close()


# ------------------------------------------------------------------------------------------------------------ a claim already worked
@pytest.mark.parametrize("action,on,today,state,now", [
    ("Submitted Initial Appeal Portal", 183, 240, "work_now", "now"), ("Submitted Corrected Claim Portal", 183, 240, "work_now", "now"),
    ("Medical Records Sent Paper", 183, 240, "work_now", "now"), ("Claim In Process", 150, 207, "work_now", "now"), ("Claim In Process", 206, 207, "waiting", "at once")])
def test_a_claim_already_worked_is_followed_up_with_no_day_to_send_anything_by(store, ledger, tmp_path, action, on, today, state, now):     # noqa: F811
    """Bigco's usual 180 days to dispute its refusal ended on August 28, 2026. An appeal, a corrected claim, records or a call is on file since, and
    its answer is late or due. Nothing back: the refusal is disputed now, or at once on the day the wait ends. Neither the day that limit ended
    nor the year's end is a day to send it by."""
    from tests import test_a_wait_never_outlasts_the_appeal as A
    A._worked(store, ledger, tmp_path, action, on)
    x, page = A._state(store, today), A._page(store, today)
    assert (x["work_state"], x["last_window"]["date"], bool(x["late_window"]["unconfirmed"])) == (state, "2027-03-01", True), x["state_basis"]
    step = " ".join([page["next_step"]["action"], *page["next_step"]["steps"]])
    assert f"dispute the denial with the note {now}." in step, step
    assert "Mar 1, 2027" not in step and "by Aug 28, 2026" not in step and "has closed" not in step, step


def test_an_appeal_refused_again_is_worked_by_its_own_day_and_after_it_now(store, ledger, tmp_path):     # noqa: F811
    """Bigco refused the claim, the appeal went, and Bigco refused it again on April 10, 2026. Its usual 180 days to dispute that answer end on
    October 7: until then that is the day to act by, also once the first refusal's own 180 days are over. After it the page says now. A year
    after the answer the item is closed, and its words say what that day is: no window of Bigco's own."""
    from tests import test_a_wait_never_outlasts_the_appeal as A
    A._worked(store, ledger, tmp_path, A.ACTIONS["appeal"], 42)
    A.remit(store, trace=A.F.check_no(2), paid_on=A.dd(60), payer=A.PLAN["payer_name"], claims=[{
        "pcn": A.F.claim_id(1), "cfi": "12", "received": A.dd(8), "lines": [A.ln("88305", 120, 0, [("CO", "50", 120)], svc=A.DAY.isoformat(), lcn="1")]}])
    told = {}
    for today in (100, 239, 240, 241, 425, 426):
        x, page = A._state(store, today), A._page(store, today)
        nx = page["next_step"]
        told[today] = (x["work_state"], x["rule"], nx["deadline"], usual_limit_row(x))
        words = said({k: page.get(k) for k in ("verdict", "next_step")})
        if today in (241, 425):
            assert "Apr 10, 2027" not in words and nx["steps"][0].startswith("The usual limit ended on Oct 7, 2026. Nobody has confirmed"), words
    assert told == {
        100: ("work_now", "work_answered", "2026-10-07", ("2026-10-07", False)), 239: ("work_now", "work_answered", "2026-10-07", ("2026-10-07", False)),
        240: ("work_now", "work_answered", "2026-10-07", ("2026-10-07", False)), 241: ("work_now", "work_answered", None, ("2027-04-10", True)),
        425: ("work_now", "work_answered", None, ("2027-04-10", True)), 426: ("expired", "expired", None, ("2027-04-10", True))}
    assert "window to dispute that answer closed on Apr 10, 2027, after a year, the longest limit in common use" in x["state_basis"], x["state_basis"]
    assert x["closed_basis"] == usual_limit.BASIS, x["closed_basis"]


def usual_limit_row(x: dict) -> tuple[str | None, bool]:
    """What detection stores of a state: the last day, and whether its later window is only a guess (then the row says now)."""
    from remitwatch import states
    return states.saved_last_day(x), bool((x.get("late_window") or {}).get("unconfirmed"))


def test_a_longer_window_to_check_is_named_beside_a_guess(store):     # noqa: F811
    """Humana's Kentucky Medicaid plan paid a visit short on March 10, 2026. Its days to dispute that are the usual ones, which nobody confirmed; its
    own manual gives 24 months where the contracted rate was not paid. Past the usual days the item is work, and the first step is that window to
    check, not that nobody has confirmed a limit. A year after the payment it leaves the list, marked with the longer window while that is open."""
    from remitwatch import story
    from tests import test_longer_window as L
    short = dict(signal="UNDERPAID_VS_OWN_RATE", category="underpayment", carc=None, rarc=None, payer_name="HUMANA HEALTHY HORIZONS IN KENTUCKY",
                 payer_group="Humana Medicaid", payer_kind="medicaid", payment_date="2026-03-10", service_date="2026-02-20", procedure_code="99213",
                 appeal_deadline=codes.window_end("2026-03-10", codes.appeal_rule("Humana Medicaid", "medicaid")), actionable="appeal")
    state, longer, _decided = L.judged(store, today="2026-12-01", **short)
    assert (state, longer) == ("work_now", ("humana_ky_rate", "2028-03-10")), (state, longer)
    step = story.next_step(store.conn, "F1", today="2026-12-01")
    assert "24 months" in step["steps"][0] and "Nobody has confirmed" not in " ".join(step["steps"]), step["steps"]
    state, longer, _decided = L.judged(store, today="2027-03-11", **short)
    assert (state, longer) == ("expired", ("humana_ky_rate", "2028-03-10")), (state, longer)
