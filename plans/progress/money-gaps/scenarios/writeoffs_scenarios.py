"""
Kept for reading: the ways a line EMA wrote off by its posting rule and still appealable
(auto_written_off_appealable) lands on no list, AW2 to AW10 of plans/progress/money-gaps/readers/
map_auto_written_off_appealable.json, each tried on invented data at the branch head. The EMA side goes through the
real readers and the ledger (tests/test_ema_wiring.py's builders), the 835 side straight into the store, then the real
Detector, then the weekly self-audit itself (selfcheck.self_audit). Items, their work_state and state_rule come from
the code, never from add_item, except where a mechanism is about the audit's own reading (then said so).

Invented data only: claim ids ZZ00T....C..., EMA claim numbers 9000000n, checks 88000000n, made-up payers.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from remitwatch import selfcheck as sc
from tests import ema_fixtures as F
from tests.test_ema_wiring import _env, adj, charge, items, ledger, load, pay, remit, run, store  # noqa: F401

D = dt.date
P = F.PAYERS
CAT = "auto_written_off_appealable"


# ------------------------------------------------------------------------------------------------------------ helpers
def history(store, codes, n=5, start=500, payer="BLUE CROSS TEST", paid_on="2026-02-10", svc="2026-02-02"):
    """n paid one-unit 835 lines per code from one payer: its group's usual amount. codes: {code: (charge $, paid $)}."""
    for i in range(n):
        lines = [(svc, code, chg, paid, [("CO", "45", chg - paid)]) for code, (chg, paid) in codes.items()]
        remit(store, trace=F.check_no(start + i), paid_on=paid_on, payer=payer,
              claims=[{"pcn": F.claim_id(start + i), "lines": lines}])


def later_charge(posted=D(2026, 5, 1), svc=D(2026, 3, 20)):
    """A later charge on another EMA claim carries Production's as_of past the answers."""
    return charge(F.link_no(99), cpt="99212", patient=3, svc=svc, posted=posted, status="Payment Pending")


def the_items(store):
    return [{k: f.get(k) for k in ("finding_id", "signal", "procedure_code", "service_date", "patient_control_number",
                                    "work_state", "status", "state_rule", "shortfall_cents", "appeal_deadline", "ema_link",
                                    "auto_note", "stale", "state_basis", "carc")} for f in items(store)]


def audit(store, today):
    """The weekly self-audit itself, then this kind's lines on each of its lists and how each gap is held (the summary's
    gaps_by_holding, and _held_as per line read the same way the audit reads it)."""
    s = sc.self_audit(store.conn, today=today, force=True, why=f"scratch-{today}")
    idx = sc._item_index(store.conn)
    out = {}
    for lst in ("gap", "listed", "held", "past_window"):
        rows = [x for x in sc.audit_lists(store.conn, lst, limit=10_000) if x["category"] == CAT]
        for x in rows:
            if lst == "gap":
                x["held_as"] = sc._held_as(sc._line_entries(idx, {"key": x["key"], "category": CAT}))[0]
        out[lst] = rows
    out["by_holding"] = s.get("gaps_by_holding")
    out["counted"] = (s.get("rows") or {}).get("denials", {})
    out["summary"] = s
    return out


def show(store, today, title=""):
    print(f"\n===== {title} (today {today})")
    for f in the_items(store):
        print("ITEM", {k: v for k, v in f.items() if k != "auto_note"}, "auto" if f["auto_note"] else "")
    a = audit(store, today)
    for lst in ("gap", "listed", "held", "past_window"):
        for x in a[lst]:
            print(lst.upper(), {k: x.get(k) for k in ("key", "finding_id", "reason", "payer_group", "cents", "sized",
                                                      "charge_cents", "deadline", "held_as")})
    print("BY_HOLDING", a["by_holding"])
    return a


def keys_of(rows):
    return sorted(x["key"].split("|", 1)[1] for x in rows)


def on(a, lst, tail):
    """This kind's lines on audit list `lst` whose key ends with |svc|cpt."""
    return [x for x in a[lst] if x["key"].endswith("|" + tail)]


def only(rows):
    assert len(rows) == 1, rows
    return rows[0]


def items_for(store, code, svc=None):
    return [f for f in the_items(store) if f["procedure_code"] == code and (svc is None or f["service_date"] == svc)]


def not_in_kind(a, tail):
    return not any(on(a, lst, tail) for lst in ("gap", "listed", "held", "past_window"))


def c5_left_out(store):
    from remitwatch import ema_checks as ec
    store.conn.row_factory = None
    r = store.conn.execute("SELECT value FROM meta WHERE key = ?", (ec.C5_LEFT_OUT_KEY,)).fetchone()
    return r[0] if r else ""


@pytest.fixture(params=["file", "compact"])
def kstore(request, tmp_path):
    """The server's file store and the serverless compact in-memory image (tests/test_runlog.py's compact_store), each
    salted as tests/test_ema_wiring.py salts its store."""
    from remitwatch import ema_reports as er
    from tests.test_ema_wiring import SALT_HEX, _new_store
    if request.param == "file":
        s = _new_store(str(tmp_path / "kstore.sqlite"))
    else:
        from tests.test_runlog import compact_store
        s = compact_store()
        er.ensure_schema(s.conn)
        s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (SALT_HEX,))
        s.conn.commit()
    yield s
    s.close()


# ========================================================================================== AW2: the window's anchor
MC = "MEDICARE PART B TEST"


