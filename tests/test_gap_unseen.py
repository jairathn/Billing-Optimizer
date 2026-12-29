"""
The never-answered claims no source can show the answer to (meta ema:unanswered_unseen, unit gapfix G2, G3, G4, G5, G6).

A claim the 837s show sent, that no 835 answers and whose EMA claim no bridge finds, is counted, never listed: nothing on
file says whether it was answered. A private study of the real data (1,557 such claims, $629,759 billed) found the count
gave one false reason for all of them ("EMA's claim cannot be told apart from others"), when 1,542 were older than every
EMA report in the store; that nothing showed it; that the archive retired their bills and so dropped them from the count in
silence; and that the rule judging whether a payer sends ERAs looked at every claim it was ever sent. These tests hold:
- the count gives each claim its reason, values a claim sent to a second payer at what the first payer left, keeps totals
  by reason and payer group, the first service day EMA's reports cover, and the claims themselves (G2);
- the archive keeps the bill of a claim counted unseen, whatever the horizon (G3);
- a claim sent before a payer's ERAs began (or after they stopped) is counted unseen, never listed (G4);
- a claim whose line EMA's A/R holds open for insurance is listed, with the A/R row as its evidence (G5);
- a claim sent to the visit's second payer is found by its EMA claim's secondary payer, and only that payer's own
  postings answer it (G6, with the guard that the first payer's posting never does).

Every name, claim id, member id, EMA claim number, amount and date here is invented (tests/ema_fixtures.py, the 837
builder of tests/test_837_sends.py). Each test runs on the server's store file and on the compact in-memory store the
serverless cycle builds.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import actions, states  # noqa: E402
from remitwatch.detect import UNSEEN_KEY, Detector  # noqa: E402
from tests.test_837_sends import KINDS, _store, clm837, il_segment, send  # noqa: E402
from tests.test_gap_one_claim import _world  # noqa: E402

BC = ("BLUE CROSS TEST", "BCT01")
D = dt.date


def _run(s, lg=None, today="2026-05-03"):
    det = Detector(s, run_id="gap", today=today)
    det.run()
    assert det.ema_errors == [], det.ema_errors
    if lg is not None:
        lg.close()
    listed = {r["patient_control_number"]: dict(r) for r in s.query(
        "SELECT patient_control_number, signal, hint, ema_link, shortfall_cents, evidence, work_state, state_rule FROM findings "
        "WHERE signal='NO_ANSWER' AND COALESCE(stale,0)=0")}
    return det, listed, _unseen(s)


def _unseen(s) -> dict:
    row = s.conn.execute("SELECT value FROM meta WHERE key=?", (UNSEEN_KEY,)).fetchone()
    return json.loads(row[0]) if row else {}


def clm837_second(claim_id: str, lines: list[tuple], payer: tuple, member: str, *, first=("MEDICARE TEST", "00888"),
                  paid: str = "60.00", left: str | None = "26.66", who: tuple[str, str] | None = ("SAMPLE", "PAT")) -> str:
    """One subscriber loop of an 837P sending the claim to `payer` as the visit's SECOND payer (SBR01 S), with the first
    payer's answer in its other-subscriber loop (2320 SBR P, AMT*D what it paid, AMT*EAF what it left the patient). The
    patient `who` (test_837_sends.il_segment) is the member at both payers."""
    total = sum(float(ln[1]) for ln in lines)
    out = (f"HL*2*1*22*0~SBR*S*18*GRP2******CI~{il_segment(member, who)}NM1*PR*2*{payer[0]}*****PI*{payer[1]}~"
           f"CLM*{claim_id}*{total:.2f}***11:B:1*Y*A*Y*Y~"
           f"SBR*P*18*GRP1******MB~AMT*D*{paid}~" + (f"AMT*EAF*{left}~" if left is not None else "")
           + f"OI***Y***Y~{il_segment(member + 'F', who)}NM1*PR*2*{first[0]}*****PI*{first[1]}~")
    for n, (code, charge, dos) in enumerate(lines, 1):
        out += f"LX*{n}~SV1*HC:{code}*{charge}*UN*1***1~DTP*472*D8*{dos}~"
    return out


# --------------------------------------------------------------------------------------------- G2: the reason and the value
@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_older_than_emas_reports_is_counted_with_that_reason_and_the_reports_first_day(tmp_path, kind, monkeypatch):
    """Claim 72: a visit January 20 (99213 at $150), sent late on March 9 to Blue Cross; no 835 answers it, and EMA's
    reports in the store start with services on March 2 (Production) and hold no line for it. It stays unlisted (nothing
    can show its answer), but the count says why: no EMA report covers its service date, and EMA's reports start on March
    2, so exporting EMA's Production and A/R for the earlier services would let the bridges run. (On the real data: 1,542
    of the 1,557 claims, $626,251.87, services in 2023 and 2024, while EMA's reports start with services in January 2025.)
    Before: the count's reason said EMA's claim 'cannot be told apart from others with the same date, code and charge',
    which is not what happened, and named no report to export."""
    from tests import ema_fixtures as F
    s, lg = _world(tmp_path, kind, monkeypatch)
    send(s, tmp_path, [clm837(F.claim_id(72), [("99213", "150.00", "20260120")], payer=BC, member="MEMBER000072")], "20260309")
    det, listed, unseen = _run(s, lg)
    assert F.claim_id(72) not in listed
    assert unseen.get("n") == 1, unseen
    reasons = unseen.get("by_reason") or {}
    assert (reasons.get("before_ema_reports") or {}).get("n") == 1, (
        f"the count gives no reason per claim ({sorted(unseen)}): a claim older than EMA's reports is not one whose EMA claim "
        "'cannot be told apart'")
    assert unseen.get("ema_reports_from") == "2026-03-02", "the first service date EMA's reports cover, for the export to ask for"
    assert unseen.get("first_service") == "2026-01-20" and unseen.get("years_before") == ["2026"], unseen
    assert "cannot be told apart" not in json.dumps(unseen)
    assert unseen["claims"][0][:3] == [F.claim_id(72), unseen["claims"][0][1], "before_ema_reports"], unseen["claims"]
    assert unseen["by_group"] and sum(g["cents"] for g in unseen["by_group"].values()) == unseen["cents"] == 15000, unseen
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_one_old_open_line_on_the_ar_does_not_move_the_first_day_emas_reports_cover(tmp_path, kind, monkeypatch):
    """Claim 72 again (January 20, sent March 9, no 835), while Production, the report that shows answers, starts with
    services on March 2. The A/R, as any A/R does, also lists one old open balance: another patient's 99213 of December 1,
    2025 ($40). An A/R lists open balances only, so it covers no span of service days: Production still does not reach
    January 20, the claim is still older than EMA's reports, and the Data tab still names the export that would let the
    bridges check it (review gapfix-r2-6). Before: the first day was the earliest service of any EMA row, so one old A/R line
    moved it to December 1, 2025, the reason became 'no claim in EMA's reports matches it' and the export was not named."""
    from tests import ema_fixtures as F
    ar = [F.ar_row(claim=F.claim_id(40), link=F.link_no(40), current=40.0, cpt="99213", svc=D(2025, 12, 1), patient=2,
                   aging=D(2026, 4, 25))]
    s, lg = _world(tmp_path, kind, monkeypatch, [], ar)
    send(s, tmp_path, [clm837(F.claim_id(72), [("99213", "150.00", "20260120")], payer=BC, member="MEMBER000072")], "20260309")
    det, listed, unseen = _run(s, lg)
    assert F.claim_id(72) not in listed
    reasons = {k: v["n"] for k, v in (unseen.get("by_reason") or {}).items()}
    assert reasons == {"before_ema_reports": 1}, (
        f"ema_reports_from {unseen.get('ema_reports_from')}: reasons {reasons} (one old A/R line moved the first day EMA's "
        "reports cover)")
    assert unseen.get("ema_reports_from") == "2026-03-02", unseen.get("ema_reports_from")
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_inside_emas_reports_whose_ema_claim_is_not_found_says_so(tmp_path, kind, monkeypatch):
    """Claim 75: a visit March 6 (99213 at $150), inside what EMA's reports cover (from March 2), sent March 9 to Blue Cross;
    no 835 answers it and no EMA claim holds its content. Counted unseen with the reason that EMA's claim was not found
    (not 'older than EMA's reports', not 'cannot be told apart')."""
    from tests import ema_fixtures as F
    s, lg = _world(tmp_path, kind, monkeypatch)
    send(s, tmp_path, [clm837(F.claim_id(75), [("99213", "150.00", "20260306")], payer=BC, member="MEMBER000075")], "20260309")
    det, listed, unseen = _run(s, lg)
    assert F.claim_id(75) not in listed
    assert {k: v["n"] for k, v in (unseen.get("by_reason") or {}).items()} == {"ema_claim_not_found": 1}, unseen
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_sent_to_the_second_payer_is_counted_at_what_the_first_payer_left(tmp_path, kind, monkeypatch):
    """Claim 76: a visit March 6 (99213 at $150). Medicare Test paid $60 and left the patient $26.66 (the 837's other-payer
    loop: AMT*D, AMT*EAF); the 837s show the claim sent March 9 to Blue Cross as the visit's second payer. No 835 answers it
    and no EMA claim is found: counted unseen, at $26.66 (what Blue Cross can owe at most, as a listed claim is valued),
    with the reason that a second payer's claim is not matched. Before: counted at the full $150 charge (19 such claims on
    the real data, $7,702.41 counted for $3,511.88 the first payers left)."""
    from tests import ema_fixtures as F
    s, lg = _world(tmp_path, kind, monkeypatch)
    send(s, tmp_path, [clm837_second(F.claim_id(76), [("99213", "150.00", "20260306")], BC, "MEMBER000076")], "20260309")
    det, listed, unseen = _run(s, lg)
    assert F.claim_id(76) not in listed
    assert unseen.get("n") == 1 and unseen.get("cents") == 2666 and unseen.get("billed_cents") == 15000, unseen
    assert {k: v["n"] for k, v in (unseen.get("by_reason") or {}).items()} == {"second_payer_not_matched": 1}, unseen
    s.close()


# ------------------------------------------------------------------------------------------- G3: the archive keeps the bill
def _old_va_world(tmp_path, kind):
    """No EMA report in the store. Anthem's remittances on file reach back to January 10, 2022 and forward to November 10,
    2026. Twelve claims went to the VA's community care network (payer id VACCN, which sends no ERA) on June 14, 2022 for
    services June 12, 2022, and no 835 ever answered one: nothing can show their answer."""
    from tests.test_837_sends import VA, _remits, _visits
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, _visits(25, 1), "20220110")
    _remits(s, tmp_path, _visits(25, 200), "20261110")
    old = [f"CB0000V{i:02d}C017" for i in range(12)]
    send(s, tmp_path, [clm837(c, [("99214", "100.00", "20220612")], payer=VA, member=f"V{i:08d}") for i, c in enumerate(old)],
         "20220614")
    return s, old


