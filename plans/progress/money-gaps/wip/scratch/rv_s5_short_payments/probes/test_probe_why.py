import os, sys
sys.path.insert(0, os.environ.get("RW_REPO") or os.getcwd())
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests.conftest  # noqa
from tests.conftest import _no_live_ai, _own_scratch_folder  # noqa
from tests.test_audit_money_rules import _env, kind, _plan_line, SP_TODAY  # noqa
from remitwatch.detect import Detector
from test_probe_sp import _visit


def test_why_p2(kind):
    c = kind.conn
    for i in range(80):
        _plan_line(c, 400 + i, 120, paid_on="2026-02-05", svc="2026-02-01", state="KY")
    _plan_line(c, 31, 108, state="IN")
    for n in (32, 33):
        _visit(c, n, "99213", 0, allowed=108, adj=[("PR", "1", 108), ("CO", "45", 142)], state="IN")
    d = Detector(kind.store, "why", today=SP_TODAY)
    d.run()
    print("WHY-P2", kind.kind, {k: v for k, v in d.ema_counts.items() if "product" in k or "np" in k})
    assert d.ema_counts.get("paid_product_own_amount") == 1
