"""The Insurers page's requests (remitwatch/api_insurers.py): who may ask, what is refused and in which words, and that an answer is
of one map. The figures are tests/test_insurer_map_read.py's; here each case of tests/imap_answers.json is asked over the address."""
from __future__ import annotations

import datetime as dt
import logging
import os
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import actions, api, insurer_map as im, insurer_map_read as read, runlog, runtime  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from tests import imap_world as world  # noqa: E402

LOGIN, KEY = ("oda", "a-long-password-for-tests"), "a-second-long-password-9"
OWNER = {"X-Owner-Password": KEY}
MAPLE = world.MAPLE
ROUTES = ("/api/insurers", f"/api/insurers/plan?plan={MAPLE}", "/api/insurers/code?code=99213", f"/api/insurers/who?plan={MAPLE}&code=99213",
          f"/api/insurers/lines?plan={MAPLE}&code=99213", f"/api/insurers/sheet?plan={MAPLE}")


@pytest.fixture
def site(tmp_path, monkeypatch):
    """The app over a server's store that holds no map yet, with an owner's password set."""
    monkeypatch.setattr(runtime, "_utc_now", lambda: dt.datetime.fromisoformat(world.TODAY + "T18:00:00+00:00"))
    monkeypatch.delenv("REMITWATCH_MODE", raising=False)
    db = str(tmp_path / "s.sqlite")
    Store(db).close()
    for name, value in (("DB_PATH", db), ("USERNAME", LOGIN[0]), ("PASSWORD", LOGIN[1]), ("OWNER_PASSWORD", KEY), ("_FAILED", {}),
                        ("_OWNER_FAILED", {})):
        monkeypatch.setattr(api, name, value)
    return TestClient(api.app)


@pytest.fixture
def built(site):
    with_store(world.write_rows)
    return site


def with_store(do):
    """Something done to the store by another connection, and committed."""
    store = Store(api.DB_PATH)
    try:
        out = do(store.conn)
        store.conn.commit()
        return out
    finally:
        store.close()


def get(site, address: str) -> tuple[int, dict]:
    got = site.get(address, auth=LOGIN, headers=OWNER)
    return got.status_code, got.json()


# --------------------------------------------------------------------------------------------------------------- what is answered
@pytest.mark.parametrize("name", [n for n, (_address, state) in world.CASES.items() if state not in world.REFUSED])
def test_each_case_on_file_is_answered_over_its_address(site, monkeypatch, name):
    address, state = world.CASES[name]
    if state != "not_built":
        with_store(lambda conn: world.write_rows(conn, "behind" if state == "behind" else "built"))
    if state == "serverless":
        monkeypatch.setenv("REMITWATCH_MODE", "serverless")
    status, body = get(site, address)
    want = world.answers()[name]
    assert (status, world.differences(body, want["body"])) == (want["status"], [])


def test_every_address_an_answer_gives_can_be_asked(built):
    """The page builds its links from the answers: every plan, code row, amount, clinician and office of theirs is a request."""
    asked = Counter()

    def ok(address: str, **values) -> dict:
        got = built.get(address, params=values, auth=LOGIN, headers=OWNER)
        assert got.status_code == 200, address
        asked[address] += 1
        return got.json()
    for plan in [p for i in ok("/api/insurers", show="all")["insurers"] for p in i["plans"]]:
        page = ok("/api/insurers/plan", plan=plan["plan_id"])
        ok("/api/insurers/sheet", plan=plan["plan_id"])
        for r in page["rows"] + page["apart"]:
            way = {k: r[k] for k in ("code", "part", "place", "clinician")}
            assert plan["plan_id"] in [p["plan_id"] for at in ok("/api/insurers/code", **way)["rows"] for p in at["plans"]]
            way = {"plan": plan["plan_id"], "code": r["code"], "part": r["part"], "place": r["place"]}
            who = ok("/api/insurers/who", **way)
            for person in who["rows"]:
                for office, cell in zip(who["offices"], person["cells"]):
                    if cell:
                        lines = ok("/api/insurers/lines", **way, year=who["year"], who=person["who"], office=office, amount=cell["per_cents"])
                        assert lines["lines"] == cell["lines"]
    assert len(asked) == 6 and asked["/api/insurers/lines"] > 60


