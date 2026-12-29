"""No amount is too small to list (the owner's decision of 22 Dec 2026: "chasing even $1 is worth it").

Before, two rules left small amounts off every list: a denial only EMA shows was listed from $5, and a check EMA posted short
was listed from $25 (less was counted on the Data tab and nobody's work). Both start at $1 now: under a dollar is rounding.
The checks' half is held in tests/test_detect_unposted_more.py; this file holds the denials' half, on both store kinds, and
the size of a small denial: never more than what the payer refused or the line still holds open.

Everything is invented: payers, claim numbers, dates and amounts."""
from __future__ import annotations

import contextlib
import datetime as dt
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import ema_checks as ec  # noqa: E402
from tests import ema_fixtures as F, test_ema_wiring as TW  # noqa: E402
from tests.test_left_on_table import KINDS, _ema_world, _load, ema_env  # noqa: E402,F401

P = F.PAYERS
LINK = F.link_no(3)
SVC, AFTER = dt.date(2026, 3, 2), 100


def _rows(*, reason: str = "CO-16", amount: float, charge: float, cpt: str = "J3301", status: str = "Payment Pending",
          paid=(), extra=()) -> list[dict]:
    """EMA claim 3's line of `cpt`, charged `charge`: the first payer's $0 answer 30 days after the visit with its reason for
    `amount`; paid: (dollars, days after the visit) of the same payer."""
    kw = dict(patient=2, svc=SVC, primary=P["commercial"], status=status)
    on = SVC + dt.timedelta(days=30)
    rows = [TW.charge(LINK, cpt=cpt, amount=charge, payer=P["commercial"], **kw),
            TW.adj(LINK, reason, amount, cpt=cpt, posted=on, payer=P["commercial"], **kw)]
    rows += [TW.pay(LINK, f"PAPER-{i}", dollars, cpt=cpt, posted=SVC + dt.timedelta(days=d), payer=P["commercial"], **kw)
             for i, (dollars, d) in enumerate(paid)]
    return rows + list(extra)


def _items(s, rate=None) -> list[dict]:
    return [i for i in ec.ema_denials(s.conn, today=(SVC + dt.timedelta(days=AFTER)).isoformat(), rate=rate)
            if i["key_parts"][0] == LINK]


def _world(tmp_path, kind, rows, rate=None, ar_rows=None):
    s, lg = _ema_world(tmp_path, kind)
    try:
        _load(s, lg, tmp_path, SVC, rows, ar_rows)
        return _items(s, rate)
    finally:
        lg.close()
        s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("cents,listed", [(499, True), (250, True), (101, True), (100, False), (60, False)])
def test_a_small_drug_the_payer_refused_whole_is_listed_from_a_dollar(tmp_path, kind, ema_env, cents, listed):
    """One unit of a drug, refused whole (CO-16), no remittance on file. Under $5 it was on no list. A line charged $1 or less
    is a token charge (a report of a service, never money), so it stays off."""
    got = _world(tmp_path, kind, _rows(amount=cents / 100, charge=cents / 100), rate=lambda g, c, y: 5_000)
    assert [(i["signal"], i["carc"], i["expected_cents"]) for i in got] == ([("EMA_DENIED", "16", cents)] if listed else []), got


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("refused,balance,rate,want", [
    (2.40, 0, 7_000, 240),          # $2.40 refused and the rest written down: $2.40, never the visit's $70
    (2.40, 147.60, 7_000, 7_000),   # $2.40 refused and $147.60 still open with the payer: the visit's $70, as before
    (2.40, 30, 7_000, 3_240),       # ... and $30 still open: no more than the two
    (150, 0, 7_000, 7_000),         # refused whole: the visit's $70
    (0.90, 0, 7_000, None),         # 90 cents is rounding
], ids=["the_rest_written_down", "the_rest_still_open", "part_still_open", "refused_whole", "rounding"])
def test_a_denial_is_worth_what_was_refused_or_is_still_open_never_more(tmp_path, kind, ema_env, refused, balance, rate, want):
    """A $150 visit with one reason of the payer's on it. What the item asks for is the payer's usual rate, but never more than
    what the reason took and what EMA still holds open."""
    rest = round(150 - refused - balance, 2)
    kw = dict(patient=2, svc=SVC, primary=P["commercial"], status="Payment Pending")
    extra = [TW.adj(LINK, "CO-45", rest, cpt="99213", posted=SVC + dt.timedelta(days=30), contractual=True, payer=P["commercial"],
                    **kw)] if rest > 0 else []
    got = _world(tmp_path, kind, _rows(amount=refused, charge=150, cpt="99213", extra=extra), rate=lambda g, c, y: rate)
    assert [i["shortfall_cents"] for i in got] == ([want] if want else []), got


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("charge,allowed,paid,written_down,refused,rate,want", [
    (650, 0, 264, 0, ("CO-16", 386), 66_000, (65_000, 38_600)),             # $264 of a $650 line: the $386 refused is the item
    (650, 0, 100, 0, ("CO-16", 50), 65_000, (65_000, 5_000)),               # $50 refused; the open $500 is the patient's
    (2000, 800.00, 780.00, 1200, ("OA-274", 20), None, None),      # paid $780.00 of the $800.00 it allowed: no denial
    (2000, 1400.00, 682.50, 600, ("OA-274", 17.50), None, None),      # ... and the open $700.00 is the patient's half
], ids=["most_of_it_refused", "most_of_it_left_open", "paid_less_a_small_cut", "half_is_the_patients"])
def test_a_line_paid_in_part_is_judged_by_all_it_could_bring(tmp_path, kind, ema_env, charge, allowed, paid, written_down, refused,
                                                             rate, want):
    """The payer paid part of a line and refused part of it. What came in is measured by the line's whole worth, and the item asks
    for the part refused: measured by that part alone, $264 paid of $650 passed for payment in full. The allowed
    amount is the one the payer posted: EMA repeats it on every row (the charge, the payment, each adjustment), and their sum
    made a flap paid $780.00 of $800.00 a denial of its whole $2,000.00 charge. A balance that amount leaves to the patient was
    never refused."""
    code = "17311" if charge == 650 else "14061"
    on = SVC + dt.timedelta(days=30)
    kw = dict(cpt=code, patient=2, svc=SVC, primary=P["commercial"], status="Payment Pending", payer=P["commercial"], allowed=allowed)
    rows = [TW.charge(LINK, amount=charge, **kw), TW.pay(LINK, "PAPER-1", paid, posted=on, **kw), TW.adj(LINK, *refused, posted=on, **kw)]
    if written_down:
        rows.append(TW.adj(LINK, "CO-45", written_down, posted=on, contractual=True, **kw))
    got = _world(tmp_path, kind, rows, rate=lambda g, c, y: rate)
    assert [(i["expected_cents"], i["shortfall_cents"]) for i in got] == ([want] if want else []), [i["evidence"] for i in got]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("refused,worth,ask,sev", [(2.40, 15_000, 240, "medium"), (99.00, 15_000, 9_900, "medium"),
                                                   (100.00, 15_000, 10_000, "high"), (150.00, None, 15_000, "high")])
