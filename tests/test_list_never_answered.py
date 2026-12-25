"""
Work now items about claims no payer answered whose amount or step was wrong (the judges' read of 11 Dec 2026: 162 sampled
Work now items read against every raw row, 56 wrong; these are the never-answered claims').

  M1  A claim sent to a Medicaid plan after the first payer answered (a crossover after a Medicare Advantage payment) was
      chased for the whole coinsurance the first payer left. A Medicaid plan as a later payer pays up to its own rate less
      what the payers before it paid, service by service: where part is owed, the item is that part, never the whole
      share. Where its rate is below what the first payer paid on every service, the rule finds nothing owed; in release
      1 the claim is never taken off the list for it (the lead's decision of 14 Dec 2026, after the sixth review's N5
      and N6: which remittances are the plan's own cannot always be told): it stays listed as before the rule, its drawer
      says what the plan's own rate shows and that a person checks the plan's answer before anyone is billed, and it is
      counted with the share's dollars (_kept_for_a_check).

Every patient, claim, payer, code and amount is invented (tests/ema_fixtures.py, the 837 builders of tests/test_837_sends.py
and tests/test_gap_unseen.py); each test runs detection on the server's file store and on the compact in-memory image the
serverless site builds.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re

import pytest

from remitwatch.detect import _fid
from tests import ema_fixtures as F
from tests.test_837_sends import KINDS, _remits, send
from tests.test_ema_wiring import adj, charge, pay
from tests.test_features import claim, svc
from tests.test_gap_one_claim import _world
from tests.test_gap_unseen import _run, clm837_second

D = dt.date
MCD = ("TESTSTATE MEDICAID", "TSM01")      # a Medicaid plan (payer group 'Medicaid (other)')
MCD_EMA = "Teststate Medicaid"             # the same plan as EMA names it
VISIT = D(2026, 3, 5)
TODAY = "2026-06-01"


def m1_world(tmp_path, kind, monkeypatch, *, n: int = 77, first_paid=(79.00, 58.00), contractual=(12.00, 38.00),
             left: str = "43.00", second: tuple = MCD, second_ema: str = MCD_EMA, codes=("17000", "99212"),
             charges=(110.00, 120.00), later: str | None = "less", cc: str = "PPO", sent_to: tuple | None = None):
    """A visit of March 5 (two services, `codes` at `charges`). Medicare Test Region is its first payer and paid
    `first_paid` on them (posted in EMA on March 8, with `contractual` taken off; no 835 of it), leaving `left` to the
    patient. EMA names `second_ema` as the visit's second payer. The 837s show the claim sent on March 9 to `second` as
    the second payer, saying Medicare paid the sum and left `left` (AMT*EAF). The second payer never answers. Its own
    remittances (25 claims of its own members, as their first payer) pay 99212 at $41.00 and 17000 at $29.00, and reach May
    25. `later`: its answers as the second payer of four other members' visits after Medicare, on file (m1_later): "less"
    (its rate less Medicare's payment), "full" (the whole share Medicare left), or None (none on file). Returns (store,
    ledger). `cc`: the plan (REF*CE) on the second payer's own remittances and answers. `sent_to`: the payer (name, payer
    id) the 837 names, where it is not `second`'s."""
    med = F.PAYERS["medicare"]
    both = {"primary": med, "secondary": second_ema}
    v = {"patient": 1, "svc": VISIT}
    rows = []
    for code, amount, paid, co in zip(codes, charges, first_paid, contractual):
        rows += [charge(F.link_no(n), cpt=code, amount=amount, posted=VISIT, **v, **both),
                 pay(F.link_no(n), f"PAPER-{n}A", paid, cpt=code, posted=D(2026, 3, 8), payer=med, **v, **both)]
        if co:
            rows.append(adj(F.link_no(n), "CO-45", co, cpt=code, posted=D(2026, 3, 8), contractual=True, payer=med, **v, **both))
    s, lg = _world(tmp_path, kind, monkeypatch, rows)
    m1_own(s, tmp_path, second, cc=cc)
    if later:
        m1_later(s, tmp_path, second, full=later == "full", cc=cc)
    send(s, tmp_path, [clm837_second(F.claim_id(n), [(c, f"{a:.2f}", "20260305") for c, a in zip(codes, charges)], sent_to or second,
                                     f"MEMBER0000{n}", paid=f"{sum(first_paid):.2f}", left=left, who=F.x12_name(1))], "20260309")
    return s, lg


def m1_own(s, tmp_path, plan: tuple, start: int = 500, cc: str = "PPO") -> None:
    """`plan`'s own remittances (name, payer id): 25 claims of its own members (from `start`), as their first payer, paying
    99212 at $41.00 and 17000 at $29.00, reaching May 25, under the plan (REF*CE) `cc`."""
    own = [claim(start + i, svc("99212", "120.00", "41.00", "41.00", "CAS*CO*45*79.00~", dos="20260510")
                 + svc("17000", "110.00", "29.00", "29.00", "CAS*CO*45*81.00~", dos="20260510"), cfi="MC", dos="20260510",
                 plan=cc)
           for i in range(25)]
    _remits(s, tmp_path, own, "20260525", payer=plan[0], payer_id=plan[1])


# Medicare's answers on four other members' visits of April 14 (paid, the coinsurance left), and the plan's answer to each as
# the second payer: 99212 at $66.00 paid ($16.50 left), 17000 at $43.00 paid ($11.00 left), 99212 at $31.00 paid ($15.50
# left: its $41.00 rate less $31.00 is $10.00), 17000 at $47.00 paid ($9.00 left). Its rate less Medicare's payment: $0.00,
# $0.00, $10.00, $0.00, each below the share; "full" answers pay the whole share instead
M1_LATER = (("99212", "130.00", "66.00", "16.50"), ("17000", "105.00", "43.00", "11.00"), ("99212", "130.00", "31.00", "15.50"),
            ("17000", "105.00", "47.00", "9.00"))


def m1_later(s, tmp_path, plan: tuple, *, full: bool, start: int = 600, rows: tuple = M1_LATER, sent: tuple | None = None,
             paid_as: tuple | None = None, cc: str = "PPO") -> None:
    """Medicare's answers to `rows` (claims from `start`) and the second payer's answer to each, on its 835s under `plan`
    (name, payer id); with `sent`, the practice sent each bill to `sent` (name, payer id) as the second payer on an 837,
    under the bill's next claim id, and the answer is to that claim id. `paid_as`: what the second payer paid on each row,
    in place of its rate less Medicare's payment (or the whole share, `full`). `cc`: the plan (REF*CE) on its answers."""
    first = [claim(start + i, svc(code, charge, paid, f"{float(paid) + float(share):.2f}",
                                  f"CAS*CO*45*{float(charge) - float(paid) - float(share):.2f}~CAS*PR*2*{share}~", dos="20260414"),
                   cfi="MB", dos="20260414") for i, (code, charge, paid, share) in enumerate(rows)]
    _remits(s, tmp_path, first, "20260424", payer="MEDICARE TEST", payer_id="00888")
    rate = {"99212": 41.00, "17000": 29.00}
    second = []
    for i, (code, charge, paid, share) in enumerate(rows):
        owed = (float(paid_as[i]) if paid_as is not None else
                float(share) if full else max(0.0, min(float(share), rate[code] - float(paid))))
        clp = claim(start + i, svc(code, charge, f"{owed:.2f}", None, f"CAS*OA*23*{float(charge) - owed:.2f}~", dos="20260414"),
                    status="2", cfi="MC", dos="20260414", plan=cc)
        second.append(clp.replace(f"CLP*CB{start + i:07d}C017*", f"CLP*CB{start + i:07d}C018*", 1) if sent else clp)
    _remits(s, tmp_path, second, "20260508", payer=plan[0], payer_id=plan[1])
    if sent:
        send(s, tmp_path, [clm837_second(f"CB{start + i:07d}C018", [(code, charge, "20260414")], sent, f"MEMBER{start + i:06d}",
                                         paid=paid, left=share) for i, (code, charge, paid, share) in enumerate(rows)], "20260425")


def _kept_for_a_check(s, det, listed, cid: str, *, size: int, share: int, plan: str, owed: int = 0) -> dict:
    """The Medicaid rule's figure is below the share the payer before it left: the plan's own rate less what the payers
    before it paid is `owed` ($0 on every service, or a part). In release 1 the rule sizes nothing below the share (the
    lead's decision of 14 Dec 2026): the claim stays listed as before the rule, at `size` (as on f6f2d07: the `share`, or
    the claim at its payer group's rates where that is lower), never retired and never at the rule's figure, on the list
    and in the drawer alike. Its hint says what the plan's own rate shows, on how many of its remittance lines, what the
    amount is, and that a person checks the plan's answer before anyone is billed; the drawer's next step says it first.
    Where the rule finds nothing owed, the run counts it with the `share`'s dollars (meta ema:wiring) for the Data tab.
    Returns the item's evidence."""
    item = listed.get(cid)
    fid = _fid("837_OPEN_CLAIM", cid)
    assert item is not None, (dict(det.ema_counts), det.retired.get(fid))
    assert det.retired.get(fid) is None, det.retired.get(fid)
    assert item["shortfall_cents"] == size and item["work_state"] == "work_now", (item["shortfall_cents"], item["hint"])
    ev = json.loads(item["evidence"])
    assert "medicaid_rate_less_paid" not in ev, ev["medicaid_rate_less_paid"]
    mc = ev.get("medicaid_check_first")
    assert mc and mc["owed_cents"] == owed and str(mc["plan"]).upper() == plan.upper(), mc
    assert (mc["share_cents"], mc["size_cents"], mc["size_by"]) == (share, size, "share" if size == share else "rate"), mc
    assert owed or all(r[4] == 0 for r in mc["lines"]), mc["lines"]
    plan = mc["plan"]           # (the name the claim was sent to, as the 837 or EMA spells it)
    assert f"By its own rate on its own remittances, {plan} owes ${owed / 100:,.2f} on this claim" in item["hint"], item["hint"]
    assert (f"less than the ${share / 100:,.2f} share" in item["hint"]) == bool(owed), item["hint"]
    assert "its rates read on its own remittances: " in item["hint"], item["hint"]
    assert "It stays on the list for a person to check the plan's answer before anyone is billed" in item["hint"], item["hint"]
    assert f"its amount, ${size / 100:,.2f}, is " in item["hint"] and "as before this rule" in item["hint"], item["hint"]
    if owed:
        assert not det.ema_counts.get("open_claim_medicaid_nothing_owed"), dict(det.ema_counts)
    else:
        assert det.ema_counts["open_claim_medicaid_nothing_owed"] == 1, dict(det.ema_counts)
        assert det.ema_counts["open_claim_medicaid_nothing_owed_cents"] == share, dict(det.ema_counts)
    from remitwatch import story
    s.conn.row_factory = None
    fid_ = s.conn.execute("SELECT finding_id FROM findings WHERE patient_control_number=? AND signal='NO_ANSWER'", (cid,)).fetchone()[0]
    nxt = story.explain(s.conn, fid_, today=TODAY)["next_step"]
    assert nxt["expected_cents"] == size, (nxt["expected_cents"], nxt["expected_basis"])
    assert nxt["expected_basis"].startswith("the share the payer before it left the patient" if size == share else
                                            "the claim at "), nxt["expected_basis"]
    owe = f"${owed / 100:,.2f}" if owed else "$0"
    # (a claim whose first-filing limit is days away says that first: unanswered.nearest_day)
    action = re.sub(r"^Only \d+ days left \(by [^)]*\): do it today\. ", "", nxt["action"])
    assert action.startswith(f"Check first: by its own rate, {plan} owes {owe} on this claim"), nxt["action"]
    assert "before anyone is billed" in nxt["steps"][0] and "a Medicaid member is not billed for it" in nxt["steps"][0], nxt["steps"]
    return ev


