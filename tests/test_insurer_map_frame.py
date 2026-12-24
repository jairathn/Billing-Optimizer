"""The frame of the insurer map (remitwatch/insurer_map.py): the tables, whether the map is there or has to be made, the keyed
ids and the shapes of the answers. The six parts built on it start from these."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections import Counter

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import activity, calculator, codes, detect, insights, insurer_key, insurer_map as im  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from tests import imap_world as world  # noqa: E402
from tests.test_sizes_and_rates import World, clean  # noqa: E402

# the design's tables, column by column: a column added or renamed here has to be added in every part that reads it
COLUMNS = {
    "imap_plans": "plan_id insurer_id insurer lob kind negotiable ptype name short_name payer_names list_id fold folded patients "
                  "first_month last_month plan_key",
    "imap_uses": "plan_id use lines paid_cents year_lines year_charge_cents year_allowed_cents year_paid_cents year_patient_cents",
    "imap_lists": "list_id base name apart plans",
    "imap_list_prices": "list_id year code part place price_cents lines share lines_all middle_cents pa_np_cents pa_np_how",
    "imap_cells": "cell_id plan_id code part place clinician group_name year_lines year_units year_charge_cents year_allowed_cents "
                  "year_older_cents year_paid_cents year_patient_cents price_year price_cents price_from price_lines price_share list_cents last_cents "
                  "last_list_cents medicare_cents medicare_last_cents medicare_next_cents medicare_from few_patients medicare_years "
                  "moved_month moved_from_cents year_moved_cents",
    "imap_lines": "cell_id year per_cents line_key priced npi office_id day units charge_cents beside",
    "imap_offices": "office_id name state",
    "imap_items": "finding_id plan_id list_id code signal",
}


@pytest.fixture(params=["file", "compact"])
def store(request, tmp_path):
    st = Store(str(tmp_path / "s.sqlite")) if request.param == "file" else Store(":memory:", compact=True)
    yield st
    st.close()


def _tables(conn) -> dict[str, str]:
    return {r[0]: r[1] for r in conn.execute("SELECT name, sql FROM sqlite_master WHERE name LIKE '%imap%' AND sql IS NOT NULL")}


def _meta(conn, key: str, value: dict) -> None:
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, json.dumps(value)))


def _a_line(conn) -> None:
    conn.execute("INSERT INTO lines (line_key) VALUES ('k1')")


# ============================================================================================================= the tables
def test_the_tables_are_the_designs_on_either_kind_of_store(store):
    assert im.ensure_schema(store.conn)
    assert set(COLUMNS) == set(im.TABLES)
    for table, want in COLUMNS.items():
        assert [r[1] for r in store.conn.execute(f"PRAGMA table_info({table})")] == want.split(), table
    keys = {t: [r[1] for r in sorted(store.conn.execute(f"PRAGMA table_info({t})"), key=lambda r: r[5]) if r[5]] for t in COLUMNS}
    assert keys == {"imap_plans": ["plan_id"], "imap_uses": ["plan_id", "use"], "imap_lists": ["list_id"], "imap_cells": ["cell_id"],
                    "imap_list_prices": ["list_id", "year", "code", "part", "place"], "imap_offices": ["office_id"],
                    "imap_lines": ["cell_id", "year", "per_cents", "line_key"], "imap_items": ["finding_id"]}


def test_a_second_call_changes_nothing(store):
    im.ensure_schema(store.conn)
    store.conn.execute("INSERT INTO imap_offices VALUES (1, 'Office A', 'KY')")
    _meta(store.conn, im.INFO_KEY, {"version": im.VERSION})
    store.conn.commit()
    before = _tables(store.conn)
    changes = store.conn.total_changes
    assert im.ensure_schema(store.conn)
    assert (_tables(store.conn), store.conn.total_changes) == (before, changes)
    assert store.conn.execute("SELECT COUNT(*) FROM imap_offices").fetchone()[0] == 1


def test_it_leaves_the_callers_transaction_alone(store):
    """The build replaces every table in one transaction, so making the tables may not commit half of it."""
    im.ensure_schema(store.conn)
    store.conn.commit()
    store.conn.execute("INSERT INTO imap_offices VALUES (1, 'Office A', 'KY')")
    im.ensure_schema(store.conn)
    assert store.conn.in_transaction
    store.conn.rollback()
    assert store.conn.execute("SELECT COUNT(*) FROM imap_offices").fetchone()[0] == 0


def test_tables_of_another_version_are_made_again_empty(store):
    im.ensure_schema(store.conn)
    store.conn.execute("DROP TABLE imap_items")
    store.conn.execute("CREATE TABLE imap_items (finding_id TEXT, an_old_column TEXT)")
    store.conn.execute("INSERT INTO imap_offices VALUES (1, 'Office A', 'KY')")
    _meta(store.conn, im.INFO_KEY, {"version": "0"})
    im.ensure_schema(store.conn)
    assert [r[1] for r in store.conn.execute("PRAGMA table_info(imap_items)")] == COLUMNS["imap_items"].split()
    assert store.conn.execute("SELECT COUNT(*) FROM imap_offices").fetchone()[0] == 0
    assert im.info(store.conn) == {}


def test_the_serverless_site_gets_no_tables_and_no_map(store, monkeypatch):
    monkeypatch.setenv("REMITWATCH_MODE", "serverless")
    _a_line(store.conn)
    _meta(store.conn, im.INFO_KEY, {"version": im.VERSION})
    assert im.ensure_schema(store.conn) is False and not _tables(store.conn)
    assert im.info(store.conn) == {} and im.stale(store.conn) is False


# ========================================================================================== is it there, does it have to be made
def test_info_is_there_only_for_a_build_of_this_version(store):
    assert im.info(store.conn) == {}
    _meta(store.conn, im.INFO_KEY, {"version": "0", "run_id": "r1"})
    assert im.info(store.conn) == {}
    _meta(store.conn, im.INFO_KEY, {"version": im.VERSION, "run_id": "r1"})
    assert im.info(store.conn) == {"version": im.VERSION, "run_id": "r1"}
    store.conn.execute("UPDATE meta SET value='{\"version\":' WHERE key=?", (im.INFO_KEY,))      # cut short
    assert im.info(store.conn) == {}


def test_stale_asks_once_and_never_again_after_a_failed_build(store):
    assert not im.stale(store.conn), "a store with no lines has nothing to make a map of"
    _a_line(store.conn)
    assert im.stale(store.conn), "never built"
    assert not im.stale(store.conn, ["audit", "activity"]), "the cycle put off its optional steps"
    assert im.stale(store.conn, ["audit"])
    _meta(store.conn, im.ERROR_KEY, {"version": im.VERSION, "type": "ValueError"})
    assert not im.stale(store.conn), "a build that keeps failing would start a full analysis every cycle"
    _meta(store.conn, im.ERROR_KEY, {"version": "0", "type": "ValueError"})
    assert im.stale(store.conn), "the failed try was another version's"
    _meta(store.conn, im.INFO_KEY, {"version": "0"})
    assert im.stale(store.conn), "the tables are another version's"
    _meta(store.conn, im.INFO_KEY, {"version": im.VERSION})
    assert not im.stale(store.conn), "built"


def test_stale_and_info_on_a_database_with_no_tables():
    import sqlite3
    conn = sqlite3.connect(":memory:")
    assert im.info(conn) == {} and im.last_error(conn) == {} and im.stale(conn) is False


def test_refresh_makes_the_tables_and_never_raises(store, monkeypatch):
    run = detect.Detector(store, "r")
    run.run()
    im.refresh(run)
    assert set(COLUMNS) <= set(_tables(store.conn))
    assert im.info(store.conn)["run_id"] == "r"

    def broken(_conn):
        raise OSError("disk full")
    caught = []
    monkeypatch.setattr(im, "ensure_schema", broken)
    monkeypatch.setattr(im.runlog, "caught", lambda exc, step, **_k: caught.append((type(exc).__name__, step)))
    im.refresh(run)
    assert caught == [("OSError", "insurer_map")]


# ================================================================================================= the parts with a file of their own
class _Part:
    """A part of the map as insurer_map.BESIDE has them: a table of two columns, and rows that `make` gives (or raises)."""

    def __init__(self, table: str, make):
        self.TABLES, self.DDL, self.work = (table,), (f"CREATE TABLE IF NOT EXISTS {table} (a INTEGER PRIMARY KEY, b TEXT)",), make


def _broken(_build):
    raise ZeroDivisionError("CB0000001C017")


def test_a_part_is_made_with_the_map_and_one_that_fails_costs_only_itself(store, monkeypatch):
    caught = []
    monkeypatch.setattr(im.runlog, "caught", lambda exc, step, **_k: caught.append((type(exc).__name__, step)))
    made = {"insurer_moves": _Part("imap_one", lambda build: {"imap_one": [(1, build.det.run_id)]}), "insurer_signs": _Part("imap_two", _broken),
            "insurer_center": _Part("imap_three", lambda _build: {"imap_offices": [(1, "Office A", "KY")]})}
    monkeypatch.setattr(im, "beside", lambda: made)
    for run in ("r1", "r2"):
        det = detect.Detector(store, run)
        det.run()
        im.refresh(det)
        assert _all(store.conn, "SELECT a, b FROM imap_one") == [(1, run)], "made anew each time, whole"
    assert _all(store.conn, "SELECT COUNT(*) FROM imap_two") == _all(store.conn, "SELECT COUNT(*) FROM imap_offices") == [(0,)]
    kept = im.info(store.conn)
    assert kept["run_id"] == "r2" and kept["parts"] == {"insurer_moves": "", "insurer_signs": "ZeroDivisionError", "insurer_center": "WrongTotal"}
    assert [im.part_failed(kept, p) for p in (*made, "another")] == ["", "ZeroDivisionError", "WrongTotal", ""] and im.part_failed({}, "insurer_moves") == ""
    assert caught == [("ZeroDivisionError", "insurer_map.insurer_signs"), ("WrongTotal", "insurer_map.insurer_center")] * 2
    assert "CB0000001" not in json.dumps(kept)
    # a good row of the last build does not stay where this one's part failed; and another version's tables go, the parts' too
    made["insurer_moves"].work = _broken
    det.run_id = "r3"
    im.refresh(det)
    assert _all(store.conn, "SELECT COUNT(*) FROM imap_one") == [(0,)] and im.info(store.conn)["run_id"] == "r3"
    store.conn.execute("DROP TABLE imap_two")
    store.conn.execute("CREATE TABLE imap_two (an_old_column TEXT)")
    _meta(store.conn, im.INFO_KEY, {"version": "0"})
    im.ensure_schema(store.conn)
    assert [r[1] for r in store.conn.execute("PRAGMA table_info(imap_two)")] == ["a", "b"]


@pytest.mark.parametrize("rows, error", [([(1, "one"), (1, "two")], "IntegrityError"), ([(1, "one", "a third")], "ProgrammingError"), ([(2 ** 70, "one")], "OverflowError")])
def test_rows_that_cannot_be_written_cost_only_their_own_part(store, monkeypatch, rows, error):
    """What a part gives is whole before anything is written, but the store can still refuse a row (its key twice, a column too many). The rest of
    the new map is saved all the same, and no row of that part stays."""
    caught = []
    monkeypatch.setattr(im.runlog, "caught", lambda exc, step, **_k: caught.append((type(exc).__name__, step)))
    good = {"insurer_moves": _Part("imap_one", lambda build: {"imap_one": [(1, build.det.run_id)]}),
            "insurer_signs": _Part("imap_two", lambda build: {"imap_two": [(7, build.det.run_id)]}),
            "insurer_center": _Part("imap_three", lambda build: {"imap_three": [(9, build.det.run_id)]})}
    monkeypatch.setattr(im, "beside", lambda: good)
    det = detect.Detector(store, "r1")
    det.run()
    im.refresh(det)
    good["insurer_signs"].work = lambda _build: {"imap_two": rows}
    det.run_id = "r2"
    im.refresh(det)
    kept = im.info(store.conn)
    assert (kept["run_id"], kept["parts"], im.last_error(store.conn)) == ("r2", {"insurer_moves": "", "insurer_signs": error, "insurer_center": ""}, {})
    assert [_all(store.conn, f"SELECT a, b FROM {t}") for t in ("imap_one", "imap_two", "imap_three")] == [[(1, "r2")], [], [(9, "r2")]]
    assert caught == [(error, "insurer_map.insurer_signs")]


def test_every_part_that_the_map_names_is_there():
    for name, part in im.beside().items():
        assert part.__name__ == f"remitwatch.{name}" and callable(part.work) and len(part.TABLES) == len(part.DDL), name
        assert all(t.startswith("imap_") and t not in im.TABLES for t in part.TABLES), name


# ==================================================================================================================== the ids
def test_ids_are_keyed_and_the_key_is_made_once(store):
    key = im.map_key(store.conn)
    assert len(key) == 16 and im.map_key(store.conn) == key
    plan = ("Aetna", "commercial", "PPO", "c0123", "Aetna")
    ids = [im.plan_id(key, *plan), im.plan_id(key, *plan[:4], "Aetna#plan:c0123"), im.plan_id(key, "Aetna", "commercial"),
           im.plan_id(key, "Aetna", "commercial", fold="lob"), im.insurer_id(key, "Aetna"), im.list_id(key, "Aetna")]
    assert all(re.fullmatch(r"[0-9a-f]{12}", i) for i in ids) and len(set(ids)) == len(ids)
    assert im.plan_id(key, *plan) == ids[0]
    assert im.plan_id(bytes(16), *plan) != ids[0], "a guess cannot be tested without the key"
    assert im.keyed_id(key, "plan", "a", "b|c") != im.keyed_id(key, "plan", "a|b", "c")
    assert im.keyed_id(key, "plan", None) == im.keyed_id(key, "plan", "")


# =============================================================================================== the numbers detection owns
def test_twenty_and_five_lines_are_what_detection_asks_for(tmp_path):
    """detect.py writes both as bare numbers, so the map's own names for them are held to what its two functions do."""
    w = World(tmp_path, "file")
    w.remit(clean(100, im.FEW_LINES, "99213", "160.00", "72.00") + clean(200, im.FEW_LINES - 1, "99214", "230.00", "100.00"), "20260410")
    det = w.run("2026-05-01")
    assert {k[2] for k in det.yard} == {"99213"}
    assert det._backed({"n": im.PRICE_LINES}) and not det._backed({"n": im.PRICE_LINES - 1})
    w.store.close()


