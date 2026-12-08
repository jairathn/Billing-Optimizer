"""#694, folded into the insurer map: a denial only EMA shows (EMA_DENIED, C5) is priced as its claim's 837 bills it, and a
claim its 837 sent to the VA's network is the VA's.

Before, such a denial was priced at the payer group's usual rate for a physician at an office whatever the claim billed: a
PA's or an NP's visit at the physician's rate, a service at a hospital or a surgery center at the office rate. The rate is
now read as the claim's latest 837 to that payer bills the line (ema_checks._sends_837, _send_for): its rendering
clinician (the line's own 2420A, else the claim's 2310B), typed as every clinician is (provider_tier), by the payer's PA
and NP rule; its place of service at the payer's facility rate (the fee schedule's facility share of the office figure, in
the state of the office the 837 names, where the payer shows none: Detector._rate_as_sent). A physician at an office, or a
claim with no 837, is priced as before. And a claim whose 837 went to a VA network payer id (VACCN, TWVACCN) is the VA's,
its window and its rate the VA's, whatever name EMA posted its denial under (the network's administrator); EMA's own
postings of it are still read under that name.

Everything is invented: payers, payer ids, NPIs, claim ids, patients and amounts. The EMA reports' world is the file store
the server reads them into; the detector's rate is checked on both store kinds."""
from __future__ import annotations

import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import ema_checks as ec  # noqa: E402
from remitwatch import ema_reports as er  # noqa: E402
from remitwatch import x12_837  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests.test_ema_wiring import TODAY, adj, charge, denial_world, ledger, one, run, store  # noqa: E402,F401
from tests.test_plan_rates import DR, NR, types  # noqa: E402
from tests.test_sizes_and_rates import DOC, NP, World  # noqa: E402

D, P = dt.date, F.PAYERS


def _svc(n: int) -> dt.date:
    """EMA claim n's day of service: a day of its own in March 2026, so no claim is another's visit (the denial world's
    claim 1 is a 99213 on 2 March, answered by an 835)."""
    return D(2026, 3, 1) + dt.timedelta(days=n - 25)
PA_WORDS, FACILITY_WORDS = "for a PA or NP", "at a facility"
RATES = {"99213": 10000, "17000": 9000}


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    monkeypatch.setenv("REMITWATCH_EMA_STRICT", "1")
    for k in ("VERCEL", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_CLAIM_URL", "REMITWATCH_EMA_PAYER_ALIASES",
              "REMITWATCH_EMA_LEDGER", "REMITWATCH_EMA_REPORT_KEEP", "REMITWATCH_EMA_CLOSES"):
        monkeypatch.delenv(k, raising=False)
    ec._LAST_POST.clear()


