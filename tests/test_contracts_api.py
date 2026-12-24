"""The seven addresses of the contracts (remitwatch/api_contracts.py): the owner's password, a form with a file or with text, every value
checked, and what two people do at once. Everything is invented."""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import threading

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from remitwatch import api, api_contracts, contracts, insurer_map as im, runtime  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from tests import imap_world as world  # noqa: E402

KEY = "a-second-long-password-9"
OWNER = {"X-Owner-Password": KEY}
HEAD = OWNER | {"X-Requested-With": "remitwatch"}
AETNA = {"insurer_id": world.insurer_id("maple"), "lob": "commercial"}
ABOUT = {"target": AETNA, "kind": "fees", "name": "Aetna 2026", "starts": "2026-01-01"}
TEXT = "99213 72.00\n99214 105.00\n"
GETS = ("/api/insurers/contracts", "/api/insurers/contract?contract=0123ab4567cd")
POSTS = ("read", "save", "confirm", "end", "remove")
SENT = "Zebulon"        # what a person sends, in each field in turn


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


def form(site, where: str, about=ABOUT, text: str | None = TEXT, file: tuple | None = None, head: dict = HEAD):
    data = {"about": about if isinstance(about, str) else json.dumps(about)} | ({} if text is None else {"text": text})
    return site.post(f"/api/insurers/contracts/{where}", data=data, files={"file": file} if file else None, headers=head)


def press(site, where: str, **body):
    return site.post(f"/api/insurers/contracts/{where}", json=body, headers=HEAD)


def shown(site, contract: str) -> dict:
    """What a page opened now sends with a press on a contract: which one, and how it stands on that page."""
    c = next(c for c in on_file(site) if c["contract_id"] == contract)
    return {"contract": contract, "state": c["contract_state"], "ends": c["ends"]}


def saved(site, **about) -> str:
    r = form(site, "save", ABOUT | about)
    assert r.status_code == 200, r.text
    return r.json()["contract_id"]


def on_file(site) -> list[dict]:
    r = site.get("/api/insurers/contracts", headers=OWNER)
    assert r.status_code == 200 and world.misfits(r.json(), "ContractsAnswer", of=contracts) == []
    return r.json()["contracts"]


def test_a_contract_from_its_file_to_its_last_day(site):
    """What a person does: reads a file, sees what it covers, saves it, looks at it beside what was paid, uses it, ends it, takes it away."""
    read = form(site, "read", text=None, file=("fees.csv", b"CPT,Fee\n99213,72\n99214,105\n17000,N/A\n", "text/csv"))
    assert read.status_code == 200 and world.misfits(read.json(), "ReadAnswer", of=contracts) == []
    assert (read.json()["source"], read.json()["fees_n"], read.json()["rows_n"], read.json()["covers"]["with_fee"]) == ("fees.csv", 2, 3, 2)
    assert on_file(site) == [], "reading saves nothing"
    said = form(site, "save", ABOUT, text=None, file=("fees.csv", b"CPT,Fee\n99213,72\n99214,105\n", "text/csv"))
    assert said.status_code == 200 and world.misfits(said.json(), "SavedAnswer", of=contracts) == []
    this = said.json()["contract_id"]
    assert [(c["contract_id"], c["contract_state"], c["source"], c["saved_by"]) for c in on_file(site)] == [(this, "draft", "fees.csv", "oda")]
    page = site.get("/api/insurers/contract", params={"contract": this}, headers=OWNER)
    assert page.status_code == 200 and world.misfits(page.json(), "ContractAnswer", of=contracts) == [] and page.json()["contract"]["check"]["lines"]
    plan = {"plan": world.MAPLE, "against": "contract"}
    assert site.get("/api/insurers/plan", params=plan, headers=OWNER).json()["plan"]["pct"] is None, "a draft is compared with nowhere"
    assert press(site, "confirm", **shown(site, this)).json() == {"contract_id": this}
    got = site.get("/api/insurers/plan", params=plan, headers=OWNER).json()
    assert got["plan"]["pct"] and got["contracts"][0]["contract_id"] == this and got["against"]["words"] == "your contract"
    assert site.get("/api/insurers", params={"against": "contract"}, headers=OWNER).json()["lead"]["insurer_id"] == AETNA["insurer_id"]
    assert press(site, "end", **shown(site, this), day="2026-06-30").status_code == 200 and on_file(site)[0]["ends"] == "2026-06-30"
    assert press(site, "remove", **shown(site, this)).status_code == 200 and on_file(site) == []


