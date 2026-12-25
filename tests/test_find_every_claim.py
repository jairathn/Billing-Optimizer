"""
"Find a claim" finds every claim RemitWatch holds (25 Dec 2026): one an insurer answered, one sent and never answered, one
only EMA knows; and a row EMA's postings made, which names no claim, shows the claim number the claim file gives. Before,
the box read the remittances and the weekly exports alone: of the claims the practice was asked to work that week, about 100
were "not found", among them every claim nobody had answered. Everything here is invented.
"""
from __future__ import annotations

import csv
import io
import json
import sqlite3
from urllib.parse import quote

import pytest

from remitwatch import claim_numbers as cn
from remitwatch import ema_reports, x12_837
from tests.test_features import build_store, claim, clean_visits, svc
from tests.test_runlog import make_store

PW = "a-long-site-passphrase-1"
DAY = "2026-09-14"
SENT, POSTED, AR, TWIN_A, TWIN_B, OTHERS = ("CB0000951C017", "CB0000952C017", "CB0000953C017", "CB0000954C017", "CB0000955C017", "CB0000956C017")
CENTER = "FCB0000958C017"


def send(conn, pcn, person, lines, *, last="NOBODY", first="HAS", day=DAY, sent="2026-09-16", member="WMEM000999", payer="TESTGAP HEALTH"):
    """One claim as the claim file (837) holds it: who it is for (their keyed name and birth date too) and its lines."""
    key = f"k-{pcn}-{sent}"
    conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, total_charge_cents, payer_name, service_date, "
                 "line_count, payer_resp, patient_last, patient_first, subscriber_id, person_key) VALUES (?,?,?,?,?,?,?,'P',?,?,?,?)",
                 (key, pcn, sent, sum(c for _x, c in lines), payer, day, len(lines), last, first, member, person))
    for i, (code, cents) in enumerate(lines, 1):
        conn.execute("INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code, modifiers, charge_cents, "
                     "units, service_date) VALUES (?,?,?,?,?,'',?,1,?)", (f"{key}-{i}", key, pcn, i, code, cents, day))


def posted(conn, link, person, lines, day=DAY, claim_id=None):
    """The same visit as EMA's Production report holds it: its own visit number (link), the patient keyed the same way."""
    for code, cents in lines:
        conn.execute("INSERT INTO ema_lines (link, svc, cpt, person, charges, balance, claim_id, bill) VALUES (?,?,?,?,?,?,?,?)",
                     (link, day, code, person, cents, cents, claim_id, claim_id[:9] if claim_id else None))


def claims_nobody_answered(conn):
    x12_837.ensure_schema(conn)
    ema_reports.ensure_schema(conn)
    visit = [("99213", 14100), ("11102", 23100)]
    send(conn, SENT, 951, visit, last="UNANSWERED", first="ALPHA", member="WMEM000951")
    send(conn, POSTED, 952, visit, last="POSTEDONLY", first="BRAVO", member="WMEM000952")
    posted(conn, 7952, 952, visit)
    conn.execute("INSERT INTO ema_ar (file_id, row_no, as_of, claim_id, bill, link, svc, cpt, balance_cents, patient_name, initials) "
                 "VALUES ('f1', 1, '2026-11-20', ?, ?, 7953, ?, '17110', 21000, 'Arrow, Charlie', 'CA')", (AR, AR[:9], DAY))
    # one patient, one day, the same services on two claims: which one EMA's row is cannot be said
    send(conn, TWIN_A, 954, visit)
    send(conn, TWIN_B, 954, visit)
    posted(conn, 7954, 954, visit)
    # the only claim that holds these services is another visit's in EMA (its payment tied it): never this row's
    send(conn, OTHERS, 956, visit)
    posted(conn, 7956, 956, visit)
    conn.execute("INSERT INTO ema_link_map (link, bill, claim_id, method, conflict) VALUES (7957, ?, ?, 'payment', 0)", (OTHERS[:9], OTHERS))
    # the surgery center's own claim (EMA puts an F before the number): in EMA's reports alone, sent twice
    for i, no in enumerate((CENTER, CENTER[:10] + "C024"), 2):
        conn.execute("INSERT INTO ema_ar (file_id, row_no, as_of, claim_id, bill, link, svc, cpt, balance_cents, patient_name, initials) "
                     "VALUES ('f1', ?, '2026-11-20', ?, ?, 7958, ?, '14060', 90000, 'Center, Echo', 'EC')", (i, no, no[:10], DAY))
    posted(conn, 7958, 958, [("14060", 90000)])
    conn.execute("UPDATE ema_lines SET bill=?, claim_id=? WHERE link=7958", (CENTER[:10], CENTER))
    conn.commit()


@pytest.fixture(params=["file", "compact"])
def conn(request, tmp_path):
    store = make_store(request.param, tmp_path)
    claims_nobody_answered(store.conn)
    yield store.conn
    store.close()


