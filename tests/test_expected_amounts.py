"""
What an item is worth: each item sized by what its payer would pay for this service (the review of 2026-12-01, cluster K14,
and the sizing part of K12). A wrong amount misranks the list (rule 4 ranks by dollars times the payer's recovery rate),
so every figure here names its yardstick and why.

- A payment the payer reversed and then denied is worth the payment it took back, not the full allowed amount: Medicare
  paid its 80 percent (a supplement paid the 20 percent coinsurance, which stands), and a second procedure was paid at its
  share. Where no reversal is on file, traditional Medicare is sized at its 80 percent share once another payer paid the
  coinsurance on the service.
- A procedure denied (nothing allowed) is ranked with the day's other procedures, on its claim and on the patient's other
  claims that day with the same clinician and payer: a second or later one is worth its multiple-procedure share.
- A claim no payer answered is priced line by line: every reducible procedure is ranked, whether its price is the payer's
  own rate or a measure of the payer's own level (no rate of its own for the code); a PA's or NP's claim is priced at the
  PA/NP share once the 837 names its clinician; one charge EMA's weekly exports list under two bill item ids is one line.
- A payer with no remittance on file is sized by EMA's allowed amounts: the patient's own for that payer and code, else
  the payer's for the code; else the item says it has no yardstick and ranks last. A Medicare Advantage plan's own fee in
  EMA comes before Medicare's fee.
- A procedure EMA shows denied that was the second procedure of its claim's day is worth its second-procedure share.

Every claim id, member id, name, NPI, payer, amount and date here is invented (the repository's builders:
tests/review3/r3helpers, tests/test_features, tests/test_837_sends, tests/test_workable). Each test that runs detection
runs on the server's store file and on the compact in-memory store the serverless cycle builds and analyses.
"""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.mpfs import medicare_amount  # noqa: E402
from remitwatch.detect import Detector  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from tests.review3.r3helpers import clm, sv  # noqa: E402
from tests.test_remitwatch import remit  # noqa: E402

KINDS = ["file", "compact"]
KY = {"payer": "KY MEDICARE", "payer_id": "MCRKY"}
GAP = {"payer": "TESTGAP SUPPLEMENT", "payer_id": "TGAP1"}
DOS = "20260401"
DAY = "2026-04-01"


class World:
    """One test store of either kind, fed remittance files one at a time, with a pinned run day."""

    def __init__(self, tmp_path, kind: str):
        self.tmp, self.n = tmp_path, 0
        self.store = Store(str(tmp_path / "s.sqlite")) if kind == "file" else Store(":memory:", compact=True)

    def remit(self, claims: list[str], pay_date: str, payer: str = "ANTHEM", payer_id: str = "ANTHM", plb: str = "") -> None:
        for i in range(0, len(claims), 20):
            self.n += 1
            p = self.tmp / f"r{self.n:04d}.RMT"
            p.write_bytes(remit("".join(claims[i:i + 20]), "100.00", payer=payer, payer_id=payer_id, seg_count=99,
                                isa_ctrl=f"{self.n:09d}", pay_date=pay_date, plb=plb))
            self.store.ingest_835_paths([str(p)])

    def run(self, run_id: str = "r1", today: str = "2026-09-01") -> Detector:
        det = Detector(self.store, run_id=run_id, today=today)
        det.run()
        return det

    def rows(self, where: str = "1=1", *args) -> list[dict]:
        return [dict(r) for r in self.store.query(f"SELECT * FROM findings WHERE COALESCE(stale,0)=0 AND {where} ORDER BY finding_id",
                                                  args)]


def ev(r: dict) -> dict:
    return json.loads(r["evidence"]) if r.get("evidence") else {}


def who(n: int) -> str:
    """An invented patient for claim n (NM1*QC name and member id)."""
    return f"PATIENT{n:03d}*TEST****MI*Z{n:08d}"


def usual(code: str, charge: str, allowed: str, start: int, n: int = 25, payer_cfi: str = "12", dos: str = "20260310",
          mods: str = "") -> list[str]:
    """Other patients' claims paid `allowed` for `code`: the payer's usual rate for it."""
    co = f"{float(charge) - float(allowed):.2f}"
    return [clm(f"CB{start + i:07d}C017", "1", charge, allowed, sv(code, charge, allowed, 1, f"CAS*CO*45*{co}~", dos, allowed=allowed,
                                                                    mods=mods),
                who=who(start + i), payer_ctl=f"PU{start + i}", dos=dos).replace("*0.00*12*", f"*0.00*{payer_cfi}*", 1)
            for i in range(n)]


# ======================================================================== 1. a reversed payment, denied again (K14)
PCN = "CB0000700C017"


def _medicare_mohs_day(w: World, *, supplement: bool = True, reverse: bool = True, first_paid: bool = True,
                       deny_on: str = "20260801", seq: bool = False) -> None:
    """Medicare KY's usual rates (14040 $700.00, 17311 $600.00), then one claim: 14040 allowed $700.00 and paid $560.00 (its
    80 percent; the patient's 20 percent, $140.00, as PR-2) and 17311-51, the second procedure, allowed $300.00 (half of
    $600.00) and paid $240.00. The supplement pays the two coinsurances ($140.00 and $60.00). Then Medicare reverses the
    claim and answers it again: both lines denied CO-B15, nothing paid. first_paid False: Medicare's first answer (and so
    its reversal) is not on file. seq: Medicare's 2 percent sequestration (CO-253) comes off its payments, $548.80 and
    $235.20, as on the review's claim."""
    w.remit(usual("14040", "750.00", "700.00", 100) + usual("17311", "650.00", "600.00", 200), "20260320", **KY)
    p1, s1 = ("548.80", "CAS*CO*253*11.20~") if seq else ("560.00", "")
    p2, s2 = ("235.20", "CAS*CO*253*4.80~") if seq else ("240.00", "")
    total = f"{float(p1) + float(p2):.2f}"
    first = (sv("14040", "750.00", p1, 1, f"CAS*CO*45*50.00~CAS*PR*2*140.00~{s1}", DOS, allowed="700.00")
             + sv("17311", "650.00", p2, 1, f"CAS*CO*59*300.00~CAS*CO*45*50.00~CAS*PR*2*60.00~{s2}", DOS, allowed="300.00", mods="51"))
    if first_paid:
        w.remit([clm(PCN, "19", "1400.00", total, first, who=who(700), payer_ctl="MC700A", dos=DOS)], "20260415", **KY)
    if supplement:
        share = (sv("14040", "750.00", "140.00", 1, "CAS*OA*23*610.00~", DOS) + sv("17311", "650.00", "60.00", 1, "CAS*OA*23*590.00~", DOS))
        w.remit([clm(PCN, "2", "1400.00", "200.00", share, who=who(700), payer_ctl="GP700", dos=DOS)], "20260425", **GAP)
    later = []
    if reverse and first_paid:
        later.append(_reversal(seq))
    denied = (sv("14040", "750.00", "0.00", 1, "CAS*CO*B15*750.00~", DOS) + sv("17311", "650.00", "0.00", 1, "CAS*CO*B15*650.00~", DOS,
                                                                                 mods="51"))
    later.append(clm(PCN, "1", "1400.00", "0.00", denied, who=who(700), payer_ctl="MC700B", dos=DOS))
    w.remit(later, deny_on, **KY)


def _reversal(seq: bool = False) -> str:
    """Medicare's reversal (claim status 22) of the claim's first payment: each line's amounts negated."""
    p1, s1 = ("-548.80", "CAS*CO*253*-11.20~") if seq else ("-560.00", "")
    p2, s2 = ("-235.20", "CAS*CO*253*-4.80~") if seq else ("-240.00", "")
    back = (sv("14040", "-750.00", p1, -1, f"CAS*CO*45*-50.00~CAS*PR*2*-140.00~{s1}", DOS, allowed="-700.00")
            + sv("17311", "-650.00", p2, -1, f"CAS*CO*59*-300.00~CAS*CO*45*-50.00~CAS*PR*2*-60.00~{s2}", DOS, allowed="-300.00", mods="51"))
    return clm(PCN, "22", "-1400.00", f"{float(p1) + float(p2):.2f}", back, who=who(700), payer_ctl="MC700A", dos=DOS)


def _denials(w: World) -> dict[str, dict]:
    return {r["procedure_code"]: r for r in w.rows("signal='DENIED_MISSING_PRIMARY' AND patient_control_number=?", PCN)}


