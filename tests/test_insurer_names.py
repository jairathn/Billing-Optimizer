"""The practice's own names for plans (remitwatch/insurer_names.py): given on a plan's page, first on every page of the map, kept
through a new build and a price list of the plan's own, and never on the sheet for an insurer. The form in a browser, with two people at it,
is tests/plan_name_page.js. Everything here is invented."""
from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
import time
import urllib.request

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from remitwatch import api, ema_reports, insurer_map as im, insurer_map_read as read, insurer_names as names, runtime  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from tests import imap_world as world  # noqa: E402
from tests.test_contract_questions import BROWSER, NODE, free_port, serve  # noqa: E402
from tests.test_insurer_map import ANTHEM, PAID, run  # noqa: E402
from tests.test_plan_rates import many  # noqa: E402
from tests.test_sizes_and_rates import World  # noqa: E402

CEDAR, NAMED = world.plan_id("cedar"), "Cedar Works"
FOLD = world.plan_id("cigna_pos")


@pytest.fixture(params=["file", "compact"])
def conn(request, tmp_path):
    st = Store(str(tmp_path / "s.sqlite")) if request.param == "file" else Store(":memory:", compact=True)
    world.write_rows(st.conn)
    yield st.conn
    st.close()


def _said(body, name=NAMED) -> int:
    return json.dumps(body).count(name)


def test_a_plans_own_name_is_first_on_every_page(conn):
    conn.execute("UPDATE imap_plans SET name = 'Aetna commercial PPO (#1a2b)' WHERE plan_id = ?", (CEDAR,))     # one the remittances give no name for
    was = {p["plan_id"]: p["name"] for i in read.list_answer(conn)["insurers"] for p in i["plans"]}
    assert names.save(conn, CEDAR, f"  Cedar   {'Works'} ", "owner") == {"plan_id": CEDAR, "own_name": NAMED}
    rows = {p["plan_id"]: p for i in read.list_answer(conn)["insurers"] for p in i["plans"]}
    short = conn.execute("SELECT short_name FROM imap_plans WHERE plan_id = ?", (CEDAR,)).fetchone()[0]
    assert (rows[CEDAR]["name"], rows[CEDAR]["own_name"], rows[CEDAR]["app_name"]) == (f"{NAMED} ({short})", NAMED, was[CEDAR])
    assert {k: r["name"] for k, r in rows.items() if k != CEDAR} == {k: n for k, n in was.items() if k != CEDAR}
    assert all(r["own_name"] is None and r["app_name"] == r["name"] for k, r in rows.items() if k != CEDAR)
    page = read.plan_answer(conn, CEDAR)
    assert page["plan"]["name"] == f"{NAMED} ({short})" and read.plan_answer(conn, CEDAR, against="plan", other=CEDAR)["against"]["words"] == page["plan"]["name"]
    assert _said(read.code_answer(conn, "99213")) and read.who_answer(conn, CEDAR, "99213")["name"] == page["plan"]["name"] \
        and read.lines_answer(conn, CEDAR, "99213")["name"] == page["plan"]["name"]


def test_it_is_never_on_the_sheet_for_an_insurer(conn):
    before = read.sheet_answer(conn, insurer=world.insurer_id("maple"))
    alone = read.sheet_answer(conn, plan=CEDAR)
    names.save(conn, CEDAR, NAMED, "owner")
    assert read.sheet_answer(conn, insurer=world.insurer_id("maple")) == before and read.sheet_answer(conn, plan=CEDAR) == alone
    assert before["parts"] and alone["parts"] and not _said([before, alone])


def test_an_empty_name_takes_it_away(conn):
    names.save(conn, CEDAR, NAMED, "owner")
    assert names.save(conn, CEDAR, "   ", "owner") == {"plan_id": CEDAR, "own_name": None}
    assert names.given(conn) == {} and read.plan_answer(conn, CEDAR)["plan"]["own_name"] is None