def test_the_short_payments_are_the_worklists_own(built, monkeypatch):
    """Every rate item on one plan, and all plans together the Worklist's count and dollars: as the run left them, after each thing a
    person can say of an item, on the day one is to be followed up, and after the next run. Both read the same store by rules of
    their own, so this is what holds them together."""
    signal, ids = "UNDERPAID_VS_OWN_RATE", [f"{n:024x}" for n in range(1, 8)]

    def more(conn) -> None:
        maple = dict(conn.execute("SELECT * FROM imap_plans WHERE plan_id = ?", (MAPLE,)).fetchone())
        price_list, quiet = maple["list_id"], maple | {"plan_id": "0" * 12, "name": "Quiet"}         # (no money in the months)
        conn.execute(f"INSERT INTO imap_plans ({', '.join(quiet)}) VALUES ({', '.join('?' * len(quiet))})", list(quiet.values()))
        for n, finding in enumerate(ids):
            conn.execute("INSERT INTO findings (finding_id, signal, title, shortfall_cents, status, work_state, stale) "
                         "VALUES (?, ?, 'Invented', ?, 'open', 'work_now', 0)", (finding, signal, 1000 + n))
            conn.execute("INSERT INTO imap_items (finding_id, plan_id, list_id, code, signal) VALUES (?, ?, ?, '99213', ?)",
                         (finding, quiet["plan_id"] if n in (0, 3) else MAPLE, price_list, signal))
    with_store(more)
    signals = ",".join(with_store(lambda conn: [r[0] for r in conn.execute("SELECT DISTINCT signal FROM imap_items WHERE plan_id IS NOT NULL")]))

    def ours(state: str) -> set[str]:
        """The items of `ids` in a state, once the pages and the Worklist are seen to agree on every item there is."""
        plans = [p for i in get(built, "/api/insurers?show=all")[1]["insurers"] for p in i["plans"]]
        items = [i for p in plans for i in get(built, f"/api/insurers/plan?plan={p['plan_id']}")[1]["items"] if i["state"] == state]
        listed = get(built, f"/api/findings?status=&limit=2000&live=1&state={state}&signal={signals}")[1]
        assert sorted(i["finding_id"] for i in items) == sorted(i["finding_id"] for i in listed["items"])
        assert len(items) == listed["total"] == sum(p["open_n" if state == "work_now" else "waiting_n"] for p in plans)
        if state == "work_now":
            assert listed["shortfall_cents"] == sum(p["open_cents"] for p in plans)
        return {i["finding_id"] for i in items} & set(ids)
    assert (ours("work_now"), ours("waiting")) == (set(ids), set())
    for finding, said in zip(ids, ({"kind": "status", "status": "appealed"}, {"kind": "status", "status": "dismissed"},
                                   {"kind": "status", "status": "resolved"}, {"kind": "status", "status": "in_progress"},
                                   {"kind": "report", "reason": "worked_done"},
                                   {"kind": "report", "reason": "worked_waiting", "follow_up_on": "2026-12-20"})):
        with_store(lambda conn: actions.apply(conn, {**said, "finding_id": finding, "actor": "biller", "at": "2026-12-12T16:00:00+00:00"}))
    assert (ours("work_now"), ours("waiting")) == ({ids[3], ids[6]}, {ids[0], ids[5]})
    monkeypatch.setattr(runtime, "_utc_now", lambda: dt.datetime.fromisoformat("2026-12-20T18:00:00+00:00"))
    assert (ours("work_now"), ours("waiting")) == ({ids[3], ids[5], ids[6]}, {ids[0]})
    # the next run decides again, and what it stores stands
    with_store(lambda conn: conn.execute("INSERT INTO detection_runs (run_id, started_at, finished_at) VALUES ('later', ?, ?)",
                                         ("2026-12-19T15:00:00+00:00",) * 2))
    with_store(lambda conn: conn.execute("UPDATE findings SET work_state = CASE finding_id WHEN ? THEN 'waiting' WHEN ? THEN 'done' "
                                         "ELSE 'work_now' END, stale = finding_id = ? WHERE finding_id < ?", (*ids[:3], f"{8:024x}")))
    assert (ours("work_now"), ours("waiting")) == (set(ids[3:]), {ids[0]})


def test_a_line_opens_its_claim_by_the_header(built):
    line = get(built, f"/api/insurers/lines?plan={MAPLE}&code=99213")[1]["rows"][0]
    got = built.get("/api/claims/view", auth=LOGIN, headers={"X-Claim": line["bill"]})
    assert got.status_code == 200 and line["bill"] in got.text


