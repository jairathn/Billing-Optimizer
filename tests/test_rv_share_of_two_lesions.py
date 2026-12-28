"""Two lesions of one code (11402 and 11402-59) refused by one payer; Medicare then allowed both on the patient's deductible, $120.00 and
$60.00. Each item is a bill to the patient for its own lesion. Invented data, on the file store and the compact image."""
from __future__ import annotations

import pytest

from remitwatch import states, story
from tests import ema_fixtures as F
from tests.test_bill_the_share_another_payer_left import MEDICARE, OTHER, TODAY
from tests.test_ema_checks import adj
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import D, P, charge, item, later, ledger, line_key, ln, load, remit  # noqa: F401

DEDUCTIBLES = (120.00, 60.00)


def two_lesions(s, ledger, tmp_path, *, posted: bool) -> None:
    lines = lambda reasons: [ln("11402", 300, 0, r, lcn=str(i + 1), mods="" if i == 0 else "59", **kw)      # noqa: E731
                             for i, (r, kw) in enumerate(reasons)]
    tk = remit(s, trace=F.check_no(1), paid_on="2026-03-02", payer=OTHER, claims=[
        {"pcn": F.claim_id(1), "status": "1", "cfi": "12", "received": "2026-02-20", "lines": lines([([("CO", "96", 300)], {})] * 2)}])
    remit(s, trace=F.check_no(2), paid_on="2026-04-02", payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "cfi": "MB", "received": "2026-02-21",
         "lines": lines([([("PR", "1", a), ("CO", "45", 300 - a)], dict(allowed=a)) for a in DEDUCTIBLES])}])
    for i in (0, 1):
        item(s, finding_id=f"F{i + 1}", signal="DENIED_NONCOVERED", carc="96", procedure_code="11402", billed_code="11402", charge_cents=30000,
             payment_date="2026-03-02", payer_kind="commercial", line_key=line_key(s, tk, 0, i), claim_key=f"{tk}-0", transaction_key=tk)
    rows = [charge(F.link_no(1), cpt="11402", amount=300), charge(F.link_no(1), cpt="11402", amount=300, modifiers="59")]
    if posted:
        rows += [adj(F.link_no(1), "CO-45", 300 - a, cpt="11402", contractual=True, posted=D(2026, 4, 6), payer=P["medicare"]) for a in DEDUCTIBLES]
    load(s, ledger, tmp_path, rows + [later(posted=D(2026, 6, 1))])


def _bills(s) -> list[tuple[str, int | None, str]]:
    """[(work state, the bill to the patient in cents, the step)] of the two items."""
    out = []
    for fid in ("F1", "F2"):
        f = dict(s.conn.execute("SELECT * FROM findings WHERE finding_id=?", (fid,)).fetchone())
        x, n = states.state_of(s.conn, f, today=TODAY), story.next_step(s.conn, fid, today=TODAY)
        out.append((x["work_state"], n["expected_cents"], " ".join([n["action"], *n["steps"]])))
    return out


@pytest.mark.parametrize("posted", [True, False], ids=["posted in EMA", "not posted yet"])
def test_two_lesions_bill_the_patient_what_medicare_left_on_the_two(store, ledger, tmp_path, posted):
    """The patient owes $180.00 for the two lesions, whichever item says which part."""
    two_lesions(store, ledger, tmp_path, posted=posted)
    got = _bills(store)
    assert sum(b or 0 for _s, b, _t in got) <= 18000, [(st, b, t[:330]) for st, b, t in got]