@pytest.mark.parametrize("kind", KINDS)
def test_the_archive_keeps_the_bills_of_claims_counted_unseen_past_the_horizon(tmp_path, kind):
    """The twelve VA claims of June 2022 are counted unseen (with no EMA report in the store, nothing can show their
    answer), $1,200 billed. Their services are older than the archive's horizon (36 months from November 12, 2026), and no
    item holds their bills. The archive keeps them, at the default horizon and at the tightened 24-month floor: retired,
    their 837 rows would go and the claims would leave the count in silence. Before: the plan retired all twelve bills."""
    from remitwatch import archive
    from remitwatch.detect import bill_of
    s, old = _old_va_world(tmp_path, kind)
    Detector(s, run_id="g3", today="2026-11-12").run()
    unseen = _unseen(s)
    assert unseen.get("n") == 12 and unseen.get("cents") == 120000, unseen
    assert {k: v["n"] for k, v in unseen["by_reason"].items()} == {"no_ema_reports": 12}, unseen
    assert sorted(r[0] for r in unseen["claims"]) == sorted(old)
    for horizon in (None, 24):
        p = archive.plan(s.conn, horizon=horizon, today="2026-11-12")
        assert p["blocked"] is None, p["blocked"]
        leaving = {b[0] for b in p["bills"]}
        assert not leaving & {bill_of(c) for c in old}, (
            f"horizon {p['horizon']['months']}: the archive would retire {len(leaving & {bill_of(c) for c in old})} bills of claims "
            "counted unseen")
        assert p["held"].get(archive.HELD_UNSEEN) == 12, p["held"]
    s.close()


# ---------------------------------------------------------------------------------------- G2: the Data tab, on both hosts
@pytest.mark.parametrize("host", ["server", "serverless"])
def test_the_data_tab_shows_the_unseen_claims_in_dollars_by_reason_and_payer_with_their_list(tmp_path, host, monkeypatch):
    """Three claims to Blue Cross no source can show an answer to: claim 72 (January 20, older than EMA's reports, $150),
    claim 75 (March 6, no EMA claim of its content, $150) and claim 76 (sent to Blue Cross as the second payer, $26.66 left by
    the first). The Data tab (the server, and Vercel's dashboard copy) shows the total in dollars by reason and payer, names
    the export that would let the bridges run on claim 72 (EMA's Production for services from January 20, 2026 to March 1,
    2026 and the A/R for service year 2026), and lists the claims most dollars first, as a page and as a CSV, with the member
    id only while the names switch is on (on the server: Vercel's dashboard copy keeps no member id). On Vercel, which reads EMA's A/R only, one sentence says why the count is larger
    there. The data-health check says the same in dollars. Before: nothing read the count, and no page showed it."""
    import remitwatch.api as api
    from remitwatch import insights
    from tests import ema_fixtures as F
    from tests.test_ema_pages2 import _site
    s, lg = _world(tmp_path, "file", monkeypatch)
    send(s, tmp_path, [clm837(F.claim_id(72), [("99213", "150.00", "20260120")], payer=BC, member="MEMBER000072"),
                       clm837(F.claim_id(75), [("99213", "150.00", "20260306")], payer=BC, member="MEMBER000075"),
                       clm837_second(F.claim_id(76), [("99213", "150.00", "20260306")], BC, "MEMBER000076")], "20260309")
    _run(s, lg)
    db = str(tmp_path / "s.sqlite")
    s.close()
    c = _site(monkeypatch, db, serverless=host == "serverless", tmp=tmp_path)
    u = c.get("/api/ema/data").json()["unseen"]
    assert (u["n"], u["cents"]) == (3, 32666), u
    assert {r["reason"]: (r["n"], r["cents"]) for r in u["reasons"]} == {
        "before_ema_reports": (1, 15000), "ema_claim_not_found": (1, 15000), "second_payer_not_matched": (1, 2666)}, u["reasons"]
    assert [(g["payer"], g["n"], g["cents"]) for g in u["groups"]] == [(u["groups"][0]["payer"], 3, 32666)], u["groups"]
    assert u["export"] == ("EMA's Production report for services from Jan 20, 2026 to Mar 1, 2026, and the A/R report "
                           "for service year 2026"), u["export"]
    assert bool(u["host_note"]) == (host == "serverless"), u["host_note"]
    page = c.get("/api/ema/unseen").json()
    assert [(r["claim_id"], r["cents"]) for r in page["rows"]] == [(F.claim_id(72), 15000), (F.claim_id(75), 15000),
                                                                  (F.claim_id(76), 2666)], page["rows"]
    assert page["count"] == 3 and page["cents"] == 32666 and not page["names"]
    assert all("member_id" not in r for r in page["rows"]) and page["rows"][0]["codes"] == ["99213"], page["rows"][0]
    text = c.get("/api/ema/unseen.csv").text
    assert text.splitlines()[0].startswith("claim_id,payer_group,dollars") and "MEMBER0000" not in text, text[:300]
    monkeypatch.setattr(api, "SHOW_PHI", True)
    named = c.get("/api/ema/unseen").json()
    # the member id while the names switch is on, where the store holds it (the dashboard's copy keeps none)
    want = "MEMBER000072" if host == "server" else ""
    assert named["names"] and named["rows"][0]["member_id"] == want, named["rows"][0]
    assert (want in c.get("/api/ema/unseen.csv").text) if want else True
    if host == "server":
        conn = sqlite3_connect(db)
        try:
            h = next(x for x in insights.data_health(conn, "2026-03-28", "2026-05-03") if x.get("key") == "unseen_837")
        finally:
            conn.close()
        assert h["title"] == "3 claims sent that no source can show an answer to ($326.66)", h["title"]
        assert "the service is older than every EMA report in the store" in h["detail"] and "Mar 1, 2026" in h["who"], h


def sqlite3_connect(db):
    import sqlite3
    return sqlite3.connect(db)


@pytest.mark.parametrize("host", ["server", "serverless"])
def test_the_data_tab_before_the_first_analysis_of_this_release_shows_each_payers_dollars_and_lists_what_it_counts(
        tmp_path, host, monkeypatch):
    """The store as the 11-27 release's analysis left it: the unseen count in its old form (n, billed_cents, by_group
    {group: {n, billed_cents}}, the fixed 'why'), with no reasons, no 'cents' and no claim list. On the server this lasts
    until the first cycle analyses again; on Vercel until someone presses Run the analysis now (review gapfix-r2-7). The
    Data tab's panel gives each payer its dollars (the billed dollars, as the old count kept them), so the payers add up to
    the total, and it does not offer a list it cannot fill: it says the list comes with the next analysis.
    Before: the count said 3 claims, $326.66, while every payer's line said $0.00 and the list returned no claim at all."""
    from tests.test_ema_pages2 import _site
    s, lg = _world(tmp_path, "file", monkeypatch)
    lg.close()
    old = {"n": 3, "billed_cents": 32666, "due_from": "2026-04-08", "due_to": "2026-04-08", "overdue_30": 0, "overdue_30_cents": 0,
           "by_group": {"Blue Cross": {"n": 2, "billed_cents": 30000}, "Medicare": {"n": 1, "billed_cents": 2666}},
           "at": "2026-04-30T10:00:00+00:00", "newest_835": "2026-03-28",
           "why": "Due only by EMA's postings, and EMA's own claim for each cannot be told apart from others"}
    s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (UNSEEN_KEY, json.dumps(old)))
    s.conn.commit()
    db = str(tmp_path / "s.sqlite")
    s.close()
    c = _site(monkeypatch, db, serverless=host == "serverless", tmp=tmp_path)
    u = c.get("/api/ema/data").json()["unseen"]
    assert (u["n"], u["cents"]) == (3, 32666), u
    assert [(g["payer"], g["n"], g["cents"]) for g in u["groups"]] == [("Blue Cross", 2, 30000), ("Medicare", 1, 2666)], u["groups"]
    assert u.get("listed") is False and u.get("list_note"), u
    page = c.get("/api/ema/unseen").json()
    assert page["count"] == 0 and page.get("listed") is False, page


@pytest.mark.parametrize("host", ["server", "serverless"])
def test_the_data_tab_shows_claims_counted_unseen_for_want_of_any_ema_report(tmp_path, host, monkeypatch):
    """No EMA report is in the store. Twelve claims went to the VA's network (payer id VACCN, which sends no ERA) on June 14,
    2026 and no 835 ever answered them: counted unseen, reason no_ema_reports, $1,200. The Data tab (server and Vercel)
    shows that count in dollars with its list even before any EMA report arrives (review gapfix-r2-8). Before: the Data
    tab's payload answered only {'ready': False} until an EMA report was read, so the panel never drew."""
    from tests.test_837_sends import VA, _remits, _visits
    from tests.test_ema_pages2 import _site
    s = _store(tmp_path, "file")
    _remits(s, tmp_path, _visits(25, 1), "20260110")
    _remits(s, tmp_path, _visits(25, 200), "20261110")
    old = [f"CB0000V{i:02d}C017" for i in range(12)]
    send(s, tmp_path, [clm837(c, [("99214", "100.00", "20260612")], payer=VA, member=f"V{i:08d}") for i, c in enumerate(old)],
         "20260614")
    Detector(s, run_id="g2", today="2026-11-12").run()
    meta = _unseen(s)
    assert meta["n"] == 12 and meta["cents"] == 120000, meta
    db = str(tmp_path / "s.sqlite")
    s.close()
    c = _site(monkeypatch, db, serverless=host == "serverless", tmp=tmp_path)
    got = c.get("/api/ema/data").json()
    assert got.get("ready") is False, sorted(got)
    u = got.get("unseen") or {}
    assert (u.get("n"), u.get("cents")) == (12, 120000), f"the Data tab's payload carries no unseen count: {sorted(got)}"
    assert [(r["reason"], r["n"]) for r in u["reasons"]] == [("no_ema_reports", 12)], u["reasons"]
    assert c.get("/api/ema/unseen").json()["count"] == 12


@pytest.mark.parametrize("kind", KINDS)
def test_every_payer_that_sends_no_era_is_on_the_data_tab_with_its_dollars(tmp_path, kind):
    """Twelve small plans, each sent ten claims ($100 each) in August, none of which ever got an ERA: each is a payer whose
    837 claims get no ERA. The Data tab names the first ten, each line with its dollars (and the dollars no source can check),
    and one more line for the other two: '2 more payers send no ERA: 20 claims, $2,000.00 billed'. Before: the eleventh
    and twelfth payers were on no line (the list was cut at ten in silence), and no line gave the unchecked claims' dollars."""
    from remitwatch import insights
    from tests.test_837_sends import _remits, _visits
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, _visits(), "20261110")
    for p in range(12):
        send(s, tmp_path, [clm837(f"CB0{p:02d}N{i:03d}C017", [("99214", "100.00", "20260810")], payer=(f"SMALL PLAN {p:02d}", f"SP{p:03d}"),
                                  member=f"N{p:02d}{i:06d}") for i in range(10)], "20260812")
    Detector(s, run_id="era", today="2026-11-12").run()
    items = [h for h in insights.data_health(s.conn, "2026-11-10", "2026-11-12") if str(h.get("key", "")).startswith("no_era_837")]
    lines = [h for h in items if h["key"] == "no_era_837"]
    more = [h for h in items if h["key"] == "no_era_837_more"]
    assert len(lines) == 10, [h["title"] for h in items]
    assert all("($1,000.00)" in h["detail"] and "$1,000.00 billed" in h["detail"] for h in lines), lines[0]["detail"]
    assert len(more) == 1 and more[0]["title"] == "2 more payers send no ERA: 20 claims, $2,000.00 billed", [h["title"] for h in more]
    assert more[0]["unchecked"] == 20 and more[0]["unchecked_cents"] == 200000, more[0]
    s.close()


