"""An office visit's add-on (G2211) whose whole charge an insurer took as its contract's cut (CO-45), with no reason beside it, at an insurer that
pays the add-on: a row like any other service so written off (1 January 2027). Two self-funded plans paid the add-on on nine visits out of ten and
wrote it off on five; no list named the five, because every refusal of the add-on that is not for missing information was left to the owner's
question, and that question is never asked of an insurer that pays it.

Every claim, payer, amount and date here is invented. Both store kinds."""
import pytest

from remitwatch.detect import Detector
from tests.test_837_sends import KINDS, _remits, _store
from tests.test_features import claim, svc
from tests.test_next_g2211_info_denial import DOS, G_CO96, G_PAID, PAID_ON, TODAY, VISIT, VISIT_25, _g2211_items

OFF = svc("G2211", "16.68", "0.00", None, "CAS*CO*45*16.68~", dos=DOS)
NO_VISIT = svc("88305", "190.00", "65.00", "65.00", "CAS*CO*45*125.00~", dos=DOS)


def world(tmp_path, kind, *odd, others=(G_PAID,), n=30, more=(), today=TODAY):
    """`n` visits whose add-on was answered as `others` say, in turn, and claim 900 with the lines of `odd`."""
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, [*(claim(100 + i, VISIT + others[i % len(others)], dos=DOS) for i in range(n)), claim(900, "".join(odd), dos=DOS), *more], PAID_ON)
    Detector(s, run_id="t", today=today).run()
    return s


@pytest.mark.parametrize("kind", KINDS)
def test_it_is_a_row_at_the_insurers_own_price(tmp_path, kind):
    s = world(tmp_path, kind, VISIT, OFF)
    got = _g2211_items(s)
    assert [(f["signal"], f["expected_cents"], f["shortfall_cents"], f["carc"], f["work_state"]) for f in got] == [("DENIED_OTHER", 1605, 1605, "45", "work_now")], got
    from remitwatch import every_dollar as ed
    assert not [g for g in ed.account(s.conn, TODAY)["gap_lines"] if g["code"] == "G2211"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("how", ["insurer_refuses_it_mostly", "too_few_answers", "visit_with_25", "no_visit_that_day", "answered_again_since"])
def test_it_is_no_row_where_asking_again_would_bring_nothing(tmp_path, kind, how):
    odd = {"visit_with_25": (VISIT_25, OFF), "no_visit_that_day": (NO_VISIT, OFF)}.get(how, (VISIT, OFF))
    s = world(tmp_path, kind, *odd, **{"insurer_refuses_it_mostly": dict(others=(G_CO96,)), "too_few_answers": dict(n=8)}.get(how, {}))
    if how == "answered_again_since":
        _remits(s, tmp_path, [claim(900, VISIT + G_PAID, dos=DOS)], "20260928")
        Detector(s, run_id="u", today=TODAY).run()
    assert [f for f in _g2211_items(s) if f["work_state"] != "done"] == []
    s.close()