def test_a_percent_needs_no_file_and_a_list_does(site):
    this = form(site, "save", {**ABOUT, "kind": "percent", "pct": 110}, text=None)
    assert this.status_code == 200 and on_file(site)[0]["prices_words"] == "110% of Medicare's fee of the year of service"
    for where in ("save", "read"):
        for given in ({"text": None}, {"text": "  "}, {"text": None, "file": ("", b"", "application/octet-stream")}):
            r = form(site, where, **given)
            assert (r.status_code, r.json()["detail"]) == (400, contracts.NO_PRICES), (where, given)
    assert form(site, "save", {**ABOUT, "kind": "guess"}).json()["detail"] == contracts.KIND_SAYS
    # (what a browser sends for a form whose file nobody chose: a file of no name and no size, beside the text)
    part = '--x\r\nContent-Disposition: form-data; name="{}"{}\r\n\r\n{}\r\n'
    body = part.format("about", "", json.dumps(ABOUT)) + part.format("file", '; filename=""\r\nContent-Type: application/octet-stream', "") + part.format("text", "", TEXT) + "--x--\r\n"
    r = site.post("/api/insurers/contracts/read", content=body, headers=HEAD | {"Content-Type": "multipart/form-data; boundary=x"})
    assert (r.status_code, r.json()["fees_n"], r.json()["source"]) == (200, 2, None)