def test_the_words_cover_the_values_other_modules_give():
    assert tuple(im.PARTS) == detect.RATE_COMPONENTS and set(im.YEAR_USES) < set(im.USES) and im.PRICED_USE in im.USES
    assert {codes.pos_class(p) for p in ("11", "22", None)} == set(im.PLACES) - {"center"}
    payers = (("Aetna", "commercial"), ("Humana Medicaid", "medicaid"), ("Medicaid KY", "medicaid"))
    assert {calculator._negotiable(*p) for p in payers} == set(im.NEGOTIABLE)
    assert set(im.CONTRACT_SIGNALS) <= set(detect.OWNER_WORK_SIGNALS) and not set(im.CONTRACT_SIGNALS) & set(im.ITEM_SIGNALS)
    assert set(im.APART) == set(im.GROUPS) - {"services"} and set(im.COMPARED_FROM) < set(im.PRICE_FROM)


@pytest.mark.parametrize("code, group", [("99213", "services"), ("88305", "services"), ("j3301", "drugs"), ("Q4101", "skin"), ("15271", "skin"),
                                         ("C9399", "drugs"), ("77427", "radiation"), ("G6012", "radiation"), ("", "services"), (None, "services"),
                                         ("J3301 JZ", "drugs"), ("J3301-JZ", "drugs"), ("hc:j3301:jz", "drugs"), ("Q4101 JZ", "skin"),
                                         ("77427 26", "radiation"), ("99213 25", "services"), ("J33012", "services")])