# --------------------------------------------------------------------------------------- G4: when a payer's ERAs begin or end
@pytest.mark.parametrize("kind", KINDS)
def test_claims_sent_before_a_payer_starts_sending_eras_are_not_listed_once_it_does(tmp_path, kind):
    """The VA's community care network (payer id VACCN) sent no ERA for the twelve claims sent January 14 (services January
    12): its answers reach the practice outside the 835 feed. In August the practice enrolled for its ERAs: the twenty claims
    sent August 12 are each answered by an 835 (September 15). The January claims were sent while no ERA could come for
    them: nothing shows they went unanswered, so they are counted with the claims no source can check (the Data tab's line
    for the payer, and the unseen count), not listed as never answered.
    Before: whether a payer sends ERAs was decided once per payer id over every claim ever sent (detect.NO_ERA_MIN_CLAIMS,
    NO_ERA_MAX_SHARE); once more than 5% of its claims got an 835 the January claims were judged by the 835s and listed.
    On the real data, the VA's ERA enrollment would do this to the 1,236 VA claims of 2023 and 2024 counted unseen today
    (about 97.5% of the VA claims EMA can check are paid), unless EMA's 2024 reports are loaded first."""
    from tests.test_837_sends import VA, _chased, _remits, _visits, answer
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, _visits(), "20261110")
    jan = [f"CB0000J{i:02d}C017" for i in range(12)]
    aug = [f"CB0000A{i:02d}C017" for i in range(20)]
    send(s, tmp_path, [clm837(c, [("99214", "100.00", "20260112")], payer=VA, member=f"J{i:08d}") for i, c in enumerate(jan)], "20260114")
    send(s, tmp_path, [clm837(c, [("99214", "100.00", "20260810")], payer=VA, member=f"A{i:08d}") for i, c in enumerate(aug)], "20260812")
    _remits(s, tmp_path, [answer(c, "1", "80.00", dos="20260810", code="99214", charge="100.00") for c in aug], "20260915",
            payer="OPTUM VA CCN TEST", payer_id="VACCN")
    found = _chased(s, "t1", today="2026-11-12")
    assert not set(jan) & set(found), (
        f"{len(set(jan) & set(found))} claims sent before the payer's ERAs began are listed as never answered")
    assert not set(aug) & set(found), "the August claims are answered by their 835s"
    no_era = json.loads((s.conn.execute("SELECT value FROM meta WHERE key='feed:no_era_837'").fetchone() or ["[]"])[0])
    va = [p for p in no_era if p.get("payer_id") == "VACCN"]
    assert len(va) == 1 and va[0]["unchecked"] == 12 and va[0]["unchecked_cents"] == 120000, no_era
    assert sorted(r[0] for r in _unseen(s).get("claims") or []) == sorted(jan), "the January claims are counted unseen, by name"
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_claims_sent_after_a_payer_stops_sending_eras_are_counted_not_listed(tmp_path, kind):
    """The mirror case. The VA's network answered the twelve claims sent January 14 with 835s (February 15); then its ERAs
    stopped: the twenty claims sent August 12 got none, though they are due and the remittances on file reach November 10.
    Nothing on file can say whether the VA answered them outside the 835 feed: they are counted with the claims no source can
    check, not listed as never answered. Before: 12 of the 32 claims ever sent got an 835 (over 5%), so the payer was judged
    to send ERAs and the twenty August claims were listed as never answered."""
    from tests.test_837_sends import VA, _chased, _remits, _visits, answer
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, _visits(), "20261110")
    jan = [f"CB0000J{i:02d}C017" for i in range(12)]
    aug = [f"CB0000A{i:02d}C017" for i in range(20)]
    send(s, tmp_path, [clm837(c, [("99214", "100.00", "20260112")], payer=VA, member=f"J{i:08d}") for i, c in enumerate(jan)], "20260114")
    _remits(s, tmp_path, [answer(c, "1", "80.00", dos="20260112", code="99214", charge="100.00") for c in jan], "20260215",
            payer="OPTUM VA CCN TEST", payer_id="VACCN")
    send(s, tmp_path, [clm837(c, [("99214", "100.00", "20260810")], payer=VA, member=f"A{i:08d}") for i, c in enumerate(aug)], "20260812")
    found = _chased(s, "t1", today="2026-11-12")
    assert not set(aug) & set(found), f"{len(set(aug) & set(found))} claims sent after the payer's ERAs stopped are listed"
    no_era = json.loads((s.conn.execute("SELECT value FROM meta WHERE key='feed:no_era_837'").fetchone() or ["[]"])[0])
    va = [p for p in no_era if p.get("payer_id") == "VACCN"]
    assert len(va) == 1 and va[0]["unchecked"] == 20, no_era
    assert sorted(r[0] for r in _unseen(s).get("claims") or []) == sorted(aug)
    s.close()


def _va_sends(s, tmp_path, groups: list[tuple[list, str, str]]) -> None:
    """Claims to the VA's network (payer id VACCN), one send per group: (claim ids, service day, send day), CCYYMMDD."""
    from tests.test_837_sends import VA
    for ids, svc, day in groups:
        send(s, tmp_path, [clm837(c, [("99214", "100.00", svc)], payer=VA, member=f"{c[6:9]}{i:06d}") for i, c in enumerate(ids)],
             day)


def _va_answers(s, tmp_path, ids: list, svc: str, day: str) -> None:
    """The VA's network answers these claims with 835s (paid $80 each) on `day`."""
    from tests.test_837_sends import _remits, answer
    _remits(s, tmp_path, [answer(c, "1", "80.00", dos=svc, code="99214", charge="100.00") for c in ids], day,
            payer="OPTUM VA CCN TEST", payer_id="VACCN")


@pytest.mark.parametrize("kind", KINDS)
def test_claims_sent_weeks_before_a_payers_first_era_are_not_listed(tmp_path, kind):
    """The start of a payer's ERAs inside one claim's window (review gapfix-r1-3). The VA's network sent no ERA for the
    twelve claims sent January 14 (services January 12); the practice enrolled for its ERAs in February, and the twelve
    claims sent March 2 are each answered by an 835 (April 1). The January claims were sent before any ERA could come for
    them: counted unseen by name, never listed as never answered (the brief's G4).
    Before: each claim was judged on the claims sent in the 90 days either side of its send, so a January claim's window
    held the answered March claims (12 of 24) and all twelve were listed ($960.00). On the real data a Tricare claim of
    January 2025 was listed this way (its window: 4 of 75 answered, 5.3%), and is now on the record as lost to its deadline."""
    from tests.test_837_sends import _chased, _remits, _visits
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, _visits(), "20261110")
    jan = [f"CB0000J{i:02d}C017" for i in range(12)]
    mar = [f"CB0000M{i:02d}C017" for i in range(12)]
    _va_sends(s, tmp_path, [(jan, "20260112", "20260114"), (mar, "20260227", "20260302")])
    _va_answers(s, tmp_path, mar, "20260227", "20260401")
    found = _chased(s, "t1", today="2026-11-12")
    listed = sorted(set(jan) & set(found))
    assert not listed, (f"{len(listed)} claims sent before the payer's ERAs began are listed as never answered "
                        f"(${sum(found[c]['shortfall_cents'] or 0 for c in listed) / 100:,.2f})")
    assert sorted(r[0] for r in _unseen(s).get("claims") or []) == sorted(jan), "the January claims are counted unseen, by name"
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_claims_sent_seven_weeks_before_the_payers_eras_began_are_not_listed(tmp_path, kind):
    """The same start, closer (review gapfix-r2-2). Twelve VA claims sent June 20 got no 835; the VA began sending ERAs in
    August: the twenty claims sent August 12 are each answered (September 15). A June 20 claim's window (March 22 to
    September 18) holds 20 answered claims of 32, so judging it on the whole window listed all twelve; with an even flow of
    claims, any claim sent fewer than about 81 days before a payer's ERAs begin was judged that way. The June claims are
    counted unseen by name, never listed."""
    from tests.test_837_sends import _chased, _remits, _visits
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, _visits(), "20261110")
    june = [f"CB0000J{i:02d}C017" for i in range(12)]
    aug = [f"CB0000A{i:02d}C017" for i in range(20)]
    _va_sends(s, tmp_path, [(june, "20260618", "20260620"), (aug, "20260810", "20260812")])
    _va_answers(s, tmp_path, aug, "20260810", "20260915")
    found = _chased(s, "t1", today="2026-11-12")
    listed = sorted(set(june) & set(found))
    assert not listed, f"{len(listed)} of the 12 claims sent before the payer's ERAs began are listed as never answered"
    assert not set(aug) & set(found), "the August claims are answered by their 835s"
    assert sorted(r[0] for r in _unseen(s).get("claims") or []) == sorted(june)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_claims_sent_seven_weeks_after_the_payers_eras_stopped_are_counted_not_listed(tmp_path, kind):
    """The mirror (review gapfix-r2-2). Twelve VA claims sent June 20 were answered by 835s (July 20); then the VA's ERAs
    stopped: the twenty claims sent August 12 got none, though the remittances on file reach November 10 for other payers.
    Nothing on file can say whether the VA answered them outside the 835 feed: not listed as never answered, and counted
    unseen by name with the reason that the payer's remittances stop before they were due (so the Data tab lists them and
    the archive keeps their bills)."""
    from tests.test_837_sends import _chased, _remits, _visits
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, _visits(), "20261110")
    june = [f"CB0000J{i:02d}C017" for i in range(12)]
    aug = [f"CB0000A{i:02d}C017" for i in range(20)]
    _va_sends(s, tmp_path, [(june, "20260618", "20260620")])
    _va_answers(s, tmp_path, june, "20260618", "20260720")
    _va_sends(s, tmp_path, [(aug, "20260810", "20260812")])
    found = _chased(s, "t1", today="2026-11-12")
    listed = sorted(set(aug) & set(found))
    assert not listed, f"{len(listed)} of the 20 claims sent after the payer's ERAs stopped are listed as never answered"
    unseen = _unseen(s)
    assert sorted(r[0] for r in unseen.get("claims") or []) == sorted(aug), unseen.get("by_reason")
    assert {k: v["n"] for k, v in unseen["by_reason"].items()} == {"payer_remittances_stop": 20}, unseen["by_reason"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_claims_sent_weeks_after_a_payers_last_era_are_counted_unseen_and_their_bills_kept(tmp_path, kind):
    """The stop, a few weeks out (review gapfix-r1-2). The VA's network answered the twelve claims sent January 14, 2022
    with 835s (February 15, 2022); then its ERAs stopped. Five claims sent March 21, 2022 got no 835, though the
    remittances on file reach November 10, 2026 for other payers. Their window holds the answered January claims, so the
    payer is judged to send ERAs, and the payer's remittances stop before the claims were due (the check on payers whose
    remittances stop, CH-8). That check named the payer, but no claim and no reason: the Data tab's list and CSV did not
    show the five claims, and the archive's plan at the 24-month floor retired their bills, so they left every count in
    silence. They are counted unseen by name, with the reason, and the archive keeps their bills at any horizon. (On the
    real data: five CHAMPVA claims of May and June 2024, $1,665.32, sent after its last remittance in April 2024.)"""
    from remitwatch import archive
    from remitwatch.detect import bill_of
    from tests.test_837_sends import _chased, _remits, _visits
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, _visits(25, 1), "20220110")
    _remits(s, tmp_path, _visits(25, 200), "20261110")
    jan = [f"CB0000J{i:02d}C017" for i in range(12)]
    mar = [f"CB0000M{i:02d}C017" for i in range(5)]
    _va_sends(s, tmp_path, [(jan, "20220112", "20220114")])
    _va_answers(s, tmp_path, jan, "20220112", "20220215")
    _va_sends(s, tmp_path, [(mar, "20220318", "20220321")])
    found = _chased(s, "t1", today="2026-11-12")
    assert not set(mar) & set(found), "the March claims are listed as never answered"
    behind = json.loads((s.conn.execute("SELECT value FROM meta WHERE key='feed:payers_behind'").fetchone() or ["[]"])[0])
    unseen = _unseen(s)
    counted = sorted(r[0] for r in unseen.get("claims") or [])
    assert counted == sorted(mar), (
        f"the March claims are not in the unseen count ({len(set(counted) & set(mar))} of 5; the unseen count holds "
        f"{unseen.get('n') or 0}); 'payers behind' holds {[(p['payer'], p['claims'], p['billed_cents']) for p in behind]}")
    assert {k: v["n"] for k, v in unseen["by_reason"].items()} == {"payer_remittances_stop": 5}, unseen["by_reason"]
    for horizon in (None, 24):
        p = archive.plan(s.conn, horizon=horizon, today="2026-11-12")
        leaving = {b[0] for b in p["bills"]}
        assert not leaving & {bill_of(c) for c in mar}, (
            f"the {p['horizon']['months']}-month plan retires {len(leaving & {bill_of(c) for c in mar})} of the 5 bills: their 837 "
            "rows go, and the claims leave every count in silence")
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_one_visits_claims_to_one_payer_id_get_one_verdict_on_its_eras(tmp_path, kind):
    """Two claims of one visit (the same member, the same service day, the same payer id: the E/M and the biopsy billed
    apart), sent eight days apart, with the same evidence: no 835 and nothing else on file for either. Thirty claims sent
    eleven weeks before got one 835 between them; five claims sent between the two sends are answered by 835s (August
    20, so the payer's remittances reach past both claims' due days). Judged send by send, the first claim's send says
    the payer sends no ERA (counted unseen) and the second's says it does (listed as never answered), so one visit got two
    verdicts (review gapfix-r1-3: on the real data two Tricare claims of one patient's day, sent 8 days apart, one listed
    and one counted). A visit's claims to one payer id are judged together, at the visit's first send to it: none is
    listed as never answered here."""
    from tests.test_837_sends import VA, _chased, _remits, _visits
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, _visits(), "20261110")
    old = [f"CB0000O{i:02d}C017" for i in range(30)]
    mid = [f"CB0000N{i:02d}C017" for i in range(5)]
    _va_sends(s, tmp_path, [(old, "20260310", "20260312"), (mid, "20260603", "20260605")])
    _va_answers(s, tmp_path, old[:1], "20260310", "20260415")
    _va_answers(s, tmp_path, mid, "20260603", "20260820")
    send(s, tmp_path, [clm837("CB0000V01C017", [("99213", "120.00", "20260529")], payer=VA, member="VISIT00001")], "20260531")
    send(s, tmp_path, [clm837("CB0000V02C017", [("11102", "150.00", "20260529")], payer=VA, member="VISIT00001")], "20260608")
    found = _chased(s, "t1", today="2026-11-12")
    visit = {"CB0000V01C017", "CB0000V02C017"}
    counted = {r[0] for r in _unseen(s).get("claims") or []}
    assert not visit & set(found), (
        f"one visit, two verdicts: {sorted(visit & set(found))} listed as never answered, {sorted(visit & counted)} counted unseen")
    assert visit <= counted, sorted(counted & visit)
    s.close()