@pytest.mark.parametrize("kind", KINDS)
def test_m1_a_medicaid_second_payer_whose_rate_is_below_the_first_payment_owes_nothing(tmp_path, kind, monkeypatch):
    """The judges' case: Medicare paid $79.00 of the 17000 and $58.00 of the 99212 and left $43.00 of coinsurance; the claim
    went to the Medicaid plan as second payer and it never answered. Its own rates ($29.00 and $41.00) are below what
    Medicare paid on each service, and its own answers as a later payer show it pays its rate less the payment before it:
    by the rule it owes nothing, and the member cannot be billed. The branch took it off the list, counted with the $43.00.
    Release 1 keeps it listed at the $43.00 for a person to check the plan's answer, and still counts it with the $43.00
    (meta ema:wiring)."""
    s, lg = m1_world(tmp_path, kind, monkeypatch)
    det, listed, unseen = _run(s, lg, today=TODAY)
    # release 1 (the lead's decision of 14 Dec 2026): the rule never retires a claim at $0; listed at the share for a check
    _kept_for_a_check(s, det, listed, F.claim_id(77), size=4300, share=4300, plan=MCD_EMA)
    assert (unseen.get("n") or 0) == 0, unseen
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_m1_a_service_the_first_payer_paid_nothing_on_leaves_the_medicaid_rate_owed(tmp_path, kind, monkeypatch):
    """Control that stays listed: Medicare paid $0.00 of the 17000 (its allowed amount went to the deductible) and $58.00
    of the 99212, leaving $113.00 on the patient. By the plan's own rates it owes the 17000's $29.00 and nothing of the
    99212, and the hint shows each service's figures. The item was $29.00. In release 1 the rule sizes nothing below the
    share (the lead's decision of 14 Dec 2026): the item is $70.00, the claim at its payer group's rates as on f6f2d07
    (below the $113.00 share), on the list and in the drawer, and a person checks the plan's answer first."""
    s, lg = m1_world(tmp_path, kind, monkeypatch, n=78, first_paid=(0.00, 58.00), contractual=(21.00, 38.00), left="113.00")
    det, listed, unseen = _run(s, lg, today=TODAY)
    item = listed.get(F.claim_id(78))
    assert item is not None, dict(det.ema_counts)
    # release 1 (the lead's decision of 14 Dec 2026): the rule sizes nothing below the share; listed as on f6f2d07
    ev = _kept_for_a_check(s, det, listed, F.claim_id(78), size=7000, share=11300, plan=MCD_EMA, owed=2900)
    mc = ev["medicaid_check_first"]
    assert mc["source"] == "ema", mc
    assert [r[0] for r in mc["lines"]] == ["17000", "99212"] and [r[4] for r in mc["lines"]] == [2900, 0], mc["lines"]
    assert "17000 $29.00 less $0.00 paid: $29.00" in item["hint"], item["hint"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", ["commercial", "no_rate"])
def test_m1_controls_a_commercial_second_payer_or_a_code_medicaid_has_no_rate_for_keep_the_share(tmp_path, kind, monkeypatch, case):
    """Controls: the same claim sent to a commercial plan as second payer (it pays the share as coordination of benefits
    sets it, not Medicaid's lesser-of): listed at the $43.00 as before. A Medicaid claim with a service the plan has no
    rate for (11104, which none of its remittances pays): nothing says what it owes for it, so the size stays the share."""
    if case == "commercial":
        s, lg = m1_world(tmp_path, kind, monkeypatch, n=79, second=("TESTCARE HEALTH", "TCH01"), second_ema=F.PAYERS["commercial"])
    else:
        s, lg = m1_world(tmp_path, kind, monkeypatch, n=79, codes=("11104", "99212"))
    det, listed, unseen = _run(s, lg, today=TODAY)
    item = listed.get(F.claim_id(79))
    assert item is not None and item["shortfall_cents"] == 4300, (item and item["shortfall_cents"], dict(det.ema_counts))
    assert "medicaid_rate_less_paid" not in json.loads(item["evidence"]), item["evidence"]
    assert not det.ema_counts.get("open_claim_medicaid_nothing_owed"), dict(det.ema_counts)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("later", ["full", None])
def test_m1_a_plan_whose_own_later_answers_do_not_show_the_rule_keeps_the_share(tmp_path, kind, monkeypatch, later):
    """The review of 11 Dec 2026 (F5): how every Medicaid plan pays as a later payer is no proof of how this one does (a
    state's plan may pay the whole Medicare coinsurance of its dual-eligible members). The judges read the plan's own
    answers. Here its four answers as the second payer after Medicare on file paid the whole share Medicare left, above
    its rate less Medicare's payment ("full"), or none is on file: the claim is chased at the $43.00 share as before,
    never retired, and the run counts it as a rule it could not prove."""
    s, lg = m1_world(tmp_path, kind, monkeypatch, n=83, later=later)
    det, listed, unseen = _run(s, lg, today=TODAY)
    item = listed.get(F.claim_id(83))
    assert item is not None, (dict(det.ema_counts), det.retired.get(_fid("837_OPEN_CLAIM", F.claim_id(83))))
    assert item["shortfall_cents"] == 4300, item["shortfall_cents"]
    assert "medicaid_rate_less_paid" not in json.loads(item["evidence"]), item["evidence"]
    assert not det.ema_counts.get("open_claim_medicaid_nothing_owed"), dict(det.ema_counts)
    assert det.ema_counts.get("open_claim_medicaid_rule_unproven") == 1, dict(det.ema_counts)
    s.close()


OTHER = ("OTHERSTATE MEDICAID", "OSM01")     # another state's Medicaid plan, in the same payer group as Teststate's (invented)
OTHER_EMA = "Otherstate Medicaid"


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", ["another_plans_less", "another_plans_full"])
def test_m1_only_the_plans_own_later_answers_count_never_another_plan_of_its_group(tmp_path, kind, monkeypatch, case):
    """The second review of 11 Dec 2026 (R2-1): the plan's later-payer answers were read by payer family, and every
    Medicaid plan the payer-name rules file as Kentucky's, Indiana's or the group of other states' and companies' plans
    ('Medicaid (other)') is one family. Two plans of that group, both paying $41.00 and $29.00 on their own members' claims:
    (another_plans_less) the claim went to Otherstate Medicaid, which has no answer as a later payer on file, while
    Teststate Medicaid's four answers paid its rate less Medicare's payment: the claim was retired on Teststate's answers.
    Its own answers do not show the rule, so it is chased at the $43.00 share, the rule counted as not proven.
    (another_plans_full) the claim went to Teststate Medicaid, whose own four answers show the rule, and Otherstate's one
    answer as a second payer paid Medicare's whole share: that one answer put Teststate's claim back on the list at the
    $43.00. It is another plan's answer: Teststate's own answers show the rule, so the rule finds nothing owed and the
    claim is counted with its $43.00. In release 1 it stays listed at the $43.00 for a person to check the plan's answer
    (_kept_for_a_check), where the branch retired it at $0."""
    if case == "another_plans_less":
        s, lg = m1_world(tmp_path, kind, monkeypatch, n=84, second=OTHER, second_ema=OTHER_EMA, later=None)
        m1_own(s, tmp_path, MCD, start=700)
        m1_later(s, tmp_path, MCD, full=False)
        n = 84
    else:
        s, lg = m1_world(tmp_path, kind, monkeypatch, n=85)
        m1_later(s, tmp_path, OTHER, full=True, start=610, rows=M1_LATER[:1])
        n = 85
    det, listed, unseen = _run(s, lg, today=TODAY)
    fid = _fid("837_OPEN_CLAIM", F.claim_id(n))
    if case == "another_plans_less":
        item = listed.get(F.claim_id(n))
        assert item is not None, (dict(det.ema_counts), det.retired.get(fid))
        assert item["shortfall_cents"] == 4300, item["shortfall_cents"]
        assert "medicaid_rate_less_paid" not in json.loads(item["evidence"]), item["evidence"]
        assert det.ema_counts.get("open_claim_medicaid_rule_unproven") == 1, dict(det.ema_counts)
    else:
        # release 1 (the lead's decision of 14 Dec 2026): the rule never retires a claim at $0; listed at the share for a check
        _kept_for_a_check(s, det, listed, F.claim_id(n), size=4300, share=4300, plan=MCD_EMA)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("how", ["payer_id", "name", "837", "none"])
def test_m1_the_plans_own_answers_are_known_by_its_payer_id_its_name_or_the_837_that_sent_them(tmp_path, kind, monkeypatch, how):
    """The second review of 11 Dec 2026 (R2-1): which answers are the plan's own. Its four answers as a later payer (its
    rate less Medicare's payment) come on 835s under another spelling of the plan, 'MEDICAID OF TESTSTATE' (the same payer
    group), and count where the remittance gives the payer id the claim was sent under (payer_id), where it gives the exact
    name the claim was sent to (name, under another payer id), or where the practice's 837 sent each answered bill to the
    plan as its second payer (837). Then the rule finds nothing owed, as in the judges' case (the branch retired the claim
    at $0; release 1 keeps it listed at the $43.00 for a person to check the plan's answer). Under another name and payer
    id, with no 837 sending them to the plan (none), nothing says they are the plan's: the claim keeps the $43.00 share
    and the rule says nothing on it."""
    s, lg = m1_world(tmp_path, kind, monkeypatch, n=86, later=None)
    under, sent = {"payer_id": (("MEDICAID OF TESTSTATE", MCD[1]), None), "name": ((MCD[0], "TSM99"), None),
                   "837": (("MEDICAID OF TESTSTATE", "MOT01"), MCD), "none": (("MEDICAID OF TESTSTATE", "MOT01"), None)}[how]
    m1_later(s, tmp_path, under, full=False, sent=sent)
    det, listed, unseen = _run(s, lg, today=TODAY)
    fid, cid = _fid("837_OPEN_CLAIM", F.claim_id(86)), F.claim_id(86)
    if how == "none":
        assert cid in listed and listed[cid]["shortfall_cents"] == 4300, (dict(det.ema_counts), det.retired.get(fid))
        assert det.ema_counts.get("open_claim_medicaid_rule_unproven") == 1, dict(det.ema_counts)
        assert "medicaid_check_first" not in json.loads(listed[cid]["evidence"]), listed[cid]["evidence"]
    else:
        # release 1 (the lead's decision of 14 Dec 2026): the rule never retires a claim at $0; listed at the share for a check
        _kept_for_a_check(s, det, listed, cid, size=4300, share=4300, plan=MCD_EMA)
    s.close()


LOW = ("LOWRATE MEDICAID", "LRM01")      # another plan of 'Medicaid (other)', paying less than Teststate's (invented)
# Teststate Medicaid's four answers as the second payer after Medicare that each paid $0.00: Medicare paid more than its own
# rate on every one (its rate less Medicare's payment is $0.00)
M1_ALL_ZERO = (("99212", "130.00", "66.00", "16.50"), ("17000", "105.00", "43.00", "11.00"), ("17000", "105.00", "47.00", "9.00"),
               ("99212", "130.00", "70.00", "17.50"))
M1_17000_ZERO = (("17000", "105.00", "43.00", "11.00"), ("17000", "105.00", "47.00", "9.00"), ("17000", "105.00", "45.00", "11.50"),
                 ("17000", "105.00", "44.00", "11.00"))


def low_own(s, tmp_path, *, n: int = 60, start: int = 800, extra: tuple | None = None, plan: tuple | None = None,
            cc: str = "PPO", year: str = "2026", rates: tuple = ("20.00", "15.00")) -> None:
    """LOW's own remittances: `n` claims of its own members (from `start`), as their first payer, paying 99212 at $20.00 and
    17000 at $15.00, below Teststate Medicaid's $41.00 and $29.00, and reaching May 26. They are more lines than Teststate's
    25, so the payer group's rate for each code is LOW's. `extra`: (code, charge, rate) of a third service on each claim.
    `plan`: another plan's (name, payer id) in LOW's place; `cc`: the plan (REF*CE) on the remittances. `year`: the year of
    the services (May 10) and of the remittance (May 26). `rates`: what they pay the 99212 and the 17000."""
    dos = f"{year}0510"
    more = (lambda: svc(extra[0], extra[1], extra[2], extra[2], f"CAS*CO*45*{float(extra[1]) - float(extra[2]):.2f}~",
                        dos=dos)) if extra else (lambda: "")
    r99, r17 = rates
    own = [claim(start + i, svc("99212", "120.00", r99, r99, f"CAS*CO*45*{120 - float(r99):.2f}~", dos=dos)
                 + svc("17000", "110.00", r17, r17, f"CAS*CO*45*{110 - float(r17):.2f}~", dos=dos) + more(), cfi="MC", dos=dos,
                 plan=cc)
           for i in range(n)]
    who = plan or LOW
    _remits(s, tmp_path, own, f"{year}0526", payer=who[0], payer_id=who[1])


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", ["answers_less", "answers_all_zero", "alone"])
def test_m1_in_a_group_of_many_plans_the_claim_is_sized_at_the_plans_own_rate_never_another_plans(tmp_path, kind, monkeypatch, case):
    """The third review of 11 Dec 2026 (N1): the Medicaid rule priced each service at the payer group's rate, and in a
    group of many plans ('Medicaid (other)') that rate pools every plan's. Medicare paid the 17000 $30.00 and the 99212
    $35.00 and left $16.25. By Teststate Medicaid's own rates ($29.00 and $41.00, on its own remittances) it owes $0.00 and
    $6.00. Lowrate Medicaid, another plan of the group, pays the 99212 $20.00 on more claims than Teststate has, so the
    group's rate was $20.00: the claim was retired at $0, off every list with its $16.25 counted, on another plan's rate.
    (answers_less) Teststate's four answers as a later payer (M1_LATER): read at the group's $20.00, its $10.00 on the
    99212 Medicare paid $31.00 of was not its rate less the payment. (answers_all_zero) its four answers all paid $0.00.
    Now the claim is priced at Teststate's own rates, $6.00, and the hint names Teststate Medicaid, not the group, as the
    plan whose rate it is. (alone) The control: Teststate alone in the group, the same. In release 1 the rule sizes
    nothing below the share (the lead's decision of 14 Dec 2026): the $6.00 is the hint's and the drawer's check, and the
    item stays at the $16.25 share, as on f6f2d07, on the list and in the drawer."""
    s, lg = m1_world(tmp_path, kind, monkeypatch, n=88, first_paid=(30.00, 35.00), contractual=(72.50, 76.25), left="16.25",
                     later=None)
    m1_later(s, tmp_path, MCD, full=False, rows=M1_ALL_ZERO if case == "answers_all_zero" else M1_LATER)
    if case != "alone":
        low_own(s, tmp_path)
    det, listed, unseen = _run(s, lg, today=TODAY)
    cid = F.claim_id(88)
    item = listed.get(cid)
    assert item is not None, (dict(det.ema_counts), det.retired.get(_fid("837_OPEN_CLAIM", cid)))
    # release 1 (the lead's decision of 14 Dec 2026): the rule sizes nothing below the share; listed as on f6f2d07
    mr = _kept_for_a_check(s, det, listed, cid, size=1625, share=1625, plan=MCD_EMA, owed=600)["medicaid_check_first"]
    assert [r[2] for r in mr["lines"]] == [2900, 4100] and [r[4] for r in mr["lines"]] == [0, 600], mr["lines"]
    assert mr["later_answers"]["less"] == 4 and mr["owed_cents"] == 600, mr
    assert "by its own rate on its own remittances, teststate medicaid owes $6.00" in item["hint"].lower(), item["hint"]
    assert "99212 $41.00 less $35.00 paid: $6.00" in item["hint"], item["hint"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_m1_in_a_group_of_many_plans_a_service_the_plans_own_remittances_do_not_price_keeps_the_share(tmp_path, kind, monkeypatch):
    """The third review of 11 Dec 2026 (N1): in a group of many plans, only the plan's own remittances give its rate. The
    claim bills an 11104 and a 99212; Medicare paid $79.00 and $58.00 and left $43.00. Teststate Medicaid's own remittances
    never pay an 11104. Lowrate Medicaid, another plan of 'Medicaid (other)', pays it $25.00 and the 99212 $20.00, both
    below what Medicare paid: priced at the group's rates the claim was retired at $0. Nothing says what Teststate pays for
    the 11104: the size stays the $43.00 share."""
    s, lg = m1_world(tmp_path, kind, monkeypatch, n=89, codes=("11104", "99212"))
    low_own(s, tmp_path, extra=("11104", "150.00", "25.00"))
    det, listed, unseen = _run(s, lg, today=TODAY)
    cid = F.claim_id(89)
    item = listed.get(cid)
    assert item is not None, (dict(det.ema_counts), det.retired.get(_fid("837_OPEN_CLAIM", cid)))
    assert item["shortfall_cents"] == 4300, (item["shortfall_cents"], item["hint"])
    assert "medicaid_rate_less_paid" not in json.loads(item["evidence"]), item["evidence"]
    assert not det.ema_counts.get("open_claim_medicaid_nothing_owed"), dict(det.ema_counts)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", ["paid_more", "paid_less"])
def test_m1_an_own_answer_that_paid_more_than_its_rate_less_the_payment_keeps_the_share(tmp_path, kind, monkeypatch, case):
    """The third review of 11 Dec 2026 (N1): only an answer that paid the whole share stopped the rule. Teststate Medicaid's
    four answers as a later payer: three paid its rate less Medicare's payment, and on the fourth (a 99212 Medicare paid
    $31.00 of, leaving $15.50), where its $41.00 less $31.00 is $10.00:
    (paid_more) it paid $14.00. The plan paid more than the rule says it pays, so the rule's $0 for this claim (its rates
    are below what Medicare paid on each service) may hide money: the claim is chased at the $43.00 share, never retired,
    and the run counts the rule as not proven.
    (paid_less) The control: it paid $0.00, less than the rule says. The rule's figure is then no less than what the plan
    pays, so the rule finds nothing owed, counted with its $43.00 (the branch retired the claim at $0; release 1 keeps it
    listed at the $43.00 for a person to check the plan's answer)."""
    s, lg = m1_world(tmp_path, kind, monkeypatch, n=90, later=None)
    m1_later(s, tmp_path, MCD, full=False, paid_as=("0.00", "0.00", "14.00" if case == "paid_more" else "0.00", "0.00"))
    det, listed, unseen = _run(s, lg, today=TODAY)
    cid = F.claim_id(90)
    item = listed.get(cid)
    if case == "paid_less":
        # release 1 (the lead's decision of 14 Dec 2026): the rule never retires a claim at $0; listed at the share for a check
        _kept_for_a_check(s, det, listed, cid, size=4300, share=4300, plan=MCD_EMA)
        s.close()
        return
    assert item is not None, (dict(det.ema_counts), det.retired.get(_fid("837_OPEN_CLAIM", cid)))
    assert item["shortfall_cents"] == 4300, item["shortfall_cents"]
    assert "medicaid_rate_less_paid" not in json.loads(item["evidence"]), item["evidence"]
    assert not det.ema_counts.get("open_claim_medicaid_nothing_owed"), dict(det.ema_counts)
    assert det.ema_counts.get("open_claim_medicaid_rule_unproven") == 1, dict(det.ema_counts)
    s.close()


AKY = ("ANTHEM KENTUCKY MEDICAID", "AKM01")    # a company's Kentucky Medicaid plan: payer group 'Anthem / BCBS Medicaid' (invented ids)
AKY_EMA = "Anthem Kentucky Medicaid"
AIN = ("ANTHEM INDIANA MEDICAID", "AIM01")     # the same company's Indiana Medicaid plan, the same payer group (invented ids)
# one payer name and id on both states' plans' remittances, told apart only by the plan each claim names (REF*CE); the
# 837s name the state's plan under that payer id, as EMA and the 837s name Anthem's Medicaid plans (codes.py)
ANM = ("ANTHEM MEDICAID TESTPLAN", "ANM01")
ANM_KY = ("ANTHEM KENTUCKY MEDICAID", "ANM01")


def _drawer_expected(s, cid: str) -> int:
    """What the drawer's next step says the claim is worth."""
    from remitwatch import story
    s.conn.row_factory = None
    fid = s.conn.execute("SELECT finding_id FROM findings WHERE patient_control_number=? AND signal='NO_ANSWER'", (cid,)).fetchone()[0]
    return story.explain(s.conn, fid, today=TODAY)["next_step"]["expected_cents"]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", ["other_state", "alone", "shared_id", "shared_id_other_states_answer", "state_not_said"])
def test_m1_a_companys_medicaid_plans_of_two_states_in_one_group_are_each_priced_at_their_own_rate(tmp_path, kind, monkeypatch,
                                                                                                    case):
    """The fourth review (N2): the plan's own rate was read only in the payer groups a fax list names as holding many
    insurers ('Medicaid (other)'). 'Anthem / BCBS Medicaid' holds one company's Kentucky and Indiana Medicaid plans, and
    so do other companies' Medicaid groups, so the claim was priced at the group's rate, which mixes both states'. The
    claim went to Anthem's Kentucky plan after Medicare paid the 17000 $30.00 and the 99212 $35.00 and left $16.25. Its
    own remittances pay $29.00 and $41.00, so it owes $0.00 and $6.00; its four answers as a later payer each paid $0.00
    (Medicare paid more than its rate on each).
    (other_state) Anthem's Indiana plan, under its own name and payer id, pays the 99212 $20.00 on more claims: the claim
    was retired at $0, off every list with its $16.25 counted, on Indiana's rate. (alone) The control: Kentucky's plan
    alone in the group, $6.00 before and after. (shared_id) Both states' remittances come under one payer name and id,
    told apart only by the plan they name (KENTUCKY MEDICAID, INDIANA MEDICAID), and the 837 sent the claim to Anthem
    Kentucky Medicaid under that payer id: a line that names Indiana's plan is never the Kentucky plan's own.
    (shared_id_other_states_answer) The same, and the Indiana plan's one answer as a second payer paid Medicare's whole
    share: Indiana's answer never stops Kentucky's rule. In each the plan's own rate shows $6.00 owed, and the hint names
    Anthem Kentucky Medicaid. In release 1 the rule sizes nothing below the share (the lead's decision of 14 Dec 2026): the
    item stays at the $16.25 share, as on f6f2d07, with the $6.00 as the check. (state_not_said) Under the shared name and
    id, the 837 names no state: nothing tells which state's lines are the plan's, so no rate is read and the claim keeps
    the $16.25 share."""
    shared = case.startswith("shared_id") or case == "state_not_said"
    plan, cc = (ANM, "KENTUCKY MEDICAID") if shared else (AKY, "PPO")
    ema = "Anthem Medicaid Testplan" if case == "state_not_said" else AKY_EMA
    s, lg = m1_world(tmp_path, kind, monkeypatch, n=92, first_paid=(30.00, 35.00), contractual=(72.50, 76.25), left="16.25",
                     later=None, second=plan, second_ema=ema, cc=cc, sent_to=ANM_KY if case.startswith("shared_id") else None)
    m1_later(s, tmp_path, plan, full=False, rows=M1_ALL_ZERO, cc=cc)
    if case == "other_state":
        low_own(s, tmp_path, plan=AIN)
    elif shared:
        low_own(s, tmp_path, plan=ANM, cc="INDIANA MEDICAID")
    if case == "shared_id_other_states_answer":
        m1_later(s, tmp_path, ANM, full=True, start=610, rows=M1_LATER[:1], cc="INDIANA MEDICAID")
    det, listed, unseen = _run(s, lg, today=TODAY)
    cid = F.claim_id(92)
    item = listed.get(cid)
    assert item is not None, (dict(det.ema_counts), det.retired.get(_fid("837_OPEN_CLAIM", cid)))
    assert not det.ema_counts.get("open_claim_medicaid_nothing_owed"), dict(det.ema_counts)
    ev = json.loads(item["evidence"])
    if case == "state_not_said":
        assert item["shortfall_cents"] == 1625, (item["shortfall_cents"], item["hint"])
        assert "medicaid_rate_less_paid" not in ev, ev["medicaid_rate_less_paid"]
        assert _drawer_expected(s, cid) == 1625
        s.close()
        return
    # release 1 (the lead's decision of 14 Dec 2026): the rule sizes nothing below the share; listed as on f6f2d07
    mr = _kept_for_a_check(s, det, listed, cid, size=1625, share=1625, plan=AKY_EMA, owed=600)["medicaid_check_first"]
    assert [r[2] for r in mr["lines"]] == [2900, 4100] and [r[4] for r in mr["lines"]] == [0, 600], mr["lines"]
    assert mr["later_answers"] == {"less": 4, "full": 0, "more": 0, "other": 0, "unread": 0}, mr["later_answers"]
    assert "by its own rate on its own remittances, anthem kentucky medicaid owes $6.00" in item["hint"].lower(), item["hint"]
    assert "99212 $41.00 less $35.00 paid: $6.00" in item["hint"], item["hint"]
    s.close()


ANM_EMA = "Anthem Medicaid Testplan"    # the shared plan as EMA names it, with no state


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", ["claim_ky_other_unnamed", "claim_unnamed_own_unnamed", "claim_unnamed_answers_unnamed",
                                  "claim_unnamed_one_state"])