# ---------------------------------------------------------------------------------------------------------------- what is refused
@pytest.mark.parametrize("address", ROUTES)
def test_the_owners_password_opens_every_request(built, monkeypatch, address):
    def refused(headers: dict) -> tuple:
        got = built.get(address, auth=LOGIN, headers=headers)
        assert "www-authenticate" not in got.headers        # (a browser would drop the login it has)
        return got.status_code, got.json()
    assert built.get(address).status_code == 401 and built.get(address, headers=OWNER).status_code == 401       # it is no login
    monkeypatch.setattr(api, "_FAILED", {})
    assert refused({}) == (403, {"detail": world.REFUSED["locked"][1]})
    for _try in range(api.FAIL_LIMIT):
        assert refused({"X-Owner-Password": "not-the-password"}) == (403, {"detail": world.REFUSED["wrong"][1]})
    assert refused({"X-Owner-Password": "not-the-password"}) == refused(OWNER) == (429, {"detail": world.REFUSED["blocked"][1]})
    monkeypatch.setattr(api, "_OWNER_FAILED", {})
    assert built.get(address, auth=LOGIN, headers=OWNER).status_code == 200
    monkeypatch.setattr(api, "OWNER_PASSWORD", "short")
    assert refused(OWNER) == (503, {"detail": world.REFUSED["unusable"][1]})
    monkeypatch.setattr(api, "OWNER_PASSWORD", None)        # none is set: open to everyone who can sign in, as the Providers tab is
    assert built.get(address, auth=LOGIN).status_code == 200


WHO, LINES = f"/api/insurers/who?plan={MAPLE}&code=99213", f"/api/insurers/lines?plan={MAPLE}&code=99213"
NO_CHOICE = [
    *(f"/api/insurers?{bad}" for bad in (
        "against=", "against=Medicare", "against=zq7", "against=plan", "against=plan&with=", "against=others&pct=20", "show=", "show=zq7",
        "show=all%0A", "pct=", "pct=49", "pct=301", "pct=100.0", "pct=-100", "pct=%2B100", "pct=1e2", "pct=100%0A",
        "pct=%D9%A1%D9%A0%D9%A0", f"pct={'9' * 5000}")),
    "/api/insurers/plan", "/api/insurers/plan?plan=", f"/api/insurers/plan?plan={MAPLE}&against=plan",
    "/api/insurers/code", "/api/insurers/code?code=", "/api/insurers/code?code=%20", f"/api/insurers/code?code={'9' * 21}",
    "/api/insurers/code?code=99213&part=zq7", "/api/insurers/code?code=99213&place=", "/api/insurers/code?code=99213&clinician=",
    "/api/insurers/who?code=99213", f"/api/insurers/who?plan={MAPLE}", "/api/insurers/lines?code=99213", f"/api/insurers/lines?plan={MAPLE}",
    *(f"{WHO}&{bad}" for bad in ("year=", "year=26", "year=20260", "year=202%C2%B3", "place=zq7")),
    *(f"{LINES}&{bad}" for bad in ("page=0", "page=-1", "page=", "page=01", "page=1.5", f"page={'9' * 30}", "amount=", "amount=-7200", "amount=72.00",
                                   "amount=NaN", f"amount={'9' * 5000}", "clinician=zq7", "clinician=", "who=", "who=zq7", "office=zq7")),
    "/api/insurers/sheet", "/api/insurers/sheet?plan=", "/api/insurers/sheet?insurer=", f"/api/insurers/sheet?insurer=&plan={MAPLE}"]
NOT_ON_FILE = [
    *(f"/api/insurers/plan?plan={odd}" for odd in ("zq7", "000000000000", MAPLE.upper(), MAPLE + "%00", "%ED%A0%80", "%27%20OR%201%3D1%20--")),
    "/api/insurers?against=plan&with=zq7", "/api/insurers/who?plan=zq7&code=99213", "/api/insurers/lines?plan=zq7&code=99213",
    "/api/insurers/sheet?plan=zq7", "/api/insurers/sheet?insurer=zq7", f"/api/insurers/sheet?insurer={MAPLE}"]


@pytest.mark.parametrize("status, words, addresses", [(400, im.NO_CHOICE, NO_CHOICE), (404, im.UNKNOWN_PLAN, NOT_ON_FILE)],
                         ids=["no_choice", "not_on_file"])
def test_a_value_the_page_does_not_have_is_refused_without_repeating_it(built, monkeypatch, caplog, status, words, addresses):
    said: list = []
    monkeypatch.setattr(runlog, "event", lambda *a, **kw: said.append((a, kw)))
    caplog.set_level(logging.DEBUG, logger="remitwatch")
    for address in addresses:
        assert get(built, address) == (status, {"detail": words}), address
    assert said == [] and "zq7" not in caplog.text


def test_what_a_request_does_not_take_is_left_aside(built):
    plain = get(built, ROUTES[2])
    assert get(built, "/api/insurers/code?code=%20j3301%20") == get(built, "/api/insurers/code?code=J3301")
    assert get(built, ROUTES[2] + "&plan=zq7&page=0&pct=1&claim=zq7") == plain
    both = get(built, f"/api/insurers/sheet?insurer={world.insurer_id('cigna')}&plan={MAPLE}")
    assert both == get(built, f"/api/insurers/sheet?insurer={world.insurer_id('cigna')}") and both[0] == 200