# ------------------------------------------------------------------------------------ G5: a line EMA's A/R holds open
@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_whose_line_emas_ar_holds_open_is_listed_not_counted_unseen(tmp_path, kind, monkeypatch):
    """Claim 71: a pathology line (88305 at $64) of a visit March 5, sent March 9 to Blue Cross (the 837s show it); no 835
    answers it and no Production line holds it. EMA's A/R holds the same patient's 88305 of March 5 open for insurance
    ($64, primary, no claim created: the 'unbilled' bucket). EMA's own books say the money is open, and the 837 says the
    claim went out: it is listed as never answered (with the A/R's balance, bucket and date as its evidence), not counted
    unseen. Before: no bridge could find an EMA claim (the A/R row has no claim id and no claim number, Production has no
    line), so the claim was counted unseen and never listed (on the real data: 2 claims, $254.00, both 'unbilled')."""
    from tests import ema_fixtures as F
    ar = [F.ar_row(claim=None, link=None, party="Insurance", coverage="Primary", current=64.0, cpt="88305", svc=D(2026, 3, 5),
                   patient="Sample, Pat", status=None, aging=D(2026, 4, 25))]
    s, lg = _world(tmp_path, kind, monkeypatch, [], ar)
    send(s, tmp_path, [clm837(F.claim_id(71), [("88305", "64.00", "20260305")], payer=BC, member="MEMBER000071")], "20260309")
    det, listed, unseen = _run(s, lg)
    assert F.claim_id(71) in listed, (
        f"not listed (unseen {unseen.get('n')}): EMA's A/R holds the line open for insurance and the 837 shows it sent")
    ev = json.loads(listed[F.claim_id(71)]["evidence"])
    assert ev["ar_open"]["balance_cents"] == 6400 and ev["ar_open"]["bucket"] == "held for insurance, no claim created", ev["ar_open"]
    assert "holds this service open for insurance ($64.00" in listed[F.claim_id(71)]["hint"]
    assert (unseen.get("n") or 0) == 0, unseen
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("held_for", ["secondary", "other_payer", "same_payer_as_secondary"])
def test_a_line_the_ar_holds_for_another_coverage_does_not_make_the_claims_payer_never_answered(tmp_path, kind, monkeypatch,
                                                                                               held_for):
    """Claim 71 again (88305 at $64, March 5), sent March 9 to Blue Cross as the PRIMARY payer (the 837's SBR01 P); no 835
    answers it and no Production line holds it. EMA's A/R holds the same patient's 88305 of March 5 open for insurance:
    'secondary', under the SECONDARY coverage (Blue Cross primary, Medicare secondary: EMA moves a balance to the second
    coverage once the first payer has answered); 'other_payer', under the primary coverage of another payer (Medicare
    primary, no secondary); 'same_payer_as_secondary', under the secondary coverage, which EMA gives Blue Cross (Medicare
    primary): EMA holds Blue Cross's balance as the second payer's, after a first payer's answer, not the claim the 837 sent
    Blue Cross as its first payer. None is Blue Cross's balance as the claim's payer: nothing says Blue Cross left the claim
    unanswered, so it stays counted unseen (review gapfix-r2-3). Before: G5 took any insurance row of the patient's day
    and code, and listed the claim as never answered on the strength of another coverage's balance."""
    from tests import ema_fixtures as F
    MED, BCP = F.PAYERS["medicare"], F.PAYERS["bcbs"]
    cover = {"secondary": dict(coverage="Secondary", primary=BCP, secondary=MED),
             "other_payer": dict(coverage="Primary", primary=MED, secondary="None"),
             "same_payer_as_secondary": dict(coverage="Secondary", primary=MED, secondary=BCP)}[held_for]
    ar = [F.ar_row(claim=None, link=None, party="Insurance", current=64.0, cpt="88305", svc=D(2026, 3, 5), patient="Sample, Pat",
                   status=None, aging=D(2026, 4, 25), **cover)]
    s, lg = _world(tmp_path, kind, monkeypatch, [], ar)
    send(s, tmp_path, [clm837(F.claim_id(71), [("88305", "64.00", "20260305")], payer=BC, member="MEMBER000071")], "20260309")
    det, listed, unseen = _run(s, lg)
    got = listed.get(F.claim_id(71))
    assert got is None, (
        f"the claim to Blue Cross is listed as never answered on the strength of another coverage's balance: "
        f"{json.loads(got['evidence']).get('ar_open')}")
    assert [r[0] for r in unseen.get("claims") or []] == [F.claim_id(71)], unseen
    s.close()


# ------------------------------------------------------------------------------- G6: a claim sent to the visit's second payer
@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_sent_to_the_visits_second_payer_is_found_by_its_ema_claims_secondary_payer(tmp_path, kind, monkeypatch):
    """Claim 70: a visit March 5 (11102 at $86.66). Medicare Test Region is its first payer and paid $60 on March 6 (posted
    in EMA; no 835 for it). The 837s show claim 70 sent March 9 to Blue Cross, the visit's second payer; no 835 from Blue
    Cross reaches its due day (the remittances on file stop March 28). EMA's claim 70 has Medicare as its primary payer and
    Blue Cross as its secondary, and Blue Cross's $15 is posted on it April 10, after the send. EMA's postings answered the
    claim: it is neither listed nor counted with the claims no source can show an answer to.
    Before: the content bridge compared the claim's payer with the group on EMA's lines (the primary's) only, found no EMA
    claim, and counted the claim unseen (on the real data: 11 claims, $3,021.64, 4 of them answered by the second payer's
    own payment after the send)."""
    from tests import ema_fixtures as F
    from tests.test_ema_wiring import charge, pay
    MED, BCP = F.PAYERS["medicare"], F.PAYERS["bcbs"]
    both = {"primary": MED, "secondary": BCP}
    rows = [charge(F.link_no(70), cpt="11102", amount=86.66, patient=1, svc=D(2026, 3, 5), posted=D(2026, 3, 5), **both),
            pay(F.link_no(70), "PAPER-70A", 60, cpt="11102", patient=1, svc=D(2026, 3, 5), posted=D(2026, 3, 6), payer=MED, **both),
            pay(F.link_no(70), "PAPER-70B", 15, cpt="11102", patient=1, svc=D(2026, 3, 5), posted=D(2026, 4, 10), payer=BCP, **both)]
    s, lg = _world(tmp_path, kind, monkeypatch, rows)
    send(s, tmp_path, [clm837(F.claim_id(70), [("11102", "86.66", "20260305")], payer=BC, member="MEMBER000070",
                              who=F.x12_name(1))], "20260309")
    det, listed, unseen = _run(s, lg)
    assert F.claim_id(70) not in listed, "EMA shows the second payer's answer after the send: nothing to chase"
    assert (unseen.get("n") or 0) == 0, (
        f"counted unseen ({unseen.get('n')} claim): EMA's claim 70 names Blue Cross as its secondary payer, and the content "
        "bridge must accept it")
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_the_first_payers_payment_after_the_send_does_not_answer_the_second_payers_claim(tmp_path, kind, monkeypatch):
    """The guard. Claim 73: a visit March 5 (11102 at $86.66). The 837s show it sent March 9 to Blue Cross, the visit's
    second payer. EMA's claim 73 has Medicare Test Region as its first payer and Blue Cross as its second; Medicare's $60 is
    posted March 12, after the send, and Blue Cross has posted nothing. Nothing shows Blue Cross answered: the claim is
    listed (or counted with the claims no source can show an answer to), never dropped as answered. On the real data the
    investigation's first what-if dropped such claims: a claim to Medicaid as second payer was 'answered' by the first
    payer's reasons posted 31 days after the send, with no posting by Medicaid at all."""
    from tests import ema_fixtures as F
    from tests.test_ema_wiring import charge, pay
    MED, BCP = F.PAYERS["medicare"], F.PAYERS["bcbs"]
    both = {"primary": MED, "secondary": BCP}
    rows = [charge(F.link_no(73), cpt="11102", amount=86.66, patient=1, svc=D(2026, 3, 5), posted=D(2026, 3, 5), **both),
            pay(F.link_no(73), "PAPER-73A", 60, cpt="11102", patient=1, svc=D(2026, 3, 5), posted=D(2026, 3, 12), payer=MED, **both)]
    s, lg = _world(tmp_path, kind, monkeypatch, rows)
    send(s, tmp_path, [clm837(F.claim_id(73), [("11102", "86.66", "20260305")], payer=BC, member="MEMBER000073")], "20260309")
    det, listed, unseen = _run(s, lg)
    assert F.claim_id(73) in listed or (unseen.get("n") or 0) == 1, (
        "dropped as answered: the only posting after the send is the FIRST payer's, and Blue Cross never answered")
    if F.claim_id(73) in listed:
        # found through its EMA claim's second payer, and valued at what EMA leaves open after the first payer ($26.66)
        assert json.loads(listed[F.claim_id(73)]["evidence"]).get("visit_ema_claim") == F.link_no(73), listed[F.claim_id(73)]
        assert listed[F.claim_id(73)]["ema_link"] is None, "the first payer's EMA claim is not the second payer's claim's own"
        assert 0 < (listed[F.claim_id(73)]["shortfall_cents"] or 0) <= 2666, listed[F.claim_id(73)]["shortfall_cents"]
    s.close()


