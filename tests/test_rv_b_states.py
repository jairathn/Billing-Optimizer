"""Review B of main at 1d958e5: the item states' reading of takebacks (states._r835's PLB entries).

Every name, member number, claim id, check number and amount here is invented."""
from __future__ import annotations

import datetime as dt

import pytest

from remitwatch import detect, ema_reports as er, states
from remitwatch.store import Store
from tests import ema_fixtures as F
from tests.test_states import SALT_HEX, _env, adj, charge, item, later, line_key, ln, load, ledger, pay, remit  # noqa: F401


@pytest.fixture(params=["file", "compact"])
def store(request, tmp_path):
    """The server's store file, or the compact in-memory store a serverless run works on."""
    s = Store(str(tmp_path / "store.sqlite")) if request.param == "file" else Store(":memory:", compact=True)
    er.ensure_schema(s.conn)
    detect.ensure_schema(s.conn)
    s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (SALT_HEX,))
    s.conn.commit()
    yield s
    s.close()

D = dt.date


def _superseded_copy(store, tk: str) -> str:
    """The same remittance delivered again (a file sent twice): a second transaction with the same trace, date, payer, claims
    and PLB entries, hidden by the store's supersession (superseded = 1), as Store.mark_superseded leaves it."""
    c = store.conn
    t = dict(c.execute("SELECT * FROM transactions WHERE transaction_key=?", (tk,)).fetchone())
    new = tk + "B"
    t.update(transaction_key=new, superseded=1)
    c.execute(f"INSERT INTO transactions ({', '.join(t)}) VALUES ({', '.join('?' * len(t))})", list(t.values()))
    for r in c.execute("SELECT * FROM plb WHERE transaction_key=?", (tk,)).fetchall():
        p = {k: r[k] for k in r.keys() if k != "id"}
        p["transaction_key"] = new
        c.execute(f"INSERT INTO plb ({', '.join(p)}) VALUES ({', '.join('?' * len(p))})", list(p.values()))
    c.commit()
    return new


def _overpaid_world(store, ledger, tmp_path, *, copy: bool) -> None:
    """The payer paid the 99214 ($100.00 allowed) twice, $100.00 on each of two checks, and later recouped $50.00 of it with a
    PLB WO naming the claim on a third check, which EMA never posted. EMA shows $200.00 paid: a credit of $100.00, of which
    $50.00 is the unposted takeback and $50.00 is still overpaid (a refund to decide). With `copy`, the third check's
    remittance was delivered twice (the copy hidden by supersession)."""
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28", claims=[{"pcn": F.claim_id(1), "pccn": "PCN-A", "received": "2026-03-05",
               "lines": [ln("99214", 150, 100, [("CO", "45", 50)], lcn="1", allowed=100)]}])
    remit(store, trace=F.check_no(2), paid_on="2026-04-10", claims=[{"pcn": F.claim_id(1), "pccn": "PCN-A2", "received": "2026-04-01",
          "lines": [ln("99214", 150, 100, [("CO", "45", 50)], lcn="1", allowed=100)]}])
    t3 = remit(store, trace=F.check_no(3), paid_on="2026-04-20", plb=[("WO", F.claim_id(1), 50)],
               claims=[{"pcn": F.claim_id(7), "pccn": "PCN-Z", "received": "2026-04-01", "patient_id": "MEMBER-TEST-7",
                        "lines": [ln("99213", 150, 90, [("CO", "45", 60)], lcn="1", allowed=90)]}])
    if copy:
        _superseded_copy(store, t3)
    item(store, signal="UNDERPAID_VS_OWN_RATE", category="underpayment", carc=None, procedure_code="99214", billed_code="99214",
         paid_cents=10000, allowed_cents=10000, expected_cents=11500, shortfall_cents=1500, line_key=line_key(store, tk),
         claim_key=f"{tk}-0", transaction_key=tk)
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="99214"), pay(F.link_no(1), F.check_no(1), 100, cpt="99214"),
                                   adj(F.link_no(1), "CO-45", 50, cpt="99214", contractual=True),
                                   pay(F.link_no(1), F.check_no(2), 100, cpt="99214", posted=D(2026, 4, 12)), later()])


def _state(store) -> dict:
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    return states.state_of(store.conn, f, today="2026-05-03")


def test_b4_control_one_delivery_leaves_the_overpaid_half_to_refund(store, ledger, tmp_path):
    _overpaid_world(store, ledger, tmp_path, copy=False)
    st = _state(store)
    print(st["rule"], st.get("credit_cents"), st["state_basis"])
    assert st["rule"] == "credit_refund" and st.get("credit_cents") == 5000


def test_b4_a_remittance_delivered_twice_does_not_count_its_takeback_twice(store, ledger, tmp_path):
    """states._r835 reads every PLB row, a superseded copy's too (detect._build_ledger reads only standing transactions): the
    $50.00 WO is counted twice as a takeback EMA never posted, the $100.00 credit is taken as all unposted takebacks, and the
    $50.00 the payer still overpaid is called 'nothing is owed back'."""
    _overpaid_world(store, ledger, tmp_path, copy=True)
    st = _state(store)
    print(st["rule"], st.get("credit_cents"), st.get("takeback"), st["state_basis"])
    assert st["rule"] == "credit_refund" and st.get("credit_cents") == 5000, (
        f"{st['rule']}: {st['state_basis']}")
