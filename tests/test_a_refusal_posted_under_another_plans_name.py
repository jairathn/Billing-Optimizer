"""A refusal EMA posted under a plan nobody billed is the refusal of the insurer the claim went to (ema_checks._claims_own_payer, 1 Jan 2027).

Six treatments had gone to the VA's network long after its 180 days, and EMA's posting of the refusals named a Medicaid plan the patients did
not have. RemitWatch read them by that plan: a limit nobody confirms, so the refusals looked as if they could still be disputed, where the VA's
own confirmed limit had passed before the first claim left. The payer is now read from the claim: EMA gives such a visit no claim number, so its
claim is found by the patient, the day, the codes and the charge (claim_numbers.by_link); where every claim for it went to one insurer, EMA's
own charge names that insurer and the posting names one neither does, the refusal is that insurer's.

Every name, claim, amount and date is invented. Both store kinds: the server's file and the compact in-memory image."""
from __future__ import annotations

import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import ema_checks as ec, ema_ledger as el, ema_reports as er  # noqa: E402
from remitwatch.detect import Detector  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from tests import ema_fixtures as F, test_ema_wiring as W  # noqa: E402
from tests.test_837_sends import clm837, send  # noqa: E402
from tests.test_payer_windows_review import ema_env  # noqa: E402,F401

D = dt.date
KINDS = [pytest.param(False, id="store_file"), pytest.param(True, id="compact_image")]
VISIT, ENTERED, REFUSED, TODAY = D(2025, 12, 1), D(2026, 6, 10), D(2026, 7, 10), "2026-12-15"     # the VA's 180 days ended on May 30, 2026
NETWORK = ("TEST NETWORK ADMINISTRATOR", "VACCN")
PLAN = "Sample Medicaid Community Plan"
VA = F.PAYERS["va"]


def born(claim: str, patient: int) -> str:
    """The claim with its patient's birth date (DMG), as EMA's reports give it."""
    i = claim.index("~", claim.index("NM1*IL*")) + 1
    return claim[:i] + f"DMG*D8*{F.PATIENTS[patient][1]:%Y%m%d}*F~" + claim[i:]


def refused(tmp_path, compact: bool, *, posted_as: str = PLAN, charge_to: str = VA, sent_to=(NETWORK,), reason: str = "CO-29", today: str = TODAY,
            code: str = "77280", amount: float = 900.0, second: str = "None", first_paid: float = 0, npi: str | None = None, read=None):
    """A service of December 1, 2025 that went into EMA on June 10, 2026 under `charge_to`, was sent to `sent_to` and refused on July 10, EMA's
    posting naming `posted_as`; no remittance is on file and EMA gives no claim number. `first_paid`: what the payer it was charged to paid ten
    days before. `npi`: the clinician the claims name. Returns its one item, or what `read` gives of the store before any analysis."""
    st = Store(":memory:", compact=True) if compact else Store(str(tmp_path / "store.sqlite"))
    er.ensure_schema(st.conn)
    st.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (W.SALT_HEX,))
    st.conn.commit()
    lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))
    try:
        for i, to in enumerate(sent_to):
            one = born(clm837(F.claim_id(71, sub=i + 1), [(code, amount, f"{VISIT:%Y%m%d}")], payer=to, who=F.x12_name(1)), 1)
            send(st, tmp_path, [one.replace("LX*1~", f"NM1*82*1*SAMPLE*CLINICIAN****XX*{npi}~LX*1~", 1) if npi else one],
                 f"{ENTERED + dt.timedelta(days=5 + i):%Y%m%d}")
        kw = dict(cpt=code, patient=1, svc=VISIT, primary=charge_to, secondary=second)
        W.load(st, lg, tmp_path, [
            W.charge(F.link_no(71), amount=amount, posted=ENTERED, payer=charge_to, status="Denied", **kw),
            *([W.pay(F.link_no(71), F.check_no(71), first_paid, posted=REFUSED - dt.timedelta(days=10), payer=charge_to, status="Denied", **kw)]
              if first_paid else []),
            W.adj(F.link_no(71), reason, amount - first_paid, posted=REFUSED, payer=posted_as, status="Denied", **kw),
            # (a visit of the same month posted at once: the report holds every posting of that month's services)
            W.charge(F.link_no(98), cpt="99212", patient=3, svc=VISIT - dt.timedelta(days=3), posted=VISIT, payer=F.PAYERS["bcbs"]),
            W.charge(F.link_no(99), cpt="99212", patient=3, svc=D(2026, 9, 1), posted=D(2026, 9, 3), status="Payment Pending")])
        if read is not None:
            return read(st)
        det = Detector(st, run_id="posted_as", today=today)
        det.run()
        assert det.ema_errors == [], det.ema_errors
        got = [dict(r) for r in st.query("SELECT * FROM findings WHERE signal IN ('EMA_DENIED', 'DENIED_ENROLLMENT') AND COALESCE(stale, 0) = 0")]
        assert len(got) == 1, got
        return got[0]
    finally:
        lg.close()
        st.close()