@pytest.mark.parametrize("kind", KINDS)
def test_a_payment_reversed_and_denied_again_is_worth_the_payment_taken_back(tmp_path, kind):
    """The review's case (0615a1ee, 1ee2ea96, fed32e5d): Medicare paid 14040 $560.00 and the second procedure 17311-51
    $240.00 (50 percent of the $600.00 rate, at its 80 percent), the supplement paid both coinsurances, then Medicare
    reversed the claim and denied both lines CO-B15. What Medicare owes is what it took back: $560.00 and $240.00 (50% x
    80% of the $600.00 allowed), never the full rates of $700.00 and $600.00 (before)."""
    w = World(tmp_path, kind)
    _medicare_mohs_day(w)
    w.run()
    got = _denials(w)
    print({c: (r["expected_cents"], r["shortfall_cents"], ev(r).get("basis")) for c, r in got.items()})
    assert set(got) == {"14040", "17311"}
    assert (got["17311"]["expected_cents"], got["17311"]["shortfall_cents"]) == (24000, 24000), "50% x 80% of the $600.00 allowed"
    assert (got["14040"]["expected_cents"], got["14040"]["shortfall_cents"]) == (56000, 56000)
    for r in got.values():
        basis = ev(r).get("basis") or ""
        assert "took back" in basis and "reversal" in basis, basis       # the proof names the yardstick and why
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("mods, signal", [("24:57", "DENIED_MISSING_MODIFIER"), ("", "DOWNCODE_LEVEL_DENIED")])
def test_a_visit_refused_over_its_level_is_worth_the_payment_taken_back_too(tmp_path, kind, mods, signal):
    """The plan paid the visit $85.00 and left a $40.00 copay, then took the payment back and refused the visit CO-16 N657 (bill with the
    right code). It owes the $85.00 it took, as after any other refusal: this one was listed at the visit's whole price, the patient's
    copay in it (a row of the hand read of 29 Dec 2026: $127.80 where $84.85 had been taken back)."""
    w = World(tmp_path, kind)
    plan = {"payer": "HUMANA", "payer_id": "61101"}
    w.remit(usual("99214", "223.65", "125.00", 100, payer_cfi="16"), "20260320", **plan)

    def visit(status, sign, paid, cas, ctl):
        line = sv("99214", f"{sign * 223.65:.2f}", f"{sign * paid:.2f}", sign, cas, DOS, mods=mods, **({"allowed": f"{sign * 125.0:.2f}"} if paid else {}))
        return clm(PCN, status, f"{sign * 223.65:.2f}", f"{sign * paid:.2f}", line, who=who(700), payer_ctl=ctl, dos=DOS).replace("*12*", "*16*", 1)
    w.remit([visit("1", 1, 85.0, "CAS*CO*45*98.65~CAS*PR*3*40.00~", "P1")], "20260415", **plan)
    w.remit([visit("22", -1, 85.0, "CAS*CO*45*-98.65~CAS*PR*3*-40.00~", "P1"), visit("1", 1, 0.0, "CAS*CO*16*223.65~LQ*HE*N657~", "P2")],
            "20260601", **plan)
    w.run()
    (r,) = [x for x in w.rows("patient_control_number=?", PCN) if x["category"] in ("denial", "downcoding", "bundling")]
    assert (r["signal"], r["expected_cents"], r["shortfall_cents"]) == (signal, 8500, 8500), (r["signal"], r["shortfall_cents"], ev(r).get("basis"))
    assert "took back" in ev(r)["basis"], ev(r)["basis"]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_the_payment_taken_back_is_the_size_to_the_cent_after_sequestration(tmp_path, kind):
    """As the review's claim was paid: Medicare's 2 percent sequestration (CO-253) came off its payments, $548.80 for the
    14040 and $235.20 for the 17311-51. The reversal took back exactly those, and they are the items' sizes (not 80
    percent of the allowed amounts, $560.00 and $240.00, which Medicare never paid)."""
    w = World(tmp_path, kind)
    _medicare_mohs_day(w, seq=True)
    w.run()
    got = _denials(w)
    assert {c: (r["expected_cents"], r["shortfall_cents"]) for c, r in got.items()} == {"14040": (54880, 54880), "17311": (23520, 23520)}
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_reversal_in_an_earlier_remittance_still_sizes_the_later_denial(tmp_path, kind):
    """The reversal came first (June 1), the denial two months later (August 1): the same payment taken back sizes it, to
    the cent ($548.80 and $235.20 after Medicare's 2 percent sequestration, not its 80 percent of the allowed)."""
    w = World(tmp_path, kind)
    _medicare_mohs_day(w, reverse=False, deny_on="20260801", seq=True)
    w.remit([_reversal(seq=True)], "20260601", **KY)
    w.run()
    got = _denials(w)
    assert {c: r["shortfall_cents"] for c, r in got.items()} == {"14040": 54880, "17311": 23520}
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_reversal_followed_by_a_new_payment_no_longer_sizes_a_later_denial(tmp_path, kind):
    """Medicare reversed the first payment (June 1) and paid the service again ($548.80 on the 14040, June 1); in August a
    resubmission of the 14040 is denied CO-16. The reversal no longer says what the service is worth unpaid: the denial is
    sized by Medicare's usual rate ($700.00), not by the payment taken back in June (a repayment in the reversal's own
    remittance counts: Medicare reverses and answers again in one remittance)."""
    w = World(tmp_path, kind)
    w.remit(usual("14040", "750.00", "700.00", 100) + usual("17311", "650.00", "600.00", 200), "20260320", **KY)
    paid = sv("14040", "750.00", "548.80", 1, "CAS*CO*45*50.00~CAS*PR*2*140.00~CAS*CO*253*11.20~", DOS, allowed="700.00")
    w.remit([clm(PCN, "19", "750.00", "548.80", paid, who=who(700), payer_ctl="MC700A", dos=DOS)], "20260415", **KY)
    back = sv("14040", "-750.00", "-548.80", -1, "CAS*CO*45*-50.00~CAS*PR*2*-140.00~CAS*CO*253*-11.20~", DOS, allowed="-700.00")
    w.remit([clm(PCN, "22", "-750.00", "-548.80", back, who=who(700), payer_ctl="MC700A", dos=DOS),
             clm(PCN, "1", "750.00", "548.80", paid, who=who(700), payer_ctl="MC700B", dos=DOS)], "20260601", **KY)
    again = sv("14040", "750.00", "0.00", 1, "CAS*CO*16*750.00~", DOS)
    w.remit([clm("CB0000700C024", "1", "750.00", "0.00", again, who=who(700), payer_ctl="MC700C", dos=DOS)], "20260801", **KY)
    w.run()
    got = w.rows("patient_control_number='CB0000700C024' AND procedure_code='14040'")
    print([(r["signal"], r["status"], r["expected_cents"], r["shortfall_cents"], ev(r).get("basis")) for r in got])
    # (its shortfall is nothing: the service stands paid on the bill since June)
    assert got and all(r["expected_cents"] == 70000 and "took back" not in (ev(r).get("basis") or "") for r in got), \
        [(r["signal"], r["expected_cents"], ev(r).get("basis")) for r in got]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_without_a_reversal_on_file_medicare_is_sized_at_its_share_after_the_supplements_coinsurance(tmp_path, kind):
    """The reversal's remittance is not on file, only Medicare's denial of both lines and the supplement's payment of
    the coinsurance. Medicare owes its 80 percent: 80% of the 14040's $700.00 = $560.00, and of the second procedure's
    $300.00 (its 50 percent share of $600.00) = $240.00. Before: $700.00 and $600.00."""
    w = World(tmp_path, kind)
    _medicare_mohs_day(w, first_paid=False)
    w.run()
    got = _denials(w)
    print({c: (r["shortfall_cents"], ev(r).get("basis")) for c, r in got.items()})
    assert {c: r["shortfall_cents"] for c, r in got.items()} == {"14040": 56000, "17311": 24000}
    assert all("coinsurance" in (ev(r).get("basis") or "") for r in got.values())
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_with_no_other_payer_on_the_service_medicare_keeps_the_whole_allowed(tmp_path, kind):
    """Control: no supplement and no reversal on file. The patient's 20 percent is owed again once Medicare pays, so the
    item keeps the line's whole worth: the 14040 its full $700.00, the second procedure its share, $300.00."""
    w = World(tmp_path, kind)
    _medicare_mohs_day(w, supplement=False, first_paid=False)
    w.run()
    got = _denials(w)
    assert {c: r["shortfall_cents"] for c, r in got.items()} == {"14040": 70000, "17311": 30000}
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_person_who_appealed_keeps_the_appeal_when_the_reversal_resizes_the_item(tmp_path, kind):
    """A biller appealed the 17311 denial while only the denial was on file; the reversal's remittance arrives later and
    the item is sized again ($235.20, the payment taken back). The person's status, date and note stay as they set them:
    an amount is never a person's decision, and a run never overwrites one."""
    w = World(tmp_path, kind)
    _medicare_mohs_day(w, reverse=False, seq=True)
    w.run("r1")
    f = _denials(w)["17311"]
    w.store.conn.execute("UPDATE findings SET status='appealed', appealed_at='2026-08-10T00:00:00+00:00', notes='sent by fax' "
                         "WHERE finding_id=?", (f["finding_id"],))
    w.store.conn.commit()
    w.remit([_reversal(seq=True)], "20260801", **KY)
    w.run("r2")
    again = next(r for r in w.rows("finding_id=?", f["finding_id"]))
    assert (again["status"], again["appealed_at"][:10], again["notes"]) == ("appealed", "2026-08-10", "sent by fax")
    assert again["shortfall_cents"] == 23520
    w.store.close()


TAKEN = "CB0000901C017"


def _taken_then_priced(w: World, *, cut: bool) -> None:
    """The release review's amounts-2: Medicare KY paid a 14040 $560.00 (allowed $700.00), took the payment back by its
    reversal and answered the claim again, nothing paid: the charge $750.00 less CO-45 $450.00, the rest ($300.00) denied
    CO-16 (its own price on this answer: $300.00). cut: the new answer pays a 17311 as the first procedure and ranks the
    14040-51 second: CO-45 $50.00, CO-59 $350.00, CO-16 $350.00 (its price $350.00)."""
    w.remit(usual("14040", "750.00", "700.00", 100) + usual("17311", "650.00", "600.00", 200), "20260320", **KY)
    first = sv("14040", "750.00", "560.00", 1, "CAS*CO*45*50.00~CAS*PR*2*140.00~", DOS, allowed="700.00")
    w.remit([clm(TAKEN, "1", "750.00", "560.00", first, who=who(901), payer_ctl="MC901A", dos=DOS)], "20260415", **KY)
    back = sv("14040", "-750.00", "-560.00", -1, "CAS*CO*45*-50.00~CAS*PR*2*-140.00~", DOS, allowed="-700.00")
    if cut:
        redo = (sv("17311", "650.00", "480.00", 1, "CAS*CO*45*50.00~CAS*PR*2*120.00~", DOS, allowed="600.00")
                + sv("14040", "750.00", "0.00", 1, "CAS*CO*45*50.00~CAS*CO*59*350.00~CAS*CO*16*350.00~", DOS, mods="51"))
        total, paid = "1400.00", "480.00"
    else:
        redo = sv("14040", "750.00", "0.00", 1, "CAS*CO*45*450.00~CAS*CO*16*300.00~", DOS)
        total, paid = "750.00", "0.00"
    w.remit([clm(TAKEN, "22", "-750.00", "-560.00", back, who=who(901), payer_ctl="MC901A", dos=DOS),
             clm(TAKEN, "1", total, paid, redo, who=who(901), payer_ctl="MC901B", dos=DOS)], "20260801", **KY)


def _taken_item(w: World) -> dict:
    got = w.rows("patient_control_number=? AND procedure_code='14040' AND status='open' AND category IN ('denial','bundling')", TAKEN)
    assert len(got) == 1, [(r["signal"], r["shortfall_cents"]) for r in got]
    return got[0]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("cut", [False, True], ids=["priced", "ranked_second"])
def test_a_payment_taken_back_never_sizes_a_denial_above_the_price_on_the_new_answer(tmp_path, kind, cut):
    """Reversing the denial pays the price the payer put on the line on its new answer ($300.00, or $350.00 once ranked
    second), never the $560.00 it took back: the list sized the item at $560.00 while the drawer capped it at the price, so
    a person checking it saw two figures. The list now holds the payment taken back to the price too, and names both."""
    from remitwatch import story
    w = World(tmp_path, kind)
    _taken_then_priced(w, cut=cut)
    w.run()
    r = _taken_item(w)
    price = 35000 if cut else 30000
    basis = ev(r).get("basis") or ""
    assert (r["shortfall_cents"], r["expected_cents"]) == (price, price), (r["shortfall_cents"], r["expected_cents"], basis)
    assert basis.startswith(f"the payer's own price on this answer, ${price / 100:,.2f}") and "took back" in basis, basis
    nx = story.explain(w.store.conn, r["finding_id"], today="2026-09-01")["next_step"]
    assert nx["expected_cents"] == r["shortfall_cents"], (nx["expected_cents"], nx.get("expected_basis"))
    w.store.close()


def one_amount(w: World, host: str, tmp_path, monkeypatch, fid: str, today: str = "2026-09-01") -> dict:
    """One item's amount as each reader shows it: the list row (findings.shortfall_cents), the drawer's next step
    (story._expected), the Worklist export's Amount ($) and Ask's dollars, on the server's store or the serverless host's
    dashboard copy (closes the World's store)."""
    import csv
    import io

    from remitwatch import api_chat, ask_items, story
    from tests.test_dispute_after_corrected_limit import _send_site
    row = w.rows("finding_id=?", fid)[0]
    out = {"list": row["shortfall_cents"],
           "drawer": story.explain(w.store.conn, fid, today=today)["next_step"]["expected_cents"]}
    c = _send_site(w, host, tmp_path, monkeypatch, today)
    monkeypatch.setattr(api_chat, "_MASKER", {"at": 0.0, "db": None, "names": frozenset(), "keep": frozenset()})
    rows = [x for x in csv.DictReader(io.StringIO(c.get("/api/findings.csv?view=worklist").text))
            if x["Claim ID"] == row["patient_control_number"] and x["Code"] == row["procedure_code"]]
    assert len(rows) == 1, rows
    out["export"] = round(float(rows[0]["Amount ($)"]) * 100)
    out["ask"] = round(ask_items.item_answer(fid, "all")["dollars"] * 100)
    return out


@pytest.mark.parametrize("host", ["server", "serverless"])
def test_the_list_the_drawer_the_export_and_ask_show_the_new_answers_price(host, tmp_path, monkeypatch):
    w = World(tmp_path, "file" if host == "server" else "compact")
    _taken_then_priced(w, cut=False)
    w.run()
    got = one_amount(w, host, tmp_path, monkeypatch, _taken_item(w)["finding_id"])
    assert got == {"list": 30000, "drawer": 30000, "export": 30000, "ask": 30000}, got


# ======================================================================== a rate record of lines that agree on no amount
BIGCO = {"payer": "BIGCO HEALTH", "payer_id": "BIG01"}
SPREAD_DAY, SPREAD_TODAY = "20260302", "2026-05-01"


def _spread(w: World, amounts: list[str]) -> None:
    """The release review's amounts-3: a commercial plan (filed CI) with 25 clean visits of another code, its 2026
    new-patient visits (99203) allowed at `amounts`, and two denials of the code: a missing authorization (CO-197, which
    detection sizes) and a missing referral put on the member (PR-288, archive rule 8, which shows the payer's rate)."""
    from tests.test_features import claim, clean_visits, svc
    d = SPREAD_DAY
    book = clean_visits(1, 25, "99214", "223.65", "117.60", cfi="CI", plan="", dos=d)
    paid = [claim(100 + i, svc("99203", "210.00", a, a, f"CAS*CO*45*{210 - float(a):.2f}~", dos=d), cfi="CI", plan="", dos=d)
            for i, a in enumerate(amounts)]
    denied = [claim(300, svc("99203", "210.00", "0.00", None, "CAS*CO*197*210.00~", dos=d), cfi="CI", plan="", dos=d),
              claim(301, svc("99203", "210.00", "0.00", None, "CAS*PR*288*210.00~", dos=d, mods="25"), cfi="CI", plan="", dos=d)]
    w.remit(book + paid + denied, "20260410", **BIGCO)
    w.run(today=SPREAD_TODAY)


def _spread_items(w: World) -> dict[str, dict]:
    return {r["signal"]: r for r in w.rows("procedure_code='99203' AND signal IN ('DENIED_AUTH', 'DENIED_REFERRAL')")}


# four, five and six lines that agree on no amount, one line in five or six at $200: their middle ($60, $70, $70: of an
# even count, the lower of the two middle amounts, tests/test_even_count_middle.py)
LOWER = " (the lower of the two middle amounts)"
SPREAD = [(["50.00", "60.00", "70.00", "200.00"], 6000, LOWER + ", too few and too far apart"),
          (["50.00", "60.00", "70.00", "80.00", "200.00"], 7000, ", too far apart"),
          (["50.00", "60.00", "70.00", "80.00", "90.00", "200.00"], 7000, LOWER + ", too far apart")]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("amounts,middle,why", SPREAD, ids=["four", "five", "six"])