def test_m1_a_remittance_that_names_no_state_is_the_plans_own_only_where_none_under_its_id_names_a_state(tmp_path, kind,
                                                                                                         monkeypatch, case):
    """The fifth review (N3): a company's Kentucky and Indiana Medicaid plans share one payer name and id, and only one
    state's remittances name their state (REF*CE). A line that named no state was taken as the plan's own whenever no line
    under its id named a different state, so the other state's unnamed lines were pooled into the plan's rate. The claim:
    Medicare paid the 17000 $30.00 and the 99212 $35.00 and left $16.25. Kentucky's 25 own claims pay $29.00 and $41.00,
    so it owes $0.00 and $6.00; Kentucky's four answers as a later payer each paid $0.00. Indiana's 60 claims pay $15.00
    and $20.00, on more claims than Kentucky's.
    (claim_ky_other_unnamed) The 837 sent the claim to Anthem Kentucky Medicaid. Kentucky's remittances name KENTUCKY
    MEDICAID, Indiana's name no state: Indiana's rate retired the claim at $0. Now a line that names no state is the plan's
    own only where no line under its id or name names any state, so only Kentucky's own lines price it: $6.00 (in release
    1 the hint's and the drawer's check, the item staying at the $16.25 share as on f6f2d07: the lead's decision of 14
    Dec 2026). (claim_unnamed_own_unnamed) The claim's names give no state, Kentucky's remittances name none and
    Indiana's name INDIANA MEDICAID, its four answers as a later payer too (each paid $0.00): the claim was taken for
    Indiana's and retired at $0. A line that names a state beside lines that name none says two plans may share the id,
    and nothing says which is the claim's: no rate is read and the claim keeps the $16.25 share.
    (claim_unnamed_answers_unnamed) The same where every rate line under the id names
    KENTUCKY MEDICAID and two answers as a later payer under it name no state: any line under the id counts, not only the
    lines a rate is read on, so the claim keeps the share. (claim_unnamed_one_state) The control: the claim's names give
    no state and every line under its id names KENTUCKY MEDICAID: those lines are its own, $6.00 before and after (the
    check, at the $16.25 share, in release 1)."""
    own_cc = "KENTUCKY MEDICAID" if case != "claim_unnamed_own_unnamed" else "PPO"
    named = case == "claim_ky_other_unnamed"
    s, lg = m1_world(tmp_path, kind, monkeypatch, n=95, first_paid=(30.00, 35.00), contractual=(72.50, 76.25), left="16.25",
                     later=None, second=ANM, second_ema=AKY_EMA if named else ANM_EMA, cc=own_cc,
                     sent_to=ANM_KY if named else None)
    m1_later(s, tmp_path, ANM, full=False, rows=M1_ALL_ZERO, cc=own_cc)
    if case == "claim_unnamed_answers_unnamed":
        m1_later(s, tmp_path, ANM, full=False, start=620, rows=M1_ALL_ZERO[:2], cc="PPO")
    elif case != "claim_unnamed_one_state":
        low_own(s, tmp_path, plan=ANM, cc="INDIANA MEDICAID" if case == "claim_unnamed_own_unnamed" else "PPO")
    if case == "claim_unnamed_own_unnamed":
        m1_later(s, tmp_path, ANM, full=False, start=630, rows=M1_ALL_ZERO, cc="INDIANA MEDICAID")
    det, listed, unseen = _run(s, lg, today=TODAY)
    cid = F.claim_id(95)
    item = listed.get(cid)
    assert item is not None, (dict(det.ema_counts), det.retired.get(_fid("837_OPEN_CLAIM", cid)))
    assert not det.ema_counts.get("open_claim_medicaid_nothing_owed"), dict(det.ema_counts)
    ev = json.loads(item["evidence"])
    if case in ("claim_unnamed_own_unnamed", "claim_unnamed_answers_unnamed"):
        assert item["shortfall_cents"] == 1625, (item["shortfall_cents"], item["hint"])
        assert "medicaid_rate_less_paid" not in ev, ev["medicaid_rate_less_paid"]
        assert _drawer_expected(s, cid) == 1625
        s.close()
        return
    # release 1 (the lead's decision of 14 Dec 2026): the rule sizes nothing below the share; listed as on f6f2d07
    mr = _kept_for_a_check(s, det, listed, cid, size=1625, share=1625, plan=AKY_EMA if named else ANM_EMA,
                           owed=600)["medicaid_check_first"]
    assert [r[2] for r in mr["lines"]] == [2900, 4100] and [r[4] for r in mr["lines"]] == [0, 600], mr["lines"]
    assert mr["later_answers"] == {"less": 4, "full": 0, "more": 0, "other": 0, "unread": 0}, mr["later_answers"]
    assert "99212 $41.00 less $35.00 paid: $6.00" in item["hint"], item["hint"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", ["claim_ky", "claim_unnamed", "other_much_larger", "other_alone_the_year_before",
                                  "a_code_of_few_own_lines", "second_amount_within_a_dollar", "second_amount_on_four_lines"])