def test_a_small_denial_near_its_deadline_is_ranked_by_what_it_asks_for(tmp_path, kind, ema_env, refused, worth, ask, sev):
    """A $150 visit, part of it refused, ten days before the window closes: 'high' from $100 asked for, never by what the whole
    visit is worth. The item keeps the visit's worth beside the ask only where the two differ."""
    kw = dict(patient=2, svc=SVC, primary=P["commercial"], status="Payment Pending")
    extra = [TW.adj(LINK, "CO-45", 150 - refused, cpt="99213", posted=SVC + dt.timedelta(days=30), contractual=True,
                    payer=P["commercial"], **kw)] if refused < 150 else []
    s, lg = _ema_world(tmp_path, kind)
    try:
        _load(s, lg, tmp_path, SVC, _rows(amount=refused, charge=150, cpt="99213", extra=extra))
        run = lambda day: [i for i in ec.ema_denials(s.conn, today=day, rate=lambda g, c, y: 70_000) if i["key_parts"][0] == LINK]  # noqa: E731
        closes = dt.date.fromisoformat(run("2026-04-20")[0]["appeal_deadline"])
        (got,) = run((closes - dt.timedelta(days=10)).isoformat())
        assert (got["shortfall_cents"], got["severity"], got["evidence"].get("line_worth")) == (ask, sev, [worth] if worth else None), got
        (early,) = run("2026-04-20")
        assert early["severity"] == "medium"
    finally:
        lg.close()
        s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("rate", [12_000, 20_000, 10_000], ids=["usual", "usual_is_more", "usual_is_the_patients"])
@pytest.mark.parametrize("again,want", [(0, [2_000]), (4, [2_000]), (15, [])])
def test_a_small_part_refused_is_settled_by_its_own_size_on_another_claim(tmp_path, kind, ema_env, again, want, rate):
    """Aetna allowed a $150 visit $120: $100 of it the patient's deductible and $20 refused (CO-16). The refused part was sent on a
    claim of its own and paid $15 there. That is most of the $20: nothing is left to work, though it is little beside the
    visit's $120. $4 of it, or nothing, leaves the denial listed."""
    on, other = SVC + dt.timedelta(days=30), F.link_no(4)
    kw = dict(cpt="99213", patient=2, svc=SVC, primary=P["commercial"], status="Resolved/Paid", payer=P["commercial"], allowed=120)
    rows = [TW.charge(LINK, amount=150, **kw), TW.pay(LINK, "PAPER-1", 0, posted=on, **kw),
            TW.adj(LINK, "CO-45", 30, posted=on, contractual=True, **kw), TW.adj(LINK, "CO-16", 20, posted=on, **kw)]
    if again:
        rows += [TW.charge(other, amount=20, **kw), TW.pay(other, "PAPER-2", again, posted=SVC + dt.timedelta(days=60), **kw)]
    got = _world(tmp_path, kind, rows, rate=lambda g, c, y: rate)
    assert [i["shortfall_cents"] for i in got] == want, [(i["shortfall_cents"], i["evidence"]) for i in got]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("decision,listed", [(None, 1), ("accept", 0)])
def test_the_owners_table_counts_a_small_denial_at_what_it_asks_for(tmp_path, kind, ema_env, decision, listed):
    """A code its payer paid on 1 of 40 answered lines: the owner's table counts the line's $2.40 refused, never the visit's $70, and
    so do the lines left out where the owner accepted the pattern."""
    kw = dict(patient=2, svc=SVC, primary=P["commercial"], status="Payment Pending")
    extra = [TW.adj(LINK, "CO-45", 147.60, cpt="99213", posted=SVC + dt.timedelta(days=30), contractual=True, payer=P["commercial"], **kw)]
    s, lg = _ema_world(tmp_path, kind)
    try:
        _load(s, lg, tmp_path, SVC, _rows(amount=2.40, charge=150, cpt="99213", extra=extra))
        run = lambda: [i for i in ec.ema_denials(s.conn, today="2026-06-10", rate=lambda g, c, y: 7_000,  # noqa: E731
                                                 paid_share=lambda g, c: (1, 40)) if i["key_parts"][0] == LINK]
        run()
        key = next(iter(ec._meta(s.conn, ec.C5_LEFT_OUT_KEY, {})["payer_policy"]["patterns"]))
        if decision:
            ec._set_meta(s.conn, ec.POLICY_KEY, {key: {"decision": decision, "by": "Owner", "at": "2026-06-01T09:00:00+00:00"}})
            s.conn.commit()
        assert len(run()) == listed
        left = ec._meta(s.conn, ec.C5_LEFT_OUT_KEY, {})["payer_policy"]
        assert left["patterns"][key]["cents"] == 240 and left["patterns"][key]["n"] == 1, left
        assert (left["n"], left["cents"]) == ((0, 0) if listed else (1, 240)), left
    finally:
        lg.close()
        s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("paid,refused,want", [
    (48.00, 1.20, []),                       # 2.5 percent of the payment: the fee some payments come short by
    (97.10, 2.90, []),                       # under 3 percent
    (97.00, 3.00, [300]),                    # 3 percent, where a short payment starts
    (4.00, 1.71, [171]),                     # a real part of a small payment
])
def test_a_sliver_of_a_payment_is_a_fee_never_a_denial(tmp_path, kind, ema_env, paid, refused, want):
    """No minimum amount hides a denial any more, so a cut EMA posts under a denial's reason beside the payment has to be read for
    what it is: under the 3 percent a short payment starts at, the payer paid the line. It is counted with its dollars and its
    reason, never listed as a denial. (The line's usual amount is far above both: a deductible took the rest.)"""
    on = SVC + dt.timedelta(days=30)
    kw = dict(cpt="99214", patient=2, svc=SVC, primary=P["commercial"], status="Payment Pending", payer=P["commercial"])
    rows = [TW.charge(LINK, amount=500, **kw), TW.pay(LINK, "PAPER-1", paid, posted=on, **kw), TW.adj(LINK, "OA-274", refused, posted=on, **kw),
            TW.adj(LINK, "CO-45", 500 - paid - refused, posted=on, contractual=True, **kw)]
    s, lg = _ema_world(tmp_path, kind)
    try:
        _load(s, lg, tmp_path, SVC, rows)
        got = _items(s, rate=lambda g, c, y: 30_000)
        assert [i["shortfall_cents"] for i in got] == want, [i["evidence"] for i in got]
        left = ec._meta(s.conn, ec.C5_LEFT_OUT_KEY, {}).get("pricing_remainder") or {}
        assert (left.get("n"), left.get("cents"), left.get("by_reason")) == (
            (None, None, None) if want else (1, round(refused * 100), {"OA-274": 1})), left
    finally:
        lg.close()
        s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_the_part_refused_stays_on_the_list_beside_the_part_paid(tmp_path, kind, ema_env):
    """A whole run: $264 of a $650 line paid and $386 refused on one check (CO-16), no remittance on file. The rule for what
    came in since a denial (C6) measures the $264 by the line's $650, so the item stays Work now at $386, in the list and in
    the drawer. (Were the line worth only its refused $386, the $264 would be more than half of it and close it as paid.)"""
    from remitwatch import story
    on = SVC + dt.timedelta(days=30)
    kw = dict(cpt="17311", patient=2, svc=SVC, primary=P["commercial"], status="Payment Pending", payer=P["commercial"], allowed=650)
    today = (SVC + dt.timedelta(days=62)).isoformat()
    s, lg = _ema_world(tmp_path, kind)
    try:
        _load(s, lg, tmp_path, SVC, [TW.charge(LINK, amount=650, **kw), TW.pay(LINK, "PAPER-1", 264, posted=on, **kw),
                                     TW.adj(LINK, "CO-16", 386, posted=on, **kw)])
        TW.run(s, today=today)
        got = TW.items(s, "signal = 'EMA_DENIED' AND ema_link = ?", LINK)
        assert [(r["expected_cents"], r["shortfall_cents"], r["status"], r["work_state"]) for r in got] == [
            (65_000, 38_600, "open", "work_now")], got
        said = story.next_step(s.conn, got[0]["finding_id"], today=today)
        assert said["expected_cents"] == 38_600 and "what the denial took in EMA" in said["expected_basis"], said
    finally:
        lg.close()
        s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_an_open_part_beside_the_refusal_is_said_to_be_the_patients(tmp_path, kind, ema_env):
    """$264 of a $650 line paid, $286 refused and $100 still open: the item asks for the $286 the denial took, and the page says what the
    open $100 is. That amount is what EMA shows, so it is no estimate, though the usual price less the rest comes to the same."""
    from remitwatch import story
    on = SVC + dt.timedelta(days=30)
    kw = dict(cpt="17311", patient=2, svc=SVC, primary=P["commercial"], status="Payment Pending", payer=P["commercial"], allowed=650)
    today = (SVC + dt.timedelta(days=62)).isoformat()
    s, lg = _ema_world(tmp_path, kind)
    try:
        _load(s, lg, tmp_path, SVC, [TW.charge(LINK, amount=650, **kw), TW.pay(LINK, "PAPER-1", 264, posted=on, **kw),
                                     TW.adj(LINK, "CO-16", 286, posted=on, **kw)])
        TW.run(s, today=today)
        (r,) = TW.items(s, "signal = 'EMA_DENIED' AND ema_link = ?", LINK)
        assert (r["shortfall_cents"], json.loads(r["evidence"])["line_patient_part"]) == (28_600, [10_000]), r["evidence"]
        said = story.next_step(s.conn, r["finding_id"], today=today)
        assert (said["expected_cents"], said["expected_basis"]) == (
            28_600, "what the denial took in EMA (its write-off); what is still open there is the patient's or another payer's"), said
    finally:
        lg.close()
        s.close()