def test_the_claim_file_gives_a_posted_row_its_claim_number_and_never_guesses(conn):
    got = cn.by_link(conn, [7952, 7953, 7954, 7956, 7999, None, "x"])
    assert got == {7952: POSTED, 7953: AR}, got
    # some of its lines on one claim alone name it too (EMA split a line, or added one after the send); lines of two claims do not
    conn.execute("UPDATE ema_lines SET charges=9900 WHERE link=7952 AND cpt='11102'")
    assert cn.by_link(conn, [7952]) == {7952: POSTED}
    send(conn, "CB0000958C017", 952, [("11102", 9900)])
    assert cn.by_link(conn, [7952]) == {}
    # a second send of the same bill is the same claim: the first submission's number
    send(conn, "CB0000951C024", 951, [("99213", 14100), ("11102", 23100)], sent="2026-10-20", payer="TESTCARE LIFE")
    posted(conn, 7951, 951, [("99213", 14100), ("11102", 23100)])
    assert cn.by_link(conn, [7951]) == {7951: SENT}
    assert cn.sent(conn, SENT[:9]) == {"claim_id": SENT, "payer": "TESTGAP HEALTH", "on": "2026-09-16"}
    # the claim that holds the whole visit is the one, beside another claim of that day that holds a part of it
    send(conn, "CB0000959C017", 951, [("99213", 14100)], sent="2026-09-15")
    assert cn.by_link(conn, [7951]) == {7951: SENT}


def test_where_emas_own_reports_disagree_no_number_is_said(conn):
    """EMA's payments tie a visit to two claims (conflict), or its A/R names two: the claim file is not asked to settle it."""
    visit = [("99213", 14100)]
    for n, (link, person) in enumerate(((7961, 961), (7962, 962)), 1):
        posted(conn, link, person, visit)
        send(conn, f"CB000096{n}C017", person, visit)
    assert cn.by_link(conn, [7961, 7962]) == {7961: "CB0000961C017", 7962: "CB0000962C017"}
    conn.execute("INSERT INTO ema_link_map (link, bill, claim_id, method, conflict) VALUES (7961, 'CB0000961', 'CB0000961C017', 'payment', 1)")
    for i, no in enumerate(("CB0000962C017", "CB0000963C017"), 11):
        conn.execute("INSERT INTO ema_ar (file_id, row_no, as_of, claim_id, bill, link, svc, cpt) VALUES ('f1', ?, '2026-11-20', ?, ?, 7962, ?, '99213')",
                     (i, no, no[:9], DAY))
    assert cn.by_link(conn, [7961, 7962]) == {}
    assert cn.links_of(conn, "CB0000961") == set(), "its items are not the claim's to list either"
    # two submissions of one bill are one claim
    conn.execute("UPDATE ema_ar SET claim_id='CB0000962C024', bill='CB0000962' WHERE claim_id='CB0000963C017'")
    assert cn.by_link(conn, [7962]) == {7962: "CB0000962C017"}


def tie(conn, table, link, claim_id, conflict=0):
    """EMA's own word that a visit is a claim's, in one of the places that hold it."""
    if table == "ema_lines":
        posted(conn, link, link, [("17110", 100)], claim_id=claim_id)
    elif table == "ema_ar":
        n = conn.execute("SELECT COALESCE(MAX(row_no), 0) + 1 FROM ema_ar").fetchone()[0]
        conn.execute("INSERT INTO ema_ar (file_id, row_no, as_of, claim_id, bill, link, svc, cpt, patient_name) VALUES ('f1', ?, '2026-11-20', ?, ?, ?, ?, "
                     "'99213', 'Twice, Foxtrot')", (n, claim_id, claim_id[:9], link, DAY))
    elif table == "ema_claim_links":
        conn.execute("INSERT INTO ema_claim_links (claim_id, link, bill, first_seen, last_seen) VALUES (?,?,?,'2026-09-01','2026-10-01')",
                     (claim_id, link, claim_id[:9]))
    else:
        conn.execute("INSERT OR REPLACE INTO ema_link_map (link, bill, claim_id, method, conflict) VALUES (?,?,?,'payment',?)",
                     (link, claim_id[:9], claim_id, conflict))


def test_one_claim_is_never_given_to_two_visits(conn):
    """The patient's second visit that day, with the same service at the same charge, whose claim never came in a claim file:
    the claim on file is one of the two visits', and nobody can say whose."""
    one, number = [("17110", 21000)], "CB0000970C017"
    send(conn, number, 970, one)
    posted(conn, 7970, 970, one)
    assert cn.by_link(conn, [7970]) == {7970: number} and cn.links_of(conn, number[:9]) == {7970}
    posted(conn, 7971, 970, one)
    assert cn.by_link(conn, [7970, 7971]) == {} and cn.by_link(conn, [7970]) == {} and cn.links_of(conn, number[:9]) == set()
    # EMA ties the second to a claim of its own: the first is the only one left; tied to several, it may be this claim's too
    tie(conn, "ema_link_map", 7971, "CB0000971C017")
    assert cn.by_link(conn, [7970, 7971]) == {7970: number, 7971: "CB0000971C017"} and cn.links_of(conn, number[:9]) == {7970}
    tie(conn, "ema_link_map", 7971, "CB0000971C017", conflict=1)
    assert cn.by_link(conn, [7970, 7971]) == {}


def test_the_visit_that_holds_more_of_the_claim_is_its_visit(conn):
    """A second visit that day holds one of the claim's three services (a lab's reading billed apart): the claim is not its."""
    three, number = [("99213", 14100), ("11102", 23100), ("88305", 9000)], "CB0000972C017"
    send(conn, number, 972, three)
    posted(conn, 7972, 972, three)
    posted(conn, 7973, 972, [("88305", 9000)])
    assert cn.by_link(conn, [7972, 7973]) == {7972: number} and cn.links_of(conn, number[:9]) == {7972}
    # a third with the same three services, one of them at another charge: two of the claim's lines, against all three
    posted(conn, 7974, 972, [("99213", 14100), ("11102", 46200), ("88305", 9000)])
    assert cn.by_link(conn, [7972, 7973, 7974]) == {7972: number} and cn.links_of(conn, number[:9]) == {7972}