@pytest.mark.parametrize("compact", KINDS)
def test_a_refusal_posted_under_a_plan_nobody_billed_is_the_insurers_the_claim_went_to(tmp_path, ema_env, compact):      # noqa: F811
    f = refused(tmp_path, compact)
    assert (f["payer_group"], f["payer_kind"], f["payer_name"]) == ("VA Community Care", "va", VA), (f["payer_group"], f["payer_name"])
    # the charge itself went into EMA after the VA's 180 days: nothing can win it, and nobody is asked to dispute it with a Medicaid plan
    assert (f["work_state"], f["state_rule"]) == ("expired", "filed_late"), f["state_basis"]
    assert "VA Community Care's limit of May 30, 2026" in f["state_basis"] and "Sample" not in f["state_basis"], f["state_basis"]


MEDICAID = ("SAMPLE MEDICAID COMMUNITY PLAN", "SMP01")
COMMERCIAL = ("CIGNA TEST PLAN", "62308")


@pytest.mark.parametrize("sent_to, second, why", [
    ((NETWORK, MEDICAID), "None", "a claim of ours went to the plan EMA names"),
    ((), "None", "no claim file shows where the claim went"),
], ids=["billed_to_it", "no_claim_file"])
@pytest.mark.parametrize("compact", KINDS)
def test_a_plan_the_charge_or_a_claim_names_keeps_its_refusal(tmp_path, ema_env, compact, sent_to, second, why):           # noqa: F811
    f = refused(tmp_path, compact, sent_to=sent_to, second=second)
    assert (f["payer_group"], f["payer_name"]) == ("Medicaid (other)", PLAN), (why, f["payer_group"], f["payer_name"])
    assert f["state_rule"] != "filed_late", (why, f["state_basis"])


@pytest.mark.parametrize("compact", KINDS)
def test_it_holds_for_any_insurer(tmp_path, ema_env, compact):                                                             # noqa: F811
    """A visit charged and sent to one commercial plan, its refusal posted under another plan's name: the first one's rules and name."""
    f = refused(tmp_path, compact, posted_as="Sample Lodge Employee Fund", charge_to="Cigna Test Plan", sent_to=(COMMERCIAL,), reason="CO-50",
                code="17110", amount=300.0, today="2026-09-20")
    assert (f["payer_group"], f["payer_kind"], f["payer_name"]) == ("Cigna", "commercial", "Cigna Test Plan"), (f["payer_group"], f["payer_kind"])
    assert f["work_state"] == "work_now", (f["state_rule"], f["state_basis"])


@pytest.mark.parametrize("compact", KINDS)
def test_the_second_payers_refusal_of_its_share_stays_the_second_payers(tmp_path, ema_env, compact):                      # noqa: F811
    """The VA's network paid its part, and the plan EMA's charge names as the second payer refused the rest: that plan's refusal, though the only
    claim on file went to the VA."""
    f = refused(tmp_path, compact, posted_as="Cigna Test Plan", second="Cigna Test Plan", first_paid=600.0, reason="CO-50", today="2026-09-20")
    assert (f["payer_group"], f["payer_kind"], f["payer_name"]) == ("Cigna", "commercial", "Cigna Test Plan"), (f["payer_group"], f["payer_kind"])


@pytest.mark.parametrize("reason", ["CO-50", "CO-208"])
@pytest.mark.parametrize("compact", KINDS)
def test_an_insurer_that_answered_itself_is_not_the_one_that_refused_the_rest(tmp_path, ema_env, compact, reason):      # noqa: F811
    """The insurer the charge was made to paid its part and sent the claim on by itself: no claim file of ours names the next one, and EMA's charge
    holds another plan of that company. Its refusal of the rest stays its own (1 Jan 2027: one enrolment refusal of a second insurer had turned into
    Medicare's, whose time had passed, and left the list)."""
    f = refused(tmp_path, compact, posted_as="Cigna Test Plan", second="Sample Medicaid Community Plan", charge_to="Medicare Test Region",
                sent_to=(("MEDICARE TEST REGION", "15202"),), first_paid=600.0, reason=reason, today="2026-09-20")
    assert (f["payer_group"], f["payer_kind"], f["payer_name"]) == ("Cigna", "commercial", "Cigna Test Plan"), (f["payer_group"], f["payer_kind"])
    assert f["deadline_basis"].startswith("Cigna: "), f["deadline_basis"]


@pytest.mark.parametrize("compact", KINDS)
def test_a_refusal_with_no_claim_number_in_ema_is_priced_as_its_claim_bills_it(tmp_path, ema_env, compact):              # noqa: F811
    """EMA gives a claim's number only where a remittance or its A/R report does, so most refusals no remittance shows had none, and were priced as
    a physician's whoever saw the patient. The claim file holds the claim: its clinician and place of service price the line."""
    asked = []

    def rate_as(group, code, year, npi, pos, state):
        asked.append((group, code, npi, pos))
        return (8500, " for a PA or NP") if npi == "1555555551" else None
    price = lambda st: ec.ema_denials(st.conn, today=TODAY, rate=lambda g, c, y: 10000, rate_as=rate_as)              # noqa: E731
    how = dict(posted_as="Cigna Test Plan", charge_to="Cigna Test Plan", sent_to=(COMMERCIAL,), reason="CO-50", code="99213", amount=150.0, read=price)
    [nurse] = refused(tmp_path, compact, npi="1555555551", **how)
    assert nurse["expected_cents"] == 8500 and asked == [("Cigna", "99213", "1555555551", "11")], (nurse["expected_cents"], asked)
    for x in tmp_path.iterdir():
        x.unlink()
    [doctor] = refused(tmp_path, compact, npi="1999999984", **how)
    assert doctor["expected_cents"] == 10000, doctor["evidence"]["expected_basis"]