@pytest.mark.parametrize("cents,says", [(6_000, "what the denial took in EMA (its write-off and what is still open)"),
                                        (4_500, "RemitWatch's estimate: the payer's usual rate for 17311 less what EMA shows ")],
                         ids=["what it wrote off and what is open", "less than either"])
def test_only_an_amount_ema_does_not_show_is_called_an_estimate(cents, says):
    from remitwatch import story
    ev = {"line_worth": [10_000], "line_paid_with": [10_000 - cents]}
    f = dict(finding_id="F1", signal="EMA_DENIED", category="denial", procedure_code="17311", charge_cents=20_000, expected_cents=10_000,
             shortfall_cents=cents, payer_group="Test Plan", payer_kind="commercial", service_date="2026-03-02", carc="16", evidence=json.dumps(ev))
    line = dict(link=1, svc="2026-03-02", cpt="17311", charges=20_000, balance=1_000, ins_paid=4_000)
    fx = dict(item=f, r835=dict(rows=[], bill_rows=[]), s837=[], ema=dict(
        lines=[line], pays=[], reasons=[dict(grp="CO", code="16", contr=0, nonc=5_000, cls="info", first="2026-04-01", last="2026-04-01")]))
    got, basis = story._expected(f, fx)
    assert got == cents and basis.startswith(says), (got, basis)


@pytest.mark.parametrize("kind", KINDS)
def test_a_second_payers_refusal_asks_for_the_share_still_open(tmp_path, kind, ema_env):
    """The first payer allowed $100 of a $150 visit and paid $80; the second refused $1.50 of the $20 left (CO-16) and answered
    nothing of the rest. The first payer's allowed amount leaves that $20 to the second payer, not to the patient: all of it is
    asked for, never the $1.50 alone."""
    first, second = P["medicare"], P["commercial"]
    kw = dict(patient=2, svc=SVC, primary=first, secondary=second, status="Payment Pending")
    d30, d45 = SVC + dt.timedelta(days=30), SVC + dt.timedelta(days=45)
    rows = [TW.charge(LINK, amount=150, payer=first, allowed=100, **kw), TW.pay(LINK, "PAPER-1", 80, posted=d30, payer=first, allowed=100, **kw),
            TW.adj(LINK, "CO-45", 50, posted=d30, contractual=True, payer=first, allowed=100, **kw),
            TW.pay(LINK, "PAPER-2", 0, posted=d45, payer=second, allowed=100, **kw),
            TW.adj(LINK, "CO-16", 1.50, posted=d45, payer=second, allowed=100, **kw)]
    got = _world(tmp_path, kind, rows, rate=lambda g, c, y: 7_000)
    assert [(i["expected_cents"], i["shortfall_cents"]) for i in got] == [(2_000, 2_000)], [i["evidence"] for i in got]


@pytest.mark.parametrize("kind", KINDS)
def test_a_flap_listed_before_at_its_whole_charge_leaves_by_a_named_route(tmp_path, kind, ema_env):
    """The flap paid $780.00 of the $800.00 its payer allowed was a denial of its whole $2,000.00 charge until now (EMA's
    allowed amount added up once for every row). The item an earlier release listed for it leaves by a route the self-check
    knows, never as one that vanished without a reason."""
    from remitwatch.detect import _fid
    on = SVC + dt.timedelta(days=30)
    kw = dict(cpt="14061", patient=2, svc=SVC, primary=P["commercial"], status="Payment Pending", payer=P["commercial"], allowed=800)
    s, lg = _ema_world(tmp_path, kind)
    try:
        _load(s, lg, tmp_path, SVC, [TW.charge(LINK, amount=2000, **kw), TW.pay(LINK, "PAPER-1", 780.00, posted=on, **kw),
                                     TW.adj(LINK, "CO-45", 1200, posted=on, contractual=True, **kw),
                                     TW.adj(LINK, "OA-274", 20, posted=on, **kw)])
        TW.run(s, today=(SVC + dt.timedelta(days=62)).isoformat())
        assert TW.items(s, "signal = 'EMA_DENIED' AND COALESCE(stale, 0) = 0") == []
        left = ec._meta(s.conn, ec.C5_LEFT_OUT_KEY, {})["paid_as_allowed"]
        assert left["n"] == 1 and [k[0] for k in left["keys"]] == [LINK], left
        fid = _fid("EMA_DENIED", *left["keys"][0])
        s.conn.execute("""INSERT INTO findings (finding_id, signal, category, severity, actionable, title, ema_link, payer_group,
                              procedure_code, service_date, expected_cents, shortfall_cents, status, stale, work_state, source,
                              first_seen, last_seen)
                          VALUES (?, 'EMA_DENIED', 'denial', 'medium', 'review', 'Denied in EMA', ?, 'Commercial', '14061', ?,
                                  200000, 200000, 'open', 0, 'work_now', 'ema', '2026-04-20', '2026-04-20')""", (fid, LINK, SVC.isoformat()))
        s.conn.commit()
        det = TW.run(s, today=(SVC + dt.timedelta(days=63)).isoformat())
        assert det.retired.get(fid) == "ema_paid_as_allowed" and det.ema_counts["ema_paid_as_allowed"] == 1, det.retired
        assert not [r for r in TW.items(s, "finding_id = ?", fid) if not r["stale"] and r["work_state"] in ("work_now", "waiting")]
        assert (det.selfcheck or {}).get("kept", 0) == 0, det.selfcheck
    finally:
        lg.close()
        s.close()