def test_lines_that_agree_on_no_amount_size_a_denial_by_their_middle_never_their_highest(tmp_path, kind, amounts, middle, why):
    """Five lines make a rate record, but a usual rate needs a clear majority of them at one amount (FULL_SHARE, as the
    underpayment rule reads it). With each amount on one line, the record's mode is only the highest of the tied amounts:
    five lines sized the denial at $200.00, "usual 2026 rate (n=5)", about three times what the plan paid on the other
    four, where four lines gave their middle. Such lines are now read as lines too far apart for a rate, however
    many: the denial is worth their middle in the list and the drawer, and so is the payer's rate rule 8 shows beside the
    missing referral."""
    from remitwatch import story
    w = World(tmp_path, kind)
    _spread(w, amounts)
    got = _spread_items(w)
    auth, ref = got["DENIED_AUTH"], got["DENIED_REFERRAL"]
    basis, ref_ev = ev(auth).get("basis") or "", ev(ref)
    assert (auth["expected_cents"], auth["shortfall_cents"]) == (middle, middle), (auth["expected_cents"], basis)
    assert "usual" not in basis and f"the middle of its {len(amounts)} lines that year{why} for a rate of its own" in basis, basis
    assert story.next_step(w.store.conn, auth["finding_id"], today=SPREAD_TODAY)["expected_cents"] == middle
    assert ref_ev.get("payer_rate_cents") == middle and "usual" not in ref_ev.get("payer_rate_basis", ""), ref_ev
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_five_lines_with_a_clear_majority_are_still_the_usual_rate(tmp_path, kind):
    """The guard: three of five at $70.00 (FULL_SHARE) is the plan's usual rate, and sizes both denials."""
    w = World(tmp_path, kind)
    _spread(w, ["70.00", "70.00", "70.00", "80.00", "200.00"])
    got = _spread_items(w)
    auth, ref = ev(got["DENIED_AUTH"]), ev(got["DENIED_REFERRAL"])
    assert got["DENIED_AUTH"]["shortfall_cents"] == 7000 and ref.get("payer_rate_cents") == 7000, (auth, ref)
    assert "usual 2026 rate for 99203" in auth.get("basis", "") and "usual 2026 rate" in ref.get("payer_rate_basis", ""), (auth, ref)
    w.store.close()


@pytest.mark.parametrize("host", ["server", "serverless"])
def test_the_list_the_drawer_the_export_and_ask_show_the_middle_of_five_lines(host, tmp_path, monkeypatch):
    w = World(tmp_path, "file" if host == "server" else "compact")
    _spread(w, ["50.00", "60.00", "70.00", "80.00", "200.00"])
    got = one_amount(w, host, tmp_path, monkeypatch, _spread_items(w)["DENIED_AUTH"]["finding_id"], today=SPREAD_TODAY)
    assert got == {"list": 7000, "drawer": 7000, "export": 7000, "ask": 7000}, got


# ======================================================================== 2. a denied procedure ranked with its day (K14, K12)
HUMANA_MA = {"payer": "HUMANA", "payer_id": "61101"}


def _humana_rates(w: World, year: str = "2026") -> None:
    """Humana's Medicare Advantage plan (filing indicator 16): 14041 $800.00, 14040 $650.00, 17311 $580.00, its own rates."""
    d = f"{year}0310"
    w.remit(usual("14041", "900.00", "800.00", 300, payer_cfi="16", dos=d) + usual("14040", "714.09", "650.00", 330, payer_cfi="16", dos=d)
            + usual("17311", "615.92", "580.00", 360, payer_cfi="16", dos=d), f"{year}0320", **HUMANA_MA)


@pytest.mark.parametrize("kind", KINDS)
def test_a_denied_procedure_beside_the_days_higher_one_is_worth_its_second_procedure_share(tmp_path, kind):
    """The review's 9e3c6cc9: Humana's MA plan paid the 14041 in full and the 17311 at half on one claim, and denied the
    14040 CO-236 (bundled). Paid on appeal, the 14040 is the second procedure of the day: half of Humana's own $650.00 =
    $325.00 (before: its full rate). An add-on (17312) is never ranked."""
    w = World(tmp_path, kind)
    _humana_rates(w)
    lines = (sv("14041", "900.00", "800.00", 1, "CAS*CO*45*100.00~", DOS, allowed="800.00", mods="79")
             + sv("17311", "615.92", "290.00", 1, "CAS*CO*45*325.92~", DOS, allowed="290.00", mods="79")
             + sv("14040", "714.09", "0.00", 1, "CAS*CO*236*714.09~", DOS, mods="79:59"))
    w.remit([clm("CB0000710C017", "1", "2230.01", "1090.00", lines, who=who(710), payer_ctl="HM710", dos=DOS)
             .replace("*0.00*12*", "*0.00*16*", 1)], "20260420", **HUMANA_MA)
    w.run()
    got = w.rows("patient_control_number='CB0000710C017' AND procedure_code='14040'")
    print([(r["signal"], r["shortfall_cents"], ev(r).get("basis")) for r in got])
    assert [(r["signal"], r["shortfall_cents"]) for r in got] == [("PROCEDURE_BUNDLED", 32500)]
    basis = ev(got[0])["basis"]
    assert "rank 2" in basis and "14041" in basis, basis
    w.store.close()


def _anthem_day(w: World, *, member: str, last: str = "SAMPLE", first: str = "MARY", other: tuple = ("14021", "2500.00", "900.00"),
                dos: str = DOS, year: str = "2026", mohs_n: int = 25) -> None:
    """Anthem's usual rates (14021 $900.00, 17311 $660.00, 11102 $100.00), then one patient's day with one clinician: on an
    office claim the 17311 is denied CO-16 (missing information, nothing allowed); on the surgery center's claim, another
    bill the same day, `other` (code, charge, allowed) is paid in full. The office claim names the patient under member id
    482913570; the other claim under `member`, with the name `last`, `first`."""
    d = f"{year}0310"
    w.remit(usual("14021", "2500.00", "900.00", 400, dos=d) + usual("17311", "1500.00", "660.00", 430, n=mohs_n, dos=d)
            + usual("11102", "250.00", "100.00", 460, dos=d), f"{year}0320")
    office = clm("CB0000720C017", "1", "1500.00", "0.00", sv("17311", "1500.00", "0.00", 1, "CAS*CO*16*1500.00~", dos),
                 who="SAMPLE*MARY****MI*482913570", payer_ctl="AN720", dos=dos)
    code, charge, allowed = other
    co = f"{float(charge) - float(allowed):.2f}"
    center = clm("CB0000721C017", "1", charge, allowed, sv(code, charge, allowed, 1, f"CAS*CO*45*{co}~", dos, allowed=allowed),
                 who=f"{last}*{first}****MI*{member}", payer_ctl="AN721", dos=dos)
    w.remit([office, center], f"{year}0420" if dos[:4] == year else f"{int(year) + 1}0120")


def _office_denial(w: World) -> dict:
    got = w.rows("patient_control_number='CB0000720C017' AND procedure_code='17311'")
    assert len(got) == 1, [(r["signal"], r["shortfall_cents"]) for r in got]
    return got[0]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("dos,year", [(DOS, "2026"), ("20240229", "2024"), ("20251231", "2025")])
def test_a_denied_procedure_is_ranked_with_the_patients_other_claim_of_the_day(tmp_path, kind, dos, year):
    """The 17311 denied on the office claim is the second procedure of the day: the patient's 14021 at the surgery center,
    the same clinician and payer, another bill, is worth more. Anthem writes the member id there with its plan prefix
    (XQZ482913570) and without it on the office claim: one person by the name. Half of $660.00 = $330.00 (before: $660.00).
    A leap day and a year's last day (paid in the new year) rank the same way."""
    w = World(tmp_path, kind)
    _anthem_day(w, member="XQZ482913570", dos=dos, year=year)
    w.run(today=f"{int(year) + (1 if dos.endswith('1231') else 0)}-06-01")
    r = _office_denial(w)
    print(r["signal"], r["shortfall_cents"], ev(r).get("basis"))
    assert r["shortfall_cents"] == 33000
    assert "patient's other claim" in ev(r)["basis"], ev(r)["basis"]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_second_procedure_sized_by_the_payers_few_own_amounts_stays_at_its_share(tmp_path, kind):
    """Anthem paid the 17311 only three times ($660.00 each): too few lines for a rate of its own, but its own amounts size
    a denial, never below the least it paid (a floor). The floor is for a first procedure: the 17311 is the day's second
    (the 14021 on the patient's other claim), so its share, $330.00, is not raised back to $660.00."""
    w = World(tmp_path, kind)
    _anthem_day(w, member="XQZ482913570", mohs_n=3)
    w.run()
    r = _office_denial(w)
    print(r["shortfall_cents"], ev(r).get("basis"))
    assert r["shortfall_cents"] == 33000, ev(r).get("basis")
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("member,last,first,other,worth,why", [
    ("Q99887766A", "OTHERPERSON", "JOHN", ("14021", "2500.00", "900.00"), 66000, "another person's claim that day"),
    ("Q99887766A", "SAMPLE", "MARY", ("14021", "2500.00", "900.00"), 66000, "the same name under another member number: two people"),
    ("XQZ482913570", "SAMPLE", "MARY", ("11102", "250.00", "100.00"), 61000, "the other procedure is worth less"),
])
def test_a_denied_procedure_keeps_its_full_rate_when_it_is_the_days_highest(tmp_path, kind, member, last, first, other, worth, why):
    """Controls: the 17311 keeps Anthem's full $660.00 when the other claim is another person's. When the patient's other
    procedure that day is worth less (an 11102, $100.00 already paid in full), the 17311 is still the day's first, at its
    full price; paying it, Anthem takes half off the 11102 it paid as the first: the day is short $660.00 less $50.00."""
    w = World(tmp_path, kind)
    _anthem_day(w, member=member, last=last, first=first, other=other)
    w.run()
    assert _office_denial(w)["shortfall_cents"] == worth, why
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_denied_whole_sizes_its_second_procedure_at_its_share(tmp_path, kind):
    """The review's fef33ec4 shape: Anthem denied a whole claim (status 4) of 17000 and 17110 (and the add-on 17003, units
    of its own). Its usual rates: 17000 $90.00, 17110 $80.00, 17003 $15.00 a lesion. Paid, the 17110 is the second
    procedure: $90.00 + $40.00 + 3 x $15.00 = $175.00 (before: $215.00)."""
    w = World(tmp_path, kind)
    w.remit(usual("17000", "150.00", "90.00", 500) + usual("17110", "150.00", "80.00", 530) + usual("17003", "30.00", "15.00", 560),
            "20260320")
    lines = (sv("17000", "150.00", "0.00", 1, "CAS*CO*22*150.00~", DOS, mods="59") + sv("17110", "150.00", "0.00", 1, "CAS*CO*22*150.00~", DOS)
             + sv("17003", "90.00", "0.00", 3, "CAS*CO*22*90.00~", DOS, mods="59"))
    w.remit([clm("CB0000740C017", "4", "390.00", "0.00", lines, who=who(740), payer_ctl="AN740", dos=DOS)], "20260420")
    w.run()
    got = w.rows("signal='CLAIM_DENIED_UNPAID' AND patient_control_number='CB0000740C017'")
    print([(r["shortfall_cents"], ev(r).get("rate_expected")) for r in got])
    assert [r["shortfall_cents"] for r in got] == [17500]
    w.store.close()


# ======================================================================== 3. a claim no payer answered, priced line by line (K14)
from tests.test_837_sends import _chased, _visits, clm837, send  # noqa: E402
from tests.test_features import NPI, claim, svc  # noqa: E402

NP_NPI, MD_NPI = "1999999995", NPI


def _by_npi(x: str, npi: str) -> str:
    """A remittance claim naming another rendering clinician (NM1*82) than the builders' own."""
    return x.replace(f"XX*{NPI}~", f"XX*{npi}~")


def _with_clinician(x837: str, npi: str) -> str:
    """An 837 claim naming its rendering clinician (2310B NM1*82)."""
    return x837.replace("~LX*1~", f"~NM1*82*1*PROVIDER*TEST****XX*{npi}~LX*1~", 1)


def _lines(r: dict) -> list:
    return ev(r)["lines"]


