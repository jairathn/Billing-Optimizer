"""check_insurer_map.py, the check that works the insurer map out again from the store: it passes a good map, and it notices
each kind of wrong one. The practice is the invented one of tests/imap_world.py: its remittances, read and analysed as the server
does, with the map's rows laid on them as a good build would. A second practice (ODD, below) has the odd but honest lines: there
every difference has a reason, and the check has to give that reason. A mistake is planted in a copy of either store, one at a time. What the
map has learned since is tested on small practices whose maps are the program's own, one for each rule (LEARNED, below)."""
from __future__ import annotations

import ast
import importlib.util
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(os.environ.get("RW_TREE") or Path(__file__).resolve().parents[3])        # a checkout of the code that builds the map
sys.path.insert(0, str(ROOT))

from remitwatch import actions, activity, codes, detect, ema_reports, insurer_key, insurer_map as im, insurer_map_read as page, runlog, x12_837  # noqa: E402
from remitwatch.mpfs import medicare_amount  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from tests import imap_world as world, test_insurer_map as made  # noqa: E402

SCRIPT = Path(__file__).resolve().parent / "check_insurer_map.py"


def _load(name: str, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


check = _load("check_insurer_map", SCRIPT)
WRONG, REASON, OPEN = "DIFFERS, AND NOTHING HERE SAYS WHY:", "Differs, for this reason:", "Could not be checked, for this reason:"


# ============================================================================================ a second practice, of odd lines
def _practice(plans: dict, visits: list):
    """Another practice, made the way tests/imap_world.py makes its own: that module once more, with other plans and visits."""
    mod = _load("imap_world_of_odd_lines", world.__file__)
    cells = mod._cells          # (it knows the two years of the first practice; an older line is behind no row)
    mod._cells = lambda own, *rest: cells([l for l in own if l.served >= world.LAST], *rest)
    mod.PLANS, mod.VISITS, mod.findings = plans, visits, lambda: []
    return mod


ONE, TWO, PA = (world.PEOPLE[k].npi for k in ("one", "two", "pa"))
PRACTICE, FELLOW, STRANGER = "1777777772", "1999999999", "1666666662"       # the practice's own number; a person of no known type; on no remittance
KEPT = ("ky", "in", "cigna", "uhc", "anthem", "humana_ma", "medicaid")      # (with fewer payers their newest payments look like a hole in the feed)
FOLD, SMALL = "f0f0f0f0f0f0", ("cigna_hmo", "meritain", "oscar")
ODD = _practice(
    {k: world.PLANS[k] for k in (*KEPT, "maple", "birch", "humana", "cigna_hmo", "tiny")} | {
        "own": world.Plan("CIGNA", "CIGNA", "12", "", "Cigna", "commercial", "yes", None, "Cigna commercial, group #aaaaaa", "Cigna, a group", 22),
        "meritain": world.Plan("MERITAIN HEALTH", "MERIT", "12", "", "Meritain Health", "commercial", "yes", "PPO", "Meritain Health commercial PPO",
                               "Self-funded plan TPAs", 5),
        "oscar": world.Plan("OSCAR HEALTH", "OSCAR", "12", "", "Oscar Health", "other", "yes", "PPO", "Oscar Health PPO", "Oscar Health", 4)},
    [v for v in world.VISITS if v[0] in KEPT and v[2] == "99213"] + [
        # no remittance of these three plans names a clinician (load_the_odd); the practice's own claims do
        ("humana", "2026", "99213", 7200, "one", "A", 24, ""), ("humana", "2026", "99213", 5000, "one", "A", 1, ""),
        ("humana", "2026", "99213", 6120, "pa", "A", 30, ""), ("humana", "2026", "99213", 7200, "", "A", 1, ""),
        ("humana", "2026", "99213", 6600, "", "A", 3, ""),
        ("maple", "2026", "99213", 7200, "one", "A", 36, ""), ("maple", "2026", "99213", 6120, "pa", "A", 36, ""),
        ("birch", "2026", "99213", 7200, "one", "A", 12, ""), ("birch", "2026", "99213", 6120, "pa", "A", 12, ""),
        ("ky", "2026", "11305", 9292, "one", "A", 22, ""),              # two of them beside a visit of 2027 (load_the_odd)
        ("ky", "2026", "17000", 6000, "one", "A", 22, ""),              # the practice's own charge, under Medicare's fee
        ("ky", "2026", "88305", 3600, "one", "A", 12, ""),              # the 26 part, which has no published fee
        ("anthem", "2026", "88305", 3000, "one", "A", 22, ""), ("anthem", "2026", "88305", 6001, "one", "A", 1, "doses"),   # two at once: $30.005
        ("anthem", "2026", "17110", 8000, "one", "A", 22, ""),          # at a hospital...
        ("anthem", "2026", "11305", 12000, "one", "A", 6, ""),          # ...and the surgery center's own claims for the same code
        ("cigna", "2026", "99214", 11200, "one", "A", 22, ""),
        ("cigna", "2024", "99213", 7800, "one", "A", 10, ""),           # older than the lines the map keeps
        ("cigna", "2026", "99213", 8000, "one", "A", 1, ""),            # dated 2099
        ("cigna", "2026", "99213", 32000, "one", "A", 1, "doses"),      # with a count of 999 units
        ("cigna", "2026", "99213", 0, "one", "A", 3, "denied"),         # a predetermination, a line with no code, one whose claim is not on file
        ("own", "2026", "99213", 9500, "one", "A", 22, ""),             # an employer group with prices of its own
        ("own", "2026", "99214", 13000, "one", "A", 22, ""),
        ("cigna_hmo", "2026", "99213", 8000, "one", "A", 3, ""), ("meritain", "2026", "99213", 7000, "one", "A", 5, ""),
        ("oscar", "2026", "99213", 7100, "one", "A", 4, ""),            # three plans that only make 11 patients together
        ("uhc", "2026", "99214", 10800, "one", "", 22, ""),             # nothing says where they were
        ("medicaid", "2026", "99213", 3825, "pa", "A", 22, ""),
        ("medicaid", "2026", "99214", 8450, "one", "A", 22, ""),        # 85 percent of it ends in half a cent
        ("medicaid", "2026", "17000", 3000, "one", "A", 10, ""), ("medicaid", "2026", "17000", 3000, "", "A", 1, "")])


def odd(plan: str, code: str = "99213", who: str | None = None) -> list:
    return [l for l in ODD.lines() if (l.plan, l.code) == (plan, code) and who in (None, l.who)]


def load_the_odd(store) -> None:
    """Its remittances and the practice's own claims for them, with each odd thing written over what the first practice's reader made."""
    ODD.load(store)
    c = store.conn
    x12_837.ensure_schema(c)

    def on(ls, table: str = "claims") -> str:
        return f"{table} SET {{}} WHERE patient_control_number IN ({', '.join(repr(ODD.claim_id(l.claim)) for l in ls)})"

    def remittance(l, npi, last=None, first=None) -> None:
        c.execute(f"UPDATE {on([l])}".format("rendering_provider_npi = ?, rendering_provider_last = ?, rendering_provider_first = ?"), (npi, last, first))
        c.execute(f"UPDATE {on([l], 'lines')}".format("rendering_provider_npi = ?"), (npi,))

    def sent(l, *files: tuple, line: str | None = None, state: str | None = None) -> None:
        for n, (frequency, day, npi) in enumerate(files):
            key = f"sent-{l.claim}-{n}"
            c.execute("""INSERT INTO claims_837 (claim_837_key, patient_control_number, frequency_code, bht_created, rendering_npi, facility_state)
                         VALUES (?,?,?,?,?,?)""", (key, ODD.claim_id(l.claim), frequency, day, npi, state))
            c.execute("""INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code, service_date, rendering_npi)
                         VALUES (?,?,?,1,?,?,?)""", (f"{key}:1", key, ODD.claim_id(l.claim), l.code, l.served, line))

    # who billed: the claims name a clinician where the remittances name none, or give the practice's own number with the clinician's name
    of = odd("humana") + odd("maple") + odd("birch")
    for n, l in enumerate(l for l in of if l.who):
        npi, name = ODD.PEOPLE[l.who].npi, ODD.PEOPLE[l.who].remit.split("*")[1:]
        remittance(l, *(PRACTICE, *name) if n % 2 else (None,))
        if n == 0:          # a void sent later, which names someone else
            sent(l, ("1", "2026-01-01", npi), ("8", "2026-03-01", PA))
        elif n == 1:        # a replacement, and the first claim read again after it
            sent(l, ("1", "2026-03-01", PA), ("7", "2026-02-01", npi))
        elif n == 2:        # the line's own clinician beside the claim's
            sent(l, ("1", "2026-01-01", PA), line=npi)
        else:
            sent(l, ("1", "2026-01-01", npi))
    named, *others = [l for l in of if not l.who]
    remittance(named, FELLOW, "FOUR", "FELLOW")             # a person the remittance names stays, their type unknown
    sent(named, ("1", "2026-01-01", PA))
    for l, npi in zip(others, (PRACTICE, STRANGER, FELLOW)):
        sent(l, ("1", "2026-01-01", npi))
    first, second = odd("ky", who="one")[:2]
    remittance(first, PRACTICE, "ONE", "DOCTOR")            # and no claim on file that says who it was
    sent(second, ("1", "2026-01-01", ONE), state="IN")      # a visit in Indiana that Kentucky's carrier paid
    # where and what
    c.execute("UPDATE lines SET modifiers = '[\"26\"]' WHERE procedure_code = '88305'")
    c.execute(f"UPDATE {on(odd('anthem', '17110'))}".format("facility_type_code = '22'"))
    center = odd("anthem", "11305")
    c.execute(f"UPDATE {on(center)}".format("facility_type_code = '24', patient_control_number = 'F' || patient_control_number"))
    c.execute(f"UPDATE {on(center, 'lines')}".format("procedure_code = '17110', patient_control_number = 'F' || patient_control_number"))
    c.executemany("UPDATE ema_rows SET claim_id = 'F' || claim_id WHERE claim_id = ?", [(ODD.claim_id(l.claim),) for l in center])
    c.execute(f"UPDATE {on(odd('own') + odd('own', '99214'))}".format("group_number = 'GX-770077'"))
    c.execute(f"UPDATE {on(odd('own'))}".format("claim_filing_indicator = '13'"))
    # odd input
    dated, units, asked, no_code, lost = odd("cigna", who="one")[-5:]
    c.execute(f"UPDATE {on([dated])}".format("statement_from = '2099-01-05', statement_to = '2099-01-05'"))
    c.execute(f"UPDATE {on([dated], 'lines')}".format("service_date = '2099-01-05'"))
    c.execute(f"UPDATE {on([units], 'lines')}".format("paid_units = 999"))
    c.execute(f"UPDATE {on(odd('anthem', '88305')[-1:], 'lines')}".format("paid_units = 2"))
    for table in ("claims", "lines"):
        c.execute(f"UPDATE {on([asked], table)}".format("claim_status_code = '25'"))
    c.execute(f"UPDATE {on([no_code], 'lines')}".format("procedure_code = NULL"))
    c.execute("DELETE FROM claims WHERE patient_control_number = ?", (ODD.claim_id(lost.claim),))
    c.execute(f"UPDATE {on(odd('uhc', who='one')[:1], 'lines')}".format("allowed_cents = paid_cents"))     # what it paid, given as what it allowed
    # Medicare's rule of 2027: a visit and a shave on one claim. One is in the year's money, the other was paid after its last month
    for visit, shave in of_2027():
        c.execute(f"UPDATE {on([visit, shave], 'lines')}".format("service_date = '2027-01-04'"))
        c.execute(f"UPDATE {on([visit], 'lines')}".format("modifiers = '[\"25\"]'"))
        c.execute(f"UPDATE {on([shave], 'lines')}".format("claim_key = (SELECT claim_key FROM claims WHERE patient_control_number = ?)"),
                  (ODD.claim_id(visit.claim),))
    c.execute("""UPDATE claims SET (paid_cents, line_paid_total_cents) = (SELECT COALESCE(SUM(paid_cents), 0), COALESCE(SUM(paid_cents), 0) FROM lines
                 WHERE lines.claim_key = claims.claim_key)""")           # (each claim was paid what its lines now are)
    c.commit()


def of_2027() -> list[tuple]:
    """(a visit, a procedure) of Medicare's that load_the_odd puts on one claim of 2027."""
    visits, shaves = odd("ky", who="one"), odd("ky", "11305")
    return [(visits[2], shaves[2]), (visits[-1], shaves[-1])]


def _of_medicare(code: str, lines_in: dict, facility: bool = False) -> dict:
    """Medicare's fees for a row in 2026, the year before and the year after: each state's by how many of its lines were there."""
    n = sum(lines_in.values())
    return {f"medicare_{k}cents": ODD._cents(sum(x * medicare_amount(y, s, code, facility=facility) for s, x in lines_in.items()), n)
            for k, y in (("", "2026"), ("last_", "2025"), ("next_", "2027"))}


def rows_of_the_odd() -> dict[str, list[dict]]:
    """The map of that practice as a good build leaves it: by the first practice's own counting, and by hand where that does not
    know a thing (another place, a part of a service, a fold over all insurers, a price list apart, the odd input)."""
    t = {table: [dict(r) for r in rows] for table, rows in ODD.tables().items()}
    line_of = {r["line_key"]: r for r in t["imap_lines"]}

    def cell(key: str, code: str = "99213", clinician: str = "physician", /, **changed) -> None:
        next(r for r in t["imap_cells"] if (r["plan_id"], r["code"], r["clinician"]) == (ODD.plan_id(key), code, clinician)).update(changed)

    def listed(key: str, code: str, /, **changed) -> None:
        on = ODD._id("list", ODD.PLANS[key].price_list)
        next(r for r in t["imap_list_prices"] if (r["list_id"], r["code"], r["year"]) == (on, code, "2026")).update(changed)
    paid = {"medicare_cents": 3600, "medicare_last_cents": None, "medicare_next_cents": None, "medicare_from": "paid"}
    for key in ("ky", "anthem"):
        cell(key, "88305", "any", part="26", **paid)
        listed(key, "88305", part="26")
    two = odd("anthem", "88305")[-1]
    full, of_two = (next(r for r in t["imap_uses"] if (r["plan_id"], r["use"]) == (ODD.plan_id("anthem"), use)) for use in ("full", "special"))
    full.update({f: full[f] + n for f, n in of_two.items() if isinstance(n, int)})
    t["imap_uses"].remove(of_two)
    line_of[ODD.line_key(two)].update(per_cents=3000, priced=1)
    cell("anthem", "88305", "any", year_units=22, price_lines=23)
    listed("anthem", "88305", lines=23, lines_all=23)
    cell("anthem", "17110", place="facility", **_of_medicare("17110", {"KY": 1}, facility=True))
    listed("anthem", "17110", place="facility")
    cell("anthem", "11305", code="17110", place="center", clinician="any", **dict.fromkeys(paid))
    t["imap_list_prices"] = [r for r in t["imap_list_prices"] if (r["list_id"], r["code"]) != (ODD._id("list", ODD.PLANS["anthem"].price_list), "11305")]
    cell("ky", **_of_medicare("99213", {"KY": 19, "IN": 1}))
    cell("uhc", "99214", **_of_medicare("99214", {"KY": 1}), medicare_from="published")          # (its other visits were all in Kentucky)
    listed("medicaid", "99214", pa_np_cents=7182)
    next(r for r in t["imap_lists"] if r["base"] == "Cigna, a group").update(base="Cigna", name="Cigna, an employer group", apart=1)
    # neither the line dated 2099 nor the one of 999 units is behind the price; and a count no visit has is a misread one: it counts once
    cell("cigna", price_lines=22, year_units=22)
    line_of[ODD.line_key(odd("cigna", who="one")[-4])]["per_cents"] = 32000
    listed("cigna", "99213", lines=25, lines_all=47)
    line_of[ODD.line_key(odd("cigna", who="one")[-5])]["year"] = "2099"
    line_of[ODD.line_key(odd("ky", who="one")[0])]["npi"] = None
    line_of[ODD.line_key(odd("humana", who="")[0])]["npi"] = FELLOW
    # an employer group's own price list has no PA's payment on it, so its payer's rule says what it pays one
    for code, cents in (("99213", 8075), ("99214", 11050)):
        listed("own", code, pa_np_cents=cents)
    # the two claims of 2027: money at no full price, and the one paid after the year is in no year's money
    cell("ky", price_lines=20)
    cell("ky", "11305", price_lines=20)
    listed("ky", "99213", lines=20, lines_all=42)
    listed("ky", "11305", lines=20, lines_all=20)
    (visit, shave), later = of_2027()
    for l in (visit, shave, *later):
        line_of[ODD.line_key(l)].update(priced=0, year="2027")
    full = next(r for r in t["imap_uses"] if (r["plan_id"], r["use"]) == (ODD.plan_id("ky"), "full"))
    special = dict.fromkeys(full, 0) | {"plan_id": full["plan_id"], "use": "special"}
    for l in (visit, shave, *later):
        for f, n in (("lines", 1), ("paid_cents", l.paid), *((("year_lines", 1), ("year_charge_cents", l.charge), ("year_allowed_cents", l.allowed),
                     ("year_paid_cents", l.paid), ("year_patient_cents", l.patient)) if l.in_year else ())):
            full[f], special[f] = full[f] - n, special[f] + n
    t["imap_uses"].append(special)
    denied = next(r for r in t["imap_uses"] if r["use"] == "nothing")
    t["imap_uses"].remove(denied)
    for plan, use in ((ODD.plan_id("cigna"), "other"), (ODD.plan_id("cigna"), "no_code"), ("", "orphan")):
        t["imap_uses"].append({k: v // 3 if isinstance(v, int) else v for k, v in denied.items()} | {"plan_id": plan, "use": use})
    # the three small plans, folded over all insurers and price lists: a row that shows no price
    small = [l for l in ODD.lines() if l.plan in SMALL]
    sums = {"lines": len(small), "paid_cents": sum(l.paid for l in small), "year_lines": len(small), "year_charge_cents": sum(l.charge for l in small),
            "year_allowed_cents": sum(l.allowed for l in small), "year_paid_cents": sum(l.paid for l in small),
            "year_patient_cents": sum(l.patient for l in small)}
    unnamed = next(r for r in t["imap_uses"] if (r["plan_id"], r["use"]) == ("", "full"))
    unnamed.update({f: unnamed[f] - n for f, n in sums.items()})
    t["imap_uses"].append({"plan_id": FOLD, "use": "full", **sums})
    t["imap_plans"].append(dict.fromkeys(t["imap_plans"][0]) | {
        "plan_id": FOLD, "insurer": "Small insurers", "lob": "", "kind": "", "negotiable": "no", "name": "Small insurers", "short_name": "Small insurers",
        "payer_names": "[]", "fold": "all", "folded": 3, "patients": 12, "first_month": min(l.paid_on for l in small)[:7],
        "last_month": max(l.paid_on for l in small)[:7]})
    t["imap_cells"].append(dict.fromkeys(t["imap_cells"][0]) | {
        "cell_id": 99, "plan_id": FOLD, "code": "99213", "part": "", "place": "office", "clinician": "physician", "group_name": "services",
        "price_from": "none", "price_lines": 0, "few_patients": 0, "year_units": len(small), "year_older_cents": 0} | {
            f: n for f, n in sums.items() if f[:5] == "year_"})
    t["imap_lines"] += [{"cell_id": 99, "year": "2026", "per_cents": l.allowed, "line_key": ODD.line_key(l), "priced": 0, "npi": ONE, "office_id": 1}
                        for l in small]
    return t


# ================================================================================================================ the stores
def analysed(path: Path, load=world.load, run: str = world.RUN) -> None:
    """A store as the server has it after an analysis: the remittances, detection's tables and the provider tables."""
    st = Store(str(path))
    load(st)
    detect.Detector(st, run, today=world.TODAY).run()
    activity.refresh(st, log=lambda *_a: None)
    st.close()


def lay_the_map(path: Path, practice=world, tables: dict | None = None) -> None:
    """The rows of a good build on that store: the ready-made ones, with the store's own keys for the lines and the items, what
    the build records of itself, and the run's manifest with the step in it."""
    conn = sqlite3.connect(path)
    im.ensure_schema(conn)
    keys = {(pcn[-13:], day): key for key, pcn, day in conn.execute(        # (the surgery center's claim ids begin with one more letter)
        """SELECT l.line_key, l.patient_control_number, l.payment_date FROM lines l
           JOIN transactions t ON t.transaction_key = l.transaction_key WHERE t.superseded = 0""")}
    key_of = {practice.line_key(l): keys[practice.claim_id(l.claim), l.paid_on] for l in practice.lines()}
    ids = {(s, pcn): fid for fid, s, pcn in conn.execute("SELECT finding_id, signal, patient_control_number FROM findings")}
    id_of = {f["finding_id"]: ids[f["signal"], f["patient_control_number"]] for f in practice.findings()}
    for table, rows in (tables or practice.tables()).items():
        if rows:
            world._insert(conn, table, [{k: key_of[v] if k == "line_key" else id_of[v] if k == "finding_id" else v for k, v in r.items()} for r in rows])
    run, started, finished, version = conn.execute("SELECT run_id, started_at, finished_at, version FROM detection_runs").fetchone()
    world._meta(conn, im.INFO_KEY, {**practice.info(), "run_id": run, "detect_version": version, "built_at": finished})
    runlog.ensure_schema(conn)
    steps = [{"step": "detect", "ok": True, "ms": 2100, "rss_mb": 300, "peak_mb": 310, "peak_rise_mb": 120},
             {"step": im.STEP, "ok": True, "ms": 1400, "rss_mb": 320, "peak_mb": 335, "peak_rise_mb": 25}]
    runlog.save_run_row(conn, {"run_id": "run-20261122T090000Z", "kind": "cycle", "started_at": started, "finished_at": finished,
                               "outcome": "ok", "seconds": 4.2, "steps": steps, "memory": {"peak_mb": 335}})
    conn.commit()
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()


@pytest.fixture(scope="module")
def stores(tmp_path_factory) -> dict[str, Path]:
    """The two practices with their maps: 'good' and 'odd'."""
    folder = tmp_path_factory.mktemp("practices")
    good, odd_one = folder / "good.sqlite", folder / "odd.sqlite"
    analysed(good)
    lay_the_map(good)
    analysed(odd_one, load_the_odd)
    lay_the_map(odd_one, ODD, rows_of_the_odd())
    return {"good": good, "odd": odd_one}


@pytest.fixture
def store(stores, tmp_path):
    """A copy of one of them, or of the store at a path, to plant something in: store(sql, ...) runs each statement (a tuple: the
    statement and its values), each of which has to change something, and gives the copy's path."""
    def plant(*statements, of: str | Path = "good", name: str = "copy.sqlite") -> Path:
        to = tmp_path / name
        if not to.exists():
            shutil.copy(stores.get(of, of), to)
        conn = sqlite3.connect(to)
        for s in statements:
            before = conn.total_changes
            conn.execute(*(s if isinstance(s, tuple) else (s,)))
            assert conn.total_changes > before, f"changed nothing: {s}"
        conn.commit()
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.close()
        return to
    return plant


def private(path) -> set[str]:
    """Every value of a store that names somebody or something: patients, claims, checks, clinicians, offices, employers, payers, plans."""
    conn = sqlite3.connect(path)
    on_file = {t for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    values: set[str] = set()
    for table, columns in {
            "claims": "patient_id patient_last patient_first patient_control_number group_number contract_class rendering_provider_npi "
                      "rendering_provider_last rendering_provider_first",
            "lines": "patient_control_number payer_name payer_id rendering_provider_npi", "transactions": "trace_number payee_npi payer_name",
            "claims_837": "patient_control_number rendering_npi sbr_group_number", "lines_837": "rendering_npi", "ema_rows": "claim_id location",
            "imap_plans": "name short_name payer_names insurer", "imap_lists": "base name", "imap_offices": "name", "imap_lines": "npi"}.items():
        have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")} if table in on_file else set()
        for column in have.intersection(columns.split()):
            values |= {str(v) for (v,) in conn.execute(f"SELECT DISTINCT {column} FROM {table}") if v}
    conn.close()
    return values - {"Medicare", "Commercial"}


def run(capsys, *args) -> tuple[int, str]:
    """The check, run as a person does. Whatever a test planted, nothing private of the store is ever printed."""
    code = check.main([str(a) for a in args])
    said = capsys.readouterr()
    assert said.err == "" and "The check itself stopped" not in said.out, said.out[-300:]
    words = set(re.findall(r"[\w.&/-]+", said.out))
    leaked = [v for v in private(args[0]) if (v in words if re.fullmatch(r"[\w.&/-]+", v) else v in said.out)]
    assert not leaked, leaked
    return code, said.out


def found(out: str, title: str) -> dict[str, int]:
    """What a report lists under one of its three titles, over all its points: how many of each."""
    got, on = Counter(), False
    for row in out.splitlines():
        if re.match(r" {3}\S", row):
            on = row.strip() == title
        elif on and (m := re.match(r" {5}([\d,]+)  (.*?)(?: \(-?\$[\d,.]+\))?$", row)):
            got[m[2]] += int(m[1].replace(",", ""))
    return dict(got)


# ================================================================================================================ a right map
NO_LINES = "a plan none of whose lines is on a row (all second answers, denials, with no allowed amount, or too old): its patients and months"


def test_a_good_map_passes(stores, capsys):
    code, out = run(capsys, stores["good"])
    assert code == 0, out
    assert found(out, WRONG) == found(out, REASON) == {} and found(out, OPEN) == {NO_LINES: 2}
    assert "Every difference above has its reason" in out


def test_what_is_odd_but_right_is_named_with_its_reason(stores, capsys):
    code, out = run(capsys, stores["odd"])
    assert code == 0, out
    assert found(out, REASON) == {
        # the lines
        "lines behind an old price, from before the two years of lines the map keeps": 10,
        "lines under a number that is nobody's, on the row of the type detection gives that number": 1,
        # the prices
        "half a cent of 85 percent, rounded to the even one": 1,
        # Medicare's fees
        "Medicare paid the practice's own charge, which is under its fee": 1,
        "Medicare's rows with no published fee to set beside them (a part of a service, a test, a center's own fee)": 1,
        "a carrier's row with lines seen in both states: one state's fee, beside the mix of the two": 1,
        # payer_rates
        "a clinician whom only the practice's own claim names counts on the list": 2,
        "plans with a price list of their own are not on the main one": 1}
    assert found(out, OPEN) == {"a list some of whose lines are of plans folded across lists, or too small to name": 1}
    assert re.search(r"\$15\.20  that detection adds, where a payer only repeats what it paid \(1 lines\)", out)


def ran_the_step(conn: sqlite3.Connection) -> None:
    """The manifest of the run that made the map, with the step in it."""
    runlog.ensure_schema(conn)
    started, finished = conn.execute("SELECT started_at, finished_at FROM detection_runs ORDER BY started_at DESC").fetchone()
    runlog.save_run_row(conn, {"run_id": "run-20261122T090000Z", "kind": "cycle", "started_at": started, "finished_at": finished, "outcome": "ok",
                               "seconds": 4.2, "steps": [{"step": im.STEP, "ok": True, "ms": 1400}], "memory": {}})
    conn.commit()


def as_the_page_says(path: Path, out: str) -> int:
    """The largest plans and the first box as the check prints them are what the Insurers page shows. How many plans it printed."""
    st = Store(str(shutil.copy(path, path.parent / "page.sqlite")))
    a = page.list_answer(st.conn)
    st.close()
    plans = {p["plan_id"]: p for insurer in a["insurers"] for p in insurer["plans"]}
    printed = re.findall(r"plan (\w{12}): (\S+) allowed in the year, (\d+)% of its services compared, (\S+)% of Medicare's fee\. Gain (\S+): (\S+) below, "
                         r"(\S+) above; the insurer's part (\S+)\.\n", out)
    near = lambda printed, share, half: abs(float(printed) - 100 * share) < half + 0.006         # (the page keeps four places)   # noqa: E731
    for plan, allowed, compared, percent, *cents in printed:
        p = plans[plan]
        assert near(compared, p["compared_share"], 0.5) and near(percent, p["pct"], 0.05), (p["name"], compared, percent)
        assert [allowed, *cents] == [check.money(p[f]) for f in ("year_allowed_cents", "gain_cents", "below_cents", "above_cents", "insurer_part_cents")], p["name"]
    first = re.search(r"The first box should name .*: (\S+)% of Medicare's fee, a gain of (\S+)\.\n", out)
    lead = a["lead"] if a["lead"] and a["lead"]["gain_cents"] > 0 else None
    assert bool(first) == bool(lead)
    if first:
        assert near(first[1], lead["pct"], 0.05) and first[2] == check.money(lead["gain_cents"])
    return len(printed)


@pytest.mark.parametrize("load, plans", [(world.load, 5), (load_the_odd, 5)], ids=["good", "odd"])
def test_the_programs_own_build_passes(tmp_path, capsys, load, plans):
    """The map as insurer_map builds it of either practice, and the figures the page makes of it."""
    path = tmp_path / "built.sqlite"
    st = Store(str(path))
    load(st)
    det = detect.Detector(st, world.RUN, today=world.TODAY)
    det.keep_rate_lines = True
    det.run()
    im.refresh(det)
    activity.refresh(st, log=lambda *_a: None)
    ran_the_step(st.conn)
    st.close()
    code, out = run(capsys, path)
    assert code == 0 and found(out, WRONG) == {}, out
    assert as_the_page_says(path, out) == plans


# ================================================================================================== wrong maps, a mistake at a time
MAPLE, BIRCH, CEDAR, CIGNA, EPO, SMALL_CIGNA, HUMANA, KY, UHC = (
    world.plan_id(k) for k in ("maple", "birch", "cedar", "cigna", "cigna_epo", "cigna_pos", "humana", "ky", "uhc"))
LISTS = {name: world._id("list", name) for name in ("Aetna", "Humana", "Cigna", "Anthem / BCBS")}


def cell(plan: str, code: str = "99213", clinician: str = "physician", place: str = "office") -> str:
    return f"(SELECT cell_id FROM imap_cells WHERE plan_id = '{plan}' AND code = '{code}' AND clinician = '{clinician}' AND place = '{place}')"


def line(plan: str, code: str = "99213", clinician: str = "physician", year: str = "2026", which: str = "priced = 1") -> str:
    return (f"(SELECT line_key FROM imap_lines WHERE cell_id = {cell(plan, code, clinician)} AND year = '{year}' AND {which} "
            "ORDER BY line_key LIMIT 1)")


def on_cell(plan: str, change: str, *of: str) -> str:
    return f"UPDATE imap_cells SET {change} WHERE cell_id = {cell(plan, *of)}"


def on_line(change: str, *of: str, **how: str) -> str:
    return f"UPDATE imap_lines SET {change} WHERE line_key = {line(*of, **how)}"


def on_plan(plan: str, change: str) -> str:
    return f"UPDATE imap_plans SET {change} WHERE plan_id = '{plan}'"


def on_price(change: str, code: str = "99213", base: str = "Aetna", year: str = "2026") -> str:
    return f"UPDATE imap_list_prices SET {change} WHERE list_id = '{LISTS[base]}' AND code = '{code}' AND year = '{year}'"


def on_info(path: str, value) -> str:
    return f"UPDATE meta SET value = json_set(value, '$.{path}', {value if isinstance(value, int) else repr(value)}) WHERE key = 'imap:info'"


def moved(plan: str, use: str, n: int, charge: int = 0, allowed: int = 0, paid: int = 0, patient: int = 0) -> str:
    """n more lines of a use in the accounting (or fewer), of these amounts each and all in the year."""
    return ("UPDATE imap_uses SET lines = lines + {0}, paid_cents = paid_cents + {3}, year_lines = year_lines + {0}, year_charge_cents = year_charge_cents + {1}, "
            "year_allowed_cents = year_allowed_cents + {2}, year_paid_cents = year_paid_cents + {3}, year_patient_cents = year_patient_cents + {4} "
            "WHERE plan_id = '{5}' AND use = '{6}'").format(n, n * charge, n * allowed, n * paid, n * patient, plan, use)


def folded_away(plan: str) -> list[str]:
    """A plan with 11 patients or more counted among those too small to name: no row, no line on one, its accounting under ''."""
    sums = ", ".join(f"SUM({f})" for f in check.FIGURES)
    return [f"DELETE FROM imap_lines WHERE cell_id IN (SELECT cell_id FROM imap_cells WHERE plan_id = '{plan}')", f"DELETE FROM imap_cells WHERE plan_id = '{plan}'",
            f"DELETE FROM imap_plans WHERE plan_id = '{plan}'", "UPDATE imap_lists SET plans = plans - 1 WHERE base = 'Aetna'",
            f"INSERT INTO imap_uses SELECT ' ', use, {sums} FROM imap_uses WHERE plan_id IN ('', '{plan}') GROUP BY use",
            f"DELETE FROM imap_uses WHERE plan_id IN ('', '{plan}')", "UPDATE imap_uses SET plan_id = '' WHERE plan_id = ' '"]


VISIT = {"charge": 16000, "allowed": 7200, "paid": 5760, "patient": 1440}
A_USE, A_ROW = "a use whose lines or dollars are not the store's", "a row whose year is not its lines'"
A_PRICE, A_LIST = "a row whose price is not what its lines give", "a list's price that is not what its lines give"
A_FEE, A_GAIN = "a row beside another fee than Medicare's", "a plan whose gain by its rows is not the gain by its lines"
MISTAKES = [        # (what was done, how the check names it, the statements)
    # the accounting (point 1)
    ("a line counted twice", A_USE, moved(MAPLE, "full", 1, **VISIT)),
    ("a line counted twice, in the total too", "the lines or paid cents the map says it was made of are not the store's",
     moved(MAPLE, "full", 1, **VISIT), on_info("lines", 861), on_info("paid_cents", 5157418 + 5760)),
    ("a line on two rows", "a line counted twice",
     f"INSERT INTO imap_lines SELECT {cell(CEDAR)}, year, per_cents, line_key, priced, npi, office_id FROM imap_lines WHERE line_key = {line(MAPLE)}"),
    ("a line lost from the accounting", A_USE, moved(MAPLE, "full", -1, **VISIT)),
    ("a line lost from its row", "a line of the year's money that is on no row of its plan", f"DELETE FROM imap_lines WHERE line_key = {line(MAPLE)}"),
    ("a line behind last year's price lost", "a line a price is read on that is on no row of its plan",
     f"DELETE FROM imap_lines WHERE line_key = {line(MAPLE, year='2025', which='''line_key IN (SELECT line_key FROM lines WHERE payment_date < '2025-12')''')}"),
    ("a line in the wrong use", A_USE, moved(MAPLE, "full", -1, **VISIT), moved(MAPLE, "special", 1, **VISIT)),
    ("a denied line under another plan", "a plan with more lines of a use here than on the map",
     moved(MAPLE, "nothing", -1, charge=16000), f"INSERT INTO imap_uses VALUES ('{CEDAR}', 'nothing', 1, 0, 1, 16000, 0, 0, 0)"),
    ("a visit moved between two plans' money", "a plan's year that is not its lines'", moved(MAPLE, "full", -1, **VISIT), moved(CEDAR, "full", 1, **VISIT)),
    ("a plan's cent moved to another's old lines", "a plan's lines whose dollars are not the map's",
     f"UPDATE imap_uses SET paid_cents = paid_cents - 1 WHERE plan_id = '{MAPLE}' AND use = 'full'",
     f"UPDATE imap_uses SET paid_cents = paid_cents + 1 WHERE plan_id = '{CEDAR}' AND use = 'full'"),
    ("a payment taken back, counted too", "the year's allowed dollars do not follow from the remittances",
     f"DELETE FROM imap_uses WHERE plan_id = '{HUMANA}' AND use = 'replaced'", moved(HUMANA, "full", 1, 16000, 8800, 7040, 1760)),
    ("an insurer's entry taking money back, counted in the year", "the year's allowed dollars do not follow from the remittances",
     f"DELETE FROM imap_uses WHERE plan_id = '{HUMANA}' AND use = 'reversal'", moved(HUMANA, "full", 1, -16000, -8800, -7040, -1760)),
    ("no year for what is all on the patient", "a plan whose rows do not add up to its year",
     f"UPDATE imap_uses SET year_lines = 0, year_charge_cents = 0, year_allowed_cents = 0, year_patient_cents = 0 WHERE plan_id = '{MAPLE}' AND use = 'patient'"),
    ("a use the design does not have", "a use that 3.1 does not have", f"UPDATE imap_uses SET use = 'lost' WHERE plan_id = '{MAPLE}' AND use = 'nothing'"),
    ("the hidden copies not counted", "the copies the map counts are not the store's", on_info("copies_lines", 0), on_info("copies_paid_cents", 0)),
    ("another count of lines", "the lines or paid cents the map says it was made of are not the store's", on_info("lines", 859)),
    ("a row's dollars off by a cent", A_ROW, on_cell(MAPLE, "year_allowed_cents = year_allowed_cents + 1")),
    ("a row's units", A_ROW, on_cell(MAPLE, "year_units = year_lines", "J3301", "any")),
    ("the year of other months", "the year is not the 12 full months before the newest payment's", on_info("months.to", "2026-10"), on_info("months.from", "2025-11")),
    ("exposure without a line", "a month whose answered lines are not those of detection's exposure table",
     "UPDATE exposure SET lines = lines - 1 WHERE rowid = (SELECT rowid FROM exposure WHERE month = '2026-05' AND payer_group = 'Aetna' LIMIT 1)"),
    ("exposure empty", "a month whose answered lines are not those of detection's exposure table", "DELETE FROM exposure"),
    # the lines behind the rows
    ("a hidden copy on a row", "a line on a row that the store hides as a copy", f"""INSERT INTO imap_lines SELECT {cell(CEDAR)}, '2026', 8000, l.line_key, 1, NULL, NULL
     FROM lines l JOIN transactions t ON t.transaction_key = l.transaction_key WHERE t.superseded = 1"""),
    ("a line that is not in the store", "a line on a row that is not in the store", on_line("line_key = 'aaaaaaaaaaaaaaaa:1:1:1'", MAPLE)),
    ("a line whose remittance is not on file", "a line on a row whose remittance is not on file",
     f"DELETE FROM transactions WHERE transaction_key = (SELECT transaction_key FROM lines WHERE line_key = {line(MAPLE)})"),
    ("a row left out", "a line on a row that is not there", f"DELETE FROM imap_cells WHERE cell_id = {cell(MAPLE, '11200')}"),
    ("a line of another plan", "lines of one payer, contract class and group under two plans", on_line(f"cell_id = {cell(CEDAR)}", MAPLE)),
    ("a row of another plan", "lines of one payer, contract class and group under two plans", on_cell(BIRCH, f"plan_id = '{CEDAR}'", "17000")),
    ("two plans on one row", "a plan's row holds more than one contract class",
     f"UPDATE imap_lines SET cell_id = {cell(MAPLE)} WHERE cell_id = {cell(BIRCH)}", f"UPDATE imap_lines SET cell_id = {cell(MAPLE, '99214')} WHERE cell_id = {cell(BIRCH, '99214')}"),
    ("a PA's line on the physicians' row", "a line on the row of another type of clinician", on_line(f"cell_id = {cell(MAPLE)}", MAPLE, "99213", "pa_np")),
    ("a line that names nobody, at a PA's price, on the physicians' row", "a line on the row of another type of clinician",
     on_line(f"cell_id = {cell(MAPLE)}", MAPLE, "99213", "pa_np", which="npi IS NULL")),
    ("a line on the row of another code", "a line on a row of another code, part or place", on_line(f"cell_id = {cell(MAPLE, '99214')}", MAPLE)),
    ("a denied line on a row", "a line on a row that is neither in the year's money nor behind a price", f"""INSERT INTO imap_lines
     SELECT {cell(MAPLE)}, '2026', 0, line_key, 0, NULL, NULL FROM lines WHERE paid_cents = 0 AND allowed_cents IS NULL AND payer_name = 'AETNA' LIMIT 1"""),
    ("a line under another clinician", "a line under another clinician, or a number that is nobody's shown as a person's",
     on_line(f"npi = '{TWO}'", MAPLE, which=f"npi = '{ONE}'")),
    ("a line under another office", "a line under another office", on_line("office_id = 2", MAPLE, which="office_id = 1")),
    ("a line of another year of service", "a line under another year of service", on_line("year = '2025'", MAPLE)),
    ("a line's amount off by a cent", "a line with another amount for one unit", on_line("per_cents = per_cents + 1", MAPLE)),
    ("a price read on a payment at half", "a line the map reads a price on, though it shows none", on_line("priced = 1", MAPLE, "17110", which="priced = 0")),
    ("a full price that is not read", "a line at the full price that the map reads no price on", on_line("priced = 0", MAPLE)),
    # the plans: names, patients, folds
    ("the row of a plan that is not listed", "a row of a plan that is not in the list of plans", f"DELETE FROM imap_plans WHERE plan_id = '{CEDAR}'"),
    ("a plan's name of two patients", "a row of fewer than 11 patients",
     """INSERT INTO imap_plans SELECT 'aaaaaaaaaaaa', 'bbbbbbbbbbbb', 'TRICARE', 'tricare', 'tricare', 'no', NULL, 'TRICARE', 'TRICARE', '[]', NULL, '', 0, 2, '2026-02', '2026-03'""",
     "UPDATE imap_uses SET plan_id = 'aaaaaaaaaaaa' WHERE plan_id = ''"),
    ("the same, said to be of eleven", "a row of fewer than 11 patients",
     """INSERT INTO imap_plans SELECT 'aaaaaaaaaaaa', 'bbbbbbbbbbbb', 'TRICARE', 'tricare', 'tricare', 'no', NULL, 'TRICARE', 'TRICARE', '[]', NULL, '', 0, 11, '2026-02', '2026-03'""",
     "UPDATE imap_uses SET plan_id = 'aaaaaaaaaaaa' WHERE plan_id = ''"),
    ("a plan of 22 patients that has no row", "lines of 11 patients or more in the year's money that are on no row of any plan", *folded_away(CEDAR)),
    ("one with nothing in the year that has none", "a plan with 11 patients or more, none of them in the year, that has no row", *folded_away(world.plan_id("quiet"))),
    ("a plan of 11 patients in a fold", "a plan with 11 patients or more, hidden in a fold", on_plan(EPO, "fold = 'list', folded = 1, ptype = NULL, payer_names = '[]'")),
    ("a fold of three plans that has two", "a fold that holds another number of plans than it says", on_plan(SMALL_CIGNA, "folded = 3")),
    ("another number of patients", "a row that says another number of patients", on_plan(MAPLE, "patients = 41")),
    ("a payer's name with one patient", "a payer's name with fewer than 11 patients behind it",
     f"UPDATE lines SET payer_name = 'MAPLE TRUST' WHERE line_key = {line(MAPLE)}", on_plan(MAPLE, """payer_names = '["AETNA", "MAPLE TRUST"]'""")),
    ("payers' names on a fold", "payers' names on a fold, or more than 8 of them", on_plan(SMALL_CIGNA, """payer_names = '["CIGNA"]'""")),
    ("nine payers' names", "payers' names on a fold, or more than 8 of them", on_plan(MAPLE, f"payer_names = '{json.dumps(['AETNA'] * 9)}'")),
    ("other months of payments", "a row that says other months of payments", on_plan(MAPLE, "first_month = '2025-01'")),
    ("another product type", "a plan of another product type than its lines say", on_plan(MAPLE, "ptype = 'HMO'")),
    ("the contract class of another plan", "a plan under the contract class of another", on_plan(CEDAR, "name = 'Aetna commercial PPO (BIRCH PPO)'")),
    ("a row of three patients that does not say so", "a row not marked as resting on fewer than 11 patients", on_cell(BIRCH, "few_patients = 0", "17000")),
    ("a row said to rest on few patients", "a row marked as resting on few patients, with 11 or more", on_cell(MAPLE, "few_patients = 1")),
    ("a drug among the services", "a code in the wrong group (services, drugs, skin substitutes, radiation)", on_cell(MAPLE, "group_name = 'services'", "J3301", "any")),
    ("another number of plans on a list", "a price list that says another number of plans", "UPDATE imap_lists SET plans = 2 WHERE base = 'Aetna'"),
    ("a list that is not there", "a plan on a price list that is not there", "DELETE FROM imap_lists WHERE base = 'Humana'"),
    ("a plan without its price list", "a plan with no price list, though its payer group is one company's", on_plan(MAPLE, "list_id = NULL")),
    ("two main lists", "an insurer with more than one main price list", "INSERT INTO imap_lists VALUES ('cccccccccccc', 'Aetna', 'Aetna', 0, 0)"),
    ("an office of nobody's", "an office that is no location of EMA's", "UPDATE imap_offices SET name = 'Office C' WHERE office_id = 2"),
    ("an office in the other state", "an office in another state than its claims say", "UPDATE imap_offices SET state = 'KY' WHERE office_id = 2"),
    ("an id that is none", "the id of an insurer that is not 12 hex characters", on_plan(MAPLE, "insurer_id = 'Aetna'")),
    ("no key", "no key for the map's ids in the store: anyone could test a guessed group number against them", "DELETE FROM meta WHERE key = 'imap:key'"),
    # the prices (point 2)
    ("a price off by a cent", A_PRICE, on_cell(MAPLE, "price_cents = price_cents + 1", "99214")),
    ("a price where the lines agree on none", A_PRICE, on_cell(MAPLE, "price_cents = 7000, price_from = 'plan', price_share = 0.5455", "11305")),
    ("few payments shown as a price", A_PRICE, on_cell(MAPLE, "price_from = 'plan'", "11200")),
    ("few payments that agree on less than they do", A_GAIN, on_cell(MAPLE, "price_share = 0.5", "11200")),
    ("a plan 4 percent under its list, at the list's price", A_PRICE, on_cell(CEDAR, "price_cents = 7200, price_from = 'list'")),
    ("a plan 4 percent under its list, the list not said", A_PRICE, on_cell(CEDAR, "list_cents = NULL")),
    ("the list's price of last year beside the plan's own", A_PRICE, on_cell(CEDAR, "last_cents = 7200")),
    ("last year's price, though this year has one", A_PRICE, on_cell(MAPLE, "price_cents = 9500, price_year = '2025', last_cents = NULL", "99214")),
    ("a PA at the physicians' price", A_PRICE, on_cell(MAPLE, "price_cents = 7200", "99213", "pa_np")),
    ("another number of lines behind a price", A_PRICE, on_cell(MAPLE, "price_lines = price_lines + 1")),
    ("no price where there is one", A_PRICE, on_cell(MAPLE, "price_cents = NULL, price_from = 'none', price_year = NULL", "88305", "any")),
    ("lines that name nobody, compared", "lines that name no clinician, with a price of their own",
     on_cell(MAPLE, "price_from = 'plan', price_cents = 6600", "99213", "unnamed")),
    ("few payments that name nobody, with their price", "lines that name no clinician, with a price of their own",
     on_cell(MAPLE, "price_from = 'few', price_cents = 6600, price_year = '2026', price_share = 0.9", "99213", "unnamed")),
    ("a list's price off by a cent", A_LIST, on_price("price_cents = price_cents + 1")),
    ("a list's share", A_LIST, on_price("share = share - 0.1")),
    ("a list's middle", A_LIST, on_price("middle_cents = middle_cents - 1")),
    ("a list's price for a PA", A_LIST, on_price("pa_np_cents = pa_np_cents + 1")),
    ("a list's price for a PA, by no rule", A_LIST, on_price("pa_np_cents = 9000", "99214")),
    ("a list's price for a PA, left out for one code", A_LIST, on_price("pa_np_cents = NULL", "99214")),
    ("a list's lines", "a list's price read on another number of lines", on_price("lines_all = lines_all - 1")),
    ("a list's price left out", "a list's price read on another number of lines", f"DELETE FROM imap_list_prices WHERE code = '88305' AND list_id = '{LISTS['Aetna']}'"),
    ("a list's price no line gives", "a list's price read on another number of lines", f"""INSERT INTO imap_list_prices SELECT list_id, '2024', code, part, place, price_cents,
     lines, share, lines_all, middle_cents, pa_np_cents, pa_np_how FROM imap_list_prices WHERE code = '88305' AND list_id = '{LISTS['Aetna']}'"""),
    # Medicare (point 3)
    ("Medicare's fee at 99 percent", A_FEE, on_cell(MAPLE, "medicare_cents = 8862")),
    ("Medicare's fee off by a cent", A_FEE, on_cell(MAPLE, "medicare_cents = medicare_cents + 1")),
    ("Medicare's fee of the other state", A_FEE, on_cell(HUMANA, "medicare_cents = 9009")),
    ("Medicare's whole fee for a PA", A_FEE, on_cell(MAPLE, "medicare_cents = 8952", "99213", "pa_np")),
    ("Medicare's fee of the year before", A_FEE, on_cell(MAPLE, "medicare_cents = medicare_last_cents")),
    ("Medicare's fee of last year off", A_FEE, on_cell(MAPLE, "medicare_last_cents = medicare_last_cents - 5")),
    ("Medicare's fee of next year left out", A_FEE, on_cell(MAPLE, "medicare_next_cents = NULL")),
    ("no word on where the fee is from", A_FEE, on_cell(KY, "medicare_from = NULL")),
    ("what Medicare paid, though it has a fee", A_FEE, on_cell(KY, "medicare_from = 'paid'")),
    ("Medicare's own row at 99 percent", "Medicare's own price is not its published fee", on_cell(KY, "price_cents = 8862")),
    ("Medicare paid 99 percent, on the remittances too", "Medicare's own price is not its published fee",
     "UPDATE lines SET allowed_cents = 8862 WHERE allowed_cents = 8952 AND payer_name = 'KY MEDICARE'",
     f"UPDATE imap_lines SET per_cents = 8862 WHERE cell_id = {cell(KY)}", on_cell(KY, "price_cents = 8862, list_cents = 8862")),
    ("Medicare's rows taken for an insurer's", "no row of Medicare's has a price to set beside its fee: nothing here shows that units, state, place and clinician are read right",
     "UPDATE imap_plans SET kind = 'commercial' WHERE kind = 'medicare'"),
    # the gain (point 4)
    ("a gain worked out on charges", A_GAIN, f"UPDATE imap_cells SET year_allowed_cents = year_charge_cents WHERE plan_id = '{MAPLE}'"),
    ("a gain worked out on what was paid", A_GAIN, f"UPDATE imap_cells SET year_allowed_cents = year_paid_cents WHERE plan_id = '{MAPLE}'"),
    # payer_rates (point 5)
    ("another amount in payer_rates", "a price of payer_rates that this check does not find on the payer's lines",
     "UPDATE payer_rates SET mode_cents = mode_cents + 1 WHERE payer_group = 'Cigna' AND code = '99214'"),
    ("payer_rates empty", "payer_rates is empty: there is nothing to compare the lists with", "DELETE FROM payer_rates"),
    ("a list's price its own lines do not give", "a price of the list that its own lines do not give", on_price("price_cents = 5300", "88305")),
    # the open short payments
    ("an item on another plan", "an item on another plan than its line's", f"UPDATE imap_items SET plan_id = '{CEDAR}' WHERE plan_id = '{MAPLE}'"),
    ("an item on no plan", "an item on another plan than its line's", f"UPDATE imap_items SET plan_id = NULL WHERE plan_id = '{MAPLE}'"),
    ("an item on another list", "an item on a plan that is not there, or on another price list than its plan's",
     f"UPDATE imap_items SET list_id = '{LISTS['Cigna']}' WHERE plan_id = '{MAPLE}'"),
    ("an item left out", "an open item of the worklist that is on no plan", f"DELETE FROM imap_items WHERE plan_id = '{MAPLE}'"),
    ("a contract question on one plan", "a contract question on a plan, or on no price list: it is its price list's",
     f"UPDATE imap_items SET plan_id = '{MAPLE}' WHERE plan_id IS NULL"),
    ("an item of another code", "an item with another signal or code than detection gives it", f"UPDATE imap_items SET code = '99214' WHERE plan_id = '{MAPLE}'"),
    ("an item that is not there", "an item that is not among detection's rate items", "UPDATE imap_items SET finding_id = 'aaaaaaaaaaaaaaaaaaaaaaaa' WHERE plan_id IS NULL"),
    # the run
    ("a newer analysis", "a newer analysis is on file: the map's prices are an older one's", """INSERT INTO detection_runs (run_id, started_at, finished_at, version, lines, findings)
     SELECT 'run-2', '2099-01-01T00:00:00+00:00', '2099-01-01T00:01:00+00:00', version, lines, findings FROM detection_runs"""),
    ("a build that stopped", "the last build stopped: these tables are an older one's",
     """INSERT INTO meta VALUES ('imap:error', '{"version": "1", "type": "ValueError", "at": "2026-12-12T09:00:00+00:00"}')"""),
    ("another version of detection", "the map names another version of detection than its run does", on_info("detect_version", "2.13-0000")),
    ("a check of the build's own that missed", "the build's own checks missed something", on_info("checks[0].missed", 3)),
    ("a feed that reaches another day", "the map says the feed reaches another day than detection does", on_info("newest_payment", "2026-12-09")),
    ("the prices of another year", "the year the prices are read in is not the newest year of service", on_info("price_year", "2025")),
    ("no manifest", "no run on file has the map's step in its manifest: its seconds and memory are not known", "DELETE FROM run_log"),
    ("a step that did not finish", "the step did not finish: the tables are an older run's", "UPDATE run_log SET summary = json_set(summary, '$.steps[1].ok', json('false'))"),
]


SOMEONE = "(SELECT {} FROM claims WHERE contract_class = 'MAPLE PPO' LIMIT 1)"
ODD_MISTAKES = [        # planted in the second practice
    # who billed a line, where no remittance names a clinician and the practice's own claims do
    ("the clinician of the practice's claim left out", "a line that does not carry the clinician the practice's own claim names", on_line("npi = NULL", MAPLE)),
    ("a visit at another amount, taken for one that names nobody", "a line on the row of another type of clinician",
     f"UPDATE imap_lines SET cell_id = {cell(HUMANA, '99213', 'unnamed')} WHERE cell_id = {cell(HUMANA)} AND per_cents = 5000"),
    ("a PA of the practice's claims, on the physicians' row", "a line on the row of another type of clinician", on_line(f"cell_id = {cell(MAPLE)}", MAPLE, "99213", "pa_np")),
    ("the person the remittance names, replaced by the claim's", "a line under another clinician, or a number that is nobody's shown as a person's",
     f"UPDATE imap_lines SET npi = '{PA}' WHERE npi = '{FELLOW}'"),
    ("the practice's own number shown as a person's", "a line under another clinician, or a number that is nobody's shown as a person's",
     f"UPDATE imap_lines SET npi = '{PRACTICE}' WHERE cell_id = {cell(HUMANA, '99213', 'unnamed')}"),
    ("the clinician of a void", "a line that does not carry the clinician the practice's own claim names",
     on_line(f"npi = '{PA}'", HUMANA, which="line_key IN (SELECT line_key FROM lines JOIN claims_837 USING (patient_control_number) WHERE frequency_code = '8')")),
    ("detection's own record of a list, not read again", A_LIST, on_price("lines = 96, share = 0.5, middle_cents = 6120, pa_np_cents = NULL, pa_np_how = NULL")),
    # where, and what
    ("a hospital visit beside the office fee", A_FEE, f"UPDATE imap_cells SET medicare_cents = {medicare_amount('2026', 'KY', '17110')} WHERE place = 'facility'"),
    ("the reading alone beside the whole fee", A_FEE, f"UPDATE imap_cells SET medicare_from = 'published', medicare_cents = {medicare_amount('2026', 'KY', '88305')} "
     f"WHERE part = '26' AND plan_id = '{KY}'"),
    ("a fee between two states', where one is known", A_FEE, on_cell(HUMANA, "medicare_cents = 8980")),
    ("the surgery center's claims left on a list", "a list's facility price that is still read with the surgery center's own claims",
     "UPDATE imap_list_prices SET lines = 28, lines_all = 28 WHERE place = 'facility'"),
    ("the surgery center beside a clinician's fee", "a surgery center's own fee, set beside Medicare's for a clinician",
     "UPDATE imap_cells SET medicare_cents = 12000, medicare_from = 'published' WHERE place = 'center'"),
    ("a price read on a day under Medicare's rule of 2027", "a line the map reads a price on, though it shows none",
     "UPDATE imap_lines SET priced = 1 WHERE year = '2027'"),
    ("a price of a fold over all insurers", A_PRICE, f"UPDATE imap_cells SET price_cents = 7100, price_from = 'few', price_year = '2026' WHERE plan_id = '{FOLD}'"),
    ("a plan of 22 patients in the fold over all insurers", "a plan with 11 patients or more, hidden in a fold",
     f"UPDATE imap_lines SET cell_id = 99 WHERE cell_id = {cell(HUMANA, '99213', 'pa_np')}"),
    # what may never be stored
    *((f"{what} in a plan's name", f"{fault} in the map's own text", on_plan(CIGNA, f"name = 'Cigna (' || {value} || ')'")) for what, fault, value in (
        ("an employer's group number", "an employer group's number", "'gx 770077'"), ("a member's number", "a member's number", SOMEONE.format("patient_id")),
        ("a claim's number", "a claim's number", SOMEONE.format("patient_control_number")), ("a check's number", "a check's number", "(SELECT MAX(trace_number) FROM transactions)"),
        ("a patient's name", "a patient's name", SOMEONE.format("patient_first || ' ' || patient_last")))),
    ("a contract class that is a code, in a plan's name", "a contract class that is a code, in the map's own text",
     "UPDATE claims SET contract_class = 'NQ 7700123' WHERE contract_class = 'BIRCH PPO'", on_plan(BIRCH, "name = 'Aetna commercial (nq7700123)'")),
]


@pytest.mark.parametrize("of, fault, statements", [(of, fault, statements) for of, table in (("good", MISTAKES), ("odd", ODD_MISTAKES)) for _name, fault, *statements in table],
                         ids=[name for name, *_more in MISTAKES + ODD_MISTAKES])
def test_a_planted_mistake_is_noticed(store, capsys, of, fault, statements):
    code, out = run(capsys, store(*statements, of=of))
    assert code == 1 and fault in found(out, WRONG), found(out, WRONG)
    assert "The map is not what the store says" in out


MEDICAID = ODD.plan_id("medicaid")
LOCKED = """INSERT INTO meta VALUES ('archive:locked_years', '["2025"]')"""
MOVED_OUT = (LOCKED.replace("2025", "2024"),        # (the archive's pass: a bill of 2024 leaves, and that year's prices stay as they were)
             "INSERT INTO archive_bills (bill, lines, archived_at) VALUES ('CB0000001', 1, '2099-01-01T00:00:00+00:00')",
             f"DELETE FROM lines WHERE patient_control_number = '{next(ODD.claim_id(l.claim) for l in odd('cigna', who='one') if l.served < '2025')}'")
TAKEN_BACK = "UPDATE lines SET service_date = '2026-01-12' WHERE claim_status_code = '22'"
HONEST = [      # (what is so, the practice, how the check says it, the statements): different for a reason, so it passes
    ("a hole in the feed's last days", "good", "payments dated after the day the feed reaches (a hole in it, or payers that are behind)",
     "UPDATE meta SET value = json_set(value, '$.date', '2026-12-09') WHERE key = 'feed:date'", on_info("newest_payment", "2026-12-09")),
    ("a list of a year the archive took bills of", "good", "prices of a year the archive has taken lines of: detection keeps them as they were",
     LOCKED, on_price("middle_cents = middle_cents - 1", year="2025")),
    ("payer_rates of such a year", "good", "a year the archive has taken lines of: both tables keep it as it was read then",
     LOCKED, "UPDATE payer_rates SET mode_cents = mode_cents + 1 WHERE year = '2025'"),
    ("a bill moved out after the build, in the accounting", "odd",
     "lines the archive moved out of the store after the map was made (their dollars cannot be checked here)", *MOVED_OUT),
    ("a bill moved out after the build, in its month", "odd", "a month the archive has taken lines of since the analysis: exposure still has them", *MOVED_OUT),
    ("a payment taken back by an entry of another day", "good",
     "payments the ledger says were taken back in parts, by a later check's own entry, or under another number of the claim", TAKEN_BACK),
    ("an entry of a payment that is not on file", "good",
     "entries that take back an amount of no payment the ledger calls taken back (its payment is not on file, or was another insurer's)", TAKEN_BACK),
    ("half a cent of one unit, rounded up", "odd", "half a cent of one unit, rounded the other way",
     "UPDATE imap_lines SET per_cents = 3001 WHERE line_key = (SELECT line_key FROM lines WHERE procedure_code = '88305' AND paid_units = 2)"),
    ("half a cent of Medicare's fee, rounded down", "good", "half a cent of Medicare's fee, rounded the other way",
     on_cell(MAPLE, "medicare_last_cents = 7080", "99213", "pa_np")),
    ("one payer, read as two insurers by its contract classes", "good", "a payer whose lines are under more than one insurer (its contract classes, ids or groups name them)",
     on_plan(CEDAR, "insurer_id = 'dddddddddddd'")),
    ("a short payment of a plan too small to name", "good", "short payments of plans too small to name: on no row of the page",
     f"""UPDATE findings SET line_key = (SELECT line_key FROM lines WHERE payer_name = 'TRICARE' LIMIT 1)
         WHERE finding_id = (SELECT MAX(finding_id) FROM imap_items WHERE plan_id = '{MAPLE}')""",
     f"UPDATE imap_items SET plan_id = NULL, list_id = NULL WHERE finding_id = (SELECT MAX(finding_id) FROM imap_items WHERE plan_id = '{MAPLE}')"),
    ("one review of several claims", "good", "reviews of several claims: the plan with most of their lines is taken as the map gives it",
     f"UPDATE findings SET line_key = NULL WHERE finding_id = (SELECT MAX(finding_id) FROM imap_items WHERE plan_id = '{MAPLE}')"),
    ("a manifest too long for the store", "good", "the run's manifest was cut short in the store: its steps are in the log file of that run",
     "UPDATE run_log SET summary = substr(summary, 1, 100)"),
]


@pytest.mark.parametrize("of, reason, statements", [(of, reason, statements) for _name, of, reason, *statements in HONEST], ids=[name for name, *_more in HONEST])
def test_an_honest_difference_is_named_and_passes(store, capsys, of, reason, statements):
    code, out = run(capsys, store(*statements, of=of))
    assert code == 0 and reason in found(out, REASON) | found(out, OPEN), out


# ============================================================================ what the map has learned since, each rule on a practice of its own
# These maps are the program's own. Most of the practices are those of the map's own tests (tests/test_insurer_map.py), each of which runs here once
# on a store in a file and leaves it. The check has to be silent on the right map, and to name the mistake once a row says, by hand, what the map
# said before it knew the rule.
DAY = {"dos": "20260301"}


def beside(w, *remittances: tuple) -> None:
    """Anthem's 12 visits at $72.00, and what it sent on other days: (the day, its claims)."""
    made.staff(w)
    w.remit(made.many(100, 12, *made.FULL), made.PAID, *made.ANTHEM)
    for day, *claims in remittances:
        w.remit(claims, day, *made.ANTHEM)
    made.run(w)


def a_denial_that_allows_the_whole_charge(w) -> None:
    """All of it left to the patient in March. In April a denial that calls the whole charge its allowed amount: it answers nothing."""
    beside(w, (made.MARCH, made.on_patient(200)),
           (made.APRIL, made.claim(200, made.sv("99213", "160.00", "0.00", "160.00", "1", "CAS*CO*16*160.00~", DAY["dos"]), "160.00", "0.00", **DAY)))


def one_of_two_answers_taken_back(w) -> None:
    """Two visits of one day left to the patient, and an entry that takes one of them back: the other one stands."""
    beside(w, (made.MARCH, made.on_patient(200), made.on_patient(200)), (made.APRIL, made.taken_off_patient(200)))


def one_of_two_payments_taken_off(w) -> None:
    """A destruction paid in February and a visit of the same day paid in March, $72.00 each. A claim of April lists both again and takes off
    one $72.00: one of the two payments before it is not counted, and nothing says which."""
    day, gone = "20260201", ("17110", "180.00", "72.00")
    both = (made.sv("99213", "160.00", "72.00", "72.00", "1", "CAS*CO*45*88.00~", day) + made.sv("17110", "180.00", "72.00", "72.00", "1", "CAS*CO*45*108.00~", day))
    beside(w, (made.PAID, *made.many(150, 12, *gone)), ("20260210", made.visit(200, *gone, dos=day)), (made.MARCH, made.visit(200, *made.FULL, dos=day)),
           (made.APRIL, made.at_claim(made.claim(200, both, "340.00", "144.00", dos=day), "72.00", "CO*B13*72.00")))


def a_pas_price_by_the_offices_state(w) -> None:
    """An insurer that pays an NP in Kentucky its whole price of $110.43 and one in Indiana $93.87, which is 85 percent of it. Medicare's own
    visits of the same days tell the two states apart. No one price of its list is an NP's."""
    days = {"KY": [f"202602{d:02d}" for d in range(1, 21)], "IN": [f"202603{d:02d}" for d in range(1, 21)]}
    np = {"npi": made.NP, "prov": made.NR}
    of = lambda i, allowed, on, **kw: [made.visit(i + k, "99214", "223.65", allowed, dos=d, **np, **kw) for k, d in enumerate(on)]      # noqa: E731
    at = {s: f"{(85 * medicare_amount('2026', s, '99214') + 50) // 100 / 100:.2f}" for s in days}
    w.remit(made.many(1, 25, "99214", "223.65", "127.80", cfi="MB") + of(40, at["KY"], days["KY"], cfi="MB"), made.PAID, "KY MEDICARE", "15102")
    w.remit(of(70, at["IN"], days["IN"], cfi="MB"), made.PAID, "IN MEDICARE", "08102")
    w.remit(made.many(100, 20, "99214", "223.65", "110.43") + of(200, "110.43", days["KY"][:12]) + of(300, "93.87", days["IN"][:16]), made.PAID, *made.UNITED)
    made.run(w)


def an_np_paid_in_full_for_all_but_a_biopsy(w) -> None:
    """An insurer that pays an NP its whole price for a visit, and has paid none of them for a biopsy yet: by its own rule that is the whole
    price too."""
    beside(w, (made.PAID, *made.many(120, 20, *made.FULL), *made.many(150, 24, *made.FULL, npi=made.NP, prov=made.NR), *made.many(180, 24, "11102", "150.00", "90.00")))


def a_drug_sent_with_its_modifier(w) -> None:
    """The insurer sends JZ (no drug was wasted) in the code's own field."""
    beside(w, (made.PAID, *(made.claim(200 + k, made.sv("J3301 JZ", "10.00", "2.00", "2.00", "1", "CAS*CO*45*8.00~"), "10.00", "2.00") for k in range(12))))


def medicare_under_older_names(w) -> None:
    """Medicare's payments of January 2024 are too old to be on a row, and came under two names it has not used since, 15 under each: $97.50,
    the year before its newest price. Another company, gone since, paid 30 visits of that month $90.00."""
    made.staff(w)
    w.remit(made.many(100, 12, *made.FULL), made.PAID, *made.ANTHEM)
    then = {"dos": "20240110", "cfi": "MB"}
    w.remit(made.many(200, 15, "17110", "180.00", "97.50", **then), "20240201", "KENTUCKY MEDICARE", "15101")
    w.remit(made.many(220, 15, "17110", "180.00", "97.50", **then), "20240202", "MEDICARE OF KENTUCKY", "15102")
    w.remit(made.many(240, 30, "17110", "180.00", "90.00", dos="20240110"), "20240203", "OAKFIELD BENEFIT ADMINISTRATORS", "OAKFI")
    w.remit(made.many(300, 30, "17110", "180.00", "99.31", dos="20250310", cfi="MB"), "20250401", "KY MEDICARE", "15102")
    made.run(w)


def everybody_under_several_names(w) -> None:
    """Every way a remittance can name somebody (PEOPLE there), each on a plan of its own beside eleven others, under names of its own."""
    counted = {}
    for n, (said, people) in enumerate(made.PEOPLE.values()):
        counted[cls := f"TREE{chr(65 + n)} PPO"] = 11 + people
        own = [(last and last + chr(65 + n), first, member.replace("M000", f"M{n:03d}")) for last, first, member in said]
        w.remit(made.many(1000 + 100 * n, 11, *made.FULL, cls=cls) + [made.named(1050 + 100 * n + k, *who).replace("NM1*82*", f"REF*CE*{cls}~NM1*82*", 1)
                                                                      for k, who in enumerate(own)], made.PAID, *made.ANTHEM)
    made.run(w)
    assert {cls: made.plan(w, f"Anthem commercial PPO ({cls})")["patients"] for cls in counted} == counted


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """The store of one of these practices, with the map the program makes of it and the manifest of its run: built(practice), made once."""
    on_file: dict = {}

    def of(practice) -> Path:
        if practice not in on_file:
            w = made.World(tmp_path_factory.mktemp("rule"), "file")
            (practice if callable(practice) else getattr(made, f"test_{practice}"))(w)
            ran_the_step(w.store.conn)
            w.store.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            w.store.close()
            on_file[practice] = w.tmp / "s.sqlite"
        return on_file[practice]
    return of


def case(name: str) -> str:
    """The plan of one case of money_answered_twice_is_counted_once (ANSWERS there)."""
    n = list(made.ANSWERS).index(name)
    return f"Anthem commercial PPO (TREE{chr(65 + n // 26)}{chr(65 + n % 26)} PPO)"


def on_list(base: str, change: str, code: str = "99213") -> str:
    return f"UPDATE imap_list_prices SET {change} WHERE list_id = '{base}' AND code = '{code}' AND year = '2026'"


def used(plan: str, was: str, now: str) -> str:
    """All of a plan's lines of one use, as those of another."""
    return f"UPDATE imap_uses SET use = '{now}' WHERE plan_id = '{plan}' AND use = '{was}'"


def counted_as(plan: str, was: str, now: str, n: int, charge: int = 16000, allowed: int = 7200, paid: int = 0, patient: int = 0) -> list[str]:
    """n of a plan's lines of one use counted under another: lines of these amounts each, all in the year."""
    figures = dict(zip(check.FIGURES, (n, n * paid, n, n * charge, n * allowed, n * paid, n * patient)))
    return [f"UPDATE imap_uses SET {', '.join(f'{f} = {f} - {v}' for f, v in figures.items())} WHERE plan_id = '{plan}' AND use = '{was}'",
            f"INSERT INTO imap_uses VALUES ('{plan}', '{now}', {', '.join(map(str, figures.values()))}) ON CONFLICT DO UPDATE SET "
            + ", ".join(f"{f} = {f} + excluded.{f}" for f in figures)]


def named_on(claim: int, npi: str | None) -> str:
    """Another clinician on the map's line of that claim."""
    return (f"UPDATE imap_lines SET npi = {repr(npi) if npi else 'NULL'} "
            f"WHERE line_key = (SELECT line_key FROM lines WHERE patient_control_number = '{made.pcn(claim)}')")


ANTHEM, UNITED, OAK, MAPLES, ELDER, ALDER = ("Anthem commercial PPO", "UnitedHealth commercial PPO", *(f"Anthem commercial PPO ({n} PPO)" for n in (
    "OAK", "MAPLE", "ELDER", "ALDER")))
OAKFIELD, BIRCHWOOD = "Oakfield Benefit Administrators commercial PPO", "Birchwood Benefit Plans commercial PPO"
BCBS, TPAS = "Anthem / BCBS", "Self-funded plan TPAs"
A_CUT = "two visits of a day, the later one's claim cut by 2 percent"
PAID, SECOND = dict(paid=7200), dict(allowed=1790, paid=1790)           # a visit paid in full, and what a second insurer paid of one
FEW, NOT_FEW = "a row not marked as resting on fewer than 11 patients", "a row marked as resting on few patients, with 11 or more"
NOT_THE_CLAIMS, OTHER_TYPE = "a line that does not carry the clinician the practice's own claim names", "a line on the row of another type of clinician"
OLDER, BEYOND = "a row whose money at an earlier year's price is not that of its lines", "the money paid or taken at claims themselves is not the store's"
LONGER = "a list's price read on another number of lines"
MEDICARE = "Medicare KY (CGS J15) Part B"
OTHER_NAME = "older lines under a payer's name that no row shows: taken as the plan's own, they give the map's price"
UNPLACED = "a list some of whose lines are of plans folded across lists, or too small to name"
NO_PRICE = "a payment taken back, listed again later or paid as second insurer is no price on the list"
REVIEWS = "reviews of several claims: the plan with most of their lines is taken as the map gives it"
NO_MEDICARE = "no row of Medicare's has a price to set beside its fee: nothing here shows that units, state, place and clinician are read right"
LEARNED = [     # (the practice, what differs on its right map and why, the mistakes: what a row says by hand, how the check names it, the statements)
    # an answer left to the patient stands until the insurer pays, or leaves it to the patient again; and a payment listed again counts once
    ("money_answered_twice_is_counted_once", {
        "entries that take back an amount of no payment the ledger calls taken back (its payment is not on file, or was another insurer's)",
        "the list leaves out payments at half or at 85 percent, takes the higher of two amounts as common, and shows none under five lines"}, [
        ("a denial that takes back an answer left to the patient", A_USE, used(case("on the patient, then denied"), "patient", "replaced")),
        ("a second insurer's answer that takes it back", A_USE, used(case("on the patient, then a second insurer"), "patient", "replaced")),
        ("two answers left to the patient, both counted", A_USE, *counted_as(case("on the patient twice"), "replaced", "patient", 1, patient=7200)),
        ("a payment and its top-up, both counted", A_USE, *counted_as(case("paid $64.80, topped up by $7.20"), "replaced", "full", 1, allowed=6480, paid=6480)),
        ("another visit, replaced by a claim cut by 2 percent", A_USE, *counted_as(case(A_CUT), "full", "replaced", 1, **PAID))]),
    (a_denial_that_allows_the_whole_charge, set(), [
        ("a denial that allows the whole charge, taken for an answer", A_USE, used(ANTHEM, "patient", "replaced"), used(ANTHEM, "nothing", "patient"))]),
    ("a_year_of_visits_listed_again_is_that_many_visits", set(), [
        ("a year of visits listed again, counted twice", A_USE, *counted_as(ANTHEM, "replaced", "full", 30, **PAID)),
        ("the payments before them on the row too", "a line on a row that is neither in the year's money nor behind a price",
         f"""INSERT INTO imap_lines SELECT {cell(ANTHEM)}, '2026', 7200, line_key, 1, NULL, NULL FROM lines
             WHERE payer_name = 'ANTHEM' AND paid_cents = 7200 AND line_key NOT IN (SELECT line_key FROM imap_lines)""")]),
    (one_of_two_answers_taken_back, set(), [
        ("both answers of a day taken back by one entry", A_USE, *counted_as(ANTHEM, "patient", "replaced", 1, patient=7200)),
        ("neither of them taken back", A_USE, *counted_as(ANTHEM, "replaced", "patient", 1, patient=7200))]),
    (one_of_two_payments_taken_off, {"a claim that takes off less than its lines list again: whose payments those are is not said, and the rows tell"}, [
        ("two payments replaced by a claim that takes off one", A_USE, *counted_as(ANTHEM, "full", "replaced", 1, **PAID)),
        ("none replaced by it", A_USE, *counted_as(ANTHEM, "replaced", "full", 1, charge=18000, **PAID))]),
    # a second insurer's payment is no price, nor is one that was taken back
    ("a_second_insurers_payments_are_no_price_whatever_their_status", {NO_PRICE}, [
        ("a second insurer's payments counted as a first one's", A_USE, *counted_as(MAPLES, "second", "full", 40, **SECOND)),
        ("a list's price read on them", LONGER, on_list(BCBS, "price_cents = 1790, lines = 64, share = 0.625, lines_all = 64, middle_cents = 1790")),
        ("the patient's own reason 23 taken for another insurer's", A_USE, *counted_as(OAK, "full", "second", 5, allowed=16000, paid=1790, patient=14210))]),
    ("a_payment_taken_back_is_no_price", {NO_PRICE}, [
        ("a price read on payments taken back", A_PRICE, on_cell(ANTHEM, "price_cents = 6480, price_lines = 90, price_share = 0.6667, list_cents = 6480")),
        ("a list's price read on payments taken back", LONGER,
         on_list(BCBS, "price_cents = 6480, lines = 115, share = 0.7391, lines_all = 115, middle_cents = 6480"))]),
    # a physician's price is not the PA's of visits that name nobody
    ("visits_that_name_nobody_do_not_outvote_the_physicians", {
        "the physicians the remittances or the claims name say another price than the visits that name nobody: they say it alone"}, [
        ("a physician at the PA's price of visits that name nobody", A_PRICE,
         on_cell(ANTHEM, "price_cents = 6120, price_lines = 90, price_share = 0.6111, list_cents = 6120")),
        ("a list that says so", A_LIST, on_list(BCBS, "price_cents = 6120, lines = 90, share = 0.6111, middle_cents = 6120")),
        ("a PA at 85 percent of that", A_LIST, on_list(BCBS, "pa_np_cents = 5202"))]),
    ("a_list_read_on_pas_alone_is_no_physicians_price", set(), [
        ("a physician at a price read on PAs alone", A_PRICE,
         on_cell(ANTHEM, "price_from = 'list', price_cents = 5000, price_year = '2026', price_lines = 24, price_share = 1, list_cents = 5000", "17000")),
        ("a price read on PAs alone beside the physician's", A_PRICE, on_cell(ANTHEM, "list_cents = 5000", "17000"))]),
    (a_pas_price_by_the_offices_state, {"the list gives a PA or NP 85 percent of its full price, or that full price, where their own lines are few"}, [
        ("a PA at 85 percent everywhere, where Kentucky's are paid in full", A_LIST, on_list("UnitedHealthcare", "pa_np_cents = 9387", "99214")),
        ("a PA in full everywhere, where Indiana's are paid 85 percent", A_LIST, on_list("UnitedHealthcare", "pa_np_cents = 11043", "99214"))]),
    (an_np_paid_in_full_for_all_but_a_biopsy, set(), [
        ("an NP at 85 percent, by an insurer that pays them in full", A_LIST, on_list(BCBS, "pa_np_cents = 7650", "11102")),
        ("no price for an NP, though the insurer's rule gives one", A_LIST, on_list(BCBS, "pa_np_cents = NULL", "11102"))]),
    # who saw the patient, by the practice's own claims; and a visit that names nobody goes by its price
    ("whom_the_837s_name_for_a_line", {"the list reads the lines of every clinician not known to be a PA or NP together", REVIEWS}, [
        ("nobody, where the claim's replacement names an NP", NOT_THE_CLAIMS, named_on(200, None)),
        ("the clinician of the first claim, not of its replacement", NOT_THE_CLAIMS, named_on(200, made.DOC)),
        ("the clinician of a void sent later", NOT_THE_CLAIMS, named_on(201, made.DOC)),
        ("the claim's clinician, not its line's own", NOT_THE_CLAIMS, named_on(202, made.DOC)),
        ("the claim's clinician, not the one the remittance names", "a line under another clinician, or a number that is nobody's shown as a person's",
         named_on(205, made.NP))]),
    ("a_price_list_knows_the_clinicians_the_837s_name", {"prices of a year the archive has taken lines of: detection keeps them as they were"}, [
        ("a list left as the remittances alone tell it, though its year's bills are all on file", A_LIST, "DELETE FROM meta WHERE key = 'archive:locked_years'")]),
    ("a_clinician_not_named_joins_a_price_that_few_payments_tell", set(), [
        ("15 visits that name nobody and agree, on a row of their own", OTHER_TYPE, on_cell("Payer Elder PPO (ELDER PPO)", "clinician = 'unnamed'")),
        ("nine that do not agree, on the physicians' row", OTHER_TYPE, on_cell("Payer Oak PPO (OAK PPO)", "clinician = 'physician'", "99213", "unnamed"))]),
    # which year's price, and whose; and a drug is a drug
    ("a_new_year_shows_the_lists_price_only_to_a_plan_that_was_paid_it", {"lines behind an old price, from before the two years of lines the map keeps", REVIEWS}, [
        ("the list's new price for a plan that was paid less", A_PRICE,
         on_cell(ALDER, "price_from = 'list', price_cents = 7560, price_year = '2026', price_lines = 340, last_cents = 7100")),
        ("the list's price of last year for a plan that was paid less then", A_PRICE, on_cell(OAK, "last_cents = 7100")),
        ("no price for a plan that was paid what the list paid", A_PRICE,
         on_cell(MAPLES, "price_from = 'none', price_cents = NULL, price_year = NULL, last_cents = NULL"))]),
    ("a_few_payments_that_agree_say_more_than_last_years_that_do_not", set(), [
        ("last year's many that do not agree, before this year's few that do", A_PRICE,
         on_cell(ANTHEM, "price_from = 'differ', price_cents = NULL, price_year = '2025', price_lines = 24, price_share = NULL")),
        ("last year's price, where this year's payments do not agree", A_PRICE,
         on_cell(ANTHEM, "price_from = 'plan', price_cents = 8800, price_year = '2025', price_share = 1", "11102"))]),
    (a_drug_sent_with_its_modifier, set(), [
        ("a drug sent with its modifier, among the services", "a code in the wrong group (services, drugs, skin substitutes, radiation)",
         on_cell(ANTHEM, "group_name = 'services'", "J3301 JZ", "any"))]),
    # companies that share a payer group share no price
    ("companies_of_one_payer_group_have_no_price_list_together", {"contract questions of a payer with no price list on the map: they stay on the worklist"}, [
        ("another company's price", A_PRICE,
         on_cell(BIRCHWOOD, "price_from = 'list', price_cents = 8100, price_year = '2026', price_lines = 25, price_share = 1, list_cents = 8100")),
        ("one price list for the companies of a group", "a price list of a payer group that holds many companies",
         f"INSERT INTO imap_lists VALUES ('cccccccccccc', '{TPAS}', '{TPAS}', 0, 2)",
         f"UPDATE imap_plans SET list_id = 'cccccccccccc' WHERE plan_id IN ('{OAKFIELD}', '{BIRCHWOOD}')"),
        ("the group's contract question on one company", "a contract question on a plan, or on no price list: it is its price list's",
         f"INSERT INTO imap_items (finding_id, plan_id, code, signal) VALUES ('a-question', '{OAKFIELD}', '99213', 'CONTRACT_RATE_GAP')"),
        ("a question left out, though its price list is on the map", "an open item of the worklist that is on no plan",
         "UPDATE findings SET payer_group = (SELECT base FROM imap_lists WHERE base LIKE 'Anthem%') WHERE finding_id = 'a-question'")]),
    # one person is one patient, and a price rests on the people whose payments it was read on
    (everybody_under_several_names, {NO_MEDICARE}, [
        ("one person of five claims, counted as five", "a row that says another number of patients", on_plan("Anthem commercial PPO (TREEG PPO)", "patients = 16")),
        ("a family on one number, counted as one", "a row that says another number of patients", on_plan("Anthem commercial PPO (TREEH PPO)", "patients = 12"))]),
    ("a_price_read_on_few_peoples_payments_stays_on_the_screen", set(), [
        ("a price one person's payments made, not marked", FEW, on_cell(ANTHEM, "few_patients = 0")),
        ("one that ten people's made, not marked", FEW, on_cell(UNITED, "few_patients = 0")),
        ("one that eleven people's made, marked", NOT_FEW, on_cell("Cigna commercial PPO", "few_patients = 1"))]),
    ("the_people_behind_a_price_are_those_of_its_clinicians_and_its_year", set(), [
        ("a list's price of a PA read on ten people of another plan, not marked", FEW, on_cell(MAPLES, "few_patients = 0", "99213", "pa_np")),
        ("this year's price of one person beside last year's of many, not marked", FEW, on_cell(UNITED, "few_patients = 0")),
        ("a price that is not the clinician's and rests on everybody, marked", NOT_FEW, on_cell(ELDER, "few_patients = 1", "88305", "any"))]),
    # money paid or taken at the claim itself, and money allowed at an earlier year's price
    ("money_paid_or_taken_at_the_claim_itself_is_beside_the_lines", {NO_MEDICARE}, [
        ("no word of the money at the claims themselves", BEYOND, on_info("claims_beyond_cents", 0), on_info("claims_beyond_n", 0)),
        ("a claim left out that was read before the store kept that figure", BEYOND,
         on_info("claims_beyond_cents", 4000 - 3 * 7200), on_info("claims_beyond_n", 4))]),
    ("the_money_allowed_at_an_earlier_years_price_is_counted_apart", set(), [
        ("a year's money all at the price of now", OLDER, on_cell(ANTHEM, "year_older_cents = 0")),
        ("money older than a price that is last year's own", OLDER, on_cell(UNITED, "year_older_cents = 400000")),
        ("money older than no price", OLDER, on_cell(ANTHEM, "year_older_cents = 4500", "99213", "unnamed"))]),
    # last year's price, where only its older payments say so
    (medicare_under_older_names, {OTHER_NAME, UNPLACED, NO_LINES}, [
        ("a price of the year before that those payments do not give", A_PRICE, on_cell(MEDICARE, "last_cents = 9751", "17110")),
        ("another company's price of that month", A_PRICE, on_cell(MEDICARE, "last_cents = 9000", "17110")),
        ("payments of another name that its price list was not read on", A_PRICE,
         "UPDATE imap_list_prices SET lines_all = 29 WHERE list_id = 'Medicare KY (CGS J15)' AND code = '17110' AND year = '2024'")]),
    # a fold's prices, and what a unit is
    ("a_fold_shows_the_prices_of_one_list_that_a_named_plan_uses", {NO_MEDICARE}, [
        ("the prices of a list that only a few people's plans use", "lines that name no clinician, with a price of their own",
         on_cell("Small plans of Humana, commercial", "price_from = 'plan', price_cents = 7200, price_year = '2026', price_lines = 20, price_share = 1",
                 "99213", "unnamed")),
        ("no price for a fold whose list a named plan uses", A_PRICE,
         on_cell("Small plans of Cigna, commercial", "price_from = 'none', price_cents = NULL, price_year = NULL, price_share = NULL"))]),
    ("units_of_a_dose_a_visit_and_a_misread_count", {NO_MEDICARE}, [
        ("three more lesions counted as one", A_ROW, on_cell(ANTHEM, "year_units = year_lines", "17003")),
        ("999 units of a visit", A_ROW, on_cell(ANTHEM, "year_units = 999 * year_lines", "99213", "unnamed"))]),
]


def here(path: Path, statement: str) -> str:
    """A statement of that table for the store at `path`. Every build keys its ids anew, so the table names a plan, or a price list, by its name."""
    conn = sqlite3.connect(path)
    for name, key in [*conn.execute("SELECT name, plan_id FROM imap_plans"), *conn.execute("SELECT base, list_id FROM imap_lists WHERE apart = 0")]:
        statement = statement.replace(f"'{name}'", f"'{key}'")
    conn.close()
    return statement


@pytest.mark.parametrize("practice, reasons", [
    pytest.param(practice, reasons, id=getattr(practice, "__name__", practice)) for practice, reasons, _mistakes in LEARNED])
def test_the_check_knows_what_the_map_has_learned(built, capsys, practice, reasons):
    code, out = run(capsys, path := built(practice))
    assert code == 0 and found(out, WRONG) == {} and set(found(out, REASON) | found(out, OPEN)) == reasons, out
    as_the_page_says(path, out)


@pytest.mark.parametrize("practice, fault, statements", [
    pytest.param(practice, fault, statements, id=name) for practice, _reasons, mistakes in LEARNED for name, fault, *statements in mistakes])
def test_a_map_that_has_not_learned_it_is_noticed(built, store, capsys, practice, fault, statements):
    path = built(practice)
    code, out = run(capsys, store(*(here(path, s) for s in statements), of=path))
    assert code == 1 and fault in found(out, WRONG), found(out, WRONG)


# ============================================================================================================= the rules, one by one
VISITS_OF = ("99213", "", "office")


def read_by_the_check(path) -> check.Check:
    c = check.Check(check.open_store(str(path)))
    c.the_run()
    c.the_money()
    c.the_prices(60, 1)
    c.medicare()
    c.the_gain()
    return c


# Four rules this check follows by their words, where the map did not when these were written (23 Dec 2026). They are read off the check itself, or
# hold it to a row written by hand, so they stay as they are once the map follows the words too.
@pytest.mark.parametrize("answers, uses", [
    # what a second insurer pays is no answer of the first one, whatever claim status it was sent with
    ([(made.MARCH, made.on_patient), (made.APRIL, made.after_another)], {"patient": 1, "second": 1}),
    # an entry that takes a payment back takes back that payment, and not the later answer that left the visit to the patient...
    ([("20260305", lambda i: made.visit(i, "99213", "160.00", "57.60", **DAY)), (made.MARCH, made.on_patient),
      (made.APRIL, lambda i: made.reversal(i, "99213", "160.00", "57.60", **DAY))], {"replaced": 1, "reversal": 1, "patient": 1}),
    # ...and one that takes such an answer back does
    ([("20260305", lambda i: made.visit(i, "99213", "160.00", "57.60", **DAY)), (made.APRIL, lambda i: made.reversal(i, "99213", "160.00", "57.60", **DAY)),
      (made.APRIL, made.on_patient), (made.LATE, made.taken_off_patient)], {"replaced": 2, "reversal": 2})], ids=["second insurer", "payment", "answer"])
def test_an_answer_left_to_the_patient_stands_until_the_insurer_itself_takes_it_back(built, answers, uses):
    def practice(w) -> None:
        beside(w, *((day, said(200)) for day, said in answers))
    c = read_by_the_check(path := built(practice))
    of = {key for (key,) in sqlite3.connect(path).execute("SELECT line_key FROM lines WHERE patient_control_number = ?", (made.pcn(200),))}
    assert Counter(l.use for l in c.lines if l.key in of) == uses


@pytest.mark.parametrize("code, said, units", [
    ("J3301", 40, 40), ("J3301 JZ", 40, 40), ("Q4186 JC", 16, 16), ("17003", 3, 3), ("99213", 999, 1), ("99213 25", 999, 1), ("11102", 2.5, 1)])
def test_a_drugs_units_are_doses_with_its_modifier_in_the_same_field_too(code, said, units):
    l = check.Line()
    l.code, l.units = code, said
    assert check.Check.units_of(l) == units


def one_persons_payments_made_a_lists_price(w) -> None:
    """20 visits of one person to a known physician at $72.00; 20 of others that name nobody, all paid something else; and a second plan on
    that list whose 12 patients owed all of theirs. Together the 40 agree on nothing, so the list's $72.00 is the physician's 20 alone."""
    made.staff(w)
    w.remit(made.often(100, 20) + [made.nobody(200 + k, f"{40 + k}.00") for k in range(20)] + [made.on_patient(300 + k, cls="MAPLE PPO") for k in range(12)],
            made.PAID, *made.ANTHEM)
    made.run(w)


def test_a_lists_price_that_one_person_made_is_marked_wherever_it_shows(built, store, capsys):
    path = built(one_persons_payments_made_a_lists_price)
    for few, named in ((1, 0), (0, 1)):
        _code, out = run(capsys, store(here(path, on_cell(MAPLES, f"few_patients = {few}")), of=path))
        assert found(out, WRONG).get(FEW, 0) == named, out


def test_a_line_that_names_nobody_takes_the_clinician_of_the_practices_claim(stores):
    """No remittance of these plans names a clinician: it gives none, or the practice's own number with the clinician's name, and
    that number is nobody's. The practice's own claims do: the latest one that is not a void, the line's own clinician first."""
    c = read_by_the_check(stores["odd"])
    assert c.store.persons == {p.npi for p in world.PEOPLE.values()} | {FELLOW}
    who = Counter((l.per, l.who, l.clinician, l.by_claim) for l in c.lines if l.plan == HUMANA)
    assert who == {(7200, ONE, "physician", True): 24, (5000, ONE, "physician", True): 1,       # (all their visits, whatever was paid)
                   (6120, PA, "pa_np", True): 30, (7200, FELLOW, None, False): 1,               # a person the remittance names stays
                   (6600, None, None, False): 3}                                                # their claims name nobody of a known type
    assert c.steps(HUMANA, VISITS_OF, "physician", "2026")[:3] == ("plan", 7200, 29)
    assert c.steps(HUMANA, VISITS_OF, "pa_np", "2026") == ("plan", 6120, 30, 1.0)


def test_a_price_list_with_such_lines_behind_it_is_read_again(stores):
    """48 visits at $72.00 whose claims name a physician and 48 at $61.20 whose claims name a PA, on one price list. Read by the
    remittances, which name nobody, it is $72.00 on 96 lines, half of them. With the claims' clinicians it is $72.00 on 48, all of
    them, and $61.20 for a PA; and the plan with 12 of each, too few for a price of its own, has both from its list."""
    assert check.list_price({None: Counter({7200: 48, 6120: 48})}, "99213") == (check.Read(7200, 96, 0.5, 6120, 96, None), None, False)
    c = read_by_the_check(stores["odd"])
    assert check.list_price(c.of_list[LISTS["Aetna"], VISITS_OF, "2026"], "99213") == (check.Read(7200, 48, 1.0, 7200, 96, None), 6120, False)
    assert [c.steps(BIRCH, VISITS_OF, who, "2026") for who in ("physician", "pa_np")] == [("list", 7200, 48, 1.0), ("list", 6120, 48, 1.0)]


@pytest.mark.parametrize("beside, day, under", [("11102", "2027-01-04", True), ("17000", "2027-01-04", False), ("11102", "2026-12-31", False)])
def test_medicares_rule_of_2027_needs_a_procedure_whose_fee_covers_no_later_day(beside, day, under):
    """A visit with modifier 25 and a biopsy on one claim: then it is on every line of the claim. Not with a 10-day procedure, nor before 2027."""
    s = check.Store.__new__(check.Store)
    s.lines = {}
    for code in ("99213", beside, "17110"):
        l = s.lines[code] = check.Line()
        l.claim, l.code, l.day, l.allowed, l.rank, l.same_day = "one", code, day, 5000, 0, code == "99213"
    s._rank()
    assert [l.same_day for l in s.lines.values()] == [under] * 3


@pytest.mark.parametrize("allowed, charge, price, fee, gain, held", [
    (98000, 95000, 9800, 10000, 0, True), (100000, 95000, 10000, 10000, 0, False), (110000, 95000, 11000, 10000, -10000, False),
    (80000, 90000, 8000, 10000, 10000, True), (80000, 0, 8000, 10000, 20000, False)])
def test_a_gain_is_held_to_the_practices_own_charge_but_never_under_the_price(allowed, charge, price, fee, gain, held):
    assert check.Check.gain(allowed, 10, charge, price, fee) == (gain, held)


def test_few_payments_count_when_most_are_at_one_amount():
    assert [check.compared("few", share) for share in (0.6, 0.5999, None)] == [True, False, False]
    assert check.compared("plan", None) and check.compared("list", None) and not check.compared("differ", 0.9) and not check.compared("none", None)


def test_the_first_box_names_an_insurer_and_one_plan_only_where_its_plans_have_no_percent_together(stores, capsys):
    _code, out = run(capsys, stores["good"])
    assert (f"The first box should name insurer {world.insurer_id('maple')}, its 3 commercial plans together: 81.2% of Medicare's fee, "
            "a gain of $4,212.28.") in out
    c = check.Check.__new__(check.Check)
    row = {"negotiable": "yes", "kind": "commercial"}
    c.map = SimpleNamespace(plans={i * 12: row | {"insurer_id": of * 12} for i, of in (("1", "a"), ("2", "a"), ("3", "b"), ("4", "b"))}
                            | {"5" * 12: row | {"insurer_id": "c" * 12, "negotiable": "no"}})
    has = lambda services, compared, gain: dict(services=services, compared=compared, today=compared, gain=gain, enough=2 * compared >= services)   # noqa: E731
    c.gains = {"1" * 12: has(100, 100, 30), "2" * 12: has(100, 90, 30), "3" * 12: has(100, 80, 50), "4" * 12: has(1000, 10, 900), "5" * 12: has(100, 100, 999)}
    p = check.Point("")
    c._first_box(p)
    assert p.words == [f"The first box should name insurer {'a' * 12}, its 2 commercial plans together: 76.0% of Medicare's fee, a gain of $0.60."]
    c.gains["3" * 12] = has(100, 80, 70)        # its insurer's plans have no percent together, so it is named alone
    c._first_box(p)
    assert p.words[1].startswith(f"The first box should name plan {'3' * 12} (its insurer's plans have no percent together): 53.3%")


OWN, LISTED = {"physician": Counter({7200: 20})}, {"price_cents": 7200, "pa_np_cents": 6120, "lines": 40, "share": 0.9}
STEPS = [      # (what is on file, the plan's amounts by clinician, its price list's record, whose price, the step, cents, lines) by 3.3
    ("20 at the full price are its own", OWN, None, "physician", "plan", 7200, 20),
    ("19 and no list are few", {"physician": Counter({7200: 19})}, None, "physician", "few", 7200, 19),
    ("4 say nothing", {"physician": Counter({7200: 4})}, None, "physician", "none", None, 4),
    ("half of 19 at the list's price: the list's", {"physician": Counter({7200: 10, 6500: 9})}, LISTED, "physician", "list", 7200, 40),
    ("within 1 percent of it is at it", {"physician": Counter({7200: 6, 7128: 3, 7100: 9})}, LISTED, "physician", "list", 7200, 40),
    ("under half of them at it: few", {"physician": Counter({7000: 10, 7200: 9})}, LISTED, "physician", "few", 7000, 19),
    ("4 off the list's price: none", {"physician": Counter({7000: 4})}, LISTED, "physician", "none", None, 4),
    ("no line of its own: the list's", {}, LISTED, "physician", "list", 7200, 40),
    ("a list of 19 lines says nothing", {}, LISTED | {"lines": 19}, "physician", "none", None, 0),
    ("nor one that agrees on 59 percent", {}, LISTED | {"share": 0.59}, "physician", "none", None, 0),
    ("20 that agree on 55 percent differ", {"physician": Counter({7200: 11, 6000: 9})}, LISTED, "physician", "differ", None, 20),
    ("half payments are left out first", {"physician": Counter({7200: 20, 3600: 15})}, None, "physician", "plan", 7200, 20),
    ("a PA's lines are the PA's", OWN | {"pa_np": Counter({6120: 20})}, None, "pa_np", "plan", 6120, 20),
    ("a PA with none has the list's for a PA", OWN, LISTED, "pa_np", "list", 6120, 40),
    ("and none where it shows none", OWN, LISTED | {"pa_np_cents": None}, "pa_np", "none", None, 0),
    ("lines that name nobody count with the physicians'", {"physician": Counter({7200: 12}), None: Counter({7200: 8})}, None, "physician", "plan", 7200, 20),
    ("but the physicians' alone are read where all do not agree", {"physician": Counter({7200: 20}), None: Counter({6000: 15})}, None, "physician", "plan", 7200, 20),
]


@pytest.mark.parametrize("own, listed, whose, step, cents, lines", [case[1:] for case in STEPS], ids=[case[0] for case in STEPS])
def test_a_price_follows_the_steps_of_the_design(own, listed, whose, step, cents, lines):
    c = check.Check.__new__(check.Check)
    code = "17000", "", "office"                # (a second one of these is paid half)
    c.of_plan, c.of_list, c.years_of, c.told, c.doubted = {("p", code, "2026"): own}, {}, {("p", code): {"2026"}}, {}, set()
    c.map = SimpleNamespace(prices={("l", code, "2026"): listed} if listed else {}, list_of=lambda plan: "l")
    assert c.steps("p", code, whose, "2026")[:3] == (step, cents, lines)


def test_what_a_sample_shows():
    """The design's own figures: 59 prices with none wrong, or 93 with one, show at least 95 percent; one price fewer does not."""
    assert check.at_least(59, 0) >= 0.95 > check.at_least(58, 0) and check.at_least(93, 1) >= 0.95 > check.at_least(92, 1)
    assert check.at_least(5, 5) == 0


def test_the_sample_can_be_drawn_again_and_a_third_of_it_is_small_plans(stores, capsys):
    of = lambda *how: run(capsys, stores["good"], *how)[1]          # noqa: E731
    sample = lambda out: re.findall(r"plan [0-9a-f]{12}, \w{5}.* On file", out)         # noqa: E731
    first = of("--prices", 12, "--seed", 3)
    assert "   12 random prices of 37 (seed 3), 4 of them of small plans: 12 right, 0 wrong." in first and len(sample(first)) == 10
    assert sample(of("--prices", 12, "--seed", 3)) == sample(first) != sample(of("--prices", 12, "--seed", 4))


def test_a_code_the_owner_never_pursues_is_in_no_gain(stores, tmp_path):
    path = shutil.copy(stores["good"], tmp_path)
    conn = sqlite3.connect(path)
    actions.ensure_hide_rules(conn)
    conn.executemany("INSERT INTO hide_rules (payer_group, signal, code, removed_at) VALUES (?, ?, ?, ?)", [
        ("*", "*", "99214, G2211", None), ("*", "*", "17000", "2026-11-01"),        # (one taken back)
        ("Aetna", "*", "99213", None), ("*", "UNDERPAID_VS_OWN_RATE", "99213", None)])      # one payer's, or one kind of item's, is no such rule
    conn.commit()
    theirs = actions.owner_codes(conn)
    conn.close()
    before, after = read_by_the_check(stores["good"]).gains[MAPLE], (c := read_by_the_check(path)).gains[MAPLE]
    assert c._never() == theirs == {"99214", "G2211"}
    assert after["services"] == before["services"] and after["compared"] < before["compared"]


# ================================================================================================ its reading beside detection's
def analysed_again(path, tmp_path) -> tuple:
    """Detection run once more on a copy, to look inside: (the detector, the store it reads)."""
    copy = tmp_path / "inside.sqlite"
    shutil.copy(path, copy)
    st = Store(str(copy))
    det = detect.Detector(st, "inside", today=world.TODAY)
    det.run()
    return det, st


@pytest.mark.parametrize("of", ["good", "odd"])
def test_each_line_and_each_price_list_is_read_as_detection_reads_it(stores, tmp_path, of):
    """The script has words of its own for what detection decides of a line. Here the two are held together, field by field: a rule
    that changes in detection fails here, and then the script has to follow, or say why not."""
    det, st = analysed_again(stores[of], tmp_path)
    mine = check.Store(st.conn)
    per_of, part_of = det._rate_lines()
    tier = {"physician": "physician", "nonphysician": "pa_np"}
    assert set(mine.lines) == {d["line_key"] for d in det.lines}
    lists: dict = {}
    for i, d in enumerate(det.lines):
        l = mine.lines[d["line_key"]]
        l.per = None if l.same_day else l.per           # (Medicare's rule of 2027: whose claims it is on, the check asks the map)
        assert (l.code, l.allowed, l.year, l.month, l.rank, float(l.units), l.per, l.tier, l.facility, l.location, l.state) == (
            d["procedure_code"] or "", d["allowed_cents"] or 0, d["year"], d["month"], d.get("surg_rank") or 0, float(det.paid_units_of(d)), per_of[i] or None,
            tier.get(d.get("provider_tier")), d["pos_class"] == "facility", det.claim_location.get(d["patient_control_number"]),
            det._office_state(d) if l.state else None), l.key
        if l.per:
            part = ("", "26", "TC")[part_of[i]]
            assert l.part == part
            key = det._rate_group(d), d["year"], d["procedure_code"], d["pos_class"], part
            lists.setdefault(key, {}).setdefault(l.tier if check.own_service(l.code) else "any", Counter())[l.per] += 1
    for key, amounts in lists.items():
        got, theirs = check.list_price(amounts, key[2]), det.yard.get(key)
        assert (got is None) == (theirs is None)
        if got:
            price, pa, full = got
            assert (price.cents, price.n, price.middle, price.n_all, pa, full) == (
                theirs["mode"], theirs["n"], theirs["mid"], theirs["n_all"], theirs.get("np"), bool(theirs.get("np_full"))), key
            assert price.share == pytest.approx(theirs["share"])
    st.close()


def test_the_coding_facts_written_twice_are_the_programs():
    """Rules the check and the program both must know. It writes them once more, so that it depends on no module that prices a line."""
    every = {f"{n:05d}" for n in range(100000)} | {f"{a}{n:04d}" for a in "ABCDEGHJKLMPQRSTV" for n in range(10000)} | {f"{n:04d}T" for n in range(1000)}
    for mine, theirs in ((check.FACILITY, codes.FACILITY_POS), (check.VISITS, codes.EM_CODES), (check.REPRICED, detect.PRICING_MODIFIERS - {"26", "TC"}),
                         (set(check.PRICING_ONLY), detect.IGNORE_CARCS), (check.HALVED, {c for c in every if detect.is_surgical(c)}),
                         (check.ZERO_DAY, {c for c, days in codes.GLOBAL_DAYS.items() if days == 0}), (check.UNLISTED, {c for c in every if codes.is_unlisted(c)}),
                         ({c for c in every if check.own_service(c)}, {c for c in every if detect.professional_service(c)}),
                         ({c for c in every if check._DOSE.fullmatch(c)}, {c for c in every if codes.DRUG_RE.match(c) or codes.SKIN_SUBSTITUTE_RE.match(c)}),
                         ({c for c in every if check.group_of(c) == "radiation"}, {c for c in every if codes.is_radiation_code(c)}),
                         ({c for c in every if check.group_of(c) == "skin"}, {c for c in every if codes.skin_substitute_kind(c)}),
                         (check.RATE_ITEMS, detect.RATE_SIGNALS), (check.SECOND, detect.SECOND_ROLE), (check.MANY_COMPANIES, insurer_key.MANY_PAYER_GROUPS),
                         ((check.PA_RULE_LINES, check.PA_RULE_SHARE, check.MOST_UNITS), (detect.TIER_MIN_LINES, detect.TIER_MIN_SHARE, detect.MAX_UNITS)),
                         ((check.PRICE_SHARE, check.HALF_OF, check.PA_OF, check.OWN_PRICES_MIN), (detect.FULL_SHARE, detect.HALF_BAND, detect.NP_BAND, detect.PLAN_UNIT_MIN))):
        assert mine == theirs
    for claim in ("FCB0000713C017", "CB0000713C017", "FAB12ABCDE1C01", "FAB12ABCDE1", "AB12ABCDEC", "x", ""):
        assert bool(check._CENTER.fullmatch(claim)) == ema_reports.is_facility_claim(claim)
        assert (m.group(1) if (m := check._BILL.fullmatch(claim)) else claim) == detect.bill_of(claim)


# ================================================================================================================= two stores
RENUMBERED = ("UPDATE imap_cells SET cell_id = cell_id + 500", "UPDATE imap_offices SET office_id = office_id + 7",
              "UPDATE imap_lines SET cell_id = cell_id + 500, office_id = office_id + 7")


def test_two_analyses_of_one_store_are_the_same(stores, tmp_path, capsys):
    """Points 6 and 7: the remittances analysed twice, each run with an id and times of its own, and the rows numbered anew."""
    other = tmp_path / "other.sqlite"
    analysed(other, run="run-7")
    lay_the_map(other)
    conn = sqlite3.connect(other)
    for sql in RENUMBERED:
        conn.execute(sql)
    conn.commit()
    conn.close()
    code, out = run(capsys, stores["good"], "--against", other)
    assert code == 0 and found(out, WRONG) == {}, out
    assert "findings, row for row: 6 compared, 6 agree" in out and re.search(r"imap_lines, row for row: (\d+) compared, \1 agree", out)


@pytest.mark.parametrize("fault, statement", [
    ("rows of findings that differ in shortfall_cents", "UPDATE findings SET shortfall_cents = shortfall_cents + 1 WHERE signal = 'CONTRACT_RATE_GAP'"),
    ("rows of payer_rates that differ in n", "UPDATE payer_rates SET n = n + 1 WHERE code = '99214'"),
    ("rows of exposure that only the first store has", "DELETE FROM exposure WHERE month = '2026-05'"),
    ("rows of imap_cells that differ in price_lines", on_cell(MAPLE, "price_lines = price_lines + 1")),
    ("rows of imap_lines that differ in npi", on_line(f"npi = '{TWO}'", MAPLE, which=f"npi = '{ONE}'")),
    ("rows of imap_items that only the first store has", f"DELETE FROM imap_items WHERE plan_id = '{MAPLE}'"),
    ("rows of imap_plans that only the second store has", "INSERT INTO imap_plans (plan_id, insurer_id, name) VALUES ('aaaaaaaaaaaa', 'bbbbbbbbbbbb', 'One more')"),
    ("the builds' own records differ in plans", on_info("plans", 3)),
    ("the two maps were keyed apart, so they are not two builds of one store: their ids cannot be compared",
     "UPDATE meta SET value = 'ffffffffffffffffffffffffffffffff' WHERE key = 'imap:key'"),
    ("the two stores do not hold the same remittances, so nothing else here can be the same", f"DELETE FROM lines WHERE line_key = {line(MAPLE)}")])
def test_two_stores_that_differ_are_noticed(stores, store, capsys, fault, statement):
    code, out = run(capsys, stores["good"], "--against", store(statement))
    assert code == 1 and fault in found(out, WRONG), found(out, WRONG)


def test_a_store_analysed_without_the_maps_step_is_compared_too(stores, store, capsys):
    code, out = run(capsys, stores["good"], "--against", store("DELETE FROM meta WHERE key = 'imap:info'"))
    assert code == 0 and "Only one of the two stores has a map" in out


# ================================================================================================= what it may read, print and leave
def test_a_store_with_no_map_is_no_pass(store, capsys):
    code, out = run(capsys, store("DELETE FROM meta WHERE key = 'imap:info'"))
    assert code == 1 and "This store has no insurer map" in out


def test_a_check_that_stops_says_so_and_prints_nothing_of_the_store(store, capsys):
    path = store("UPDATE imap_plans SET patients = 'PATIENT P00306'", on_info("months", "GX-770077"))
    code = check.main([str(path)])
    said = capsys.readouterr()
    assert code == 1 and said.err == "" and "Nothing is shown by it" in said.out
    assert "P00306" not in said.out and "770077" not in said.out


def test_the_store_is_only_read(stores, capsys):
    path = stores["good"]
    before, beside = path.read_bytes(), sorted(os.listdir(path.parent))
    run(capsys, path)
    assert path.read_bytes() == before and sorted(os.listdir(path.parent)) == beside
    with pytest.raises(sqlite3.OperationalError):
        check.open_store(str(path)).execute("DELETE FROM lines")


def test_it_takes_nothing_from_the_modules_that_make_the_map(stores):
    """Of the program only Medicare's fees and who is a person, and nothing else that is not Python's own. Run by itself, as a person does."""
    taken = set()
    for node in ast.walk(ast.parse(SCRIPT.read_text())):
        if isinstance(node, ast.Import):
            taken |= {a.name.partition(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            taken |= {f"remitwatch.{a.name}" for a in node.names} if node.module == "remitwatch" else {node.module.partition(".")[0]}
    assert {name for name in taken if name not in sys.stdlib_module_names} == {"remitwatch.activity", "remitwatch.mpfs"}
    loaded = f"""import runpy, sys
sys.argv = [{str(SCRIPT)!r}, {str(stores['good'])!r}]
try:
    runpy.run_path(sys.argv[0], run_name="__main__")
finally:
    print("LOADED", *sorted(m for m in sys.modules if m.startswith("remitwatch.")))"""
    done = subprocess.run([sys.executable, "-c", loaded], cwd=stores["good"].parent, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0 and done.stderr == "", done.stderr
    assert done.stdout.splitlines()[-1] == "LOADED remitwatch.activity remitwatch.codes remitwatch.mpfs remitwatch.pfs"