# ------------------------------------------------- the review of 22 Dec 2026: which day, which payer, and how much
RATES = {"99213": 9_200, "99214": 13_000, "17311": 65_000, "11301": 7_000, "J3301": 4_000}      # the payers' usual rates, in cents


def _line(cpt: str, charge: float, *posted, link: int = LINK, primary: str = "commercial", secondary: str | None = None,
          allowed: float = 0, units: int = 1, status: str = "Payment Pending") -> list[dict]:
    """One EMA line and what was posted on it, in dollars and days after the visit: ('paid', $, day[, payer]), (reason, $, day
    [, payer]) (posted as a write-off where it is CO-45, the write-down, or named 'off CO-97'; a negative amount takes a posting
    back), ('patient', $, day)."""
    kw = dict(cpt=cpt, patient=2, svc=SVC, primary=P[primary], secondary=P[secondary] if secondary else None, status=status, units=units)
    rows = [TW.charge(link, amount=charge, payer=P[primary], **kw)]
    for i, (what, dollars, day, *who) in enumerate(posted):
        on, payer = SVC + dt.timedelta(days=day), (P.get(who[0], who[0]) if who else P[primary])
        if what == "patient":
            rows.append(F.production_row(payer="Patient", link=None, cpt=cpt, patient=2, svc=SVC, posted=on, pat_paid=dollars))
        elif what == "paid":
            rows.append(TW.pay(link, f"PAPER-{i}", dollars, posted=on, payer=payer, allowed=allowed, **kw))
        else:
            rows.append(TW.adj(link, what.removeprefix("off "), dollars, posted=on, contractual=what == "CO-45" or what.startswith("off "),
                               payer=payer, allowed=allowed, **kw))
    return rows


def _day(n: int) -> str:
    return (SVC + dt.timedelta(days=n)).isoformat()


@contextlib.contextmanager
def _run(tmp_path, kind, monkeypatch, *reports, rates=None):
    """Whole runs of one store: reports, (EMA's rows, the day after the visit it runs on) each, Production posted through five days
    before it; or what a person does between two of them, a function of the store. Yields the store, the last run and its day."""
    from remitwatch.detect import Detector
    monkeypatch.setattr(Detector, "_rate", lambda self, g, c, y=None, *a, **k: {**RATES, **(rates or {})}.get(c))
    s, lg = _ema_world(tmp_path, kind)
    try:
        for report in reports:
            if callable(report):
                report(s)
                s.conn.commit()
                continue
            rows, day = report
            later = TW.charge(F.link_no(99), cpt="99212", patient=3, svc=SVC + dt.timedelta(days=day - 25),
                              posted=SVC + dt.timedelta(days=day - 5), status="Payment Pending")
            TW.load(s, lg, tmp_path, [*rows, later])
            ec.classify_checks(s.conn)
            det = TW.run(s, today=_day(day))
        yield s, det, _day(day)
    finally:
        lg.close()
        s.close()


def _denied(s) -> list[dict]:
    return TW.items(s, "signal = 'EMA_DENIED' AND COALESCE(stale, 0) = 0 AND ema_link = ?", LINK)


def _sent(s) -> None:
    """The biller sent the appeal of EMA claim 3's denial."""
    from remitwatch import actions
    for item in _denied(s):
        assert actions.apply_status(s.conn, item["finding_id"], "appealed", "sent the appeal", None, "Biller One", at="2026-05-01T15:00:00+00:00")


def _drawer(s, item: dict, today: str) -> dict:
    from remitwatch import story
    return story.next_step(s.conn, item["finding_id"], today=today)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("day", [100, 155])
def test_a_dollar_refused_first_never_expires_a_larger_refusal(tmp_path, kind, ema_env, monkeypatch, day):
    """Medicare refused a $2.40 drug whole on day 25 and the claim's $650.00 surgery whole on day 60 (CO-16 both). The item took
    the first refusal's day: on day 155 the $650.00, open to an appeal for five more weeks, was counted as lost to the deadline,
    and on day 100 the list said $652.40 and the drawer $2.40. It has the surgery's day, and both say $652.40."""
    rows = _line("J3301", 2.40, ("CO-16", 2.40, 25), primary="medicare") + _line("17311", 650, ("CO-16", 650, 60), primary="medicare")
    with _run(tmp_path, kind, monkeypatch, (rows, day)) as (s, _det, today):
        (got,) = _denied(s)
        assert (got["shortfall_cents"], got["work_state"], got["payment_date"], got["appeal_deadline"]) == (
            65_240, "work_now", _day(60), "2026-08-21"), got
        said = _drawer(s, got, today)
        # (its step asks for a reopening, which Medicare takes for one year from the surgery's own answer; the page's day is the list's, the
        # end of the appeal the reopening does not hold: 25 Dec 2026)
        assert (said["expected_cents"], said["deadline"]) == (65_240, "2026-08-21"), said
        words = " ".join([said["action"], *said["steps"]])
        assert "Medicare takes one until May 1, 2027, but if it refuses, the appeal has to go in by Aug 21, 2026." in words, said


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("lines,day", [
    ([("17311", 650, [("CO-16", 650, 25)]), ("J3301", 2.40, [("CO-16", 2.40, 60)])], 25),            # the larger one first
    ([("11301", 70, [("CO-16", 70, 60)]), ("99213", 70, [("CO-16", 70, 25)])], 25),                  # a tie: the earlier
    ([("11301", 70, [("CO-16", 70, 25)]), ("J3301", 40, [("CO-16", 40, 40)]), ("99213", 92, [("CO-16", 92, 60)])], 60),
    # one line refused twice: $2.40 of it, then the rest under another reason of the same kind
    ([("17311", 650, [("CO-16", 2.40, 25), ("CO-252", 647.60, 60)])], 60),
    ([("17311", 650, [("CO-16", 647.60, 25), ("CO-252", 2.40, 60)])], 25),
    # paid $597.60 with $2.40 cut, then taken back and refused whole under the one reason (EMA keeps its dollars in one row)
    ([("17311", 650, [("paid", 597.60, 25), ("CO-45", 50, 25), ("CO-16", 2.40, 25), ("paid", -597.60, 60), ("CO-45", -50, 60),
                      ("CO-16", 647.60, 60)])], 60),
    # refused $400.00 of $650.00 beside $200.00 paid, and $50.00 more later: most of it was refused the first day
    ([("17311", 650, [("paid", 200, 25), ("CO-16", 400, 25), ("CO-16", 50, 60)])], 25),
], ids=["larger_first", "tie", "three_lines", "one_line_small_first", "one_line_large_first", "paid_then_taken_back", "a_little_more_later"])
def test_an_item_has_the_day_of_the_refusal_that_asks_for_the_most(tmp_path, kind, ema_env, lines, day):
    """Several refusals of one claim for the same kind of reason are one item: its day, and so its window, are those of the
    refusal that asks for the most, the earlier on a tie."""
    rows = [r for cpt, charge, posted in lines for r in _line(cpt, charge, *posted, primary="medicare")]
    (got,) = _world(tmp_path, kind, rows, rate=lambda g, c, y: RATES.get(c))
    assert (got["claim"]["payment_date"], got["evidence"]["first_denial_posted"]) == (_day(day), _day(day)), got["evidence"]