@pytest.mark.parametrize("kind", KINDS)
def test_lines_with_no_rate_of_the_payers_own_are_ranked_for_the_multiple_procedure_share(tmp_path, kind):
    """The review's 80b1965b: Cigna has a rate of its own for 99213 only, so the claim's 11308 and two 11307s (one with
    -76) are each priced by Cigna's own level against the fee schedule. Those were never ranked: each counted whole. The
    11308 is the day's highest procedure and stays whole; each 11307 is a later procedure, at half (before: whole)."""
    from tests.test_837_sends import _remits, _store
    s = _store(tmp_path, kind)
    cigna = [claim(600 + i, svc("99213", "156.66", "60.72", "60.72", "CAS*CO*45*95.94~", dos="20261020"), dos="20261020") for i in range(25)]
    _remits(s, tmp_path, cigna + _visits(), "20261110", payer="CIGNA", payer_id="62308")
    _remits(s, tmp_path, _visits(start=40), "20261110")
    send(s, tmp_path, [clm837("CB0000P10C017", [("99213", "156.66", "20260914", "25"), ("11308", "228.18", "20260914"),
                                                ("11307", "213.54", "20260914"), ("11307", "213.54", "20260914", "76")],
                              payer=("CIGNA", "62308"))], "20260915")
    found = _chased(s, "t1")
    r = found["CB0000P10C017"]
    det = Detector(s, run_id="probe")
    det.load()
    det.build_baselines()
    line = {"payer_group": "Cigna", "payer_kind": "commercial", "year": "2026", "provider_tier": "unknown", "pos_class": "office",
            "modifiers_list": []}
    whole = {c: det.no_rate_size(line, c, int(float(ch) * 100), 1)[0] for c, ch in (("11307", "213.54"), ("11308", "228.18"))}
    got = {(x[0], i): x[3] for i, x in enumerate(_lines(r))}
    print(got, whole, ev(r).get("line_basis"))
    assert whole["11307"] and whole["11308"] > whole["11307"]
    assert sorted(v for (c, _i), v in got.items() if c == "11307") == [int(round(whole["11307"] * 0.5))] * 2
    assert [v for (c, _i), v in got.items() if c == "11308"] == [whole["11308"]]
    assert r["expected_cents"] == sum(got.values())
    assert sum("rank 2" in b or "rank 3" in b for b in ev(r)["line_basis"]) == 2, ev(r)["line_basis"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_nurse_practitioners_unanswered_claim_is_priced_at_the_payers_pa_np_rate(tmp_path, kind):
    """The review's 653c1879: a claim the 837 names a nurse practitioner on (2310B), never answered, was priced at the
    physician rate. Medicare's payments show the clinician's type (85 percent of the physician's 99213); Anthem pays its
    PAs and NPs $102.00 for 99213 against $120.00. The claim is sized at $102.00 (before: $120.00); a physician's claim
    beside it keeps $120.00."""
    from tests.test_837_sends import _remits, _store
    s = _store(tmp_path, kind)
    medicare = ([_by_npi(claim(700 + i, svc("99213", "120.00", "80.00", "100.00", "CAS*CO*45*20.00~CAS*PR*2*20.00~")), MD_NPI) for i in range(3)]
                + [_by_npi(claim(710 + i, svc("99213", "120.00", "68.00", "85.00", "CAS*CO*45*35.00~CAS*PR*2*17.00~")), NP_NPI) for i in range(3)])
    _remits(s, tmp_path, medicare, "20260415", payer="KY MEDICARE", payer_id="MCRKY")
    anthem = ([_by_npi(claim(720 + i, svc("99213", "156.66", "120.00", "120.00", "CAS*CO*45*36.66~")), MD_NPI) for i in range(25)]
              + [_by_npi(claim(750 + i, svc("99213", "156.66", "102.00", "102.00", "CAS*CO*45*54.66~")), NP_NPI) for i in range(12)])
    _remits(s, tmp_path, anthem + _visits(), "20261110")
    send(s, tmp_path, [_with_clinician(clm837("CB0000P20C017", [("99213", "156.66", "20260914")]), NP_NPI),
                       _with_clinician(clm837("CB0000P21C017", [("99213", "156.66", "20260914")]), MD_NPI)], "20260915")
    found = _chased(s, "t1")
    print({k: (v["expected_cents"], ev(v).get("line_basis"), ev(v).get("clinician_type")) for k, v in found.items()})
    assert found["CB0000P20C017"]["expected_cents"] == 10200
    assert ev(found["CB0000P20C017"]).get("clinician_type") == "nonphysician"
    assert found["CB0000P21C017"]["expected_cents"] == 12000
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("day, npi_known, expected", [
    ("2026-04-08", True, 11043),     # a Kentucky day (the NP's Medicare claims that day went to Kentucky's carrier): in full
    ("2026-05-08", True, 9387),      # an Indiana day: 85 percent
    ("2026-06-15", True, 9387),      # a day of no known state: the lower
    ("2026-04-08", False, 9387),     # the claim names no clinician: the state cannot be read, the lower
])
def test_an_unanswered_np_claim_is_priced_at_the_rate_of_the_state_of_the_visit(tmp_path, kind, day, npi_known, expected):
    """The review's b23ad740 (as measured after the K14 change): UnitedHealthcare pays its NPs in full in Kentucky's
    offices and 85 percent ($93.87 of $110.43) in Indiana's. An NP's claim no payer answered was priced at the lower rate
    for want of the visit's state, though the NP's Medicare claims of that day show Kentucky. The priced line carries the
    claim's clinician and date, so the state is read as for an answered line."""
    from tests.test_plan_rates import DR, NR, medicare, visit
    from tests.test_sizes_and_rates import DOC, NP, World as RateWorld
    w = RateWorld(tmp_path, kind)
    ky = [f"202604{d:02d}" for d in range(1, 21)]
    ind = [f"202605{d:02d}" for d in range(1, 21)]
    w.remit(medicare(1, 25, DOC, "127.80", DR) + [visit(40 + k, "99214", "223.65", "108.63", npi=NP, prov=NR, cfi="MB", dos=d)
                                                  for k, d in enumerate(ky)], "20260601", payer="KY MEDICARE", payer_id="15102")
    w.remit([visit(70 + k, "99214", "223.65", "108.63", npi=NP, prov=NR, cfi="MB", dos=d) for k, d in enumerate(ind)],
            "20260601", payer="IN MEDICARE", payer_id="00630")
    uhc = ([visit(100 + k, "99214", "223.65", "110.43", dos="20260410") for k in range(20)]
           + [visit(200 + k, "99214", "223.65", "110.43", npi=NP, prov=NR, dos=d) for k, d in enumerate(ky[:15])]
           + [visit(300 + k, "99214", "223.65", "93.87", npi=NP, prov=NR, dos=d) for k, d in enumerate(ind[:12])])
    w.remit(uhc, "20260610", payer="UNITEDHEALTHCARE", payer_id="UHCTEST")
    det = w.run(today="2026-07-15")
    grp = next(l["payer_group"] for l in det.lines if l.get("payer_id") == "UHCTEST")
    where = {"rendering_provider_npi": NP} if npi_known else None
    got = det.price_unanswered_lines(grp, "commercial", "2026", [("99214", day, 22365, 1, None)], tier="nonphysician", where=where)
    assert got[0][3] == expected, got
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("code, listed", [("99213", True), ("J3490", False)], ids=["on Medicare's price list", "on no list"])
def test_a_payer_with_no_remittance_and_nothing_in_ema_has_no_yardstick(tmp_path, kind, code, listed):
    """A claim to a payer no remittance of which is on file, with no EMA postings of its answers: no amount of its own
    prices it. Medicare's price list does where it has the code, and the item says so (the hand read of 24 Dec 2026: a claim is
    named with what the store knows best of it). A code no list prices has no yardstick, and ranks last (rule 4). Before both:
    other commercial plans' typical amount for the code sized it as if it were this payer's."""
    from tests.test_837_sends import _remits, _store
    s = _store(tmp_path, kind)
    others = [claim(800 + i, svc("99213", "156.66", "75.00", "75.00", "CAS*CO*45*81.66~")) for i in range(12)]
    _remits(s, tmp_path, others + _visits(), "20261110")
    send(s, tmp_path, [clm837("CB0000P30C017", [(code, "156.66", "20260914")], payer=("ZEPHYR TEST PLAN", "ZT001"))], "20260915")
    found = _chased(s, "t1")
    r = found.get("CB0000P30C017")
    assert r is not None, "a claim no payer answered stays listed whatever its size"
    print(r["expected_cents"], r["shortfall_cents"], ev(r).get("line_basis"), r.get("recovery_basis"))
    if listed:
        fee = medicare_amount("2026", "KY", code)
        assert (r["expected_cents"], r["shortfall_cents"]) == (fee, fee) and fee != 7500, (r["expected_cents"], fee)
        assert any("no price of" in b and "Medicare's price list (2026)" in b for b in ev(r)["line_basis"]), ev(r)["line_basis"]
    else:
        assert r["expected_cents"] is None and r["shortfall_cents"] is None
        assert any("no yardstick" in b or "no price for J3490 on file" in b for b in ev(r)["line_basis"]), ev(r)["line_basis"]
        assert "no yardstick" in (r.get("recovery_basis") or "").lower(), r.get("recovery_basis")
    s.close()


def _ema_world(tmp_path, kind: str):
    """A store with EMA's postings summary (ema_lines) and Anthem's and Humana's remittances (their own rates)."""
    from remitwatch import ema_reports as er
    w = World(tmp_path, kind)
    er.ensure_schema(w.store.conn)
    w.remit(usual("99213", "156.66", "75.00", 900, n=12), "20260320")
    w.remit(usual("99212", "120.00", "55.00", 920, payer_cfi="16", n=12), "20260320", **HUMANA_MA)
    return w


def _ema_line(conn, link: int, cpt: str, allowed: int | None, *, group: str, person: int, svc: str = "2026-05-04", units: float = 1,
              charges: int | None = None, role: str = "primary") -> None:
    """One line of EMA's postings summary, and the payer's payment EMA posted for it with the allowed amount (None: nothing
    posted yet). The summary's own allowed column adds up every posting row of the line (three here: the charge, the
    payment and its adjustment), above the charge, as on the real reports: no allowed amount to price by."""
    charges = charges if charges is not None else max(20000, 2 * (allowed or 0))
    conn.execute("""INSERT INTO ema_lines (link, svc, cpt, person, payer_group, payer_kind, units, charges, ins_charges, allowed,
                                           status_class, facility, balance)
                    VALUES (?,?,?,?,?,'other',?,?,?,?,?,0,?)""",
                 (link, svc, cpt, person, group, units, charges, charges, 3 * allowed if allowed else None, "paid" if allowed else "pending",
                  0 if allowed else charges))
    if allowed:
        conn.execute("""INSERT INTO ema_line_payments (link, svc, cpt, check_no, posted, payer, payer_group, role, ins_paid, rows, allowed)
                        VALUES (?,?,?,?,?,?,?,?,?,1,?)""",
                     (link, svc, cpt, f"PAPER-{link}", svc, group, group, role, int(allowed * 0.8), allowed))
    conn.commit()


@pytest.mark.parametrize("kind", KINDS)
def test_a_payer_with_no_remittance_is_priced_by_the_patients_own_allowed_amounts_in_ema(tmp_path, kind):
    """The review's SIHO items (3b847ce1, 5cd0f45d): no remittance of the payer is on file, but EMA posted its answers to
    the patient's earlier sessions: 77436 allowed $101.74, 77437 $136.36, 77600 $390.80 on most of them (one session at
    other amounts). The unanswered session is worth those: $628.90 (before: other commercial plans' typical amounts). EMA
    names the payer by its network; the claim's payer group is its own. Without the patient's own lines, the payer's lines
    for the code size it (three at least); with neither, no yardstick."""
    w = _ema_world(tmp_path, kind)
    c = w.store.conn
    net = "Sagamore Test Network"
    for i, (a, b, d) in enumerate([(10174, 13636, 39080)] * 4 + [(7139, 9569, 50756)]):
        for cpt, amt in (("77436", a), ("77437", b), ("77600", d)):
            _ema_line(c, 5000 + i, cpt, amt, group=net, person=77, svc=f"2026-05-0{i + 1}")
    for cpt in ("77436", "77437", "77600"):
        _ema_line(c, 5100, cpt, None, group=net, person=77, svc="2026-06-11")
    # another patient's sessions with the same payer: the payer's own amounts for 77436, three lines
    for i in range(3):
        _ema_line(c, 5200 + i, "77436", 9900, group=net, person=88, svc=f"2026-04-0{i + 1}")
    det = Detector(w.store, run_id="probe")
    det.load()
    det.build_baselines()
    keys = det._ema_keys_of(5100)
    assert keys == {"person": ("p", 77), "group": net}
    lines = [("77436", "2026-06-11", 12717, 1, []), ("77437", "2026-06-11", 17045, 1, []), ("77600", "2026-06-11", 86123, 1, [])]
    bases: list = []
    got = det.price_unanswered_lines("Zephyr Test Plan", "other", "2026", lines, ema=keys, bases=bases)
    print(got, bases)
    assert [x[3] for x in got] == [10174, 13636, 39080] and sum(x[3] for x in got) == 62890
    assert all("patient's own allowed amount" in b for b in bases)
    # another patient of the payer, no session of their own: the payer's own amounts for the code (three lines), else none
    bases = []
    got = det.price_unanswered_lines("Zephyr Test Plan", "other", "2026", lines, ema={"person": ("p", 99), "group": net}, bases=bases)
    print(got, bases)
    assert got[0][3] == 10174 and "allowed amount for 77436 in EMA" in bases[0]     # 9 lines of the payer's: the commonest
    got = det.price_unanswered_lines("Zephyr Test Plan", "other", "2026", lines, ema=None, bases=(bases := []))
    assert [x[3] for x in got] == [None, None, None] and all("no yardstick" in b for b in bases), bases
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_medicare_advantage_plans_own_fee_in_ema_comes_before_medicares_fee(tmp_path, kind):
    """Humana's MA plan has remittances on file but no rate of its own for 99214 (it is priced by Medicare's fee
    otherwise). EMA's postings show Humana's own allowed amount for 99214 on three lines ($118.00): that is its fee, used
    before Medicare's. A code EMA does not show either keeps Medicare's fee."""
    w = _ema_world(tmp_path, kind)
    c = w.store.conn
    w.remit(usual("99214", "223.65", "130.00", 940, n=12), "20260320", **KY)
    for i in range(3):
        _ema_line(c, 6000 + i, "99214", 11800, group="Humana Medicare Advantage", person=50 + i)
    det = Detector(w.store, run_id="probe")
    det.load()
    det.build_baselines()
    bases: list = []
    got = det.price_unanswered_lines("Humana Medicare Advantage", "medicare_advantage", "2026",
                                     [("99214", "2026-06-11", 22365, 1, []), ("99213", "2026-06-11", 15666, 1, [])], bases=bases)
    print(got, bases)
    assert got[1][3] == 11800 and "Humana Medicare Advantage's allowed amount for 99214 in EMA" in bases[1]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_price_ema_shows_beside_a_dearer_procedure_of_the_day_is_no_yardstick(tmp_path, kind):
    """The hand read of 29 Dec 2026: a claim the VA never answered took the patient's own $30.67 for 17000 as its full price and halved it
    again, though the VA had allowed that beside a dearer biopsy: half of its $61.33. A procedure's allowed amount is the payer's price
    only where nothing dearer was done to the patient that day: the patient's own cut one is left out, then the payer's cut ones, and a
    payer whose every line was cut has no price of its own in EMA."""
    w = _ema_world(tmp_path, kind)
    c = w.store.conn
    net = "Ridgeway Test Network"

    def day(i, person, svc, *lines):
        for cpt, amt in lines:
            _ema_line(c, i, cpt, amt, group=net, person=person, svc=svc)
    day(7000, 55, "2026-04-01", ("11102", 8735), ("17000", 3067))       # the patient's own: beside a dearer biopsy
    for i in range(4):                                                   # other patients': most were cut too
        day(7010 + i, 60 + i, "2026-04-02", ("11102", 8735), ("17000", 3067), ("17110", 4000))
    for i in range(3):                                                   # and three were done alone
        day(7020 + i, 70 + i, "2026-04-03", ("17000", 6133))
    det = Detector(w.store, run_id="probe")
    det.load()
    det.build_baselines()

    def price(cpt, charge):
        got = det.price_unanswered_lines("Zephyr Test Plan", "other", "2026", [(cpt, "2026-06-11", charge, 1, [])],
                                         ema={"person": ("p", 55), "group": net}, bases=(bases := []))
        return got[0][3], bases[0]
    amount, basis = price("17000", 12000)
    assert amount == 6133 and "3 of its 3 lines" in basis, (amount, basis)
    assert price("11102", 20000)[0] == 8735         # the day's dearest keeps its amount, the patient's own
    assert price("17110", 15000)[0] is None         # nothing but cut amounts: no price of the payer's own
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("other, other_charge, first", [
    ("14060", 130000, "14060"),     # worth more on the fee schedule, though charged less: the 17311 is the later procedure
    ("11102", 25000, "17311"),      # worth less there: the 17311 stays the day's first
    ("15824", 300000, "15824"),     # not on the fee schedule: the procedures ranked by their charges, the 15824's higher
    ("15824", 90000, "17311"),      # by their charges, the 17311's higher
    ("15824", None, "15824"),       # neither scale places it: the priced line takes the later share, the smaller amount
])
def test_a_procedure_no_yardstick_prices_still_takes_its_place_in_the_days_ranking(tmp_path, kind, other, other_charge, first):
    """The checker's finding on this unit (2026-12-02, ee491fbf): a claim no payer answered, to a payer with no remittance on
    file, held a 14060 that nothing prices and a 17311 EMA's postings price at $660.00. The 14060 was left out of the
    multiple-procedure ranking, so the 17311 was priced as the day's first, at its full rate. The payer ranks every
    procedure by its own fees, which are not on file for the 14060: the claim's procedures are ranked on one scale those
    fees follow, Medicare's fee schedule, else the charges, and a procedure neither places ranks first (its size is not
    known, so the priced line is held to the smaller, later share). Since 24 Dec 2026 the 14060 is worth what the store knows
    best of it, Medicare's price for its place in the day; a code no list prices (15824) stays unpriced. Each basis says why."""
    w = _ema_world(tmp_path, kind)
    c = w.store.conn
    net = "Ridgeway Test Network"
    for i in range(3):
        _ema_line(c, 6100 + i, "17311", 66000, group=net, person=55, svc=f"2026-04-0{i + 1}")
    det = Detector(w.store, run_id="probe")
    det.load()
    det.build_baselines()
    bases: list = []
    got = det.price_unanswered_lines("Zephyr Test Plan", "other", "2026",
                                     [(other, "2026-06-11", other_charge, 1, []), ("17311", "2026-06-11", 140000, 1, [])],
                                     ema={"person": ("p", 55), "group": net}, bases=bases)
    print(got, bases)
    by, why = {x[0]: x[3] for x in got}, {x[0]: b for x, b in zip(got, bases)}
    fee = medicare_amount("2026", "KY", other)
    if fee:
        assert by[other] == (fee if first == other else round(fee * 0.5)) and "Medicare's price list (2026)" in why[other], (by, why)
    else:
        assert by[other] is None and "no yardstick" in why[other], (by, why)
    assert by["17311"] == (66000 if first == "17311" else 33000)
    if first == "17311":
        assert "rank" not in why["17311"], why["17311"]
    else:
        assert "rank 2 -> 50%" in why["17311"] and other in why["17311"].split("rank 2", 1)[1], why["17311"]
    w.store.close()


def _unsized_claim_world(tmp_path, kind: str, monkeypatch):
    """EMA's postings, and no remittance of Testcare Health on file: the patient's earlier visit (EMA claim 7, January 5),
    a 17311 Testcare allowed $660.00 and paid $528.00; then claim 8 (March 2), a 15824 charged $1,500.00 and a 17311
    charged $1,400.00, never answered. Nothing prices the 15824, not Medicare's list either."""
    from remitwatch import ema_checks as ec, ema_ledger as el, ema_reports as er
    from tests import ema_fixtures as F
    from tests.test_ema_wiring import adj, charge, denial_world, pay
    import datetime as dt
    monkeypatch.setattr(er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    for k in ("VERCEL", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_CLAIM_URL", "REMITWATCH_EMA_PAYER_ALIASES", "REMITWATCH_EMA_LEDGER",
              "REMITWATCH_EMA_REPORT_KEEP"):
        monkeypatch.delenv(k, raising=False)
    ec._LAST_POST.clear()
    s = Store(str(tmp_path / "s.sqlite")) if kind == "file" else Store(":memory:", compact=True)
    er.ensure_schema(s.conn)
    s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", ("ab" * 32,))
    s.conn.commit()
    lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))
    D = dt.date
    kw = dict(payer=F.PAYERS["commercial"], primary=F.PAYERS["commercial"])
    first = dict(svc=D(2026, 1, 5), patient=2, cpt="17311")
    rows = [charge(F.link_no(7), amount=1400, posted=D(2026, 1, 6), **first, **kw),
            pay(F.link_no(7), "PAPER-7", 528, posted=D(2026, 1, 20), allowed=660, **first, **kw),
            adj(F.link_no(7), "CO-45", 740, posted=D(2026, 1, 20), contractual=True, **first, **kw)]
    for code, amount in (("15824", 1500), ("17311", 1400)):
        rows.append(charge(F.link_no(8), cpt=code, amount=amount, patient=2, svc=D(2026, 3, 2), posted=D(2026, 3, 4),
                           status="Payment Pending", **kw))
    # Testcare's answers to another patient reach April 20 in EMA's postings: claim 8 was due an answer by then
    rows.append(pay(F.link_no(9), "PAPER-9", 80, patient=1, posted=D(2026, 4, 20), **kw))
    denial_world(s, lg, tmp_path, rows)
    lg.close()
    return s, F