def test_m1_a_plan_whose_own_lines_show_two_rates_for_a_code_is_not_priced_by_them(tmp_path, kind, monkeypatch, case):
    """The fifth review (N4): a company's Kentucky and Indiana Medicaid plans share one payer name and id, and no
    remittance of either names a state. Every line under the id is the plan's own, so both plans' lines were pooled
    and the majority's rate priced the claim. The claim: Medicare paid the 17000 $30.00 and the 99212 $35.00 and
    left $16.25. Kentucky's 25 own claims pay the 99212 $41.00, so it owes $6.00; Indiana's 60 pay it $20.00, and
    Indiana's rate retired the claim at $0. A plan pays one rate for a code: where a year's lines show a code at a
    second amount, more than a dollar apart, on as many lines as a rate is read on (five), they may be two plans'
    and nothing says which is the claim's. No rate is read on them for any code, nor on another year's in their
    place, and the claim keeps the $16.25 share. (claim_ky) The 837 sent it to Anthem Kentucky Medicaid.
    (claim_unnamed) Its names give no state. (other_much_larger) Indiana has 240 claims: its rate holds over nine in
    ten of the lines, and the claim still keeps the share. (other_alone_the_year_before) Indiana's 60 claims of the
    year before are the only lines of that year: a year whose lines show two rates is not passed over for another
    year's. (a_code_of_few_own_lines) The claim bills only a 99213: Medicare paid $50.00 and left $12.50. Kentucky's
    three 99213s under the id pay $60.00, too few to read a rate on, so it owes $10.00; Indiana's 60 pay $35.00, a
    clear majority, and Indiana's rate retired the claim at $0. The plan's four answers as a later payer are of
    17000s (Indiana's $15.00 is about half of Kentucky's $29.00, so it is read as a second procedure's half and the
    17000 shows one rate). The 99212s show the year's lines may be two plans', so no code is priced on them, the
    99213 and the 17000 too: the claim keeps the $12.50 share. (second_amount_within_a_dollar) The control: six
    other claims under the id pay the 99212 $40.50, less than a dollar from $41.00 (a rate that changed by cents,
    say): the plan's rate is $41.00 and the rule's figure is $6.00, as before. (second_amount_on_four_lines) The control
    on the count: four other claims under the id pay the 99212 $20.00, fewer lines than a rate is read on, so they are
    not a rate of their own and the plan's rate is its clear majority's, $41.00: the rule's figure is $6.00, as before.
    In release 1 (the lead's decision of 14 Dec 2026) that figure is the check, the item staying at the $16.25 share. The
    control of one plan alone under its id with no state named is priced at its own rate too (Teststate Medicaid,
    above)."""
    named = case != "claim_unnamed"
    few = case == "a_code_of_few_own_lines"
    paid = dict(codes=("99213",), charges=(150.00,), first_paid=(50.00,), contractual=(87.50,), left="12.50") if few else \
        dict(first_paid=(30.00, 35.00), contractual=(72.50, 76.25), left="16.25")
    s, lg = m1_world(tmp_path, kind, monkeypatch, n=96, **paid, later=None, second=ANM, second_ema=AKY_EMA if named else ANM_EMA,
                     cc="PPO", sent_to=ANM_KY if named else None)
    # (with a 99213 alone, the plan's four answers as a later payer are of 17000s, each paying $0.00)
    m1_later(s, tmp_path, ANM, full=False, rows=M1_17000_ZERO if few else M1_ALL_ZERO, cc="PPO")
    if few:
        low_own(s, tmp_path, plan=ANM, n=3, start=1200, rates=("41.00", "29.00"), extra=("99213", "150.00", "60.00"))
        low_own(s, tmp_path, plan=ANM, extra=("99213", "150.00", "35.00"))
    elif case == "second_amount_within_a_dollar":
        low_own(s, tmp_path, plan=ANM, n=6, rates=("40.50", "29.00"))
    elif case == "second_amount_on_four_lines":
        low_own(s, tmp_path, plan=ANM, n=4)
    else:
        low_own(s, tmp_path, plan=ANM, n=240 if case == "other_much_larger" else 60)
    if case == "other_alone_the_year_before":
        low_own(s, tmp_path, plan=ANM, start=1100, year="2025")
    det, listed, unseen = _run(s, lg, today=TODAY)
    cid = F.claim_id(96)
    item = listed.get(cid)
    assert item is not None, (dict(det.ema_counts), det.retired.get(_fid("837_OPEN_CLAIM", cid)))
    assert not det.ema_counts.get("open_claim_medicaid_nothing_owed"), dict(det.ema_counts)
    ev = json.loads(item["evidence"])
    if case in ("second_amount_within_a_dollar", "second_amount_on_four_lines"):
        # release 1 (the lead's decision of 14 Dec 2026): the rule sizes nothing below the share; listed as on f6f2d07
        mc = _kept_for_a_check(s, det, listed, cid, size=1625, share=1625, plan=AKY_EMA, owed=600)["medicaid_check_first"]
        assert [r[2] for r in mc["lines"]] == [2900, 4100], mc
        assert not det.ema_counts.get("open_claim_medicaid_two_rates"), dict(det.ema_counts)
        s.close()
        return
    share = 1250 if few else 1625
    # the sixth review (N7): each claim the check keeps at the share is counted with the share's dollars, so the check's
    # reach can be measured on real data
    assert det.ema_counts.get("open_claim_medicaid_two_rates") == 1, dict(det.ema_counts)
    assert det.ema_counts.get("open_claim_medicaid_two_rates_cents") == share, dict(det.ema_counts)
    assert item["shortfall_cents"] == share, (item["shortfall_cents"], item["hint"])
    assert "medicaid_rate_less_paid" not in ev, ev["medicaid_rate_less_paid"]
    assert _drawer_expected(s, cid) == share
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", ["with_low", "alone", "retired_with_low", "share_under_the_rate"])
def test_m1_a_claim_priced_at_the_plans_own_rate_is_sized_and_shown_at_that_rate_never_the_groups(tmp_path, kind, monkeypatch,
                                                                                                    case):
    """The fourth review (L2): the rule could only lower the claim's size, which was still the claim priced at the payer
    group's rate. Medicare paid $1.00 on each service and its 837 says it left $150.00. Teststate Medicaid's own rates are
    $29.00 and $41.00, so it owes $28.00 and $40.00, $68.00 in all, as its hint said; its four answers as a later payer
    paid $0.00. (with_low) Lowrate Medicaid, another plan of 'Medicaid (other)', pays less on more claims, and the item
    was $49.00, partly at the group's $20.00 for the 99212, while its evidence lines and their basis kept the group's
    figures. The branch made the item $68.00. In release 1 the rule sizes nothing below the share (the lead's decision of
    14 Dec 2026), and $68.00 is below the $150.00 share: the item is the claim as on f6f2d07, $49.00 with Lowrate in the
    group and $70.00 with Teststate alone (alone), and the $68.00 is the hint's and the drawer's check.
    (share_under_the_rate) Lowrate in the group, and Medicare's 837 says it left $50.00: the plan's own rates less
    Medicare's payment ($68.00) cover the whole share, so the item is the $50.00 share, above the group's $49.00, its
    lines are the plan's own figures and each line's basis says so. (retired_with_low) Lowrate in the group, and Medicare
    paid $79.00 and $58.00, above Teststate's rates, and left $60.00: the rule finds nothing owed. It is counted with the
    $60.00 share, as the guide says, never with the lower figure the group's rates price the claim at ($49.00). The
    branch retired it at $0; release 1 keeps it listed for a person to check the plan's answer, at $49.00 as on f6f2d07
    (_kept_for_a_check)."""
    if case == "retired_with_low":
        s, lg = m1_world(tmp_path, kind, monkeypatch, n=93, contractual=(6.00, 27.00), left="60.00", later=None)
        m1_later(s, tmp_path, MCD, full=False, rows=M1_ALL_ZERO)
        low_own(s, tmp_path)
        det, listed, unseen = _run(s, lg, today=TODAY)
        # release 1 (the lead's decision of 14 Dec 2026): the rule sizes nothing below the share; listed as on f6f2d07
        _kept_for_a_check(s, det, listed, F.claim_id(93), size=4900, share=6000, plan=MCD_EMA)
        s.close()
        return
    share = 5000 if case == "share_under_the_rate" else 15000
    s, lg = m1_world(tmp_path, kind, monkeypatch, n=91, first_paid=(1.00, 1.00), later=None, left=f"{share / 100:.2f}",
                     contractual=(84.00, 94.00) if case == "share_under_the_rate" else (34.00, 44.00))
    m1_later(s, tmp_path, MCD, full=False, rows=M1_ALL_ZERO)
    if case != "alone":
        low_own(s, tmp_path)
    det, listed, unseen = _run(s, lg, today=TODAY)
    cid = F.claim_id(91)
    item = listed.get(cid)
    assert item is not None, (dict(det.ema_counts), det.retired.get(_fid("837_OPEN_CLAIM", cid)))
    if case != "share_under_the_rate":
        # release 1 (the lead's decision of 14 Dec 2026): the rule sizes nothing below the share; listed as on f6f2d07
        _kept_for_a_check(s, det, listed, cid, size=4900 if case == "with_low" else 7000, share=15000, plan=MCD_EMA, owed=6800)
        s.close()
        return
    assert item["shortfall_cents"] == 5000, (item["shortfall_cents"], item["hint"])
    ev = json.loads(item["evidence"])
    assert "medicaid_check_first" not in ev and ev["medicaid_rate_less_paid"]["owed_cents"] == 6800, ev
    assert [(ln[0], ln[3]) for ln in ev["lines"]] == [("17000", 2900), ("99212", 4100)], ev["lines"]
    assert all(b.startswith("the plan's own 2026 rate for ") and "on its own remittances" in b for b in ev["line_basis"]), ev["line_basis"]
    assert "$68.00 in all, no less than the $50.00 share, so the item is that share" in item["hint"], item["hint"]
    assert "4 of its own answers as a later payer on file paid so, and none paid more" in item["hint"], item["hint"]
    assert _drawer_expected(s, cid) == 5000
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_m1_the_claims_not_chased_and_their_dollars_are_on_the_data_tab(tmp_path, kind, monkeypatch):
    """The review of 11 Dec 2026 (F5): a claim the rule does not chase is off every list, so its share's dollars must be on a
    page. The Data tab's "Running on its own" panel counts the claims and the shares they carried, from the items on Work
    now (the release review's patient-2; the dashboard's copy holds them too), and Ask reads the same figure. The panel names no claim, and
    the biller's guide says so instead of promising names it does not give (the second review of 11 Dec 2026, R2-3).
    Release 1 (the lead's decision of 14 Dec 2026): the rule takes no claim off the list, so the count stays a count, now
    of the claims kept on the list for a person to check the plan's answer, and the panel, Ask and the guide say so."""
    from remitwatch import ask_status, selfcheck
    s, lg = m1_world(tmp_path, kind, monkeypatch)
    det, listed, unseen = _run(s, lg, today=TODAY)
    # release 1 (the lead's decision of 14 Dec 2026): the rule never retires a claim at $0; listed at the share for a check
    assert F.claim_id(77) in listed and det.ema_counts["open_claim_medicaid_nothing_owed_cents"] == 4300, dict(det.ema_counts)
    panel = selfcheck.panel(s.conn)
    assert panel.get("medicaid_nothing_owed") == {"n": 1, "cents": 4300}, panel.get("medicaid_nothing_owed")
    line = [t for t in panel["lines"] if "Medicaid" in t]
    assert line and "1 claim" in line[0] and "$43" in line[0] and "adjust the share off in EMA" in line[0], panel["lines"]
    assert ("They stay on the Work now list" in line[0] and "a person checks the plan's answer before anyone is billed" in line[0]
            and "not chased" not in line[0]), line[0]
    money = ask_status._money(panel)
    assert "claims_to_medicaid_not_chased" not in money, money
    assert money["claims_to_medicaid_kept_for_a_check"]["claims"] == 1, money
    assert "kept on the Work now list" in money["claims_to_medicaid_kept_for_a_check"]["words"], money
    assert not any(F.claim_id(77) in t for t in panel["lines"]), panel["lines"]
    ops = " ".join(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "OPERATIONS.md"),
                        encoding="utf-8").read().split())
    assert ('"Running on its own" panel counts these claims with their shares\' dollars, as claims kept on the list for a check'
            in ops and "the claim is not chased" not in ops and "panel names those claims" not in ops), \
        "docs/OPERATIONS.md must say that these claims stay listed and what the panel shows of them"
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_m1_what_the_first_payer_paid_is_read_from_its_remittance_where_one_is_on_file(tmp_path, kind, monkeypatch):
    """The paid amounts come from the bill's remittances first (what still stands of each line), from EMA only where no
    remittance holds every service, and never from the Medicaid plan's own answers. The first payer's 835 of the bill pays
    the 17000 $79.00 and the 99212 $10.00 (with a later reversal and repayment of the 99212 at $12.00); the plan's own
    earlier $0 answer of the bill is not counted. A service no source holds gives no figure: nothing is decided."""
    from remitwatch.detect import Detector
    from tests.test_sweep_fix3 import ln, remit
    s, lg = m1_world(tmp_path, kind, monkeypatch, n=80)
    pcn, s5 = F.claim_id(80), VISIT.isoformat()
    remit(s, trace="8801001", paid_on="2026-03-08", payer="MEDICARE TEST", claims=[
        {"pcn": pcn, "cfi": "MB", "lines": [ln("17000", 110, 79.00, [("CO", "45", 12.00), ("PR", "2", 19.00)], svc=s5, allowed=98),
                                            ln("99212", 120, 10.00, [("CO", "45", 100.00), ("PR", "2", 10.00)], svc=s5, allowed=20)]}])
    remit(s, trace="8801002", paid_on="2026-03-20", payer="MEDICARE TEST", claims=[
        {"pcn": pcn, "cfi": "MB", "status": "22", "lines": [ln("99212", -120, -10.00, [("CO", "45", -100.00), ("PR", "2", -10.00)],
                                                                svc=s5, allowed=-20)]},
        {"pcn": pcn, "cfi": "MB", "lines": [ln("99212", 120, 12.00, [("CO", "45", 96.00), ("PR", "2", 12.00)], svc=s5, allowed=24)]}])
    remit(s, trace="8801003", paid_on="2026-03-25", payer="TESTSTATE MEDICAID", payer_id="TSM01", claims=[
        {"pcn": pcn, "cfi": "MC", "status": "2", "lines": [ln("17000", 110, 0.00, [("OA", "23", 110.00)], svc=s5)]}])
    det = Detector(s, run_id="m1", today=TODAY)
    det.run()
    lines = [["17000", s5, 11000, 2900], ["99212", s5, 12000, 4100]]
    got = det._medicaid_after_paid(pcn, "Medicaid (other)", F.link_no(80), lines)
    assert got["source"] == "835" and [r[3] for r in got["lines"]] == [7900, 1200], got
    assert [r[4] for r in got["lines"]] == [0, 2900] and got["owed_cents"] == 2900, got
    # EMA's postings where no remittance of the bill is on file (another claim of the same visit's EMA claim)
    other = det._medicaid_after_paid(F.claim_id(81), "Medicaid (other)", F.link_no(80), lines)
    assert other["source"] == "ema" and [r[3] for r in other["lines"]] == [7900, 5800], other
    # a service neither source holds, or one with no rate of the plan's own: nothing decided
    assert det._medicaid_after_paid(F.claim_id(81), "Medicaid (other)", F.link_no(80), lines + [["11104", s5, 9000, 2000]]) is None
    assert det._medicaid_after_paid(pcn, "Medicaid (other)", F.link_no(80), [["17000", s5, 11000, None]]) is None
    lg.close()
    s.close()