def test_a_claim_with_a_service_the_visit_does_not_have_is_another_visits(conn):
    """The visit's own claim is in a claim file that never came, and another claim of that day holds one of its lines, or all of
    them, with a service the visit never had."""
    posted(conn, 7975, 975, [("99213", 14100), ("11102", 23100), ("88305", 9000)])
    send(conn, "CB0000975C017", 975, [("88305", 9000), ("17000", 12000)])
    posted(conn, 7976, 976, [("88305", 9000)])
    send(conn, "CB0000976C017", 976, [("88305", 9000), ("17000", 12000)])
    assert cn.by_link(conn, [7975, 7976]) == {}
    # sent again without that service, the claim is the visit's: its first submission's number names it
    send(conn, "CB0000976C018", 976, [("88305", 9000)], sent="2026-10-01")
    assert cn.by_link(conn, [7976]) == {7976: "CB0000976C017"}


def test_the_surgery_centers_claim_and_the_doctors_are_told_apart(conn):
    """Both bill the same day, code and charge, each for a visit of its own in EMA (the center's lines are marked): the center's
    claim (F before the number) is never the doctor's visit, nor the doctor's claim the center's."""
    one = [("14060", 90000)]
    posted(conn, 7977, 977, one)
    posted(conn, 7978, 977, one)
    conn.execute("UPDATE ema_lines SET facility=1 WHERE link=7978")
    send(conn, "FCB0000977C017", 977, one)
    assert cn.by_link(conn, [7977, 7978]) == {7978: "FCB0000977C017"}
    send(conn, "CB0000977C017", 977, one)
    assert cn.by_link(conn, [7977, 7978]) == {7977: "CB0000977C017", 7978: "FCB0000977C017"}
    assert cn.links_of(conn, "CB0000977") == {7977} and cn.links_of(conn, "FCB0000977") == {7978}


@pytest.mark.parametrize("table", ["ema_link_map", "ema_ar", "ema_lines", "ema_claim_links"])
def test_a_claim_ema_gives_another_visit_is_never_this_ones(conn, table):
    number = "CB0000980C017"
    send(conn, number, 980, [("99213", 14100)])
    posted(conn, 7980, 980, [("99213", 14100)])
    assert cn.by_link(conn, [7980]) == {7980: number}
    tie(conn, table, 7981, number)
    assert cn.by_link(conn, [7980]) == {}, table
    assert cn.links_of(conn, number[:9]) == {7981}, table


def test_a_visit_number_that_is_no_number_is_no_visit(conn):
    assert [cn.visit_no(x) for x in (7, "7", " 7 ", -7, 7.0, None, "", "X7", "7.5", True, b"7")] == [7, 7, 7, -7, 7, None, None, None, None, None, None]
    assert [cn.visit_no(x) for x in (7999.5, float("inf"), float("-inf"), float("nan"))] == [None] * 4
    conn.execute("INSERT INTO ema_ar (file_id, row_no, as_of, claim_id, bill, link, svc, cpt) VALUES ('f1', 60, '2026-11-20', ?, ?, 'X7953', ?, '99213')",
                 (AR, AR[:9], DAY))
    assert cn.links_of(conn, AR[:9]) == {7953} and cn.by_link(conn, ["X7953", "7953", ""]) == {7953: AR}


def test_a_whole_claim_number_is_told_from_any_other_text():
    for text in (SENT, SENT[:9], CENTER, CENTER[:10], "CB0000951C0", "CB00009512C017"):
        assert cn.shaped(text), text
    for text in ("", None, "W55500300", "WMEM000951", "CB000095", "ORCHARD", "WILLOWBROOK", "5500300", "CB0000951C0177", "CB0000951 OR 1=1"):
        assert not cn.shaped(text), text


def test_a_number_is_found_wherever_it_is_held(conn):
    assert cn.starting_with(conn, "CB000095") == [SENT, POSTED, AR, TWIN_A, TWIN_B, OTHERS]
    assert cn.of_bill(conn, SENT[:9]) == [SENT] and cn.of_bill(conn, "CB0000999") == []
    assert cn.links_of(conn, POSTED[:9]) == {7952} and cn.links_of(conn, AR[:9]) == {7953}
    assert cn.links_of(conn, TWIN_A[:9]) == set() and cn.links_of(conn, OTHERS[:9]) == {7957}


def test_the_surgery_centers_own_claim_is_one_bill(site):
    """EMA numbers it F and the usual number. Its two submissions were two bills to the page, and typing the bill gave a row
    for the bill and one for each submission."""
    for typed in (CENTER[:10], CENTER, CENTER[:10] + "C024", CENTER.lower()):
        r = site.find(typed)
        assert [(x["bill"], x["claim_ids"]) for x in r["items"]] == [(CENTER[:10], [CENTER, CENTER[:10] + "C024"])], (typed, r)
        v = site.view(typed).json()
        assert v["bill"] == CENTER[:10] and v["claim_ids"] == [CENTER, CENTER[:10] + "C024"] and v["ema_block"]["lines"], (typed, v)