def aw2_world(store, ledger, tmp_path, post=D(2026, 1, 25)):
    """Medicare (120 days from receipt, receipt presumed 5 days after the remittance) paid 17000 and denied its add-on
    17003 CO-97 on its 835 of Jan 5; EMA posted that answer and wrote the denial off on `post` (a 20-day posting lag)."""
    svc = D(2025, 12, 15)
    s = svc.isoformat()
    history(store, {"17000": (120, 65), "17003": (30, 6), "99213": (150, 90)}, payer=MC, svc="2025-11-03", paid_on="2025-11-20")
    remit(store, trace=F.check_no(1), paid_on="2026-01-05", payer=MC,
          claims=[{"pcn": F.claim_id(1), "lines": [(s, "17000", 120, 65, [("CO", "45", 55)]),
                                                   (s, "17003", 30, 0, [("CO", "97", 30)])]}])
    mp = P["medicare"]
    rows = [charge(F.link_no(1), cpt="17000", amount=120, svc=svc, primary=mp),
            charge(F.link_no(1), cpt="17003", amount=30, svc=svc, primary=mp),
            pay(F.link_no(1), F.check_no(1), 65, cpt="17000", svc=svc, posted=post, payer=mp, primary=mp),
            adj(F.link_no(1), "CO-45", 55, cpt="17000", svc=svc, posted=post, contractual=True, payer=mp, primary=mp),
            pay(F.link_no(1), F.check_no(1), 0, cpt="17003", svc=svc, posted=post, payer=mp, primary=mp),
            adj(F.link_no(1), "CO-97", 30, cpt="17003", svc=svc, posted=post, payer=mp, primary=mp),
            later_charge(posted=D(2026, 5, 20), svc=D(2026, 5, 10))]
    load(store, ledger, tmp_path, rows)


def test_aw2_an_835_line_detection_let_expire_is_a_gap_the_audit_dates_from_emas_posting(store, ledger, tmp_path):
    aw2_world(store, ledger, tmp_path)
    run(store, today="2026-05-03")
    f = only(items_for(store, "17003"))
    assert (f["signal"], f["work_state"], f["appeal_deadline"]) == ("ADDON_BUNDLED", "work_now", "2026-05-10")
    a = audit(store, "2026-05-03")
    assert only(on(a, "listed", "2025-12-15|17003"))["deadline"] == "2026-05-30"   # EMA's posting + 125 days
    # the posting check is matched to the 835 of Jan 5: the date the payer's window runs from
    store.conn.row_factory = None
    cols = [x[1] for x in store.conn.execute("PRAGMA table_info(ema_checks)")]
    checks = [dict(zip(cols, r)) for r in store.conn.execute("SELECT * FROM ema_checks")]
    assert any(c.get("trace_payment_date") == "2026-01-05" and c.get("match") == "exact" for c in checks), checks
    run(store, today="2026-05-20")
    f = only(items_for(store, "17003"))
    assert f["state_rule"] == "expired"
    a = audit(store, "2026-05-20")
    g = only(on(a, "gap", "2025-12-15|17003"))
    assert (g["cents"], g["sized"], g["reason"], g["deadline"], g["held_as"]) == (600, 1, "97", "2026-05-30", "expired")
    assert {"held_as": "expired", "n": 1, "cents": 600} in a["by_holding"]


def aw2_ema_only(store, ledger, tmp_path, post=D(2026, 1, 25)):
    """The same Medicare with no 835 for EMA claim 2: a paper $0 answer and its CO-197 written off on `post`."""
    svc = D(2025, 12, 15)
    history(store, {"99213": (150, 90)}, payer=MC, svc="2025-11-03", paid_on="2025-11-20")
    mp = P["medicare"]
    rows = [charge(F.link_no(2), cpt="99213", amount=150, svc=svc, primary=mp),
            pay(F.link_no(2), "PAPER-2", 0, cpt="99213", svc=svc, posted=post, payer=mp, primary=mp),
            adj(F.link_no(2), "CO-197", 150, cpt="99213", svc=svc, posted=post, payer=mp, primary=mp),
            later_charge(posted=D(2026, 5, 20), svc=D(2026, 5, 10))]
    load(store, ledger, tmp_path, rows)


def test_aw2_refuted_for_an_ema_only_line_open_late_keeps_it_listed(store, ledger, tmp_path):
    aw2_ema_only(store, ledger, tmp_path)
    run(store, today="2026-05-25")
    f = only(items_for(store, "99213", "2025-12-15"))
    assert (f["signal"], f["work_state"], f["state_rule"]) == ("EMA_DENIED", "work_now", "open_late")
    a = audit(store, "2026-05-25")
    assert only(on(a, "listed", "2025-12-15|99213"))["deadline"] == "2026-05-30"
    assert not on(a, "gap", "2025-12-15|99213")