def _sent(conn, n: int, *, payer: str = "TESTCARE HEALTH", payer_id: str = "TST01", pos: str = "11", npi: str | None = DOC,
          line_npi: str | None = None, code: str = "99213", state: str | None = None, freq: str = "1", made: str = "20260303",
          key: str | None = None) -> None:
    """The 837 EMA sent for EMA claim n's claim id: its payer, payer id, place of service, rendering clinician (the claim's
    2310B, and the line's own 2420A when given) and the state of its office (2310C)."""
    conn.executescript(x12_837.DDL)
    x12_837.ensure_schema(conn)
    k = key or f"k837-{n}-{freq}-{made}"
    conn.execute("""INSERT INTO claims_837 (claim_837_key, patient_control_number, payer_name, payer_id, place_of_service,
                    rendering_npi, frequency_code, bht_created, service_date, facility_state) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                 (k, F.claim_id(n), payer, payer_id, pos, npi, freq, made, _svc(n).isoformat(), state))
    conn.execute("""INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code,
                    service_date, rendering_npi) VALUES (?,?,?,1,?,?,?)""",
                 (k + ":1", k, F.claim_id(n), code, _svc(n).isoformat(), line_npi))
    conn.commit()


def _denials(store, ledger, tmp_path, *claims) -> None:
    """EMA claims n (no remittance on file): each a line of `code` charged `amount` and denied CO-50 by `payer`, its A/R row
    Denied (pairing the claim id with EMA's claim number)."""
    rows, ar = [], []
    for n, code, amount, payer, patient in claims:
        kw = dict(cpt=code, patient=patient, payer=payer, primary=payer, svc=_svc(n))
        rows += [charge(F.link_no(n), amount=amount, **kw),
                 adj(F.link_no(n), "CO-50", amount, posted=D(2026, 4, 10), **kw)]
        ar += [F.ar_row(claim=F.claim_id(n), link=F.link_no(n), status="Denied", denial=amount, current=0, aging=D(2026, 4, 25),
                        svc=_svc(n), patient=patient, primary=payer, cpt=code)]
    denial_world(store, ledger, tmp_path, rows, ar_rows=ar)


def _priced(store, asked: list | None = None) -> dict[int, dict]:
    """C5's items by EMA claim number, with a fake usual rate and a fake rate as sent (the detector's in a run): a PA or NP
    is 85 percent, a facility's place of service $60.00; a physician at an office has none (priced as before)."""
    def rate(g, c, y):
        if asked is not None:
            asked.append(("rate", g, c))
        return RATES.get(c)

    def rate_as(g, c, y, npi, pos, state):
        if asked is not None:
            asked.append(("rate_as", g, c, npi, pos, state))
        if npi == NP:
            return int(RATES[c] * 0.85), f" {PA_WORDS} (the clinician the claim's 837 names)"
        if pos in ("22", "24"):
            return 6000, f" {FACILITY_WORDS} (the place of service the claim's 837 gives)"
        return None
    return {i["key_parts"][0]: i for i in ec.ema_denials(store.conn, today=TODAY, rate=rate, rate_as=rate_as)}


# ------------------------------------------------------------------------------------------------ the 837's clinician and place
def test_a_denial_only_ema_shows_is_priced_as_its_837_bills_it(store, ledger, tmp_path):
    _denials(store, ledger, tmp_path, (31, "99213", 150, P["commercial"], 0), (32, "17000", 150, P["commercial"], 1),
             (33, "99213", 150, P["commercial"], 2), (34, "99213", 150, P["commercial"], 3))
    c = store.conn
    _sent(c, 31, npi=NP)                                # a nurse practitioner's visit at the office
    _sent(c, 32, pos="22", code="17000", state="IN")    # a physician's destruction at a hospital outpatient department
    _sent(c, 33)                                        # a physician at the office: as before
    asked: list = []
    got = _priced(store, asked)                         # claim 34 has no 837: as before
    exp = {n: (got[F.link_no(n)]["expected_cents"], " ".join(got[F.link_no(n)]["evidence"]["expected_basis"])) for n in (31, 32, 33, 34)}
    assert exp[31][0] == 8500 and PA_WORDS in exp[31][1], exp[31]
    assert exp[32][0] == 6000 and FACILITY_WORDS in exp[32][1], exp[32]
    assert exp[33] == (10000, "the payer's usual rate for 99213 x 1") and exp[34] == exp[33], (exp[33], exp[34])
    # the 837's office state reaches the rate
    assert ("rate_as", "Testcare Health", "17000", DOC, "22", "IN") in asked


def test_the_lines_own_clinician_comes_before_the_claims_and_a_correction_before_the_claim_first_sent(store, ledger, tmp_path):
    _denials(store, ledger, tmp_path, (35, "99213", 150, P["commercial"], 0), (36, "99213", 150, P["commercial"], 1),
             (41, "99213", 150, P["commercial"], 2))
    c = store.conn
    _sent(c, 35, npi=DOC, line_npi=NP)                  # the claim names the physician, the visit's line its NP
    _sent(c, 36, npi=NP, made="20260303")               # first sent as the NP's ...
    _sent(c, 36, npi=DOC, freq="7", made="20260302")    # ... corrected (frequency 7) to the physician, an older file
    _sent(c, 41, npi=DOC, made="20260303")              # sent as the physician's ...
    _sent(c, 41, npi=NP, freq="8", made="20260310")     # ... and a newer void, which bills no one
    got = _priced(store)
    assert got[F.link_no(35)]["expected_cents"] == 8500
    assert got[F.link_no(36)]["expected_cents"] == 10000
    assert got[F.link_no(41)]["expected_cents"] == 10000


def test_a_send_to_another_payer_does_not_price_the_denying_payers_line(store, ledger, tmp_path):
    """The claim's 837 to its second payer names a facility: the first payer's denial is priced by the first payer's own send."""
    _denials(store, ledger, tmp_path, (37, "17000", 150, P["commercial"], 0))
    c = store.conn
    _sent(c, 37, code="17000")                                                      # to Testcare, at the office
    _sent(c, 37, payer="KY MEDICAID TEST", payer_id="KYMCD", pos="22", code="17000", made="20260320")
    got = _priced(store)
    assert got[F.link_no(37)]["expected_cents"] == 9000


# ------------------------------------------------------------------------------------------------ the VA's network
@pytest.mark.parametrize("payer_id, want", [("VACCN", ("VA Community Care", "va")), ("TWVACCN", ("VA Community Care", "va")),
                                            ("87726", ("Optum (UHC)", "commercial"))])
def test_a_claim_sent_to_the_vas_network_is_the_vas_whatever_name_ema_posted(store, ledger, tmp_path, payer_id, want):
    """EMA posted the denial under the network's administrator's name (Optum, UnitedHealthcare's group by its name); the
    claim's 837 went to the VA's network payer id: the item is the VA's, priced and dated as the VA's. A send to the
    administrator's own payer id stays its group's."""
    _denials(store, ledger, tmp_path, (38, "99213", 150, P["optum"], 0))
    _sent(store.conn, 38, payer="OPTUM TEST NETWORK", payer_id=payer_id)
    asked: list = []
    got = _priced(store, asked)
    item = got[F.link_no(38)]
    assert (item["claim"]["payer_group"], item["claim"]["payer_kind"]) == want, item["claim"]
    assert ("rate", want[0], "99213") in asked, asked


def test_the_run_dates_and_lists_the_vas_denial_as_the_vas(store, ledger, tmp_path, monkeypatch):
    """The whole run (Detector): the item is the VA's, and its deadline is the VA's window from the denial; the run prices
    each line as its 837 bills it (Detector._rate_as_sent), in the VA's group for the VA's claim."""
    from remitwatch.detect import Detector
    asked: list = []
    real = Detector._rate_as_sent

    def spy(self, *a):
        asked.append(a[:2])
        return real(self, *a)
    monkeypatch.setattr(Detector, "_rate_as_sent", spy)
    _denials(store, ledger, tmp_path, (39, "99213", 150, P["optum"], 0), (40, "99213", 150, P["optum"], 1))
    _sent(store.conn, 39, payer="OPTUM TEST NETWORK", payer_id="VACCN")
    _sent(store.conn, 40, payer="OPTUM TEST NETWORK", payer_id="87726")
    run(store)
    assert ("VA Community Care", "99213") in asked and ("Optum (UHC)", "99213") in asked, asked
    va = one(store, "signal='EMA_DENIED' AND ema_link=?", F.link_no(39))
    other = one(store, "signal='EMA_DENIED' AND ema_link=?", F.link_no(40))
    assert va["payer_group"] == "VA Community Care" and other["payer_group"] == "Optum (UHC)", (va["payer_group"], other["payer_group"])
    assert va["appeal_deadline"] and other["appeal_deadline"] and va["appeal_deadline"] != other["appeal_deadline"]


# ------------------------------------------------------------------------------------------------ the detector's rate as sent
@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


def _rates_world(tmp_path, kind: str) -> World:
    """A payer group whose remittances pay a physician's 99213 $76.15 at the office (25 lines) and its NP 85 percent of it
    (12 lines: the payer's PA and NP rule); the physician and the NP typed by their Medicare visits (the NP at 85 percent)."""
    from tests.test_plan_rates import many
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1), (NP, "108.63", NR, 40))
    w.remit(many(1000, 25, "99213", "156.66", "76.15") + many(1100, 12, "99213", "156.66", "64.73", npi=NP, prov=NR),
            "20260601", payer="ANTHEM", payer_id="ANTTEST")
    return w