@pytest.mark.parametrize("kind", KINDS)
def test_each_line_of_a_denial_reads_what_came_in_since_from_its_own_day(tmp_path, kind, ema_env, monkeypatch):
    """A $40.00 drug refused on day 25, $10.00 of it paid on day 40, and the claim's $650.00 surgery refused on day 60, which dates
    the item. The $10.00 came after the drug's refusal: money since, never money 'paid before this denial'."""
    rows = _line("J3301", 40, ("CO-16", 40, 25), ("paid", 10, 40)) + _line("17311", 650, ("CO-16", 650, 60))
    with _run(tmp_path, kind, monkeypatch, (rows, 100)) as (s, _det, today):
        (got,) = _denied(s)
        o = ec.line_outcomes(s.conn, [got], code_once=lambda f: True, today=today)[got["finding_id"]]
        assert (o["anchor"], o["paid_after_same"], o["paid_before"], o["outcome"]) == (_day(60), 1_000, 0, o["outcome"]), o
        assert got["hint"].startswith("Partly paid per EMA: $10.00"), got["hint"]


@pytest.mark.parametrize("kind", KINDS)
def test_two_answers_written_off_as_they_were_posted_are_no_persons_write_off(tmp_path, kind, ema_env, monkeypatch):
    """EMA wrote off each of a claim's two refusals the day it posted that answer (day 25 and day 60). Read by the item's one day,
    the other line's write-off looked like something a person did later."""
    rows = _line("17311", 650, ("off CO-97", 650, 25)) + _line("J3301", 40, ("off CO-97", 40, 60))
    with _run(tmp_path, kind, monkeypatch, (rows, 100)) as (s, _det, today):
        (got,) = _denied(s)
        o = ec.line_outcomes(s.conn, [got], code_once=lambda f: True, today=today)[got["finding_id"]]
        assert (o["anchor"], o["written_off_when"], o["outcome"]) == (_day(25), "at_posting", "auto_written_off"), o
        assert (got["shortfall_cents"], got["work_state"], got["written_off_when"]) == (69_000, "work_now", "at_posting"), got


@pytest.mark.parametrize("kind", KINDS)
def test_a_line_the_owner_leaves_out_never_dates_the_lines_that_stay(tmp_path, kind, ema_env):
    """Medicare refused a $300.00 service the owner never pursues on day 25, and a $92.00 visit on day 60. The item is the visit's
    alone, with the visit's day and window; the words name no refusal that is not on it."""
    from remitwatch.detect import Detector
    rows = _line("11301", 300, ("CO-16", 300, 25), primary="medicare") + _line("99213", 92, ("CO-16", 92, 60), primary="medicare")
    s, lg = _ema_world(tmp_path, kind)
    try:
        _load(s, lg, tmp_path, SVC, rows)
        (whole,) = _items(s, rate=lambda g, c, y: 30_000)
        assert (whole["claim"]["payment_date"], whole["shortfall_cents"]) == (_day(25), 39_200), whole
        det = Detector(s, run_id="u1", today=_day(AFTER))
        det.owner_codes = frozenset({"11301"})
        got = det._owner_split_proto(whole)
        assert (got["claim"]["payment_date"], got["evidence"]["first_denial_posted"], got["shortfall_cents"]) == (_day(60), _day(60), 9_200), got
        assert dt.date.fromisoformat(got["appeal_deadline"]) - dt.date.fromisoformat(whole["appeal_deadline"]) == dt.timedelta(days=35)
        # the smaller refusal, posted first, is named beside the date only while its line is on the item
        both = _line("11301", 92, ("CO-16", 92, 25), primary="medicare") + _line("99213", 300, ("CO-16", 300, 60), primary="medicare")
        _load(s, lg, tmp_path, SVC, both)
        (whole,) = _items(s, rate=lambda g, c, y: 30_000)
        assert whole["claim"]["payment_date"] == _day(60) and "11301 ($92.00 of it) was refused first" in whole["deadline_basis"], whole
        got = det._owner_split_proto(whole)
        assert got["appeal_deadline"] == whole["appeal_deadline"] and "refused first" not in got["deadline_basis"], got["deadline_basis"]
    finally:
        lg.close()
        s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_smaller_refusal_with_an_earlier_window_is_named_beside_the_date(tmp_path, kind, ema_env):
    """The item has the day of its largest refusal; a smaller one answered before it runs out first, so the words beside the date
    say which line, how much of it, and until when."""
    rows = _line("J3301", 2.40, ("CO-16", 2.40, 25), primary="medicare") + _line("17311", 650, ("CO-16", 650, 60), primary="medicare")
    (got,) = _world(tmp_path, kind, rows, rate=lambda g, c, y: RATES.get(c))
    assert got["appeal_deadline"] == "2026-08-21"
    assert got["deadline_basis"].endswith(f"J3301 ($2.40 of it) was refused first, on {_day(25)}: its own window ends 2026-07-17"), got["deadline_basis"]
    (tmp_path / "alone").mkdir()
    (alone,) = _world(tmp_path / "alone", kind, rows[2:], rate=lambda g, c, y: RATES.get(c))
    assert alone["appeal_deadline"] == "2026-08-21" and "refused first" not in alone["deadline_basis"], alone["deadline_basis"]


@pytest.mark.parametrize("kind", KINDS)
def test_two_payers_that_refused_lines_of_one_claim_have_an_item_each(tmp_path, kind, ema_env, monkeypatch):
    """Medicare refused a $650.00 surgery whole; the plan behind it refused $2.00 of the $14.00 Medicare left on a shave (CO-16
    both). One item named the second plan, its portal and its deadline 20 months later for Medicare's $650.00. Each payer has its
    own item now: the one that is asked for more keeps the claim's item, so the work recorded on it stays with it."""
    rows = (_line("11301", 70, ("paid", 56, 30), ("CO-16", 2, 45, "commercial"), primary="medicare", secondary="commercial")
            + _line("17311", 650, ("CO-16", 650, 30), primary="medicare", secondary="commercial"))
    from remitwatch.detect import _fid
    with _run(tmp_path, kind, monkeypatch, (rows, 100)) as (s, _det, today):
        got = {i["payer_name"]: i for i in _denied(s)}
        assert sorted(got) == sorted([P["medicare"], P["commercial"]]), got
        first, second = got[P["medicare"]], got[P["commercial"]]
        assert (first["shortfall_cents"], first["procedure_code"], first["work_state"], first["appeal_deadline"]) == (
            65_000, "17311", "work_now", "2026-07-22"), first
        assert first["finding_id"] == _fid("EMA_DENIED", LINK, "information"), first["finding_id"]
        assert (second["shortfall_cents"], second["procedure_code"], second["payment_date"]) == (1_400, "11301", _day(45)), second
        assert second["appeal_deadline"] > first["appeal_deadline"], second
        # the drawer says each payer's own amount
        assert [_drawer(s, i, today)["expected_cents"] for i in (first, second)] == [65_000, 1_400]


@pytest.mark.parametrize("kind", KINDS)
def test_work_on_a_denial_stays_with_its_payer_when_a_second_one_refuses_a_little(tmp_path, kind, ema_env, monkeypatch):
    """An appeal to Medicare for $650.00 was sent, then the second plan refused $2.00 of another line's share: the item sent stays
    Medicare's, with its amount, its status and its deadline, and the second plan's refusal is new work of its own."""
    def lines(*more):
        return (_line("11301", 70, ("paid", 56, 30), *more, primary="medicare", secondary="commercial")
                + _line("17311", 650, ("CO-16", 650, 30), primary="medicare", secondary="commercial"))

    def sent(s):
        before.extend(_denied(s))
        _sent(s)
    before: list[dict] = []
    with _run(tmp_path, kind, monkeypatch, (lines(), 60), sent, (lines(("CO-16", 2, 70, "commercial")), 85)) as (s, _det, _today):
        (item,) = before
        got = {i["payer_name"]: i for i in _denied(s)}
        same = got[P["medicare"]]
        assert (same["finding_id"], same["status"], same["shortfall_cents"], same["appeal_deadline"]) == (
            item["finding_id"], "appealed", 65_000, item["appeal_deadline"]), same
        assert (got[P["commercial"]]["status"], got[P["commercial"]]["shortfall_cents"]) == ("open", 1_400), got