NORTH, SOUTH = "North Works", "South Works"
BY_NORTH, GONE = f"Somebody else named it {NORTH} meanwhile. Look at it before you change it.", "Somebody else took its name away meanwhile. Look at it before you change it."
# what stands when a second person saves: (the name the form was opened with, the one that stands by then, the one sent, what is said)
MEANWHILE = {
    "two_name_one_without_a_name": ("", NORTH, SOUTH, BY_NORTH), "two_change_one": (NAMED, NORTH, SOUTH, BY_NORTH),
    "taken_away_after_a_change": (NAMED, NORTH, "", BY_NORTH), "taken_away_after_a_name": ("", NORTH, "", BY_NORTH),
    "changed_after_it_was_taken_away": (NAMED, "", SOUTH, GONE), "both_the_same_name": ("", NORTH, f" {NORTH} ", None),
    "both_take_it_away": (NAMED, "", "", None), "nobody_else": (NAMED, NAMED, SOUTH, None), "nobody_else_and_no_name": ("", "", SOUTH, None),
    "nobody_else_and_taken_away": (NAMED, NAMED, "", None), "opened_and_saved_as_it_was": (NAMED, NAMED, NAMED, None)}


@pytest.mark.parametrize("was, stands, sent, said", MEANWHILE.values(), ids=MEANWHILE)
def test_a_name_somebody_else_gave_meanwhile_stands(conn, was, stands, sent, said):
    """A name goes by the one its form was opened with: where another stands by then, nothing is saved and that name is told."""
    if stands:
        names.save(conn, CEDAR, stands, "the first")
    rows = lambda: conn.execute("SELECT name, named_by FROM plan_names").fetchall() if names.given(conn) else []    # noqa: E731
    before = [tuple(r) for r in rows()]
    if said:
        with pytest.raises(names.NamedMeanwhile) as no:
            names.save(conn, CEDAR, sent, "the second", was)
        assert (no.value.says(), no.value.stands) == (said, stands) and not no.value.args and str(no.value) == "", "a typed name is in no exception's message"
        assert [tuple(r) for r in rows()] == before
        assert names.save(conn, CEDAR, sent, "the second", stands)["own_name"] == (sent.strip() or None), "looked at, then changed all the same"
    else:
        assert names.save(conn, CEDAR, sent, "the second", was)["own_name"] == (sent.strip() or None)
    kept = " ".join(sent.split())
    assert [tuple(r) for r in rows()] == ([(kept, "the first" if kept == stands else "the second")] if kept else [])


def test_what_cannot_be_a_name_is_not_saved(conn):
    for name, says in (("x" * (names.NAME_MAX + 1), names.TOO_LONG), ("Cedar\u0000Works", names.ODD), ("Cedar\u202eWorks", names.ODD), ("Group #12", names.ODD),
                       (None, names.ODD), (12, names.ODD), (["Cedar"], names.ODD)):
        with pytest.raises(names.CannotSave) as said:
            names.save(conn, CEDAR, name, "owner")
        assert str(said.value) == says
    assert names.clean("  Caf\u0065\u0301  &  Sons ") == "Caf\u00e9 & Sons" and names.clean("x" * names.NAME_MAX)
    with pytest.raises(names.CannotSave) as said:
        names.save(conn, FOLD, NAMED, "owner")
    assert str(said.value) == names.NOT_ONE_PLAN, "several small plans"
    with pytest.raises(LookupError):
        names.save(conn, "0" * 12, NAMED, "owner")
    assert names.given(conn) == {}


def test_it_stays_with_the_plan_through_a_new_build_and_a_list_of_its_own(conn):
    """The rows of the map are made anew by every analysis, and a plan read apart from its payer's price list gets another id. The
    name goes by the plan's key, which neither changes; a table of another version is dropped, a person's names never are."""
    names.save(conn, CEDAR, NAMED, "owner")
    conn.execute("UPDATE imap_plans SET plan_id = 'aaaaaaaaaaaa' WHERE plan_id = ?", (CEDAR,))
    assert read._plans(conn, "p.plan_id = 'aaaaaaaaaaaa'")[0]["own_name"] == NAMED
    world._meta(conn, im.INFO_KEY, {"version": "0"})
    im.ensure_schema(conn)
    assert conn.execute("SELECT COUNT(*) FROM imap_plans").fetchone()[0] == 0 and list(names.given(conn).values()) == [NAMED]
    key = im.map_key(conn)
    plan = ("Aetna", "commercial", "PPO", "c0123")
    assert im.plan_key(key, *plan, "Aetna") != im.plan_key(key, *plan, "UMR"), "two payers' plans of one name stay two"
    assert im.plan_key(key, *plan, "Aetna", "group 1") != im.plan_key(key, *plan, "Aetna"), "an employer's plan is its own"