def test_the_group_of_a_code(code, group):
    assert im.group_of(code) == group


def test_a_figure_is_rounded_the_same_everywhere():
    assert [im.rounded(*x) for x in ((5, 2), (-5, 2), (7, 3), (-7, 3), (0, 9), (10 ** 15 + 1, 2))] == [3, -2, 2, -2, 0, 5 * 10 ** 14 + 1]


# ================================================================================================================= the shapes
SIMPLE = {"flag", "text", "count", "number", "cents", "share", "id", "year", "month", "day", "time"}


def test_every_field_has_a_type_somebody_can_check():
    for shape, fields in im.SHAPES.items():
        for name, (kind, _null, _words) in fields.items():
            assert kind.strip("[]").rstrip("?") in SIMPLE | set(im.CHOICES) | set(im.SHAPES), (shape, name, kind)
    assert {v for v in im.ANSWERS.values()} <= set(im.SHAPES)
    for answer in im.ANSWERS.values():
        assert set(im.SHAPES["Answer"]) < set(im.SHAPES[answer]), answer


def test_the_designs_fields_are_all_in_the_shapes():
    """The fields the design fixes by name (6.2): a part written from the design finds each of them."""
    plan = """plan_id insurer_id name insurer lob kind negotiable ptype list_id list_name fold folded patients year_allowed_cents share
              compared_cents compared_share pct others_pct others_n change medicare_change gain_cents below_cents above_cents
              insurer_part_cents open_n open_cents waiting_n note"""
    code = """code family part place clinician group units allowed_cents price_cents price_from price_year price_lines price_share
              list_cents last_cents change medicare_cents medicare_next_cents medicare_from against_cents pct others_cents others_n
              gain_cents at_charge few_patients amounts note contract_cents"""
    assert set(plan.split()) <= set(im.SHAPES["PlanRow"]) and set(code.split()) <= set(im.SHAPES["CodeRow"])
    assert set(im.SHAPES["Answer"]) == set("ready message built_at months price_year behind against".split())
    assert set(im.SHAPES["Months"]) == {"from", "to", "n"} and set(im.SHAPES["Behind"]) == {"map_run", "newest_run"}
    assert set(im.SHAPES["Against"]) == {"kind", "pct", "plan_id", "words"}