# ========================================================================================== AW3: CO-24 (owner question)
def aw3_world(store, ledger, tmp_path):
    """Testcare Health. EMA claim 1 (no 835): 99213 answered by a $0 paper check and CO-24 $150 written off the same day.
    EMA claim 2: Testcare's 835 denies 99213 CO-24 too, for the 835 path's reading of the same reason."""
    svc = D(2026, 3, 2)
    s = svc.isoformat()
    tc = P["commercial"]
    history(store, {"99213": (150, 90)}, payer="TESTCARE HEALTH")
    remit(store, trace=F.check_no(2), paid_on="2026-03-28", payer="TESTCARE HEALTH",
          claims=[{"pcn": F.claim_id(2), "lines": [(s, "99213", 150, 0, [("CO", "24", 150)])]}])
    rows = [charge(F.link_no(1), cpt="99213", amount=150, svc=svc, primary=tc),
            pay(F.link_no(1), "PAPER-1", 0, cpt="99213", svc=svc, posted=D(2026, 3, 30), payer=tc, primary=tc),
            adj(F.link_no(1), "CO-24", 150, cpt="99213", svc=svc, posted=D(2026, 3, 30), payer=tc, primary=tc),
            charge(F.link_no(2), cpt="99213", amount=150, svc=svc, patient=1, primary=tc),
            pay(F.link_no(2), F.check_no(2), 0, cpt="99213", svc=svc, patient=1, posted=D(2026, 3, 31), payer=tc, primary=tc),
            adj(F.link_no(2), "CO-24", 150, cpt="99213", svc=svc, patient=1, posted=D(2026, 3, 31), payer=tc, primary=tc),
            later_charge()]
    load(store, ledger, tmp_path, rows)


def test_aw3_co24_with_no_remittance_has_no_item_while_the_835s_co24_is_listed(store, ledger, tmp_path):
    aw3_world(store, ledger, tmp_path)
    run(store, today="2026-05-03")
    a = audit(store, "2026-05-03")
    g = only([x for x in on(a, "gap", "2026-03-02|99213") if x["key"].startswith("link:90000001|")])
    assert (g["cents"], g["reason"], g["held_as"]) == (9000, "24", "no_item")
    assert not [f for f in the_items(store) if f["ema_link"] == 90000001]          # C5 leaves 24 out (C5_SKIP_CODES)
    listed = only([x for x in on(a, "listed", "2026-03-02|99213") if x["key"].startswith("ZZ00T0002|")])
    sig = {f["finding_id"]: f["signal"] for f in the_items(store)}
    assert sig[listed["finding_id"]] == "DENIED_NONCOVERED"                         # the 835 path lists the same reason


# ========================================================================================== AW4: part paid, rest cut
def aw4_world(store, ledger, tmp_path, paid=20, cut=100, contractual=80, carc="97"):
    svc = D(2026, 3, 2)
    s = svc.isoformat()
    history(store, {"11102": (200, 100), "17000": (120, 65), "99213": (150, 90)})
    remit(store, trace=F.check_no(1), paid_on="2026-03-28",
          claims=[{"pcn": F.claim_id(1), "lines": [(s, "17000", 120, 65, [("CO", "45", 55)]),
                                                   (s, "11102", 200, paid, [("CO", carc, cut), ("CO", "45", contractual)])]}])
    rows = [charge(F.link_no(1), cpt="17000", amount=120), charge(F.link_no(1), cpt="11102", amount=200),
            pay(F.link_no(1), F.check_no(1), 65, cpt="17000"), adj(F.link_no(1), "CO-45", 55, cpt="17000", contractual=True),
            pay(F.link_no(1), F.check_no(1), paid, cpt="11102"), adj(F.link_no(1), f"CO-{carc}", cut, cpt="11102"),
            adj(F.link_no(1), "CO-45", contractual, cpt="11102", contractual=True),
            later_charge()]
    load(store, ledger, tmp_path, rows)


@pytest.mark.parametrize("carc", ["97", "B10", "234", "236"])
def test_aw4_a_line_paid_part_with_the_rest_cut_has_no_item(kstore, ledger, tmp_path, carc):
    aw4_world(kstore, ledger, tmp_path, carc=carc)
    run(kstore, today="2026-05-03")
    assert not items_for(kstore, "11102")                                           # the underpayment rule skips these reasons
    a = audit(kstore, "2026-05-03")
    g = only(on(a, "gap", "2026-03-02|11102"))
    assert (g["key"], g["cents"], g["reason"], g["held_as"]) == ("ZZ00T0001|2026-03-02|11102", 8000, carc, "no_item")


# ========================================================================================== AW5: the patient's share
def aw5_world(store, ledger, tmp_path, code="42", pr=("PR", "1", 110)):
    """99214 charged $200: the payer allowed its usual $110, all on the patient's deductible (PR-1), and cut the other $90
    CO-`code`; EMA wrote the CO amount off at posting."""
    svc = D(2026, 3, 2)
    s = svc.isoformat()
    history(store, {"99214": (200, 110)})
    remit(store, trace=F.check_no(1), paid_on="2026-03-28",
          claims=[{"pcn": F.claim_id(1), "lines": [(s, "99214", 200, 0, [pr, ("CO", code, 90)], {"allowed_cents": 11000})]}])
    rows = [charge(F.link_no(1), cpt="99214", amount=200),
            pay(F.link_no(1), F.check_no(1), 0, cpt="99214"),
            adj(F.link_no(1), f"CO-{code}", 90, cpt="99214", contractual=True),
            adj(F.link_no(1), f"{pr[0]}-{pr[1]}", pr[2], cpt="99214"),
            later_charge()]
    load(store, ledger, tmp_path, rows)


@pytest.mark.parametrize("code", ["42", "B6", "97"])
def test_aw5_the_part_above_an_allowed_put_on_the_patient_is_counted(kstore, ledger, tmp_path, code):
    aw5_world(kstore, ledger, tmp_path, code=code)
    run(kstore, today="2026-05-03")
    assert not items_for(kstore, "99214")
    a = audit(kstore, "2026-05-03")
    g = only(on(a, "gap", "2026-03-02|99214"))
    assert (g["cents"], g["reason"], g["held_as"]) == (9000, code, "no_item")


