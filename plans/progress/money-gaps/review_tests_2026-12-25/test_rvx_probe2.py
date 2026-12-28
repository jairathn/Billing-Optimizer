"""probe: which index the drug question's claim file lookups use on each store kind"""
import pytest
from tests.test_a_drug_at_a_token_charge_and_at_its_price import (  # noqa: F401
    DRUG, KINDS, _no_step_fails_quietly, _store, answer, clm837, pcn, prices, questions, run, send, tokens)


@pytest.mark.parametrize("kind", KINDS)
def test_plan(tmp_path, kind):
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    tokens(s, tmp_path)
    send(s, tmp_path, [clm837(pcn(5), [(DRUG, "1.00", "20260910")], freq="1")], "20260911")
    run(s, today="2026-12-01")
    print(kind, [r[0] for r in s.conn.execute("SELECT name FROM sqlite_master WHERE type='index' AND tbl_name IN ('lines_837','claims_837')")])
    for r in s.conn.execute("""EXPLAIN QUERY PLAN SELECT MAX(units) FROM lines_837 WHERE patient_control_number >= ? AND patient_control_number < ?
                                    AND procedure_code = ? AND charge_cents = ?""", ("a", "b", "c", 1)):
        print(kind, tuple(r))
    s.close()