def test_the_module_does_not_bring_in_the_web_app():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    look = "import sys; import remitwatch.insurer_map; print('fastapi' in sys.modules, 'remitwatch.api' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", look], capture_output=True, text=True, cwd=root, env=dict(os.environ, PYTHONPATH=root))
    assert out.stdout.split() == ["False", "False"], out.stderr


# ============================================================================================ the invented practice (imap_world)
@pytest.fixture(scope="module", params=["file", "compact"])
def forms(request, tmp_path_factory):
    """Both forms of the practice, each in a store of its own of the same kind: its remittances loaded and analysed (with that
    run of the detector), and its rows ready made."""
    folder = tmp_path_factory.mktemp("practice")
    loaded, ready = (Store(str(folder / f"{n}.sqlite")) if request.param == "file" else Store(":memory:", compact=True) for n in "ab")
    world.load(loaded)
    det = detect.Detector(loaded, world.RUN, today=world.TODAY)
    det.run()
    activity.refresh(loaded, log=lambda *_a: None)
    world.write_rows(ready.conn)
    yield loaded.conn, det, ready.conn
    loaded.close()
    ready.close()


def _all(conn, sql: str, *args) -> list[tuple]:
    return [tuple(r) for r in conn.execute(sql, args)]


def test_detection_reads_every_line_as_the_practice_says(forms):
    """The remittances are the practice of the tables in imap_world: a run of the detector on them gives each line the plan,
    the price list, the clinician, the office's state and the price of its row there."""
    conn, det, _ready = forms
    want = {(world.claim_id(l.claim), l.paid_on): l for l in world.lines()}
    assert len(det.lines) == len(want) == _all(conn, "SELECT COUNT(*) FROM lines")[0][0] - 1, "one remittance came twice"
    assert insights.fee_months(detect.feed_date(conn, world.TODAY)) == world.MONTHS
    for r in det.lines:
        l = want.pop((r["patient_control_number"], r["payment_date"]))
        p, got, price = world.PLANS[l.plan], det.products[r.iprod], det._rate_line(r)
        assert (insurer_key.display_label(got), insurer_key.display_label(got, short=True)) == (p.name, p.short)
        assert (got.family, got.lob, got.ptype, det._rate_group(r)) == (p.insurer, p.lob, p.ptype, p.price_list)
        assert (insurer_key.KIND_OF_LOB[got.lob], calculator._negotiable(got.rate_base, got.rate_kind)) == (p.kind, p.negotiable), p.name
        assert (r.get("allowed_cents") or 0, r["paid_cents"], r["charge_cents"]) == (l.allowed or 0, l.paid, l.charge), l
        assert (price[0] if price else None) == (l.per if l.priced or l.use == "replaced" else None), l     # (the map leaves the second out)
        assert det._office_state(r) == (world.OFFICES[l.office][1] if l.office else None), l
        stands = l.paid > 0 and l.use not in ("replaced", "second")
        assert not stands or det.standing.get(r["line_key"]) == l.paid, l
        assert l.use != "replaced" or not det.standing.get(r["line_key"])
        # the ids a build makes of what detection says are those of the answers
        row = next((x for x in world.tables()["imap_plans"] if x["plan_id"] == world.plan_id(l.plan)), None)
        key, group = im.map_key(conn), det._rate_group(r)
        plan = im.plan_id(key, got.family, got.lob, got.ptype, got.cc_label, group) if not (row and row["fold"]) \
            else im.plan_id(key, got.family, got.lob, rate_group=group, fold=row["fold"])
        # (one Medicare Supplement carrier's price is none of another's: such a plan is on no price list)
        assert row is None and l.plan == "tiny" or (row["plan_id"], row["insurer_id"], row["list_id"]) == (
            plan, im.insurer_id(key, got.family), im.list_id(key, group) if l.plan != "second" else None), l.plan
    assert not want
    assert det.provider_tier == {p.npi: "nonphysician" if p.clinician == "pa_np" else "physician" for p in world.PEOPLE.values()}
    known = world.CODES | world.NEVER_BILLED
    assert {c: activity.FAMILY_LABEL[activity.service_family(c)] for c in known} == {c: v[1] for c, v in known.items()}
    assert {c: detect.professional_service(c) for c in known} == {c: v[2] for c, v in known.items()}
    assert {c for c in world.CODES if im.group_of(c) != "services"} == set(world.DRUGS)