def _second_payer_world(tmp_path, kind, monkeypatch, *, eaf, contractual, written_off, paid_on=D(2026, 3, 6), off_on=D(2026, 4, 12), also=(),
                        keep=False):
    """Claim 75: a visit March 5 (11102 at $86.66). EMA files it under Medicare Test Region, its first payer, which paid $60
    (posted `paid_on`, March 6 unless said) and wrote `contractual` dollars off as contractual, and names Blue Cross as its
    second payer. The 837s show
    claim 75 sent March 9 to Blue Cross as the second payer, saying Medicare left the patient `eaf` dollars (AMT*EAF; None:
    the 837 does not say). No payment by Blue Cross is posted; on April 12 (`off_on`) the practice wrote `written_off` dollars
    off in EMA (CO-206, not contractual, under Medicare's name). `also`: more adjustments, (reason, dollars, day, the payer it
    is posted under). Returns the listed items and the unseen count."""
    from tests import ema_fixtures as F
    from tests.test_ema_wiring import adj, charge, pay
    MED, BCP = F.PAYERS["medicare"], F.PAYERS["bcbs"]
    both = {"primary": MED, "secondary": BCP}
    v = {"cpt": "11102", "patient": 1, "svc": D(2026, 3, 5)}
    rows = [charge(F.link_no(75), amount=86.66, posted=D(2026, 3, 5), **v, **both),
            pay(F.link_no(75), "PAPER-75A", 60, posted=paid_on, payer=MED, **v, **both)]
    if contractual:
        rows.append(adj(F.link_no(75), "CO-45", contractual, posted=paid_on, contractual=True, payer=MED, **v, **both))
    if written_off:
        rows.append(adj(F.link_no(75), "CO-206", written_off, posted=off_on, payer=MED, **v, **both))
    rows += [adj(F.link_no(75), reason, amount, posted=on, contractual=reason == "CO-45", payer=F.PAYERS[who], **v, **both)
             for reason, amount, on, who in also]
    s, lg = _world(tmp_path, kind, monkeypatch, rows)
    send(s, tmp_path, [clm837_second(F.claim_id(75), [("11102", "86.66", "20260305")], BC, "MEMBER000075", left=eaf,
                                     who=F.x12_name(1))], "20260309")
    det, listed, unseen = _run(s, lg)
    # the denials EMA alone shows on the visit's EMA claim (the first payer's CO-206), listed apart
    det.denials = [dict(r) for r in s.query("SELECT finding_id, shortfall_cents FROM findings WHERE signal='EMA_DENIED' "
                                            "AND ema_link=? AND COALESCE(stale,0)=0", (F.link_no(75),))]
    if not keep:            # (`keep`: the store stays open for the claim's page)
        s.close()
    return det, listed, unseen


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("eaf", ["20.00", None], ids=["837_says", "837_silent"])
def test_a_second_payers_claim_whose_remainder_ema_wrote_off_is_listed_at_what_the_first_payer_left(tmp_path, kind, monkeypatch, eaf):
    """Medicare paid $60 and wrote $6.66 off as contractual: it left the patient $20.00, and the claim to Blue Cross, the
    second payer, is worth that. Blue Cross never answered; five weeks after the send the practice wrote the $20.00 off in
    EMA, so EMA leaves nothing open on the visit. The claim is listed at $20.00, what the first payer left (by the 837's
    AMT*EAF, or, when the 837 does not say, by EMA's postings: the charge less the first payer's payment and contractual
    adjustment), and its evidence keeps what EMA leaves open: a write-off with no answer from the claim's payer is no
    answer, and EMA's figures alone close nothing.
    Before: EMA's open balance, $0 after the write-off, was taken for what the first payer left, and the claim was on no
    list and in no count but the maintainers' (on the real data two claims to Medicaid as second payer, $285.21 by their
    837s, were dropped)."""
    from tests import ema_fixtures as F
    det, listed, unseen = _second_payer_world(tmp_path, kind, monkeypatch, eaf=eaf, contractual=6.66, written_off=20,
                                              paid_on=D(2026, 3, 9))
    assert F.claim_id(75) in listed, (
        f"not listed (counts {dict((k, v) for k, v in det.ema_counts.items() if 'second' in k)}): Blue Cross never answered, "
        "and the practice's write-off in EMA is no answer")
    item = listed[F.claim_id(75)]
    assert item["ema_link"] is None and json.loads(item["evidence"]).get("visit_ema_claim") == F.link_no(75), item
    # the write-off is no answer of Blue Cross's, and it is a person's decision about the whole visit, made after the claim went
    # out: the claim leaves the billers' list for the owner's list of staff write-offs, as Medicare's denial of the visit does
    # (the read of 29 Dec 2026: a claim to call about whose visit a person had written off a month after it was sent again)
    assert (item["work_state"], item["state_rule"]) == ("accepted", "staff_writeoff"), (item["work_state"], item["state_rule"])
    ev = json.loads(item["evidence"])
    assert ev.get("second_payer_left_cents") == 2000 and ev.get("ema_open_cents") == 0, ev
    assert "The first payer left $20.00, and EMA has closed the visit since the claim went out" in (item["hint"] or ""), item["hint"]
    assert "check the payer's portal" not in item["hint"] and "still missing" not in item["hint"], item["hint"]
    # the CO-206 under Medicare's name is listed apart as a denial only EMA saw: the $20.00 is counted once, on it, and the
    # claim to Blue Cross counts what is left after it (review gapfix-r1-4)
    on_denial = sum(d["shortfall_cents"] or 0 for d in det.denials)
    assert item["shortfall_cents"] == max(0, 2000 - on_denial), (item["shortfall_cents"], det.denials)
    assert (unseen.get("n") or 0) == 0, unseen


def _said(tmp_path, kind, det) -> dict:
    """The claim's stored state and what its page says."""
    from tests import ema_fixtures as F
    from remitwatch import story
    was, det.conn.row_factory = det.conn.row_factory, __import__("sqlite3").Row
    f = dict(det.conn.execute("SELECT * FROM findings WHERE signal = 'NO_ANSWER' AND patient_control_number = ?", (F.claim_id(75),)).fetchone())
    got = story.explain(det.conn, f["finding_id"], today="2026-05-03")
    got = got.get("explain") or got
    det.conn.row_factory = was
    return {"state": (f["work_state"], f["state_rule"]), "basis": f["state_basis"], "hint": f["hint"], "verdict": got["verdict"]["sentence"],
            "rows": got["story"], "do": (got["next_step"] or {}).get("action") or "", "steps": " ".join((got["next_step"] or {}).get("steps") or []), "f": f}


@pytest.mark.parametrize("kind", KINDS)
def test_a_visit_a_person_wrote_off_after_the_claim_went_to_the_second_payer_is_that_persons_decision(tmp_path, kind, monkeypatch):
    """The page says who decided it, when, for how much and why it leaves, with EMA's posting as its proof."""
    det, listed, _unseen_ = _second_payer_world(tmp_path, kind, monkeypatch, eaf="20.00", contractual=6.66, written_off=20, keep=True)
    said = _said(tmp_path, kind, det)
    assert said["state"] == ("accepted", "staff_writeoff"), said
    assert said["basis"].startswith("A person wrote this visit off in EMA on Apr 12, 2026 (CO-206, $20.00), after the claim went to "), said["basis"]
    assert "that person's decision, on the owner's list of staff write-offs" in said["basis"], said["basis"]
    assert "Call" not in said["do"] and "portal" not in said["do"], said["do"]