# ========================================================================================== AW6: the owner's decisions
def aw6a_world(store, ledger, tmp_path):
    """Blue Cross paid 77600 on 2025 services (usual $150). Claim 1, DOS Mar 2 2026: 77600 $400 denied CO-96 on the 835 of
    Mar 28; EMA wrote CO-96 off at posting."""
    svc = D(2026, 3, 2)
    s = svc.isoformat()
    history(store, {"77600": (400, 150), "99213": (150, 90)}, svc="2025-06-02", paid_on="2025-06-20")
    remit(store, trace=F.check_no(1), paid_on="2026-03-28",
          claims=[{"pcn": F.claim_id(1), "lines": [(s, "77600", 400, 0, [("CO", "96", 400)])]}])
    rows = [charge(F.link_no(1), cpt="77600", amount=400), pay(F.link_no(1), F.check_no(1), 0, cpt="77600"),
            adj(F.link_no(1), "CO-96", 400, cpt="77600"), later_charge()]
    load(store, ledger, tmp_path, rows)


def test_aw6a_an_accepted_payer_policy_pattern_deletes_the_item_and_the_audit_names_no_item(store, ledger, tmp_path):
    from remitwatch import ema_checks as ec, rarely_paid as rp
    aw6a_world(store, ledger, tmp_path)
    run(store, today="2026-05-03")
    assert items_for(store, "77600")
    assert on(audit(store, "2026-05-03"), "listed", "2026-03-02|77600")
    key = rp.pattern_key("Anthem / BCBS", "77600", "2026-03-02")
    assert key.endswith("|payer_policy")
    ec.set_policy(store.conn, key, "accept", "owner")
    run(store, today="2026-05-04")
    assert not items_for(store, "77600")                                            # fold_payer_policy deleted it
    a = audit(store, "2026-05-04")
    g = only(on(a, "gap", "2026-03-02|77600"))
    assert (g["cents"], g["held_as"]) == (15000, "no_item")                         # the owner's decision is not read


def test_aw6b_removed_the_owners_code_rule_holds_an_ema_only_line(store, ledger, tmp_path):
    """EMA-only claim 1: 99213 $150 and 77600 $400, both CO-16, written off at the paper answer's posting; the owner's rule
    for every payer: never pursue 77600 (held since 17955c98)."""
    from remitwatch import actions
    svc = D(2026, 3, 2)
    history(store, {"77600": (400, 150), "99213": (150, 90)}, svc="2025-06-02", paid_on="2025-06-20")
    rows = []
    for cpt, amt in (("99213", 150), ("77600", 400)):
        rows += [charge(F.link_no(1), cpt=cpt, amount=amt, svc=svc),
                 pay(F.link_no(1), "PAPER-1", 0, cpt=cpt, svc=svc, posted=D(2026, 3, 31)),
                 adj(F.link_no(1), "CO-16", amt, cpt=cpt, svc=svc, posted=D(2026, 3, 31))]
    load(store, ledger, tmp_path, rows + [later_charge()])
    actions.apply(store.conn, {"kind": "hide_rule", "op": "add", "payer_group": "*", "signal": "*", "code": "77600",
                               "modifier": "*", "reason": "*", "actor": "Owner Test (owner's password)", "note": "not pursued",
                               "at": "2026-04-01T15:00:00+00:00"})
    store.conn.commit()
    run(store, today="2026-05-03")
    a = audit(store, "2026-05-03")
    assert only(on(a, "held", "2026-03-02|77600"))["cents"] == 15000
    assert on(a, "listed", "2026-03-02|99213") and not a["gap"]


def aw6c_world(store, ledger, tmp_path, paid=0):
    """11102 billed with modifier 59: denied CO-97 whole (paid 0, an item) or paid $20 with $100 cut CO-97 (no item)."""
    svc = D(2026, 3, 2)
    s = svc.isoformat()
    history(store, {"11102": (200, 100), "17000": (120, 65)})
    adjs = [("CO", "97", 200)] if not paid else [("CO", "97", 100), ("CO", "45", 80)]
    remit(store, trace=F.check_no(1), paid_on="2026-03-28",
          claims=[{"pcn": F.claim_id(1), "lines": [(s, "17000", 120, 65, [("CO", "45", 55)]),
                                                   (s, "11102", 200, paid, adjs, {"modifiers": '["59"]'})]}])
    rows = [charge(F.link_no(1), cpt="17000", amount=120), charge(F.link_no(1), cpt="11102", amount=200),
            pay(F.link_no(1), F.check_no(1), 65, cpt="17000"), adj(F.link_no(1), "CO-45", 55, cpt="17000", contractual=True),
            pay(F.link_no(1), F.check_no(1), paid, cpt="11102"), adj(F.link_no(1), "CO-97", 200 if not paid else 100, cpt="11102"),
            later_charge()]
    if paid:
        rows.insert(-1, adj(F.link_no(1), "CO-45", 80, cpt="11102", contractual=True))
    load(store, ledger, tmp_path, rows)


def test_aw6c_refuted_where_an_item_carries_the_pattern(store, ledger, tmp_path):
    from remitwatch import ema_checks as ec
    aw6c_world(store, ledger, tmp_path)
    run(store, today="2026-05-03")
    pats = [json.loads(f.get("evidence") or "{}").get("writeoff_pattern") for f in items(store)]
    pats = [p for p in pats if p]
    assert pats and all("|59|" in p for p in pats), pats
    for p in pats:
        ec.set_policy(store.conn, p, "accept", "owner")
    run(store, today="2026-05-04")
    a = audit(store, "2026-05-04")
    assert on(a, "held", "2026-03-02|11102") and not on(a, "gap", "2026-03-02|11102")