@pytest.mark.parametrize("n,where", list(enumerate(("claims", "claims_837", "ema_rows", "ema_ar", "ema_lines", "findings"), 1)))
def test_the_start_of_a_number_finds_it_in_every_place_that_holds_one(site, n, where):
    """Each number below is in one place only: a remittance, the claim file, the weekly exports, the A/R, the Production report,
    an item. The first characters are enough."""
    number = f"CB00007{n}1C017"
    c = site.store()
    if where == "claims":
        [base] = c.execute("SELECT * FROM claims LIMIT 1").fetchall()
        cols = [r[1] for r in c.execute("PRAGMA table_info(claims)")]
        row = dict(zip(cols, base), claim_key="only-1", patient_control_number=number)
        c.execute(f"INSERT INTO claims ({','.join(row)}) VALUES ({','.join('?' * len(row))})", tuple(row.values()))
    elif where == "claims_837":
        send(c, number, 971, [("99213", 14100)])
    elif where == "findings":
        site.item("f" * 24, "NO_ANSWER", number, conn=c)
    elif where == "ema_rows":
        cols = [r for r in c.execute("PRAGMA table_info(ema_rows)")]
        row = {r[1]: ("x" if "TEXT" in (r[2] or "").upper() else 1) for r in cols if r[3] and r[4] is None}
        row.update(claim_id=number, service_date=DAY, family="notes")
        c.execute(f"INSERT INTO ema_rows ({','.join(row)}) VALUES ({','.join('?' * len(row))})", tuple(row.values()))
    elif where == "ema_ar":
        c.execute("INSERT INTO ema_ar (file_id, row_no, as_of, claim_id, bill, link, svc, cpt) VALUES ('f1', 40, '2026-11-20', ?, ?, 7971, ?, '99213')",
                  (number, number[:9], DAY))
    else:
        posted(c, 7971, 971, [("99213", 14100)], claim_id=number)
    c.commit()
    c.close()
    for typed in (number[:7], number[:9], number):
        r = site.find(typed)
        assert [x["bill"] for x in r["items"]] == [number[:9]], (where, typed, r)
    assert site.view(number).status_code == 200, where


def test_a_store_without_the_claim_files_or_emas_reports_answers_nothing_and_does_not_fail():
    bare = sqlite3.connect(":memory:")
    assert cn.by_link(bare, [1]) == {} and cn.starting_with(bare, "CB0") == [] and cn.links_of(bare, "CB0000951") == set()
    # the serverless copy keeps the sends without the patient's key: no number, never a guess
    bare.execute("CREATE TABLE claims_837 (claim_837_key TEXT, patient_control_number TEXT, service_date TEXT)")
    bare.execute("CREATE TABLE lines_837 (claim_837_key TEXT, patient_control_number TEXT, procedure_code TEXT, charge_cents INTEGER, service_date TEXT)")
    bare.execute("CREATE TABLE ema_lines (link INTEGER, svc TEXT, cpt TEXT, charges INTEGER, claim_id TEXT)")
    bare.execute("INSERT INTO claims_837 VALUES ('k', 'CB0000951C017', ?)", (DAY,))
    bare.execute("INSERT INTO ema_lines VALUES (1, ?, '99213', 14100, NULL)", (DAY,))
    assert cn.by_link(bare, [1]) == {} and cn.starting_with(bare, "CB0") == [SENT]


# --------------------------------------------------------------------------------------------------- the pages
@pytest.fixture()
def site(tmp_path, monkeypatch):
    """The practice's site: one ordinary denial an insurer sent, and beside it the claims above with an item each."""
    from fastapi.testclient import TestClient

    import remitwatch.api as api
    from remitwatch.detect import Detector
    store = build_store(tmp_path, clean_visits(1, 25, "99214", "223.65", "117.60")
                        + [claim(300, svc("99214", "223.65", "0.00", None, "CAS*CO*50*223.65~", dos="20261101"), dos="20261101")], pay_date="20261110")
    Detector(store, run_id="t").run()
    c = store.conn
    claims_nobody_answered(c)
    cols = [r[1] for r in c.execute("PRAGMA table_info(findings)")]
    [base] = c.execute("SELECT * FROM findings WHERE signal LIKE 'DENIED%' AND status='open' LIMIT 1").fetchall()

    def item(fid, signal, pcn=None, link=None, conn=c):
        row = dict(zip(cols, tuple(base)), finding_id=fid, signal=signal, patient_control_number=pcn, ema_link=link, claim_key=None, line_key=None,
                   transaction_key=None, service_date=DAY, procedure_code="99213", work_state="work_now", evidence="{}", carc=None, title="invented")
        conn.execute(f"INSERT INTO findings ({','.join(row)}) VALUES ({','.join('?' * len(row))})", tuple(row.values()))
    item("a" * 24, "NO_ANSWER", SENT)
    item("b" * 24, "EMA_DENIED", None, 7952)
    item("c" * 24, "EMA_DENIED", None, 7953)
    item("d" * 24, "EMA_DENIED", None, 7954)
    c.commit()
    store.close()
    db = str(tmp_path / "s.sqlite")
    api.ensure_server_schema(db)
    monkeypatch.setenv("REMITWATCH_DB", db)
    monkeypatch.delenv("REMITWATCH_MODE", raising=False)
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.setattr(api, "DB_PATH", db)
    monkeypatch.setattr(api, "PASSWORD", PW)
    monkeypatch.setattr(api, "USERNAME", "oda")
    monkeypatch.setattr(api, "SHOW_PHI", False)
    tc = TestClient(api.app)

    class Site:
        def find(self, text):
            return tc.get("/api/claims/search", headers={"X-Search": quote(text)}, auth=("oda", PW)).json()

        def view(self, number):
            return tc.get("/api/claims/view", headers={"X-Claim": quote(number)}, auth=("oda", PW))

        def get(self, path, **kw):
            return tc.get(path, auth=("oda", PW), **kw)
        names = staticmethod(lambda on: monkeypatch.setattr(api, "SHOW_PHI", on))
        store = staticmethod(lambda: sqlite3.connect(db))
    Site.item = staticmethod(item)
    return Site()