@pytest.mark.parametrize("kind", KINDS)
def test_a_visit_emas_books_close_as_contractual_after_the_claim_went_out_is_answered(tmp_path, kind, monkeypatch):
    """Medicare left $20.00; five weeks after the claim went to Blue Cross EMA took the $20.00 off as contractual, under Blue
    Cross's name and with no check (a $0 answer posted by hand from a paper EOB), and holds nothing open. Nobody has to ask
    Blue Cross for an answer EMA holds: done, with the posting as its proof (the read of 29 Dec 2026, one claim of $33.42)."""
    det, listed, _unseen_ = _second_payer_world(tmp_path, kind, monkeypatch, eaf="20.00", contractual=6.66, written_off=0, keep=True,
                                                also=[("CO-45", 20, D(2026, 4, 12), "bcbs")])
    said = _said(tmp_path, kind, det)
    assert said["state"] == ("done", "second_closed_in_ema"), said
    assert "On Apr 12, 2026, after the claim went to " in said["basis"] and "EMA took the rest off as contractual (CO-45)" in said["basis"], said["basis"]
    assert "no answer from this payer" not in (said["hint"] or ""), said["hint"]
    assert "press Done" in said["steps"] and "Paid with" not in said["steps"], said["steps"]
    proof = [r for r in states.state_of(det.conn, said["f"], today="2026-05-03")["evidence"] if r.get("date") == "2026-04-12"]
    assert proof and "nothing open" in proof[0]["text"], proof


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("what", ["half of it is open", "before the claim went out", "with the first payer's answer", "a person set it back to do"])
def test_a_visit_not_closed_since_the_claim_went_out_stays_work(tmp_path, kind, monkeypatch, what):
    kw = {"half of it is open": dict(written_off=10), "before the claim went out": dict(written_off=20, off_on=D(2026, 3, 8)),
          "with the first payer's answer": dict(written_off=0, paid_on=D(2026, 4, 12), also=[("CO-45", 20, D(2026, 4, 12), "medicare")]),
          "a person set it back to do": dict(written_off=20)}[what]
    det, listed, _unseen_ = _second_payer_world(tmp_path, kind, monkeypatch, eaf="20.00", contractual=6.66, keep=True, **kw)
    if what.startswith("a person"):
        from tests import ema_fixtures as F
        was, det.conn.row_factory = det.conn.row_factory, __import__("sqlite3").Row
        fid = det.conn.execute("SELECT finding_id FROM findings WHERE signal = 'NO_ANSWER' AND patient_control_number = ?", (F.claim_id(75),)).fetchone()[0]
        for to, at in (("lost", "2026-05-01T15:00:00+00:00"), ("open", "2026-05-02T15:00:00+00:00")):
            actions.apply_status(det.conn, fid, to, None, actor="Owner One", at=at)
        det.conn.commit()
        f = dict(det.conn.execute("SELECT * FROM findings WHERE finding_id = ?", (fid,)).fetchone())
        got = states.state_of(det.conn, f, today="2026-05-03")
        det.conn.row_factory = was
        assert got["work_state"] == "work_now", (got["work_state"], got["rule"], got["state_basis"])
        return
    said = _said(tmp_path, kind, det)
    assert said["state"][0] == "work_now", said


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("sent", ["20260309", "20260428"], ids=["due", "waiting"])
def test_a_claim_to_the_second_payer_never_stands_for_its_ema_claims_own_never_sent_item(tmp_path, kind, monkeypatch, sent):
    """EMA's claim 76 (11102 at $86.66, March 5) has Medicare Test Region as its first payer and Blue Cross as its second,
    and Production of May 1 calls it Invalid: nothing went to Medicare. The 837s show claim 76 sent March 9 to Blue Cross
    as the second payer (or April 28, not due yet); Blue Cross never answered. Two matters, two payers: EMA's claim is
    listed as never sent (fix it and send it to Medicare), and the claim to Blue Cross is listed as never answered on its
    own (or waits for its due day on the waiting view, holding nothing of EMA's claim). EMA's status of its claim
    is the first payer's, never the second payer's claim's, and the second payer's claim never takes EMA's claim from the
    report checks (nor waits for it, nor inherits its work).
    Before: finding the claim to Blue Cross through EMA's claim's second payer gave it EMA's claim's status, so it was
    handed to the never-sent check and absorbed in its item; with the EMA claim marked as the 837 pass's own, a never-sent
    item for the first payer vanished on the real data (UHC Medicare Advantage, $290.38) and was kept only by the
    self-check."""
    from tests import ema_fixtures as F
    from tests.test_ema_wiring import charge
    MED, BCP = F.PAYERS["medicare"], F.PAYERS["bcbs"]
    rows = [charge(F.link_no(76), cpt="11102", amount=86.66, patient=1, svc=D(2026, 3, 5), posted=D(2026, 3, 5), status="Invalid",
                   primary=MED, secondary=BCP)]
    s, lg = _world(tmp_path, kind, monkeypatch, rows)
    send(s, tmp_path, [clm837_second(F.claim_id(76), [("11102", "86.66", "20260305")], BC, "MEMBER000076", paid="0.00", left=None,
                                     who=F.x12_name(1))],
         sent)
    det = Detector(s, run_id="gap", today="2026-05-03")
    det.run()
    assert det.ema_errors == [], det.ema_errors
    lg.close()
    got = {(r["signal"], r["patient_control_number"] or f"link:{r['ema_link']}"): dict(r) for r in s.query(
        "SELECT signal, patient_control_number, ema_link, payer_group, hint, evidence FROM findings WHERE COALESCE(stale,0)=0 "
        "AND signal IN ('NO_ANSWER','REJECTED_PRE_PAYER','NOT_SENT') AND (patient_control_number=? OR ema_link=?)",
        (F.claim_id(76), F.link_no(76)))}
    w = json.loads((s.conn.execute("SELECT value FROM meta WHERE key='feed:waiting_837'").fetchone() or ["{}"])[0])
    waiting = next((r for r in w.get("claims") or [] if r and r[0] == F.claim_id(76)), None)
    s.close()
    mine = [k for k in got if k[1] == F.claim_id(76)]
    theirs = [k for k in got if k[1] == f"link:{F.link_no(76)}"]
    assert len(theirs) == 1 and theirs[0][0] in ("NOT_SENT", "REJECTED_PRE_PAYER"), (
        f"EMA's claim, never sent to its first payer, is on no list of its own: {sorted(got)}")
    if sent == "20260428":
        assert not mine and waiting is not None and len(waiting) == 5, (sorted(got), waiting)
        return
    assert mine == [("NO_ANSWER", F.claim_id(76))], f"the claim to the second payer is not listed as never answered: {sorted(got)}"
    item = got[mine[0]]
    assert item["ema_link"] is None and json.loads(item["evidence"]).get("visit_ema_claim") == F.link_no(76), item
    assert "Invalid" not in (item["hint"] or ""), item
    assert json.loads(item["evidence"]).get("ema_bridge", "").endswith("_secondary"), item["evidence"]


@pytest.mark.parametrize("kind", KINDS)
def test_a_second_payers_claim_the_first_payer_settled_in_full_is_not_listed(tmp_path, kind, monkeypatch):
    """Control: Medicare paid $60 and wrote the other $26.66 off as contractual, so it left the patient nothing, and the
    837 does not say otherwise. Blue Cross owes nothing on the visit: the claim is not listed (counted for the maintainers,
    meta ema:wiring), and not counted with the claims no source can show an answer to (its EMA claim was found)."""
    from tests import ema_fixtures as F
    det, listed, unseen = _second_payer_world(tmp_path, kind, monkeypatch, eaf=None, contractual=26.66, written_off=0)
    assert F.claim_id(75) not in listed, listed.get(F.claim_id(75))
    assert det.ema_counts.get("open_claim_second_nothing_left") == 1, dict(det.ema_counts)
    assert (unseen.get("n") or 0) == 0, unseen


def _patient_paid_world(tmp_path, kind, monkeypatch, pat_paid: float):
    """Claim 75 again: Medicare paid $60 and wrote $6.66 off as contractual (March 6), leaving the patient $20.00; the 837s
    show the claim sent March 9 to Blue Cross as the visit's second payer, AMT*EAF $20.00; Blue Cross never posted anything.
    On March 20 the patient paid `pat_paid` dollars in EMA (Patient Payments, posted on the patient side as EMA posts it,
    joined to the visit's line)."""
    from tests import ema_fixtures as F
    from tests.test_ema_wiring import adj, charge, pay
    MED, BCP = F.PAYERS["medicare"], F.PAYERS["bcbs"]
    both = {"primary": MED, "secondary": BCP}
    v = {"cpt": "11102", "patient": 1, "svc": D(2026, 3, 5)}
    rows = [charge(F.link_no(75), amount=86.66, posted=D(2026, 3, 5), **v, **both),
            pay(F.link_no(75), "PAPER-75A", 60, posted=D(2026, 3, 6), payer=MED, **v, **both),
            adj(F.link_no(75), "CO-45", 6.66, posted=D(2026, 3, 6), contractual=True, payer=MED, **v, **both),
            F.production_row(link=None, pat_paid=pat_paid, posted=D(2026, 3, 20), payer="Patient", **v)]
    s, lg = _world(tmp_path, kind, monkeypatch, rows)
    send(s, tmp_path, [clm837_second(F.claim_id(75), [("11102", "86.66", "20260305")], BC, "MEMBER000075", left="20.00",
                                     who=F.x12_name(1))],
         "20260309")
    got = s.conn.execute("SELECT SUM(pat_paid_joined), SUM(balance), SUM(noncontractual) FROM ema_lines WHERE link = ?",
                         (F.link_no(75),)).fetchone()
    det, listed, unseen = _run(s, lg)
    s.close()
    return tuple(got), det, listed, unseen


@pytest.mark.parametrize("kind", KINDS)
def test_a_second_payers_share_the_patient_paid_is_not_listed_as_never_answered_work(tmp_path, kind, monkeypatch):
    """The patient paid the $20.00 the first payer left (review gapfix-r1-1): EMA's balance is $0 and nothing was written
    off, so the practice holds every dollar of the charge ($60 from Medicare, $6.66 contractual, $20 from the patient). A
    late answer from Blue Cross could only turn into a refund to the patient: nothing is owed to the practice, so the claim
    is not listed (counted for the maintainers, meta ema:wiring), as the rule for a second payer never billed treats the
    same money ('the patient paid the share'). Before: listed as never-answered Work-now work at $20.00 (on the real data
    four claims to a second payer, $393.57, $351.08 of it in Work now)."""
    from tests import ema_fixtures as F
    got, det, listed, unseen = _patient_paid_world(tmp_path, kind, monkeypatch, 20.00)
    assert got == (2000, 0, 0), got          # the patient paid the $20.00; nothing open, nothing written off
    item = listed.get(F.claim_id(75))
    assert item is None, (
        f"listed as never-answered work at ${(item['shortfall_cents'] or 0) / 100:.2f} ({item['work_state']}; evidence "
        f"second_payer_left_cents={json.loads(item['evidence']).get('second_payer_left_cents')}): the patient paid the share "
        "the first payer left, so the second payer owes the practice nothing")
    assert det.ema_counts.get("open_claim_second_patient_paid") == 1, dict(det.ema_counts)
    assert (unseen.get("n") or 0) == 0, unseen


@pytest.mark.parametrize("kind", KINDS)
def test_a_second_payers_claim_left_off_for_the_patients_payment_is_named_retired_on_purpose(tmp_path, kind, monkeypatch):
    """Where this build carries the self-check's hand-off of the items a run stops raising on purpose (Detector.retired,
    from unit replay-fix-2b), the claim to the second payer the patient paid is named there with the counter that holds it,
    so an item listed for it by an earlier release leaves the list with its reason, never kept by the self-check as gone
    without one."""
    from remitwatch.detect import OPEN_837_ID, _fid
    from tests import ema_fixtures as F
    orig = Detector.__init__

    def init(self, *a, **k):
        orig(self, *a, **k)
        self.__dict__.setdefault("retired", {})
    monkeypatch.setattr(Detector, "__init__", init)
    got, det, listed, unseen = _patient_paid_world(tmp_path, kind, monkeypatch, 20.00)
    assert F.claim_id(75) not in listed
    assert det.retired.get(_fid(OPEN_837_ID, F.claim_id(75))) == "open_claim_second_patient_paid", det.retired


@pytest.mark.parametrize("kind", KINDS)
def test_a_second_payers_share_the_patient_paid_in_part_is_listed_at_the_rest(tmp_path, kind, monkeypatch):
    """The patient paid $12.00 of the $20.00 the first payer left, and Blue Cross never answered: $8.00 of the share is
    still owed. The claim is listed at $8.00 (what the first payer left, less what the patient paid), never at the whole
    share the practice already holds part of."""
    from tests import ema_fixtures as F
    got, det, listed, unseen = _patient_paid_world(tmp_path, kind, monkeypatch, 12.00)
    assert got[0] == 1200, got
    item = listed.get(F.claim_id(75))
    assert item is not None, dict(det.ema_counts)
    assert item["shortfall_cents"] == 800, item["shortfall_cents"]
    ev = json.loads(item["evidence"])
    assert ev.get("second_payer_left_cents") == 2000 and ev.get("ema_patient_paid_cents") == 1200, ev


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_whose_payer_is_its_ema_claims_first_payer_is_answered_by_its_postings_whatever_its_837_says(tmp_path, kind,
                                                                                                          monkeypatch):
    """The other side of the guard. EMA's claim 73 has Blue Cross as its FIRST payer (Medicare second), and Blue Cross's $60
    is posted March 12 under it. The 837s show submission 2 of the bill sent March 9 to Blue Cross with SBR01 S (the 837
    calls Blue Cross the second payer; EMA, which posts the answers, calls it the first). The claim's payer is EMA's first
    payer: its postings there are its own, and its payment after the send answers the claim. Not listed, not counted."""
    from tests import ema_fixtures as F
    from tests.test_ema_wiring import charge, pay
    MED, BCP = F.PAYERS["medicare"], F.PAYERS["bcbs"]
    both = {"primary": BCP, "secondary": MED}
    v = {"cpt": "11102", "patient": 1, "svc": D(2026, 3, 5)}
    rows = [charge(F.link_no(73), amount=86.66, posted=D(2026, 3, 5), **v, **both),
            pay(F.link_no(73), "PAPER-73A", 60, posted=D(2026, 3, 12), payer=BCP, **v, **both)]
    ar = [F.ar_row(claim=F.claim_id(73, sub=1), link=F.link_no(73), current=26.66, cpt="11102", svc=D(2026, 3, 5), patient=1,
                   aging=D(2026, 4, 25), primary=BCP, secondary=MED)]
    s, lg = _world(tmp_path, kind, monkeypatch, rows, ar)
    sub2 = F.claim_id(73, sub=2)
    send(s, tmp_path, [clm837_second(sub2, [("11102", "86.66", "20260305")], BC, "MEMBER000073", first=("MEDICARE TEST", "00888"),
                                     who=F.x12_name(1))],
         "20260309")
    det, listed, unseen = _run(s, lg)
    s.close()
    assert sub2 not in listed and sub2 not in [r[0] for r in unseen.get("claims") or []], (
        f"Blue Cross's own payment after the send, as EMA's first payer, does not answer its claim "
        f"({ {k: v for k, v in det.ema_counts.items() if k.startswith('837_')} })")