@pytest.mark.parametrize("kind", KINDS)
def test_an_unanswered_claim_sized_in_part_says_so_and_is_ranked_by_the_part_it_can_size(tmp_path, kind, monkeypatch):
    """The checker's finding on this unit (2026-12-02, ee491fbf), through the whole run: the claim's 15824 has no yardstick.
    Its line keeps no amount (never $0.00, which reads as nothing owed), the evidence names it with its charge (a visible
    gap, rule 1), the 17311 beside it is the day's later procedure ($330.00), and the item's rank says it was sized in part
    (rule 4: ranked by the part it can size, with the basis shown). Before: the 15824 at $0.00, the 17311 at its full
    $660.00, and a rank that read as if the claim were fully sized."""
    s, F = _unsized_claim_world(tmp_path, kind, monkeypatch)
    Detector(s, run_id="t1", today="2026-05-08").run()
    s.conn.row_factory = None
    cols = [r[1] for r in s.conn.execute("PRAGMA table_info(findings)")]
    got = [dict(zip(cols, r)) for r in s.conn.execute("SELECT * FROM findings WHERE signal='NO_ANSWER' AND ema_link=?",
                                                       (F.link_no(8),))]
    assert len(got) == 1, [(g["signal"], g["ema_link"]) for g in got]
    f = got[0]
    e = ev(f)
    print(f["expected_cents"], e["lines"], e.get("line_basis"), e.get("unsized_lines"), f["recovery_basis"])
    assert sorted(tuple(x[:4]) for x in e["lines"]) == [("15824", "2026-03-02", 150000, None), ("17311", "2026-03-02", 140000, 33000)]
    assert f["expected_cents"] == 33000
    assert e["unsized_lines"] == [["15824", "2026-03-02", 150000]]
    basis = f["recovery_basis"] or ""
    assert basis.startswith("Sized in part") and "15824" in basis and "$1,500.00" in basis and "\u2014" not in basis, basis
    assert f["expected_value_cents"] == 33000
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_an_837_claim_sized_in_part_says_so(tmp_path, kind):
    """The same through the 837s' never-answered pass (_emit_open_claim): a claim sent to a Medicare carrier with no
    remittance of its own on file, a 17311 Medicare's rate prices ($600.00, from Kentucky's carrier's remittances) and a
    17380 nothing prices (Medicare pays no 17380 on file, and the fee schedule has no amount for it). By their charges the
    17311 is the day's first, at the full $600.00; the 17380 is named with its charge."""
    from tests.test_837_sends import _remits, _store
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, _visits(), "20261110")
    med = [claim(700 + i, svc("17311", "1400.00", "480.00", "600.00", "CAS*CO*45*800.00*PR*2*120.00~", dos="20260810"),
                 cfi="MB", dos="20260810") for i in range(12)]
    _remits(s, tmp_path, med, "20261110", payer="MEDICARE OF KENTUCKY TEST", payer_id="MKY01")
    send(s, tmp_path, [clm837("CB0000P50C017", [("17380", "300.00", "20260914"), ("17311", "1400.00", "20260914")],
                              payer=("MEDICARE TEST REGION", "MT001"))], "20260915")
    found = _chased(s, "t1")
    r = found["CB0000P50C017"]
    e = ev(r)
    print(r["expected_cents"], e["lines"], e.get("line_basis"), e.get("unsized_lines"), r.get("recovery_basis"))
    assert {x[0]: x[3] for x in e["lines"]} == {"17380": None, "17311": 60000}
    assert e["unsized_lines"] == [["17380", "2026-09-14", 30000]]
    assert (r.get("recovery_basis") or "").startswith("Sized in part") and "17380" in r["recovery_basis"], r.get("recovery_basis")
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("left, expected, in_part", [(50.00, 5000, False), (900.00, 60000, True)])
def test_a_later_payers_claim_sized_by_what_the_first_payer_left_is_not_sized_in_part(tmp_path, kind, left, expected, in_part):
    """The claim of test_an_837_claim_sized_in_part_says_so, sent to the Medicare carrier as the secondary payer after Anthem
    paid and left the patient `left` (AMT*EAF). Left $50.00, under what its priced lines are worth ($600.00): its size is
    what Anthem left, which covers every line, so nothing is left out and its rank does not say sized in part. Left
    $900.00: its size is its lines' own sum, $600.00, which leaves the 17380 out, and it says so."""
    from tests.test_837_sends import _remits, _store
    from tests.test_fx_837 import clm837 as clm837_other
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, _visits(), "20261110")
    med = [claim(700 + i, svc("17311", "1400.00", "480.00", "600.00", "CAS*CO*45*800.00*PR*2*120.00~", dos="20260810"),
                 cfi="MB", dos="20260810") for i in range(12)]
    _remits(s, tmp_path, med, "20261110", payer="MEDICARE OF KENTUCKY TEST", payer_id="MKY01")
    send(s, tmp_path, [clm837_other("CB0000P51C017", [("17380", "300.00", "20260914"), ("17311", "1400.00", "20260914")],
                                    payer=("MEDICARE TEST REGION", "MT001"), resp="S",
                                    other={"payer": ("ANTHEM", "ANTHM"), "paid": 400.00, "left": left})], "20260915")
    r = _chased(s, "t1")["CB0000P51C017"]
    e = ev(r)
    print(r["expected_cents"], r["shortfall_cents"], e.get("sent_as"), e.get("unsized_lines"), r.get("recovery_basis"))
    assert r["shortfall_cents"] == expected
    assert ("unsized_lines" in e) is in_part
    assert (r.get("recovery_basis") or "").startswith("Sized in part") is in_part, r.get("recovery_basis")
    s.close()