def _unproven_at(s, det, listed, cid: str, size: int) -> None:
    """The plan's own answers do not show the Medicaid rule: the claim is listed at `size` on the list and in the drawer,
    with neither the rule's figure nor its check, and the run counts the rule as not proven."""
    item = listed.get(cid)
    assert item is not None and item["shortfall_cents"] == size, (item and item["shortfall_cents"], dict(det.ema_counts))
    ev = json.loads(item["evidence"])
    assert "medicaid_rate_less_paid" not in ev and "medicaid_check_first" not in ev, ev
    assert det.ema_counts.get("open_claim_medicaid_rule_unproven") == 1, dict(det.ema_counts)
    assert not det.ema_counts.get("open_claim_medicaid_nothing_owed"), dict(det.ema_counts)
    assert _drawer_expected(s, cid) == size


# Medicare paid the 17000 $30.00 and the 99212 $35.00 and left $16.25: the plan's $29.00 and $41.00 rates leave $6.00 owed
M1_PART = dict(first_paid=(30.00, 35.00), contractual=(72.50, 76.25), left="16.25")


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", ["named_full", "unnamed_full", "unnamed_more", "unnamed_full_beside_indiana", "no_extra"])
def test_m1_an_answer_of_the_plan_that_names_no_state_never_lets_the_rule_take_an_owed_claim_off_the_list(tmp_path, kind,
                                                                                                         monkeypatch, case):
    """The sixth review (N5): the plan's answers as a later payer that name no state were dropped from the guard that keeps
    the share (the review of 11 Dec 2026, F5) whenever the claim's names give a state and a line under its id names one.
    The claim went to Anthem Kentucky Medicaid under the shared payer id after Medicare paid the 17000 $79.00 and the 99212
    $58.00 and left $43.00. Kentucky's 25 own claims (KENTUCKY MEDICAID) pay $29.00 and $41.00, below what Medicare paid,
    and its four answers as a later payer (KENTUCKY MEDICAID) paid its rate less Medicare's payment. One more answer under
    the same name and id names no state (PPO): (unnamed_full) it paid Medicare's whole $16.50 share; (unnamed_more) it paid
    $10.00, more than its rate less the payment; (unnamed_full_beside_indiana) it paid the whole share, and Indiana's 60
    claims under the id (INDIANA MEDICAID) pay $20.00 and $15.00, so the claim at its payer group's rate is $35.00. The
    branch retired each at $0. Nothing says that answer is another plan's, so the guard reads it (the seventh review, N5):
    the rule is not proven and the claim is listed as on f6f2d07, at the $43.00 share, or at the group's $35.00 where
    Indiana's rates price the claim below the share. (no_extra) Kentucky's answers alone: the rule finds nothing owed. In
    release 1 the rule takes no claim off the list: it stays listed at the $43.00 share for a person to check the plan's
    answer (_kept_for_a_check). (named_full) The control: the answer that paid the whole share names KENTUCKY MEDICAID, so
    the rule is not proven and the claim keeps the $43.00 share with no check of the rule."""
    s, lg = m1_world(tmp_path, kind, monkeypatch, n=97, later=None, second=ANM, second_ema=AKY_EMA, cc="KENTUCKY MEDICAID",
                     sent_to=ANM_KY)
    m1_later(s, tmp_path, ANM, full=False, cc="KENTUCKY MEDICAID")
    if case == "named_full":
        m1_later(s, tmp_path, ANM, full=True, start=640, rows=M1_LATER[:1], cc="KENTUCKY MEDICAID")
    elif case == "unnamed_full":
        m1_later(s, tmp_path, ANM, full=True, start=640, rows=M1_LATER[:1], cc="PPO")
    elif case == "unnamed_more":
        m1_later(s, tmp_path, ANM, full=False, start=640, rows=M1_LATER[:1], cc="PPO", paid_as=("10.00",))
    elif case == "unnamed_full_beside_indiana":
        low_own(s, tmp_path, plan=ANM, cc="INDIANA MEDICAID")
        m1_later(s, tmp_path, ANM, full=True, start=640, rows=M1_LATER[:1], cc="PPO")
    det, listed, unseen = _run(s, lg, today=TODAY)
    cid = F.claim_id(97)
    if case != "no_extra":
        # (the seventh review, N5: the unnamed answer is read, so the rule is not proven; listed as on f6f2d07)
        _unproven_at(s, det, listed, cid, 3500 if case == "unnamed_full_beside_indiana" else 4300)
        s.close()
        return
    # release 1 (the lead's decision of 14 Dec 2026): the rule never retires a claim at $0; listed at the share for a check
    _kept_for_a_check(s, det, listed, cid, size=4300, share=4300, plan=AKY_EMA)
    s.close()


