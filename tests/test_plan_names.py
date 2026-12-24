"""What titles and pages call a plan read apart (the insurer map, unit 5).

A plan that pays fees of its own (an employer group, a product type or a named product read apart from its rate base:
Detector._plan_schedules) is named in an item's title by its insurer product's short name (insurer_key.display_label,
short: the family, its line of business and its type). A title never holds a group number, an internal label or a '#'
label: the letters to the payer quote it. A page names the plan in full in the item's plan_name: an employer group and a
coded product by a '#' label keyed with the store's salt (insurer_key.keyed_label), in words where the store has no salt,
never by the raw value. The dashboard's copy carries plan_name and never the salt, so both hosts show the same name. An
item of a line read in its payer group keeps its title, and no item's id or dollars change.

Everything here is invented: payer and plan names, group numbers, member numbers, NPIs, claim ids and amounts. Each test
runs on both kinds of store: the server's file and the serverless image held in memory."""
from __future__ import annotations

import os
import re
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import detect  # noqa: E402
from remitwatch import ema_reports as er  # noqa: E402
from remitwatch import insurer_key as ik  # noqa: E402
from tests.test_plan_rates import DR, claim, many, pcn, types, visit  # noqa: E402
from tests.test_product_rates import at_share, network, splits  # noqa: E402
from tests.test_sizes_and_rates import DOC, World, sv  # noqa: E402

GROUP = "G0000001"                          # an invented employer group number
GROUP_LABEL = ik.split_label("g", GROUP)    # its internal label: never on a page or in a title
PLAN = dict(group=GROUP, cls="TEST PPO HRA")
KEYED = re.compile(r"#[0-9a-f]{6}")


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


def world(tmp_path, kind: str, extra: list[str], *, cls: str = "TEST PPO HRA", per: tuple[int, int, int] = (20, 4, 4),
          salted: bool = False) -> tuple[World, detect.Detector]:
    """Anthem-like network fees (a biopsy $112.74, a visit $76.15, a destruction $73.45) and one employer plan (GROUP, a PPO
    product `cls`) paying 80 percent of them, read apart by its group, with the `extra` claims. `salted`: the store has its
    key salt (reading an EMA report makes it)."""
    w = World(tmp_path, kind)
    if salted:
        er.key_salt(w.store.conn)
    types(w, (DOC, "127.80", DR, 1))
    w.remit(network(100) + at_share(500, per, 0.8, group=GROUP, cls=cls) + extra, "20260601", payer="ANTHEM", payer_id="ANTTEST")
    det = w.run(today="2026-06-15")
    assert [(k[0], v) for k, v in splits(det).items()] == [("g", ("g", "Anthem / BCBS"))], splits(det)
    return w, det


def two(i: int, biopsy: str, destruction: str, **kw) -> str:
    """One claim of a biopsy (11102) and a destruction (17000), each allowed what it says."""
    return claim(i, sv("11102", "150.00", biopsy, biopsy, "1", f"CAS*CO*45*{150 - float(biopsy):.2f}~")
                 + sv("17000", "90.00", destruction, destruction, "1", f"CAS*CO*45*{90 - float(destruction):.2f}~"),
                 "240.00", f"{float(biopsy) + float(destruction):.2f}", **kw)


def titles(w: World) -> dict:
    return {(r["signal"], r["patient_control_number"]): (r["expected_cents"], r["shortfall_cents"], r["title"])
            for r in w.rows("category='underpayment'")}


def never_raw(text: str | None, *raw: str) -> None:
    for x in (GROUP, GROUP_LABEL, "#plan:") + raw:
        assert x not in (text or ""), (x, text)


# =============================================================================================== titles
def test_a_short_line_of_a_plan_read_apart_names_the_plan_in_its_title(tmp_path, kind):
    """The plan's biopsy allowed $78.92 is short of the plan's own $90.19: its title names the plan, 'Anthem commercial
    PPO', never the payer group, the group number or a label. A network biopsy allowed the same is short of $112.74 and
    keeps its title, which names its payer group. Each item's id is its line's: a title is no part of an id."""
    w, _det = world(tmp_path, kind, [visit(900, "11102", "150.00", "78.92"), visit(901, "11102", "150.00", "78.92", **PLAN)])
    assert titles(w) == {
        ("UNDERPAID_VS_OWN_RATE", pcn(900)): (11274, 3382, "11102 allowed $78.92 vs usual $112.74 (Anthem / BCBS)"),
        ("UNDERPAID_VS_OWN_RATE", pcn(901)): (9019, 1127, "11102 allowed $78.92 vs usual $90.19 (Anthem commercial PPO)")}, titles(w)
    for r in w.rows("category='underpayment'"):
        assert r["finding_id"] == detect._fid("UNDERPAID_VS_OWN_RATE", r["line_key"])
        never_raw(r["title"])
        assert not KEYED.search(r["title"]), r["title"]
    w.store.close()