def test_the_price_lists_are_detections_own_record(forms):
    """...but for the one payment the insurer took back, which detection reads a price on and the map does not."""
    conn, det, ready = forms
    named = {im.list_id(im.map_key(conn), p.price_list) for k, p in world.PLANS.items() if world.plan_id(k)}
    taken_back = Counter((world.PLANS[l.plan].price_list, l.served[:4], l.code) for l in world.lines() if l.use == "replaced")
    want = []
    for (group, year, code, place, part), r in det.yard.items():
        pa, back = det._np_rate(r, group, year, det.kind_of_group[group], code), taken_back[group, year, code]
        want.append((im.list_id(im.map_key(conn), group), year, code, part, place, r["mode"], r["n"] - back, round(r["share"], 4), r["n_all"] - back,
                     r["mid"], *pa))
    got = _all(ready, "SELECT * FROM imap_list_prices")
    assert sorted(got) == sorted(w for w in want if w[0] in named) and len(got) > 20


def test_both_forms_hold_the_same_remittances_clinicians_and_items(forms):
    loaded, _det, ready = forms
    lines = """SELECT t.superseded, t.payer_name, t.payer_id, t.payment_date, c.patient_control_number, c.claim_status_code, c.contract_class,
        c.claim_filing_indicator, c.patient_last, c.patient_first, c.patient_id, c.facility_type_code, c.charge_cents, c.paid_cents,
        c.patient_responsibility_cents, l.procedure_code, l.modifiers, l.modifier_1, l.service_date, l.paid_units, l.charge_cents,
        l.paid_cents, l.allowed_cents, l.claim_status_code, l.payer_name, l.payment_date, l.rendering_provider_npi,
        (SELECT GROUP_CONCAT(x) FROM (SELECT a.group_code || a.reason_code || ':' || a.amount_cents AS x FROM adjustments a
                                      WHERE a.line_key = l.line_key ORDER BY 1))
        FROM lines l JOIN claims c ON c.claim_key = l.claim_key JOIN transactions t ON t.transaction_key = l.transaction_key"""
    got, want = (sorted(_all(c, lines), key=repr) for c in (ready, loaded))
    assert got == want and len(got) == len(world.lines()) + 1
    people = "SELECT provider_id, name, kind, tier FROM provider_roster ORDER BY 1"
    assert _all(ready, people) == _all(loaded, people)
    # the items: detection makes the same four, and since then a person has sent an appeal for the last short payment
    items = f"""SELECT signal, title, patient_control_number, procedure_code, year, payer_group, expected_cents, shortfall_cents, appeal_deadline,
        status, work_state FROM findings WHERE signal IN {im.ITEM_SIGNALS + im.CONTRACT_SIGNALS} ORDER BY 1, 3"""
    got, want = _all(ready, items), _all(loaded, items)
    assert got[-1][-2:] == ("appealed", "waiting") and want[-1][-2:] == ("open", "work_now")
    assert [r[:-2] for r in got] == [r[:-2] for r in want] and got[:-1] == want[:-1] and len(got) == 4


def test_the_ready_made_rows_add_up(forms):
    """What a good build leaves: every line on file has one use, the plans' money is their code rows' money, and each code row is
    its lines (the design's checks, 4.4)."""
    _loaded, _det, conn = forms
    assert {t for t in im.TABLES if not _all(conn, f"SELECT 1 FROM {t}")} == set()
    info = im.info(conn)
    assert world.misfits(info, "Info") == [] and info["run_id"] == world.RUN and not im.stale(conn) and not im.last_error(conn)
    stand = "FROM lines l JOIN transactions t ON t.transaction_key = l.transaction_key WHERE t.superseded = "
    on_file = _all(conn, "SELECT COUNT(*), SUM(l.paid_cents) " + stand + "0")
    assert _all(conn, "SELECT SUM(lines), SUM(paid_cents) FROM imap_uses") == on_file == [(info["lines"], info["paid_cents"])]
    assert _all(conn, "SELECT COUNT(*), SUM(l.paid_cents) " + stand + "1") == [(info["copies_lines"], info["copies_paid_cents"])]
    sums = ", ".join(f"SUM(year_{x})" for x in ("lines", "charge_cents", "allowed_cents", "paid_cents", "patient_cents"))
    by_plan = "GROUP BY plan_id HAVING SUM(year_lines) ORDER BY 1"
    by_use = _all(conn, f"SELECT plan_id, {sums} FROM imap_uses WHERE use IN {im.YEAR_USES} AND plan_id <> '' {by_plan}")
    assert by_use == _all(conn, f"SELECT plan_id, {sums} FROM imap_cells {by_plan}") and by_use
    # a code row is its lines: those of the 12 months and those a price is read on
    held = """SELECT c.cell_id, c.year_lines, c.year_allowed_cents, c.year_paid_cents, SUM(l.payment_date >= ? AND l.payment_date < ?),
        SUM(CASE WHEN l.payment_date >= ? AND l.payment_date < ? THEN l.allowed_cents ELSE 0 END),
        SUM(CASE WHEN l.payment_date >= ? AND l.payment_date < ? THEN l.paid_cents ELSE 0 END), MAX(l.procedure_code <> c.code),
        c.year_older_cents, SUM(CASE WHEN l.payment_date >= ? AND l.payment_date < ? AND substr(l.service_date, 1, 4) < c.price_year
                                THEN l.allowed_cents ELSE 0 END)
        FROM imap_cells c JOIN imap_lines m ON m.cell_id = c.cell_id JOIN lines l ON l.line_key = m.line_key
        WHERE l.line_key NOT IN (SELECT line_key FROM lines WHERE claim_status_code = '1' AND patient_control_number IN (
            SELECT patient_control_number FROM lines WHERE claim_status_code = '22') AND payment_date < '2026-04-01')
        GROUP BY c.cell_id"""
    cells = _all(conn, held, *("2025-12-01", "2026-12-01") * 4)
    assert len(cells) == info["cells"] and all((r[1:4], r[7], r[8]) == (r[4:7], 0, r[9]) for r in cells) and any(r[8] for r in cells)
    assert _all(conn, "SELECT COUNT(*), COUNT(DISTINCT line_key) FROM imap_lines WHERE line_key IN (SELECT line_key FROM lines)") == [
        (len(world.tables()["imap_lines"]),) * 2]
    assert not _all(conn, """SELECT 1 FROM imap_items WHERE finding_id NOT IN (SELECT finding_id FROM findings)
                                 OR list_id NOT IN (SELECT list_id FROM imap_lists) OR (plan_id IS NULL) <> (signal = 'CONTRACT_RATE_GAP')""")
    for table in ("imap_cells", "imap_items"):
        assert not _all(conn, f"SELECT 1 FROM {table} WHERE plan_id NOT IN (SELECT plan_id FROM imap_plans)")