@pytest.mark.parametrize("unsized, words", [
    ([["15824", "2026-06-11", None]], "15824 (charge not known)"),
    ([[f"1160{i}", "2026-06-11", 30000 + i] for i in range(1, 6)], "11604 (billed $300.04) and 1 more"),
    ([], None),
    (None, None),
])
def test_the_rank_of_a_claim_sized_in_part_names_what_it_leaves_out(unsized, words):
    """selfcheck.expected_value's words for a claim no payer answered that a yardstick sizes only in part: each line it
    leaves out with its charge ('charge not known' where the charge is not), four at most and how many more; an item with
    no such line keeps the usual words; any other kind of item is not touched."""
    import json as _json
    from remitwatch.selfcheck import NO_HISTORY_WORDS, expected_value
    ev_ = {"lines": []} if unsized is None else {"unsized_lines": unsized}
    item = {"signal": "NO_ANSWER", "category": "denial", "shortfall_cents": 33000, "evidence": _json.dumps(ev_)}
    cents, rate, basis = expected_value(item, {})
    assert (cents, rate) == (33000, None)
    if words is None:
        assert basis == NO_HISTORY_WORDS
    else:
        assert basis.startswith("Sized in part: nothing prices ") and words in basis and "its $330.00 counts only" in basis, basis
        assert len(basis) <= 300 and "\u2014" not in basis
    other = dict(item, signal="UNDERPAID_VS_OWN_RATE", category="underpayment")
    assert not expected_value(other, {})[2].startswith("Sized in part")


@pytest.mark.parametrize("kind", KINDS)
def test_one_charge_two_exports_list_under_two_item_ids_is_one_line(tmp_path, kind):
    """The review's a9c6d34e: EMA's weekly exports listed the claim's three charges twice, each export under bill item ids
    of its own, and every line was counted twice ($504.62 billed for a $252.31 claim). A charge is one line however many
    exports list it: the claim is priced once per line (99214 $117.60 + 17110 $80.00 = $197.60; before: $395.20). Two
    identical charges listed twice in one export are two lines (the control, claim P41: $80.00 + $40.00, the second one a
    later procedure)."""
    from tests.test_837_sends import _remits, _store
    from tests.test_workable import ema
    s = _store(tmp_path, kind)
    rates = [claim(340 + i, svc("17110", "200.00", "80.00", "80.00", "CAS*CO*45*120.00~")) for i in range(10)]
    _remits(s, tmp_path, rates + _visits(), "20261110")
    for sha, ids in (("exportA", ("a1", "a2")), ("exportB", ("b1", "b2"))):
        ema(s.conn, "CB0000P40C017", source_sha256=sha, bill_item_id=ids[0])
        ema(s.conn, "CB0000P40C017", cpt="17110", charges_cents=20000, source_sha256=sha, bill_item_id=ids[1])
    for i in (1, 2):         # one export, two charges of 17110 alike (two lesions on two lines)
        ema(s.conn, "CB0000P41C017", cpt="17110", charges_cents=20000, source_sha256="exportA", bill_item_id=f"c{i}")
    s.conn.commit()
    found = _chased(s, "t1")
    print({k: (v["expected_cents"], ev(v)["lines"], ev(v).get("billed_cents")) for k, v in found.items()})
    p40 = found["CB0000P40C017"]
    assert (p40["expected_cents"], ev(p40)["billed_cents"]) == (19760, 42365)
    assert sorted(x[0] for x in ev(p40)["lines"]) == ["17110", "99214"]
    assert found["CB0000P41C017"]["expected_cents"] == 12000      # two lines: the second a later procedure, at half
    s.close()


# ======================================================================== 4. a procedure EMA shows denied, ranked with its day (K12)
def _ema_day_world(tmp_path, kind: str, monkeypatch, *, with_repair: bool = True, other_claim: bool = False,
                   denied: tuple | None = None):
    """EMA's postings of one patient's day, no remittance on file for it: on EMA claim 5 a 17311 charged $650.00, the payer
    allowed $330.00, paid $264.00 and took $20.00 by OA-274 (its non-routine reason: a denial EMA saw) on April 10; beside it,
    the same day, a 14040 charged $750.00 and paid $560.00 (on claim 5, or with other_claim on the patient's claim 6).
    `denied`: (code, charge, paid, denied) one more line on claim 5 that day, the payer's OA-96 for `denied` dollars posted
    with its payment of `paid` (none when 0)."""
    from remitwatch import ema_checks as ec, ema_ledger as el, ema_reports as er
    from tests import ema_fixtures as F
    from tests.test_ema_wiring import adj, charge, denial_world, pay
    monkeypatch.setattr(er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    for k in ("VERCEL", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_CLAIM_URL", "REMITWATCH_EMA_PAYER_ALIASES", "REMITWATCH_EMA_LEDGER",
              "REMITWATCH_EMA_REPORT_KEEP"):
        monkeypatch.delenv(k, raising=False)
    ec._LAST_POST.clear()
    s = Store(str(tmp_path / "s.sqlite")) if kind == "file" else Store(":memory:", compact=True)
    er.ensure_schema(s.conn)
    s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", ("ab" * 32,))
    s.conn.commit()
    lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))
    import datetime as dt
    on = dt.date(2026, 4, 10)
    payer = F.PAYERS["bcbs"]
    rows = [charge(F.link_no(5), cpt="17311", amount=650, patient=2),
            pay(F.link_no(5), "PAPER-5", 264, cpt="17311", patient=2, posted=on, payer=payer),
            adj(F.link_no(5), "CO-45", 320, cpt="17311", patient=2, posted=on, contractual=True, payer=payer),
            adj(F.link_no(5), "OA-274", 20, cpt="17311", patient=2, posted=on, payer=payer)]
    if with_repair:
        lk = F.link_no(6 if other_claim else 5)
        rows += [charge(lk, cpt="14040", amount=750, patient=2),
                 pay(lk, "PAPER-5", 560, cpt="14040", patient=2, posted=on, payer=payer),
                 adj(lk, "CO-45", 190, cpt="14040", patient=2, posted=on, contractual=True, payer=payer)]
    if denied:
        code, chg, paid, amount = denied
        rows.append(charge(F.link_no(5), cpt=code, amount=chg, patient=2))
        if paid:
            rows.append(pay(F.link_no(5), "PAPER-5", paid, cpt=code, patient=2, posted=on, payer=payer))
        rows.append(adj(F.link_no(5), "OA-96", amount, cpt=code, patient=2, posted=on, payer=payer))
    denial_world(s, lg, tmp_path, rows)
    lg.close()
    return s, ec


RATES = {"14040": 70000, "17311": 66000}


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("other_claim", [False, True])
def test_a_procedure_ema_shows_denied_beside_the_days_higher_one_is_sized_at_its_second_procedure_share(tmp_path, kind, monkeypatch,
                                                                                                         other_claim):
    """The review's 9a116d67: EMA shows a 17311 denied ($20.00 OA-274) and paid $264.00 the same day, beside the day's
    14040, worth more. Sized at the full $660.00, the payment was under half of it and the item was listed; as the second
    procedure it is worth $330.00, which the payment covers more than half of: no denial to list. The 14040 on the
    patient's other EMA claim that day ranks it the same way."""
    s, ec = _ema_day_world(tmp_path, kind, monkeypatch, other_claim=other_claim)
    items = ec.ema_denials(s.conn, today="2026-05-03", rate=lambda g, c, y: RATES.get(c), share=lambda g: 0.5)
    print([(i["evidence"]["lines"], i["expected_cents"], i["evidence"]["expected_basis"]) for i in items])
    assert not [i for i in items if i["claim"]["procedure_code"] == "17311"], "paid at its second-procedure share: not a denial"
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_procedure_ema_shows_denied_alone_on_its_day_keeps_its_full_rate(tmp_path, kind, monkeypatch):
    """Control: with no other procedure that day the 17311 is the first: its $660.00 rate, at most its $650.00 charge (the
    payer allows the lesser), which the $264.00 does not cover half of. Listed, at that full amount."""
    s, ec = _ema_day_world(tmp_path, kind, monkeypatch, with_repair=False)
    items = ec.ema_denials(s.conn, today="2026-05-03", rate=lambda g, c, y: RATES.get(c), share=lambda g: 0.5)
    got = [i for i in items if i["claim"]["procedure_code"] == "17311"]
    assert [i["expected_cents"] for i in got] == [65000], [(i["claim"]["procedure_code"], i["expected_cents"]) for i in items]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("code, chg, rate, paid, denied", [("99213", 150, 9000, 0, 150), ("99213", 150, 9000, 30, 120),
                                                           ("17312", 500, 37000, 0, 500)])
def test_a_code_the_multiple_procedure_rule_never_reduces_keeps_its_full_rate_beside_the_days_procedures(
        tmp_path, kind, monkeypatch, code, chg, rate, paid, denied):
    """The checker's finding on this unit (2026-12-02): EMA shows the day's 14040 paid in full and its 17311 paid at its
    share; a visit (99213) or a Mohs add-on stage (17312) the payer denied that day was cut to a later procedure's share as
    if the multiple-procedure rule reduced it: a $90.00 visit asked $45.00, and one paid $30.00 left the list as paid at the
    day's share. The rule ranks and reduces procedures only (detect.is_surgical: no visit, no add-on, no drug): the line
    keeps its full rate, and it is listed while what was paid is under half of it."""
    s, ec = _ema_day_world(tmp_path, kind, monkeypatch, denied=(code, chg, paid, denied))
    rates = dict(RATES, **{code: rate})
    items = ec.ema_denials(s.conn, today="2026-05-03", rate=lambda g, c, y: rates.get(c), share=lambda g: 0.5)
    got = [i for i in items if i["claim"]["procedure_code"] == code]
    print([(i["claim"]["procedure_code"], i["expected_cents"], i["evidence"]["expected_basis"]) for i in items])
    assert [i["expected_cents"] for i in got] == [rate]
    assert "later procedure" not in got[0]["evidence"]["expected_basis"]
    assert not [i for i in items if i["claim"]["procedure_code"] == "17311"], "the 17311 is still paid at its share"
    s.close()


# ======================================================================== 5. the payer's own figures before anyone else's (K14, R, K6, K12)
def _denied(code: str, charge: str, pcn: str, n: int, *, cas: str = "CAS*CO*16*{c}~", mods: str = "", dos: str = DOS) -> str:
    """A claim of one line the payer answered with nothing paid (CO-16 by default: missing information)."""
    return clm(pcn, "1", charge, "0.00", sv(code, charge, "0.00", 1, cas.format(c=charge), dos, mods=mods), who=who(n), payer_ctl=f"DN{n}",
               dos=dos)