@pytest.mark.parametrize("kind", KINDS)
def test_one_remainder_is_counted_once_when_the_first_payers_denial_of_it_is_listed_too(tmp_path, kind, monkeypatch):
    """Visit March 5 (11102 at $86.66): EMA's claim 73 has Medicare Test Region first and Blue Cross second. Medicare paid
    $60 (March 6); the 837s show submission 2 of the bill sent March 9 to Blue Cross as the second payer (Medicare left
    $26.66); on April 12 EMA shows a CO-206 of $26.66 under Medicare's name, a denial only EMA saw, so the first payer's
    denial is listed (EMA_DENIED) beside the second payer's never-answered claim. Both are about the one $26.66 the first
    payer left: the Work-now money counts it once. The denial keeps its dollars; the claim to Blue Cross stays listed (Blue
    Cross never answered) with what is left after the denial, and says where the rest is (review gapfix-r1-4: on the real
    data a $251.79 remainder was counted twice in Work now, once on each item)."""
    from tests import ema_fixtures as F
    from tests.test_ema_wiring import adj, charge, pay
    MED, BCP = F.PAYERS["medicare"], F.PAYERS["bcbs"]
    both = {"primary": MED, "secondary": BCP}
    v = {"cpt": "11102", "patient": 1, "svc": D(2026, 3, 5)}
    rows = [charge(F.link_no(73), amount=86.66, posted=D(2026, 3, 5), **v, **both),
            pay(F.link_no(73), "PAPER-73A", 60, posted=D(2026, 3, 6), payer=MED, **v, **both),
            adj(F.link_no(73), "CO-206", 26.66, posted=D(2026, 4, 12), payer=MED, **v, **both)]
    ar = [F.ar_row(claim=F.claim_id(73, sub=1), link=F.link_no(73), coverage="Secondary", current=26.66, cpt="11102",
                   svc=D(2026, 3, 5), patient=1, aging=D(2026, 4, 25), primary=MED, secondary=BCP)]
    s, lg = _world(tmp_path, kind, monkeypatch, rows, ar)
    sub2 = F.claim_id(73, sub=2)
    send(s, tmp_path, [clm837_second(sub2, [("11102", "86.66", "20260305")], BC, "MEMBER000073", who=F.x12_name(1))], "20260309")
    det, listed, unseen = _run(s, lg)
    denial = [dict(r) for r in s.query("SELECT finding_id, shortfall_cents FROM findings WHERE signal='EMA_DENIED' "
                                       "AND ema_link=? AND COALESCE(stale,0)=0", (F.link_no(73),))]
    s.close()
    assert sub2 in listed and len(denial) == 1, (sorted(listed), denial)
    mine = listed[sub2]
    total = (mine["shortfall_cents"] or 0) + (denial[0]["shortfall_cents"] or 0)
    assert (mine["shortfall_cents"] or 0) == max(0, 2666 - (denial[0]["shortfall_cents"] or 0)), (
        f"the $26.66 the first payer left is counted twice: ${(mine['shortfall_cents'] or 0) / 100:.2f} on the claim to Blue Cross "
        f"and ${(denial[0]['shortfall_cents'] or 0) / 100:.2f} on Medicare's denial (${total / 100:.2f} in Work now)")
    ev = json.loads(mine["evidence"])
    assert [x["finding_id"] for x in ev.get("remainder_also_on") or []] == [denial[0]["finding_id"]], ev
    assert "counted there" in (mine["hint"] or ""), mine["hint"]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("left", ["60.00", None], ids=["the_837_says_the_share", "ema_says_the_share"])
@pytest.mark.parametrize("cut,off", [(2, False), (20, False), (20, True), (64, False)],
                         ids=["a_small_cut", "a_cut", "the_share_written_off", "a_cut_larger_than_the_share"])
def test_a_small_cut_of_the_first_payer_takes_nothing_off_the_second_payers_share(tmp_path, kind, monkeypatch, left, cut, off):
    """Visit March 5 (11102 at $160.00): Medicare paid $30.00, wrote down its price, refused `cut` dollars (CO-16) and left
    $60.00, which EMA still holds open (or the practice wrote off with no answer: `off`); the bill went to Blue Cross as the
    second payer on March 9 and Blue Cross never answered. The refused dollars and the share are two sums of money: Medicare's
    denial asks for the cut alone, and the claim to Blue Cross for all $60.00. Before, the denial asked for the share too and
    the claim to Blue Cross for nothing; then the cut was taken off the share (finding S4 of the review of the small
    amounts). A cut larger than the share put the claim to Blue Cross away under it, as if they were one sum."""
    from tests import ema_fixtures as F
    from tests.test_ema_wiring import adj, charge, pay
    MED, BCP = F.PAYERS["medicare"], F.PAYERS["bcbs"]
    both = {"primary": MED, "secondary": BCP}
    v = {"cpt": "11102", "patient": 1, "svc": D(2026, 3, 5)}
    rows = [charge(F.link_no(73), amount=160, posted=D(2026, 3, 5), **v, **both),
            pay(F.link_no(73), "PAPER-73A", 30, posted=D(2026, 3, 6), payer=MED, **v, **both),
            adj(F.link_no(73), "CO-45", 70 - cut, posted=D(2026, 3, 6), payer=MED, contractual=True, **v, **both),
            adj(F.link_no(73), "CO-16", cut, posted=D(2026, 3, 6), payer=MED, **v, **both)]
    if off:
        rows.append(adj(F.link_no(73), "PR-2", 60, posted=D(2026, 4, 12), payer=MED, **v, **both))
    ar = [] if off else [F.ar_row(claim=F.claim_id(73, sub=1), link=F.link_no(73), coverage="Secondary", current=60, cpt="11102",
                                  svc=D(2026, 3, 5), patient=1, aging=D(2026, 4, 25), primary=MED, secondary=BCP)]
    s, lg = _world(tmp_path, kind, monkeypatch, rows, ar)
    sub2 = F.claim_id(73, sub=2)
    send(s, tmp_path, [clm837_second(sub2, [("11102", "160.00", "20260305")], BC, "MEMBER000073", paid="30.00", left=left,
                                     who=F.x12_name(1))], "20260309")
    det, listed, unseen = _run(s, lg)
    denial = [dict(r) for r in s.query("SELECT finding_id, shortfall_cents FROM findings WHERE signal='EMA_DENIED' "
                                       "AND ema_link=? AND COALESCE(stale,0)=0", (F.link_no(73),))]
    s.close()
    assert sub2 in listed and [d["shortfall_cents"] for d in denial] == [cut * 100], (sorted(listed), denial)
    # (where EMA alone says what was left, its figure holds the refused part too, posted as no price: that part is the denial's)
    ev = json.loads(listed[sub2]["evidence"])
    assert (listed[sub2]["shortfall_cents"], listed[sub2]["work_state"]) == (6_000, "work_now"), listed[sub2]
    assert [x["cents"] for x in ev.get("remainder_also_on") or []] == ([] if left else [cut * 100]), ev


@pytest.mark.parametrize("kind", KINDS)
def test_a_denial_of_one_service_takes_nothing_off_the_second_payers_share_of_another(tmp_path, kind, monkeypatch):
    """The same visit with a second service: Medicare paid $30.00 for the 11102 and left $60.00 of it, and refused the whole
    99213 ($100.00, CO-16). Blue Cross, the second payer, never answered the claim for both. Its $60.00 is of the 11102, the
    denial's $45.00 (what the plans pay for it) of the 99213: neither is taken off the other. Before, the claim to Blue Cross was
    left at $15.00."""
    from tests import ema_fixtures as F
    from tests.test_ema_wiring import adj, charge, pay
    MED, BCP = F.PAYERS["medicare"], F.PAYERS["bcbs"]
    both = {"primary": MED, "secondary": BCP, "patient": 1, "svc": D(2026, 3, 5)}
    rows = [charge(F.link_no(73), amount=150, posted=D(2026, 3, 5), cpt="11102", **both),
            pay(F.link_no(73), "PAPER-73A", 30, posted=D(2026, 3, 6), payer=MED, cpt="11102", **both),
            adj(F.link_no(73), "CO-45", 60, posted=D(2026, 3, 6), payer=MED, cpt="11102", contractual=True, **both),
            charge(F.link_no(73), amount=100, posted=D(2026, 3, 5), cpt="99213", **both),
            adj(F.link_no(73), "CO-16", 100, posted=D(2026, 3, 6), payer=MED, cpt="99213", **both)]
    ar = [F.ar_row(claim=F.claim_id(73, sub=1), link=F.link_no(73), coverage="Secondary", current=60, cpt="11102",
                   svc=D(2026, 3, 5), patient=1, aging=D(2026, 4, 25), primary=MED, secondary=BCP)]
    s, lg = _world(tmp_path, kind, monkeypatch, rows, ar)
    sub2 = F.claim_id(73, sub=2)
    send(s, tmp_path, [clm837_second(sub2, [("11102", "150.00", "20260305"), ("99213", "100.00", "20260305")], BC, "MEMBER000073",
                                     paid="30.00", left="60.00", who=F.x12_name(1))], "20260309")
    det, listed, unseen = _run(s, lg)
    denial = [dict(r) for r in s.query("SELECT finding_id, shortfall_cents FROM findings WHERE signal='EMA_DENIED' "
                                       "AND ema_link=? AND COALESCE(stale,0)=0", (F.link_no(73),))]
    s.close()
    assert sub2 in listed and [d["shortfall_cents"] for d in denial] == [4_500], (sorted(listed), denial)
    assert listed[sub2]["shortfall_cents"] == 6_000, listed[sub2]


def _second_share(tmp_path, kind, monkeypatch, on_ar=True, before_sent=None):
    """Medicare paid $30.00 of an 11102 on paper on March 6 and left $60.00; the bill went to Blue Cross, the visit's second payer,
    on March 9 and nobody answered it. `before_sent`: what happens before the 837s are read, a function of the store. Returns the
    store, its ledger and the claim id of the second bill."""
    from tests import ema_fixtures as F
    from tests.test_ema_wiring import adj, charge, pay
    MED, BCP = F.PAYERS["medicare"], F.PAYERS["bcbs"]
    both = {"primary": MED, "secondary": BCP}
    v = {"cpt": "11102", "patient": 1, "svc": D(2026, 3, 5)}
    rows = [charge(F.link_no(73), amount=150, posted=D(2026, 3, 5), **v, **both),
            pay(F.link_no(73), "PAPER-73A", 30, posted=D(2026, 3, 6), payer=MED, **v, **both),
            adj(F.link_no(73), "CO-45", 60, posted=D(2026, 3, 6), payer=MED, contractual=True, **v, **both)]
    ar = [F.ar_row(claim=F.claim_id(73, sub=1), link=F.link_no(73), coverage="Secondary", current=60, cpt="11102",
                   svc=D(2026, 3, 5), patient=1, aging=D(2026, 4, 25), primary=MED, secondary=BCP)] if on_ar else []
    s, lg = _world(tmp_path, kind, monkeypatch, rows, ar)
    if before_sent:
        before_sent(s)
    sub2 = F.claim_id(73, sub=2)
    send(s, tmp_path, [clm837_second(sub2, [("11102", "150.00", "20260305")], BC, "MEMBER000073", paid="30.00", left="60.00",
                                     who=F.x12_name(1))], "20260309")
    return s, lg, sub2


