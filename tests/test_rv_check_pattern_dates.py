"""Release check of wip/rv-fix (F1): an item that stands for many claims dates each claim as a one-off item of that claim
is dated, and every view counts the claims alike.

A routine-rate review (SECOND_RATE), a repricing request (OLD_FEE_SCHEDULE) and a clinician's rate review
(PROVIDER_RATE_GAP) each stand for many claims, each claim with its own filing window (evidence 'claims' and 'deadlines').
Commit 4419dee dated each claim with Detector._claim_last_day: the later of our target date (window_end) and the payer's
own last day (legal_deadline). A one-off item (_emit) keeps the target as its due date (appeal_deadline) and the payer's
own day apart (legal_deadline). So a pattern showed a later due date than a one-off item of any of its claims, and
detect.save's T-N4 rule (a new rate item is never made past its window), which reads the due date, let in a new pattern
whose claims were all past their targets while one-offs of the same claims were not made at all.

What the code does now: one block of rules dates a one-off item and each claim of a pattern (Detector._dated). A claim
keeps its target as its due date and the payer's own last day apart, where that is later ('claims' rows end with it,
'deadlines' rows are [due, claims, cents, the payer's own last day]). The item is due on the last of its claims' due dates
and its legal_deadline is the last of their own last days, so T-N4 makes no new pattern whose claims are all past their
targets, as it makes no one-off of them. Every view that counts a pattern's claims (detect.pattern_windows) dates each one
as a one-off item is dated: our target until it passes, then the payer's own last day (states.last_day); the "valid" filter
alone keeps the target, for both kinds. A pattern past its shown date and inside the payer's own last day names that day
as the day to act by, as a one-off does (9e4ea8e).

On the same Federal Employee Program claims (180 days used as a safe date, two years the last day, "not confirmed"),
grouped as a routine-rate review and as one-off items (one_by_one), these tests show the two agree on: what is listed, the dates shown, what is at risk in the next 14 days, what the
skin substitute policy holds that can still be recovered, the day the items expire, the act-by words, the "Filing
windows" words, the "valid" filter, and the page's own drawer and What to do box (in node). Every name, number and
amount here is invented. Both store kinds (the server's file store and the compact image the serverless cycle holds in
memory)."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from datetime import date, datetime, timedelta

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from remitwatch import detect as det_mod  # noqa: E402
from remitwatch import actions, results, runtime, states, story  # noqa: E402
from tests.test_review_rates import claim  # noqa: E402
from tests.test_sizes_and_rates import World  # noqa: E402

FEP = "FEDERAL EMPLOYEE PROGRAM"
STATIC = os.path.join(ROOT, "remitwatch", "static")
DUE, LAST = "2025-06-08", "2026-12-10"        # 180 days and two years from the remittance of 10 December 2024
DUE2, LAST2 = "2025-07-09", "2027-01-10"      # the same from the remittance of 10 January 2025 (the second batch)
SHORT = 11760 - 10000                         # each FEP visit's dollars short of the payer's usual $117.60


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    for k in ("VERCEL", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_LEDGER", "REMITWATCH_TODAY", "REMITWATCH_STALE_DAYS"):
        monkeypatch.delenv(k, raising=False)


def _feed(w: World, second: bool = False, code: str = "99214") -> None:
    """Anthem's usual 99214 is $117.60 (25 commercial visits of November 2024). Five FEP visits of November 2024 were
    allowed $100.00 on a remittance of 10 December 2024: safe date 8 June 2025, last day 10 December 2026. `second`: five
    more on a remittance of 10 January 2025 (9 July 2025 and 10 January 2027). `code`: every claim bills this code instead,
    at the same amounts."""
    w.remit([claim(100 + i, code, "223.65", "117.60", dos="20241101") for i in range(25)], "20241201")
    w.remit([claim(200 + i, code, "223.65", "100.00", dos="20241102", plan=FEP) for i in range(5)], "20241210")
    if second:
        w.remit([claim(300 + i, code, "223.65", "100.00", dos="20241103", plan=FEP) for i in range(5)], "20250110")


def _clock(m, day: str) -> None:
    """The practice's day is `day` (runtime.practice_today: what every list and count compares a date with)."""
    at = datetime.fromisoformat(day + "T17:00:00+00:00")
    m.setattr(runtime, "_utc_now", lambda: at)