@pytest.mark.parametrize("kind", KINDS)
def test_a_medicare_advantage_plans_own_few_amounts_come_before_medicares_fee(tmp_path, kind):
    """K14: a Medicare Advantage plan with no rate of its own for a code but two lines of its own at one amount ($85.00 for
    99213): a denial is sized at that amount, its own, never at Medicare's fee (before: Medicare's fee came first). Medicare's
    own rate for 99213 is on file ($89.52 on Kentucky's carrier's twelve lines), so the order is what decides it (the
    checker's break of 2026-12-02, Medicare's fee read first, passed while no Medicare rate was on file)."""
    w = World(tmp_path, kind)
    w.remit(usual("99214", "223.65", "130.00", 100, payer_cfi="16", n=12)
            + usual("99213", "156.66", "85.00", 150, payer_cfi="16", n=2), "20260320", **HUMANA_MA)
    w.remit(usual("99213", "156.66", "89.52", 170, payer_cfi="MB", n=12), "20260320", **KY)
    w.remit([_denied("99213", "156.66", "CB0000750C017", 750).replace("*0.00*12*", "*0.00*16*", 1)], "20260420", **HUMANA_MA)
    w.run()
    got = w.rows("patient_control_number='CB0000750C017'")
    print([(r["signal"], r["shortfall_cents"], ev(r).get("basis")) for r in got])
    assert [r["shortfall_cents"] for r in got] == [8500]
    assert "Humana Medicare Advantage's own 2026 amount for 99213" in ev(got[0])["basis"], ev(got[0])["basis"]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("cas, expected", [
    ("CAS*CO*45*70.00~CAS*OA*4*112.00~", 11200),     # its own answer priced it $112.00: not the day's later procedure
    ("CAS*OA*4*182.00~", 6230),                       # the whole charge denied: the day's ranking, half of $124.60
    ("CAS*CO*45*70.00~CAS*CO*59*56.00~CAS*OA*4*56.00~", 5600),   # priced, and cut as the later procedure (CO-59): its price
])
def test_a_denied_procedure_its_own_answer_priced_as_a_first_is_not_cut_by_the_days_ranking(tmp_path, kind, cas, expected):
    """A 17111 denied for its modifier (OA-4) beside the claim's 11313, which is worth more: the day's ranking makes it the
    second procedure, sized at half its $124.60 rate. Where its own answer shows the payer priced it ($182.00 less its $70.00
    write-down, $112.00: more than half the rate), the payer did not take it as a later procedure, and the price it put on
    the line is what reversing the denial pays: $112.00, never the payer group's usual rate above it (the day's ranking had
    cut such a line below what the payer itself priced). Priced and cut as the later procedure on the answer (CO-59), it is
    worth that cut price."""
    w = World(tmp_path, kind)
    w.remit(usual("17111", "182.00", "124.60", 100) + usual("11313", "250.00", "156.20", 150), "20260320")
    lines = sv("11313", "250.00", "156.20", 1, "CAS*CO*45*93.80~", DOS, allowed="156.20") + sv("17111", "182.00", "0.00", 1, cas, DOS, mods="59")
    w.remit([clm("CB0000760C017", "1", "432.00", "156.20", lines, who=who(760), payer_ctl="DN760", dos=DOS)], "20260420")
    w.run()
    got = w.rows("patient_control_number='CB0000760C017' AND procedure_code='17111'")
    print([(r["signal"], r["shortfall_cents"], ev(r).get("basis")) for r in got])
    assert [r["shortfall_cents"] for r in got] == [expected]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("cas, words, absent", [
    ("CAS*CO*45*70.00~CAS*OA*4*112.00~", ["the payer's own price on this answer, $112.00", "the charge of $182.00",
                                          "contractual reduction (CO-45) of $70.00"], ["CO-59"]),
    ("CAS*CO*45*70.00~CAS*CO*59*56.00~CAS*OA*4*56.00~", ["the payer's own price on this answer, $56.00", "the charge of $182.00",
                                                         "contractual reduction (CO-45) of $70.00",
                                                         "multiple-procedure cut (CO-59) of $56.00"], []),
])
def test_a_priced_denials_proof_names_every_cut_of_its_price_to_the_cent(tmp_path, kind, cas, words, absent):
    """Merge batch C's review (L1, 14 Dec 2026): a 17111 charged $182.00 that its answer priced at $56.00 ($70.00 contractual
    reduction, CO-45, and a $56.00 multiple-procedure cut, CO-59, the rest denied) is sized at $56.00, rightly, but its proof
    said only "the charge less its contractual reduction (CO-45)": $182.00 less $70.00 is $112.00, so a person could not
    check the item to the cent. The item's basis and the drawer's both name the charge and each cut with its amount. The
    basis it is held below keeps the payer's name as written ("Anthem", never "anthem")."""
    from remitwatch import story
    w = World(tmp_path, kind)
    w.remit(usual("17111", "182.00", "124.60", 100) + usual("11313", "250.00", "156.20", 150), "20260320")
    lines = sv("11313", "250.00", "156.20", 1, "CAS*CO*45*93.80~", DOS, allowed="156.20") + sv("17111", "182.00", "0.00", 1, cas, DOS, mods="59")
    w.remit([clm("CB0000760C017", "1", "432.00", "156.20", lines, who=who(760), payer_ctl="DN760", dos=DOS)], "20260420")
    w.run()
    got = w.rows("patient_control_number='CB0000760C017' AND procedure_code='17111'")
    assert len(got) == 1
    basis = ev(got[0])["basis"]
    print(basis)
    for x in words:
        assert x in basis, (x, basis)
    for x in absent:
        assert x not in basis, (x, basis)
    assert "anthem" not in basis, basis
    nxt = story.explain(w.store.conn, got[0]["finding_id"], today="2026-09-01")["next_step"]
    drawer = nxt.get("expected_basis") or ""
    print(drawer)
    assert nxt["expected_cents"] == got[0]["shortfall_cents"]
    for x in words[1:]:
        assert x in drawer, (x, drawer)
    for x in absent:
        assert x not in drawer, (x, drawer)
    w.store.close()


AETNA = {"payer": "AETNA", "payer_id": "AETTEST"}


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("own_years, expected, words", [
    (("20240229",) * 3, 34782, "Aetna's own 2024 amount for 13121"),             # its own lines of a leap day, two years back
    (("20250310",) * 2 + ("20240310",) * 3, 34782, "Aetna's own 2025 amount"),  # the nearest year first
    (("20271231",) * 3, 34782, "Aetna's own 2027 amount"),                      # a later year's, where no earlier one agrees
    # the year's own two lines disagree: said so, never "none of its own for 2026" (the review of 14 Dec 2026, M2's residual)
    (("20240310", "20240310", "20240310"), 34782, "3 of its 3 lines; its 2 lines of 2026 agree on no amount"),
    ((), 44400, "typical 2026 allowed for 13121 among commercial plans"),        # control: nothing of its own, other plans'
    (("20240310",), 44400, "typical 2026 allowed"),                              # one line of its own is no amount of its own
])
def test_a_denial_is_sized_by_the_payers_own_agreeing_amounts_of_another_year_before_other_plans(tmp_path, kind, own_years,
                                                                                                    expected, words):
    """The review's d498a3c9 (denials R): Aetna has no rate of its own for 13121, and its two 2026 lines disagree ($345.57,
    $218.98); its own lines of another year agree on $347.82. A 13121 Aetna denied in 2026 is sized at its own $347.82, its
    year named, never at other commercial plans' typical $444.00 (before). Controls: no lines of its own in any other year,
    or only one, keep the typical amount."""
    w = World(tmp_path, kind)
    w.remit(usual("13121", "676.04", "444.00", 100), "20260320")                    # other plans: a typical $444.00
    own = []
    for i, d in enumerate(own_years):
        own += usual("13121", "676.04", "347.82", 300 + i, n=1, dos=d)
    if own:
        w.remit(own, "20280115", **AETNA)
    w.remit(usual("13121", "676.04", "345.57", 320, n=1) + usual("13121", "676.04", "218.98", 321, n=1), "20260320", **AETNA)
    w.remit([_denied("13121", "676.04", "CB0000750C017", 750)], "20260420", **AETNA)
    w.run()
    got = w.rows("patient_control_number='CB0000750C017'")
    print([(r["signal"], r["shortfall_cents"], ev(r).get("basis")) for r in got])
    assert [r["shortfall_cents"] for r in got] == [expected]
    assert words in ev(got[0])["basis"], ev(got[0])["basis"]
    w.store.close()


def _pworld(tmp_path, kind):
    from tests.test_plan_rates import World as PWorld
    return PWorld(tmp_path, kind)


@pytest.mark.parametrize("kind", KINDS)
def test_a_line_paid_its_own_products_amount_is_no_underpayment(tmp_path, kind):
    """The review's 86207008 and ae8d0b34 (coding K12): Anthem pays 17311 $660.00 on its PPO claims (filing indicator 12),
    but its HMO product (HM) pays $511.54 in full (two other lines in the same office's state). An HMO line allowed $511.54
    was paid its product's own amount: no underpayment to appeal (before: $148.46 short against $660.00). Control: a PPO line
    allowed $511.54 is short its $148.46. (Five lines or more at one amount are the owner's routine-rate review, which this
    never takes away.)"""
    from tests.test_plan_rates import DR, many, pcn, types, visit
    from tests.test_sizes_and_rates import DOC
    w = _pworld(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))            # (Medicare's carrier that day: the office is in Kentucky)
    w.remit(many(100, 25, "17311", "1500.00", "660.00") + many(200, 2, "17311", "1500.00", "511.54", cfi="HM"), "20260420")
    w.remit([visit(800, "17311", "1500.00", "511.54", cfi="HM"), visit(801, "17311", "1500.00", "511.54")], "20260425")
    det = w.run(today="2026-06-15")
    got = {r["patient_control_number"]: r["shortfall_cents"] for r in w.rows("signal='UNDERPAID_VS_OWN_RATE'")}
    assert got == {pcn(801): 14846}, got
    assert det.ema_counts["paid_product_own_amount"] >= 1
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_product_of_two_lines_is_no_schedule_of_its_own(tmp_path, kind):
    """Edge: the HMO product shows $511.54 on one other line only: two lines are too few to be its schedule, and nothing else of it
    is on file. Nobody knows its price (24 Dec 2026, remitwatch/plan_price.py), so both are counted with their dollars, not listed."""
    from tests.test_plan_rates import DR, many, types, visit
    from tests.test_sizes_and_rates import DOC
    w = _pworld(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    w.remit(many(100, 25, "17311", "1500.00", "660.00") + many(200, 1, "17311", "1500.00", "511.54", cfi="HM"), "20260420")
    w.remit([visit(800, "17311", "1500.00", "511.54", cfi="HM")], "20260425")
    det = w.run(today="2026-06-15")
    assert w.rows("signal='UNDERPAID_VS_OWN_RATE'") == []
    assert (det.ema_counts.get("short_no_plan_price"), det.ema_counts.get("short_no_plan_price_cents")) == (2, 2 * 14846), dict(det.ema_counts)
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("on_837, listed", [("np", False), ("doc", True), (None, True)])
def test_a_line_whose_remittance_names_no_clinician_takes_its_837s_clinician_type(tmp_path, kind, on_837, listed):
    """The review's 8cc6b9aa (coding K6): UMWA's remittances name no rendering clinician; a line was allowed $85.00, 85
    percent of the payer's $100.00, what a payer pays a nurse practitioner. The claim's 837 names the NP as the clinician:
    the line is held to the PA/NP rate and is not short. Controls: the 837 names the physician (short $15.00), or no 837 is
    on file (the type unknown, as before: short)."""
    from remitwatch.x12_837 import DDL as DDL_837
    from tests.test_day_ranking import no_clinician
    from tests.test_plan_rates import DR, NR, many, pcn, types, visit
    from tests.test_sizes_and_rates import DOC, NP
    w = _pworld(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1), (NP, "108.63", NR, 100))
    w.remit([no_clinician(c) for c in many(300, 25, "99213", "156.66", "100.00")], "20260420", payer="UMWA TEST FUND", payer_id="52180")
    w.remit([no_clinician(visit(800, "99213", "156.66", "85.00"))], "20260425", payer="UMWA TEST FUND", payer_id="52180")
    if on_837:
        w.store.conn.executescript(DDL_837)
        npi = NP if on_837 == "np" else DOC
        w.store.conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, place_of_service, service_date, rendering_npi) "
                             "VALUES ('k837-800', ?, '11', '2026-04-01', ?)", (pcn(800), npi))
        w.store.conn.commit()
    w.run(today="2026-06-15")
    got = {r["patient_control_number"]: r["shortfall_cents"] for r in w.rows("signal='UNDERPAID_VS_OWN_RATE'")}
    assert got == ({pcn(800): 1500} if listed else {}), got
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("pos_837, listed", [("24", False), ("11", True)])
def test_a_second_procedure_billed_from_a_surgery_center_is_measured_against_the_facility_rate(tmp_path, kind, pos_837, listed):
    """The review's abb636ed (coding K6): Humana MA paid an 11102, the second procedure of its claim, $16.38: half of its
    facility rate ($32.76), though the remittance gives an office (POS 13). Its 837 billed it from the surgery center (24):
    it is measured against the facility rate, at its share: not short (before: MPPR_EXCESS at 20 percent of the office
    rate, $82.33). Control: billed from the office, the cut is too deep."""
    from remitwatch.x12_837 import DDL as DDL_837
    from tests.test_plan_rates import DR, claim, many, pcn, types
    from tests.test_sizes_and_rates import DOC, sv as psv
    w = _pworld(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    hum = dict(payer="HUMANA", payer_id="HUMTEST")
    w.remit(many(100, 25, "11102", "120.00", "82.33", cfi="16") + many(200, 25, "11102", "120.00", "32.76", cfi="16", pos="24")
            + many(300, 25, "17311", "900.00", "585.12", cfi="16"), "20260301", **hum)
    lines = psv("17311", "900.00", "585.12", "585.12", "1", "CAS*CO*45*314.88~", "20260401") + \
        psv("11102", "120.00", "16.38", "16.38", "1", "CAS*CO*45*103.62~", "20260401", "59")
    w.remit([claim(800, lines, "1020.00", "601.50", cfi="16", pos="13")], "20260410", **hum)
    w.store.conn.executescript(DDL_837)
    w.store.conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, place_of_service, service_date) "
                         "VALUES ('k837-800', ?, ?, '2026-04-01')", (pcn(800), pos_837))
    w.store.conn.commit()
    w.run(today="2026-06-15")
    got = [(r["signal"], r["procedure_code"]) for r in w.rows("patient_control_number=?".replace("?", f"'{pcn(800)}'"))
           if r["category"] == "underpayment"]
    assert got == ([("MPPR_EXCESS", "11102")] if listed else []), got
    w.store.close()