def test_aw6c_with_no_item_a_pattern_that_names_the_modifier_is_not_read(store, ledger, tmp_path):
    from remitwatch import ema_checks as ec
    aw6c_world(store, ledger, tmp_path, paid=20)
    ec.set_policy(store.conn, "Anthem / BCBS|11102|59|CO-97", "accept", "owner")
    run(store, today="2026-05-03")
    assert not items_for(store, "11102")
    a = audit(store, "2026-05-03")
    assert (only(on(a, "gap", "2026-03-02|11102"))["cents"], only(on(a, "gap", "2026-03-02|11102"))["held_as"]) == (8000, "no_item")
    ec.set_policy(store.conn, "Anthem / BCBS|11102||CO-97", "accept", "owner")   # the audit passes the modifier as ''
    a = audit(store, "2026-05-03")
    assert on(a, "held", "2026-03-02|11102") and not on(a, "gap", "2026-03-02|11102")


# ========================================================================================== AW7: states close by themselves
def test_aw7a_refuted_a_forwarded_claim_waits_then_comes_back_to_work_now(store, ledger, tmp_path):
    """Blue Cross forwarded claim 1 (CO-B11) on its 835 of Jan 30; EMA wrote CO-B11 off at posting (Feb 3); the carrier
    never answers."""
    svc = D(2026, 1, 12)
    s = svc.isoformat()
    history(store, {"11102": (200, 100)})
    remit(store, trace=F.check_no(1), paid_on="2026-01-30",
          claims=[{"pcn": F.claim_id(1), "lines": [(s, "11102", 200, 0, [("CO", "B11", 200)])]}])
    rows = [charge(F.link_no(1), cpt="11102", amount=200, svc=svc),
            pay(F.link_no(1), F.check_no(1), 0, cpt="11102", svc=svc, posted=D(2026, 2, 3)),
            adj(F.link_no(1), "CO-B11", 200, cpt="11102", svc=svc, posted=D(2026, 2, 3)), later_charge()]
    load(store, ledger, tmp_path, rows)
    run(store, today="2026-03-01")
    assert only(items_for(store, "11102"))["work_state"] == "waiting"
    assert on(audit(store, "2026-03-01"), "listed", "2026-01-12|11102")
    run(store, today="2026-04-15")
    f = only(items_for(store, "11102"))
    assert (f["work_state"], f["state_rule"]) == ("work_now", "forwarded_late")
    assert on(audit(store, "2026-04-15"), "listed", "2026-01-12|11102")


def aw7b_world(store, ledger, tmp_path, paid, posted):
    """11102 denied CO-16 on claim C001 (835 Mar 28), written off at posting; the corrected claim C002 is paid `paid` on
    Apr 25 (the rest CO-45), posted in EMA on Apr 28 or not yet."""
    svc = D(2026, 3, 2)
    s = svc.isoformat()
    history(store, {"11102": (200, 100), "17000": (120, 65)})
    remit(store, trace=F.check_no(1), paid_on="2026-03-28",
          claims=[{"pcn": F.claim_id(1), "lines": [(s, "17000", 120, 65, [("CO", "45", 55)]),
                                                   (s, "11102", 200, 0, [("CO", "16", 200)])]}])
    remit(store, trace=F.check_no(2), paid_on="2026-04-25",
          claims=[{"pcn": F.claim_id(1, 2), "lines": [(s, "11102", 200, paid, [("CO", "45", 200 - paid)])]}])
    rows = [charge(F.link_no(1), cpt="17000", amount=120), charge(F.link_no(1), cpt="11102", amount=200),
            pay(F.link_no(1), F.check_no(1), 65, cpt="17000"), adj(F.link_no(1), "CO-45", 55, cpt="17000", contractual=True),
            pay(F.link_no(1), F.check_no(1), 0, cpt="11102"), adj(F.link_no(1), "CO-16", 200, cpt="11102"), later_charge()]
    if posted:
        rows += [pay(F.link_no(1), F.check_no(2), paid, cpt="11102", posted=D(2026, 4, 28))]
    load(store, ledger, tmp_path, rows)


@pytest.mark.parametrize("paid, cents", [(45, 5500), (10, 9000)], ids=["paid_45_of_usual_100", "token_10"])
def test_aw7b_a_later_payment_closes_the_denial_and_the_audit_counts_the_rest(store, ledger, tmp_path, paid, cents):
    aw7b_world(store, ledger, tmp_path, paid, posted=False)
    run(store, today="2026-05-03")
    f = only([f for f in items_for(store, "11102") if f["signal"] == "DENIED_MISSING_INFO"])
    assert (f["work_state"], f["state_rule"]) == ("done", "auto_closed")
    assert not [f for f in items_for(store, "11102") if f["work_state"] in ("work_now", "waiting")]
    g = only(on(audit(store, "2026-05-03"), "gap", "2026-03-02|11102"))
    assert (g["cents"], g["held_as"]) == (cents, "closed_by_remitwatch")


def test_aw7b_once_ema_posts_the_later_payment_the_line_leaves_this_kind(store, ledger, tmp_path):
    aw7b_world(store, ledger, tmp_path, 45, posted=True)
    run(store, today="2026-05-03")
    assert not_in_kind(audit(store, "2026-05-03"), "2026-03-02|11102")