def one_by_one(m) -> None:
    """The same lines as one-off items: the review's least number of lines out of reach (as tests/test_review_rates.py's V2), and
    the rule that a payment at the plan's own price is no short payment switched off (remitwatch/plan_price.py, 24 Dec 2026).
    Every visit of the plan here was allowed $100.00, so that is its price: since then no line of it is a biller's item, and the
    owner's review of it stays. What these tests compare is how the two kinds are dated and counted, which needs both."""
    m.setattr(det_mod, "SECOND_RATE_MIN_LINES", 10 ** 6)
    m.setattr(det_mod.plan_price, "settle", lambda _det: None)


def _both(tmp_path, kind: str, monkeypatch, days: list[str], probe, second: bool = False, code: str = "99214",
          skin: bool = False) -> dict:
    """The same claims grouped as a routine-rate review ('pattern') and as one-off items ('one_off'), each analysed on
    every day of `days` in turn, as the daily runs do; probe(w, day) after each run. {(mode, day): what probe returned}.
    `skin`: the owner's switch for the skin substitute policy is on before the first run (tests/test_skin_subs.py)."""
    got = {}
    for mode in ("pattern", "one_off"):
        with monkeypatch.context() as m:
            if mode == "one_off":
                one_by_one(m)
            (tmp_path / mode).mkdir()
            w = World(tmp_path / mode, kind)
            if skin:
                assert actions.apply(w.store.conn, {"kind": "skin_policy", "on": True, "actor": states.SKIN_BY,
                                                    "at": "2026-11-28T15:00:00+00:00"})
                w.store.conn.commit()
            _feed(w, second, code)
            for day in days:
                _clock(m, day)
                w.run(today=day)
                got[(mode, day)] = probe(w, day)
            w.store.close()
    return got


def _fep(w: World, where: str = "1=1") -> list[dict]:
    """The items that stand for the FEP claims: the review, or each one-off item."""
    return w.rows(f"signal IN ('SECOND_RATE', 'UNDERPAID_VS_OWN_RATE') AND ({where})")


def _listed(w: World) -> list[dict]:
    return w.rows("category IN ('underpayment', 'contract') AND work_state IN ('work_now', 'waiting')")


def _claims_listed(rows: list[dict]) -> list[str]:
    """The FEP claim ids the listed items stand for (a pattern's own claims, a one-off's claim)."""
    out = []
    for r in rows:
        if r["signal"] == "SECOND_RATE":
            out += [c[0] for c in r["ev"].get("claims") or []]
        else:
            out.append(r["patient_control_number"])
    return sorted(out)


def test_a_visit_at_the_plans_own_price_is_the_owners_question_and_no_billers_item(tmp_path, kind, monkeypatch):
    """The rule one_by_one switches off, on the same claims: all five visits of the plan were allowed $100.00, so the owner's review
    lists them, and a run that makes no review lists none of them as a short payment (the read of every item, 24 Dec 2026)."""
    got = {}
    for lines in (5, 10 ** 6):
        with monkeypatch.context() as m:
            m.setattr(det_mod, "SECOND_RATE_MIN_LINES", lines)
            (tmp_path / str(lines)).mkdir()
            w = World(tmp_path / str(lines), kind)
            _feed(w)
            _clock(m, "2025-01-15")
            w.run(today="2025-01-15")
            got[lines] = [r["signal"] for r in _listed(w)]
            w.store.close()
    assert got == {5: ["SECOND_RATE"], 10 ** 6: []}, got