# what the payer of these builds allows for three codes on its own list, and to two that have prices of their own
PRICES = (("99213", "160.00", "72.00", "90.00", "110.00"), ("11102", "150.00", "90.00", "120.00", "140.00"), ("17110", "180.00", "100.00", "140.00", "160.00"))


@pytest.fixture(params=["file", "compact"])
def practice(request, tmp_path):
    made = World(tmp_path, request.param)
    ema_reports.key_salt(made.store.conn)
    yield made
    made.store.close()


def built(practice, *paid) -> dict[str, dict]:
    """The plans of the map as the next analysis makes them, by the kind of plan and the practice's own name for it. `paid`: payments of each
    code since the last one, (the first claim's number, how many, which of its prices, whose)."""
    for first, n, price, whose in paid:
        for at, (code, charge, *allowed) in enumerate(PRICES):
            practice.remit(many(first + 100 * at, n, code, charge, allowed[price], **whose), PAID, *ANTHEM)
    run(practice)
    return {("coded" if "(plan #" in p["app_name"] else "group" if ", group #" in p["app_name"] else "usual") + (p["own_name"] or ""): p
            for p in read._plans(practice.store.conn, "1 = 1")}


def test_the_next_analyses_find_it_whatever_prices_the_plan_is_paid(practice):
    """By builds of its own: a plan that was paid its payer's prices is paid others, and is read apart, with another id. Its name stays with it."""
    coded = {"cls": "R01234"}
    first = built(practice, (1000, 40, 0, {}), (2000, 12, 0, coded | {"dos": "20251001"}))
    assert set(first) == {"usual", "coded"}
    names.save(practice.store.conn, first["coded"]["plan_id"], NAMED, "owner")
    later = built(practice, (3000, 30, 1, coded))
    assert set(later) == {"usual", "coded" + NAMED} and later["coded" + NAMED]["name"].startswith(NAMED + " (")
    assert later["coded" + NAMED]["plan_id"] != first["coded"]["plan_id"] and later["coded" + NAMED]["list_id"] != later["usual"]["list_id"], "its prices are read apart now"


def test_two_employers_plans_each_have_their_own(practice):
    """One insurer's plans of one kind that only their prices tell apart: a name for one is none for the other, then and at the next analysis."""
    built(practice, (1000, 80, 0, {}), (2000, 30, 1, {"group": "GRP88802"}), (3000, 30, 2, {"group": "GRP88803"}))
    conn = practice.store.conn
    one, two = [p["plan_id"] for p in read._plans(conn, "1 = 1") if ", group #" in p["name"]]
    names.save(conn, one, NORTH, "owner")
    assert {p["plan_id"]: p["own_name"] for p in read._plans(conn, "1 = 1") if p["plan_id"] in (one, two)} == {one: NORTH, two: None}
    names.save(conn, two, SOUTH, "owner", "")
    after = built(practice, (4000, 12, 0, {}))
    assert set(after) == {"usual", "group" + NORTH, "group" + SOUTH} and [after["group" + name]["plan_id"] for name in (NORTH, SOUTH)] == [one, two]


# ==================================================================================================================== the route
@pytest.fixture
def site(tmp_path, monkeypatch):
    """The app over a server's store that holds the map, with an owner's password set."""
    monkeypatch.setattr(runtime, "_utc_now", lambda: dt.datetime.fromisoformat(world.TODAY + "T18:00:00+00:00"))
    monkeypatch.delenv("REMITWATCH_MODE", raising=False)
    db = str(tmp_path / "site.sqlite")
    st = Store(db)
    world.write_rows(st.conn)
    st.conn.commit()
    st.close()
    for name, value in (("DB_PATH", db), ("USERNAME", "oda"), ("PASSWORD", "a-long-password-for-tests"), ("OWNER_PASSWORD", KEY), ("_FAILED", {}),
                        ("_OWNER_FAILED", {})):
        monkeypatch.setattr(api, name, value)
    client = TestClient(api.app)
    client.auth = ("oda", "a-long-password-for-tests")
    return client


KEY = "a-second-long-password-9"
HEAD = {"X-Owner-Password": KEY, "X-Requested-With": "remitwatch"}