def _later_in(s, tmp_path, plan: tuple, *, year: str, start: int, rows: tuple, allowed: bool = False, cc: str = "PPO",
              paid: str | None = None) -> None:
    """Medicare's answers to `rows` (claims from `start`, services of April 14 of `year`) and `plan`'s answer to each as the
    second payer, paying the whole share Medicare left, or `paid`; with `allowed`, its answers give an allowed amount of
    $41.00."""
    dos = f"{year}0414"
    first = [claim(start + i, svc(code, charge, paid, f"{float(paid) + float(share):.2f}",
                                  f"CAS*CO*45*{float(charge) - float(paid) - float(share):.2f}~CAS*PR*2*{share}~", dos=dos),
                   cfi="MB", dos=dos) for i, (code, charge, paid, share) in enumerate(rows)]
    _remits(s, tmp_path, first, f"{year}0424", payer="MEDICARE TEST", payer_id="00888")
    second = [claim(start + i, svc(code, charge, paid or share, "41.00" if allowed else None,
                                   f"CAS*OA*23*{float(charge) - float(paid or share):.2f}~", dos=dos),
                    status="2", cfi="MC", dos=dos, plan=cc) for i, (code, charge, _p, share) in enumerate(rows)]
    _remits(s, tmp_path, second, f"{year}0508", payer=plan[0], payer_id=plan[1])


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", ["full_in_split_year", "full_in_split_year_with_allowed", "full_in_clean_year", "no_full"])
def test_m1_an_answer_of_a_year_whose_lines_show_two_rates_never_lets_the_rule_take_an_owed_claim_off_the_list(tmp_path, kind,
                                                                                                              monkeypatch, case):
    """The sixth review (N6): the plan's answers as a later payer are judged by its own rate, and a year whose own lines show
    a code at two rates gives no rate (the fifth review, N4), so an answer of that year with no allowed amount of its own was
    not read. One plan, Teststate Medicaid. The claim: Medicare paid $79.00 and $58.00 and left $43.00; the plan's 2026
    claims pay $41.00 and $29.00, and its four 2026 answers as a later payer paid its rate less Medicare's payment. In 2025
    it moved its 99212 from $39.00 to $41.00 (10 claims at each). (full_in_split_year) Its one 2025 answer as the second
    payer paid Medicare's whole $16.50 share, with no allowed amount: the answer was not read and the branch retired the
    claim at $0. An answer that paid the whole share says the plan pays so whatever its rate was, so it is read now (the
    seventh review, N6): the rule is not proven and the claim keeps the $43.00 share with no check of the rule. (no_full)
    The 2026 answers alone: the rule finds nothing owed; in release 1 the rule takes no claim off the list, so it stays
    listed at the $43.00 share for a person to check the plan's answer (_kept_for_a_check). (full_in_split_year_with_allowed)
    and (full_in_clean_year) The controls: the answer gives its allowed amount ($41.00), or is of 2026: it is read, the
    rule is not proven, and the claim keeps the $43.00 share with no check of the rule."""
    s, lg = m1_world(tmp_path, kind, monkeypatch, n=88, later=None)
    m1_later(s, tmp_path, MCD, full=False)
    low_own(s, tmp_path, plan=MCD, n=10, start=1500, year="2025", rates=("39.00", "29.00"))
    low_own(s, tmp_path, plan=MCD, n=10, start=1520, year="2025", rates=("41.00", "29.00"))
    if case != "no_full":
        _later_in(s, tmp_path, MCD, year="2026" if case == "full_in_clean_year" else "2025", start=1600, rows=M1_LATER[:1],
                  allowed=case == "full_in_split_year_with_allowed")
    det, listed, unseen = _run(s, lg, today=TODAY)
    cid = F.claim_id(88)
    if case != "no_full":
        # (full_in_split_year: the seventh review, N6, the answer that paid the whole share is read; the rule is not proven)
        _unproven_at(s, det, listed, cid, 4300)
        s.close()
        return
    # release 1 (the lead's decision of 14 Dec 2026): the rule never retires a claim at $0; listed at the share for a check
    _kept_for_a_check(s, det, listed, cid, size=4300, share=4300, plan=MCD_EMA)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", ["rejected", "reached"])
def test_m1_a_claim_rejected_before_it_reached_the_plan_has_no_answer_of_the_plans_to_check(tmp_path, kind, monkeypatch, case):
    """The seventh review (NF2): the judges' claim (Medicare paid $79.00 and $58.00, above the plan's $29.00 and $41.00, and
    left $43.00), and EMA's A/R of April 1 calls it Rejected: it never reached the plan. It is listed under Fix and
    resubmit at the $43.00 share, as on f6f2d07, and its drawer says to fix and send it again. Its hint said to check the
    plan's answer before anyone is billed, an answer that cannot exist, and the Data tab counted it among the claims kept
    for that check. Now a claim rejected before the payer gets neither the check's words nor its evidence, and is not
    counted. (reached) The control: no rejection, the claim kept for a check as before."""
    s, lg = m1_world(tmp_path, kind, monkeypatch)
    if case == "rejected":
        s.conn.execute("""INSERT INTO ema_ar (file_id, row_no, as_of, claim_id, claim_status, cpt, svc, party, coverage, balance_cents)
                          VALUES ('ar-nf2', 1, '2026-04-01', ?, 'Rejected', '17000', '2026-03-05', 'insurance', 'secondary', 0)""",
                       (F.claim_id(77),))
        s.conn.commit()
    det, listed, unseen = _run(s, lg, today=TODAY)
    cid = F.claim_id(77)
    if case == "reached":
        _kept_for_a_check(s, det, listed, cid, size=4300, share=4300, plan=MCD_EMA)
        s.close()
        return
    from remitwatch import story
    s.conn.row_factory = None
    rows = s.conn.execute("""SELECT finding_id, signal, shortfall_cents, hint, evidence FROM findings WHERE patient_control_number=?
                             AND COALESCE(stale,0)=0""", (cid,)).fetchall()
    assert [(r[1], r[2]) for r in rows] == [("REJECTED_PRE_PAYER", 4300)], [(r[1], r[2]) for r in rows]
    fid, _sig, _size, hint, ev = rows[0]
    ev = json.loads(ev)
    assert "medicaid_check_first" not in ev and "medicaid_rate_less_paid" not in ev, ev
    assert "check the plan's answer" not in hint and "owes $0.00 on this claim" not in hint, hint
    assert not det.ema_counts.get("open_claim_medicaid_nothing_owed"), dict(det.ema_counts)
    nxt = story.explain(s.conn, fid, today=TODAY)["next_step"]
    assert nxt["expected_cents"] == 4300 and nxt["action"].startswith("Open the clearinghouse's rejection of this claim in EMA, fix what it names"), nxt
    assert "(other)" not in nxt["action"] and "medicaid" in nxt["action"].lower(), nxt["action"]        # (the plan's own name, never a group's)
    assert not any("Medicaid" in x for x in nxt["steps"]), nxt["steps"]
    s.close()


def _paid_on_an_earlier_submission(s, plan: tuple, n: int, paid: float) -> None:
    """`plan`'s answer, as the second payer, to an earlier submission of claim `n`'s bill (its claim id with C000), paying
    `paid` in all on its 17000 and 99212 of March 5."""
    from tests.test_sweep_fix3 import ln, remit
    half, s5 = round(paid / 2, 2), VISIT.isoformat()
    remit(s, trace=f"88{n:03d}01", paid_on="2026-03-25", payer=plan[0], payer_id=plan[1], claims=[
        {"pcn": F.claim_id(n)[:-4] + "C000", "cfi": "MC", "status": "2",
         "lines": [ln("17000", 110, half, [("OA", "23", 110 - half)], svc=s5),
                   ln("99212", 120, paid - half, [("OA", "23", 120 - paid + half)], svc=s5)]}])
    s.conn.commit()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", ["nothing_owed_paid_all", "two_rates_paid_all", "nothing_owed_paid_part"])
def test_m1_the_medicaid_counts_are_only_of_claims_that_stay_listed(tmp_path, kind, monkeypatch, case):
    """The seventh review (NF1): the Data tab and Ask say the claims the Medicaid rule counts stay on the Work now list, but
    the rule counted a claim before the later steps that can still drop it. (nothing_owed_paid_all) The judges' claim
    (the plan's own rate finds $0 owed on the $43.00 share), and the plan paid $43.00 on an earlier submission of the same
    bill: that payment covers the claim's size, so it is not listed (as on f6f2d07), and it was still counted among the
    claims kept on the list for a check. (two_rates_paid_all) The same with a plan whose 2026 lines show the 99212 at two
    rates and a $16.25 share the plan paid on an earlier submission: counted as a claim the two-rate check kept at the
    share. Now neither is counted. (nothing_owed_paid_part) The control: the plan paid $20.00 on the earlier submission,
    the claim is listed at the $23.00 left, as on f6f2d07, and counted with its $43.00 share."""
    if case == "two_rates_paid_all":
        s, lg = m1_world(tmp_path, kind, monkeypatch, n=98, second=ANM, first_paid=(30.00, 35.00), contractual=(72.50, 76.25),
                         left="16.25", later=None, second_ema=AKY_EMA, cc="PPO", sent_to=ANM_KY)
        m1_later(s, tmp_path, ANM, full=False, rows=M1_ALL_ZERO, cc="PPO")
        low_own(s, tmp_path, plan=ANM, n=10, rates=("38.00", "29.00"))
        _paid_on_an_earlier_submission(s, ANM, 98, 16.25)
        n = 98
    else:
        s, lg = m1_world(tmp_path, kind, monkeypatch)
        _paid_on_an_earlier_submission(s, MCD, 77, 43.00 if case == "nothing_owed_paid_all" else 20.00)
        n = 77
    det, listed, unseen = _run(s, lg, today=TODAY)
    cid = F.claim_id(n)
    from remitwatch import selfcheck
    panel = selfcheck.panel(s.conn)
    if case.endswith("paid_all"):
        assert cid not in listed and det.ema_counts.get("open_claim_own_payer_paid_all") == 1, dict(det.ema_counts)
        assert not any(det.ema_counts.get(k) for k in ("open_claim_medicaid_nothing_owed", "open_claim_medicaid_nothing_owed_cents",
                                                       "open_claim_medicaid_two_rates", "open_claim_medicaid_two_rates_cents")), \
            dict(det.ema_counts)
        assert panel.get("medicaid_nothing_owed") is None, panel.get("medicaid_nothing_owed")
        s.close()
        return
    item = listed.get(cid)
    assert item is not None and item["shortfall_cents"] == 2300, (item and item["shortfall_cents"], dict(det.ema_counts))
    assert panel.get("medicaid_nothing_owed") == {"n": 1, "cents": 4300}, panel.get("medicaid_nothing_owed")
    assert det.ema_counts.get("open_claim_medicaid_nothing_owed_cents") == 4300, dict(det.ema_counts)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", ["no_payer_before", "payer_before_on_file"])