def test_a_new_pattern_and_one_offs_of_the_same_claims_are_listed_alike(tmp_path, kind, monkeypatch):
    """1 December 2026: every claim is past its 180-day safe date and nine days before its two-year last day. As one-offs,
    none of them is made (T-N4 reads the one-off's due date, the safe date). Grouped as a routine-rate review, the review
    is due on its claims' safe date too, so T-N4 does not make it either. Whether a new item between our target and the
    payer's own last day should be made at all is the owner's question; the rule is the same for both kinds."""
    got = _both(tmp_path, kind, monkeypatch, ["2026-12-01"],
                lambda w, d: (_claims_listed(_listed(w)), [(r["signal"], r["appeal_deadline"], r.get("state_rule")) for r in _listed(w)]))
    pattern, one_off = got[("pattern", "2026-12-01")], got[("one_off", "2026-12-01")]
    assert pattern[0] == one_off[0], (
        f"pattern lists {len(pattern[0])} claims {pattern[1]}, one-offs list {len(one_off[0])} {one_off[1]}")
    assert pattern[0] == [], "T-N4 makes no new rate item past our target date, for either kind (the owner's question)"


def test_a_pattern_shows_the_date_a_one_off_of_its_claims_shows(tmp_path, kind, monkeypatch):
    """15 January 2025, inside every claim's 180 days. A one-off item of each claim is due 8 June 2025 (the safe date), with
    10 December 2026 kept apart as the payer's own last day. The pattern of the same claims is due 8 June 2025 too, with
    10 December 2026 as its legal_deadline; each claim and the deadlines rows carry both dates."""
    def probe(w, _d):
        rows = _listed(w)
        out = {"dates": sorted({(r["appeal_deadline"], r.get("legal_deadline")) for r in rows})}
        for r in rows:
            if r["signal"] == "SECOND_RATE":
                out.update(claims=sorted({tuple(c[3:]) for c in r["ev"]["claims"]}), deadlines=r["ev"]["deadlines"], hint=r.get("hint"),
                           basis=r.get("deadline_basis"), lines_open=r["ev"]["lines_open"])
        return out
    got = _both(tmp_path, kind, monkeypatch, ["2025-01-15"], probe)
    pattern, one_off = got[("pattern", "2025-01-15")], got[("one_off", "2025-01-15")]
    assert one_off["dates"] == [(DUE, LAST)], one_off
    assert pattern["dates"] == one_off["dates"], (
        f"the pattern is due {pattern['dates']} (its claims dated {pattern.get('claims')}); a one-off of each claim is due "
        f"{one_off['dates']}")
    assert pattern["claims"] == [(DUE, LAST)], pattern
    assert pattern["deadlines"] == [[DUE, 5, 5 * SHORT, LAST]], pattern
    assert pattern["hint"] is None and pattern["basis"].startswith("all 5 claims. "), pattern
    assert pattern["lines_open"] == 5, pattern


def _at_risk_claims(w: World, day: str) -> tuple[int, int]:
    """The pattern's claims whose last day is in the next 14 days (results.AT_RISK_DAYS), as every deadline view counts
    them (detect.pattern_windows), while the review is in Work now."""
    soon = (date.fromisoformat(day) + timedelta(days=results.AT_RISK_DAYS)).isoformat()
    open_ids = {r["finding_id"] for r in _fep(w, "signal='SECOND_RATE' AND work_state='work_now'")}
    got = [(n, c) for fid, _g, _c, d, n, c in det_mod.pattern_windows(w.store.conn, ("open", "in_progress"))
           if fid in open_ids and d and day <= d <= soon]
    return sum(n for n, _c in got), sum(c for _n, c in got)


def test_the_claims_at_risk_in_the_next_14_days_are_the_same_whichever_way_they_are_grouped(tmp_path, kind, monkeypatch):
    """Made on 15 January 2025. On 30 May 2025 the safe date (8 June 2025) is nine days ahead: each one-off is at risk in the
    next 14 days (Results' figure), and so are the review's claims. On 1 December 2026, past the safe date, the payer's own
    last day (10 December 2026) is nine days ahead: at risk again, for both. On 15 January 2025 nothing is at risk."""
    def probe(w, day):
        if any(r["signal"] == "SECOND_RATE" for r in _fep(w)):
            return _at_risk_claims(w, day)
        risk = results.live_figures(w.store.conn, day)["at_risk"]
        return risk["n"], risk["cents"]
    days = ["2025-01-15", "2025-05-30", "2026-12-01"]
    got = _both(tmp_path, kind, monkeypatch, days, probe)
    assert [got[("one_off", d)] for d in days] == [(0, 0), (5, 5 * SHORT), (5, 5 * SHORT)], got
    assert [got[("pattern", d)] for d in days] == [got[("one_off", d)] for d in days], got