def test_a_plans_highest_valued_procedure_cut_as_the_second_one_names_the_plan(tmp_path, kind):
    """The plan's biopsy (its own rate $90.19) cut to $45.10 on a claim whose destruction it paid in full ($58.76): on
    five other claims billing both, the payer ranked the biopsy first, so the full rate was due. The title names the plan."""
    w, _det = world(tmp_path, kind, [two(950 + k, "112.74", "36.73") for k in range(5)] + [two(960, "45.10", "58.76", **PLAN)])
    assert titles(w) == {("UNDERPAID_VS_OWN_RATE", pcn(960)): (
        # (with the biopsy paid first the destruction takes the half: $45.09 more less $29.38, as on a day of two claims below)
        9019, 1571, "11102 allowed $45.10 vs usual $90.19 (Anthem commercial PPO): cut as a second procedure although it is "
                    "the highest-valued one on the claim; $15.71 net with the other procedure")}, titles(w)
    w.store.close()


def test_a_plans_split_day_names_the_plan(tmp_path, kind):
    """A patient's biopsy and destruction of one day on two claims of the plan: the biopsy, the higher-valued at the plan's
    own rates ($90.19 against $58.76), cut to $45.10, the destruction paid in full. The day's item names the plan."""
    w, _det = world(tmp_path, kind, [visit(960, "11102", "150.00", "45.10", pat=960, dos="20260402", **PLAN),
                                     visit(961, "17000", "90.00", "58.76", pat=960, dos="20260402", **PLAN)], per=(20, 4, 20))
    assert titles(w) == {("UNDERPAID_VS_OWN_RATE", pcn(960)): (
        9019, 1571, "11102 allowed $45.10 vs usual $90.19 (Anthem commercial PPO): cut as a second procedure although it is "
                    "the highest-valued one that day; $15.71 net with the other claim")}, titles(w)
    w.store.close()


def test_a_routine_lower_amount_in_a_plan_read_apart_is_titled_by_the_plan(tmp_path, kind):
    """Five of the plan's biopsies allowed $81.17 against its own $90.19, and five network biopsies allowed $101.47 against
    $112.74: two routine-rate reviews. The plan's review names the plan; the network's names its payer group, as before."""
    w, _det = world(tmp_path, kind, many(700, 5, "11102", "150.00", "81.17", **PLAN) + many(800, 5, "11102", "150.00", "101.47"))
    # two reviews of one signal and no claim: listed, not keyed by (signal, claim)
    got = sorted((r["signal"], r["expected_cents"], r["shortfall_cents"], r["title"]) for r in w.rows("category='underpayment'"))
    assert got == [
        ("SECOND_RATE", 45095, 4510, "Anthem commercial PPO allowed 11102 at $81.17 instead of its usual $90.19 on 5 lines in 2026 "
                                     "(90% of usual)"),
        ("SECOND_RATE", 56370, 5635, "Anthem / BCBS allowed 11102 at $101.47 instead of its usual $112.74 on 5 lines in 2026 "
                                     "(90% of usual)")], got
    for r in w.rows("category='underpayment'"):
        never_raw(r["title"])
    w.store.close()


# =============================================================================================== pages
def names_of(w: World) -> dict:
    return {(r["signal"], r["patient_control_number"]): r["plan_name"] for r in w.rows("category='underpayment'")}


@pytest.mark.parametrize("salted", [False, True])
@pytest.mark.parametrize("cls", ["TEST PPO HRA", "TEST PPO 12345"])
def test_a_page_names_the_plan_by_keyed_labels_and_never_by_its_numbers(tmp_path, kind, salted, cls):
    """The item's plan_name: the line's product in full for a short line, the schedule read apart for a routine-rate review.
    An employer group and a coded product (a contract class with a run of digits) show a '#' label keyed with the store's
    salt; a store with no salt (it never read an EMA report) shows words only. Never the group number, the coded contract
    class or an internal label. A line read in its payer group has no plan_name."""
    plan = dict(group=GROUP, cls=cls)
    w, _det = world(tmp_path, kind, [visit(900, "11102", "150.00", "78.92"), visit(901, "11102", "150.00", "78.92", **plan)]
                    + many(700, 5, "11102", "150.00", "81.17", **plan), cls=cls, salted=salted)
    salt = er.stored_salt(w.store.conn)
    assert (salt is not None) == salted
    group = f"group {ik.keyed_label(salt, 'g', GROUP_LABEL)}" if salted else "an employer group"
    coded_label = ik.split_label("c", ik.normalize_cc(cls))
    product = ("(TEST PPO HRA)" if cls == "TEST PPO HRA"
               else f"(plan {ik.keyed_label(salt, 'c', coded_label)})" if salted else "(a coded plan)")
    assert names_of(w) == {("UNDERPAID_VS_OWN_RATE", pcn(900)): None,
                           ("UNDERPAID_VS_OWN_RATE", pcn(901)): f"Anthem commercial PPO {product}, {group}",
                           ("SECOND_RATE", None): f"Anthem commercial, {group}"}, names_of(w)
    # '#' labels: the group's, and the coded product's on the short line's full name; none without the salt
    keyed = {("UNDERPAID_VS_OWN_RATE", pcn(901)): 1 + (cls != "TEST PPO HRA"), ("SECOND_RATE", None): 1}
    for k, name in names_of(w).items():
        never_raw(name, "12345", coded_label)
        assert len(KEYED.findall(name or "")) == (keyed.get(k, 0) if salted else 0), (k, name)
    w.store.close()