def _humana_11102_day(w, pos_837: str, *, year: str = "2025"):
    """Humana Medicare Advantage pays 11102 $82.33 at the office (25 lines) and has no facility line of it; a claim of 17311
    paid in full and 11102 (59) allowed $16.38, the remittance giving an office (POS 13); its 837 billed from `pos_837`, at a
    service facility in Kentucky, as the claim on file names it (the fee schedule's share is the office's state's: no state is
    assumed for an office nothing places, the insurer map's rate audit d)."""
    from remitwatch.x12_837 import DDL as DDL_837, ensure_schema
    from tests.test_plan_rates import DR, claim, many, pcn, types
    from tests.test_sizes_and_rates import DOC, sv as psv
    types(w, (DOC, "127.80", DR, 1))
    hum = dict(payer="HUMANA", payer_id="HUMTEST")
    w.remit(many(100, 25, "11102", "120.00", "82.33", cfi="16", dos=f"{year}0105")
            + many(300, 25, "17311", "900.00", "585.12", cfi="16", dos=f"{year}0105"), f"{year}0201", **hum)
    lines = psv("17311", "900.00", "585.12", "585.12", "1", "CAS*CO*45*314.88~", f"{year}0401") + \
        psv("11102", "120.00", "16.38", "16.38", "1", "CAS*CO*45*103.62~", f"{year}0401", "59")
    w.remit([claim(800, lines, "1020.00", "601.50", cfi="16", pos="13")], f"{year}0410", **hum)
    w.store.conn.executescript(DDL_837)
    ensure_schema(w.store.conn)
    w.store.conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, place_of_service, service_date, facility_name, "
                         "facility_state) VALUES ('k837-800', ?, ?, ?, 'TEST SURGERY CENTER', 'KY')", (pcn(800), pos_837, f"{year}-04-01"))
    w.store.conn.commit()
    return pcn(800)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("pos_837, listed", [("24", False), ("11", True)])
def test_a_surgery_centers_second_procedure_with_no_facility_rate_on_file_is_measured_at_the_fee_schedules_facility_share(
        tmp_path, kind, pos_837, listed):
    """The review's abb636ed as it is on file (coding K6): Humana has no facility line of 11102, so no facility rate of its
    own. Its office rate, $82.33, at the 2025 fee schedule's facility share of it (Kentucky: $34.47 of $86.66) is $32.75:
    the 11102 billed from the surgery center was allowed $16.38, half of that, its share as the second procedure: not short
    (before: MPPR_EXCESS at 20 percent of the office rate). Control: billed from the office, the cut is too deep."""
    w = _pworld(tmp_path, kind)
    pc = _humana_11102_day(w, pos_837)
    w.run(today="2025-09-15")
    got = [(r["signal"], r["procedure_code"]) for r in w.rows(f"patient_control_number='{pc}'") if r["category"] == "underpayment"]
    assert got == ([("MPPR_EXCESS", "11102")] if listed else []), got
    w.store.close()


def _old_listed(w, pc: str, code: str, signal: str, grp: str, shortfall: int, notes: str | None = None) -> str:
    """The item an earlier release made for this line, open on Work now (as that release's run stored it)."""
    from remitwatch.detect import _fid
    lk, ck, dos = w.store.conn.execute("SELECT line_key, claim_key, service_date FROM lines WHERE patient_control_number=? AND procedure_code=?",
                                       (pc, code)).fetchone()
    fid = _fid(signal, lk)
    w.store.conn.execute("""INSERT OR REPLACE INTO findings (finding_id, signal, category, severity, actionable, title, line_key, claim_key,
                            patient_control_number, payer_group, procedure_code, service_date, expected_cents, shortfall_cents, status,
                            notes, stale, work_state, first_seen, last_seen)
                            VALUES (?, ?, 'underpayment', 'medium', 'appeal', ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, 0, 'work_now',
                                    '2025-06-01', '2025-06-01')""",
                         (fid, signal, f"{code} allowed less than usual", lk, ck, pc, grp, code, dos, shortfall * 2, shortfall, notes))
    w.store.conn.commit()
    return fid


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", ["facility", "product", "np_by_837"])
def test_an_item_these_rules_settle_leaves_by_a_route_the_self_check_knows_and_a_worked_one_stays(tmp_path, kind, case):
    """An item an earlier release listed for a line these rules now settle (the facility's second procedure, a line paid its
    own product's amount, a PA's or NP's line by its 837 paid the PA/NP rate) is no longer made: it leaves Work now by the
    retired route, with the counter that holds it, never kept as one that vanished for no reason. With a person's note on
    it, it stays listed, the note intact (a person's work is never dropped by a rule)."""
    from remitwatch.x12_837 import DDL as DDL_837
    from tests.test_day_ranking import no_clinician
    from tests.test_plan_rates import DR, NR, many, pcn, types, visit
    from tests.test_sizes_and_rates import DOC, NP
    w = _pworld(tmp_path, kind)
    if case == "facility":
        pc, code, signal, grp, counter, today = _humana_11102_day(w, "24"), "11102", "MPPR_EXCESS", "Humana Medicare Advantage", \
            "mppr_at_facility_rate", "2025-09-15"
    elif case == "product":
        types(w, (DOC, "127.80", DR, 1))
        w.remit(many(100, 25, "17311", "1500.00", "660.00") + many(200, 2, "17311", "1500.00", "511.54", cfi="HM"), "20260420")
        w.remit([visit(800, "17311", "1500.00", "511.54", cfi="HM")], "20260425")
        pc, code, signal, grp, counter, today = pcn(800), "17311", "UNDERPAID_VS_OWN_RATE", "Anthem / BCBS", "paid_product_own_amount", "2026-06-15"
    else:
        types(w, (DOC, "127.80", DR, 1), (NP, "108.63", NR, 100))
        w.remit([no_clinician(c) for c in many(300, 25, "99213", "156.66", "100.00")], "20260420", payer="UMWA TEST FUND", payer_id="52180")
        w.remit([no_clinician(visit(800, "99213", "156.66", "85.00"))], "20260425", payer="UMWA TEST FUND", payer_id="52180")
        w.store.conn.executescript(DDL_837)
        w.store.conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, place_of_service, service_date, rendering_npi) "
                             "VALUES ('k837-800', ?, '11', '2026-04-01', ?)", (pcn(800), NP))
        w.store.conn.commit()
        pc, code, signal, grp = pcn(800), "99213", "UNDERPAID_VS_OWN_RATE", "UMWA Health & Retirement Funds"
        counter, today = "paid_np_rate_by_837", "2026-06-15"
    w.run(today=today)
    fid = _old_listed(w, pc, code, signal, grp, 1500)
    det = w.run(today=today)
    assert det.retired.get(fid) == counter, det.retired
    row = w.store.conn.execute("SELECT stale, work_state FROM findings WHERE finding_id=?", (fid,)).fetchone()
    assert row is None or row["stale"] or row["work_state"] not in ("work_now", "waiting"), dict(row)
    assert (det.selfcheck or {}).get("kept", 0) == 0, det.selfcheck
    w.store.conn.execute("DELETE FROM findings WHERE finding_id=?", (fid,))
    w.store.conn.commit()
    fid = _old_listed(w, pc, code, signal, grp, 1500, notes="Asked the payer to reprocess")
    w.run(today=today)
    row = w.store.conn.execute("SELECT stale, work_state, notes FROM findings WHERE finding_id=?", (fid,)).fetchone()
    assert row is not None and row["notes"] == "Asked the payer to reprocess"
    assert not row["stale"] and row["work_state"] in ("work_now", "waiting"), dict(row)
    w.store.close()


# ======================================================================== 6. what the payer took back sizes the denial (K14, coding K6)
@pytest.mark.parametrize("kind", KINDS)
def test_a_payment_made_after_the_denial_and_taken_back_sizes_the_denial(tmp_path, kind):
    """The review's 61ab8de9: Humana denied a 14021 at the surgery center (CO-97), later paid it $296.00 on another
    processing, then took that payment back. The denial stands and is worth what Humana itself paid for the service,
    $296.00 (before: half of its 2025 rate as a second procedure, $154.28, or its whole rate)."""
    w = World(tmp_path, kind)
    w.remit(usual("14021", "720.33", "629.24", 100, payer_cfi="16"), "20260320", **HUMANA_MA)
    w.remit([_denied("14021", "658.25", "CB0000760C017", 760, cas="CAS*CO*97*{c}~").replace("*0.00*12*", "*0.00*16*", 1)], "20260420",
            **HUMANA_MA)
    paid = sv("14021", "658.25", "296.00", 1, "CAS*CO*45*343.63~CAS*PR*2*12.58~CAS*CO*253*6.04~", DOS, allowed="314.62")
    w.remit([clm("CB0000760C024", "1", "658.25", "296.00", paid, who=who(760), payer_ctl="HM761", dos=DOS)
             .replace("*0.00*12*", "*0.00*16*", 1)], "20260601", **HUMANA_MA)
    back = sv("14021", "-658.25", "-296.00", -1, "CAS*CO*45*-343.63~CAS*PR*2*-12.58~CAS*CO*253*-6.04~", DOS, allowed="-314.62")
    w.remit([clm("CB0000760C024", "22", "-658.25", "-296.00", back, who=who(760), payer_ctl="HM761", dos=DOS)
             .replace("*0.00*12*", "*0.00*16*", 1)], "20260701", **HUMANA_MA)
    w.run()
    got = w.rows("patient_control_number='CB0000760C017'")
    print([(r["signal"], r["status"], r["shortfall_cents"], ev(r).get("basis")) for r in got])
    assert [(r["signal"], r["status"], r["shortfall_cents"]) for r in got] == [("PROCEDURE_BUNDLED", "open", 29600)]
    assert "took back by its reversal" in ev(got[0])["basis"]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("other_denied", [False, True])
def test_a_denial_that_moved_the_deductible_onto_the_claims_other_lines_is_worth_what_the_claim_lost(tmp_path, kind, other_denied):
    """The review's 46d6ea96 (coding K6): Medicare paid a 99213-25 $32.00 (its deductible $60.00 taken from the visit) and
    the 17000 $40.00, then reversed the claim and answered it again: the visit denied (CO-97, bundled), the deductible now
    on the 17000, which it allows alike and pays nothing. The visit's denial cost the claim $72.00, all of it Medicare's
    to pay back: the item's size (before: the $32.00 taken back from the visit alone). Control: where the new answer
    denied the 17000 too, its own item carries its money and the visit keeps its own $32.00."""
    w = World(tmp_path, kind)
    w.remit(usual("99213", "120.00", "100.00", 100) + usual("17000", "80.00", "50.00", 130), "20260320", **KY)
    first = (sv("99213", "120.00", "32.00", 1, "CAS*CO*45*20.00~CAS*PR*1*60.00~CAS*PR*2*8.00~", DOS, allowed="100.00", mods="25")
             + sv("17000", "80.00", "40.00", 1, "CAS*CO*45*30.00~CAS*PR*2*10.00~", DOS, allowed="50.00"))
    w.remit([clm("CB0000770C017", "1", "200.00", "72.00", first, who=who(770), payer_ctl="MC770A", dos=DOS)], "20260415", **KY)
    back = (sv("99213", "-120.00", "-32.00", -1, "CAS*CO*45*-20.00~CAS*PR*1*-60.00~CAS*PR*2*-8.00~", DOS, allowed="-100.00", mods="25")
            + sv("17000", "-80.00", "-40.00", -1, "CAS*CO*45*-30.00~CAS*PR*2*-10.00~", DOS, allowed="-50.00"))
    redo = sv("99213", "120.00", "0.00", 1, "CAS*CO*97*120.00~", DOS, mods="25") + (
        sv("17000", "80.00", "0.00", 1, "CAS*CO*97*80.00~", DOS) if other_denied else
        sv("17000", "80.00", "0.00", 1, "CAS*CO*45*30.00~CAS*PR*1*50.00~", DOS, allowed="50.00"))
    w.remit([clm("CB0000770C017", "22", "-200.00", "-72.00", back, who=who(770), payer_ctl="MC770A", dos=DOS),
             clm("CB0000770C017", "1", "200.00", "0.00", redo, who=who(770), payer_ctl="MC770B", dos=DOS)], "20260601", **KY)
    w.run()
    got = {r["procedure_code"]: r for r in w.rows("patient_control_number='CB0000770C017' AND category IN ('denial', 'bundling')")}
    print({c: (r["signal"], r["shortfall_cents"], ev(r).get("basis")) for c, r in got.items()})
    assert got["99213"]["shortfall_cents"] == (3200 if other_denied else 7200)
    if not other_denied:
        assert "17000" in ev(got["99213"])["basis"] and "moved the patient's share" in ev(got["99213"])["basis"]
    w.store.close()