def test_the_skin_policy_counts_a_patterns_claims_still_recoverable_as_it_counts_one_offs_of_them(tmp_path, kind, monkeypatch):
    """The same FEP claims billed a skin substitute product (Q4186) at the same amounts, with the owner's skin substitute
    policy switched on: the policy holds the review and each one-off alike, and Results, Today and the weekly summary show
    the part of what it holds still inside a window (results.skin_policy_figure's recoverable dollars). On 1 December 2026,
    past every safe date and inside the payer's own last day, each one-off counts as recoverable, and so do the review's
    claims. On 11 December 2026 every window has closed, for both."""
    def probe(w, day):
        fig = results.skin_policy_figure(w.store.conn, day)
        return sorted({(r["signal"], r.get("state_rule")) for r in _fep(w)}), fig["cents"], fig["recoverable_cents"]
    days = ["2025-01-15", "2026-12-01", "2026-12-11"]
    got = _both(tmp_path, kind, monkeypatch, days, probe, code="Q4186", skin=True)
    assert {rule for k in got for _sig, rule in got[k][0]} == {states.SKIN_RULE}, got
    assert [got[("one_off", d)][1:] for d in days] == [(5 * SHORT, 5 * SHORT)] * 2 + [(5 * SHORT, 0)], got
    assert [got[("pattern", d)][1:] for d in days] == [got[("one_off", d)][1:] for d in days], got


def test_a_pattern_and_one_offs_of_its_claims_expire_on_the_same_day(tmp_path, kind, monkeypatch):
    """Made on 15 January 2025. On 10 December 2026, the payer's own last day, every item is still in Work now; on 11
    December 2026 every item has expired, and the review's claims count lost on the day the one-offs closed (Results'
    scoreboard dates each claim's loss by results._windowed_lines)."""
    def probe(w, _d):
        rows = _fep(w)
        return {"states": sorted({(r["signal"], r["work_state"]) for r in rows}),
                "closes": sorted({r.get("closes_on") for r in rows if r["signal"] != "SECOND_RATE"}),
                "lost_on": sorted({x[1] for r in rows if r["signal"] == "SECOND_RATE" for x in results._windowed_lines(r) or []})}
    days = ["2025-01-15", "2026-12-10", "2026-12-11"]
    got = _both(tmp_path, kind, monkeypatch, days, probe)
    assert got[("one_off", "2026-12-10")]["states"] == [("UNDERPAID_VS_OWN_RATE", "work_now")], got
    assert got[("pattern", "2026-12-10")]["states"] == [("SECOND_RATE", "work_now")], got
    assert got[("one_off", "2026-12-11")]["states"] == [("UNDERPAID_VS_OWN_RATE", "expired")], got
    assert got[("pattern", "2026-12-11")]["states"] == [("SECOND_RATE", "expired")], got
    assert got[("one_off", "2026-12-11")]["closes"] == [LAST], got
    assert got[("pattern", "2026-12-11")]["lost_on"] == got[("one_off", "2026-12-11")]["closes"], got


def test_past_its_shown_date_a_pattern_names_the_payers_own_last_day_to_act_by_as_a_one_off_does(tmp_path, kind, monkeypatch):
    """Made on 15 January 2025. On 1 December 2026 the date shown (8 June 2025) has passed and the payer's own last day has
    not: every one-off says to act by 10 December 2026, the payer's own last day, and that the earlier date has passed
    (9e4ea8e). The review of the same claims says the same."""
    words = "act by Dec 10, 2026, the payer's own last day (the earlier date, Jun 8, 2025, has passed)"
    got = _both(tmp_path, kind, monkeypatch, ["2025-01-15", "2026-12-01"],
                lambda w, d: sorted({(r["work_state"], words in (r.get("state_basis") or ""), r.get("state_basis")) for r in _fep(w)}))
    one_off, pattern = got[("one_off", "2026-12-01")], got[("pattern", "2026-12-01")]
    assert [x[:2] for x in one_off] == [("work_now", True)], one_off
    assert [x[:2] for x in pattern] == [("work_now", True)], pattern