@pytest.mark.parametrize("kind", KINDS)
def test_one_payer_under_two_names_is_one_item(tmp_path, kind, ema_env):
    """EMA posted one payer's two refusals under two of its names: still one item for the claim."""
    rows = (_line("11301", 70, ("CO-16", 70, 30, "Medicare Part B Test"), primary="medicare")
            + _line("17311", 650, ("CO-16", 650, 30), primary="medicare"))
    (got,) = _world(tmp_path, kind, rows, rate=lambda g, c, y: RATES.get(c))
    assert (got["shortfall_cents"], got["key_parts"], len(got["evidence"]["lines"])) == (72_000, (LINK, "information"), 2), got


@pytest.mark.parametrize("kind", KINDS)
def test_the_second_payers_own_item_leaves_by_a_named_route(tmp_path, kind, ema_env, monkeypatch):
    """The second plan's $1.00 on a line Medicare and the patient have since paid in full is a rounding of the price: its own item
    leaves by the route the self-check knows, and Medicare's stays."""
    def lines(*more):
        return (_line("11301", 70, ("paid", 56, 30), ("CO-16", 1, 45, "commercial"), *more, primary="medicare", secondary="commercial",
                      allowed=70) + _line("17311", 650, ("CO-16", 650, 30), primary="medicare", secondary="commercial"))
    before: list[dict] = []
    with _run(tmp_path, kind, monkeypatch, (lines(), 60), lambda s: before.extend(_denied(s)), (lines(("patient", 13, 70)), 85)) as (s, det, _t):
        assert sorted(i["payer_name"] for i in before) == sorted([P["medicare"], P["commercial"]])
        gone = next(i["finding_id"] for i in before if i["payer_name"] == P["commercial"])
        assert [i["payer_name"] for i in _denied(s)] == [P["medicare"]]
        assert det.retired.get(gone) == "ema_pricing_remainder" and det.ema_counts["ema_pricing_remainder"] == 1, det.retired
        assert (det.selfcheck or {}).get("kept", 0) == 0, det.selfcheck


SHARE = [  # (code, charge, what EMA posted, the line's words, the usual rate where it is not RATES', (the line's worth, what is asked for))
    # nothing paid, the $90.00 allowed all on the deductible, $2.00 cut: EMA shows the allowed amount on no payment
    ("99213", 150, [("CO-45", 58, 30), ("CO-104", 2, 30)], dict(allowed=90, status="Resolved/Paid"), None, (9_200, 200)),
    # ... the same with $40.00 of it paid by the patient, before EMA closed the line
    ("99213", 150, [("CO-45", 58, 30), ("CO-104", 2, 30), ("patient", 40, 50)], dict(allowed=90), None, (9_200, 200)),
    # paid $30.00, $60.00 open, $10.00 refused, no allowed amount anywhere
    ("99214", 300, [("paid", 30, 30), ("CO-45", 200, 30), ("CO-16", 10, 30)], {}, None, (13_000, 1_000)),
    # the payer allowed what it paid and the patient's $60.00: the $38.00 it refused is no part of that
    ("99214", 220, [("paid", 32, 30), ("CO-45", 90, 30), ("CO-150", 38, 30)], dict(allowed=92), None, (13_000, 3_800)),
    # ... and allowed the refused $38.00 with them: the same $38.00
    ("99214", 220, [("paid", 32, 30), ("CO-45", 90, 30), ("CO-150", 38, 30)], dict(allowed=130), None, (13_000, 3_800)),
    # a cut of 2 percent beside $100.00 paid and $100.00 of the patient's is a fee, never twice its size
    ("99214", 500, [("paid", 100, 30), ("CO-45", 298, 30), ("OA-274", 2, 30)], dict(allowed=200), 30_000, None),
    # EMA still waits for the payer, which paid nothing: what is open is its own, beside the $6.00 it cut
    ("99213", 150, [("paid", 0, 30), ("CO-45", 60, 30), ("CO-16", 6, 30)], dict(allowed=90), None, (9_200, 9_000)),
    ("99213", 150, [("paid", 0, 30), ("CO-45", 60, 30), ("CO-16", 6, 30)], dict(status="Denied"), None, (9_200, 9_000)),
    # a second plan refused $2.00 of the $14.00 Medicare left: all $14.00 while EMA waits for it, else the $2.00
    ("11301", 70, [("paid", 56, 20), ("CO-16", 2, 45, "commercial")], dict(primary="medicare", secondary="commercial"), None, (1_400, 1_400)),
    ("11301", 70, [("paid", 56, 20), ("CO-16", 2, 45, "commercial")], dict(primary="medicare", secondary="commercial", status="Resolved/Paid"),
     None, (1_400, 200)),
    # a whole refusal keeps its size, whatever the patient paid at the visit
    ("99213", 150, [("CO-16", 150, 30), ("patient", 40, 0)], {}, None, (9_200, 9_200)),
]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("cpt,charge,posted,line,rate,want", SHARE, ids=["all_deductible", "deductible_part_paid", "no_allowed_amount",
                         "allowed_without_the_cut", "allowed_with_the_cut", "fee_beside_the_share", "still_waiting", "still_denied",
                         "second_payer_awaited", "second_payer_answered", "refused_whole"])
def test_the_patients_open_share_is_no_part_of_a_denial(tmp_path, kind, ema_env, monkeypatch, cpt, charge, posted, line, rate, want):
    """An answer's payment, write-down, refused part and patient's share add up to the charge, so what EMA leaves open once the payer
    answered is the patient's. A $2.00 cut beside an open $90.00 deductible asked the payer for $92.00, and a refused $38.00 was
    asked for twice where the payer's allowed amount was what it paid and the patient's share. The open part is the payer's only
    where EMA still waits for it with nothing paid."""
    with _run(tmp_path, kind, monkeypatch, (_line(cpt, charge, *posted, **line), 90), rates={cpt: rate} if rate else None) as (s, _det, today):
        got = _denied(s)
        assert [(i["expected_cents"], i["shortfall_cents"]) for i in got] == ([want] if want else []), got
        if want:
            assert _drawer(s, got[0], today)["expected_cents"] == want[1]
        else:
            left = ec._meta(s.conn, ec.C5_LEFT_OUT_KEY, {})["pricing_remainder"]
            assert (left["n"], left["cents"]) == (1, 200), left