@pytest.mark.parametrize("number,fid", [(SENT, "a"), (POSTED, "b"), (AR, "c")])
def test_a_claim_nobody_answered_is_found_opens_and_lists_its_item(site, number, fid):
    for typed in (number, number[:9], number.lower(), f" {number[:9]}-{number[9:]} "):
        r = site.find(typed)
        assert [x["bill"] for x in r["items"]] == [number[:9]], (typed, r)
    [x] = r["items"]
    assert x["claim_ids"] == [number] and x["remits"] == 0 and x["open_findings"] == 1 and x["patient"], x
    went = None if number == AR else {"claim_id": number, "payer": "TESTGAP HEALTH", "on": "2026-09-16"}
    assert x["sent"] == went, "EMA's A/R alone does not say when the claim went"
    v = site.view(number)
    assert v.status_code == 200, v.text
    v = v.json()
    assert [f["finding_id"] for f in v["findings"]] == [fid * 24] and v["claim_ids"] == [number] and v["remits"] == [] and v["sent"] == went
    assert v["patient"] and "patient_last" not in json.dumps(v)


def test_the_page_of_a_claim_nobody_answered_says_when_and_to_whom_it_went(site):
    v = site.view(SENT).json()
    said = json.dumps(v["story"]["rows"])
    assert "837" in said and "2026-09-16" in said and "TESTGAP HEALTH" in said, v["story"]
    # a posted visit's own rows from EMA stand on its page too: the claim file tied them
    v = site.view(POSTED).json()
    assert {x["code"] for x in v["ema_block"]["lines"]} == {"99213", "11102"} and v["ema_block"]["links"] == [7952], v["ema_block"]
    assert "production" in {x["source"] for x in v["story"]["rows"]} and v["story"]["balance"]["open_cents"] == 37200, v["story"]


def test_a_row_ema_made_shows_its_claim_number_on_the_list_the_panel_and_the_export(site):
    items = {x["finding_id"][0]: x for x in site.get("/api/findings?status=all&limit=200").json()["items"]}
    assert items["b"]["patient_control_number"] == POSTED and items["c"]["patient_control_number"] == AR
    assert items["a"]["patient_control_number"] == SENT and not items["d"]["patient_control_number"], "two claims fit: no number is said"
    d = site.get("/api/findings/" + "b" * 24).json()
    assert d["finding"]["patient_control_number"] == POSTED and d["bill"] == POSTED[:9], "the panel opens the whole claim"
    assert "bill" not in site.get("/api/findings/" + "d" * 24).json()
    for view in ("raw", "worklist"):
        text = site.get(f"/api/findings.csv?status=all&view={view}").text
        assert POSTED in text and AR in text, view
        head = next(csv.reader(io.StringIO(text)))
        at = head.index("patient_control_number" if view == "raw" else "Claim ID")
        assert sum(1 for r in csv.reader(io.StringIO(text)) if r[at] in (POSTED, AR)) == 2, view
    # the list's own search takes the number the row shows
    for number, fid in ((POSTED, "b"), (AR[:9], "c")):
        got = [x["finding_id"] for x in site.get("/api/findings?status=all&limit=200", headers={"X-Search": number}).json()["items"]]
        assert got == [fid * 24], (number, got)


def test_with_names_shown_a_patient_nobody_answered_for_is_found_by_name_or_member_number(site):
    for typed in ("UNANSWERED", "alpha unanswered", "WMEM000951", "Arrow", "charlie arrow"):
        assert site.find(typed)["items"] == [], "names are off: the box never says who is a patient"
    site.names(True)
    for typed, number in (("unanswered alpha", SENT), ("WMEM000951", SENT), ("postedonly", POSTED), ("charlie arrow", AR)):
        r = site.find(typed)
        assert [x["bill"] for x in r["items"]] == [number[:9]], (typed, r)
    assert "UNANSWERED" in site.view(SENT).json()["patient"] and "Arrow" in site.view(AR).json()["patient"]


def test_a_number_nobody_holds_is_said_to_be_nowhere(site):
    assert site.find("CB0000999C017")["items"] == []
    r = site.view("CB0000999C017")
    assert r.status_code == 404 and "claim file" in r.json()["detail"], r.text