def test_the_filing_windows_words_of_a_pattern_count_its_claims_as_one_offs_are_counted(tmp_path, kind, monkeypatch):
    """Ten FEP claims on two remittances (10 December 2024 and 10 January 2025), made on 15 January 2025. The review's
    'Filing windows close' words name the first and the last of the dates one-offs of its claims are due on (8 June and 9
    July 2025). On 20 June 2025, past the first safe date and inside the payer's own last day, every one-off is still in
    Work now and the review's next step counts all ten claims still inside their windows; on 20 December 2026, past the
    first batch's last day, five one-offs are left in Work now and the review counts five. Both times the words name the
    last day the last claim can be raised: the second batch's own last day (10 January 2027), as its one-offs close then."""
    def probe(w, day):
        rows = _fep(w)
        out = {"due": sorted({r["appeal_deadline"] for r in rows}), "work_now": sum(r["work_state"] == "work_now" for r in rows)}
        for r in rows:
            if r["signal"] == "SECOND_RATE":
                step = story.next_step(w.store.conn, r["finding_id"], today=day)
                out.update(hint=r.get("hint"), steps=[s for s in step["steps"] if "filing window" in s])
        return out
    days = ["2025-01-15", "2025-06-20", "2026-12-20"]
    got = _both(tmp_path, kind, monkeypatch, days, probe, second=True)
    assert got[("one_off", "2025-01-15")]["due"] == [DUE, DUE2], got
    assert got[("pattern", "2025-01-15")]["hint"] == f"Filing windows close {DUE} to {DUE2}", got[("pattern", "2025-01-15")]
    assert [got[("one_off", d)]["work_now"] for d in days[1:]] == [10, 5], got
    for d, n in (("2025-06-20", 10), ("2026-12-20", 5)):
        steps = got[("pattern", d)]["steps"]
        assert any(s.startswith(f"{n} of its 10 claims ") and f"the last closes on {story.day(LAST2)}" in s for s in steps), (d, steps)


def test_the_valid_filter_dates_a_patterns_claims_by_their_target_as_it_dates_one_offs(tmp_path, kind, monkeypatch):
    """The Worklist's "valid" filter (the window still open) goes by our target date for a one-off item (orchestrator
    decision 2), and so for a review's claims; the soon ranges go by the last day the money can be asked for, for both.
    Ten FEP claims on two remittances, made on 15 January 2025. On 20 June 2025 the "valid" list holds the second batch's
    five one-offs (due 9 July 2025) and not the first batch's (due 8 June 2025), and the review lists the same five
    claims and dollars. On 5 December 2026 no one-off is in the "valid" list and the review is not listed either; the
    week's list (7 days, through the first batch's own last day of 10 December 2026) holds the first batch's one-offs and
    the review's same five claims. A review is never listed with none of its claims in the range."""
    if kind != "file":
        pytest.skip("the Worklist reads the store file (the serverless site reads its copy of the store, a file too)")
    from tests.test_review_rates import api_client

    def probe(w, _d):
        c = api_client(w.tmp, monkeypatch)
        out = {}
        for rng in ("valid", "week", "month"):
            claims = cents = empty = 0
            for x in c.get(f"/api/findings?deadline={rng}&status=open&limit=50").json()["items"]:
                if x["signal"] == "SECOND_RATE":                    # a review: the claims it lists in the range
                    claims, cents = claims + (x.get("window_lines") or 0), cents + (x.get("window_cents") or 0)
                    empty += not x.get("window_lines")
                elif x["signal"] == "UNDERPAID_VS_OWN_RATE":        # a one-off item: one claim
                    claims, cents = claims + 1, cents + (x["shortfall_cents"] or 0)
            out[rng] = {"claims": claims, "cents": cents, "reviews listed with no claim in range": empty}
        return out
    days = ["2025-01-15", "2025-06-20", "2026-12-05"]
    got = _both(tmp_path, kind, monkeypatch, days, probe, second=True)
    five = {"claims": 5, "cents": 5 * SHORT, "reviews listed with no claim in range": 0}
    none = {"claims": 0, "cents": 0, "reviews listed with no claim in range": 0}
    assert got[("one_off", "2025-06-20")] == {"valid": five, "week": none, "month": five}, got
    assert got[("one_off", "2026-12-05")] == {"valid": none, "week": five, "month": five}, got
    for d in days[1:]:
        assert got[("pattern", d)] == got[("one_off", d)], (d, got[("pattern", d)], got[("one_off", d)])