def test_the_route_saves_with_the_owners_password_only(site):
    ask = {"plan": CEDAR, "name": NAMED}
    assert site.post("/api/insurers/name", json=ask, headers={"X-Owner-Password": HEAD["X-Owner-Password"]}).status_code == 400, "a form of another site"
    assert site.post("/api/insurers/name", json=ask, headers={"X-Requested-With": "remitwatch"}).status_code == 403
    assert site.post("/api/insurers/name", json=ask, headers=HEAD | {"X-Owner-Password": "wrong"}).status_code == 403
    assert site.get("/api/insurers/plan", params={"plan": CEDAR}, headers=HEAD).json()["plan"]["own_name"] is None
    said = site.post("/api/insurers/name", json=ask, headers=HEAD)
    assert (said.status_code, said.json()) == (200, {"plan_id": CEDAR, "own_name": NAMED})
    assert site.get("/api/insurers/plan", params={"plan": CEDAR}, headers=HEAD).json()["plan"]["name"].startswith(NAMED + " (")


def test_two_people_name_one_plan(site):
    """The second is told whose name stands, and nothing of theirs is saved or said; what a page does not say it was opened with is no name."""
    save = lambda **ask: site.post("/api/insurers/name", json={"plan": CEDAR, **ask}, headers=HEAD)     # noqa: E731
    shows = lambda: site.get("/api/insurers/plan", params={"plan": CEDAR}, headers=HEAD).json()["plan"]["own_name"]     # noqa: E731
    assert save(name=NORTH, was="").status_code == 200
    for ask in ({"name": SOUTH, "was": ""}, {"name": SOUTH}, {"name": "", "was": NAMED}, {"name": SOUTH, "was": None}, {"name": SOUTH, "was": [NORTH]}, {"name": SOUTH, "was": 7}):
        said = save(**ask)
        assert (said.status_code, said.json()) == (409, {"detail": BY_NORTH, "code": "changed", "own_name": NORTH}) and shows() == NORTH, ask
    assert save(name=SOUTH, was=NORTH).status_code == 200 and shows() == SOUTH
    assert save(name="", was=SOUTH).status_code == 200 and shows() is None
    said = save(name=NORTH, was=SOUTH)
    assert (said.status_code, said.json()) == (409, {"detail": GONE, "code": "changed", "own_name": ""}) and shows() is None


def test_a_refusal_says_why_and_never_what_was_sent(site):
    for ask, status, says in (({"plan": CEDAR, "name": "Secret #77"}, 400, names.ODD), ({"plan": FOLD, "name": "Secret"}, 400, names.NOT_ONE_PLAN),
                              ({"plan": "f" * 12, "name": "Secret"}, 404, im.UNKNOWN_PLAN), ({"name": "Secret"}, 404, im.UNKNOWN_PLAN)):
        said = site.post("/api/insurers/name", json=ask, headers=HEAD)
        assert (said.status_code, said.json()["detail"]) == (status, says)
    assert site.post("/api/insurers/name", content=b"[1", headers=HEAD | {"Content-Type": "application/json"}).status_code == 400


def test_the_serverless_site_saves_nothing(site, monkeypatch):
    monkeypatch.setenv("REMITWATCH_MODE", "serverless")
    said = site.post("/api/insurers/name", json={"plan": CEDAR, "name": NAMED}, headers=HEAD)
    assert (said.status_code, said.json()["detail"]) == (409, "The insurer map is on the practice's server site.")


@pytest.mark.skipif(not BROWSER, reason="needs node and Playwright for node")
def test_two_people_at_the_form(tmp_path):
    """The form on a plan's page in Chromium, on the app itself, with two people at it. RW_SHOTS=<folder> keeps the pictures."""
    db = str(tmp_path / "s.sqlite")
    st = Store(db)
    world.write_rows(st.conn)
    st.conn.commit()
    st.close()
    port = free_port()
    app = serve(db, port, tmp_path)
    try:
        for _ in range(300):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1).close()
                break
            except OSError:
                time.sleep(0.1)
        r = subprocess.run([NODE, os.path.join(os.path.dirname(os.path.abspath(__file__)), "plan_name_page.js"), str(port), CEDAR, "staff", "pw-invented-7",
                            *filter(None, [os.environ.get("RW_SHOTS")])], capture_output=True, text=True, timeout=200)
    finally:
        app.terminate()
        app.wait(timeout=10)
    assert r.stdout.strip(), r.stderr[-2000:]
    got = json.loads(r.stdout.strip().splitlines()[-1])
    assert got["wrong"] == {} and r.returncode == 0, json.dumps(got["wrong"], indent=1)
    assert got["checks"] == 9