def test_a_builds_rows_can_be_held_to_the_practices(store):
    """wrong_rows is the test of the build to come: it names each row that differs, whatever numbers and keys a build uses."""
    world.write_rows(store.conn)
    conn = store.conn
    for sql in ("UPDATE imap_cells SET cell_id = cell_id + 500", "UPDATE imap_lines SET cell_id = cell_id + 500",
                "UPDATE imap_moves SET cell_id = cell_id + 500",
                "UPDATE imap_offices SET office_id = office_id + 7", "UPDATE imap_lines SET office_id = office_id + 7",
                "UPDATE findings SET finding_id = 'f' || finding_id", "UPDATE imap_items SET finding_id = 'f' || finding_id"):
        conn.execute(sql)
    assert world.wrong_rows(conn) == []
    row = "FROM imap_cells WHERE code = '11200'"
    plan = _all(conn, f"SELECT plan_id {row}")[0][0]
    conn.execute(f"UPDATE imap_cells SET price_cents = 7600 WHERE cell_id = (SELECT cell_id {row})")
    conn.execute(f"DELETE FROM imap_lines WHERE cell_id = (SELECT cell_id {row}) AND line_key IN (SELECT MIN(line_key) FROM imap_lines "
                 f"WHERE cell_id = (SELECT cell_id {row}))")
    conn.execute("INSERT INTO imap_uses (plan_id, use) VALUES ('', 'orphan')")
    conn.execute("UPDATE meta SET value = json_set(value, '$.lines', 859) WHERE key = ?", (im.INFO_KEY,))
    wrong = world.wrong_rows(conn)
    assert wrong[0] == "lines: 859, not 884" and f"imap_cells.{plan} 11200  office physician.price_cents: 7600, not 7500" in wrong
    assert "imap_uses. orphan: not expected" in wrong and sum(w.startswith("imap_lines.") and w.endswith(": missing") for w in wrong) == 1
    assert len(wrong) == 4


def test_a_build_that_stopped_leaves_the_last_good_figures(store):
    world.write_rows(store.conn, "behind")
    assert im.info(store.conn)["run_id"] == world.RUN and not im.stale(store.conn)
    assert world.misfits(im.last_error(store.conn), "Failed") == []
    assert _all(store.conn, "SELECT run_id FROM detection_runs ORDER BY finished_at DESC LIMIT 1") == [(world.NEWER_RUN,)]


def test_the_practice_holds_the_cases_the_parts_need():
    """One of each, so that a part written against it meets them all."""
    t = world.tables()
    rows = {k: next((r for r in t["imap_plans"] if r["plan_id"] == world.plan_id(k)), None) for k in world.PLANS}
    assert len(world.lines()) < 1500 and {l.served[:4] for l in world.lines()} == {world.LAST, world.NEWEST}
    assert {r["price_from"] for r in t["imap_cells"]} == set(im.PRICE_FROM) and {r["clinician"] for r in t["imap_cells"]} == set(im.CLINICIANS)
    assert {r["use"] for r in t["imap_uses"]} == set(im.USES) - {"orphan", "no_code", "other"}
    assert (rows["cigna_epo"]["patients"], rows["cigna_epo"]["fold"]) == (11, "") and world.PLANS["cigna_pos"].patients == 10
    assert rows["cigna_pos"] is rows["cigna_hmo"] and (rows["cigna_pos"]["fold"], rows["cigna_pos"]["patients"]) == ("list", 13)
    assert rows["tiny"] is None and all(r["patients"] >= im.MIN_PATIENTS for r in rows.values() if r)
    assert len({r["insurer"] for r in rows.values() if r and r["kind"] == "commercial" and r["insurer"] != "Aetna"}) >= im.OTHERS_MIN
    assert {r["negotiable"] for r in rows.values() if r} == set(im.NEGOTIABLE) and {r["few_patients"] for r in t["imap_cells"]} == {0, 1}