@pytest.mark.parametrize("address", [*ROUTES, "/api/insurers?pct=20", "/api/insurers/plan?plan=000000000000"])
def test_with_no_map_the_reason_is_said_whatever_was_asked(site, monkeypatch, address):
    assert get(site, address) == world.answer("/api/insurers", "not_built")
    monkeypatch.setenv("REMITWATCH_MODE", "serverless")
    monkeypatch.setattr(api, "db", lambda: pytest.fail("the dashboard's copy holds no map: it is not opened"))
    assert get(site, address) == world.answer("/api/insurers", "serverless")


# ------------------------------------------------------------------------------------------------------------ one map for one answer
def rebuild(conn) -> None:
    """What a build does at once: other rows in every table, and another run."""
    conn.execute("UPDATE imap_plans SET name = 'Newer ' || name")
    conn.execute("UPDATE imap_cells SET year_allowed_cents = 2 * year_allowed_cents, price_cents = price_cents + 1")
    conn.execute("UPDATE imap_uses SET year_allowed_cents = 2 * year_allowed_cents")
    conn.execute("UPDATE imap_lines SET per_cents = per_cents + 1")
    conn.execute("UPDATE meta SET value = json_set(value, '$.built_at', '2026-12-12T16:00:00+00:00') WHERE key = ?", (im.INFO_KEY,))


@pytest.mark.parametrize("address", ROUTES)
def test_a_build_between_two_reads_never_mixes_two_maps(built, monkeypatch, address):
    before, head, builds = get(built, address), read.head, []

    def head_then_build(conn):
        out = head(conn)
        if not builds:
            builds.append(with_store(rebuild))
        return out
    monkeypatch.setattr(read, "head", head_then_build)
    assert get(built, address) == before and len(builds) == 1
    after = get(built, address)
    assert after[1]["built_at"] == "2026-12-12T16:00:00+00:00" and after != before


def test_two_people_reading_at_once_each_get_their_own_answer(built, monkeypatch):
    want = [get(built, address) for address in ROUTES]
    assert {status for status, _body in want} == {200}
    head, both, begun = read.head, Barrier(2, timeout=30), []

    def head_together(conn):            # each has begun its read before either goes on (a reader asks for the head again, in its turn)
        out = head(conn)
        if not any(conn is c for c in begun):
            begun.append(conn)
            both.wait()
        return out
    monkeypatch.setattr(read, "head", head_together)
    for i in range(0, len(ROUTES), 2):
        with ThreadPoolExecutor(2) as pool:
            assert list(pool.map(lambda address: get(TestClient(api.app), address), ROUTES[i:i + 2])) == want[i:i + 2]
    assert len(begun) == len(ROUTES)


def test_answers_asked_at_the_same_moment_are_worked_out_one_after_the_other(built, monkeypatch):
    """Four lists asked in the same second took 11 seconds, one alone 0.15 (a copy of a real store, 23 Dec 2026): each read gave
    the others its turn at every row. One that is refused or fails lets the next go on."""
    want, at_work, most = [get(built, address) for address in ROUTES], [], []

    def alone(name, reader):
        def run(conn, **asked):
            at_work.append(name)
            most.append(len(at_work))
            try:
                time.sleep(0.05)
                return reader(conn, **asked)
            finally:
                at_work.remove(name)
        return run
    for name in ("list_answer", "plan_answer", "code_answer", "who_answer", "lines_answer", "sheet_answer"):
        monkeypatch.setattr(read, name, alone(name, getattr(read, name)))
    unknown = "/api/insurers/plan?plan=000000000000"
    asked = [unknown, *ROUTES, unknown]
    with ThreadPoolExecutor(len(asked)) as pool:
        got = list(pool.map(lambda address: get(TestClient(api.app), address), asked))
    assert got[1:-1] == want and [got[0][0], got[-1][0]] == [404, 404]
    assert len(most) == len(asked) and max(most) == 1


@pytest.mark.parametrize("address, status", [(ROUTES[1], 200), ("/api/insurers?pct=20", 400), ("/api/insurers/plan?plan=000000000000", 404)])
def test_a_request_opens_one_connection_and_closes_it(built, monkeypatch, address, status):
    seen, db = [], api.db

    class Watched:
        def __init__(self):
            self.conn = db()
            seen.append("opened")

        def __getattr__(self, name):
            return getattr(self.conn, name)

        def close(self):
            self.conn.close()
            seen.append("closed")
    monkeypatch.setattr(api, "db", Watched)
    assert get(built, address)[0] == status and seen == ["opened", "closed"]
