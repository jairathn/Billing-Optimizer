"""Ask, asked where the drug question's dollars come from (its item facts), names another basis than the page: the page and the item count what
the insurer AND the second payer paid for one dose at its price, times the claims that can still be corrected; Ask is given "the payer's
usual rate less what it paid". Invented data only."""
from remitwatch import ask_items
from tests.test_a_drug_at_a_token_charge_and_at_its_price import _no_step_fails_quietly, _site, practice_day  # noqa: F401  (fixtures)
from tests.test_owner_work import hosts


def test_ask_is_given_the_same_basis_as_the_page(tmp_path, monkeypatch, practice_day):  # noqa: F811
    db, fid = _site(tmp_path)
    seen = {}
    for host, c in hosts(monkeypatch, db, tmp_path):
        page = c.get(f"/api/findings/{fid}/explain").json()["explain"]["next_step"]
        assert "$2,400.00" in " ".join(page["steps"] + [page["action"]]), "the page says the second payer's part is in the price"
        step = ask_items.item_answer(fid)["next_step"]
        seen[host] = (step["expected_dollars"], step["expected_basis"])
    # $23,998.40 is two claims, each $12,000.00 (the insurer's $9,600.00 and the second payer's $2,400.00) less the $0.80 it brought
    assert all("usual rate for J7777 less what it paid" not in basis for _dollars, basis in seen.values()), seen