@pytest.mark.parametrize("posted", [False, True], ids=["not_posted", "posted_in_ema"])
def test_aw7c_a_denial_answered_again_onto_the_deductible_is_closed_and_counted(kstore, ledger, tmp_path, posted):
    """99213 denied CO-16 on the 835 of Mar 28, written off at posting; the payer answered again on Apr 25: paid $0, the
    allowed $90 on the patient's deductible (PR-1), CO-45 $60."""
    svc = D(2026, 3, 2)
    s = svc.isoformat()
    history(kstore, {"99213": (150, 90)})
    remit(kstore, trace=F.check_no(1), paid_on="2026-03-28",
          claims=[{"pcn": F.claim_id(1), "lines": [(s, "99213", 150, 0, [("CO", "16", 150)])]}])
    remit(kstore, trace=F.check_no(2), paid_on="2026-04-25",
          claims=[{"pcn": F.claim_id(1), "lines": [(s, "99213", 150, 0, [("PR", "1", 90), ("CO", "45", 60)], {"allowed_cents": 9000})]}])
    rows = [charge(F.link_no(1)), pay(F.link_no(1), F.check_no(1), 0), adj(F.link_no(1), "CO-16", 150), later_charge()]
    if posted:
        rows += [pay(F.link_no(1), F.check_no(2), 0, posted=D(2026, 4, 28))]
    load(kstore, ledger, tmp_path, rows)
    run(kstore, today="2026-05-03")
    f = only([f for f in items_for(kstore, "99213") if f["signal"] == "DENIED_MISSING_INFO"])
    assert (f["work_state"], f["state_rule"]) == ("done", "auto_closed")
    g = only(on(audit(kstore, "2026-05-03"), "gap", "2026-03-02|99213"))
    assert (g["key"], g["cents"], g["held_as"]) == ("ZZ00T0001|2026-03-02|99213", 9000, "closed_by_remitwatch")


# ========================================================================================== AW8: C5's floors, second payers
def test_aw8_an_ema_only_denial_under_c5s_floor_has_no_item(store, ledger, tmp_path):
    """A paper answer (no 835) from Blue Cross for EMA claim 2: 99213 paid $90; J3301 charged $4, CO-97 $4 written off at
    posting. Blue Cross's 835 usual for J3301 is $2.50."""
    svc = D(2026, 3, 2)
    bc = P["bcbs"]
    history(store, {"J3301": (6, 2.5), "99213": (150, 90)})
    rows = [charge(F.link_no(2), cpt="99213", amount=150, svc=svc, patient=1, primary=bc),
            charge(F.link_no(2), cpt="J3301", amount=4, svc=svc, patient=1, primary=bc),
            pay(F.link_no(2), "PAPER-8", 90, cpt="99213", svc=svc, patient=1, posted=D(2026, 3, 30), primary=bc),
            adj(F.link_no(2), "CO-45", 60, cpt="99213", svc=svc, patient=1, posted=D(2026, 3, 30), contractual=True, primary=bc),
            pay(F.link_no(2), "PAPER-8", 0, cpt="J3301", svc=svc, patient=1, posted=D(2026, 3, 30), primary=bc),
            adj(F.link_no(2), "CO-97", 4, cpt="J3301", svc=svc, patient=1, posted=D(2026, 3, 30), primary=bc),
            later_charge()]
    load(store, ledger, tmp_path, rows)
    run(store, today="2026-05-03")
    assert not items_for(store, "J3301")
    g = only(on(audit(store, "2026-05-03"), "gap", "2026-03-02|J3301"))
    assert (g["key"], g["cents"], g["held_as"]) == ("link:90000002|2026-03-02|J3301", 250, "no_item")


def test_aw8_a_medicaid_second_payers_denial_is_counted(store, ledger, tmp_path):
    """EMA-only claim 3: Blue Cross (first) put the allowed $90 of 99213 on the deductible (PR-1) and took CO-45 $60; the
    second payer, Kentucky Medicaid, denied the $90 CO-16 on the same posting day, and EMA wrote it off."""
    svc = D(2026, 3, 2)
    bc, kym = P["bcbs"], "Kentucky Medicaid"
    history(store, {"99213": (150, 90)})
    rows = [charge(F.link_no(3), cpt="99213", amount=150, svc=svc, primary=bc, secondary=kym),
            pay(F.link_no(3), "PAPER-9", 0, cpt="99213", svc=svc, posted=D(2026, 3, 30), payer=bc, primary=bc, secondary=kym),
            adj(F.link_no(3), "CO-45", 60, cpt="99213", svc=svc, posted=D(2026, 3, 30), contractual=True, payer=bc, primary=bc,
                secondary=kym),
            F.production_row(link=F.link_no(3), cpt="99213", reason="PR-1", svc=svc, posted=D(2026, 3, 30), payer=bc,
                             primary=bc, secondary=kym, pat_adj=0, charges=0),
            pay(F.link_no(3), "PAPER-10", 0, cpt="99213", svc=svc, posted=D(2026, 3, 30), payer=kym, primary=bc, secondary=kym),
            adj(F.link_no(3), "CO-16", 90, cpt="99213", svc=svc, posted=D(2026, 3, 30), payer=kym, primary=bc, secondary=kym),
            later_charge()]
    load(store, ledger, tmp_path, rows)
    run(store, today="2026-05-03")
    assert not [f for f in the_items(store) if f["ema_link"] == 90000003]
    assert "second_payer_medicaid" in c5_left_out(store)
    g = only(on(audit(store, "2026-05-03"), "gap", "2026-03-02|99213"))
    assert (g["key"], g["cents"], g["reason"], g["held_as"]) == ("link:90000003|2026-03-02|99213", 9000, "16", "no_item")