def test_the_card_for_the_payer_says_whose_claim_it_is_and_its_number(site):
    """A payer asked about a claim it never answered wants the member's number and name first. The panel had both from the
    claim file; the card's "Copy all" beside them left them out, and the claim ID too where EMA alone shows the denial."""
    c = site.store()        # EMA's weekly export holds the member number of the first
    row = {r[1]: ("x" if "TEXT" in (r[2] or "").upper() else 1) for r in c.execute("PRAGMA table_info(ema_rows)") if r[3] and r[4] is None}
    row.update(claim_id=SENT, service_date=DAY, family="notes", policy_number="WMEM000951")
    c.execute(f"INSERT INTO ema_rows ({','.join(row)}) VALUES ({','.join('?' * len(row))})", tuple(row.values()))
    c.commit()
    c.close()

    def copied(fid):
        return site.get(f"/api/findings/{fid * 24}/explain").json()["route_card"]["copy_all"].splitlines()
    for fid, number in (("a", SENT), ("b", POSTED), ("c", AR), ("d", None)):
        got = copied(fid)
        assert [x for x in got if x.startswith("EMA claim ID")] == ([f"EMA claim ID: {number}"] if number else []), (fid, got)
        assert not [x for x in got if x.startswith(("Patient:", "Member ID:"))], "names are off"
        assert not [x for x in got if x.startswith("Remittance date")], "there is no remittance"
    site.names(True)
    for fid, who, member in (("a", "UNANSWERED, ALPHA", "WMEM000951"), ("b", "POSTEDONLY, BRAVO", "WMEM000952"), ("c", "Arrow, Charlie", None)):
        got = copied(fid)
        assert f"Patient: {who}" in got, (fid, got)
        assert [x for x in got if x.startswith("Member ID")] == ([f"Member ID: {member}"] if member else []), (fid, got)
        assert not [x for x in got if x.startswith("Remittance date")], (fid, got)


def test_a_settled_claim_the_archive_took_stays_the_archives_though_emas_reports_still_name_it(tmp_path, monkeypatch):
    """EMA's reports stay in the store after the archive took a settled claim: Find a claim gives the archive's record, by its
    number and by its patient, never a claim with "no remittance yet"."""
    from remitwatch import pipeline
    from remitwatch.store import Store
    from tests.test_archive import NEW, OLD, denial, ingest, visits
    from tests.test_hooks import _db, _server_client
    db = _db(tmp_path)
    s = Store(db)
    ingest(s, tmp_path, [(visits(1, 8, OLD) + [denial(50, OLD)], "20220415"), (visits(100, 8, NEW), "20260415")])
    s.close()
    pipeline.run_cycle(db, sync=False, email=False, report=False, log=lambda *a: None)
    s = Store(db)
    [bill] = s.conn.execute("SELECT bill FROM archive_findings LIMIT 1").fetchone()
    s.conn.execute("INSERT INTO ema_ar (file_id, row_no, as_of, claim_id, bill, link, svc, cpt, balance_cents, patient_name, initials) "
                   "VALUES ('f9', 1, '2026-11-20', ?, ?, 7999, '2022-03-01', '99213', 100, 'Settled, Delta', 'DS')", (bill + "C017", bill))
    s.conn.commit()
    s.close()
    import remitwatch.api as api
    tc, auth = _server_client(monkeypatch, db)
    for names in (False, True):
        monkeypatch.setattr(api, "SHOW_PHI", names)
        for typed in ([bill, bill + "C017"] + (["delta settled"] if names else [])):
            [row] = tc.get("/api/claims/search", headers=dict(auth, **{"X-Search": quote(typed)})).json()["items"]
            assert row.get("archived") is True and row["bill"] == bill and row["remits"] >= 1, (names, typed, row)
    c = tc.get("/api/claims/view", headers=dict(auth, **{"X-Claim": bill})).json()
    assert c.get("archived") is True and c["remits"], c.get("remits")