# =================================================================================================================== the answers
def _fits(case: dict) -> list[str]:
    return world.misfits(case["body"], im.ANSWERS[case["request"].partition("?")[0]] if case["status"] == 200 else "Refusal")


def test_the_answers_on_file_are_the_ones_the_practice_gives():
    """tests/imap_answers.json can never drift: made again from imap_world, it is the same text."""
    with open(world.ANSWERS, encoding="utf-8") as f:
        assert f.read() == world.as_text(world.answers()) + "\n", "python -m tests.imap_world writes it again"


@pytest.mark.parametrize("name", list(world.CASES))
def test_an_answer_has_exactly_the_fields_of_its_shape(name):
    with open(world.ANSWERS, encoding="utf-8") as f:
        case = json.load(f)[name]
    assert _fits(case) == []


def _ask(address: str) -> dict:
    status, body = world.answer(address)
    assert status == 200 and world.misfits(body, im.ANSWERS[address.partition("?")[0]]) == [], address
    return body


def test_any_request_on_this_practice_has_an_answer_that_adds_up():
    """A part may ask about every plan and every comparison, not only the cases on file."""
    plans = [p["plan_id"] for p in world.tables()["imap_plans"]]
    for base in ("", "&pct=110", "&against=others", f"&against=plan&with={world.MAPLE}"):
        for show in im.SHOW:
            body = _ask(f"/api/insurers?show={show}{base}")
            assert body["together"]["year_allowed_cents"] == sum(i["year_allowed_cents"] for i in body["insurers"])
            for i in body["insurers"]:
                for total in ("year_allowed_cents", "gain_cents", "below_cents", "above_cents", "insurer_part_cents", "open_cents"):
                    assert (i[total] or 0) == sum(p[total] or 0 for p in i["plans"]), (i["name"], total)
        for plan in plans:
            body = _ask(f"/api/insurers/plan?plan={plan}{base}")
            row = body["plan"]
            assert row["year_allowed_cents"] == sum(r["allowed_cents"] for r in body["rows"] + body["apart"])
            if row["gain_cents"] is not None:
                assert row["gain_cents"] == sum(r["gain_cents"] or 0 for r in body["rows"]) == row["below_cents"] + row["above_cents"]
                those = {tuple(r[k] for k in ("code", "part", "place", "clinician")) for r in body["rows"] if r["gain_cents"] is not None}
                now = sum(world._today(c) for c in world.tables()["imap_cells"]
                          if c["plan_id"] == plan and (c["code"], c["part"], c["place"], c["clinician"]) in those)
                assert row["pct"] == round(now / (now + row["gain_cents"]), 4)
    for plan in plans:
        _ask(f"/api/insurers/sheet?plan={plan}")
        for code in world.CODES:
            who, lines = (_ask(f"/api/insurers/{x}?plan={plan}&code={code}") for x in ("who", "lines"))
            assert lines["lines"] == sum(c["all_lines"] for r in who["rows"] for c in r["cells"] if c)


@pytest.mark.parametrize("address, status", [
    ("/plan", 400), ("/code?code=", 400), (f"/who?plan={world.MAPLE}", 400), ("/lines?code=99213", 400), ("/sheet", 400), ("?against=plan", 400),
    ("?against=best", 400), ("?pct=49", 400), ("?pct=301", 400), ("?pct=many", 400), ("?show=mine", 400), ("/code?code=99213&place=home", 400),
    (f"/lines?plan={world.MAPLE}&code=99213&page=x", 400), ("?against=plan&with=0", 404), ("/sheet?insurer=0", 404)])
def test_a_request_the_page_does_not_have_is_refused_in_a_sentence(address, status):
    got, body = world.answer("/api/insurers" + address)
    assert got == status and world.misfits(body, "Refusal") == []


def test_every_shape_is_met_by_an_answer():
    """A shape no case holds would be a promise nobody checked. (Cut: no alert is open in this practice.)"""
    met: set[str] = set()

    def walk(value, kind: str) -> None:
        kind = kind.strip("[]").rstrip("?")
        if isinstance(value, list):
            for v in value:
                walk(v, kind)
        elif kind in im.SHAPES and value is not None:
            met.add(kind)
            for k, v in value.items():
                walk(v, im.SHAPES[kind][k][0])
    for case in world.answers().values():
        walk(case["body"], im.ANSWERS[case["request"].partition("?")[0]] if case["status"] == 200 else "Refusal")
    walk(world.info(), "Info")
    # (no contract is on file in this practice either: tests/test_contracts.py and tests/test_contracts_answers.py hold those three shapes)
    contracts = {"PlanContract", "ContractCheck", "CheckedElsewhere"}
    assert set(im.SHAPES) - met == {"Cut", "Failed", "Answer", "Money", "Service"} | contracts, "three of them are parts of others"


