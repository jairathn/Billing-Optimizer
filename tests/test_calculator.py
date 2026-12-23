"""
Tests for the collections calculator: the payload remitwatch.calculator builds from the clinician tables, the page's
arithmetic (remitwatch/static/calc_model.js, run with node), the Medicare fee schedule table, and the owner gate on the
API. Every clinician, payer amount and volume here is made up.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from remitwatch import activity, calculator  # noqa: E402
from remitwatch.detect import ensure_schema  # noqa: E402
from remitwatch.mpfs import CONVERSION_FACTOR, MPFS, medicare_amount  # noqa: E402

DOC, PA, IDLE, GEN, RAD = "1000000001", "1000000002", "1000000003", "1000000004", "1000000005"
PW, OWNER = "correct-horse-battery-7", "owner-staple-orbit-42"
NODE = shutil.which("node")
MONTHS = ["2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06"]

# units a month for the physician, and the allowed per unit they came in at
DOC_MONTH = {"17311": (20, 30000), "17313": (10, 27000), "17312": (12, 37000), "17314": (3, 34000), "14040": (8, 70000), "15260": (2, 90000),
             "13132": (5, 20000), "11642": (4, 12000), "12032": (3, 13000), "99213": (60, 8500), "99214": (30, 12000), "99203": (10, 10500),
             "G2211": (6, 1600), "11102": (25, 8000), "11103": (15, 4200), "17000": (20, 5000), "17003": (60, 580), "17004": (2, 14000),
             "17110": (5, 9000), "77600": (8, 40000), "88305": (10, 6500)}
PA_MONTH = {"99213": (150, 7500), "99214": (80, 10500), "11102": (40, 7000), "11103": (12, 3800), "17000": (40, 4500), "17003": (90, 500),
            "17110": (20, 8000), "11402": (3, 9000), "12032": (2, 11000)}


def _db(tmp_path) -> str:
    path = str(tmp_path / "calc.sqlite")
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
    ensure_schema(c)
    activity.ensure_schema(c)
    c.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (activity.INFO_KEY, json.dumps({"version": activity.ACTIVITY_VERSION, "built_at": "2026-07-01T00:00:00+00:00"})))
    c.executemany("INSERT INTO provider_roster (provider_id, name, kind, tier, role) VALUES (?,?,?,?,?)",
                  [(DOC, "BRAVO BOB", "person", "physician", "Doctor"), (PA, "ALPHA ANN", "person", "nonphysician", "Physician Assistant"),
                   (IDLE, "CHARLIE CAL", "person", "physician", "Doctor"), (GEN, "DELTA DEE", "person", "physician", "Doctor"),
                   (RAD, "ECHO ED", "person", "physician", "Doctor")])
    # clinic days: the physician 16 days a month in KY, the PA 18 days (4 of them in IN); the third clinician two days
    days = []
    for m in MONTHS:
        for dd in range(1, 17):
            days.append((DOC, f"{m}-{dd:02d}", 20, "KY"))
        for dd in range(1, 19):
            days.append((PA, f"{m}-{dd:02d}", 22, "IN" if dd <= 4 else "KY"))
    days += [(IDLE, "2026-03-02", 6, "KY"), (IDLE, "2026-03-03", 6, "KY")]
    # a general dermatologist (no Mohs) and a physician whose work is nearly all radiation, both with plenty of days
    for m in MONTHS:
        for dd in range(1, 13):
            days.append((GEN, f"{m}-{dd:02d}", 25, "KY"))
            days.append((RAD, f"{m}-{dd:02d}", 8, "KY"))
    c.executemany("INSERT INTO provider_days (provider_id, service_date, patients, biopsy_lesions, path_generated_cents, place) VALUES (?,?,?,?,?,?)",
                  [(p, d, n, 2.0 if p == DOC else 1.0, 6000 if p == DOC else 0, pl) for p, d, n, pl in days])
    rows = []
    for who, plan in ((DOC, DOC_MONTH), (PA, PA_MONTH), (GEN, {"99213": (200, 8500), "11102": (30, 8000)}),
                      (RAD, {"77600": (100, 40000), "99213": (5, 8500)})):
        for m in MONTHS:
            for code, (u, per) in plan.items():
                rows.append((who, m, code, activity.service_family(code), u, u, 0, u * per * 2, u * per, int(u * per * 0.85)))
    # provider_services.payers left empty: the payer mix comes from the exposure table, as in a copy built before the
    # build kept it (the tests of the build's own payer split fill it in)
    c.executemany("INSERT INTO provider_services (provider_id, month, code, family, items, units, denied, charge_cents, allowed_cents, paid_cents) "
                  "VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
    c.executemany("INSERT INTO provider_payers (provider_id, month, payer_kind, encounters, charge_cents, allowed_cents, paid_cents) VALUES (?,?,?,?,?,?,?)",
                  [(who, m, k, 50, 0, al, pd) for who in (DOC, PA) for m in MONTHS
                   for k, al, pd in (("medicare", 1_000_000, 940_000), ("commercial", 1_000_000, 650_000))])
    # who pays: Medicare KY 60%, Plan A (commercial) 40% of every service line
    exp = []
    for who in (DOC, PA):
        for m in MONTHS:
            for code in set(DOC_MONTH) | set(PA_MONTH):
                exp.append((m, "Medicare KY (CGS J15)", "medicare", who, "physician" if who == DOC else "nonphysician", code, "office", "", 60, 0, 0, 0, 0))
                exp.append((m, "Plan A", "commercial", who, "physician" if who == DOC else "nonphysician", code, "office", "", 40, 0, 0, 0, 0))
    c.executemany("INSERT INTO exposure VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", exp)
    # usual rates: Medicare KY has its own for a few codes; Plan A pays 90% of Medicare on visits it has rates for
    pr = []
    for code, cents in (("17311", 61592), ("99213", 8952), ("99214", 12780), ("11102", 8735)):
        pr.append(("Medicare KY (CGS J15)", "medicare", "2026", code, "physician", cents, cents, cents, cents, 50, 1.0, cents, 1.0, "office"))
    for code, cents in (("99213", 8057), ("99214", 11502), ("99203", 9953), ("17311", 52000), ("17000", 5520)):
        pr.append(("Plan A", "commercial", "2026", code, "physician", cents, cents, cents, cents, 30, 1.0, None, None, "office"))
    for code in [f"9{n}" for n in range(9000, 9100)]:           # filler so 2026 counts as a full year of rates
        pr.append(("Plan B", "commercial", "2026", code, "physician", 100, 100, 100, 100, 5, 1.0, None, None, "office"))
    c.executemany("INSERT INTO payer_rates VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", pr)
    c.commit()
    c.close()
    return path


@pytest.fixture
def db(tmp_path):
    return _db(tmp_path)


def _calc(db, who, **kw):
    c = sqlite3.connect(db)
    try:
        return calculator.calculator(c, who, "2026-01", "2026-06", **kw)
    finally:
        c.close()


def test_levers_describe_the_schedule(db):
    d = _calc(db, DOC)
    L, days = d["levers"], d["schedule"]["clinic_days"]
    assert days == 96 and d["schedule"]["days_per_week"] > 3
    assert L["mohs"]["cases"] == pytest.approx(30 * 6 / days)
    assert L["mohs"]["head_neck_share"] == pytest.approx(20 / 30)
    assert L["mohs"]["stages"] == pytest.approx(1 + 15 / 30)
    assert L["flap_graft"]["share"] == pytest.approx(10 / 30) and L["flap_graft"]["mix"] == {"14040": pytest.approx(0.8), "15260": pytest.approx(0.2)}
    # layered closures are shared between Mohs cases and excisions with the practice weights, the clinician's total kept
    wm, we = calculator.LAYERED_WEIGHT
    lay = (L["layered"]["mohs_share"] * 30 + L["layered"]["excision_share"] * 4) * 6
    assert lay == pytest.approx(8 * 6) and L["layered"]["mohs_share"] / L["layered"]["excision_share"] == pytest.approx(wm / we)
    assert L["biopsy"]["per_patient"] == pytest.approx(40 / 25)
    assert L["ak"]["per_patient"] == pytest.approx(1 + 60 / 20) and L["ak"]["share_15_plus"] == pytest.approx(2 / 22)
    assert L["other"]["groups"] == {"77600": "radiation", "88305": "path", "17110": "rest"} or L["other"]["groups"]["77600"] == "radiation"
    assert "17110" not in L["other"]["codes"]      # benign destruction is its own lever


def test_rates_use_the_payers_own_then_its_share_of_medicare(db):
    d = _calc(db, DOC)
    r = d["rates"]
    assert r["17311"]["Plan A"]["2026"] == 52000 and r["17311"]["Plan A"]["how"] == "own"
    # Medicare KY with no observed rate for a code: CMS's Kentucky amount
    assert r["14040"]["Medicare KY (CGS J15)"]["2026"] == MPFS["2026"]["KY"]["14040"][0]
    assert r["14040"]["Medicare KY (CGS J15)"]["how"] == "medicare_schedule"
    # Plan A pays visits at 90% of Medicare: a visit code it has no rate for is priced the same way
    pct = r["99203"]["Plan A"]["2026"] / MPFS["2026"]["KY"]["99203"][0]
    assert pct == pytest.approx(0.9, abs=0.01)
    v = r["99215"]["Plan A"] if "99215" in r else None
    assert v is None or v["how"] == "payer_pct_of_medicare"
    # a procedure Plan A has no rate for: its procedure share of Medicare (17311 and 17000 here)
    assert r["14040"]["Plan A"]["how"] == "payer_pct_of_medicare"


def test_medicare_reference_follows_the_states_and_the_tier(db):
    doc, pa = _calc(db, DOC), _calc(db, PA)
    assert doc["states"] == {"KY": 1.0}
    assert pa["states"]["IN"] == pytest.approx(4 / 18, abs=1e-3)
    ky, ind = MPFS["2026"]["KY"]["99213"][0], MPFS["2026"]["IN"]["99213"][0]
    want = round((pa["states"]["KY"] * ky + pa["states"]["IN"] * ind) * calculator.APP_MEDICARE_SHARE)
    assert abs(pa["medicare"]["99213"]["2026"] - want) <= 1
    assert doc["medicare"]["17311"]["2027"] == MPFS["2027"]["KY"]["17311"][0]


def test_role_averages_and_clinician_list(db):
    d = _calc(db, "mohs")
    # the Mohs surgeons' average: only the physician with Mohs on most days; not the one with two clinic days, not the
    # general dermatologist, not the physician whose work is nearly all radiation
    assert d["who"]["clinicians"] == 1 and d["who"]["members"] == ["BRAVO BOB"]
    assert d["schedule"]["days_per_week"] == _calc(db, DOC)["schedule"]["days_per_week"]
    g = _calc(db, "general")
    assert g["who"]["members"] == ["DELTA DEE"]
    assert d["roles"] == {"mohs": 1, "general": 1, "apps": 1}
    assert _calc(db, "physicians")["who"]["id"] == "mohs"          # the earlier name still works
    ids = {c["provider_id"] for c in d["clinicians"]}
    assert DOC in ids and PA in ids and IDLE not in ids
    assert _calc(db, "nobody") is None


def test_paid_shares(db):
    d = _calc(db, DOC)
    assert d["paid_share"]["medicare"] == pytest.approx(0.94) and d["paid_share"]["commercial"] == pytest.approx(0.65)
    assert set(d["paid_share_class"]) <= {"visit", "mohs", "procedure", "pathology"} and d["paid_share_all"] == pytest.approx(0.85, abs=0.01)


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_page_arithmetic():
    out = subprocess.run([NODE, os.path.join(ROOT, "tests", "calc_model_check.js")], capture_output=True, text=True, check=True, cwd=ROOT)
    res = json.loads(out.stdout)
    failed = {k: v[1] for k, v in res.items() if not v[0]}
    assert len(res) >= 20 and not failed, failed


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_engine_levers_give_back_history_in_the_page(db, tmp_path):
    """The engine's levers, turned into units by the page, give back every code billed; the model times k gives back
    what was allowed."""
    for who in (DOC, PA, "physicians"):
        path = tmp_path / f"{who}.json"
        path.write_text(json.dumps(_calc(db, who)))
        js = (
            "const M=require(process.argv[1]);const d=JSON.parse(require('fs').readFileSync(process.argv[2]));"
            "const x=M.defaults(d),u=M.units(d,x),days=d.schedule.clinic_days;const bad=[];"
            "for(const [c,cc] of Object.entries(d.codes)){const got=(u[c]||0)*days;if(Math.abs(got-cc.units)>1e-6*Math.max(1,cc.units))bad.push([c,cc.units,got]);}"
            "const cal=M.calibrate(d);let m=0,a=0;for(const i of Object.values(cal.info)){m+=i.modeled*i.k;a+=i.actual;}"
            "process.stdout.write(JSON.stringify({bad,ratio:m/a}));")
        out = subprocess.run([NODE, "-e", js, os.path.join(ROOT, "remitwatch", "static", "calc_model.js"), str(path)],
                             capture_output=True, text=True, check=True)
        res = json.loads(out.stdout)
        assert res["bad"] == [], (who, res["bad"])
        assert res["ratio"] == pytest.approx(1.0, abs=0.005), who


def test_medicare_table_matches_cms():
    # CMS's 2026 locality file, Kentucky (carrier 15102, locality 00), non-facility and facility: 17311 $615.92 / $278.01
    assert MPFS["2026"]["KY"]["17311"] == (61592, 27801)
    assert medicare_amount("2026", "IN", "17311") == 62438
    assert CONVERSION_FACTOR["2027"] == 32.6286
    # 2027 Kentucky, from RVU27A (17311: work 6.05, non-facility PE 12.69, MP 0.58) and the 2027 GPCIs (0.963, 0.900, 0.917):
    # [(6.05 x 0.963) + (12.69 x 0.900) + (0.58 x 0.917)] x 32.6286 = $580.10
    assert MPFS["2027"]["KY"]["17311"][0] == round(((6.05 * 0.963) + (12.69 * 0.900) + (0.58 * 0.917)) * 32.6286 * 100) == 58010
    assert "G2211" not in MPFS["2027"]["KY"]      # replaced by modifier B1 in 2027


def test_calculator_is_for_the_owner(db, monkeypatch):
    from fastapi.testclient import TestClient
    from remitwatch import api
    monkeypatch.setattr(api, "DB_PATH", db)
    monkeypatch.setattr(api, "PASSWORD", PW)
    monkeypatch.setattr(api, "USERNAME", "oda")
    monkeypatch.setattr(api, "OWNER_PASSWORD", OWNER)
    monkeypatch.delenv("REMITWATCH_MODE", raising=False)
    tc, auth = TestClient(api.app), ("oda", PW)
    assert tc.get("/api/activity/calculator?provider=" + DOC, auth=auth).status_code == 403
    r = tc.get("/api/activity/calculator?provider=" + DOC + "&from=2026-01&to=2026-06", auth=auth, headers={"X-Owner-Password": OWNER})
    assert r.status_code == 200 and r.json()["ready"] and r.json()["who"]["id"] == DOC
    assert tc.get("/api/activity/calculator?provider=" + DOC, auth=("oda", "wrong-password-x")).status_code == 401
    assert tc.get("/api/activity/calculator?provider=nobody", auth=auth, headers={"X-Owner-Password": OWNER}).status_code == 404
    assert tc.get("/api/activity/calculator?provider=../x", auth=auth, headers={"X-Owner-Password": OWNER}).status_code == 422


def test_assumptions_are_saved_for_the_owner(db, monkeypatch):
    from fastapi.testclient import TestClient
    from remitwatch import api
    monkeypatch.setattr(api, "DB_PATH", db)
    monkeypatch.setattr(api, "PASSWORD", PW)
    monkeypatch.setattr(api, "USERNAME", "oda")
    monkeypatch.setattr(api, "OWNER_PASSWORD", OWNER)
    monkeypatch.delenv("REMITWATCH_MODE", raising=False)
    tc, auth, owner = TestClient(api.app), ("oda", PW), {"X-Owner-Password": OWNER}
    xhr = {"X-Requested-With": "remitwatch", **owner}
    assert tc.get("/api/activity/assumptions", auth=auth).status_code == 403
    assert tc.get("/api/activity/assumptions", auth=auth, headers=owner).json() == {"assumptions": None}
    body = {"minutes": {"mohs_case": 20}, "costs": {"per_clinic_day": 3000}, "comp": {DOC: {"type": "pct", "pct": 0.35}}, "scenarios": []}
    assert tc.post("/api/activity/assumptions", auth=auth, headers=owner, json=body).status_code == 400          # no X-Requested-With
    assert tc.post("/api/activity/assumptions", auth=auth, headers={"X-Requested-With": "remitwatch"}, json=body).status_code == 403
    r = tc.post("/api/activity/assumptions", auth=auth, headers=xhr, json=body)
    assert r.status_code == 200 and r.json()["saved_at"]
    got = tc.get("/api/activity/assumptions", auth=auth, headers=owner).json()["assumptions"]
    assert got["minutes"] == {"mohs_case": 20} and got["comp"][DOC]["pct"] == 0.35
    assert tc.post("/api/activity/assumptions", auth=auth, headers=xhr, content=b"[1,2]").status_code == 400
    assert tc.post("/api/activity/assumptions", auth=auth, headers=xhr, content=b"x" * (api.MAX_ASSUMPTIONS_BYTES + 1)).status_code == 413


def test_asc_table_matches_cms():
    from remitwatch.ascfs import ASC, WAGE_INDEX, asc_amount
    # Addendum AA CY2027: 17311 office-based (P2) at $391.48 national; 14040 A2 at $1,056.08; extra stages packaged (N1)
    assert ASC["2027"]["17311"][:2] == ("P2", 39148) and ASC["2027"]["14040"][:2] == ("A2", 105608) and ASC["2027"]["17312"][0] == "N1"
    # wage-adjusted for Newburgh (CBSA 21780, 2027 index 0.9555): national x (0.5 x 0.9555 + 0.5)
    assert asc_amount("2027", "newburgh", "14040") == round(105608 * (0.5 * WAGE_INDEX["2027"]["newburgh"] + 0.5)) == 103258
    assert asc_amount("2027", "newburgh", "17312") is None
    # skin-substitute application is on CMS's ASC list (15271 G2, 15275 P3; the add-ons packaged)
    assert ASC["2027"]["15271"][:2] == ("G2", 39148) and ASC["2027"]["15275"][0] == "P3" and ASC["2027"]["15272"][0] == "N1"
    assert ASC["2026"]["15271"][0] == "G2" and asc_amount("2027", "newburgh", "15276") is None


def test_asc_payload_keeps_the_years_and_adds_the_cases(db):
    """d.asc keeps each year's rates as before and adds where the ASC is, Medicare's Indiana amounts, the ranked codes and
    add-ons, the ASCQR factor and the cases the activity build counted (invented counts here)."""
    c = sqlite3.connect(db)
    med = {"mohs": [["IN", "asc", "14040 17311", 3, 1.5], ["IN", "clinic", "13132 17311", 2, 0]], "excision": [["IN", "clinic", "11643 13132", 1]]}
    com = {"mohs": [["KY", "clinic", "14040 17313", 2, 0]], "excision": []}
    c.execute("UPDATE provider_payers SET asc_cases=? WHERE provider_id=? AND month='2026-03' AND payer_kind='medicare'", (json.dumps(med), DOC))
    c.execute("UPDATE provider_payers SET asc_cases=? WHERE provider_id=? AND month='2026-04' AND payer_kind='medicare'", (json.dumps(med), DOC))
    c.execute("UPDATE provider_payers SET asc_cases=? WHERE provider_id=? AND month='2026-03' AND payer_kind='commercial'", (json.dumps(com), DOC))
    c.commit()
    c.close()
    d = _calc(db, DOC)
    A = d["asc"]
    assert {"2026", "2027"} <= set(A) and A["2027"]["14040"][0] == "A2" and A["2027"]["17311"][0] == "P2"     # the year rows as before
    assert A["site"] == {"office": "newburgh", "state": "IN", "label": "Newburgh"} and A["ascqr"]["2027"] == pytest.approx(56.592 / 57.721, abs=1e-6)
    C = A["cases"]
    assert C["from"] == "provider_payers" and C["clinic_days"] == d["schedule"]["clinic_days"]
    assert C["mohs"] == [["13132 17311", "clinic", "medicare", "IN", 4, 0], ["14040 17311", "asc", "medicare", "IN", 6, 3.0],
                         ["14040 17313", "clinic", "commercial", "KY", 2, 0]]
    assert C["excision"] == [["11643 13132", "clinic", "medicare", "IN", 2, 1]]
    # a code only the cases bill (11643) is priced too: its ASC row, its Indiana amounts, ranked by the multiple-procedure rule
    assert "11643" not in d["codes"] and A["2026"]["11643"][0] == "P3" and A["medicare"]["11643"]["2027"] == list(MPFS["2027"]["IN"]["11643"])
    assert {"17311", "14040", "11643", "13132"} <= set(A["mppr"]) and "17312" in A["add_on"] and "17312" not in A["mppr"]
    # an APP's excisions are flagged: they cannot move as the APP's cases
    c = sqlite3.connect(db)
    c.execute("UPDATE provider_payers SET asc_cases=? WHERE provider_id=? AND month='2026-03' AND payer_kind='medicare'", (json.dumps(med), PA))
    c.commit()
    c.close()
    assert _calc(db, PA)["asc"]["cases"]["excision"] == [["11643 13132", "clinic", "medicare", "IN", 1, 0]]
    # the old payload keys are all still there
    assert {"medicare", "medicare_fac", "mppr", "add_on", "global_days", "strategy"} <= set(d)


# --------------------------------------------------------------------------- review fixes (invented data only)

def _clone(db, src, new, months=MONTHS, days=range(1, 17), dates=None):
    """A second clinician with the same services as `src`, holding clinic on the given days of the given months (or on
    the given dates)."""
    dates = dates or [f"{m}-{dd:02d}" for m in months for dd in days]
    months = sorted({d[:7] for d in dates})
    c = sqlite3.connect(db)
    c.execute("INSERT INTO provider_roster (provider_id, name, kind, tier, role) SELECT ?, 'FOXTROT FAY', kind, tier, role FROM provider_roster WHERE provider_id=?", (new, src))
    c.executemany("INSERT INTO provider_days (provider_id, service_date, patients, biopsy_lesions, path_generated_cents, place) VALUES (?,?,?,?,?,?)",
                  [(new, d, 20, 2.0, 0, "KY") for d in dates])
    c.execute("""INSERT INTO provider_services SELECT ?, month, code, family, items, units, denied, charge_cents, allowed_cents, paid_cents, payers
                 FROM provider_services WHERE provider_id=? AND month IN (%s)""" % ",".join("?" * len(months)), (new, src, *months))
    c.commit()
    c.close()


def _finding(c, fid, npi, cents, category="denial", signal="DENIAL", payment_date=None, payer_group=None):
    c.execute("""INSERT INTO findings (finding_id, signal, category, status, stale, shortfall_cents, rendering_provider_npi, appeal_deadline,
                 payment_date, payer_group) VALUES (?,?,?,?,?,?,?,?,?,?)""",
              (fid, signal, category, "open", 0, cents, npi, "2099-12-31", payment_date, payer_group))


def test_role_average_appeals_are_one_clinicians_share(db):
    """A role average plans one clinician's year: its open findings are the members' total divided by the members."""
    second = "1000000006"
    _clone(db, DOC, second)
    c = sqlite3.connect(db)
    _finding(c, "f1", DOC, 100000)
    _finding(c, "f2", DOC, 100000)
    _finding(c, "f3", second, 40000, category="underpayment", signal="UNDERPAID")
    c.commit()
    c.close()
    d = _calc(db, "mohs")
    assert d["who"]["clinicians"] == 2
    s = d["strategy"]
    assert s["open_findings_clinicians"] == 2
    assert s["open_findings_total"] == {"denial": {"n": 2, "cents": 200000}, "underpayment": {"n": 1, "cents": 40000}}
    assert s["open_findings"] == {"denial": {"n": 1.0, "cents": 100000}, "underpayment": {"n": 0.5, "cents": 20000}}
    one = _calc(db, DOC)["strategy"]
    assert one["open_findings"] == {"denial": {"n": 2, "cents": 200000}} == one["open_findings_total"]


def test_pace_counts_only_the_weeks_there_was_anything_to_see(db):
    """The fixture holds six months; the pace window is twelve. A clinician holding clinic 16 days a month has about 190
    days a year, not the 95 that dividing by a whole year would give; a hire who started in April likewise."""
    hire = "1000000007"
    _clone(db, PA, hire, months=["2026-04", "2026-05", "2026-06"])
    doc = _calc(db, DOC)["schedule"]
    assert 175 <= doc["clinic_days_per_year"] <= 200 and doc["pace_from"] == "2026-01-01" and doc["pace_to"] == "2026-06-30"
    new = _calc(db, hire)["schedule"]
    assert new["clinic_days"] == 48 and 175 <= new["clinic_days_per_year"] <= 200 and new["pace_weeks"] < 14
    # the APP average (the PA and the hire): neither shortens the other's year
    apps = _calc(db, "apps")
    assert apps["who"]["clinicians"] == 2 and 190 <= apps["schedule"]["clinic_days_per_year"] <= _calc(db, PA)["schedule"]["clinic_days_per_year"]


def test_pace_ends_with_a_clinician_who_left(db):
    """A clinician whose last clinic day is months before the window ends is measured over the weeks they worked: every
    weekday from 5 January to 27 March is five days a week, not 60 days a year."""
    from datetime import date, timedelta
    left = "1000000008"
    dates = [(date(2026, 1, 5) + timedelta(days=i)).isoformat() for i in range(82) if (date(2026, 1, 5) + timedelta(days=i)).weekday() < 5]
    _clone(db, PA, left, dates=dates)
    s = _calc(db, left)["schedule"]
    assert s["clinic_days"] == 60 and s["days_per_week"] == 5 and s["weeks_per_year"] == 52 and s["pace_weeks"] == 12


def test_vendor_fees_are_the_window_months(db):
    """Fees taken from payments dated in the window's months, which the lab annualises over those months."""
    c = sqlite3.connect(db)
    _finding(c, "v1", None, 3000, category="fees", signal="FEE_SKIM", payment_date="2026-02-03", payer_group="Plan A")
    _finding(c, "v2", None, 2000, category="fees", signal="FEE_SKIM", payment_date="2026-06-02", payer_group="Plan A")
    _finding(c, "v3", None, 9000, category="fees", signal="FEE_SKIM", payment_date="2026-08-04", payer_group="Plan A")    # after the window
    _finding(c, "v4", None, 7000, category="fees", signal="FEE_SKIM", payment_date="2025-12-01", payer_group="Plan B")    # before it
    c.commit()
    c.close()
    s = _calc(db, DOC)["strategy"]
    assert s["vendor_fees"] == {"Plan A": 5000}
    assert (s["vendor_fees_from"], s["vendor_fees_to"], s["vendor_fees_months"]) == ("2026-01", "2026-06", 6)