def _as_served(r: dict) -> dict:
    """An item as the page receives it: the finding's columns the drawer and the What to do box read, its evidence read."""
    keys = ("finding_id", "signal", "status", "shortfall_cents", "appeal_deadline", "legal_deadline", "deadline_basis")
    return dict({k: r.get(k) for k in keys}, evidence=r["ev"])


def _page(tmp_path, day: str, items: list[dict]) -> list[dict]:
    """The page's own drawer notes (features.js drawerExtras) and What to do box (today.js whatToDoHtml) for these items on
    the practice day `day`, in node (tests/pattern_dates_page_check.js), as plain text."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    f = tmp_path / f"items-{day}.json"
    f.write_text(json.dumps(items))
    res = subprocess.run([node, os.path.join(ROOT, "tests", "pattern_dates_page_check.js"), STATIC, day, str(f)],
                         capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr
    text = lambda h: re.sub(r"\s+([.,;)])", r"\1", re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h))).strip()    # noqa: E731
    return [{k: text(v) for k, v in o.items()} for o in json.loads(res.stdout)]


def test_the_page_dates_a_patterns_claims_as_it_dates_one_offs_of_them(tmp_path, kind, monkeypatch):
    """The page's own code, in node, on the items the daily runs made and kept. On 15 January 2025 a one-off's What to do
    box says to file by 8 June 2025, and so does the review's. On 1 December 2026, past every safe date and inside the
    payer's own last day, each one-off's box says to file by 10 December 2026 (as its words say to act by then), and so does
    the review's; the review's drawer counts its five claims still inside their windows, the next closing on 10 December
    2026, and each claim's File by names that day as the payer's own last day. On 11 December 2026 every window has closed,
    for both."""
    days = ["2025-01-15", "2026-12-01", "2026-12-11"]
    got = _both(tmp_path, kind, monkeypatch, days, lambda w, d: [_as_served(r) for r in _fep(w)])
    want = {"2025-01-15": ("File by Jun 8, 2025 (in 144 days)", "5 of its 5 lines ($88.00 of the gap) are still inside their "
                           "windows today; the next closes on 2025-06-08.", "2025-06-08"),
            "2026-12-01": ("File by Dec 10, 2026 (in 9 days)", "5 of its 5 lines ($88.00 of the gap) are still inside their "
                           "windows today; the next closes on 2026-12-10.", "2026-12-10 (the payer's own last day)"),
            "2026-12-11": ("The filing window closed on Dec 10, 2026.", "No line with a known deadline is still inside its "
                           "window; the last closed on 2026-12-10.", "2026-12-10 (passed)")}
    for day in days:
        pattern, one_off = got[("pattern", day)], got[("one_off", day)]
        assert [r["signal"] for r in pattern] == ["SECOND_RATE"] and [r["signal"] for r in one_off] == ["UNDERPAID_VS_OWN_RATE"] * 5
        page = _page(tmp_path, day, pattern + one_off)
        box, note, file_by = want[day]
        assert [box in p["todo"] for p in page] == [True] * 6, (day, [p["todo"][:120] for p in page])
        assert note in page[0]["drawer"], (day, page[0]["drawer"][:400])
        # each claim's File by cell (after its allowed amount), with the words beside the date where there are any
        cells = re.findall(r"\$100\.00 (\d{4}-\d\d-\d\d(?: \([^)]*\))?)", page[0]["drawer"])
        assert cells == [file_by] * 5, (day, cells)