def test_an_archived_claim_of_the_surgery_center_opens_by_its_number(tmp_path, monkeypatch):
    """The archive files each submission of the center's (F before the number) as a bill of its own, and the pages count them
    one claim, as they do in the store: one row, one page with every submission, and one press brings all of it back. EMA's
    A/R still naming the claim does not make it two."""
    from remitwatch import pipeline
    from remitwatch.store import Store
    from tests.test_archive import NEW, OLD, denial, ingest, visits
    from tests.test_hooks import _db, _server_client
    db = _db(tmp_path)
    s = Store(db)
    old = [denial(50, OLD).replace("CB0000050C017", "FCB0000050C017"), denial(51, OLD).replace("CB0000051C017", "FCB0000051C017"),
           denial(51, OLD).replace("CB0000051C017", "FCB0000051C024")]
    ingest(s, tmp_path, [(visits(1, 8, OLD) + old, "20220415"), (visits(100, 8, NEW), "20260415")])
    s.close()
    pipeline.run_cycle(db, sync=False, email=False, report=False, log=lambda *a: None)
    s = Store(db)
    assert {b for (b,) in s.conn.execute("SELECT bill FROM archive_bills WHERE bill LIKE 'F%'")} == {"FCB0000050C017", "FCB0000051C017", "FCB0000051C024"}
    s.conn.execute("INSERT INTO ema_ar (file_id, row_no, as_of, claim_id, bill, link, svc, cpt, balance_cents, patient_name, initials) "
                   "VALUES ('f9', 1, '2026-11-20', 'FCB0000050C017', 'FCB0000050', 7999, '2022-03-01', '99213', 100, 'Center, Echo', 'EC')")
    [tk] = s.conn.execute("SELECT MIN(transaction_key) FROM transactions").fetchone()
    s.conn.execute("INSERT INTO plb (transaction_key, reason_code, reference, amount_cents, payer_name, payment_date) "
                   "VALUES (?, 'WO', 'FCB0000051C024', 1234, 'TESTGAP HEALTH', '2022-05-02')", (tk,))
    s.conn.commit()
    s.close()
    tc, auth = _server_client(monkeypatch, db)

    def find(typed):
        return tc.get("/api/claims/search", headers=dict(auth, **{"X-Search": quote(typed)})).json()["items"]

    def opened(number):
        r = tc.get("/api/claims/view", headers=dict(auth, **{"X-Claim": number}))
        assert r.status_code == 200, (number, r.text)
        return r.json()
    for bill, numbers in (("FCB0000050", ["FCB0000050C017"]), ("FCB0000051", ["FCB0000051C017", "FCB0000051C024"])):     # EMA's A/R names the first too
        for typed in (bill, *numbers, bill.lower()):
            [row] = find(typed)
            assert row["archived"] is True and (row["bill"], row["claim_ids"], row["remits"]) == (bill, numbers, len(numbers)), (typed, row)
            assert row["exact"] is True or typed != bill and bill == "FCB0000050", (typed, row)       # (the number typed is this claim's)
        for asked in (bill, *numbers):
            c = opened(asked)
            assert c["archived"] is True and c["archived_at"] and c["bill"] == bill, asked
            assert [x["patient_control_number"] for x in c["remits"]] == numbers and c["claim_ids"] == numbers, asked
            # (money a payer took back naming the second submission is on the claim's page too)
            assert [x["amount_cents"] for x in c["taken_back"]] == ([1234] if bill == "FCB0000051" else []), asked
    # the payer's own number for a claim opens it as well, the archive's index holding both
    s = Store(db)
    [(theirs, bill)] = s.conn.execute("SELECT MIN(id), bill FROM archive_ids WHERE kind='payer_ref' AND bill='CB0000003'").fetchall()
    s.close()
    assert theirs and opened(theirs)["bill"] == bill and [x["bill"] for x in find(theirs)] == [bill]
    r = tc.post("/api/archive/reopen", headers=dict(auth, **{"X-Requested-With": "remitwatch"}), json={"claim_id": "FCB0000051", "reason": "invented"})
    assert r.status_code == 200 and r.json()["queued"] is True, r.text
    s = Store(db)
    assert {b for (b,) in s.conn.execute("SELECT bill FROM archive_requests")} == {"FCB0000051C017", "FCB0000051C024"}
    s.close()
    assert tc.post("/api/archive/reopen", headers=dict(auth, **{"X-Requested-With": "remitwatch"}), json={"claim_id": "FCB0000059"}).status_code == 404
    # on the serverless site the press goes to the journal: one entry for each submission there too
    import remitwatch.api as api
    from remitwatch import api_ops, archive, cloud
    asked = []
    monkeypatch.setattr(api, "db", lambda: Store(db).conn)          # (what the dashboard's copy holds of the archive is the same index)
    monkeypatch.setattr(api_ops.runtime, "serverless", lambda: True)
    monkeypatch.setattr(api_ops, "_state", lambda: "the state folder")
    monkeypatch.setattr(archive, "journal_entry", lambda bill, **how: (bill, how["reason"]))
    monkeypatch.setattr(cloud, "record_action", lambda state, entry: asked.append((state, *entry)))
    r = tc.post("/api/archive/reopen", headers=dict(auth, **{"X-Requested-With": "remitwatch"}), json={"claim_id": "FCB0000051", "reason": "invented"})
    assert r.status_code == 200 and sorted(asked) == [("the state folder", n, "invented") for n in ("FCB0000051C017", "FCB0000051C024")], (r.text, asked)


def test_a_patients_archived_claims_are_listed_and_none_opens_by_itself(tmp_path, monkeypatch):
    """The page opens a claim at once when the text typed is that claim's number. A name is no claim's number: with several of
    the patient's settled claims in the archive, the first of them opened."""
    import remitwatch.api as api
    from remitwatch import pipeline
    from remitwatch.store import Store
    from tests.test_archive import NEW, OLD, denial, ingest, visits
    from tests.test_hooks import _db, _server_client
    db = _db(tmp_path)
    s = Store(db)
    ingest(s, tmp_path, [(visits(1, 8, OLD) + [denial(60, OLD), denial(61, OLD)], "20220415"), (visits(100, 8, NEW), "20260415")])
    s.close()
    pipeline.run_cycle(db, sync=False, email=False, report=False, log=lambda *a: None)
    s = Store(db)
    for i, bill in enumerate(("CB0000060", "CB0000061"), 1):
        assert s.conn.execute("SELECT 1 FROM archive_bills WHERE bill=?", (bill,)).fetchone()
        s.conn.execute("INSERT INTO ema_ar (file_id, row_no, as_of, claim_id, bill, link, svc, cpt, balance_cents, patient_name, initials) "
                       "VALUES ('f9', ?, '2026-11-20', ?, ?, ?, '2022-03-01', '99213', 100, 'Settled, Delta', 'DS')", (i, bill + "C017", bill, 8000 + i))
    s.conn.commit()
    s.close()
    tc, auth = _server_client(monkeypatch, db)
    monkeypatch.setattr(api, "SHOW_PHI", True)

    def exact(typed):
        got = tc.get("/api/claims/search", headers=dict(auth, **{"X-Search": quote(typed)})).json()["items"]
        return {x["bill"]: bool(x["exact"]) for x in got if x["archived"]}
    assert exact("delta settled") == {"CB0000060": False, "CB0000061": False}
    assert exact("CB0000060") == {"CB0000060": True} and exact("CB000006") == {"CB0000060": False, "CB0000061": False}