def _give_back(levers: dict) -> dict:
    js = ("const M=require(process.argv[1]);const L=JSON.parse(process.argv[2]);const d={levers:L,constants:{ak_lesions_15_plus:%d},schedule:{},codes:{},payers:{}};"
          "process.stdout.write(JSON.stringify(M.units(d,M.defaults(d))));") % calculator.AK_LESIONS_15_PLUS
    out = subprocess.run([NODE, "-e", js, os.path.join(ROOT, "remitwatch", "static", "calc_model.js"), json.dumps(levers)],
                         capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


@pytest.mark.skipif(NODE is None, reason="node is not installed")
@pytest.mark.parametrize("units", [
    {"17003": 30, "17004": 2, "99213": 100},                                   # 17003 with no 17000
    {"17000": 2, "17003": 40, "99213": 100},                                   # more than 13 17003 for each 17000
    {"11602": 2, "12032": 10, "99213": 100},                                   # layered repairs past two per excision, no Mohs
    {"17311": 10, "11602": 2, "12032": 10, "13132": 3, "13133": 2},            # ...with Mohs cases to carry the rest
    {"17311": 2, "11602": 2, "12032": 20},                                     # past two per case and per excision
    {"17311": 2, "14040": 6, "14301": 1, "14302": 1},                          # flaps past two per case
    {"17313": 5, "17312": 3, "17314": 2, "11103": 4, "G2211": 3, "15261": 1, "13133": 1, "11602": 1},   # add-ons with no first code
])
def test_levers_give_back_unusual_codings(units):
    svc = {c: {"family": activity.service_family(c), "units": float(u)} for c, u in units.items()}
    days = 10
    got = _give_back(calculator._levers(svc, days))
    assert {c: round(v * days, 6) for c, v in got.items() if v} == {c: float(u) for c, u in units.items()}


def test_payer_mix_per_code(db):
    """A code with enough lines of its own gets its own payer mix; codes billed with the Mohs case keep the family's."""
    c = sqlite3.connect(db)
    c.execute("UPDATE exposure SET lines = 90 WHERE code = '99214' AND payer_group = 'Medicare KY (CGS J15)' AND npi = ?", (DOC,))
    c.execute("UPDATE exposure SET lines = 10 WHERE code = '99214' AND payer_group = 'Plan A' AND npi = ?", (DOC,))
    c.commit()
    c.close()
    d = _calc(db, DOC)
    assert d["mix_code"]["99214"] == [["Medicare KY (CGS J15)", 0.9], ["Plan A", 0.1]]
    assert d["mix_code"]["99213"] == [["Medicare KY (CGS J15)", 0.6], ["Plan A", 0.4]]
    assert "17311" not in d["mix_code"] and "14040" not in d["mix_code"] and "13132" not in d["mix_code"]
    assert {g for g, _ in d["mix_code"]["99214"]} <= set(d["rates"]["99214"])
    assert d["payers"]["Plan A"]["negotiable"] == "yes" and d["payers"]["Medicare KY (CGS J15)"]["negotiable"] == "no"
    assert calculator._negotiable("Humana Medicaid", "medicaid") == "rarely" and calculator._negotiable("Medicaid KY", "medicaid") == "no"


def _remits(db, rows):
    """Remittance lines on primary claims: (patient-day number, date, code, modifiers, payer name, filing indicator)."""
    from remitwatch.store import DDL
    c = sqlite3.connect(db)
    c.executescript(DDL)
    for i, (n, day, code, mods, payer, cfi) in enumerate(rows):
        ck = f"CK{n:06d}{payer[:3]}"
        c.execute("INSERT OR IGNORE INTO claims (claim_key, patient_control_number, claim_status_code, payer_name, claim_filing_indicator, rendering_provider_npi) "
                  "VALUES (?,?,?,?,?,?)", (ck, f"TP{n:07d}A1", "1", payer, cfi, DOC))
        c.execute("INSERT INTO lines (line_key, claim_key, procedure_code, modifiers, service_date, patient_control_number, rendering_provider_npi) "
                  "VALUES (?,?,?,?,?,?,?)", (f"LK{i:07d}", ck, code, json.dumps(mods), day, f"TP{n:07d}A1", DOC))
    c.commit()
    c.close()


def test_visit_shares_on_medicare_days(db, monkeypatch):
    """Shares of Medicare Mohs patient-days with an E/M-57 or E/M-25, and of biopsy patient-days with an E/M-25."""
    rows, n = [], 0
    for i in range(25):                       # 25 Medicare Mohs patient-days: 10 with a visit billed -57, 2 with -25
        n += 1
        day = f"2026-0{1 + i % 6}-{1 + i // 6:02d}"
        rows.append((n, day, "17311", [], "MEDICARE", "MB"))
        if i < 10:
            rows.append((n, day, "99213", ["57"], "MEDICARE", "MB"))
        elif i < 12:
            rows.append((n, day, "99214", ["25"], "MEDICARE", "MB"))
    for i in range(30):                       # 30 Medicare biopsy patient-days, 27 with a visit billed -25
        n += 1
        day = f"2026-0{1 + i % 6}-{10 + i // 6:02d}"
        rows.append((n, day, "11102", [], "MEDICARE", "MB"))
        if i < 27:
            rows.append((n, day, "99213", ["25"], "MEDICARE", "MB"))
    for i in range(30):                       # commercial Mohs days, every one with a -57 visit: not Medicare, not counted
        n += 1
        rows += [(n, "2026-03-20", "17311", [], "PLAN A HEALTH", "CI"), (n, "2026-03-20", "99213", ["57"], "PLAN A HEALTH", "CI")]
    _remits(db, rows)
    # the fixture holds far fewer lines than services, like the dashboard's copy: the counts kept in provider_days are
    # read instead, and this fixture's days carry none
    s = _calc(db, DOC)["strategy"]
    assert s["visit_shares_from"] == "provider_days" and s["mohs_visit57_share"] is None and s["bx_visit_share"] is None
    monkeypatch.setattr(calculator, "LINES_COMPLETE", 0.0)
    s = _calc(db, DOC)["strategy"]
    assert s["mohs_visit57_share"] == 0.4 and s["mohs_visit25_share"] == 0.08 and s["bx_visit_share"] == 0.9
    assert s["visit_shares_days"] == {"mohs": 25, "biopsy": 30} and s["visit_shares_payer"] == "medicare" and s["visit_shares_from"] == "lines"
    assert _calc(db, "mohs")["strategy"]["mohs_visit57_share"] == 0.4          # the average of its one member
    assert _calc(db, PA)["strategy"]["bx_visit_share"] is None                  # no days of their own


def test_codes_split_by_kind_of_payer(db):
    """Each code's units and allowed, shared out by kind of payer from the clinician's primary-claim lines (units by
    lines, allowed by what each kind allowed), add up to the code's own totals; the page then gives a kind with enough
    units its own k and still gives back what was allowed."""
    c = sqlite3.connect(db)
    for m in MONTHS[1:] + ["2026-07", "2026-08"]:          # payment months: a month behind the months of service
        c.execute("UPDATE exposure SET allowed_cents = 150000 WHERE code = '99214' AND npi = ? AND payer_group = 'Medicare KY (CGS J15)' AND month = ?", (DOC, m))
        c.execute("UPDATE exposure SET allowed_cents = 50000 WHERE code = '99214' AND npi = ? AND payer_group = 'Plan A' AND month = ?", (DOC, m))
    c.commit()
    c.close()
    d = _calc(db, DOC)
    for code, cc in d["codes"].items():
        if cc["by_kind"]:
            assert sum(v["units"] for v in cc["by_kind"].values()) == pytest.approx(cc["units"], abs=1e-6), code
            assert sum(v["allowed_cents"] for v in cc["by_kind"].values()) == cc["allowed_cents"], code
    v = d["codes"]["99214"]
    assert v["by_kind"]["medicare"]["units"] == pytest.approx(0.6 * v["units"]) and v["by_kind"]["commercial"]["units"] == pytest.approx(0.4 * v["units"])
    assert v["by_kind"]["medicare"]["allowed_cents"] == round(0.75 * v["allowed_cents"])          # allowed by what each kind allowed
    v = d["codes"]["99213"]                                                                       # no allowed in exposure: by lines
    assert v["by_kind"]["commercial"]["allowed_cents"] == round(0.4 * v["allowed_cents"])
    assert _calc(db, GEN)["codes"]["99213"]["by_kind"] == {}                                      # no lines of their own
    if NODE is None:
        return
    js = ("const M=require(process.argv[1]);const d=JSON.parse(require('fs').readFileSync(0));const cal=M.calibrate(d),x=M.defaults(d),days=d.schedule.clinic_days;"
          "let m=0,a=0;for(const y of d.years){const al=M.allowedByCode(d,x,y,false);for(const [c,bp] of Object.entries(al)){const cc=d.codes[c]||{};"
          "const s=cc.units>0?((cc.units_by_year||{})[y]||0)/cc.units:0;for(const [g,v] of Object.entries(bp))m+=s*v*days*M.kAt(d,cal,c,g);}}"
          "for(const cc of Object.values(d.codes))a+=cc.allowed_cents;process.stdout.write(JSON.stringify({ratio:m/a,kind:cal.kind['99214']||null}));")
    out = json.loads(subprocess.run([NODE, "-e", js, os.path.join(ROOT, "remitwatch", "static", "calc_model.js")], input=json.dumps(d),
                                    capture_output=True, text=True, check=True).stdout)
    assert out["ratio"] == pytest.approx(1.0, abs=0.005)
    assert out["kind"] and out["kind"]["medicare"] > out["kind"]["commercial"]


def _reads(db, rows):
    """Primary claims with one line each: (claim, bill, patient last name, NPI, code, date, allowed, payment date)."""
    from remitwatch.store import DDL
    c = sqlite3.connect(db)
    c.executescript(DDL)
    c.execute("INSERT OR IGNORE INTO transactions (transaction_key, superseded) VALUES ('TX1', 0)")
    for i, (ck, bill, last, npi, code, day, allowed, paid_on) in enumerate(rows):
        c.execute("INSERT INTO claims (claim_key, transaction_key, patient_control_number, claim_status_code, patient_last, patient_first, rendering_provider_npi, "
                  "payer_name, claim_filing_indicator, payment_date) VALUES (?,?,?,?,?,?,?,?,?,?)",
                  (ck, "TX1", bill + "01", "1", last, "TEST", npi, "MEDICARE", "MB", paid_on))
        c.execute("INSERT INTO lines (line_key, claim_key, transaction_key, procedure_code, service_date, allowed_cents, payment_date, patient_control_number, "
                  "rendering_provider_npi) VALUES (?,?,?,?,?,?,?,?,?)", (f"RL{i:05d}", ck, "TX1", code, day, allowed, paid_on, bill + "01", npi))
    c.commit()
    c.close()


def test_pathology_read_under_the_takers_own_number(db, monkeypatch):
    """Of the reads of the physician's own biopsies, the part they billed under their own number (here 60%) is already
    in their 'path' line: pathology.own_read_cents is that share of the pathology their biopsies generated."""
    reader = "1999999999"
    _reads(db, [
        ("B1", "BXA000001", "ZZPATIENTA", DOC, "11102", "2026-03-02", 9000, "2026-03-20"),
        ("B2", "BXB000002", "ZZPATIENTB", DOC, "11102", "2026-03-02", 9000, "2026-03-20"),
        ("P1", "PTA000003", "ZZPATIENTA", DOC, "88305", "2026-03-02", 5000, "2026-03-15"),       # read under their own number...
        ("P1b", "PTA000003", "ZZPATIENTA", DOC, "88305", "2026-03-02", 6000, "2026-04-01"),      # ...reprocessed: the later decision
        ("P2", "PTB000004", "ZZPATIENTB", reader, "88305", "2026-03-02", 4000, "2026-03-15"),    # read by someone else
        ("P3", "PTC000005", "ZZPATIENTC", DOC, "88305", "2026-03-02", 7000, "2026-03-15"),       # not their biopsy patient
    ])
    d = _calc(db, DOC)                                    # few lines, like the dashboard's copy, and days that carry no count
    assert d["pathology"]["own_read_cents"] is None and d["pathology"]["own_read_share"] is None
    monkeypatch.setattr(calculator, "LINES_COMPLETE", 0.0)
    P = _calc(db, DOC)["pathology"]
    assert P["own_read_share"] == 0.6 and P["own_read_cents"] == round(0.6 * P["generated_cents"]) and P["own_read_from"] == "lines"
    assert _calc(db, PA)["pathology"]["own_read_share"] is None          # no biopsies of theirs among these claims


def test_the_counts_the_activity_build_keeps_are_read_where_the_lines_are_not(db):
    """The dashboard's copy: the shares and the own-read pathology come from provider_days. A copy made before the build
    kept those columns gives None, not an error."""
    c = sqlite3.connect(db)
    c.execute("""UPDATE provider_days SET mcare_mohs_patients = 5, mcare_mohs_e57 = 2, mcare_mohs_e25 = 1, mcare_bx_patients = 4, mcare_bx_e25 = 3,
                 path_generated_own_cents = 3000 WHERE provider_id = ?""", (DOC,))
    c.commit()
    c.close()
    d = _calc(db, DOC)
    s, P = d["strategy"], d["pathology"]
    assert s["visit_shares_from"] == "provider_days" and s["visit_shares_days"] == {"mohs": 5 * 96, "biopsy": 4 * 96}
    assert (s["mohs_visit57_share"], s["mohs_visit25_share"], s["bx_visit_share"]) == (0.4, 0.2, 0.75)
    assert P["own_read_from"] == "provider_days" and P["own_read_share"] == 0.5 and P["own_read_cents"] == P["generated_cents"] // 2
    assert _calc(db, "mohs")["strategy"]["mohs_visit57_share"] == 0.4
    c = sqlite3.connect(db)
    for col in ("mcare_mohs_patients", "mcare_mohs_e57", "mcare_mohs_e25", "mcare_bx_patients", "mcare_bx_e25", "path_generated_own_cents"):
        c.execute(f"ALTER TABLE provider_days DROP COLUMN {col}")
    c.commit()
    c.close()
    d = _calc(db, DOC)
    assert d["strategy"]["mohs_visit57_share"] is None and d["strategy"]["visit_shares_from"] is None and d["pathology"]["own_read_cents"] is None


# --------------------------------------------------------------------------- re-check fixes (invented data only)

def _pair(db, who=DOC, mohs=None, excision=None):
    """The closures the activity build paired with the clinician's cases (provider_payers.asc_cases), the same each month."""
    cases = json.dumps({"mohs": mohs or [], "excision": excision or []})
    c = sqlite3.connect(db)
    c.execute("UPDATE provider_payers SET asc_cases=? WHERE provider_id=? AND payer_kind='medicare'", (cases, who))
    c.commit()
    c.close()


def test_closures_follow_the_cases_they_were_billed_with(db):
    """Where the build pairs a clinician's closures with their own Mohs cases and excisions (the same patient-day, across
    the clinic's and the ASC's claims), flaps per case and layered repairs per case and per excision are those billed
    with them; closures billed on other days stay under 'everything else', priced as the day's own procedure."""
    d = _calc(db, DOC)                                        # nothing paired in this copy: the practice's rates share them
    assert d["levers"]["layered"]["from"] == d["levers"]["flap_graft"]["from"] == "shared"
    assert calculator.LAYERED_WEIGHT == (0.30, 0.79) and d["levers"]["layered"]["weights"] == [0.30, 0.79]
    assert d["levers"]["flap_graft"]["share"] == pytest.approx(10 / 30) and d["levers"]["other"]["unpaired"] == {}
    # each month: 30 Mohs cases, 8 14040s and 2 15260s, 5 13132s, 3 12032s and 4 excisions (11642). Paired: five 14040s
    # and three 13132s with Mohs cases, two 12032s with excisions; the rest were billed on other days
    _pair(db, mohs=[["KY", "clinic", "14040 17311", 5, 0], ["KY", "clinic", "13132 17313", 3, 0], ["KY", "clinic", "17311", 2, 0]],
          excision=[["KY", "clinic", "11642 12032", 2]])
    d = _calc(db, DOC)
    L, days = d["levers"], d["schedule"]["clinic_days"]
    assert L["layered"]["from"] == L["flap_graft"]["from"] == "same_day"
    assert L["flap_graft"]["share"] == pytest.approx(5 / 30) and L["flap_graft"]["mix"] == {"14040": pytest.approx(1.0)}
    assert L["layered"]["mohs_share"] == pytest.approx(3 / 30) and L["layered"]["excision_share"] == pytest.approx(2 / 4)
    assert L["layered"]["mix"] == {"13132": pytest.approx(0.6), "12032": pytest.approx(0.4)}
    want = {"14040": 3 * 6, "15260": 2 * 6, "13132": 2 * 6, "12032": 1 * 6}
    assert {c: round(v * days, 6) for c, v in L["other"]["unpaired"].items()} == want
    assert all(L["other"]["codes"][c] * days == pytest.approx(n) for c, n in want.items())
    # more paired than billed (two routes count units apart) never gives back more than was billed
    svc = {c: {"family": activity.service_family(c), "units": float(u)} for c, u in {"17311": 10, "14040": 3, "12032": 2, "11602": 4}.items()}
    paired = {"mohs": {"14040": 5.0, "12032": 3.0}, "excision": {"12032": 3.0}}
    lv = calculator._levers(svc, 10, paired)
    assert lv["flap_graft"]["share"] == pytest.approx(0.3) and lv["other"]["unpaired"] == {}
    assert lv["layered"]["mohs_share"] * 10 + lv["layered"]["excision_share"] * 4 == pytest.approx(2.0)
    # ...nor carries more than two closures a case: past that, 'everything else', and not as unpaired
    lv = calculator._levers({c: {"family": "repair", "units": u} for c, u in {"17311": 1.0, "14040": 3.0}.items()}, 10, {"mohs": {"14040": 3.0}, "excision": {}})
    assert lv["flap_graft"]["share"] == pytest.approx(2.0) and lv["other"]["codes"]["14040"] * 10 == pytest.approx(1.0) and lv["other"]["unpaired"] == {}
    if NODE is None:
        return
    # the page's levers give back every code billed, code for code
    got = _give_back(L)
    for code, cc in d["codes"].items():
        if cc["units"]:
            assert (got.get(code) or 0) * days == pytest.approx(cc["units"], abs=1e-6), code


def test_the_default_window_with_no_remittance_months(db, monkeypatch):
    """Tables built before any payment date is known (coverage has no months): the calculator reads the months the clinic
    days cover, and answers rather than failing on a window from year 0."""
    from fastapi.testclient import TestClient
    from remitwatch import api
    c = sqlite3.connect(db)
    assert activity.coverage(c)["last_month"] is None
    cov, a, b = calculator._run_window(c, None, None, 6)
    assert (a, b) == ("2026-01", "2026-06") and calculator._run_window(c, "2026-03", None, 6)[1:] == ("2026-03", "2026-06")
    c.close()
    # and the pace of the year never parses a date that is not one
    c = sqlite3.connect(db)
    s = calculator._schedule(c, [DOC], "0000-01-01", "2026-06-31", data_from=None)
    assert s["clinic_days"] == 96 and s["pace_from"] == "2026-01-01"
    c.close()
    monkeypatch.setattr(api, "DB_PATH", db)
    monkeypatch.setattr(api, "PASSWORD", PW)
    monkeypatch.setattr(api, "USERNAME", "oda")
    monkeypatch.setattr(api, "OWNER_PASSWORD", OWNER)
    monkeypatch.delenv("REMITWATCH_MODE", raising=False)
    tc = TestClient(api.app, raise_server_exceptions=False)
    for who in (DOC, "mohs"):
        r = tc.get("/api/activity/calculator", params={"provider": who}, auth=("oda", PW), headers={"X-Owner-Password": OWNER})
        assert r.status_code == 200 and (r.json()["from"], r.json()["to"]) == ("2026-01", "2026-06"), (who, r.text[:300])


def test_the_first_weeks_of_a_new_practice_have_a_window(db, monkeypatch):
    """Its first payments came after the 3rd of a month and no later month is on file: the first month counted is the next one, the last
    complete month the one before. The Calculator's views read that one month instead of failing on a window of no months."""
    c = sqlite3.connect(db)
    c.row_factory = sqlite3.Row
    monkeypatch.setattr(activity, "coverage", lambda conn: {"first_month": "2026-07", "last_month": "2026-06", "default_to": "2026-06"})
    assert calculator._run_window(c, None, None, 12)[1:] == ("2026-06", "2026-06")
    assert calculator.asc_rule(c)["months"] == 1
    c.close()


def test_a_copy_without_the_builds_payer_split_reads_the_exposure_table(db):
    """This fixture's provider_services carries no payers: the mix and by_kind come from the exposure table, and the visit
    codes' split by the day they were billed is None (not measured), never an error."""
    d = _calc(db, DOC)
    assert d["mix_from"] == "exposure" and d["codes"]["99214"]["by_kind"] and d["codes"]["99214"]["by_kind_visit"] is None
    assert "by_kind_visit" not in d["codes"]["17311"]
