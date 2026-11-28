"""Today's whole count is the list it opens (review uiv-m-3): Work's valid list keeps our target date (orchestrator
decision 2), so an item past its target and inside a later window counts in the 7- and 30-day parts only. Invented
data only."""


from datetime import date, timedelta
from tests.test_activity import PW
from tests.test_insights import store_with_work


def test_the_whole_count_is_the_list_it_stands_for_with_a_last_chance_item(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from remitwatch import api
    st = store_with_work(tmp_path)
    today = date.today()
    ids = [r[0] for r in st.query("SELECT finding_id FROM findings WHERE category IN ('denial','bundling','downcoding','underpayment') "
                                  "AND status='open' ORDER BY finding_id")]
    cols = {r[1] for r in st.conn.execute("PRAGMA table_info(findings)")}
    extra = ", closes_on=?" if "closes_on" in cols else ""
    args = [(today - timedelta(days=1)).isoformat(), (today + timedelta(days=3)).isoformat()]
    st.conn.execute(f"UPDATE findings SET appeal_deadline=?, legal_deadline=?{extra} WHERE finding_id=?",
                    args + ([args[1]] if extra else []) + [ids[0]])
    st.conn.commit()
    st.close()
    monkeypatch.setattr(api, "DB_PATH", str(tmp_path / "s.sqlite"))
    monkeypatch.setattr(api, "PASSWORD", PW)
    monkeypatch.setattr(api, "USERNAME", "oda")
    monkeypatch.delenv("REMITWATCH_MODE", raising=False)
    tc, auth = TestClient(api.app), ("oda", PW)
    w = tc.get("/api/brief", auth=auth).json()["work"]["total"]

    def listed(**kw):
        p = dict({"category": "denial,bundling,downcoding,underpayment", "live": 1, "limit": 2000, "status": "open,in_progress"}, **kw)
        r = tc.get("/api/findings", params=p, auth=auth).json()
        return r["total"], r["shortfall_cents"] or 0
    assert listed(deadline="week") == (w["due7_n"], w["due7_cents"])          # the 7-day part is its list (held)
    assert listed(deadline="valid") == (w["n"], w["cents"]), (listed(deadline="valid"), (w["n"], w["cents"]))