def test_aw8_a_second_payers_denial_before_the_first_answered_is_counted_here_and_the_first_payer_is_not_chased(store, ledger, tmp_path):
    """EMA-only claim 4: the second payer on file (Testcare Health) denied 99213 CO-22 (another payer is first) on Mar 20 and
    EMA wrote it off; Blue Cross, the first payer, has not answered."""
    svc = D(2026, 3, 2)
    bc, tc = P["bcbs"], P["commercial"]
    history(store, {"99213": (150, 90)})
    rows = [charge(F.link_no(4), cpt="99213", amount=150, svc=svc, primary=bc, secondary=tc),
            pay(F.link_no(4), "PAPER-11", 0, cpt="99213", svc=svc, posted=D(2026, 3, 20), payer=tc, primary=bc, secondary=tc),
            adj(F.link_no(4), "CO-22", 150, cpt="99213", svc=svc, posted=D(2026, 3, 20), payer=tc, primary=bc, secondary=tc),
            later_charge()]
    load(store, ledger, tmp_path, rows)
    run(store, today="2026-05-03")
    assert not [f for f in the_items(store) if f["ema_link"] == 90000004]           # no EMA_DENIED and no NO_ANSWER
    assert "second_payer_before_first" in c5_left_out(store)
    g = only(on(audit(store, "2026-05-03"), "gap", "2026-03-02|99213"))
    assert (g["key"], g["cents"], g["reason"], g["deadline"], g["held_as"]) == \
        ("link:90000004|2026-03-02|99213", 9000, "22", "2028-03-20", "no_item")


# ========================================================================================== AW9: another bill, another group
def test_aw9b_emas_primary_payer_gives_the_audit_another_window_than_the_payer_who_denied(store, ledger, tmp_path):
    """Medicare denied 17003 CO-97 on its 835 of Jan 5; EMA's posting rows, posted by Medicare, carry Blue Cross as the
    claim's primary payer (EMA's Primary Payer column, the newest posting's)."""
    svc = D(2025, 12, 15)
    s = svc.isoformat()
    history(store, {"17000": (120, 65), "17003": (30, 6)}, payer=MC, svc="2025-11-03", paid_on="2025-11-20")
    remit(store, trace=F.check_no(1), paid_on="2026-01-05", payer=MC,
          claims=[{"pcn": F.claim_id(1), "lines": [(s, "17000", 120, 65, [("CO", "45", 55)]),
                                                   (s, "17003", 30, 0, [("CO", "97", 30)])]}])
    mp, bc = P["medicare"], P["bcbs"]
    post = D(2026, 1, 25)
    rows = [charge(F.link_no(1), cpt="17000", amount=120, svc=svc, primary=bc),
            charge(F.link_no(1), cpt="17003", amount=30, svc=svc, primary=bc),
            pay(F.link_no(1), F.check_no(1), 65, cpt="17000", svc=svc, posted=post, payer=mp, primary=bc),
            adj(F.link_no(1), "CO-45", 55, cpt="17000", svc=svc, posted=post, contractual=True, payer=mp, primary=bc),
            pay(F.link_no(1), F.check_no(1), 0, cpt="17003", svc=svc, posted=post, payer=mp, primary=bc),
            adj(F.link_no(1), "CO-97", 30, cpt="17003", svc=svc, posted=post, payer=mp, primary=bc),
            later_charge(posted=D(2026, 5, 20), svc=D(2026, 5, 10))]
    load(store, ledger, tmp_path, rows)
    run(store, today="2026-05-20")
    assert only(items_for(store, "17003"))["state_rule"] == "expired"               # Medicare's window, from its 835
    g = only(on(audit(store, "2026-05-20"), "gap", "2025-12-15|17003"))
    assert (g["payer_group"], g["sized"], g["deadline"], g["held_as"]) == ("Anthem / BCBS", 0, "2028-01-25", "expired")


def test_aw9a_an_835_under_another_claim_id_than_the_ar_is_listed_but_the_audit_looks_under_the_ar_bill(store, ledger, tmp_path):
    """EMA claim 1's A/R names claim id ZZ00T0001C001; the 835 that answered it (EMA posted its check to claim 1) carries
    claim id ZZ00T0009C001 and denies 11102 CO-97; EMA wrote it off at posting."""
    svc = D(2026, 3, 2)
    s = svc.isoformat()
    history(store, {"11102": (200, 100), "17000": (120, 65)})
    remit(store, trace=F.check_no(1), paid_on="2026-03-28",
          claims=[{"pcn": F.claim_id(9), "lines": [(s, "17000", 120, 65, [("CO", "45", 55)]),
                                                   (s, "11102", 200, 0, [("CO", "97", 200)])]}])
    rows = [charge(F.link_no(1), cpt="17000", amount=120), charge(F.link_no(1), cpt="11102", amount=200),
            pay(F.link_no(1), F.check_no(1), 65, cpt="17000"), adj(F.link_no(1), "CO-45", 55, cpt="17000", contractual=True),
            pay(F.link_no(1), F.check_no(1), 0, cpt="11102"), adj(F.link_no(1), "CO-97", 200, cpt="11102"), later_charge()]
    ar = [F.ar_row(claim=F.claim_id(1), link=F.link_no(1), status="Denied", denial=200, current=0, aging=D(2026, 4, 25), svc=svc,
                   cpt="11102")]
    load(store, ledger, tmp_path, rows, ar)
    run(store, today="2026-05-03")
    store.conn.row_factory = None
    assert store.conn.execute("SELECT COUNT(*) FROM ema_link_map WHERE conflict = 1").fetchone()[0] >= 1
    f = only(items_for(store, "11102"))
    assert (f["signal"], f["patient_control_number"], f["ema_link"], f["work_state"]) == \
        ("PROCEDURE_BUNDLED", "ZZ00T0009C001", None, "work_now")
    g = only(on(audit(store, "2026-05-03"), "gap", "2026-03-02|11102"))
    assert (g["key"], g["cents"], g["held_as"]) == ("ZZ00T0001|2026-03-02|11102", 10000, "no_item")