def test_a_file_and_a_text_as_large_as_they_may_be(site):
    """Ten megabytes and one byte is refused with a sentence, not with the server's own error; a long text is read."""
    r = form(site, "read", text=None, file=("fees.csv", b"99213,72\n" * (contracts.MAX_BYTES // 9 + 1), "text/csv"))
    assert (r.status_code, r.json()["detail"]) == (400, contracts.TOO_LARGE)
    r = form(site, "read", text="".join(f"{10000 + i} Service {i} as invented {i % 900 + 1}.00\n" for i in range(20_000)))
    assert r.status_code == 200 and r.json()["fees_n"] == 20_000
    r = form(site, "read", text="99213 Visit 72.00\n" + "Invented words of a page\n" * 45_000)
    assert r.status_code == 200 and (r.json()["fees_n"], r.json()["rows_n"]) == (1, 45_001), "over a megabyte"
    r = form(site, "read", text="99213 72.00\n" + "x" * contracts.MAX_BYTES)
    assert (r.status_code, r.json()["detail"]) == (400, contracts.TOO_LARGE)


def test_the_owners_password_and_the_pages_own_mark(site, monkeypatch):
    """Every address asks for the owner's password; what changes something, for the page's own header too, so no other site's form can send it."""
    for address in GETS:
        assert site.get(address).status_code == 403 and site.get(address, headers={"X-Owner-Password": "wrong"}).status_code == 403
    for where in POSTS:
        send = (lambda head: form(site, where, head=head)) if where in ("read", "save") else (
            lambda head: site.post(f"/api/insurers/contracts/{where}", json={"contract": "x"}, headers=head))
        assert send(OWNER).status_code == 400, where
        assert send({"X-Requested-With": "remitwatch"}).status_code == 403, where
        assert send(HEAD | {"X-Owner-Password": "wrong"}).status_code == 403, where
    assert TestClient(api.app).get(GETS[0], headers=OWNER).status_code == 401
    assert on_file(site) == []


def test_a_contract_that_is_not_on_file_is_a_404_that_says_so(site):
    gone = saved(site)
    press(site, "remove", **shown(site, gone))
    for contract in (gone, "0123ab4567cd", "", None, 12, ["x"], {"a": 1}):
        for r in (press(site, "confirm", contract=contract), press(site, "end", contract=contract, day="2026-12-31"), press(site, "remove", contract=contract)):
            assert (r.status_code, r.json()["detail"]) == (404, contracts.GONE), contract
    r = site.get("/api/insurers/contract", params={"contract": gone}, headers=OWNER)
    assert (r.status_code, r.json()["detail"]) == (404, contracts.GONE)
    for address in ("/api/insurers/contract", "/api/insurers/contract?plan=x"):
        assert site.get(address, headers=OWNER).status_code == 400, address
    r = form(site, "save", ABOUT | {"target": AETNA | {"plan_id": "f" * 12}})
    assert (r.status_code, r.json()["detail"]) == (404, im.UNKNOWN_PLAN)
    r = form(site, "read", ABOUT | {"target": AETNA | {"plan_id": "f" * 12}})
    assert (r.status_code, r.json()["detail"]) == (404, im.UNKNOWN_PLAN)


@pytest.mark.parametrize("about, text, file", [
    (SENT, TEXT, None), ("[" * 100_000, TEXT, None), (json.dumps([SENT]), TEXT, None), ({"target": SENT}, TEXT, None), ({"target": {"insurer_id": SENT, "lob": SENT}}, TEXT, None),
    ({"name": SENT * 20}, TEXT, None), ({"name": SENT + "\u202e"}, TEXT, None), ({"starts": SENT}, TEXT, None), ({"ends": SENT}, TEXT, None), ({"kind": SENT}, TEXT, None),
    ({"note": SENT * 100}, TEXT, None), ({"kind": "percent", "pct": SENT}, TEXT, None), ({"kind": "percent", "pct": 100, "except": [{"codes": SENT, "pct": 5}]}, TEXT, None),
    ({"kind": "percent", "pct": 100, "medicare_year": SENT}, TEXT, None), ({"pa_np_pct": SENT}, TEXT, None), ({"columns": {SENT: 1}}, TEXT, None), ({"columns": {"code": SENT}}, TEXT, None),
    ({}, None, (SENT + ".xls", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + SENT.encode(), "x/y")), ({}, None, (SENT, b"PK\x03\x04" + SENT.encode(), "x/y")),
    ({}, None, (SENT + ".pdf", b"%PDF-1.4 " + SENT.encode(), "x/y")), ({}, None, (SENT, b"\x00" + SENT.encode() + b"\x00\x00", "x/y")),
])
def test_a_refusal_never_repeats_what_was_sent(site, about, text, file):
    for where in ("read", "save"):
        r = form(site, where, ABOUT | about if isinstance(about, dict) else about, text, file)
        assert SENT not in r.text or where == "read" and r.status_code == 200 and SENT not in json.dumps(r.json()["left"]), (where, r.text)
        assert r.status_code in (400, 404) or where == "read" and r.status_code == 200, (where, r.status_code)
        if r.status_code != 200:
            assert r.json()["detail"].endswith((".", "88305.")) and len(r.json()["detail"]) < 200
    assert on_file(site) == []


def test_the_words_of_a_refusal_for_a_field_that_no_page_sends(site):
    for where in ("confirm", "end", "remove"):
        for body in ("[1]", "\"x\"", "", "{", "null"):
            r = site.post(f"/api/insurers/contracts/{where}", content=body, headers=HEAD | {"Content-Type": "application/json"})
            assert r.status_code in (400, 422) and "Traceback" not in r.text, (where, body)
    assert press(site, "end", **shown(site, saved(site)), day="2026-02-30").json()["detail"] == contracts.ENDS_SAYS
    assert form(site, "save", None).json()["detail"] == contracts.NOT_UNDERSTOOD


def at_once(*calls) -> list:
    """What each of several requests answers, all sent at the same moment."""
    wait, out = threading.Barrier(len(calls)), [None] * len(calls)

    def run(i: int) -> None:
        wait.wait()
        out[i] = calls[i]()
    threads = [threading.Thread(target=run, args=(i,)) for i in range(len(calls))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return out


def test_two_contracts_used_at_once_for_the_same_plans(site):
    """One of the two is used; the other is refused with the first one's name, whichever came first."""
    for i in range(4):
        two = [saved(site, name=f"Contract {name}{i}", starts=f"20{30 + i}-01-01", ends=f"20{30 + i}-12-31") for name in "ab"]
        got = at_once(*(lambda c=c: press(site, "confirm", **c) for c in [shown(site, c) for c in two]))
        assert sorted(r.status_code for r in got) == [200, 400], [r.text for r in got]
        used = next(c for c in on_file(site) if c["contract_id"] in two and c["used_at"])
        refused = next(r for r in got if r.status_code == 400)
        assert refused.json()["detail"] == contracts.IN_USE.format(name=used["name"], dates=f"Jan 1, 20{30 + i} to Dec 31, 20{30 + i}")


def test_one_contract_pressed_by_two_people_at_once(site):
    """The first press is done. The others hear what happened, and a save sent four times is one contract."""
    ids = {r.json()["contract_id"] for r in at_once(*[lambda: form(site, "save")] * 4)}
    assert len(ids) == 1 == len(on_file(site))
    page = shown(site, *ids)
    got = at_once(*[lambda: press(site, "confirm", **page)] * 4)
    assert sorted(r.status_code for r in got) == [200, 409, 409, 409]
    assert {r.json()["detail"] for r in got if r.status_code == 409} == {contracts.PUT_IN_USE}
    page = shown(site, *ids)
    got = at_once(*[lambda: press(site, "remove", **page)] * 3)
    assert sorted(r.status_code for r in got) == [200, 404, 404]


def test_a_press_on_a_contract_that_was_changed_since_does_nothing(site, monkeypatch):
    """A draft is open on two screens. One person puts it in use, and later gives it a last day: whatever the other one then presses is answered with
    what happened, and nothing is done until they have looked again."""
    this = saved(site)
    draft = shown(site, this)
    assert press(site, "confirm", **draft).status_code == 200
    used = on_file(site)
    for where, more in (("remove", {}), ("confirm", {}), ("end", {"day": "2026-06-30"})):
        r = press(site, where, **draft, **more)
        assert (r.status_code, r.json()["detail"]) == (409, "It was put in use since you opened it. Look at it again."), where
    assert on_file(site) == used, "nothing was done"
    page = shown(site, this)
    assert (page["state"], page["ends"]) == ("now", None) and press(site, "end", **page, day="2026-12-31").status_code == 200
    ends = on_file(site)
    for where, more in (("remove", {}), ("end", {"day": "2026-06-30"})):
        for ago in (page, page | {"ends": "2026-11-30"}):
            r = press(site, where, **ago, **more)
            assert (r.status_code, r.json()["detail"]) == (409, "Its last day was changed since you opened it. Look at it again."), where
    assert on_file(site) == ends
    # its last day passes while the page is open: nobody changed it
    page = shown(site, this)
    monkeypatch.setattr(runtime, "_utc_now", lambda: dt.datetime.fromisoformat("2027-01-01T18:00:00+00:00"))
    assert on_file(site)[0]["contract_state"] == "past" and press(site, "remove", **page).status_code == 200 and on_file(site) == []


def test_a_press_that_does_not_say_what_the_page_showed_is_refused(site):
    """A page of an older release does not send it: it is told to load the page anew. Nothing is done, and no value makes the server fall over."""
    this = saved(site)
    page = shown(site, this)
    for wrong in ({"state": None}, {"state": SENT}, {"state": ["draft"]}, {"state": {}}, {"state": 1}, {"state": "now"}, {"ends": 5}, {"ends": ["2026-12-31"]}, {"ends": True}):
        for where in ("confirm", "end", "remove"):
            r = press(site, where, **page | wrong, day="2026-12-31")
            assert (r.status_code, r.json()["detail"]) == (400, contracts.NOT_UNDERSTOOD), (where, wrong)
    assert press(site, "remove", contract=this).json()["detail"] == contracts.NOT_UNDERSTOOD and [c["contract_state"] for c in on_file(site)] == ["draft"]


def test_a_save_pressed_again_is_the_same_contract(site):
    """The answer to a save is lost on its way and the person presses again: one contract, whether its prices are a file, a text or a percent."""
    file = {"text": None, "file": ("fees.csv", b"CPT,Fee\n99213,72\n99214,105\n", "text/csv")}
    for i, given in enumerate(({}, file, {"about": {**ABOUT, "kind": "percent", "pct": 110}, "text": None}), 1):
        ids = [form(site, "save", **given).json()["contract_id"] for _ in range(3)]
        assert len(set(ids)) == 1 and len(on_file(site)) == i, given


def test_a_file_is_read_before_the_store_is_held(site, monkeypatch):
    """A long file must not keep anybody from saving: no connection is open while it is read."""
    opened = []
    db = api.db
    monkeypatch.setattr(api, "db", lambda *a, **k: opened.append(1) or db(*a, **k))
    was = contracts.read_fees
    monkeypatch.setattr(contracts, "read_fees", lambda *a: opened.append("read") or was(*a))
    for where in ("read", "save"):
        opened.clear()
        assert form(site, where).status_code == 200 and opened[0] == "read" and 1 in opened, where
    assert not api_contracts._READING.locked()


def test_on_the_serverless_site_the_pages_say_where_the_map_is(site, monkeypatch):
    monkeypatch.setattr(runtime, "serverless", lambda: True)
    monkeypatch.delenv("REMITWATCH_SERVER_SITE", raising=False)
    monkeypatch.setattr(api, "db", lambda *a, **k: pytest.fail("the store was opened"))
    here = im.ON_SERVER.format(site="")
    for address in GETS:
        r = site.get(address, headers=OWNER)
        assert r.status_code == 200 and r.json()["ready"] is False and r.json()["message"] == here, address
    for where in POSTS:
        r = form(site, where) if where in ("read", "save") else press(site, where, contract="x", day="2026-12-31")
        assert (r.status_code, r.json()["detail"]) == (409, here), where


def test_before_the_first_build_the_pages_say_so(site, tmp_path, monkeypatch):
    new = str(tmp_path / "new.sqlite")
    Store(new).close()
    monkeypatch.setattr(api, "DB_PATH", new)
    for address in GETS:
        assert site.get(address, headers=OWNER).json()["ready"] is False
    r = form(site, "save")
    assert (r.status_code, r.json()["detail"]) == (404, im.UNKNOWN_PLAN)
    r = form(site, "read", {k: v for k, v in ABOUT.items() if k != "target"})
    assert r.status_code == 200 and r.json()["covers"] is None, "a file can be read before there is a map"


def test_the_contracts_stay_on_the_server(site, tmp_path):
    """They are a person's work and the map's: the copy the serverless site shows has neither."""
    from remitwatch import cloud
    saved(site)
    conn = api.db()
    try:
        assert not [t for t, *_ in cloud.serving_tables(conn) if t.startswith(("contract_", "imap_"))]
    finally:
        conn.close()