def test_m1_an_answer_of_the_plans_with_no_answer_of_the_payer_before_it_on_file_is_not_read_as_paying_no_more(tmp_path, kind,
                                                                                                             monkeypatch, case):
    """The lead's decision of 14 Dec 2026: every clause of the hint's proof is true against the raw rows, and none says
    that none of the plan's answers paid more unless the guard read every one. (no_payer_before) The judges' claim, which
    the plan's own rate finds $0 owed on, and the plan's own answer, as the second payer, to an earlier submission of this
    very bill, paying $20.00: the payer before it has no answer of those services on file (what it paid comes from EMA),
    so the guard cannot read that answer against the plan's rate and passed it over in silence. The hint, which names
    that $20.00 payment itself, said that 4 of the plan's answers paid its rate less the payment "and none paid more".
    Now it says that 2 more (the answer's two services, as the guard counts answers) were not read, and why, and the
    claim is listed as before (the $23.00 left once the $20.00 is
    taken off). (payer_before_on_file) The control: the plan's 4 answers with the payer before it on file, and none
    other: "and none paid more", as before."""
    s, lg = m1_world(tmp_path, kind, monkeypatch)
    if case == "no_payer_before":
        _paid_on_an_earlier_submission(s, MCD, 77, 20.00)
    det, listed, unseen = _run(s, lg, today=TODAY)
    cid = F.claim_id(77)
    item = listed.get(cid)
    assert item is not None, dict(det.ema_counts)
    la, hint = json.loads(item["evidence"])["medicaid_check_first"]["later_answers"], item["hint"]
    if case == "payer_before_on_file":
        assert item["shortfall_cents"] == 4300 and la["less"] == 4 and la["unread"] == 0, (item["shortfall_cents"], la)
        assert "4 of its own answers as a later payer on file paid so, and none paid more" in hint, hint
        s.close()
        return
    assert item["shortfall_cents"] == 2300 and la["less"] == 4 and la["unread"] == 2, (item["shortfall_cents"], la)
    assert "none paid more" not in hint, hint
    assert ("4 of its own answers as a later payer on file paid so; 2 more were not read against its rate (no answer of the "
            "payer before it on file for the service)") in hint, hint
    s.close()