# ========================================================================================== AW10: not insurer money
def aw10_world(store, ledger, tmp_path, reversed_charge, with_835=False):
    """EMA claim 3: 11102 charged $200, denied CO-18 at its first answer (Mar 28) and written off; on Apr 2 the claim's
    status became Inactive/Voided, its charge reversed or left on the line."""
    svc = D(2026, 3, 2)
    s = svc.isoformat()
    history(store, {"11102": (200, 100)})
    chk = F.check_no(3) if with_835 else "PAPER-3"
    if with_835:
        remit(store, trace=chk, paid_on="2026-03-26", claims=[{"pcn": F.claim_id(3), "lines": [(s, "11102", 200, 0, [("CO", "18", 200)])]}])
    rows = [charge(F.link_no(3), cpt="11102", amount=200, svc=svc),
            pay(F.link_no(3), chk, 0, cpt="11102", svc=svc, posted=D(2026, 3, 28)),
            adj(F.link_no(3), "CO-18", 200, cpt="11102", svc=svc, posted=D(2026, 3, 28)),
            F.production_row(link=F.link_no(3), cpt="11102", charges=-200 if reversed_charge else 0, svc=svc,
                             posted=D(2026, 4, 2), status="Inactive/Voided"),
            later_charge()]
    load(store, ledger, tmp_path, rows)
    run(store, today="2026-05-03")


def test_aw10_a_voided_claim_with_its_charge_reversed_is_counted_as_listed_money(store, ledger, tmp_path):
    aw10_world(store, ledger, tmp_path, reversed_charge=True)
    a = audit(store, "2026-05-03")
    x = only(on(a, "listed", "2026-03-02|11102"))
    sig = {f["finding_id"]: f["signal"] for f in the_items(store)}
    assert x["cents"] == 10000 and "CREDIT" in sig.get(x["finding_id"], ""), (x, sig)


@pytest.mark.parametrize("with_835", [False, True], ids=["ema_only", "with_835"])
def test_aw10_a_voided_claim_with_its_charge_left_on(store, ledger, tmp_path, with_835):
    aw10_world(store, ledger, tmp_path, reversed_charge=False, with_835=with_835)
    a = audit(store, "2026-05-03")
    if not with_835:
        g = only(on(a, "gap", "2026-03-02|11102"))                                  # C5 leaves voids out; the audit counts it
        assert (g["key"], g["cents"], g["held_as"]) == ("link:90000003|2026-03-02|11102", 10000, "no_item")
    else:
        x = only(on(a, "listed", "2026-03-02|11102"))                               # the 835 rule lists it, void or not
        assert {f["finding_id"]: f["signal"] for f in the_items(store)}[x["finding_id"]] == "DENIED_DUPLICATE_UNPAID"


# ========================================================================================== other: not one of AW2 to AW10
def test_other_a_duplicate_denial_on_another_bill_of_a_paid_visit_is_listed_and_counted(store, ledger, tmp_path):
    """The visit billed twice: EMA claim 1 (bill 1) paid $90 on the 835 of Mar 28; EMA claim 2 (bill 2, the same patient,
    member, date and code) denied CO-18 (a duplicate) on the 835 of Apr 4, and EMA wrote that off at posting. The duplicate
    rule looks for the payment under the denied claim's own bill only (Detector.paid_cover(bill_of(pcn), ...))."""
    svc = D(2026, 3, 2)
    s = svc.isoformat()
    history(store, {"99213": (150, 90)})
    remit(store, trace=F.check_no(1), paid_on="2026-03-28",
          claims=[{"pcn": F.claim_id(1), "lines": [(s, "99213", 150, 90, [("CO", "45", 60)])]}])
    remit(store, trace=F.check_no(2), paid_on="2026-04-04",
          claims=[{"pcn": F.claim_id(2), "lines": [(s, "99213", 150, 0, [("CO", "18", 150)])]}])
    rows = [charge(F.link_no(1)), pay(F.link_no(1), F.check_no(1), 90), adj(F.link_no(1), "CO-45", 60, contractual=True),
            charge(F.link_no(2)), pay(F.link_no(2), F.check_no(2), 0, posted=D(2026, 4, 7)),
            adj(F.link_no(2), "CO-18", 150, posted=D(2026, 4, 7)), later_charge()]
    load(store, ledger, tmp_path, rows)
    run(store, today="2026-05-03")
    f = only([f for f in items_for(store, "99213") if f["patient_control_number"] == "ZZ00T0002C001"])
    assert (f["signal"], f["work_state"]) == ("DENIED_DUPLICATE_UNPAID", "work_now")
    x = only(on(audit(store, "2026-05-03"), "listed", "2026-03-02|99213"))
    assert (x["key"], x["cents"]) == ("ZZ00T0002|2026-03-02|99213", 9000)