def test_the_checkers_see_a_fault():
    """misfits and differences hold every part of the feature to the shapes and the answers, so each is tried on a fault."""
    good = world.answers()["plan"]["body"]

    def changed(change) -> dict:        # b: the answer, p: its plan, r: its first code row
        bad = json.loads(json.dumps(good))
        change(bad, bad["plan"], bad["rows"][0])
        return bad
    for change, says in ((lambda b, p, r: b.pop("rows"), "rows: missing"),
                         (lambda b, p, r: b.update(extra=1), "extra: no such field"),
                         (lambda b, p, r: b.update(rows={}), "rows: not a list"),
                         (lambda b, p, r: b.update(plan=[]), "plan: not an object"),
                         (lambda b, p, r: p.update(name=None), "plan.name: null"),
                         (lambda b, p, r: p.update(patients=True), "patients: True is no count"),
                         (lambda b, p, r: p.update(pct=82.9), "pct: 82.9 is no share"),
                         (lambda b, p, r: r.update(pct=0.78141), "pct: 0.78141 is no share"),
                         (lambda b, p, r: r.update(price_from="own"), "is no price_from"),
                         (lambda b, p, r: r.update(gain_cents=973.5), "is no cents")):
        assert [says in m for m in world.misfits(changed(change), "PlanAnswer")] == [True], says
    for change, says in ((lambda b, p, r: p.update(pct=p["pct"] + 0.0001), []),
                         (lambda b, p, r: p.update(pct=round(p["pct"] + 0.0002, 4)), [".plan.pct: 0.8311, not 0.8309"]),
                         (lambda b, p, r: r.update(gain_cents=1), [".rows[0].gain_cents: 1, not 97895"]),
                         (lambda b, p, r: r.pop("code"), [".rows[0].code: missing"]),
                         (lambda b, p, r: b.update(extra=1), [".extra: not expected"])):
        assert world.differences(changed(change), good) == says
    assert [d[:7] for d in world.differences(changed(lambda b, p, r: b["rows"].pop()), good)] == [".rows: "]


def test_medicare_pays_the_practice_all_of_its_own_fee():
    """The design's end-to-end check (3.6): if Medicare's rows did not read 100 percent, no other percent could be trusted."""
    body = world.answers()["list_government"]["body"]
    assert next(r["pct"] for r in body["insurers"] if r["name"] == "Medicare") == 1.0
    assert all(p["pct"] == 1.0 and p["gain_cents"] is None for r in body["insurers"] if r["name"] == "Medicare" for p in r["plans"])


def test_the_first_plan_by_hand():
    """Maple's figures, worked out on paper: its services at the prices now, over what Medicare's fee would bring for them."""
    row = world.answers()["plan"]["body"]["plan"]
    # code, clinician: allowed in the year, the price, Medicare's fee (by the states its lines were seen in; 60.00 is the charge)
    paper = [(341280, 7200, 8979), (348000, 10000, 12797), (128520, 6120, 7609), (90000, 4500, 6000), (104000, 5200, 6508),
             (45000, 7500, 8499), (231000, 11000, 10373)]
    now = {348000: 350000}      # (four of the 99214 visits were allowed last year's $95.00: at $100.00 that is $20.00 more)
    gains = [round(now.get(a, a) * (q - p) / p) for a, p, q in paper]
    assert gains == [84325, 97895, 31269, 30000, 26160, 5994, -13167] and sum(gains) == row["gain_cents"] == 262476
    assert row["compared_cents"] == sum(a for a, _p, _q in paper) == 1287800 and row["pct"] == round((1287800 + 2000) / (1287800 + 2000 + 262476), 4)
    assert (row["below_cents"], row["above_cents"]) == (275643, -13167)
    # the insurer's part of it, by what it paid of those services alone
    paid = [c["year_paid_cents"] for c in world.tables()["imap_cells"] if c["plan_id"] == world.MAPLE and c["group_name"] == "services"
            and c["year_allowed_cents"] in {a for a, _p, _q in paper}]
    assert len(paid) == len(paper) and row["insurer_part_cents"] == round(262476 * sum(paid) / 1287800)


def test_the_words_and_numbers_of_the_practice_are_the_maps():
    """imap_world writes them once more, so that an answer never follows a change nobody meant."""
    assert world.USE_WORDS == im.USES and list(world.USE_WORDS) == list(im.USES)
    assert {"no_allowed": world.NO_ALLOWED, "few": world.FEW, "half": world.HALF, "government": world.BY_LAW["no"], "rarely": world.BY_LAW["rarely"],
            "charge": world.OWN_CHARGE} == {k: v for k, v in im.NOTES.items() if k not in ("band", "never", "asked", "no_contract", "no_payment")}
    assert (world.NOT_BUILT, world.UNKNOWN_PLAN, world.NO_CHOICE) == (im.NOT_BUILT, im.UNKNOWN_PLAN, im.NO_CHOICE)
    assert world.ON_SERVER == im.ON_SERVER.format(site="")
    assert world.BEHIND == im.BEHIND.format(built="Dec 11", newest="Dec 12", why=im.BEHIND_STOPPED.format(type="ValueError"))
    same = ("VERSION", "MIN_PATIENTS", "PRICE_LINES", "FEW_LINES", "PRICE_SHARE", "OTHERS_MIN", "YEAR_USES")
    assert {n: getattr(world, n) for n in same} == {n: getattr(im, n) for n in same} and world.COMPARED == im.COMPARED_FROM
    assert [world._cents(n, d) for n, d in ((5, 2), (-5, 2), (-7, 3))] == [im.rounded(n, d) for n, d in ((5, 2), (-5, 2), (-7, 3))]


def test_the_refusals_are_the_providers_tabs_own(monkeypatch):
    from fastapi import HTTPException

    from remitwatch import api
    monkeypatch.setattr(api, "require_auth", lambda *_a: "someone")
    for state, want in world.REFUSED.items():
        monkeypatch.setattr(api, "owner_state", lambda _request, state=state: state)
        with pytest.raises(HTTPException) as refused:
            api.require_owner(None, None)
        assert (refused.value.status_code, refused.value.detail) == want
