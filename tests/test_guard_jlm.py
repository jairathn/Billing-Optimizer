"""
Guard JLM (the item-by-item review of 1,200 Work now items, December 2026; wave 2a's clusters): leave items saying they
need to be worked only if they actually need to be worked, and leave no money on the table.

Nothing at stake or nothing left to do
  C    a line charged under the owner's floor (none by default, the owner's decision of 2 Dec) with no amount any rate gives it, or charged $0: accepted;
  C14  a Rejected claim its payer answered on an 835 all the same is judged by that 835's items; a $0.01 99024 is nothing;
  O    a timely-filing denial of a claim first sent after the payer's limit is lost (expired), the 837 dates its proof;
       an earlier send to any payer inside the limit keeps it listed (proof of timely filing);
  C22  a second payer whose rule does not say how it counts a second claim keeps its limit from the date of service;
  K9   a post-op visit inside the same clinician's global period: 24 only if unrelated; its -24 resend denied again: done;
  K17  an authorization denial on a line allowed at nearly $0 is a denial, never a rate shortfall.
Coding and bundling read right
  K3   no code change from a second payer's echo, a split line, a write-down, a bundled visit under the procedure's code
       (that one is the visit's bundling denial, under its old id), or $0 short;
  K7   CO-B20 on a procedure: another provider was paid, never a bundling appeal; the whole service paid on another claim
       closes it (C18: a part billed after the global was answered is not owed);
  K14  a payer's routine half rate for a visit with 25 beside a minor procedure: one owner's question, not one-offs;
       a one-off a person already worked keeps its own item and dollars;
  K19  CO-16 N657 on a visit with 24 or 57: a modifier question, never a level denial;
  K20  $0 allowed, the whole charge written down, on an HMO product: a contract question for the owner;
  C17  an EMA 'denial' on a line paid to its allowed amount is a pricing remainder.
Answers the app misses
  C15  a payer paid by checks with no 835 is waited for as long as those take;
  C16  an EMA authorization denial with no authorization number on file: can't check (past every window: expired);
  C25  EMA's Ready for Posting: the payer answered; wait for the posting, then post it;
  T    a claim id many patients share: a line no bill of the practice carries is can't check.
The owner's own questions
  A    G2211_DENIED is the owner's line; a zero line counts as denied only when its reason is a denial;
  N    an enrollment or credentialing denial (CO-208, N570, CO-185 N767, CO-147 M16) is the owner's question, id kept;
       a whole claim's is followed on every later run (closed by a later payment on the bill, never vanished).

Every patient, member number, claim, payer and amount is invented. Each test runs on the server's file store and on the
compact in-memory store the serverless cycle builds.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import detect, ema_reports as er, stakes, states, story  # noqa: E402
from remitwatch.detect import Detector, _fid  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from remitwatch.x12_837 import DDL as DDL_837  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests import test_states as TS  # noqa: E402
from tests.test_837_sends import _remits, clm837, send  # noqa: E402
from tests.test_features import NPI, claim, svc  # noqa: E402
from tests.test_scoreboard_year import store  # noqa: E402,F401  (store: the file store and the compact image)
from tests.test_states import _env, ledger  # noqa: E402,F401  (_env: the readers' settings; ledger: EMA's posting ledger)

KINDS = ["file", "compact"]
HUMANA = ("HUMANA", "61101")
UHC = ("UNITEDHEALTHCARE", "87726")


def _store(tmp_path, kind: str) -> Store:
    if kind == "file":
        return Store(str(tmp_path / "s.sqlite"))
    s = Store(":memory:", compact=True)
    er.ensure_schema(s.conn)
    detect.ensure_schema(s.conn)
    s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (TS.SALT_HEX,))
    s.conn.commit()
    return s


def clp(claim_id: str, member: str, lines: str, status: str = "1", cfi: str = "12", dos: str = "20260401",
        charge: str = "500.00", paid: str = "0.00", npi: str = NPI) -> str:
    """One CLP loop for a chosen member (the same patient on several bills)."""
    return (f"CLP*{claim_id}*{status}*{charge}*{paid}*0.00*{cfi}*P{claim_id[4:9]}*11~NM1*QC*1*SAMPLE*PAT****MI*{member}~"
            f"NM1*82*2*TEST PROVIDER*****XX*{npi}~DTM*232*{dos}~{lines}")


def run(store: Store, run_id: str = "r1", today: str | None = None) -> dict[str, dict]:
    Detector(store, run_id=run_id, today=today).run()
    return {r["finding_id"]: dict(r) for r in store.query("SELECT * FROM findings WHERE COALESCE(stale,0)=0")}


def by_signal(rows: dict, sig: str) -> list[dict]:
    return [r for r in rows.values() if r["signal"] == sig]


def ev(r: dict) -> dict:
    return json.loads(r.get("evidence") or "{}")


# ================================================================================================= K3: code changes
@pytest.mark.parametrize("kind", KINDS)
def test_k3_a_second_payers_echo_of_the_first_payers_lines_is_no_code_change(tmp_path, kind):
    """Medicare paid 17004 ($98.28) and 11103; Humana, paying second, echoed Medicare's payment as a line 17004 billed as
    11103, charge $98.28, OA-23 for all of it, and its write-down as 17004 billed as 69100, CO-45 $24.13. Neither is a code
    the payer changed: no CODE_CHANGED (each was listed, with $0 to $35 at stake). A second payer that really answered
    another code (it allowed and paid it) is still read as one."""
    s = _store(tmp_path, kind)
    m = "W1234500"
    _remits(s, tmp_path, [clp("CB0012345C017", m, svc("17004", "147.48", "98.28", "125.36", "CAS*CO*45*22.12~CAS*PR*2*25.07~", mods="79")
                              + svc("11103", "43.54", "29.02", "37.01", "CAS*CO*45*6.53~CAS*PR*2*7.40~"), paid="127.30")],
            "20250410", payer="MEDICARE KY", payer_id="15102")
    echo = (svc("17004", "98.28", "0.00", None, "CAS*OA*23*98.28~", orig="11103", mods="79")
            + svc("17004", "24.13", "0.00", None, "CAS*CO*45*24.13~", orig="69100", mods="79")
            + svc("17004", "25.07", "25.07", "25.07", "", mods="79"))
    # Humana's own usual rates for the billed codes (what the old rule priced the 'change' at)
    base = _visits(2000, 25, "11103", "43.54", "37.01", payer_dos="20250301") + _visits(2100, 25, "69100", "83.60", "35.53", payer_dos="20250301")
    _remits(s, tmp_path, base + [clp("CB0012345C024", m, echo, status="2", cfi="15", paid="25.07")], "20250720", payer="HUMANA",
            payer_id="61101")
    rows = run(s)
    assert not by_signal(rows, "CODE_CHANGED"), [r["title"] for r in by_signal(rows, "CODE_CHANGED")]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_k3_a_split_line_and_a_write_down_reported_as_a_line_are_no_code_change(tmp_path, kind):
    """A corrected claim's answer split the 17000 service into an allowed piece (17000 billed as 17110, on the patient's
    deductible) and a CO-45 piece (17110 billed as 17000, $20.29): pieces of services other lines carry, never a code
    change (it was listed at $20.29). Zero and negative pieces too."""
    s = _store(tmp_path, kind)
    lines = (svc("99213", "89.52", "67.38", "71.62", "CAS*PR*2*2.86~CAS*CO*253*1.38~CAS*CO*45*17.90~", mods="25")
             + svc("17000", "24.53", "0.00", None, "CAS*PR*1*24.53~", orig="17110")
             + svc("17110", "20.29", "0.00", None, "CAS*CO*45*20.29~LQ*HE*N381~", orig="17000", mods="59")
             + svc("17110", "81.17", "0.00", None, "CAS*PR*1*81.17~", orig="17003")
             + svc("17000", "36.80", "0.00", None, "CAS*CO*45*36.80~LQ*HE*N381~", mods="59"))
    base = _visits(2200, 25, "17000", "61.33", "40.00")
    _remits(s, tmp_path, base + [clp("CB0022222C017", "W2222200", lines, paid="67.38")], "20260515", payer="HUMANA", payer_id="61101")
    rows = run(s)
    assert not by_signal(rows, "CODE_CHANGED"), [r["title"] for r in by_signal(rows, "CODE_CHANGED")]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_k3_a_visit_bundled_under_the_procedures_code_is_the_visits_bundling_denial_under_its_old_id(tmp_path, kind):
    """Anthem reported a bundled 99204-57 under the Mohs code (17313-57 billed as 99204-57, CO-97 N19) and paid the 17313:
    a bundling denial with a modifier-57 problem (17313 has a 0-day global: 25 was due), never a code change. The item
    keeps the id the line had (its CODE_CHANGED id), so a person's work stays with it."""
    s = _store(tmp_path, kind)
    lines = (svc("17313", "292.64", "0.00", None, "CAS*CO*97*292.64~LQ*HE*N19~", orig="99204:57", mods="57")
             + svc("17313", "1025.43", "0.00", "604.00", "CAS*PR*1*604.00~CAS*CO*45*421.43~"))
    _remits(s, tmp_path, [clp("CB0033333C017", "W3333300", lines)], "20260515")
    rows = run(s)
    assert not by_signal(rows, "CODE_CHANGED")
    em = by_signal(rows, "EM_BUNDLED_MOD57_MINOR")
    assert len(em) == 1 and em[0]["procedure_code"] == "99204" and em[0]["modifiers"] == "57", em
    assert em[0]["finding_id"] == _fid("CODE_CHANGED", em[0]["line_key"])
    assert "reported under 17313" in em[0]["title"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_k3_remark_n22_with_nothing_short_is_no_item_and_a_real_shortfall_still_is(tmp_path, kind):
    """77600 with remark N22, allowed at Humana's usual rate (a copay on the patient): nothing short, no item (it was listed
    with a $0 shortfall). The same remark on a line allowed $100 under the usual rate is still a code change to review."""
    s = _store(tmp_path, kind)
    base = [claim(100 + i, svc("77600", "468.30", "444.89", "444.89", "CAS*CO*45*23.41~")) for i in range(25)]
    item = [claim(200, svc("77600", "468.30", "419.89", "444.89", "CAS*CO*45*23.41~CAS*PR*3*25.00~LQ*HE*N22~")),
            claim(201, svc("77600", "468.30", "344.89", "344.89", "CAS*CO*45*123.41~LQ*HE*N22~"))]
    _remits(s, tmp_path, base + item, "20260515", payer="HUMANA", payer_id="61101")
    rows = run(s)
    cc = by_signal(rows, "CODE_CHANGED")
    assert len(cc) == 1 and cc[0]["patient_control_number"].startswith("CB0000201"), [(r["patient_control_number"], r["shortfall_cents"]) for r in cc]
    assert cc[0]["shortfall_cents"] == 10000
    s.close()


# ======================================================================================== K7, C18: another was paid
@pytest.mark.parametrize("kind", KINDS)
def test_k7_b20_on_pathology_is_another_provider_paid_and_closes_on_the_global_paid_elsewhere(tmp_path, kind):
    """88305-26 x2 denied CO-B20 N472 ('payment issued to another provider'): never a bundling appeal. It keeps its id
    (PROCEDURE_BUNDLED's) as DENIED_OTHER. The same patient's 88305 x3 paid as the whole service on another claim the same
    day closes it: done, that payment its proof. With no such payment it stays listed, 'check who billed it'."""
    s = _store(tmp_path, kind)
    m = "W4444400"
    _remits(s, tmp_path, [clp("CB0044444C017", m, svc("88305", "195.24", "152.41", "152.41", "CAS*CO*45*42.83~", dos="20260310"), dos="20260310",
                              paid="152.41"),
                          clp("CB0144444C017", m, svc("88305", "68.28", "0.00", None, "CAS*CO*B20*68.28~LQ*HE*N472~", dos="20260310",
                                                      mods="26"), dos="20260310"),
                          clp("CB0055555C017", "W5555500", svc("88305", "68.28", "0.00", None, "CAS*CO*B20*68.28~LQ*HE*N472~",
                                                               dos="20260310", mods="26"), dos="20260310")],
            "20260420", payer="AETNA", payer_id="60054")
    rows = run(s, today="2026-05-01")
    assert not [r for r in by_signal(rows, "PROCEDURE_BUNDLED") if r["carc"] == "B20"]
    other = {(r["patient_control_number"] or "")[:9]: r for r in by_signal(rows, "DENIED_OTHER")}
    assert set(other) == {"CB0144444", "CB0055555"}, other
    paid_elsewhere, alone = other["CB0144444"], other["CB0055555"]
    assert paid_elsewhere["finding_id"] == _fid("PROCEDURE_BUNDLED", paid_elsewhere["line_key"])
    assert "another provider was paid" in alone["title"]
    st = states.state_of(s.conn, paid_elsewhere, today="2026-05-01")
    assert (st["work_state"], st["rule"]) == ("done", "global_answered"), st["state_basis"]
    assert "$152.41" in st["state_basis"] and st["evidence"]
    st2 = states.state_of(s.conn, alone, today="2026-05-01")
    assert st2["work_state"] == "work_now" and st2["rule"] != "global_answered", st2["state_basis"]
    s.close()


def _tables_837(store):
    store.conn.executescript(DDL_837)
    from remitwatch import x12_837
    if hasattr(x12_837, "ensure_schema"):
        x12_837.ensure_schema(store.conn)
    store.conn.commit()


def _send837(store, key, pcn, bht, lines, *, payer="CIGNA", payer_id="62308", sub="M-TEST-1", prior_auth=None, freq="1"):
    """An 837 claim sent on `bht` (lines: (code, modifiers, units, date of service)), written straight into the store."""
    store.conn.execute("""INSERT INTO claims_837 (claim_837_key, bht_created, patient_control_number, payer_name, payer_id,
                          subscriber_id, service_date, prior_auth, frequency_code, line_count) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                       (key, bht, pcn, payer, payer_id, sub, lines[0][3], prior_auth, freq, len(lines)))
    for n, (code, mods, units, dos) in enumerate(lines, 1):
        store.conn.execute("""INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code,
                              modifiers, charge_cents, units, service_date) VALUES (?,?,?,?,?,?,?,?,?)""",
                           (f"{key}-{n}", key, pcn, n, code, mods, 10000, units, dos))
    store.conn.commit()


def test_c18_a_part_billed_after_the_global_was_answered_is_not_owed(store):
    """C18: Cigna adjudicated 88305 x2 as the whole service (allowed $208.26, all on the deductible) on one bill; the
    practice then billed 88305-TC x2 on a new bill, which EMA shows denied. That part is not owed: done, the global's 835
    line its proof. A part billed beside a global the payer never adjudicated (nothing allowed) stays listed."""
    _tables_837(store)
    svc_day = TS.S
    TS.remit(store, trace=F.check_no(1), paid_on="2026-03-20", payer="CIGNA", claims=[
        {"pcn": F.claim_id(2), "patient_id": "M-TEST-1", "lines": [TS.ln("88305", 380, 0, [("PR", "1", 208.26), ("CO", "45", 171.74)],
                                                                         allowed=208.26, units=2)]}])
    _send837(store, "K1", F.claim_id(1), "2026-04-15", [("88305", "TC", 2, svc_day)])
    TS.item(store, signal="EMA_DENIED", category="denial", procedure_code="88305", billed_code="88305", carc=None,
            patient_control_number=F.claim_id(1), payment_date="2026-04-30", charge_cents=10916, expected_cents=10916,
            shortfall_cents=10916, payer_group="Cigna", payer_name="CIGNA", line_key=None, claim_key=None, transaction_key=None,
            source="ema")
    st = TS.state(store, today="2026-06-01")
    assert (st["work_state"], st["rule"]) == ("done", "global_answered"), st["state_basis"]
    assert "88305" in st["state_basis"] and st["proof"]["source"] == "835"
    # a remittance that dates the claim, not its line: the claim's date is the line's
    store.conn.execute("UPDATE lines SET service_date=NULL")
    store.conn.commit()
    assert TS.state(store, today="2026-06-01")["rule"] == "global_answered"
    # the control: the earlier bill's line was itself a part (26), not the whole service
    store.conn.execute("UPDATE lines SET modifiers='26'")
    store.conn.commit()
    st = TS.state(store, today="2026-06-01")
    assert st["rule"] != "global_answered", st["state_basis"]


@pytest.mark.parametrize("taken_allowed", [None, -38.41, -39.19], ids=["no_allowed_amount", "less_the_sequestration", "the_same"])
@pytest.mark.parametrize("units", [1, 2])
def test_c18_a_global_the_payer_paid_and_took_back_answers_no_part(store, taken_allowed, units):
    """A Medicare Advantage plan paid the whole service on one claim ($39.19 allowed, $38.41 paid after the 2 percent
    sequestration), took that back, and denied the 26 billed again on a new claim (CO-234). Nothing stands of the whole
    service, so the part is owed and stays listed, whatever the payer wrote as allowed on its reversal: nothing, what it
    had paid (78 cents less than its answer allowed), or the same amount. Paid again since, the whole service answers the
    part: done."""
    share = [("CO", "45", 25.81), ("CO", "253", 0.78)]
    whole = {"pcn": F.claim_id(2), "patient_id": "M-TEST-1"}
    paid = [TS.ln("88305", 65, 38.41, share, allowed=39.19, units=units)]
    TS.remit(store, trace=F.check_no(1), paid_on="2026-03-20", payer="CIGNA", claims=[dict(whole, lines=paid)])
    TS.remit(store, trace=F.check_no(2), paid_on="2026-04-02", payer="CIGNA", claims=[dict(whole, status="22", lines=[
        TS.ln("88305", -65, -38.41, [(g, r, -a) for g, r, a in share], allowed=taken_allowed, units=units)])])
    tk = TS.remit(store, trace=F.check_no(3), paid_on="2026-04-30", payer="CIGNA", claims=[
        {"pcn": F.claim_id(1), "patient_id": "M-TEST-1", "lines": [TS.ln("88305", 34, 0, [("CO", "234", 34.0)], mods="26", units=units)]}])
    TS.item(store, signal="PROCEDURE_BUNDLED", category="bundling", carc="234", procedure_code="88305", billed_code="88305",
            modifiers="26", line_key=TS.line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk,
            patient_control_number=F.claim_id(1), payment_date="2026-04-30", payer_name="CIGNA", payer_group="Cigna",
            charge_cents=3400, expected_cents=2000, shortfall_cents=2000)
    st = TS.state(store, today="2026-06-01")
    assert st["work_state"] == "work_now" and st["rule"] != "global_answered", (st["rule"], st["state_basis"])
    TS.remit(store, trace=F.check_no(4), paid_on="2026-05-10", payer="CIGNA", claims=[dict(whole, lines=paid)])
    st = TS.state(store, today="2026-06-01")
    assert (st["work_state"], st["rule"]) == ("done", "global_answered"), (st["rule"], st["state_basis"])


@pytest.mark.parametrize("taken_allowed", [None, 0, -9604], ids=["no_allowed_amount", "zero", "two_percent_less"])
def test_c18b_a_reversal_that_does_not_repeat_the_allowed_amount_takes_the_answer_back(store, taken_allowed):
    """The same reversal on the other side: the whole service's own first answer, taken back by a reversal that names no
    allowed amount, none of it, or 2 percent less, leaves nothing standing, so the whole service billed again in its two
    parts is done and both parts stay listed. A part paid and taken back the same way is followed by no answer: with its
    item gone, the whole service's denial stays listed."""
    def reversals(allowed, like):
        store.conn.execute("""UPDATE lines SET allowed_cents = ? WHERE claim_status_code = '22' AND COALESCE(modifiers, '') = ?""",
                           (allowed, like))
        store.conn.commit()
    _parts_world(store, first_paid=True, part_signal="PROCEDURE_BUNDLED")
    reversals(taken_allowed, "")
    whole = TS.state(store, today=_on(113))
    assert (whole["work_state"], whole["rule"]) == ("done", "billed_in_parts"), (whole["rule"], whole["state_basis"])
    for fid in ("P26I", "PTCI"):
        st = TS.state(store, fid=fid, today=_on(113))
        assert st["work_state"] == "work_now", (fid, st["rule"], st["state_basis"])
    # the TC paid $40 on its own claim and taken back, its item closed: nothing follows the TC
    pcn = {"pcn": F.claim_id(3), "patient_id": "M-TEST-1"}
    TS.remit(store, trace=F.check_no(31), paid_on=_on(60), payer="ANTHEM TEST", claims=[
        dict(pcn, lines=[TS.ln("88305", 80, 40, [("CO", "45", 40.0)], allowed=40.0, mods="TC")])])
    store.conn.execute("UPDATE findings SET status = 'resolved' WHERE finding_id = 'PTCI'")
    store.conn.commit()
    assert TS.state(store, today=_on(113))["rule"] == "billed_in_parts"         # (the TC's payment follows it)
    TS.remit(store, trace=F.check_no(32), paid_on=_on(70), payer="ANTHEM TEST", claims=[
        dict(pcn, status="22", lines=[TS.ln("88305", -80, -40, [("CO", "45", -40.0)], allowed=-40.0, mods="TC")])])
    reversals(taken_allowed and -3920, "TC")
    st = TS.state(store, today=_on(113))
    assert st["work_state"] == "work_now" and st["rule"] != "billed_in_parts", (st["rule"], st["state_basis"])


# ============================================================================================ K9: post-op visits
def _postop_world(s, tmp_path, *, resend: bool, same_day_procedure: bool = False, mods: str = ""):
    m = "W6666600"
    claims = [clp("CB0066666C017", m, svc("10060", "118.84", "95.00", "95.00", "CAS*CO*45*23.84~", dos="20260301"), dos="20260301",
                  paid="95.00"),
              clp("CB0166666C017", m, svc("99214", "127.80", "0.00", None, "CAS*CO*97*127.80~LQ*HE*M144~", dos="20260304", mods=mods),
                  dos="20260304")]
    if same_day_procedure:
        claims.append(clp("CB0266666C017", m, svc("11102", "150.00", "90.00", "90.00", "CAS*CO*45*60.00~", dos="20260304"),
                          dos="20260304", paid="90.00"))
    _remits(s, tmp_path, claims, "20260320", payer="ANTHEM", payer_id="00660")
    if resend:
        _remits(s, tmp_path, [clp("CB0366666C017", m, svc("99214", "127.80", "0.00", None, "CAS*CO*97*127.80~LQ*HE*M144~",
                                                         dos="20260304", mods="24"), dos="20260304")],
                "20260501", payer="ANTHEM", payer_id="00660")


@pytest.mark.parametrize("kind", KINDS)
def test_k9_a_visit_inside_the_same_clinicians_global_period_is_a_post_op_visit(tmp_path, kind):
    """99214 with no modifier, alone on its claim, denied CO-97 M144, three days after the same clinician's 10060 (a
    10-day global): a post-op visit, never 'add modifier 25'. Its next step says 24 only if the note shows an unrelated
    problem. It stays listed while nobody sent it with 24."""
    s = _store(tmp_path, kind)
    _postop_world(s, tmp_path, resend=False)
    rows = run(s, today="2026-04-01")
    em = [r for r in by_signal(rows, "EM_BUNDLED_NO_MODIFIER") if r["procedure_code"] == "99214"]
    assert len(em) == 1, [r["signal"] for r in rows.values()]
    e = ev(em[0])
    assert e["postop"]["procedure"] == "10060" and e["postop"]["global_days"] == 10 and "resend_24" not in e["postop"]
    assert "post-op" in em[0]["title"] and "modifier 25" not in em[0]["title"]
    st = states.state_of(s.conn, em[0], today="2026-04-01")
    assert st["work_state"] == "work_now", st["state_basis"]
    from remitwatch import story
    words = story._corrected_change(em[0], states.facts_of(s.conn, [em[0]], today="2026-04-01")[em[0]["finding_id"]])
    assert "24" in words and "unrelated" in words and "Add modifier 25" not in words
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_k9_its_resend_with_24_denied_again_is_done_as_included_in_the_global_period(tmp_path, kind):
    """The practice sent the visit again with 24 and Anthem denied it again (CO-97 M144): included in the surgery's
    payment, done (it was listed at $108.63 as 'add modifier 25'), the procedure and the second denial its proof."""
    s = _store(tmp_path, kind)
    _postop_world(s, tmp_path, resend=True)
    rows = run(s, today="2026-06-01")
    em = [r for r in by_signal(rows, "EM_BUNDLED_NO_MODIFIER") if r["procedure_code"] == "99214"]
    assert len(em) == 1
    assert ev(em[0])["postop"]["resend_24"]["reasons"]
    st = states.state_of(s.conn, em[0], today="2026-06-01")
    assert (st["work_state"], st["rule"]) == ("done", "included_in_global"), st["state_basis"]
    assert len(st["evidence"]) == 2 and "10060" in st["state_basis"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_k9_a_procedure_the_same_day_or_a_visit_with_24_is_left_as_it_was(tmp_path, kind):
    """The RIGHT checks: a procedure the same day on another claim makes it the same-day visit's question (25), and a
    visit billed with 24 keeps its own signal (EM_BUNDLED_MOD24): neither is read as a post-op visit."""
    s = _store(tmp_path, kind)
    _postop_world(s, tmp_path, resend=False, same_day_procedure=True)
    rows = run(s, today="2026-04-01")
    em = [r for r in rows.values() if r["procedure_code"] == "99214" and r["signal"].startswith("EM_BUNDLED")]
    assert len(em) == 1 and "postop" not in ev(em[0]) and "modifier 25" in em[0]["title"], em
    s.close()
    t2 = tmp_path / "b"
    t2.mkdir()
    s = _store(t2, kind)
    _postop_world(s, t2, resend=False, mods="24")
    rows = run(s, today="2026-04-01")
    em = [r for r in rows.values() if r["procedure_code"] == "99214" and r["signal"].startswith("EM_BUNDLED")]
    assert len(em) == 1 and em[0]["signal"] == "EM_BUNDLED_MOD24" and "postop" not in ev(em[0]), em
    s.close()


# ============================================================================== K14, K17, K19, K20: read the answer right
def _visits(start: int, n: int, code: str, charge: str, allowed: str, mods: str = "", extra: str = "", payer_dos: str = "20260401"):
    co = f"{float(charge) - float(allowed):.2f}"
    return [claim(start + i, svc(code, charge, allowed, allowed, f"CAS*CO*45*{co}~", mods=mods) + extra, dos=payer_dos)
            for i in range(n)]


@pytest.mark.parametrize("kind", KINDS)
def test_k14_a_payers_routine_half_rate_for_a_visit_with_25_is_one_owners_question(tmp_path, kind):
    """A payer allows 99214-25 billed with 17000 at exactly half its own rate ($54.32 against $108.63) on 5 of the 7 such
    visits: one EM25_REDUCTION_POLICY item for the owner (owner's work), with every line, never five one-off
    underpayments. Another payer that did it once in eight has no such question (its line takes the usual rules)."""
    s = _store(tmp_path, kind)
    proc = svc("17000", "61.33", "40.00", "40.00", "CAS*CO*45*21.33~")
    base = _visits(300, 25, "99214", "150.00", "108.63")
    cut = [claim(400 + i, svc("99214", "150.00", "54.32", "54.32", "CAS*CO*45*95.68~", mods="25") + proc) for i in range(5)]
    full = [claim(500 + i, svc("99214", "150.00", "108.63", "108.63", "CAS*CO*45*41.37~", mods="25") + proc) for i in range(2)]
    _remits(s, tmp_path, base + cut + full, "20260515", payer="AMBETTER", payer_id="68069")
    base2 = _visits(600, 25, "99214", "150.00", "108.63")
    once = [claim(700, svc("99214", "150.00", "54.32", "54.32", "CAS*CO*45*95.68~", mods="25") + proc)]
    full2 = [claim(710 + i, svc("99214", "150.00", "108.63", "108.63", "CAS*CO*45*41.37~", mods="25") + proc) for i in range(7)]
    _remits(s, tmp_path, base2 + once + full2, "20260515", payer="AETNA", payer_id="60054")
    rows = run(s)
    pol = by_signal(rows, "EM25_REDUCTION_POLICY")
    assert len(pol) == 1 and ev(pol[0])["lines"] == 5 and pol[0]["category"] == "contract", pol
    assert pol[0]["shortfall_cents"] == 5 * (10863 - 5432)
    assert not [r for r in by_signal(rows, "UNDERPAID_VS_OWN_RATE") if r["payer_group"] == pol[0]["payer_group"]]
    assert "EM25_REDUCTION_POLICY" in detect.OWNER_WORK_SIGNALS and "EM25_REDUCTION_POLICY" in states.CONTRACT
    st = states.state_of(s.conn, pol[0], today="2026-06-01")
    assert (st["work_state"], st["rule"]) == ("work_now", "owner_decision"), st["state_basis"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_k14_the_payers_cut_is_weighed_code_by_code(tmp_path, kind):
    """Ambetter's shape: it halves 99214-25 beside a minor procedure on 4 of 7 visits, and pays 99203-25 beside one in full
    on 30 (its 99203 rate read from another schedule): pooled, the cut is 4 of 37 and looks like chance; code by code it
    is the payer's routine for 99214, one owner's question. The 99203 visits are no part of it."""
    s = _store(tmp_path, kind)
    proc = svc("17000", "61.33", "40.00", "40.00", "CAS*CO*45*21.33~")
    base = _visits(300, 25, "99214", "150.00", "108.63") + _visits(330, 25, "99203", "120.00", "94.00")
    cut = [claim(400 + i, svc("99214", "150.00", "54.32", "54.32", "CAS*CO*45*95.68~", mods="25") + proc) for i in range(4)]
    full = [claim(500 + i, svc("99214", "150.00", "108.63", "108.63", "CAS*CO*45*41.37~", mods="25") + proc) for i in range(3)]
    other = [claim(600 + i, svc("99203", "120.00", "94.00", "94.00", "CAS*CO*45*26.00~", mods="25") + proc) for i in range(30)]
    _remits(s, tmp_path, base + cut + full + other, "20260515", payer="AMBETTER", payer_id="68069")
    rows = run(s)
    pol = by_signal(rows, "EM25_REDUCTION_POLICY")
    assert len(pol) == 1 and ev(pol[0])["codes"] == ["99214"], [ev(p) for p in pol]
    assert ev(pol[0])["halved_of_visits_by_code"] == {"99214": [4, 7]} and pol[0]["shortfall_cents"] == 4 * (10863 - 5432)
    assert not [r for r in by_signal(rows, "UNDERPAID_VS_OWN_RATE") if r["procedure_code"] == "99214"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_k14_a_one_off_a_person_already_worked_stays_theirs_never_folded_into_the_owners_question(tmp_path, kind, monkeypatch):
    """Five 99214-25 lines beside 17000 at half the payer's $108.63 were one-off underpayments before the K14 rule, and a
    biller appealed one of them. With the rule, the other four are the owner's question; the appealed one keeps its own
    item, its status and its place on the lists (a person's decision is never overwritten by an automatic one), and the
    owner's item neither carries its dollars nor lists its claim. It still counts as one of the payer's halved visits."""
    s = _store(tmp_path, kind)
    proc = svc("17000", "61.33", "40.00", "40.00", "CAS*CO*45*21.33~")
    base = _visits(300, 25, "99214", "150.00", "108.63")
    amts = ["54.32", "54.10", "54.50", "54.00", "54.70"]              # about half, never one routine amount (that is SECOND_RATE)
    cut = [claim(400 + i, svc("99214", "150.00", a, a, f"CAS*CO*45*{150 - float(a):.2f}~", mods="25") + proc) for i, a in enumerate(amts)]
    full = [claim(500 + i, svc("99214", "150.00", "108.63", "108.63", "CAS*CO*45*41.37~", mods="25") + proc) for i in range(2)]
    _remits(s, tmp_path, base + cut + full, "20260515", payer="AMBETTER", payer_id="68069")
    monkeypatch.setattr(stakes, "em25_hold", lambda *a, **k: False)        # the rules before K14: five one-offs
    before = [r for r in by_signal(run(s, "r1", today="2026-06-01"), "UNDERPAID_VS_OWN_RATE") if r["procedure_code"] == "99214"]
    monkeypatch.undo()
    assert len(before) == 5, before
    worked = sorted(before, key=lambda r: r["patient_control_number"])[0]
    s.conn.execute("UPDATE findings SET status='appealed', appealed_at='2026-05-20T10:00:00', status_changed_at='2026-05-20T10:00:00' "
                   "WHERE finding_id=?", (worked["finding_id"],))
    s.conn.commit()
    rows = run(s, "r2", today="2026-06-02")
    mine = rows.get(worked["finding_id"])
    assert mine is not None and (mine["signal"], mine["status"]) == ("UNDERPAID_VS_OWN_RATE", "appealed"), \
        tuple(s.conn.execute("SELECT signal, status, stale FROM findings WHERE finding_id=?", (worked["finding_id"],)).fetchone() or ())
    pol = by_signal(rows, "EM25_REDUCTION_POLICY")
    assert len(pol) == 1 and ev(pol[0])["listed_lines"] == 4 and ev(pol[0])["lines"] == 5, [ev(p) for p in pol]
    # the claim of 400 ($54.32) is the appealed one: the owner's item holds the other four gaps only
    assert pol[0]["shortfall_cents"] == sum(10863 - int(round(float(a) * 100)) for a in amts[1:]), pol[0]["shortfall_cents"]
    assert worked["line_key"] not in ev(pol[0])["line_keys"]
    assert ev(pol[0])["lines_worked_apart"] == 1 and "already working" in ev(pol[0])["note"]
    others = [r for r in by_signal(rows, "UNDERPAID_VS_OWN_RATE") if r["procedure_code"] == "99214"]
    assert [r["finding_id"] for r in others] == [worked["finding_id"]]        # the four others are the owner's question
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_k17_an_authorization_denial_on_a_line_allowed_at_nearly_nothing_is_a_denial(tmp_path, kind):
    """G6001 allowed $0.98 with CO-197 $152.00 (no authorization): an authorization denial, sized and dated as one, under
    the id the line had; never a $144 rate shortfall (UNDERPAID_VS_OWN_RATE)."""
    s = _store(tmp_path, kind)
    base = _visits(800, 25, "G6001", "152.98", "145.33")
    item = [claim(900, svc("G6001", "152.98", "0.76", "0.98", "CAS*CO*197*152.00~CAS*CO*253*0.22~", mods="59"))]
    _remits(s, tmp_path, base + item, "20260515", payer="HUMANA", payer_id="61101")
    rows = run(s)
    lk = [r for r in rows.values() if (r["patient_control_number"] or "").startswith("CB0000900")]
    assert len(lk) == 1 and lk[0]["signal"] == "DENIED_AUTH" and lk[0]["carc"] == "197", lk
    assert lk[0]["finding_id"] == _fid("UNDERPAID_VS_OWN_RATE", lk[0]["line_key"])
    assert not [r for r in by_signal(rows, "UNDERPAID_VS_OWN_RATE") if r["procedure_code"] == "G6001"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_k17_a_line_the_payer_priced_with_a_late_authorization_cut_keeps_the_rate_rules(tmp_path, kind):
    """G6001 allowed $102.00 of its $145.33 with CO-210 (authorization late) for the rest: the payer priced the line, it
    did not deny it. It is never an authorization denial a line (seven such lines at one amount are the payer's routine
    amount, the owner's question); alone, its shortfall is the rate rules' one-off."""
    s = _store(tmp_path, kind)
    base = _visits(800, 25, "G6001", "152.98", "145.33")
    item = [claim(901, svc("G6001", "152.98", "102.00", "102.00", "CAS*CO*210*50.98~", mods="59"))]
    _remits(s, tmp_path, base + item, "20260515", payer="HUMANA", payer_id="61101")
    rows = run(s)
    lk = [r for r in rows.values() if (r["patient_control_number"] or "").startswith("CB0000901")]
    assert lk and all(r["signal"] != "DENIED_AUTH" for r in lk), [(r["signal"], r["title"]) for r in lk]
    assert [r["signal"] for r in lk] == ["UNDERPAID_VS_OWN_RATE"] and lk[0]["shortfall_cents"] == 14533 - 10200
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_k19_co16_n657_on_a_visit_with_24_or_57_is_a_modifier_question(tmp_path, kind):
    """99214-24,57 beside a 14040 repair, denied CO-16 N657 ('bill with the appropriate code'): a corrected claim with the
    right modifier and the note, never a level appeal; still listed, under the id it had. N657 on a visit with no 24 or
    57 is still the level denial."""
    s = _store(tmp_path, kind)
    base = _visits(1000, 25, "99214", "150.00", "108.63")
    item = [claim(1100, svc("99214", "150.00", "0.00", None, "CAS*CO*16*150.00~LQ*HE*N657~", mods="24:57")
                  + svc("14040", "900.00", "600.00", "600.00", "CAS*CO*45*300.00~")),
            claim(1101, svc("99214", "150.00", "0.00", None, "CAS*CO*16*150.00~LQ*HE*N657~"))]
    _remits(s, tmp_path, base + item, "20260515", payer="ANTHEM", payer_id="00660")
    rows = run(s)
    a = [r for r in rows.values() if (r["patient_control_number"] or "").startswith("CB0001100") and r["procedure_code"] == "99214"]
    b = [r for r in rows.values() if (r["patient_control_number"] or "").startswith("CB0001101")]
    assert len(a) == 1 and a[0]["signal"] == "DENIED_MISSING_MODIFIER" and a[0]["actionable"] == "correct_and_resubmit", a
    assert a[0]["finding_id"] == _fid("DOWNCODE_LEVEL_DENIED", a[0]["line_key"])
    assert len(b) == 1 and b[0]["signal"] == "DOWNCODE_LEVEL_DENIED", b
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_k19_a_modifier_question_the_payer_priced_on_its_answer_is_worth_that_price(tmp_path, kind):
    """99214-24 beside a repair, answered CO-45 $45.00 and CO-16 N657 for the rest ($105.00): the payer priced the visit
    at $105.00 on that answer. The modifier question is worth that price in the list, as the drawer reads it, never the
    payer's usual $108.63 above it (the review of 11 Dec 2026: the two disagreed on this path)."""
    s = _store(tmp_path, kind)
    base = _visits(1000, 25, "99214", "150.00", "108.63")
    item = [claim(1102, svc("99214", "150.00", "0.00", None, "CAS*CO*45*45.00~CAS*CO*16*105.00~LQ*HE*N657~", mods="24")
                  + svc("14040", "900.00", "600.00", "600.00", "CAS*CO*45*300.00~"))]
    _remits(s, tmp_path, base + item, "20260515", payer="ANTHEM", payer_id="00660")
    rows = run(s, today="2026-06-15")
    a = [r for r in rows.values() if (r["patient_control_number"] or "").startswith("CB0001102") and r["procedure_code"] == "99214"]
    assert [(r["signal"], r["expected_cents"], r["shortfall_cents"]) for r in a] == [("DENIED_MISSING_MODIFIER", 10500, 10500)], \
        [(r["signal"], r["expected_cents"], r["shortfall_cents"]) for r in a]
    from remitwatch import story
    assert story.explain(s.conn, a[0]["finding_id"], today="2026-06-15")["next_step"]["expected_cents"] == 10500
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_k20_nothing_allowed_on_an_hmo_product_is_the_owners_contract_question(tmp_path, kind):
    """An HMO line (claim filing indicator HM): 99204 billed, 99203 shown, nothing allowed, nothing paid, nothing on the
    patient, CO-45 for the whole $293.16: capitation or another arrangement, the owner's question (HMO_ZERO_ALLOWED,
    owner's work), never a $142 downcode. The same answer on a PPO line is still a downcode."""
    s = _store(tmp_path, kind)
    base = _visits(1200, 25, "99203", "200.00", "120.00")
    item = [claim(1300, svc("99203", "293.16", "0.00", None, "CAS*CO*45*293.16~", orig="99204"), cfi="HM"),
            claim(1301, svc("99203", "293.16", "120.00", "120.00", "CAS*CO*45*173.16~", orig="99204"))]
    _remits(s, tmp_path, base + item, "20260515", payer="AMBETTER", payer_id="68069")
    rows = run(s)
    hmo = [r for r in rows.values() if (r["patient_control_number"] or "").startswith("CB0001300")]
    ppo = [r for r in rows.values() if (r["patient_control_number"] or "").startswith("CB0001301")]
    assert len(hmo) == 1 and hmo[0]["signal"] == "HMO_ZERO_ALLOWED" and hmo[0]["category"] == "contract", hmo
    assert hmo[0]["finding_id"] == _fid("DOWNCODE_SVC06", hmo[0]["line_key"])
    assert "HMO_ZERO_ALLOWED" in detect.OWNER_WORK_SIGNALS
    assert len(ppo) == 1 and ppo[0]["signal"] == "DOWNCODE_SVC06", ppo
    s.close()


# ============================================================================ A, N: the owner's own questions
@pytest.mark.parametrize("kind", KINDS)
def test_a_g2211_is_the_owners_line_and_counts_only_real_denials(tmp_path, kind):
    """A payer denied G2211 on 26 visits (CO-234) and put it on the deductible on 10 others (allowed, PR-1): one
    G2211_DENIED item, the owner's work, counting 26 denied and 10 covered (the PR-1 lines are no denials)."""
    s = _store(tmp_path, kind)
    den = [claim(1400 + i, svc("G2211", "16.68", "0.00", None, "CAS*CO*234*16.68~")) for i in range(26)]
    ded = [claim(1500 + i, svc("G2211", "16.68", "0.00", "15.00", "CAS*PR*1*15.00~CAS*CO*45*1.68~")) for i in range(10)]
    _remits(s, tmp_path, den + ded, "20260515", payer="HUMANA", payer_id="61101")
    rows = run(s)
    g = by_signal(rows, "G2211_DENIED")
    assert len(g) == 1, g
    e = ev(g[0])
    assert (e["zero"], e["paid"]) == (26, 10), e
    assert "G2211_DENIED" in detect.OWNER_WORK_SIGNALS
    # it carries no amount: its page says "At stake: Not known", as its row does, never $0.00 (31 Dec 2026)
    assert g[0]["shortfall_cents"] is None and story.next_step(s.conn, g[0]["finding_id"])["expected_cents"] is None
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_n_an_enrollment_denial_is_the_owners_question_and_keeps_its_id(tmp_path, kind, monkeypatch):
    """CO-147 with M16 (no contracted rate loaded for the clinician) and CO-185 with N767 (not enrolled in the member's
    Medicaid state program): the owner's credentialing questions (DENIED_ENROLLMENT, owner's work), with the same ids as
    before, so every person's work stays with them. CO-147 without M16 stays the billers' DENIED_PROVIDER."""
    s = _store(tmp_path, kind)
    items = [claim(1600, svc("99214", "150.00", "0.00", None, "CAS*CO*147*150.00~LQ*HE*M16~")),
             claim(1601, svc("11102", "150.00", "0.00", None, "CAS*CO*185*150.00~LQ*HE*N767~")),
             claim(1602, svc("17003", "50.00", "0.00", None, "CAS*CO*147*50.00~"))]
    _remits(s, tmp_path, _visits(1700, 25, "99214", "150.00", "108.63") + items, "20260515", payer="CIGNA", payer_id="62308")
    monkeypatch.setattr(stakes, "after_rules", lambda det: 0)
    before = run(s, run_id="r0")
    monkeypatch.undo()
    after = run(s, run_id="r1")
    mine = {(r["patient_control_number"] or "")[:9]: r for r in after.values() if (r["patient_control_number"] or "")[:9] in ("CB0001600", "CB0001601", "CB0001602")}
    assert mine["CB0001600"]["signal"] == "DENIED_ENROLLMENT" and mine["CB0001601"]["signal"] == "DENIED_ENROLLMENT", mine
    assert mine["CB0001602"]["signal"] == "DENIED_PROVIDER"
    for k, r in mine.items():
        assert r["finding_id"] in before, k                # the id it had
    assert "DENIED_ENROLLMENT" in detect.OWNER_WORK_SIGNALS
    st = states.state_of(s.conn, mine["CB0001600"], today="2026-06-01")
    assert st["work_state"] == "work_now" and states.route_of(states.facts_of(s.conn, [mine["CB0001600"]], today="2026-06-01")[
        mine["CB0001600"]["finding_id"]], st) == "decide"
    s.close()


def test_n_the_enrollment_reasons_are_the_owners_list():
    assert stakes.enrollment_reason("208", None) and stakes.enrollment_reason("B7", "N570") and stakes.enrollment_reason("96", "N198,N570")
    assert stakes.enrollment_reason("185", "N767") and stakes.enrollment_reason("147", "M16,N290")
    assert not stakes.enrollment_reason("B7", None) and not stakes.enrollment_reason("185", None)
    assert not stakes.enrollment_reason("147", "N290") and not stakes.enrollment_reason(None, None) and not stakes.enrollment_reason("", "")


@pytest.mark.parametrize("kind", KINDS)
def test_n_a_whole_claim_enrollment_denial_is_followed_on_every_later_run(tmp_path, kind):
    """A whole claim Cigna denied for the clinician's NPI (CO-208, $110.00 of 99213) is the owner's DENIED_ENROLLMENT under
    the whole claim's id. The next run still knows it as a whole-claim denial listed before (and worked, once a person
    works it). The enrollment fixed, the bill is sent again and paid $80.00: that run closes the item by the payment (done,
    $80.00 recovered, the rule named), as it closes any whole-claim denial listed before; it never vanishes."""
    from tests.review3.r3helpers import clm, sv
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, _visits(1800, 25, "99213", "110.00", "80.00"), "20260301", payer="CIGNA", payer_id="62308")
    bill = "CB0001900"
    _remits(s, tmp_path, [clm(f"{bill}C018", "4", "110.00", "0.00", sv("99213", "110.00", "0.00", 1, "CAS*CO*208*110.00~"),
                              payer_ctl="CG1")], "20260511", payer="CIGNA", payer_id="62308")
    rows = run(s, "r1", today="2026-06-01")
    mine = [r for r in rows.values() if (r["patient_control_number"] or "").startswith(bill)]
    assert [(r["signal"], r["line_key"], r["work_state"]) for r in mine] == [("DENIED_ENROLLMENT", None, "work_now")], mine
    fid, ck = mine[0]["finding_id"], mine[0]["claim_key"]
    assert fid == _fid("CLAIM_DENIED_UNPAID", ck)                           # the whole claim's id, kept
    assert Detector(s, run_id="probe", today="2026-06-02").prev_claims[ck]["worked"] is False
    s.conn.execute("UPDATE findings SET status='in_progress', status_changed_at='2026-06-02T10:00:00' WHERE finding_id=?", (fid,))
    s.conn.commit()
    assert Detector(s, run_id="probe", today="2026-06-02").prev_claims[ck]["worked"] is True
    _remits(s, tmp_path, [clm(f"{bill}C019", "1", "110.00", "80.00", sv("99213", "110.00", "80.00", 1, "CAS*CO*45*30.00~", allowed="80.00"),
                              payer_ctl="CG2")], "20260601", payer="CIGNA", payer_id="62308")
    run(s, "r2", today="2026-06-15")
    got = s.conn.execute("SELECT signal, work_state, state_rule, recovered_cents, COALESCE(stale,0) FROM findings WHERE finding_id=?",
                         (fid,)).fetchone()
    assert got is not None and tuple(got) == ("DENIED_ENROLLMENT", "done", "auto_closed", 8000, 0), tuple(got) if got else "no row"
    s.close()


# ======================================================================================== C, C14: nothing at stake
def test_c_a_token_charge_with_no_rate_is_nothing_at_stake_under_the_owners_floor(store):
    """J2327 at $0.01 a unit, $1.50 for 150 units, denied CO-197, no amount any rate gives it: accepted as nothing at
    stake (it was listed at $0). A line of $30 is still worked; with the owner's floor lowered to $1 the $1.50 line is
    worked again; a $0 line and a $0.01 99024 are nothing too. A person's own status always wins."""
    tk = TS.denied(store, code="J2327", charge_=1.50, reason=("CO", "197"))
    TS.item(store, signal="DENIED_AUTH", procedure_code="J2327", billed_code="J2327", charge_cents=150, expected_cents=None,
            shortfall_cents=0, line_key=TS.line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk)
    # the owner's decision (2 Dec 2026): no dollar floor; a line with money charged is listed until the owner sets a floor
    assert TS.state(store)["rule"] != "nothing_at_stake"
    stakes.record_floor(store.conn, {"cents": 500, "actor": "The Owner", "at": "2026-12-02T09:00:00+00:00"})
    store.conn.commit()
    st = TS.state(store)
    assert (st["work_state"], st["rule"]) == ("accepted", "nothing_at_stake"), st["state_basis"]
    assert "$1.50" in st["state_basis"] and "$5.00" in st["state_basis"] and st["evidence"]
    stakes.record_floor(store.conn, {"cents": 100, "actor": "The Owner", "at": "2026-12-02T10:00:00+00:00"})
    store.conn.commit()
    assert TS.state(store)["rule"] != "nothing_at_stake"
    stakes.record_floor(store.conn, {"cents": 500, "actor": "The Owner", "at": "2026-12-02T11:00:00+00:00"})
    store.conn.commit()
    assert TS.state(store)["rule"] == "nothing_at_stake"
    for charge, exp, want in ((3000, None, False), (0, None, True), (1, None, True), (150, 120, False)):
        store.conn.execute("UPDATE findings SET charge_cents=?, expected_cents=?", (charge, exp))
        store.conn.commit()
        assert (TS.state(store)["rule"] == "nothing_at_stake") is want, (charge, exp)
    TS.event(store, "F1", "manual", at="2026-04-10T10:00:00+00:00", frm="open", to="appealed")
    store.conn.execute("UPDATE findings SET status='appealed', charge_cents=150, expected_cents=NULL")
    store.conn.commit()
    assert TS.state(store)["rule"] != "nothing_at_stake"
    rec = stakes.floor_record(store.conn)
    assert rec["cents"] == 500 and len(rec["history"]) == 3 and rec["by"] == "The Owner"


def test_c_with_no_floor_only_a_line_charged_nothing_has_nothing_at_stake(store):
    """The owner's decision (2 Dec 2026): no dollar floor. A line charged a cent or more is listed whatever its size; a line
    charged $0.00 that no payer's rate gives an amount has nothing at stake and is accepted, named (99024, the post-op visit
    no payer pays, is nothing at stake by its code, whatever its token charge)."""
    tk = TS.denied(store, code="J2327", charge_=0.01, reason=("CO", "197"))
    TS.item(store, signal="DENIED_AUTH", procedure_code="J2327", billed_code="J2327", charge_cents=1, expected_cents=None,
            shortfall_cents=0, line_key=TS.line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk)
    assert stakes.floor_record(store.conn)["cents"] == 0
    assert TS.state(store)["rule"] != "nothing_at_stake"
    store.conn.execute("UPDATE findings SET charge_cents=0")
    store.conn.commit()
    st = TS.state(store)
    assert (st["work_state"], st["rule"]) == ("accepted", "nothing_at_stake"), st["state_basis"]
    assert "charged $0.00" in st["state_basis"] and "floor" not in st["state_basis"], st["state_basis"]


def test_c_the_floor_refuses_what_is_no_floor(store):
    for bad in (-1, 10001, "5", None, True, 2.5):
        stakes.record_floor(store.conn, {"cents": bad, "actor": "x", "at": "2026-12-02T10:00:00+00:00"})
    assert stakes.floor_record(store.conn)["default"] is True


from tests.test_skin_subs import XHR, site, site_world  # noqa: E402,F401  (site: the server and the serverless site)


def test_c_the_owners_floor_is_shown_set_by_the_owner_alone_and_kept_with_who_and_when_on_both_hosts(site, monkeypatch):
    """The Write-off policy page carries the owner's floor (none by default) with what it holds; only the owner changes it,
    in whole cents from $0 to $100, kept with who and when; on the serverless site the change goes through the journal and
    the next run applies it (actions.apply, kind owner_floor), on a server it is recorded at once for the next run."""
    import json as _json
    from remitwatch import actions
    fl = site.c.get("/api/ema/policy").json()["floor"]
    assert fl["cents"] == 0 and fl["default"] is True and fl["items"] == 0 and "no floor" in fl["words"], fl["words"]
    monkeypatch.setattr(site.api, "OWNER_PASSWORD", "owner-pass-for-tests-2026")
    owner = dict(XHR, **{"X-Owner-Password": "owner-pass-for-tests-2026"})
    assert site.c.post("/api/ema/policy/floor", json={"cents": 1000}, headers=XHR).status_code == 403
    for bad in (-1, 10001, "500", 2.5, True, None):
        assert site.c.post("/api/ema/policy/floor", json={"cents": bad}, headers=owner).status_code == 400, bad
    r = site.c.post("/api/ema/policy/floor", json={"cents": 1000, "name": "Owner Test"}, headers=owner)
    assert r.status_code == 200, r.text
    assert r.json()["cents"] == 1000 and r.json()["applies"] == "next run" and "Owner Test" in r.json()["by"]
    if site.mode == "serverless":
        st_dir = os.path.join(str(site.tmp), "state", "actions")
        acts = [_json.load(open(os.path.join(st_dir, n))) for n in os.listdir(st_dir)]
        mine = [a for a in acts if a.get("kind") == "owner_floor"]
        assert len(mine) == 1 and mine[0]["cents"] == 1000
        # the next run folds the journal into the store image: the floor is the owner's from then on
        img = Store(":memory:", compact=True)
        assert actions.apply(img.conn, mine[0]) is True and stakes.floor_record(img.conn)["cents"] == 1000
        img.close()
    else:
        fl = site.c.get("/api/ema/policy").json()["floor"]
        assert fl["cents"] == 1000 and fl["default"] is False and "Owner Test" in fl["by"] and fl["pending"] is True


def test_c14_a_rejected_claim_with_only_a_one_cent_post_op_line_is_nothing_at_stake(store):
    TS.item(store, signal="REJECTED_PRE_PAYER", category="denial", procedure_code="99024", billed_code="99024", charge_cents=1,
            expected_cents=None, shortfall_cents=None, carc=None, line_key=None, claim_key=None, transaction_key=None,
            payment_date=None, source="ema")
    st = TS.state(store)
    assert (st["work_state"], st["rule"]) == ("accepted", "nothing_at_stake"), st["state_basis"]


def test_c14_a_rejected_claim_its_payer_answered_on_an_835_is_judged_by_that_835(store):
    """EMA calls the claim Rejected, but Humana's 835 answered both its lines (one paid, one denied): it reached the
    payer. A claim another company answered, or with a line no 835 answered, is still rejected."""
    TS.remit(store, trace=F.check_no(1), paid_on="2026-03-12", payer="HUMANA MEDICARE", claims=[
        {"pcn": F.claim_id(1), "lines": [TS.ln("96574", 240.92, 199.79, [("CO", "45", 12.05)], allowed=228.87),
                                         TS.ln("J7345", 370, 0, [("CO", "96", 370)])]}])
    claims = {"a": {"claim_id": F.claim_id(1), "group": "Humana Medicare Advantage",
                    "lines": {("96574", TS.S): 0, ("J7345", TS.S): 37000}},
              "b": {"claim_id": F.claim_id(1), "group": "Anthem / BCBS", "lines": {("96574", TS.S): 0}},
              "c": {"claim_id": F.claim_id(1), "group": "Humana Medicare Advantage",
                    "lines": {("96574", TS.S): 0, ("11102", TS.S): 15000}},
              "d": {"claim_id": None, "group": "Humana Medicare Advantage", "lines": {}}}
    got = stakes.rejected_answered(store.conn, claims)
    assert set(got) == {"a"}, got


# ====================================================================================== O: filed after the limit
def _timely_item(store, *, dos: str, paid_on: str, group="UnitedHealthcare", kind="commercial", payer="UNITEDHEALTHCARE"):
    tk = TS.remit(store, trace=F.check_no(1), paid_on=paid_on, payer=payer, claims=[
        {"pcn": F.claim_id(1), "received": None, "lines": [TS.ln("99213", 150, 0, [("CO", "29", 150)], svc=dos)]}])
    TS.item(store, signal="DENIED_TIMELY_FILING", carc="29", procedure_code="99213", service_date=dos, payment_date=paid_on,
            payer_group=group, payer_kind=kind, payer_name=payer, line_key=TS.line_key(store, tk), claim_key=f"{tk}-0",
            transaction_key=tk, appeal_deadline="2027-12-31")


def test_o_a_claim_first_sent_after_the_payers_limit_is_lost_to_timely_filing(store):
    """UnitedHealthcare's 90 days from the service: the only claim for it went out on day 92, and the payer said CO-29.
    No appeal can win: expired, rule filed_late, the first 837, the limit and the CO-29 answer as its three proof rows."""
    _tables_837(store)
    _send837(store, "K0", F.claim_id(9), "2026-01-10", [("99212", "", 1, "2026-01-05")], sub="OTHER")   # the archive reaches back
    _timely_item(store, dos=TS.S, paid_on="2026-06-15")
    d92 = (dt.date.fromisoformat(TS.S) + dt.timedelta(days=92)).isoformat()
    _send837(store, "K1", F.claim_id(1), d92, [("99213", "", 1, TS.S)], payer="UNITEDHEALTHCARE", payer_id="87726")
    st = TS.state(store, today="2026-07-01")
    assert (st["work_state"], st["rule"]) == ("expired", "filed_late"), st["state_basis"]
    assert len(st["evidence"]) == 3 and st["closed_on"]


def test_o_an_earlier_send_to_another_payer_inside_the_limit_keeps_it_listed(store):
    """The RIGHT item's shape: the claim went to Medicare on day 2 (Medicare answered it was not its patient), then to the
    Medicare Advantage plan on day 112, which said CO-29. The first send was inside the plan's year: proof of timely
    filing, still listed."""
    _tables_837(store)
    _send837(store, "K0", F.claim_id(9), "2026-01-10", [("99212", "", 1, "2026-01-05")], sub="OTHER")
    _timely_item(store, dos=TS.S, paid_on="2026-07-15", group="UnitedHealthcare Medicare Advantage", kind="medicare_advantage")
    d2 = (dt.date.fromisoformat(TS.S) + dt.timedelta(days=2)).isoformat()
    d112 = (dt.date.fromisoformat(TS.S) + dt.timedelta(days=112)).isoformat()
    _send837(store, "K1", F.claim_id(1), d2, [("99213", "", 1, TS.S)], payer="MEDICARE KY", payer_id="15102")
    _send837(store, "K2", F.claim_id(1, 2), d112, [("99213", "", 1, TS.S)], payer="AARP MEDICARE ADVANTAGE", payer_id="87726")
    st = TS.state(store, today="2026-08-01")
    assert st["work_state"] == "work_now" and st["rule"] != "filed_late", st["state_basis"]


def test_o_a_rebill_counted_from_another_payers_answer_is_late_only_past_the_payers_own_limit_from_it(store):
    """7ba216d6's shape: sent to Medicare on day 2, which answered on day 12 (not its patient); sent to UnitedHealthcare
    (90 days from the service) only on day 110: later than its 90 days even counted from Medicare's answer (day 102).
    Expired, filed late, with the first send, Medicare's answer, the send to the payer, the limit and the CO-29 as proof.
    Sent on day 95 (inside 90 days of Medicare's answer): proof of timely filing, listed. With no other payer's answer on
    file nothing is proven: listed."""
    _tables_837(store)
    _send837(store, "K0", F.claim_id(9), "2026-01-10", [("99212", "", 1, "2026-01-05")], sub="OTHER")
    day = lambda n: (dt.date.fromisoformat(TS.S) + dt.timedelta(days=n)).isoformat()      # noqa: E731
    _timely_item(store, dos=TS.S, paid_on=day(130))
    _send837(store, "K1", F.claim_id(1), day(2), [("99213", "", 1, TS.S)], payer="MEDICARE KY", payer_id="15102")
    _send837(store, "K2", F.claim_id(1, 2), day(110), [("99213", "", 1, TS.S)], payer="UNITEDHEALTHCARE", payer_id="87726")
    assert TS.state(store, today=day(140))["rule"] != "filed_late"               # Medicare's answer is not on file yet
    TS.remit(store, trace=F.check_no(2), paid_on=day(12), payer="MEDICARE KY", claims=[
        {"pcn": F.claim_id(1), "lines": [TS.ln("99213", 150, 0, [("CO", "109", 150)], svc=TS.S)]}])
    st = TS.state(store, today=day(140))
    assert (st["work_state"], st["rule"]) == ("expired", "filed_late"), st["state_basis"]
    assert "98 days after that answer" in st["state_basis"] and len(st["evidence"]) == 5, st["state_basis"]
    store.conn.execute("UPDATE claims_837 SET bht_created=? WHERE claim_837_key='K2'", (day(95),))
    store.conn.commit()
    st = TS.state(store, today=day(140))
    assert st["work_state"] == "work_now" and st["rule"] != "filed_late", st["state_basis"]


def test_o_837s_that_begin_after_the_service_prove_the_first_send_when_no_payer_answered_before_it(store):
    """6fb86c13's shape with the 835s on file before the service: the 837s on file begin on day 40 (after the service,
    inside the 90-day limit) and the only claim of the bill went out on day 120; no payer answered the bill before it.
    Lost. An answer of the bill before that send (an earlier send the 837s on file miss) proves nothing: listed. So do 835s
    that begin after the service."""
    _tables_837(store)
    day = lambda n: (dt.date.fromisoformat(TS.S) + dt.timedelta(days=n)).isoformat()      # noqa: E731
    TS.remit(store, trace=F.check_no(5), paid_on=day(-30), payer="AETNA", claims=[
        {"pcn": F.claim_id(7), "lines": [TS.ln("99213", 150, 100, [("CO", "45", 50)], allowed=100, svc=day(-40))]}])
    _send837(store, "K0", F.claim_id(9), day(40), [("99212", "", 1, day(35))], sub="OTHER")
    _timely_item(store, dos=TS.S, paid_on=day(150))
    _send837(store, "K1", F.claim_id(1), day(120), [("99213", "", 1, TS.S)], payer="UNITEDHEALTHCARE", payer_id="87726")
    st = TS.state(store, today=day(160))
    assert (st["work_state"], st["rule"]) == ("expired", "filed_late"), st["state_basis"]
    tk = TS.remit(store, trace=F.check_no(6), paid_on=day(30), payer="AETNA", claims=[
        {"pcn": F.claim_id(1), "lines": [TS.ln("99213", 150, 0, [("CO", "22", 150)], svc=TS.S)]}])
    assert TS.state(store, today=day(160))["rule"] != "filed_late"
    for t in ("claims", "lines", "adjustments"):
        store.conn.execute(f"DELETE FROM {t} WHERE transaction_key=?", (tk,))
    store.conn.execute("DELETE FROM transactions WHERE transaction_key=?", (tk,))
    store.conn.execute("UPDATE transactions SET payment_date=? WHERE payment_date=?", (day(5), day(-30)))
    store.conn.commit()
    assert TS.state(store, today=day(160))["rule"] != "filed_late"


def test_o_no_837_archive_before_the_service_or_no_send_at_all_proves_nothing(store):
    """A claim with no 837 on file, or an 837 archive that begins after the service, cannot show the first send: listed."""
    _tables_837(store)
    _timely_item(store, dos=TS.S, paid_on="2026-06-15")
    assert TS.state(store, today="2026-07-01")["rule"] != "filed_late"
    d92 = (dt.date.fromisoformat(TS.S) + dt.timedelta(days=92)).isoformat()
    _send837(store, "K1", F.claim_id(1), d92, [("99213", "", 1, TS.S)], payer="UNITEDHEALTHCARE", payer_id="87726")
    assert TS.state(store, today="2026-07-01")["rule"] != "filed_late"         # the archive's first 837 is after the service


def test_o_a_leap_day_service_and_a_limit_across_the_year_end(store):
    """A service on Feb 29, 2024 with a 90-day limit (May 29, 2024) sent on May 30; and a service on Dec 1, 2025 whose
    limit falls on Mar 1, 2026, sent on Mar 2: both lost. Sent on the last day itself: listed."""
    _tables_837(store)
    _send837(store, "K0", F.claim_id(9), "2023-12-01", [("99212", "", 1, "2023-11-30")], sub="OTHER")
    _timely_item(store, dos="2024-02-29", paid_on="2024-07-15")
    _send837(store, "K1", F.claim_id(1), "2024-05-30", [("99213", "", 1, "2024-02-29")], payer="UNITEDHEALTHCARE", payer_id="87726")
    assert TS.state(store, today="2024-08-01")["rule"] == "filed_late"
    store.conn.execute("UPDATE claims_837 SET bht_created='2024-05-29' WHERE claim_837_key='K1'")
    store.conn.commit()
    assert TS.state(store, today="2024-08-01")["rule"] != "filed_late"
    for t in ("findings", "transactions", "claims", "lines", "adjustments", "claims_837", "lines_837"):
        store.conn.execute(f"DELETE FROM {t}")
    store.conn.commit()
    _send837(store, "K0", F.claim_id(9), "2025-11-01", [("99212", "", 1, "2025-10-30")], sub="OTHER")
    _timely_item(store, dos="2025-12-01", paid_on="2026-04-01")
    _send837(store, "K1", F.claim_id(1), "2026-03-02", [("99213", "", 1, "2025-12-01")], payer="UNITEDHEALTHCARE", payer_id="87726")
    assert TS.state(store, today="2026-05-01")["rule"] == "filed_late"


# ============================================================================== T, C16: what the app cannot check
def test_t_a_line_of_a_claim_id_many_patients_share_with_no_bill_of_the_practice_is_cant_check(store):
    """Six patients' remittances all carry the claim id GEN1 (not one bill). An A9282 denial under it for one of them: no
    837 and no EMA line carries A9282 that day for that patient, so no bill of the practice holds it: can't check, never
    Work now. With an 837 of A9282 for the patient that day, it is the practice's own and stays listed."""
    _tables_837(store)
    for i in range(6):
        TS.remit(store, trace=F.check_no(10 + i), paid_on="2026-04-01", payer="AETNA", claims=[
            {"pcn": "GEN1", "patient_id": f"M-SHARED-{i}", "lines": [TS.ln("99213", 150, 100, [("CO", "45", 50)], allowed=100)]}])
    tk = TS.remit(store, trace=F.check_no(20), paid_on="2026-04-10", payer="AETNA", claims=[
        {"pcn": "GEN1", "patient_id": "M-SHARED-0", "lines": [TS.ln("A9282", 249.99, 0, [("CO", "146", 249.99)], rmk=("M76",))]}])
    TS.item(store, signal="DENIED_CODING", carc="146", procedure_code="A9282", billed_code="A9282", patient_control_number="GEN1",
            line_key=TS.line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk, payer_group="Aetna", payer_name="AETNA",
            payment_date="2026-04-10")
    st = TS.state(store, today="2026-05-01")
    assert (st["work_state"], st["rule"]) == ("cant_check", "no_own_bill"), st["state_basis"]
    assert "6 patients" in st["state_basis"]
    _send837(store, "K1", F.claim_id(1), "2026-03-05", [("A9282", "", 1, TS.S)], sub="M-SHARED-0", payer="AETNA", payer_id="60054")
    st = TS.state(store, today="2026-05-01")
    assert st["rule"] != "no_own_bill", st["state_basis"]


def test_t_a_claim_id_of_few_patients_is_one_bill(store):
    tk = TS.remit(store, trace=F.check_no(20), paid_on="2026-04-10", payer="AETNA", claims=[
        {"pcn": F.claim_id(1), "lines": [TS.ln("A9282", 249.99, 0, [("CO", "146", 249.99)])]}])
    TS.item(store, signal="DENIED_CODING", carc="146", procedure_code="A9282", line_key=TS.line_key(store, tk), claim_key=f"{tk}-0",
            transaction_key=tk, payment_date="2026-04-10")
    assert TS.state(store, today="2026-05-01")["rule"] != "no_own_bill"


def test_c16_an_ema_authorization_denial_with_no_authorization_on_file_is_cant_check(store):
    """EMA posted CO-197 for 96405 and no remittance is on file; no claim sent carries an authorization number: whether an
    authorization existed cannot be checked here (can't check, with what is missing). With a number on the claim sent,
    it is worked."""
    _tables_837(store)
    TS.item(store, signal="EMA_DENIED", category="denial", carc="197", procedure_code="96405", billed_code="96405",
            line_key=None, claim_key=None, transaction_key=None, source="ema", payment_date="2026-04-30")
    _send837(store, "K1", F.claim_id(1), "2026-03-05", [("96405", "", 1, TS.S)], payer="UNITEDHEALTHCARE", payer_id="87726")
    st = TS.state(store, today="2026-05-15")
    assert (st["work_state"], st["rule"]) == ("cant_check", "authorization_not_on_file"), st["state_basis"]
    assert "authorization" in st["state_basis"]
    store.conn.execute("UPDATE claims_837 SET prior_auth='A12345'")
    store.conn.commit()
    assert TS.state(store, today="2026-05-15")["rule"] != "authorization_not_on_file"
    # an EMA claim no bill is tied to: no claim sent for it is on file either
    store.conn.execute("UPDATE findings SET patient_control_number=NULL")
    store.conn.commit()
    st = TS.state(store, today="2026-05-15")
    assert st["rule"] == "authorization_not_on_file" and "no claim sent for this bill is on file" in st["state_basis"], st["state_basis"]


def _ema_line(store, link, svc_day, cpt, charges, paid, name_key="NK-TEST-1"):
    store.conn.execute("INSERT INTO ema_lines (link, svc, cpt, name_key, charges, ins_paid, payer_group) VALUES (?,?,?,?,?,?,?)",
                       (link, svc_day, cpt, name_key, charges, paid, "UnitedHealthcare"))
    store.conn.commit()


def test_c16_an_ema_denial_whose_answer_needs_the_visit_notes_or_the_record_is_cant_check(store):
    """787b7312's shape: EMA denied 10060 and 99212 billed six days after the same patient's 10060 and 99212 at the same
    charges, which were paid: one visit entered twice, or a visit inside the 10-day global period. Only the visit notes can
    tell, and the store holds none: can't check, saying so. Not paid the first time, another patient, other charges, or a
    weekly treatment with no global period (radiation 77427): worked as before."""
    er.ensure_schema(store.conn)
    day = lambda n: (dt.date.fromisoformat(TS.S) + dt.timedelta(days=n)).isoformat()      # noqa: E731
    _ema_line(store, 1, day(-6), "10060", 11884, 9899)
    _ema_line(store, 1, day(-6), "99212", 5550, 2174)
    _ema_line(store, 2, TS.S, "10060", 11884, 0)
    _ema_line(store, 2, TS.S, "99212", 5550, 0)
    TS.item(store, signal="EMA_DENIED", category="denial", carc=None, procedure_code="10060", billed_code="10060", ema_link=2,
            line_key=None, claim_key=None, transaction_key=None, source="ema", payment_date=day(20), payer_group="UnitedHealthcare")
    st = TS.state(store, today=day(40))
    assert (st["work_state"], st["rule"]) == ("cant_check", "twin_visit_needs_notes"), st["state_basis"]
    assert "6 day(s) earlier" in st["state_basis"] and "visit notes" in st["state_basis"]
    for change, back in (("UPDATE ema_lines SET ins_paid=0 WHERE link=1", "UPDATE ema_lines SET ins_paid=100 WHERE link=1"),
                         ("UPDATE ema_lines SET name_key='NK-TEST-2' WHERE link=1", "UPDATE ema_lines SET name_key='NK-TEST-1' WHERE link=1"),
                         ("UPDATE ema_lines SET charges=charges+1 WHERE link=1 AND cpt='99212'",
                          "UPDATE ema_lines SET charges=5550 WHERE link=1 AND cpt='99212'"),
                         ("UPDATE ema_lines SET cpt='77427' WHERE cpt='10060'", "UPDATE ema_lines SET cpt='10060' WHERE cpt='77427'")):
        store.conn.execute(change)
        store.conn.commit()
        assert TS.state(store, today=day(40))["rule"] != "twin_visit_needs_notes", change
        store.conn.execute(back)
        store.conn.commit()
    assert TS.state(store, today=day(40))["rule"] == "twin_visit_needs_notes"


def test_c16_an_ema_level_denial_with_no_remittance_is_cant_check_and_a_level_change_is_worked(store):
    """6f13133f's shape: EMA shows CO-150 on a visit beside two shave removals and no remittance is on file: the payer's EOB
    and the visit note decide, the store holds neither: can't check, saying what is missing. A level change (CO-186) is
    the payer's own repricing and is worked as before."""
    TS.item(store, signal="EMA_DENIED", category="denial", carc="150", procedure_code="99214", billed_code="99214",
            line_key=None, claim_key=None, transaction_key=None, source="ema", payment_date="2026-04-30")
    st = TS.state(store, today="2026-05-15")
    assert (st["work_state"], st["rule"]) == ("cant_check", "level_needs_record"), st["state_basis"]
    assert "EOB" in st["state_basis"] and "visit note" in st["state_basis"]
    store.conn.execute("UPDATE findings SET carc='186'")
    store.conn.commit()
    assert TS.state(store, today="2026-05-15")["rule"] != "level_needs_record"


# what each one's page says to do: its answer is known, and something else is missing (29 Dec 2026: 25 items said to look the claim up on
# the payer's portal, which shows the denial EMA already shows)
C16_STEPS = {"authorization_not_on_file": "Find the authorization for 96405 (or confirm that none was needed) and get Anthem / BCBS's EOB",
             "level_needs_record": "Get Anthem / BCBS's EOB and read the visit note against 99214",
             "twin_visit_needs_notes": "Read the visit notes of both days before any work on 10060",
             "no_own_bill": "Find out whose service A9282 is before any work"}


@pytest.mark.parametrize("shape", ["authorization_not_on_file", "level_needs_record", "twin_visit_needs_notes", "no_own_bill"])
def test_c16_t_past_every_window_is_expired_never_cant_check(store, shape):
    """What the app cannot check comes after what can no longer be recovered, as the base's own can't check does. Each
    shape of C16 and T is can't check inside its windows; past every window it is expired, a loss the scoreboard counts,
    never listed as can't check with 'before any appeal' for a claim no appeal can reach."""
    _tables_837(store)
    er.ensure_schema(store.conn)
    day = lambda n: (dt.date.fromisoformat(TS.S) + dt.timedelta(days=n)).isoformat()      # noqa: E731
    inside = "2026-05-15"
    if shape == "authorization_not_on_file":
        TS.item(store, signal="EMA_DENIED", category="denial", carc="197", procedure_code="96405", billed_code="96405",
                line_key=None, claim_key=None, transaction_key=None, source="ema", payment_date="2026-04-30")
        _send837(store, "K1", F.claim_id(1), "2026-03-05", [("96405", "", 1, TS.S)], payer="UNITEDHEALTHCARE", payer_id="87726")
    elif shape == "level_needs_record":
        TS.item(store, signal="EMA_DENIED", category="denial", carc="150", procedure_code="99214", billed_code="99214",
                line_key=None, claim_key=None, transaction_key=None, source="ema", payment_date="2026-04-30")
    elif shape == "twin_visit_needs_notes":
        for link, when, paid in ((1, day(-6), (9899, 2174)), (2, TS.S, (0, 0))):
            _ema_line(store, link, when, "10060", 11884, paid[0])
            _ema_line(store, link, when, "99212", 5550, paid[1])
        TS.item(store, signal="EMA_DENIED", category="denial", carc=None, procedure_code="10060", billed_code="10060", ema_link=2,
                line_key=None, claim_key=None, transaction_key=None, source="ema", payment_date=day(20), payer_group="UnitedHealthcare")
        inside = day(40)
    else:
        for i in range(6):
            TS.remit(store, trace=F.check_no(10 + i), paid_on="2026-04-01", payer="AETNA", claims=[
                {"pcn": "GEN1", "patient_id": f"M-SHARED-{i}", "lines": [TS.ln("99213", 150, 100, [("CO", "45", 50)], allowed=100)]}])
        tk = TS.remit(store, trace=F.check_no(20), paid_on="2026-04-10", payer="AETNA", claims=[
            {"pcn": "GEN1", "patient_id": "M-SHARED-0", "lines": [TS.ln("A9282", 249.99, 0, [("CO", "146", 249.99)], rmk=("M76",))]}])
        TS.item(store, signal="DENIED_CODING", carc="146", procedure_code="A9282", billed_code="A9282", patient_control_number="GEN1",
                line_key=TS.line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk, payer_group="Aetna", payer_name="AETNA",
                payment_date="2026-04-10")
        inside = "2026-05-01"
    st = TS.state(store, today=inside)
    assert (st["work_state"], st["rule"]) == ("cant_check", shape), st["state_basis"]
    from remitwatch import story
    step = story.explain(store.conn, "F1", today=inside)["next_step"]
    assert step["action"].startswith(C16_STEPS[shape]) and "portal" not in step["action"] and len(step["steps"]) >= 3, step["action"]
    st = TS.state(store, today="2028-12-01")                # every window long closed
    assert (st["work_state"], st["rule"]) == ("expired", "expired"), (st["work_state"], st["rule"], st["state_basis"])
    assert "before any appeal" not in st["state_basis"]


# ============================================================================== C25: Ready for Posting
def test_c25_emas_ready_for_posting_says_the_payer_answered(store, ledger, tmp_path):
    """A claim sent on Mar 5 that no 835 answered; EMA's newest status is Ready for Posting: the payer answered. It waits
    for EMA's usual posting lag, then asks for the posting (route post), never 'ask the payer'. Never closed by the
    status alone. With no report since, it may be posted by now: nobody can tell (29 Dec 2026, remitwatch.silence)."""
    TS.item(store, signal="NO_ANSWER", category="denial", actionable="review", carc=None, line_key=None, claim_key=None,
            transaction_key=None, source="ema", ema_link=F.link_no(1), payment_date=None, evidence={"sent": "2026-03-05"})
    TS.load(store, ledger, tmp_path, [TS.charge(F.link_no(1), status="Ready for Posting", posted=dt.date(2026, 3, 30)), TS.later()])
    st = TS.state(store, today="2026-05-02")
    assert (st["work_state"], st["rule"]) == ("waiting", "ready_for_posting"), st["state_basis"]
    st = TS.state(store, today="2026-09-01")
    assert (st["work_state"], st["rule"]) == ("cant_check", "cant_check_files_end"), st["state_basis"]
    assert "may be posted by now" in st["state_basis"], st["state_basis"]
    TS.load(store, ledger, tmp_path, [TS.charge(F.link_no(1), status="Ready for Posting", posted=dt.date(2026, 3, 30)), TS.later(98, dt.date(2026, 8, 30))])
    st = TS.state(store, today="2026-09-01")
    assert (st["work_state"], st["rule"]) == ("work_now", "ready_for_posting"), st["state_basis"]
    fx = states.facts_of(store.conn, [dict(store.conn.execute("SELECT * FROM findings").fetchone())], today="2026-09-01")
    assert states.route_of(next(iter(fx.values())), st) == "post"


# ============================================================================== C17, C22, C15
def test_c17_a_line_paid_to_its_allowed_amount_carries_no_denial(store):
    """The payer allowed $284.72 on a check and paid all of it; EMA posted CO-96 $5.81 beside it (sequestration under
    another reason): a pricing remainder, no denial. The patient paying the whole allowed amount (a deductible) is the
    same. Paid $200 of it, a level change (CO-186), or no allowed amount on any check: a denial still. EMA's own line
    total of the allowed amount (one row a posting) is never read as the allowed amount."""
    er.ensure_schema(store.conn)
    for link, cpt, allowed, paid in ((1, "17313", 28472, 28472), (2, "11102", 11404, 0), (3, "17313", 28472, 20000)):
        store.conn.execute("INSERT INTO ema_line_payments (link, svc, cpt, check_no, posted, payer, ins_paid, allowed, rows) "
                           "VALUES (?,?,?,?,?,?,?,?,1)", (link, TS.S, cpt, "CHK-T", "2026-03-30", "TEST PAYER", paid, allowed))
    store.conn.commit()
    co96 = {("CO", "96", "noncovered", "P"): 581}
    assert stakes.pricing_remainder(store.conn, {"link": 1, "svc": TS.S, "cpt": "17313", "ins_paid": 28472, "pat_paid_joined": 0,
                                                 "allowed": 113888}, co96)
    assert stakes.pricing_remainder(store.conn, {"link": 2, "svc": TS.S, "cpt": "11102", "ins_paid": 0, "pat_paid_joined": 11414},
                                    {("OA", "274", "other", "P"): 4201})
    assert not stakes.pricing_remainder(store.conn, {"link": 3, "svc": TS.S, "cpt": "17313", "ins_paid": 20000, "pat_paid_joined": 0}, co96)
    assert not stakes.pricing_remainder(store.conn, {"link": 1, "svc": TS.S, "cpt": "17313", "ins_paid": 28472, "pat_paid_joined": 0},
                                        {("CO", "186", "level", "P"): 581})
    assert not stakes.pricing_remainder(store.conn, {"link": 9, "svc": TS.S, "cpt": "17313", "ins_paid": 28472, "pat_paid_joined": 0,
                                                     "allowed": 113888}, co96)


def test_c22_a_second_payer_with_no_rule_for_second_claims_keeps_its_limit_from_the_service():
    from remitwatch.codes import filing_rule, second_claim_window
    rule = filing_rule("UnitedHealthcare Medicare Advantage", "medicare_advantage")
    safe, last, how = second_claim_window(rule, "2025-09-01", "2026-06-01", first_payer="Medicare KY (CGS J15)")
    assert last and last > safe                                           # the guess from the remittance, before the rule
    d, l2, how2 = stakes.second_limit(rule, safe, last, how)
    assert (d, l2) == (safe, None) and "not confirmed" in how2
    known = dict(rule, cob="remit")
    assert stakes.second_limit(known, safe, last, how) == (safe, last, how)


@pytest.mark.parametrize("kind", KINDS)
def test_c15_a_payer_paid_by_checks_with_no_835_is_waited_for_as_long_as_they_take(tmp_path, kind):
    """Cigna's payments reach EMA with no 835 55 to 60 days after the service on 25 lines: a claim waits that long before
    'no answer', never the 35 days its 835s take. A payer with too few such lines keeps its 835 wait."""
    s = _store(tmp_path, kind)
    er.ensure_schema(s.conn)
    for i in range(25):
        s.conn.execute("INSERT INTO ema_lines (link, svc, cpt, payer_group, ins_paid_no835, first_ins_paid) VALUES (?,?,?,?,?,?)",
                       (i + 1, "2026-01-01", "99213", "Cigna", 5000, (dt.date(2026, 1, 1) + dt.timedelta(days=55 + i % 6)).isoformat()))
    for i in range(5):
        s.conn.execute("INSERT INTO ema_lines (link, svc, cpt, payer_group, ins_paid_no835, first_ins_paid) VALUES (?,?,?,?,?,?)",
                       (100 + i, "2026-01-01", "99213", "Aetna", 5000, "2026-04-30"))
    s.conn.commit()
    det = Detector(s, run_id="w")
    assert stakes.answer_wait(det, "Cigna", 35) == 60
    assert stakes.answer_wait(det, "Aetna", 35) == 35 and stakes.answer_wait(det, None, 35) == 35
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_c15_no_claim_waits_over_90_days_for_a_check_on_paper(tmp_path, kind):
    """A plan's checks with no 835 came 50 days after the visit, two of 25 after 140: claims somebody chased for months. Waited for 140 days, a claim that
    never arrived would be found after the day it could still be sent again (many such plans take one for 90 days). The lists and the weekly check wait
    90 days at most (ema_checks.LONGEST_WAIT), as they do for the 835s' times."""
    s = _store(tmp_path, kind)
    er.ensure_schema(s.conn)
    for i in range(25):
        s.conn.execute("INSERT INTO ema_lines (link, svc, cpt, payer_group, ins_paid_no835, first_ins_paid) VALUES (?,?,?,?,?,?)",
                       (i + 1, "2026-01-01", "99213", "Paper Plan", 5000, (dt.date(2026, 1, 1) + dt.timedelta(days=140 if i < 2 else 50)).isoformat()))
    s.conn.commit()
    assert stakes.no835_lags(s.conn) == {"Paper Plan": 90}
    assert stakes.answer_wait(Detector(s, run_id="w"), "Paper Plan", 35) == 90
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_c15_a_claim_waiting_only_for_paper_checks_leaves_by_that_rule_never_vanishes(tmp_path, kind):
    """A payer whose checks reach EMA with no 835 78 days after the service (its 835s take 45): a claim sent 40 days ago,
    due under the 835 wait but not under the checks', goes to the waiting view; the item it had leaves by the named rule
    (no_answer_waits_for_paper_checks, its dollars counted), whichever pass listed it, and the self-check reads that as
    its route out, never as an item that vanished. A claim not due under either wait, a payer with no such lag, and a
    claim past both waits are left alone. Leap day and year end: the days are counted on the calendar."""
    from remitwatch import selfcheck
    s = _store(tmp_path, kind)
    det = Detector(s, run_id="w")
    assert stakes.answer_wait(det, "Paper Payer", 45) == 45                   # no lag on file: the 835 wait, recorded
    det.__dict__["_jlm_no835"]["Paper Payer"] = 78
    det.__dict__.pop("_jlm_base_wait")
    assert stakes.answer_wait(det, "Paper Payer", 45) == 78
    pcn = "CB0000P01C017"
    # sent Jan 5, 2028, service Jan 3: due Feb 17 under the 835 wait, Mar 21 under the checks'; answers known through Mar 1
    stakes.paper_wait(det, pcn, "Paper Payer", "2028-01-05", "2028-01-03", "2028-03-21", "2028-03-01", 22365)
    assert det.retired.get(_fid(detect.OPEN_837_ID, pcn)) == stakes.PAPER_WAIT
    assert det.retired.get(_fid("EMA_OPEN_CLAIM", pcn)) == stakes.PAPER_WAIT
    assert det.ema_counts[stakes.PAPER_WAIT] == 1 and det.ema_counts[stakes.PAPER_WAIT + "_cents"] == 22365
    row = {"finding_id": _fid(detect.OPEN_837_ID, pcn), "signal": "NO_ANSWER", "category": "denial", "status": "open",
           "work_state": "work_now", "stale": 0, "shortfall_cents": 22365, "patient_control_number": pcn,
           "service_date": "2028-01-03", "line_key": None, "claim_key": None, "evidence": "{}"}
    got = selfcheck.check_vanished(s.conn, {row["finding_id"]: row}, {}, retired=det.retired)
    assert got["status"] == "ok" and got["n"] == 0 and got["info"]["routes"].get("retired:" + stakes.PAPER_WAIT) == 1, got
    for args in (("CB0000P02C017", "Paper Payer", "2028-02-20", "2028-02-18", "2028-05-06", "2028-03-01"),   # due under neither
                 ("CB0000P03C017", "Other Payer", "2028-01-05", "2028-01-03", "2028-03-21", "2028-03-01"),   # no lag recorded
                 ("CB0000P04C017", "Paper Payer", "2027-12-31", "2027-12-28", "2028-03-15", "2028-03-20"),   # past both
                 ("CB0000P05C017", "Paper Payer", "2028-02-29", "2028-02-27", "2028-05-15", "2028-04-10")):   # leap day: due Apr 12
        stakes.paper_wait(det, *args, 10000)
    assert sorted(k for k, v in det.retired.items() if v == stakes.PAPER_WAIT) == sorted(
        [_fid(detect.OPEN_837_ID, pcn), _fid("EMA_OPEN_CLAIM", pcn)])
    stakes.paper_wait(det, "CB0000P05C017", "Paper Payer", "2028-02-29", "2028-02-27", "2028-05-15", "2028-04-12", 10000)
    assert det.retired.get(_fid(detect.OPEN_837_ID, "CB0000P05C017")) == stakes.PAPER_WAIT
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_c15_the_longer_wait_is_only_where_the_claim_is_known_sent_and_not_rejected(tmp_path, kind):
    """2a3cbc58's shape: a claim only the 837s know, which EMA shows rejected, was put on the waiting view for VA's paper
    checks (78 days): a claim that never reached the payer is never waited on for the payer's checks. The pass that cannot
    see a rejection keeps the 835s' time; the exports' pass (sent, not rejected) waits as long as the checks take."""
    s = _store(tmp_path, kind)
    det = Detector(s, run_id="w")
    det.__dict__["_jlm_no835"] = {"Paper Payer": 78}
    base = det._turnaround_days("Other Payer", paper=False)             # the 835s' time (the store's default here)
    assert 0 < base < 78 and det._turnaround_days("Other Payer") == base
    assert det._turnaround_days("Paper Payer") == 78 and det._turnaround_days("Paper Payer", paper=False) == base
    import inspect
    src = inspect.getsource(Detector)
    i = src.index("if not cb and (not due or due > (through or newest)):")
    assert "self._turnaround_days(grp, paper=False)" in src[i - 900:i], "the 837 pass keeps the 835s' time"
    s.close()


# ================================================================ C18 the other way: the whole service billed again in parts
def _send837p(store, key, pcn, bht, lines, *, sub="M-TEST-1", person=101, name=201, freq="1"):
    """An 837 claim as _send837 writes it, with the keyed name (patient_key) and the keyed name and birth date
    (person_key) the 837 reader stores in their place."""
    _send837(store, key, pcn, bht, lines, payer="ANTHEM TEST", payer_id="00227", sub=sub, freq=freq)
    store.conn.execute("UPDATE claims_837 SET patient_key = ?, person_key = ? WHERE claim_837_key = ?", (name, person, key))
    store.conn.commit()


def _on(n: int) -> str:
    return (dt.date.fromisoformat(TS.S) + dt.timedelta(days=n)).isoformat()


def _parts_world(store, *, units=1, part_units=None, also_owed=False, first_paid=False, void_processed=True,
                 part_signal="CLAIM_DENIED_UNPAID", underpaid=False, answer_id="M-TEST-1", part_answers=("denied", "denied"),
                 part_items=("open", "open")):
    """Anthem processed the whole service 88305 ($190) on day 17: all of the $98 it allowed on the deductible (first_paid:
    it paid the $98). The practice billed the service again as 88305-26 and 88305-TC on two new claims on day 37, and
    Anthem denied each part CO-97 (included in the whole service it had processed) on days 45 and 46: each part is listed
    as its own item, P26I and PTCI (part_signal PROCEDURE_BUNDLED makes them their lines' own items, the ones C18 reads).
    On day 52 Anthem reversed its first processing (allowed and paid taken back) and denied the first claim CO-129: the
    payer processing the practice's void of it, with the frequency code left blank. void_processed False leaves the
    reversal off: the first answer still stands. The item F1: that whole-claim denial, listed at the $98 Anthem allowed.
    underpaid: Anthem paid $50 of the $98 on day 17 and nothing else came; F1 is that line's underpayment ($48).
    answer_id: the member id Anthem's day-52 answer and reversal come under (in the sweep's four cases, not the id the
    practice billed under and Anthem first processed under: the id with Anthem's prefix).
    part_answers, for the 26 and the TC: Anthem's answers to the part's own claim. denied: the CO-97 above; none: no answer
    on file; paid: the CO-97, then on day 70 its reversal and a payment of half the charge; deductible: on day 46 half the
    charge allowed and all of it put on the deductible (nothing paid); reversed: half the charge paid on day 46 and taken
    back on day 70. part_items, for each part: its own item. open: listed as above; none: no item; resolved, dismissed,
    stale: closed automatically, closed by a person, no longer found; other_code: an item of 99213 on the part's claim;
    claim_other_codes: a whole-claim item listing only 99213; no_answer: the never-answered item of 88305 the 837 pass
    raises for a part no payer answered."""
    _tables_837(store)
    pu = units if part_units is None else part_units
    extra = [("99213", "", 1, TS.S)] if also_owed else []
    _send837p(store, "G1", F.claim_id(1), _on(7), [("88305", "", units, TS.S)] + extra)
    paid = 98 if first_paid else 0
    share = [] if first_paid else [("PR", "1", 98.00)]
    first = [TS.ln("88305", 190, paid, share + [("CO", "45", 92.00)], allowed=98.00, units=units)]
    if underpaid:
        first = [TS.ln("88305", 190, 50, [("CO", "45", 140.00)], allowed=50.00, units=units)]
    back = [TS.ln("88305", -190, -paid, [(g, r, -a) for g, r, a in share] + [("CO", "45", -92.00)], allowed=-98.00, units=units)]
    tk1 = TS.remit(store, trace=F.check_no(1), paid_on=_on(17), payer="ANTHEM TEST",
                   claims=[{"pcn": F.claim_id(1), "patient_id": "M-TEST-1", "lines": first}])
    _send837p(store, "P26", F.claim_id(2), _on(37), [("88305", "26", pu, TS.S)])
    _send837p(store, "PTC", F.claim_id(3), _on(37), [("88305", "TC", pu, TS.S)])
    line = part_signal == "PROCEDURE_BUNDLED"
    for (fid, n, part, charge, day), ans, it in zip((("P26I", 2, "26", 110, 45), ("PTCI", 3, "TC", 80, 46)), part_answers,
                                                    part_items):
        pcn, half = F.claim_id(n), charge / 2
        ptk = None
        if ans in ("denied", "paid"):
            ptk = TS.remit(store, trace=F.check_no(10 + n), paid_on=_on(day), payer="ANTHEM TEST", claims=[
                {"pcn": pcn, "patient_id": "M-TEST-1", "status": "4",
                 "lines": [TS.ln("88305", charge, 0, [("CO", "97", float(charge))], units=pu, mods=part)]}])
        if ans == "paid":
            TS.remit(store, trace=F.check_no(20 + n), paid_on=_on(70), payer="ANTHEM TEST", claims=[
                {"pcn": pcn, "patient_id": "M-TEST-1", "status": "22",
                 "lines": [TS.ln("88305", -charge, 0, [("CO", "97", -float(charge))], units=pu, mods=part)]},
                {"pcn": pcn, "patient_id": "M-TEST-1", "status": "1",
                 "lines": [TS.ln("88305", charge, half, [("CO", "45", half)], allowed=half, units=pu, mods=part)]}])
        elif ans == "deductible":
            ptk = TS.remit(store, trace=F.check_no(10 + n), paid_on=_on(day), payer="ANTHEM TEST", claims=[
                {"pcn": pcn, "patient_id": "M-TEST-1", "status": "1",
                 "lines": [TS.ln("88305", charge, 0, [("PR", "1", half), ("CO", "45", half)], allowed=half, units=pu, mods=part)]}])
        elif ans == "reversed":
            ptk = TS.remit(store, trace=F.check_no(10 + n), paid_on=_on(day), payer="ANTHEM TEST", claims=[
                {"pcn": pcn, "patient_id": "M-TEST-1", "status": "1",
                 "lines": [TS.ln("88305", charge, half, [("CO", "45", half)], allowed=half, units=pu, mods=part)]}])
            TS.remit(store, trace=F.check_no(20 + n), paid_on=_on(70), payer="ANTHEM TEST", claims=[
                {"pcn": pcn, "patient_id": "M-TEST-1", "status": "22",
                 "lines": [TS.ln("88305", -charge, -half, [("CO", "45", -half)], allowed=-half, units=pu, mods=part)]}])
        if it == "none":
            continue
        if it == "no_answer":
            TS.item(store, finding_id=fid, signal="NO_ANSWER", category="denial", carc=None, procedure_code="88305",
                    billed_code="88305", modifiers=part, line_key=None, claim_key=None, transaction_key=None, source="837",
                    patient_control_number=pcn, payment_date=None, payer_name="ANTHEM TEST", payer_group="Anthem / BCBS",
                    charge_cents=charge * 100, expected_cents=charge * 50, shortfall_cents=charge * 50,
                    evidence={"sent": _on(37), "codes": ["88305"]})
            continue
        code = "99213" if it in ("other_code", "claim_other_codes") else "88305"
        on_line = line or it == "other_code"
        TS.item(store, finding_id=fid, signal=part_signal, category="bundling" if line else "denial", carc="97",
                procedure_code=code if on_line else None, billed_code=code if on_line else None,
                modifiers=part if line else None, line_key=TS.line_key(store, ptk) if line and ptk else None,
                claim_key=f"{ptk}-0" if ptk else None, transaction_key=ptk, patient_control_number=pcn,
                payment_date=_on(day) if ptk else None, payer_name="ANTHEM TEST", payer_group="Anthem / BCBS",
                charge_cents=charge * 100, expected_cents=charge * 50, shortfall_cents=charge * 50,
                status={"resolved": "resolved", "dismissed": "dismissed"}.get(it, "open"), stale=1 if it == "stale" else 0,
                evidence={"codes": [code], "unpaid": [[code, TS.S]]})
    if underpaid:
        TS.item(store, signal="UNDERPAID_VS_OWN_RATE", category="underpayment", procedure_code="88305", billed_code="88305",
                carc=None, line_key=TS.line_key(store, tk1), claim_key=f"{tk1}-0", transaction_key=tk1,
                patient_control_number=F.claim_id(1), payment_date=_on(17), payer_name="ANTHEM TEST",
                payer_group="Anthem / BCBS", charge_cents=19000, allowed_cents=5000, paid_cents=5000, expected_cents=9800,
                shortfall_cents=4800, evidence={})
        return
    denied = [TS.ln("88305", 190, 0, [("CO", "129", 190.00)], units=units)] + (
        [TS.ln("99213", 120, 0, [("CO", "129", 120.00)])] if also_owed else [])
    answer = [{"pcn": F.claim_id(1), "patient_id": answer_id, "status": "4", "lines": denied}]
    if void_processed:
        answer.append({"pcn": F.claim_id(1), "patient_id": answer_id, "status": "22", "lines": back})
    tk = TS.remit(store, trace=F.check_no(2), paid_on=_on(52), payer="ANTHEM TEST", claims=answer)
    codes = ["88305"] + (["99213"] if also_owed else [])
    TS.item(store, signal="CLAIM_DENIED_UNPAID", category="denial", procedure_code=None, billed_code=None, carc="129",
            patient_control_number=F.claim_id(1), payment_date=_on(52), payer_name="ANTHEM TEST", payer_group="Anthem / BCBS",
            charge_cents=19000, expected_cents=9800, shortfall_cents=9800, claim_key=f"{tk}-0", line_key=None, transaction_key=tk,
            evidence={"codes": codes, "unpaid": [[c, TS.S] for c in codes]})


@pytest.mark.parametrize("first_paid", [False, True])
@pytest.mark.parametrize("answer_id", ["M-TEST-1", "XYZM-TEST-1"])
def test_c18b_a_whole_service_billed_again_in_both_parts_asks_for_nothing(store, first_paid, answer_id):
    """Sweep 3 (four items of the review, $98 each): the practice billed the whole service 88305 again as its two parts
    on two new claims, and Anthem then took its first processing back and denied the first claim CO-129. Each part is
    followed on its own claim, and the whole service's denial is the same money again: done, the parts' two 837s its
    proof (it was listed to appeal at $98). The same when Anthem's answer and reversal come under another member id
    than its first processing (as in all four cases): a reversal on the claim cancels the answer it reverses."""
    _parts_world(store, first_paid=first_paid, answer_id=answer_id)
    st = TS.state(store, today=_on(113))
    assert (st["work_state"], st["rule"]) == ("done", "billed_in_parts"), (st["rule"], st["state_basis"])
    assert "88305-26" in st["state_basis"] and "88305-TC" in st["state_basis"], st["state_basis"]
    rows = [r for r in st["evidence"] if r.get("kind") == "rebill"]
    assert sorted((r["source"], r["date"]) for r in rows) == [("837", _on(37))] * 2, rows
    assert all(F.claim_id(2) in r["text"] or F.claim_id(3) in r["text"] for r in rows), rows
    # the money is still followed: each part's own denial stays listed
    for fid in ("P26I", "PTCI"):
        part = TS.state(store, fid=fid, today=_on(113))
        assert part["work_state"] == "work_now", (fid, part["rule"], part["state_basis"])


@pytest.mark.parametrize("change", ["one_part", "whole_sent_after", "family_member", "part_voided", "part_sent_first",
                                    "fewer_units", "other_code_owed", "no_person_key", "first_answer_stands",
                                    "part_sent_first_and_again", "parts_on_own_claim", "other_subscriber"])
def test_c18b_the_whole_service_stays_listed_unless_both_parts_replaced_it(store, change):
    """Each control keeps the whole-claim denial on its usual state: only one part billed again; the whole service sent
    again after the parts (the practice went back to it); the parts of another person under the same subscriber id (a
    family member, another birth date); a part voided; a part sent before the whole service; parts for fewer units than
    the whole service; a claim with another code still owed; no 837 of the bill that names the person; the void not
    processed (no reversal on file: Anthem's first answer, $98 allowed, still stands); the 26 sent before the whole
    service and again after it; the parts sent under the whole service's own claim id; the parts under another
    subscriber id."""
    _parts_world(store, units=2 if change == "fewer_units" else 1, part_units=1 if change == "fewer_units" else None,
                 also_owed=change == "other_code_owed", void_processed=change != "first_answer_stands")
    c = store.conn
    if change == "one_part":
        c.execute("DELETE FROM lines_837 WHERE claim_837_key = 'PTC'")
        c.execute("DELETE FROM claims_837 WHERE claim_837_key = 'PTC'")
    elif change == "whole_sent_after":
        _send837p(store, "G2", F.claim_id(1), _on(45), [("88305", "", 1, TS.S)])
    elif change == "family_member":
        c.execute("UPDATE claims_837 SET person_key = 999 WHERE claim_837_key IN ('P26', 'PTC')")
    elif change == "part_voided":
        c.execute("UPDATE claims_837 SET frequency_code = '8' WHERE claim_837_key = 'PTC'")
    elif change == "part_sent_first":
        c.execute("UPDATE claims_837 SET bht_created = ? WHERE claim_837_key = 'P26'", (_on(3),))
    elif change == "no_person_key":
        c.execute("UPDATE claims_837 SET person_key = NULL, patient_key = NULL WHERE claim_837_key = 'G1'")
    elif change == "part_sent_first_and_again":
        _send837p(store, "P26A", F.claim_id(4), _on(3), [("88305", "26", 1, TS.S)])
    elif change == "parts_on_own_claim":
        c.execute("UPDATE claims_837 SET patient_control_number = ?, frequency_code = '7' WHERE claim_837_key IN ('P26', 'PTC')",
                  (F.claim_id(1),))
        c.execute("UPDATE lines_837 SET patient_control_number = ? WHERE claim_837_key IN ('P26', 'PTC')", (F.claim_id(1),))
    elif change == "other_subscriber":
        c.execute("UPDATE claims_837 SET subscriber_id = 'M-TEST-2' WHERE claim_837_key IN ('P26', 'PTC')")
    c.commit()
    st = TS.state(store, today=_on(113))
    assert st["rule"] != "billed_in_parts", (change, st["work_state"], st["state_basis"])
    if change == "first_answer_stands":
        # Anthem's first answer stands: the $98 it allowed is the patient's deductible, and that answer decides the item
        assert (st["work_state"], st["rule"]) == ("done", "applied_to_patient_share"), st["state_basis"]
        return
    assert st["work_state"] == "work_now", (change, st["rule"], st["state_basis"])


@pytest.mark.parametrize("world", ["void_processed", "void_processed_other_id", "underpaid", "share_stands"])
def test_c18b_and_c18_never_close_one_service_between_them(store, world):
    """C18 closes a part when an answer of the whole service on another claim holds money; this rule closes the whole
    service when its parts were billed again. Both on one service would leave its money owed on no item. Anthem's CO-97 on
    each part is here its line's own item (PROCEDURE_BUNDLED, which C18 reads). The void processed (the first answer
    reversed: nothing paid or allowed on the whole service): the whole service's denial is done and both parts stay
    listed; the same with the reversal under another member id than the first answer (C18 nets the claim's answers
    whole, so it never reads the reversed answer as the parts'). The whole service underpaid ($50 of $98) and still
    standing: C18 closes the parts on that payment, and the $48 underpayment stays listed. The first answer standing
    ($98 on the deductible): C18 closes the parts, and the whole service's denial is decided by that answer, never by
    this rule."""
    _parts_world(store, void_processed=world.startswith("void_processed"), underpaid=world == "underpaid",
                 part_signal="PROCEDURE_BUNDLED", answer_id="XYZM-TEST-1" if world.endswith("other_id") else "M-TEST-1")
    whole = TS.state(store, today=_on(113))
    parts = [TS.state(store, fid=fid, today=_on(113)) for fid in ("P26I", "PTCI")]
    closed = [p["rule"] for p in parts if p["work_state"] == "done"]
    if world.startswith("void_processed"):
        assert (whole["work_state"], whole["rule"]) == ("done", "billed_in_parts"), whole["state_basis"]
        assert not closed, closed
    else:
        assert whole["rule"] != "billed_in_parts", (whole["rule"], whole["state_basis"])
        assert closed == ["global_answered"] * 2, [(p["work_state"], p["rule"], p["state_basis"]) for p in parts]
        if world == "underpaid":
            assert whole["work_state"] == "work_now", (whole["rule"], whole["state_basis"])
    assert not (whole["rule"] == "billed_in_parts" and closed)


@pytest.mark.parametrize("change", ["no_answer_no_item", "no_answer_no_item_other_id", "one_part_unfollowed", "item_other_code",
                                    "item_stale", "item_dismissed", "item_resolved", "paid_then_reversed",
                                    "claim_item_other_codes", "another_patients_claim"])
def test_c18b_the_whole_service_stays_listed_while_a_part_is_followed_on_no_claim(store, change):
    """Sweep 3's fifth case: the parts were billed again, but no answer to either is on file and no item follows either
    (the never-answered pass reads the whole service's own answer, paid and then taken back, as the visit's answer, so it
    raises none). Closing the whole service's denial would leave the service owed on no item: it stays listed. A part is
    followed when the answers to its own claim hold money (paid or allowed), or when an item of its own claim is still
    open for the code (or for the whole claim, listing the code or no code). The same with Anthem's answer under another
    member id; with only the TC unfollowed; and when what is on the part's claim is not about the part: an item of another
    code, an item no longer found (stale), an item a person dismissed, an item closed with nothing paid on the part, a
    payment Anthem took back, a whole-claim item listing only another code, or the TC's payment and item on another
    patient's claim whose id begins with the TC's bill."""
    answers, items = {
        "no_answer_no_item": (("none", "none"), ("none", "none")),
        "no_answer_no_item_other_id": (("none", "none"), ("none", "none")),
        "one_part_unfollowed": (("denied", "none"), ("open", "none")),
        "item_other_code": (("denied", "denied"), ("open", "other_code")),
        "item_stale": (("denied", "denied"), ("open", "stale")),
        "item_dismissed": (("denied", "denied"), ("open", "dismissed")),
        "item_resolved": (("denied", "denied"), ("open", "resolved")),
        "paid_then_reversed": (("denied", "reversed"), ("open", "resolved")),
        "claim_item_other_codes": (("denied", "denied"), ("open", "claim_other_codes")),
        "another_patients_claim": (("denied", "none"), ("open", "none")),
    }[change]
    _parts_world(store, answer_id="XYZM-TEST-1" if change.endswith("other_id") else "M-TEST-1", part_answers=answers,
                 part_items=items)
    if change == "another_patients_claim":
        other = F.bill_id(3) + "9C001"
        assert states.bill_of(other) != states.bill_of(F.claim_id(3)) and other.startswith(states.bill_of(F.claim_id(3)))
        otk = TS.remit(store, trace=F.check_no(30), paid_on=_on(60), payer="ANTHEM TEST", claims=[
            {"pcn": other, "patient_id": "M-TEST-9", "lines": [TS.ln("88305", 80, 40, [("CO", "45", 40.00)], allowed=40.00, mods="TC")]}])
        TS.item(store, finding_id="OTHER", signal="CLAIM_DENIED_UNPAID", category="denial", carc="97", procedure_code=None,
                billed_code=None, line_key=None, claim_key=f"{otk}-0", transaction_key=otk, patient_control_number=other,
                payment_date=_on(60), payer_name="ANTHEM TEST", payer_group="Anthem / BCBS", charge_cents=8000,
                expected_cents=4000, shortfall_cents=4000, evidence={"codes": ["88305"], "unpaid": [["88305", TS.S]]})
    st = TS.state(store, today=_on(113))
    assert st["rule"] != "billed_in_parts", (change, st["work_state"], st["state_basis"])
    assert st["work_state"] == "work_now", (change, st["rule"], st["state_basis"])


@pytest.mark.parametrize("answers,items", [(("paid", "paid"), ("resolved", "resolved")),
                                           (("paid", "denied"), ("resolved", "open")),
                                           (("denied", "deductible"), ("open", "none")),
                                           (("none", "none"), ("no_answer", "no_answer")),
                                           (("denied", "denied"), ("open", "open"))])
def test_c18b_each_part_followed_on_its_own_claim_lets_the_whole_service_go(store, answers, items):
    """The four shapes of the sweep's cases that close: both parts paid on their own claims after Anthem took back its
    CO-97 (their items closed); the 26 paid and the TC's denial still listed; the 26's denial listed and the TC's whole
    allowed amount put on the deductible (nothing paid, nothing listed: the patient owes it); both parts never answered,
    each with its own never-answered item. And the base case: both parts' denials listed. Each is done, and each part's
    proof row says how it is followed."""
    _parts_world(store, part_answers=answers, part_items=items)
    st = TS.state(store, today=_on(113))
    assert (st["work_state"], st["rule"]) == ("done", "billed_in_parts"), (answers, items, st["rule"], st["state_basis"])
    rows = [r for r in st["evidence"] if r.get("kind") == "rebill"]
    assert len(rows) == 2, rows
    for r, a, it in zip(sorted(rows, key=lambda r: r["text"]), answers, items):
        if a in ("paid", "deductible"):
            assert "answered" in r["text"] and "allowed" in r["text"], (a, r["text"])
        else:
            assert "its own item" in r["text"], (it, r["text"])


def test_c18b_a_claim_no_payer_answered_and_an_ema_denial_billed_again_in_parts_are_done(store):
    """The same rule for an item no 835 carries: the whole service's claim no payer answered (NO_ANSWER) and EMA's denial
    of it (EMA_DENIED). Their services are the lines of the newest 837 sent under the claim id; the parts billed again
    after it on two new claims settle both, each part followed by its own never-answered item. The same claim stays listed
    when the TC's item is gone, and when only its 26 was billed again."""
    _tables_837(store)
    _send837p(store, "G1", F.claim_id(1), _on(7), [("88305", "", 1, TS.S)])
    _send837p(store, "P26", F.claim_id(2), _on(40), [("88305", "26", 1, TS.S)])
    _send837p(store, "PTC", F.claim_id(3), _on(41), [("88305", "TC", 1, TS.S)])
    # Anthem's 835s are on file (another patient's answer): the store can see the payer's answers
    TS.remit(store, trace=F.check_no(3), paid_on=_on(60), payer="ANTHEM TEST",
             claims=[{"pcn": F.claim_id(9), "patient_id": "M-OTHER-9", "lines": [TS.ln("99213", 120, 80, [("CO", "45", 40.00)], allowed=80.00)]}])
    # no payer answered the parts either: each is followed by the never-answered item the 837 pass raises for it
    for fid, n, part in (("P26N", 2, "26"), ("PTCN", 3, "TC")):
        TS.item(store, finding_id=fid, signal="NO_ANSWER", category="denial", carc=None, procedure_code="88305",
                billed_code="88305", modifiers=part, line_key=None, claim_key=None, transaction_key=None, source="837",
                patient_control_number=F.claim_id(n), payment_date=None, payer_name="ANTHEM TEST", payer_group="Anthem / BCBS",
                charge_cents=9500, expected_cents=4900, shortfall_cents=4900, evidence={"sent": _on(40 + n - 2)})
    for sig in ("NO_ANSWER", "EMA_DENIED"):
        TS.item(store, signal=sig, category="denial", procedure_code=None, billed_code=None, carc=None, line_key=None,
                claim_key=None, transaction_key=None, source="ema", patient_control_number=F.claim_id(1), payment_date=None,
                charge_cents=19000, expected_cents=9800, shortfall_cents=9800, payer_name="ANTHEM TEST",
                payer_group="Anthem / BCBS", evidence={"sent": _on(7)})
        st = TS.state(store, today=_on(120))
        assert (st["work_state"], st["rule"]) == ("done", "billed_in_parts"), (sig, st["rule"], st["state_basis"])
        assert "88305-26" in st["state_basis"] and "88305-TC" in st["state_basis"], st["state_basis"]
    # with the TC's own item gone, nothing follows the TC: the whole service's claim stays listed
    store.conn.execute("UPDATE findings SET stale = 1 WHERE finding_id = 'PTCN'")
    store.conn.commit()
    st = TS.state(store, today=_on(120))
    assert st["rule"] != "billed_in_parts", st["state_basis"]
    store.conn.execute("UPDATE findings SET stale = 0 WHERE finding_id = 'PTCN'")
    store.conn.execute("DELETE FROM lines_837 WHERE claim_837_key = 'PTC'")
    store.conn.execute("DELETE FROM claims_837 WHERE claim_837_key = 'PTC'")
    store.conn.commit()
    st = TS.state(store, today=_on(120))
    assert st["rule"] != "billed_in_parts", st["state_basis"]


# another patient's claim id that begins with this patient's bill: EMA's bills are nine or ten characters, so one of ten
# can start with one of nine, and a lookup of a bill's claim ids by their first characters finds both
LONG = F.bill_id(1) + "9C001"


@pytest.mark.parametrize("shape", ["their_parts", "their_whole_paid"])
def test_c18b_another_patients_claim_whose_id_starts_with_this_bill_is_never_read_as_this_patients(store, shape):
    """The other patient's claim is never this patient's. Their 88305-26 and -TC billed on two new claims never settle
    this patient's whole service (this patient billed no part again: it stays listed). Their whole service paid on their
    claim never holds this patient's denial open (this patient's parts were billed again and Anthem reversed its first
    answer: done)."""
    _parts_world(store)
    c = store.conn
    assert states.bill_of(LONG) != states.bill_of(F.claim_id(1)) and LONG.startswith(states.bill_of(F.claim_id(1)))
    if shape == "their_parts":
        for k in ("P26", "PTC"):
            c.execute("DELETE FROM lines_837 WHERE claim_837_key = ?", (k,))
            c.execute("DELETE FROM claims_837 WHERE claim_837_key = ?", (k,))
        c.commit()
        who = {"sub": "M-TEST-9", "person": 102, "name": 202}
        _send837p(store, "O1", LONG, _on(5), [("99213", "", 1, TS.S)], **who)
        _send837p(store, "O26", F.claim_id(7), _on(37), [("88305", "26", 1, TS.S)], **who)
        _send837p(store, "OTC", F.claim_id(8), _on(37), [("88305", "TC", 1, TS.S)], **who)
        st = TS.state(store, today=_on(113))
        assert st["work_state"] == "work_now" and st["rule"] != "billed_in_parts", (st["rule"], st["state_basis"])
        return
    TS.remit(store, trace=F.check_no(7), paid_on=_on(30), payer="ANTHEM TEST", claims=[
        {"pcn": LONG, "patient_id": "M-TEST-9", "lines": [TS.ln("88305", 190, 98, [("CO", "45", 92.00)], allowed=98.00)]}])
    st = TS.state(store, today=_on(113))
    assert (st["work_state"], st["rule"]) == ("done", "billed_in_parts"), (st["rule"], st["state_basis"])


def test_c18_a_part_is_never_answered_by_another_patients_global_through_a_claim_id_that_starts_with_its_bill(store):
    """C18 reads a claim's part by the member ids its 837s carry. Another patient's claim whose id starts with this bill,
    with their own 88305-TC of the same day, never lends this claim their member id: their whole service paid on another
    bill does not answer this patient's part (still listed)."""
    _tables_837(store)
    _send837(store, "K1", F.claim_id(1), "2026-04-15", [("88305", "TC", 1, TS.S)])
    _send837(store, "O1", LONG, "2026-04-15", [("88305", "TC", 1, TS.S)], sub="M-TEST-9")
    TS.remit(store, trace=F.check_no(1), paid_on="2026-03-20", payer="CIGNA", claims=[
        {"pcn": F.claim_id(5), "patient_id": "M-TEST-9", "lines": [TS.ln("88305", 190, 98, [("CO", "45", 92.00)], allowed=98.00)]}])
    TS.item(store, signal="EMA_DENIED", category="denial", procedure_code="88305", billed_code="88305", carc=None,
            patient_control_number=F.claim_id(1), payment_date="2026-04-30", charge_cents=10916, expected_cents=10916,
            shortfall_cents=10916, payer_group="Cigna", payer_name="CIGNA", line_key=None, claim_key=None, transaction_key=None,
            source="ema", evidence={"lines": [["88305", TS.S, 10916, "A/R Denied", "2026-04-30", 10916]], "line_expected": [10916]})
    st = TS.state(store, today="2026-06-01")
    assert st["work_state"] == "work_now" and st["rule"] != "global_answered", (st["rule"], st["state_basis"])
    # the same answer under this patient's own member id answers the part
    store.conn.execute("UPDATE claims SET patient_id = 'M-TEST-1' WHERE patient_control_number = ?", (F.claim_id(5),))
    store.conn.commit()
    st = TS.state(store, today="2026-06-01")
    assert (st["work_state"], st["rule"]) == ("done", "global_answered"), (st["rule"], st["state_basis"])


def test_o_another_patients_send_under_a_claim_id_that_starts_with_this_bill_is_not_this_claims_first_send(store):
    """O: the first send of the service is read from this patient's 837s (the bill's own and the same subscriber's other
    bills). Another patient's claim whose id starts with this bill, sent inside the limit for the same code and day, is
    not a send of this claim: the claim first sent on day 92 is still lost to timely filing, its first 837 the proof."""
    _tables_837(store)
    _send837(store, "K0", F.claim_id(9), "2026-01-10", [("99212", "", 1, "2026-01-05")], sub="OTHER")
    _timely_item(store, dos=TS.S, paid_on="2026-06-15")
    d5 = (dt.date.fromisoformat(TS.S) + dt.timedelta(days=5)).isoformat()
    d92 = (dt.date.fromisoformat(TS.S) + dt.timedelta(days=92)).isoformat()
    _send837(store, "K1", F.claim_id(1), d92, [("99213", "", 1, TS.S)], payer="UNITEDHEALTHCARE", payer_id="87726")
    _send837(store, "O1", LONG, d5, [("99213", "", 1, TS.S)], payer="UNITEDHEALTHCARE", payer_id="87726", sub="M-TEST-9")
    st = TS.state(store, today="2026-07-01")
    assert (st["work_state"], st["rule"]) == ("expired", "filed_late"), (st["rule"], st["state_basis"])
    assert [r["date"] for r in st["evidence"] if r.get("source") == "837"] == [d92], st["evidence"]


def test_c16_another_patients_claim_whose_id_starts_with_this_bill_never_lends_its_authorization_number(store):
    """C16 asks whether a claim sent for this bill carried an authorization number. Another patient's claim whose id
    starts with this bill, sent with a number, is not one: no claim of this bill carries one (can't check)."""
    _tables_837(store)
    TS.item(store, signal="EMA_DENIED", category="denial", carc="197", procedure_code="96405", billed_code="96405",
            line_key=None, claim_key=None, transaction_key=None, source="ema", payment_date="2026-04-30")
    _send837(store, "K1", F.claim_id(1), "2026-03-05", [("96405", "", 1, TS.S)], payer="UNITEDHEALTHCARE", payer_id="87726")
    _send837(store, "O1", LONG, "2026-03-05", [("96405", "", 1, TS.S)], payer="UNITEDHEALTHCARE", payer_id="87726",
             sub="M-TEST-9", prior_auth="A99999")
    st = TS.state(store, today="2026-05-15")
    assert (st["work_state"], st["rule"]) == ("cant_check", "authorization_not_on_file"), (st["rule"], st["state_basis"])