def _share_items(s, sub2) -> tuple[dict, dict]:
    """The claim nobody answered, and the bill to the same payer."""
    from tests import ema_fixtures as F
    got = {r["signal"]: dict(r) for r in s.query("SELECT signal, finding_id, work_state, state_rule, shortfall_cents, state_basis, status FROM findings "
                                                 "WHERE signal IN ('NO_ANSWER', 'SECONDARY_NOT_BILLED') AND COALESCE(stale, 0) = 0 "
                                                 "AND (ema_link = ? OR patient_control_number = ?)", (F.link_no(73), sub2))}
    return got["NO_ANSWER"], got["SECONDARY_NOT_BILLED"]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("on_ar", [True, False], ids=["on_the_ar", "not_on_the_ar"])
@pytest.mark.parametrize("person", [False, True], ids=["nobody_worked_it", "a_person_billed_it"])
def test_a_claim_sent_to_the_second_payer_and_the_bill_to_it_are_one_item(tmp_path, kind, monkeypatch, on_ar, person):
    """Medicare paid $30.00 of the 11102 on paper and left $60.00; the bill went to Blue Cross, the second payer, on March 9 and Blue
    Cross never answered. The $60.00 was on two items in Work now: the claim nobody answered, and a bill to send to Blue Cross
    (which said to bill it, where the A/R does not name the claim). The claim that was sent carries the work and the money; the
    other waits under it. An item a person worked is never put away: then the claim waits under that one."""
    from remitwatch import actions

    def billed(s):
        # listed first with no 837 on file, and a person billed it; the 837s come after
        Detector(s, run_id="one", today="2026-05-02").run()
        (bill,) = s.query("SELECT finding_id FROM findings WHERE signal = 'SECONDARY_NOT_BILLED' AND COALESCE(stale, 0) = 0")
        assert actions.apply_status(s.conn, bill["finding_id"], "in_progress", "billed it", None, "Biller One", at="2026-05-02T15:00:00+00:00")
        s.conn.commit()
    s, lg, sub2 = _second_share(tmp_path, kind, monkeypatch, on_ar, billed if person else None)
    _run(s, lg)
    claim, bill = _share_items(s, sub2)
    s.close()
    away, kept = (claim, bill) if person else (bill, claim)
    assert (away["work_state"], away["state_rule"], kept["state_rule"] != "listed_under", kept["shortfall_cents"]) == (
        "waiting", "listed_under", True, 6_000), (claim, bill)
    assert kept["finding_id"] in away["state_basis"] and "denial" not in away["state_basis"], away
    assert person or kept["work_state"] == "work_now", kept


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("status,words", [("dismissed", "let go there"), ("resolved", "marked paid or done there")], ids=["let_go", "paid"])
def test_the_bill_is_no_new_work_once_a_person_decided_on_the_claim(tmp_path, kind, monkeypatch, status, words):
    """A biller let the never-answered claim go, or marked it paid. The bill of the same $60.00, which had waited under it, came into
    Work now on the next run as if it were new. The decision covers the share: the bill waits under it, and says so. When the
    biller takes the decision back, the claim is in Work now again and the bill waits under it as before."""
    from remitwatch import actions
    s, lg, sub2 = _second_share(tmp_path, kind, monkeypatch)
    _run(s, lg)
    claim = _share_items(s, sub2)[0]
    for n, (to, state) in enumerate([(status, "decided"), ("open", "work_now")]):
        assert actions.apply_status(s.conn, claim["finding_id"], to, "not worth more calls", 6_000 if to == "resolved" else None, "Biller One",
                                    at=f"2026-05-0{4 + n}T15:00:00+00:00")
        s.conn.commit()
        _run(s, today=f"2026-05-0{5 + n}")
        now, bill = _share_items(s, sub2)
        assert (bill["work_state"], bill["state_rule"], claim["finding_id"] in bill["state_basis"]) == ("waiting", "listed_under", True), bill
        assert (words in bill["state_basis"]) == (state == "decided") and (now["work_state"] == "work_now") == (state == "work_now"), (now, bill)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("after", ["payment", "write_off"])
def test_the_first_payers_posting_never_answers_a_second_payers_claim_found_by_its_bill(tmp_path, kind, monkeypatch, after):
    """The guard of G6 when the claim's EMA claim is found by its bill rather than its content (review gapfix-r2-4). Visit
    March 5 (11102 at $86.66): EMA's claim 73 has Medicare Test Region as its first payer and Blue Cross as its second; the
    A/R pairs the first payer's claim (submission 1 of the bill) with EMA claim 73. The 837s show submission 2 of the same
    bill sent March 9 to Blue Cross as the SECOND payer (SBR01 S; Medicare paid $60 and left $26.66). After that send only
    Medicare's name is on EMA's claim: 'payment', Medicare's $60 posted March 12 (its ERA posted three days late);
    'write_off', Medicare's $60 posted March 6 and the practice's CO-206 write-off of the $26.66 posted April 12 under
    Medicare's name (the real-data pattern: write-offs under the first payer's name 31 days after the send, nothing from
    the second payer). Blue Cross never posted anything: the claim is listed or counted, never dropped as answered.
    Before: the bill bridge handed submission 2 EMA claim 73 as its own, with no second-payer mark, so Medicare's posting
    answered the claim to Blue Cross and it left every list and count (counted only as 837_answered_in_ema)."""
    from tests import ema_fixtures as F
    from tests.test_ema_wiring import adj, charge, pay
    MED, BCP = F.PAYERS["medicare"], F.PAYERS["bcbs"]
    both = {"primary": MED, "secondary": BCP}
    v = {"cpt": "11102", "patient": 1, "svc": D(2026, 3, 5)}
    rows = [charge(F.link_no(73), amount=86.66, posted=D(2026, 3, 5), **v, **both)]
    if after == "payment":
        rows.append(pay(F.link_no(73), "PAPER-73A", 60, posted=D(2026, 3, 12), payer=MED, **v, **both))
    else:
        rows += [pay(F.link_no(73), "PAPER-73A", 60, posted=D(2026, 3, 6), payer=MED, **v, **both),
                 adj(F.link_no(73), "CO-206", 26.66, posted=D(2026, 4, 12), payer=MED, **v, **both)]
    ar = [F.ar_row(claim=F.claim_id(73, sub=1), link=F.link_no(73), coverage="Secondary", current=26.66, cpt="11102",
                   svc=D(2026, 3, 5), patient=1, aging=D(2026, 4, 25), primary=MED, secondary=BCP)]
    s, lg = _world(tmp_path, kind, monkeypatch, rows, ar)
    sub2 = F.claim_id(73, sub=2)
    send(s, tmp_path, [clm837_second(sub2, [("11102", "86.66", "20260305")], BC, "MEMBER000073", who=F.x12_name(1))], "20260309")
    det, listed, unseen = _run(s, lg)
    counted = [r[0] for r in unseen.get("claims") or []]
    assert sub2 in listed or sub2 in counted, (
        f"the claim to the second payer was dropped as answered (counts: "
        f"{ {k: v for k, v in det.ema_counts.items() if k.startswith('837_')} }): the only posting after its send is the "
        "FIRST payer's")
    if sub2 in listed:
        item = listed[sub2]
        assert item["ema_link"] is None and json.loads(item["evidence"]).get("visit_ema_claim") == F.link_no(73), item
        # worth what Medicare left ($26.66); after the write-off, the CO-206 is listed apart as Medicare's denial only EMA
        # saw, and the remainder is counted there once (the next test)
        assert (0 < (item["shortfall_cents"] or 0) <= 2666) if after == "payment" else (item["shortfall_cents"] or 0) <= 2666, (
            item["shortfall_cents"])
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_small_plan_that_never_sends_eras_is_judged_by_its_nearest_claims(tmp_path, kind):
    """A small plan (payer id SP001) sent no ERA for any of its twelve claims, two a month from January to June: around any
    one send fewer than ten of its claims fall within 90 days, so its ten claims sent nearest each claim's own send decide,
    and none got an 835: its claims are counted with the claims no source can check, never listed as never answered. (On
    the real data, judging such plans by the 180 days alone listed 104 old claims of small plans as never answered, and
    let 15 others go, until the nearest claims decided.)"""
    from tests.test_837_sends import _chased, _remits, _visits
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, _visits(), "20261110")
    claims = []
    for m in range(1, 7):
        for k in range(2):
            claims.append((f"CB0000S{m}{k}C017", f"2026{m:02d}{10 + k:02d}"))
    for cid, day in claims:
        send(s, tmp_path, [clm837(cid, [("99214", "100.00", day)], payer=("SMALL PLAN", "SP001"), member=f"S{cid[7:9]}000")], day)
    found = _chased(s, "sp", today="2026-11-12")
    assert not {c for c, _d in claims} & set(found), sorted(set(found) & {c for c, _d in claims})
    no_era = json.loads((s.conn.execute("SELECT value FROM meta WHERE key='feed:no_era_837'").fetchone() or ["[]"])[0])
    sp = [p for p in no_era if p.get("payer_id") == "SP001"]
    assert len(sp) == 1 and sp[0]["unchecked"] == 12, no_era
    s.close()


# ------------------------------------------------------------------------------------------ the house rules on this code
# the functions the never-answered gap's unit added (detect, insights, api_ema, ema_checks): every except block logs
# through runlog.caught or raises (CLAUDE.md, Never: catch an exception without logging it), as tests/test_fx_837.py checks
# for the 837 pass (review gapfix-r2-9). archive._held_bills is left out: its one silent block was there before the unit.
GAP_FUNCTIONS = {
    "remitwatch/detect.py": ("_item_links", "_waiting_claim", "_waiting_ema_claims", "_note_waiting_report", "_ar_held_open",
                             "_count_unseen", "_ema_reports_from", "_finish_unseen", "_same_group", "_unseen_ema_lines",
                             "_listed_before", "_left_unsent", "_second_remainder_once", "sent_after_decision", "none_answered",
                             "visit_of"),
    "remitwatch/insights.py": ("_d", "unseen_summary", "_unseen_837", "_usd_words"),
    "remitwatch/api_ema.py": ("_unseen_rows", "unseen", "_unseen_csv_rows", "unseen_csv"),
    "remitwatch/ema_checks.py": ("_second_group",),
}


def test_every_except_block_the_gap_fix_added_logs_through_runlog_caught():
    import ast
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def logs(h: ast.ExceptHandler) -> bool:
        return any((isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "caught"
                    and isinstance(n.func.value, ast.Name) and n.func.value.id == "runlog") or isinstance(n, ast.Raise)
                   for st in h.body for n in ast.walk(st))
    silent, seen = [], set()
    for rel, names in GAP_FUNCTIONS.items():
        with open(os.path.join(root, rel), encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        for fn in ast.walk(tree):
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.name in names:
                seen.add((rel, fn.name))
                for h in ast.walk(fn):
                    if isinstance(h, ast.ExceptHandler) and not logs(h):
                        silent.append(f"{rel}:{h.lineno} {fn.name}")
    assert len(seen) == sum(len(v) for v in GAP_FUNCTIONS.values()), sorted(seen)
    assert not silent, "except blocks with no runlog.caught: " + "; ".join(sorted(set(silent)))