PART = [  # (code, charge, what EMA posted, the line's words, what is asked for, its state)
    # paid $100.00 with $50.00 refused and a $500.00 deductible: the $100.00 is the part the payer paid
    ("17311", 650, [("paid", 100, 30), ("CO-16", 50, 30)], dict(allowed=600), 5_000, "work_now"),
    ("17311", 650, [("paid", 100, 30), ("CO-16", 50, 30)], dict(status="Resolved/Paid"), 5_000, "work_now"),
    # a level cut beside an open copay, which needs the record looked at first (C16)
    ("99214", 220, [("paid", 60, 30), ("CO-45", 90, 30), ("CO-150", 40, 30)], dict(allowed=130), 4_000, "cant_check"),
    # the patient's payment of its own share says nothing of the part refused
    ("17311", 650, [("paid", 100, 30), ("off CO-16", 50, 30), ("patient", 500, 45)], dict(allowed=600, status="Resolved/Paid"), None, None),
    ("17311", 650, [("paid", 100, 30), ("off CO-16", 50, 30), ("patient", 500, 45)], dict(status="Resolved/Paid"), 5_000, "work_now"),
    # money that came after the refusal settles it from what was asked for
    ("17311", 650, [("paid", 100, 30), ("CO-16", 50, 30), ("paid", 50, 60)], dict(allowed=600), None, None),
    ("17311", 650, [("paid", 100, 30), ("CO-16", 50, 30), ("paid", 10, 60)], dict(allowed=600), 5_000, "work_now"),
    # the whole usual price is the patient's, $20.00 was refused beside it and $5.00 of that came later: the $20.00 is not settled
    ("99213", 150, [("paid", 0, 30), ("CO-45", 30, 30), ("CO-16", 20, 30), ("paid", 5, 60)], dict(allowed=100, status="Resolved/Paid"),
     2_000, "work_now"),
    # refused at more than the usual price, then allowed at $100.00: $40.00 paid, and the patient's $60.00 is no part of the payer's
    ("99214", 250, [("CO-16", 150, 30), ("paid", 40, 60)], dict(allowed=100, status="Resolved/Paid"), None, None),
    ("99214", 250, [("CO-16", 150, 30), ("paid", 20, 60)], dict(allowed=100, status="Resolved/Paid"), 13_000, "work_now"),
    # a part under 3 percent of the payment is a fee, counted and not listed
    ("17311", 650, [("paid", 100, 30), ("CO-16", 3, 30)], dict(allowed=600), None, None),
]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("cpt,charge,posted,line,ask,state", PART, ids=["deductible", "no_allowed_amount", "level_cut", "paid_to_the_allowed_amount",
                         "patient_paid_its_share", "paid_since", "a_little_since", "price_all_the_patients", "then_paid_its_part", "then_paid_little", "a_fee"])
def test_the_part_a_payer_refused_stays_listed_beside_the_patients_share(tmp_path, kind, ema_env, monkeypatch, cpt, charge, posted, line, ask, state):
    """The payer paid $100.00 of a $650.00 surgery, refused $50.00 and left $500.00 to the patient, all in one answer. The $100.00
    read as money that came in since the refusal, so the $50.00 was on no list. Only money posted after the refusal is money
    since."""
    with _run(tmp_path, kind, monkeypatch, (_line(cpt, charge, *posted, **line), 90)) as (s, _det, _today):
        got = _denied(s)
        assert [(i["shortfall_cents"], i["work_state"], i["status"]) for i in got] == ([(ask, state, "open")] if ask else []), got


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("came,still", [(50, False), (10, True)])
def test_an_appeal_of_a_refused_part_names_only_the_money_that_came_since(tmp_path, kind, ema_env, monkeypatch, came, still):
    """An appeal for the $50.00 refused beside $100.00 paid was sent. The item says what the payer paid since, never the $100.00 of
    the first answer; once the whole $50.00 is posted the refusal is no denial any more, and the item only asks to read the answer."""
    def lines(*more):
        return _line("17311", 650, ("paid", 100, 30), ("CO-16", 50, 30), *more, allowed=600)
    with _run(tmp_path, kind, monkeypatch, (lines(), 60),
              _sent, (lines(("paid", came, 70)), 85)) as (s, _det, _today):
        (got,) = TW.items(s, "signal = 'EMA_DENIED' AND ema_link = ?", LINK)
        assert (got["shortfall_cents"], not got["stale"], got["state_rule"]) == (5_000, still, "work_answered"), got["state_basis"]
        assert f"(paid ${came}.00)" in got["state_basis"] and "$100.00" not in str(got["hint"]), (got["state_basis"], got["hint"])


BESIDE = [  # (code, charge, what EMA posted, the line's words, what the denial asks for, what the bill to the second payer asks for)
    ("99214", 300, [("paid", 30, 30), ("CO-45", 200, 30), ("CO-104", 10, 30)], {}, 1_000, 6_000),
    ("99213", 150, [("paid", 10, 30), ("CO-45", 60, 30), ("CO-16", 20, 30)], dict(allowed=70), 2_000, 6_000),
    ("99213", 150, [("paid", 30, 30), ("CO-45", 58, 30), ("CO-16", 2, 30)], dict(allowed=92), 200, 6_000),
    # nothing refused: the bill to the second payer alone, as ever
    ("99213", 150, [("paid", 30, 30), ("CO-45", 60, 30)], dict(allowed=90), None, 6_000),
]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("cpt,charge,posted,line,denied,billed", BESIDE, ids=["no_allowed_amount", "allowed_without_the_cut", "a_small_cut", "no_cut"])
def test_the_share_a_second_payer_owes_is_on_one_item(tmp_path, kind, ema_env, monkeypatch, cpt, charge, posted, line, denied, billed):
    """The first payer paid a part, refused a little and left $60.00, and the second payer on file was never asked. The denial asks
    the first payer for the refused part alone, and the bill to the second payer for the $60.00: the same open share was on both,
    or the bill was put away under an appeal for all of it."""
    with _run(tmp_path, kind, monkeypatch, (_line(cpt, charge, *posted, secondary="bcbs", **line), 90)) as (s, _det, today):
        got = {i["signal"]: i for i in TW.items(s, "COALESCE(stale, 0) = 0 AND ema_link = ? AND category <> 'credit'", LINK)}
        assert {k: (i["shortfall_cents"], i["work_state"]) for k, i in got.items()} == {
            **({"EMA_DENIED": (denied, "work_now")} if denied else {}), "SECONDARY_NOT_BILLED": (billed, "work_now")}, got
        for i in got.values():
            assert _drawer(s, i, today)["expected_cents"] == i["shortfall_cents"]


DEDUCTIBLE = [("paid", 0, 30), ("CO-45", 30, 30), ("CO-16", 30, 30)]     # 99213 at $150.00: $90.00 to the deductible, $30.00 refused
WHOLE = [("CO-16", 150, 30)]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("allowed", [90, 0], ids=["allowed_amount_posted", "no_allowed_amount"])
@pytest.mark.parametrize("posted,ask", [
    ([*DEDUCTIBLE, ("paid", 90, 60, "bcbs")], 3_000), ([*DEDUCTIBLE, ("paid", 45, 60, "bcbs")], 3_000),
    ([*DEDUCTIBLE, ("paid", 30, 60)], None), ([*DEDUCTIBLE, ("paid", 120, 60, "bcbs")], None),
    ([*DEDUCTIBLE, ("paid", 90, 60, "bcbs"), ("paid", 30, 70)], None), ([*WHOLE, ("paid", 90, 60, "bcbs")], None),
    ([*DEDUCTIBLE, ("paid", 80, 60, "bcbs"), ("CO-16", -30, 70), ("CO-16", 30, 70)], 3_000),
    ([("paid", 10, 30), *DEDUCTIBLE[1:], ("paid", 80, 60, "bcbs")], 3_000)],
    ids=["the_second_paid_its_share", "half_of_its_share", "the_refusing_payer_paid", "the_second_paid_all_of_it", "each_paid_its_own",
         "refused_whole_and_paid_by_another", "refused_again_since", "paid_in_part_with_the_refusal"])