def test_m1_the_hint_names_why_each_of_the_plans_answers_was_not_read():
    """The words of the Medicaid hint for the plan's answers the guard could not read: one reason alone, or each with its
    count; "none paid more" only where every one was read, and nothing said of more where one paid the whole share."""
    from remitwatch.detect import _medicaid_answers_words as words
    base = {"less": 4, "full": 0, "more": 0, "other": 0}
    assert words(dict(base, unread=0)) == "4 of its own answers as a later payer on file paid so, and none paid more"
    assert words(dict(base, unread=1)) == ("4 of its own answers as a later payer on file paid so; 1 more was not read "
                                           "against its rate (no rate of its own for the year and no allowed amount)")
    assert words(dict(base, unread=4, no_payer_before=2, no_service=1)) == (
        "4 of its own answers as a later payer on file paid so; 4 more were not read against its rate (2 with no answer of "
        "the payer before it on file for the service, 1 with no rate of its own for the year and no allowed amount, 1 with "
        "no service code or date)")
    assert words(dict(base, unread=1, no_service=1)).endswith("; 1 more was not read against its rate (no service code or date)")
    assert words(dict(base, unread=2, full=1)) == "4 of its own answers as a later payer on file paid so"
    assert words(dict(base, less=0, unread=2)) == "" and words(None) == ""


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", ["named_full", "unnamed_full", "unnamed_more", "unnamed_less", "no_extra"])
def test_m1_an_answer_under_the_plans_name_and_id_that_names_no_state_is_read_by_the_guard(tmp_path, kind, monkeypatch, case):
    """The seventh review (N5, its cause): an answer as a later payer under the plan's own name and payer id that names no
    state, beside lines that name the plan's state, was left out of the guard that keeps the share (the review of 11 Dec
    2026, F5). Where the rule's figure was above $0 it sized the claim below the share, and the hint said that none of the
    plan's answers paid more, which a person reading the remittances finds false. The claim went to Anthem Kentucky
    Medicaid under the shared payer id; Medicare paid the 17000 $30.00 and the 99212 $35.00 and left $16.25; Kentucky's
    rates ($29.00 and $41.00) leave $6.00. Its four answers as a later payer (KENTUCKY MEDICAID) paid its rate less
    Medicare's payment. One more under the same name and id: (unnamed_full) names no state and paid the whole share;
    (unnamed_more) names no state and paid $10.00, more than its rate less the payment. Nothing says that answer is another
    plan's, so it is read: the rule is not proven and the claim keeps the $16.25 share, as on f6f2d07. (unnamed_less) An
    unnamed answer that paid its rate less the payment ($0.00 here) proves nothing either way: it is not counted among the
    plan's answers that paid so, and the rule stands on Kentucky's four. (named_full) The control: the answer names
    KENTUCKY MEDICAID, the same as unnamed_full. (no_extra) Kentucky's answers alone: the rule stands. Where it stands,
    its $6.00 is below the share, so in release 1 (the lead's decision of 14 Dec 2026) the $6.00 is the hint's and the
    drawer's check, and the item stays at the $16.25 share, as on f6f2d07."""
    s, lg = m1_world(tmp_path, kind, monkeypatch, n=97, later=None, second=ANM, second_ema=AKY_EMA, cc="KENTUCKY MEDICAID",
                     sent_to=ANM_KY, **M1_PART)
    m1_later(s, tmp_path, ANM, full=False, cc="KENTUCKY MEDICAID")
    if case == "named_full":
        m1_later(s, tmp_path, ANM, full=True, start=640, rows=M1_LATER[:1], cc="KENTUCKY MEDICAID")
    elif case == "unnamed_full":
        m1_later(s, tmp_path, ANM, full=True, start=640, rows=M1_LATER[:1], cc="PPO")
    elif case == "unnamed_more":
        m1_later(s, tmp_path, ANM, full=False, start=640, rows=M1_LATER[:1], cc="PPO", paid_as=("10.00",))
    elif case == "unnamed_less":
        m1_later(s, tmp_path, ANM, full=False, start=640, rows=M1_LATER[:1], cc="PPO")
    det, listed, unseen = _run(s, lg, today=TODAY)
    cid = F.claim_id(97)
    if case not in ("no_extra", "unnamed_less"):
        _unproven_at(s, det, listed, cid, 1625)
        s.close()
        return
    # release 1 (the lead's decision of 14 Dec 2026): the rule sizes nothing below the share; listed as on f6f2d07
    mc = _kept_for_a_check(s, det, listed, cid, size=1625, share=1625, plan=AKY_EMA, owed=600)["medicaid_check_first"]
    assert mc["later_answers"] == {"less": 4, "full": 0, "more": 0, "other": 0, "unread": 0}, mc["later_answers"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", ["full_in_split_year", "full_in_clean_year", "no_full", "part_in_split_year"])
def test_m1_an_answer_of_a_year_whose_lines_show_two_rates_that_paid_the_whole_share_is_read_by_the_guard(tmp_path, kind,
                                                                                                        monkeypatch, case):
    """The seventh review (N6, its cause): an answer of the plan as a later payer dated in a year whose own lines show a code
    at two rates, with no allowed amount, was not read, so it never stopped the rule. Where the rule's figure was above $0
    it sized the claim below the share. One plan, Teststate Medicaid, moved its 99212 from $39.00 to $41.00 in 2025 (10
    claims at each). The claim is of 2026: Medicare paid $30.00 and $35.00 and left $16.25, and the plan's 2026 rates leave
    $6.00. (full_in_split_year) Its one 2025 answer as the second payer paid Medicare's whole $16.50 share: an answer that
    paid the whole share says the plan pays so whatever its rate was, so it is read and the claim keeps the $16.25 share,
    as on f6f2d07. (full_in_clean_year) The control: the same answer of 2026, the same. (no_full) The 2026 answers alone:
    the rule stands, and its $6.00, below the share, is in release 1 the hint's and the drawer's check, the item staying
    at the $16.25 share (the lead's decision of 14 Dec 2026). (part_in_split_year) Its 2025 answer paid $5.00, short of
    the share: with no rate and no allowed amount it cannot be read against the plan's rate, so the rule stands as in
    no_full, and the hint says that one answer was not read, never that none paid more (the seventh review: every clause
    of the proof must be true against the remittances)."""
    s, lg = m1_world(tmp_path, kind, monkeypatch, n=88, later=None, **M1_PART)
    m1_later(s, tmp_path, MCD, full=False)
    low_own(s, tmp_path, plan=MCD, n=10, start=1500, year="2025", rates=("39.00", "29.00"))
    low_own(s, tmp_path, plan=MCD, n=10, start=1520, year="2025", rates=("41.00", "29.00"))
    if case != "no_full":
        _later_in(s, tmp_path, MCD, year="2026" if case == "full_in_clean_year" else "2025", start=1600, rows=M1_LATER[:1],
                  paid="5.00" if case == "part_in_split_year" else None)
    det, listed, unseen = _run(s, lg, today=TODAY)
    cid = F.claim_id(88)
    if case in ("full_in_split_year", "full_in_clean_year"):
        _unproven_at(s, det, listed, cid, 1625)
        s.close()
        return
    # release 1 (the lead's decision of 14 Dec 2026): the rule sizes nothing below the share; listed as on f6f2d07
    ev = _kept_for_a_check(s, det, listed, cid, size=1625, share=1625, plan=MCD_EMA, owed=600)
    hint, unread = listed[cid]["hint"], ev["medicaid_check_first"]["later_answers"]["unread"]
    if case == "no_full":
        assert unread == 0 and "4 of its own answers as a later payer on file paid so, and none paid more" in hint, hint
    else:
        assert unread == 1 and "none paid more" not in hint, hint
        assert ("4 of its own answers as a later payer on file paid so; 1 more was not read against its rate (no rate of its "
                "own for the year and no allowed amount)") in hint, hint
    s.close()


UNTIED = ("ANTHEM MEDICAID UNRELATED", "XXM01")     # a payer id and name nothing ties to the claim's plan (invented)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", ["few_own", "disjoint_codes", "control_mid_year_change"])
def test_m1_two_plans_under_one_id_the_remittances_cannot_tell_apart_never_take_an_owed_claim_off_the_list(tmp_path, kind,
                                                                                                          monkeypatch, case):
    """The sixth review (N4's residual): two plans under one payer name and id, no remittance of either names a state, and
    the amounts cannot show two plans. The claim went to Anthem Kentucky Medicaid under the shared id after Medicare paid
    the 17000 $30.00 and the 99212 $35.00 and left $16.25; Kentucky's rates ($29.00 and $41.00) leave $6.00 owed. Its four
    answers as a later payer each paid $0.00. (few_own) Kentucky's 4 claims under the id pay $41.00 and $29.00, too few to
    show a second rate, and Indiana's 60 pay $20.00 and $15.00. (disjoint_codes) Kentucky's 25 claims bill only the 17000
    and Indiana's 60 only the 99212, so no code shows two amounts. Indiana's rates priced the claim and the branch retired
    it at $0. In release 1 the rule takes no claim off the list: each stays listed at the $16.25 share for a person to
    check the plan's answer (_kept_for_a_check). (control_mid_year_change) One plan under the id moves its 99212 from $41.00
    to $38.00 within the year (25 and 10 claims): the year shows two rates, no rate is read (the fifth review, N4) and the
    claim keeps the $16.25 share with no check of the rule, counted as a claim the two-rate check keeps at the share (the
    sixth review's N7: so its reach can be measured on real data)."""
    paid = dict(first_paid=(30.00, 35.00), contractual=(72.50, 76.25), left="16.25", later=None, second_ema=AKY_EMA, cc="PPO",
                sent_to=ANM_KY)
    if case == "control_mid_year_change":
        s, lg = m1_world(tmp_path, kind, monkeypatch, n=98, second=ANM, **paid)
        m1_later(s, tmp_path, ANM, full=False, rows=M1_ALL_ZERO, cc="PPO")
        low_own(s, tmp_path, plan=ANM, n=10, rates=("38.00", "29.00"))
    else:
        # (the claim's plan's 25 claims of m1_own go under an id nothing ties to the claim)
        s, lg = m1_world(tmp_path, kind, monkeypatch, n=98, second=UNTIED, **paid)
        m1_later(s, tmp_path, ANM, full=False, rows=M1_ALL_ZERO, cc="PPO")
        if case == "few_own":
            low_own(s, tmp_path, plan=ANM, n=4, start=1200, rates=("41.00", "29.00"))
            low_own(s, tmp_path, plan=ANM, n=60)
        else:
            ky = [claim(1300 + i, svc("17000", "110.00", "29.00", "29.00", "CAS*CO*45*81.00~", dos="20260510"), cfi="MC",
                        dos="20260510", plan="PPO") for i in range(25)]
            _remits(s, tmp_path, ky, "20260526", payer=ANM[0], payer_id=ANM[1])
            ind = [claim(1400 + i, svc("99212", "120.00", "20.00", "20.00", "CAS*CO*45*100.00~", dos="20260510"), cfi="MC",
                         dos="20260510", plan="PPO") for i in range(60)]
            _remits(s, tmp_path, ind, "20260526", payer=ANM[0], payer_id=ANM[1])
    det, listed, unseen = _run(s, lg, today=TODAY)
    cid = F.claim_id(98)
    if case == "control_mid_year_change":
        item = listed.get(cid)
        assert item is not None and item["shortfall_cents"] == 1625, (item and item["shortfall_cents"], dict(det.ema_counts))
        ev = json.loads(item["evidence"])
        assert "medicaid_check_first" not in ev and "medicaid_rate_less_paid" not in ev, ev
        assert not det.ema_counts.get("open_claim_medicaid_nothing_owed"), dict(det.ema_counts)
        assert _drawer_expected(s, cid) == 1625
        # (N7: counted as a claim the two-rate check keeps at the share, so its reach can be measured on real data)
        assert det.ema_counts.get("open_claim_medicaid_two_rates") == 1, dict(det.ema_counts)
        assert det.ema_counts.get("open_claim_medicaid_two_rates_cents") == 1625, dict(det.ema_counts)
        s.close()
        return
    # release 1 (the lead's decision of 14 Dec 2026): the rule never retires a claim at $0; listed at the share for a check
    _kept_for_a_check(s, det, listed, cid, size=1625, share=1625, plan=AKY_EMA)
    assert not det.ema_counts.get("open_claim_medicaid_two_rates"), dict(det.ema_counts)
    s.close()


# ============================================ R1: a payer answered in EMA, its answer not on file, its 835s never arriving
#   R1  A claim the payer answered (EMA shows its remittance Ready for Posting) whose answer RemitWatch never sees: the
#       payer's claims never get an ERA. It rightly waits for EMA's posting, but its amount read as money owed and nothing
#       named the gap. The amount is now said to be not confirmed, the step names the feed gap and its fix, and EMA's
#       posting of the payer's payment takes the item off the lists by itself.
TM = ("TESTMIL HEALTH", "TMH01")            # a payer whose claims get no ERA (invented)
TM_EMA = "Testmil Health"


def r1_world(tmp_path, kind, monkeypatch, *, eras: bool):
    """Twelve claims went to Testmil Health on Jan 20 (none answered by an 835 unless `eras`: then it answered each). Claim
    85 (99213 and G2211 of Mar 5) went to it on Mar 9; no 835 answers it. EMA's claim 85 shows the charges, then the status
    Ready for Posting from Apr 28. EMA's postings of three other visits show what Testmil Health allows (99213 $96.45,
    G2211 $16.20). The remittances on file reach May 1. Returns (store, ledger)."""
    from tests.test_837_sends import clm837
    from tests.test_ema_wiring import remit
    v = {"patient": 1, "svc": D(2026, 3, 5), "primary": TM_EMA}
    rows = [charge(F.link_no(85), cpt="99213", amount=118.40, posted=D(2026, 3, 6), status="Payment Pending", **v),
            charge(F.link_no(85), cpt="G2211", amount=17.25, posted=D(2026, 3, 6), status="Payment Pending", **v),
            charge(F.link_no(85), cpt="99213", amount=0, posted=D(2026, 4, 28), status="Ready for Posting", **v)]
    for i, n in enumerate((86, 87, 88)):
        w = {"patient": 2 + i % 2, "svc": D(2026, 2, 2 + i), "primary": TM_EMA}
        rows += [charge(F.link_no(n), cpt="99213", amount=118.40, posted=D(2026, 2, 3 + i), **w),
                 pay(F.link_no(n), f"TM-{n}", 77.16, cpt="99213", posted=D(2026, 2, 20), payer=TM_EMA, allowed=96.45, **w),
                 charge(F.link_no(n), cpt="G2211", amount=17.25, posted=D(2026, 2, 3 + i), **w),
                 pay(F.link_no(n), f"TM-{n}", 12.96, cpt="G2211", posted=D(2026, 2, 20), payer=TM_EMA, allowed=16.20, **w)]
    ar = [F.ar_row(claim=F.claim_id(85), link=F.link_no(85), status="Payment Pending", current=135.65, svc=D(2026, 3, 5), patient=1,
                   cpt="99213", primary=TM_EMA, aging=D(2026, 3, 9))]
    s, lg = _world(tmp_path, kind, monkeypatch, rows, ar)
    remit(s, trace="555000777", paid_on="2026-05-01",
          claims=[{"pcn": F.claim_id(97), "lines": [("2026-04-02", "99213", 150, 90, [("CO", "45", 60)])]}])
    early = [f"CB0000X{i:02d}C017" for i in range(12)]
    send(s, tmp_path, [clm837(c, [("99213", "100.00", "20260115")], payer=TM, member=f"X{i:08d}") for i, c in enumerate(early)],
         "20260120")
    if eras:
        remit(s, trace="555000888", paid_on="2026-02-10", payer="TESTMIL HEALTH",
              claims=[{"pcn": c, "lines": [("2026-01-15", "99213", 100, 70, [("CO", "45", 30)])]} for c in early])
        remit(s, trace="555000889", paid_on="2026-05-01", payer="TESTMIL HEALTH",      # its remittances reach past the due day
              claims=[{"pcn": "CB0000X99C017", "lines": [("2026-04-15", "99213", 100, 70, [("CO", "45", 30)])]}])
    send(s, tmp_path, [clm837(F.claim_id(85), [("99213", "118.40", "20260305"), ("G2211", "17.25", "20260305")], payer=TM,
                              member="MEMBER000085", who=F.x12_name(1))], "20260309")
    return s, lg


@pytest.mark.parametrize("kind", KINDS)
def test_r1_a_claim_the_payer_answered_in_ema_whose_835s_never_come_says_its_amount_is_not_confirmed(tmp_path, kind, monkeypatch):
    """The judges' case: the claim waits for EMA's posting (that was right), but its amount read as owed and the feed gap was
    not named. Its basis now says the amount is not confirmed and that the payer's 835s do not reach RemitWatch; the drawer
    says the same, with the gap's fix (ERA enrollment) and nothing to work unless the posting shows a denial or a short
    payment. When EMA posts the payment, the next run takes it off the lists, retired on that answer."""
    from remitwatch.detect import Detector
    s, lg = r1_world(tmp_path, kind, monkeypatch, eras=False)
    det = Detector(s, run_id="r1", today="2026-05-03")
    det.run()
    assert det.ema_errors == [], det.ema_errors
    s.conn.row_factory = None
    cols = [r[1] for r in s.conn.execute("PRAGMA table_info(findings)")]
    got = [dict(zip(cols, r)) for r in s.conn.execute("SELECT * FROM findings WHERE patient_control_number=? AND COALESCE(stale,0)=0",
                                                       (F.claim_id(85),))]
    assert [(r["signal"], r["work_state"], r["state_rule"]) for r in got] == [("NO_ANSWER", "waiting", "ready_for_posting")], got
    r = got[0]
    assert json.loads(r["evidence"]).get("payer_no_era") == TM[1], r["evidence"]
    assert (r["shortfall_cents"] or 0) > 0, r["shortfall_cents"]
    b = r["state_basis"]
    assert "not confirmed" in b and "835s do not reach RemitWatch" in b, b
    from remitwatch import story
    nxt = story.explain(s.conn, r["finding_id"], today="2026-05-03")["next_step"]
    assert nxt["route"] == "wait" and nxt["action"].startswith("Wait for EMA's posting"), nxt["action"]
    assert "not confirmed" in nxt["action"] and nxt["expected_basis"].startswith("not confirmed"), (nxt["action"], nxt["expected_basis"])
    assert nxt["expected_cents"] == r["shortfall_cents"], (nxt["expected_cents"], r["shortfall_cents"])
    assert any("enroll its ERAs" in x and TM[1] in x for x in nxt["steps"]), nxt["steps"]
    # EMA posts Testmil Health's payment: the item leaves the lists by itself, on that answer
    from tests.test_ema_wiring import load
    v = {"patient": 1, "svc": D(2026, 3, 5), "primary": TM_EMA}
    load(s, lg, tmp_path, [pay(F.link_no(85), "TM-85", 94.72, cpt="99213", posted=D(2026, 5, 6), payer=TM_EMA, allowed=118.40, **v),
                           pay(F.link_no(85), "TM-85", 13.80, cpt="G2211", posted=D(2026, 5, 6), payer=TM_EMA, allowed=17.25, **v),
                           charge(F.link_no(98), cpt="99212", patient=3, svc=D(2026, 5, 4), posted=D(2026, 5, 8))])
    det = Detector(s, run_id="r2", today="2026-05-09")
    det.run()
    assert det.ema_errors == [], det.ema_errors
    live = [x for x in s.conn.execute("SELECT signal FROM findings WHERE patient_control_number=? AND COALESCE(stale,0)=0",
                                      (F.claim_id(85),))]
    assert live == [], live
    assert det.retired.get(r["finding_id"]) == "answered_in_ema", det.retired.get(r["finding_id"])
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_r1_control_a_payer_whose_835s_arrive_names_no_gap(tmp_path, kind, monkeypatch):
    """Control: the same claim of a payer whose claims do get ERAs (it answered the twelve on an 835): it waits for EMA's
    posting with its amount not confirmed, and names no feed gap."""
    from remitwatch.detect import Detector
    s, lg = r1_world(tmp_path, kind, monkeypatch, eras=True)
    det = Detector(s, run_id="r1", today="2026-05-03")
    det.run()
    assert det.ema_errors == [], det.ema_errors
    s.conn.row_factory = None
    row = s.conn.execute("SELECT state_rule, state_basis, evidence FROM findings WHERE patient_control_number=? AND COALESCE(stale,0)=0",
                         (F.claim_id(85),)).fetchone()
    assert row is not None and row[0] == "ready_for_posting", row
    assert "not confirmed" in row[1] and "do not reach" not in row[1] and "payer_no_era" not in json.loads(row[2]), row
    lg.close()
    s.close()