def _site(w: World, tmp_path, monkeypatch, host: str):
    """The dashboard over the world's store: on a server (the store itself, as a file) or on Vercel (the dashboard's copy,
    built from the store the run holds, as the run saves it to the state folder)."""
    from fastapi.testclient import TestClient

    import remitwatch.api as api
    from remitwatch import cloud
    from remitwatch.state import LocalState
    for k in ("DROPBOX_APP_KEY", "DROPBOX_APP_SECRET", "DROPBOX_REFRESH_TOKEN", "REMITWATCH_STATE_DIR", "SRFAX_ACCESS_ID",
              "SRFAX_ACCESS_PWD", "ANTHROPIC_API_KEY", "MODMED_CLIENT_ID", "VERCEL", "VERCEL_ENV", "CRON_SECRET", "REMITWATCH_EMA_LEDGER"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("REMITWATCH_TMP", str(tmp_path / "scratch"))
    db = str(tmp_path / "site.sqlite")
    dst = sqlite3.connect(db)
    try:
        w.store.conn.backup(dst)
    finally:
        dst.close()
    monkeypatch.setattr(api, "PASSWORD", "")
    monkeypatch.setattr(api, "SHOW_PHI", False)
    monkeypatch.setattr(api, "DB_PATH", db)
    api.ensure_server_schema(db)
    if host == "serverless":
        state_dir = str(tmp_path / "state")
        cloud.save_serving(LocalState(state_dir), w.store.conn)
        monkeypatch.setenv("REMITWATCH_MODE", "serverless")
        monkeypatch.setenv("REMITWATCH_STATE_DIR", state_dir)
        monkeypatch.setattr(cloud, "SERVING_COPY", cloud.ServingCopy())
    else:
        monkeypatch.setenv("REMITWATCH_MODE", "server")
    return TestClient(api.app)


@pytest.mark.parametrize("host", ["server", "serverless"])
def test_both_hosts_show_the_plans_keyed_name_and_never_its_group_number(tmp_path, kind, monkeypatch, host):
    """The store holds its salt. The server's pages read the store; the serverless site's read the dashboard's copy, which
    never holds the salt: both show each item's plan_name keyed with the store's salt, and no page answer holds the group
    number or the salt. The short line's answer holds no internal label either."""
    from remitwatch import cloud
    w, _det = world(tmp_path, kind, [visit(901, "11102", "150.00", "78.92", **PLAN)] + many(700, 5, "11102", "150.00", "81.17", **PLAN),
                    salted=True)
    salt = er.stored_salt(w.store.conn)
    group = f"group {ik.keyed_label(salt, 'g', GROUP_LABEL)}"
    want = {r["finding_id"]: (r["signal"], r["plan_name"]) for r in w.rows("category='underpayment'")}
    assert sorted(want.values()) == [("SECOND_RATE", f"Anthem commercial, {group}"),
                                     ("UNDERPAID_VS_OWN_RATE", f"Anthem commercial PPO (TEST PPO HRA), {group}")], want
    c = _site(w, tmp_path, monkeypatch, host)
    for fid, (signal, name) in want.items():
        res = c.get(f"/api/findings/{fid}")
        assert res.status_code == 200, res.text[:300]
        assert res.json()["finding"]["plan_name"] == name
        assert GROUP not in res.text and salt.hex() not in res.text
        if signal == "UNDERPAID_VS_OWN_RATE":
            assert GROUP_LABEL not in res.text
    if host == "serverless":
        copy = sqlite3.connect(cloud.SERVING_COPY.path)
        try:
            assert copy.execute("SELECT COUNT(*) FROM meta WHERE key LIKE 'ema:key_salt%'").fetchone()[0] == 0
            assert sorted(r[0] for r in copy.execute("SELECT plan_name FROM findings WHERE plan_name IS NOT NULL")) == sorted(
                n for _s, n in want.values())
        finally:
            copy.close()
    w.store.close()


def test_the_dashboards_copy_is_built_again_for_the_maps_columns():
    """The insurer map adds the plan each item's fees are read in (findings.plan_name) and how each clinician was typed
    (provider_tiers.source) to what the dashboard's copy holds: a copy built before holds neither, so the build is raised
    (cloud.SERVING_BUILD 21, one above the money audit's 20). A label only: the decision log does not track it."""
    from remitwatch import cloud, runlog
    assert int(cloud.SERVING_BUILD) >= 21           # a later build keeps it
    assert detect.EXTRA_FINDING_COLS["plan_name"] == "TEXT" and "plan_name" not in runlog.TRACKED
    conn = sqlite3.connect(":memory:")
    detect.ensure_schema(conn)
    assert "source" in {r[1] for r in conn.execute("PRAGMA table_info(provider_tiers)")}
    assert {"findings", "provider_tiers"} <= {t for t, _cols, _where in cloud.SERVING_TABLES}