def test_a_second_payers_payment_of_the_patients_share_never_pays_the_refused_part(tmp_path, kind, ema_env, monkeypatch, posted, ask, allowed):
    """99213 billed $150.00 and worth $120.00: $90.00 went to the deductible and $30.00 was refused (CO-16). The second insurer's
    payment is of the $90.00 before it is of the $30.00: the refused part stayed on no list once that insurer had paid its share.
    A visit one payer refused whole and another paid is paid. (Paid in full to an allowed amount of $90.00 on file, the $30.00 is
    a pricing remainder, counted and not listed, whoever paid the $90.00: C17.)"""
    rows = _line("99213", 150, *posted, secondary="bcbs", allowed=allowed, status="Resolved/Paid")
    in_full = allowed and posted[0] != WHOLE[0] and sum(p[1] for p in posted if p[0] == "paid") == allowed
    with _run(tmp_path, kind, monkeypatch, (rows, 90), rates={"99213": 12_000}) as (s, _det, _today):
        got = _denied(s)
        assert [i["shortfall_cents"] for i in got] == ([ask] if ask and not in_full else []), [(i["title"], i["shortfall_cents"]) for i in got]
        left = ec._meta(s.conn, ec.C5_LEFT_OUT_KEY, {}).get("pricing_remainder") or {}
        assert (left.get("n"), left.get("cents")) == ((1, 3_000) if in_full else (None, None)), left


AGAIN = [("paid", 0, 30), ("CO-16", 500, 30), ("CO-16", -500, 50), ("paid", 70, 50), ("CO-45", 390, 50), ("CO-16", 40, 50)]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("sent", [False, True])
@pytest.mark.parametrize("more,ask", [
    ([], 4_000), ([("paid", 40, 85), ("CO-16", -40, 85)], None), ([("paid", 10, 85), ("CO-16", -10, 85)], 3_000),
    ([("CO-16", -40, 85), ("paid", 5, 85), ("CO-16", 35, 85)], 3_500)], ids=["nothing", "all_of_it", "a_part", "refused_a_third_time"])
def test_a_part_the_newest_answer_still_refuses_is_owed_until_it_is_paid(tmp_path, kind, ema_env, monkeypatch, more, ask, sent):
    """$500.00 billed, worth $200.00, refused whole on day 30 (CO-16). On day 50 the payer took that back, paid $70.00, wrote $390.00
    down and refused $40.00 of it still. The $70.00 came with the payer's newest word on the refused part, so it never paid it: the
    item asks for the $40.00 on every run, whatever a person did with it, and leaves when later money brings it. What a sent appeal
    is told came in is the later money alone."""
    a, b = _line("99214", 500, *AGAIN), _line("99214", 500, *AGAIN, *more)
    steps = [(a, 75), *([_sent] if sent else []), (a, 80)]
    with _run(tmp_path, kind, monkeypatch, *steps, rates={"99214": 20_000}) as (s, _det, _today):
        (got,) = _denied(s)
        out = ec.line_outcomes(s.conn, [got], code_once=lambda f: True)[got["finding_id"]]
        assert (got["shortfall_cents"], got["payment_date"], got["work_state"]) == (4_000, _day(30), "waiting" if sent else "work_now"), got
        assert (out["paid_after_same"], out["paid_with"], out["outcome"] in ec.PAID_OUTCOMES) == (0, 7_000, False), out
    (tmp_path / "later").mkdir()
    with _run(tmp_path / "later", kind, monkeypatch, *steps, (b, 95), rates={"99214": 20_000}) as (s, _det, _today):
        got = _denied(s)
        if ask is None:
            # (a sent appeal stays, for a person to close with what came in)
            assert not got and all(i["state_rule"] == "work_answered" and "$40.00" in i["state_basis"] for i in TW.items(
                s, "signal = 'EMA_DENIED' AND ema_link = ? AND work_state = 'work_now'", LINK)), got
        else:
            assert [i["shortfall_cents"] for i in got] == [ask] and "which payer paid" not in str(got[0]["state_basis"]), got
            assert not sent or "$70.00" not in str(got[0]["state_basis"]), got


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("more,listed", [([], False), ([("CO-151", 10, 70, "bcbs")], False), ([("CO-151", 10, 70)], True)],
                         ids=["nothing_more", "the_second_payer_refused", "the_same_payer_refused"])
def test_a_second_payers_refusal_is_never_the_first_payers_word(tmp_path, kind, ema_env, monkeypatch, more, listed):
    """$500.00 billed, worth $200.00: Medicare paid $30.00 on day 30 and refused $40.00, then paid $60.00 on day 50, and nobody took
    the refusal back in EMA. On day 70 the second payer refused $10.00 of its share. That is no word of Medicare's on the money it
    had paid by then: no item asks for the $40.00 again. Where Medicare itself refuses more after its payment, the item stays."""
    rows = _line("99214", 500, ("paid", 30, 30), ("CO-45", 330, 30), ("CO-16", 40, 30), ("paid", 60, 50), *more, primary="medicare",
                 secondary="bcbs", status="Resolved/Paid")
    with _run(tmp_path, kind, monkeypatch, (rows, 95), rates={"99214": 20_000}) as (s, _det, _today):
        got = _denied(s)
        assert bool(got) == listed, [(i["title"], i["shortfall_cents"], i["payment_date"]) for i in got]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("posted,asks", [
    ([("paid", 90, 30), ("CO-45", 90, 30), ("CO-16", 40, 30)], 4_000),                                  # all in one answer
    ([("paid", 20, 30), ("CO-45", 60, 30), ("CO-16", 40, 30), ("patient", 100, 45)], 4_000),            # the patient paid its share since
    ([("paid", 50, 30, "bcbs"), ("CO-45", 90, 30), ("CO-16", 80, 30)], 8_000),                          # another payer's money beside it
    ([("CO-16", 130, 30), ("CO-45", 90, 30), ("CO-16", -90, 50), ("paid", 90, 50, "bcbs")], 4_000),     # and in place of part of it
    ([("CO-16", 130, 30), ("CO-45", 90, 30), ("CO-16", -130, 50), ("paid", 130, 50, "bcbs")], None)],   # and in place of it all
    ids=["one_answer", "patient_paid_its_share", "another_payer", "another_payer_paid_part_of_it", "another_payer_paid_it_all"])
def test_a_refused_part_is_worked_as_a_denial_whoever_paid_the_rest(tmp_path, kind, ema_env, monkeypatch, posted, asks):
    """99214 billed $220.00: the payer paid a part and refused $40.00, the patient paid its share, and nothing is open. Who paid is
    known, so the item is a denial to work, never 'find which payer paid and close it as Paid if that settles it', nor 'refund the
    patient'.
    Another payer's money was a question here until the hand read of 24 Dec 2026. EMA's line answers it to the cent: the charge
    is what was paid, the write-down and the refused $80.00, so nothing paid went to the refused part, and the refusal is the
    work (states._refused_beside). Money that took the place of a part of it leaves the rest, and money in place of it all
    leaves no item."""
    with _run(tmp_path, kind, monkeypatch, (_line("99214", 220, *posted, status="Resolved/Paid"), 90), rates={"99214": 20_000}) as (s, _det, today):
        items = _denied(s)
        assert [i["shortfall_cents"] for i in items] == ([asks] if asks else []), items
        for got in items:
            said = _drawer(s, got, today)
            assert (got["work_state"], got["state_rule"], "which payer paid" in str(said)) == ("work_now", "open", False), (got, said)