def test_a_visit_ema_gives_two_claims_is_on_neither_claims_page(site):
    """The item's row says no number, as nobody can say which claim it is: neither claim's page, count or search claims it."""
    c = site.store()
    for number in ("CB0000982C017", "CB0000983C017"):
        tie(c, "ema_ar", 7982, number)                  # the A/R names two claims for one visit
    tie(c, "ema_ar", 7985, "CB0000985C017")
    tie(c, "ema_link_map", 7985, "CB0000985C017", conflict=1)       # the payments tie the visit to several
    site.item("e" * 24, "EMA_DENIED", None, 7982, conn=c)
    site.item("8" * 24, "EMA_DENIED", None, 7985, conn=c)
    c.commit()
    c.close()
    rows = {x["finding_id"][0]: x["patient_control_number"] for x in site.get("/api/findings?status=all&limit=200").json()["items"]}
    assert not rows["e"] and not rows["8"], rows
    for number in ("CB0000982C017", "CB0000983C017", "CB0000985C017"):
        assert site.view(number).json()["findings"] == [], number
        assert [x["open_findings"] for x in site.find(number)["items"]] == [0], number
        assert site.get("/api/findings?status=all&limit=200", headers={"X-Search": number}).json()["items"] == [], number


def test_a_visit_number_that_is_text_takes_no_page_down(site):
    """One item whose EMA visit number is not a number (an older store, a changed report): the list, the export, the item and its
    claim still answer, and the item names no claim."""
    c = site.store()
    site.item("7" * 24, "EMA_DENIED", None, "X7999", conn=c)
    for i, link in enumerate(("X7953", "", None), 60):
        c.execute("INSERT INTO ema_ar (file_id, row_no, as_of, claim_id, bill, link, svc, cpt) VALUES ('f1', ?, '2026-11-20', ?, ?, ?, ?, '99213')",
                  (i, AR, AR[:9], link, DAY))
    c.commit()
    c.close()
    listed = site.get("/api/findings?status=all&limit=200")
    assert listed.status_code == 200 and [x["patient_control_number"] for x in listed.json()["items"] if x["finding_id"] == "7" * 24] == [None]
    for view in ("raw", "worklist"):
        assert site.get(f"/api/findings.csv?status=all&view={view}").status_code == 200, view
    for path in ("/api/findings/" + "7" * 24, "/api/findings/" + "7" * 24 + "/explain"):
        r = site.get(path)
        assert r.status_code == 200 and not [k for k in r.json() if k.endswith("_error")], (path, r.text[:300])
    assert [f["finding_id"] for f in site.view(AR).json()["findings"]] == ["c" * 24]
    assert [x["finding_id"] for x in site.get("/api/findings?status=all&limit=200", headers={"X-Search": AR}).json()["items"]] == ["c" * 24]


def test_a_claim_that_has_left_emas_open_list_is_still_found(site):
    """EMA's A/R named it once, and RemitWatch keeps the claim number and its visit: it is found and opens, with its item."""
    c = site.store()
    tie(c, "ema_claim_links", 7991, "CB0000991C017")
    tie(c, "ema_link_map", 7992, "CB0000992C017")
    site.item("6" * 24, "EMA_DENIED", None, 7991, conn=c)
    c.commit()
    c.close()
    for number in ("CB0000991C017", "CB0000992C017"):
        for typed in (number, number[:9], number[:12], number.lower()):
            assert [(x["bill"], x["claim_ids"]) for x in site.find(typed)["items"]] == [(number[:9], [number])], typed
        assert site.view(number).status_code == 200, number
    assert [x["bill"] for x in site.find("CB000099")["items"]] and {x["bill"] for x in site.find("CB000099")["items"]} == {"CB0000991", "CB0000992"}
    assert [f["finding_id"] for f in site.view("CB0000991").json()["findings"]] == ["6" * 24]
    [row] = [x for x in site.get("/api/findings?status=all&limit=200").json()["items"] if x["finding_id"] == "6" * 24]
    assert row["patient_control_number"] == "CB0000991C017"


def test_the_card_gives_the_member_number_the_panel_shows(site):
    """An item EMA made on a claim another payer's remittance names: the panel had the member number from that remittance, and
    the card copied for the payer left it out."""
    c = site.store()
    site.item("5" * 24, "NO_ANSWER", "CB0000300C017", conn=c)
    c.commit()
    c.close()
    card = lambda: site.get("/api/findings/" + "5" * 24 + "/explain").json()["route_card"]["copy_all"].splitlines()       # noqa: E731
    assert not [x for x in card() if x.startswith(("Patient:", "Member ID:"))], "names are off"
    site.names(True)
    panel = site.get("/api/findings/" + "5" * 24).json()["claim"]
    assert panel["member_id"], panel
    assert f"Member ID: {panel['member_id']}" in card() and f"Patient: {panel['patient']}" in card(), card()


def test_the_smaller_copy_says_what_it_cannot_find(site, monkeypatch):
    """The other site's copy keeps neither every claim nor the patient's key that ties a visit's row to its claim: a search that
    finds nothing says both, never "nothing matches"."""
    import remitwatch.api as api
    monkeypatch.setattr(api.runtime, "serverless", lambda: True)
    said = site.find("CB0000999C017")["partial"]
    assert "a paid claim with no item" in said and "an item EMA's postings made may show no claim number" in said, said


def test_the_page_says_whom_an_unanswered_claim_went_to_and_where_a_search_looked():
    import os
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    here = os.path.dirname(os.path.abspath(__file__))
    r = subprocess.run([node, os.path.join(here, "claim_find_check.js"), os.path.join(os.path.dirname(here), "remitwatch", "static")],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