def test_the_detectors_rate_as_sent_for_a_pa_or_np_and_for_a_facility(tmp_path, kind):
    w = _rates_world(tmp_path, kind)
    det = w.run(today="2026-06-15")
    assert det.provider_tier.get(NP) == "nonphysician" and det.provider_tier.get(DOC) != "nonphysician"
    office = det._rate("Anthem / BCBS", "99213", "2026")
    assert office == 7615
    # a physician at an office: nothing differs from the usual rate, so none is given (the caller keeps it)
    assert det._rate_as_sent("Anthem / BCBS", "99213", "2026", DOC, "11", "KY") is None
    np_rate, np_words = det._rate_as_sent("Anthem / BCBS", "99213", "2026", NP, "11", "KY")
    assert np_rate == round(7615 * 0.85) and PA_WORDS in np_words, (np_rate, np_words)
    fac_rate, fac_words = det._rate_as_sent("Anthem / BCBS", "99213", "2026", DOC, "22", "IN")
    assert 0 < fac_rate < office and FACILITY_WORDS in fac_words, (fac_rate, fac_words)
    # an NPI no one typed, or none, is priced as a physician's
    assert det._rate_as_sent("Anthem / BCBS", "99213", "2026", "1999999999", "11", None) is None
    assert det._rate_as_sent("Anthem / BCBS", "99213", "2026", None, None, None) is None
    w.store.close()
