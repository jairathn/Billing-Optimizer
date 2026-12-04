"""Review D (area D: states, story, windows): the two fx-windows needs still open on main 1d958e5, copied from
plans/progress/fx-windows_needs_tests.py (invented data only) so they run in the suite's own folder."""
import pytest

KINDS = [False, True]


@pytest.mark.parametrize("compact", KINDS, ids=["store_file", "compact_image"])
def test_an_anthem_clinical_denials_next_step_and_letter_name_the_clinical_appeal_not_the_payment_dispute(tmp_path, compact):
    """Integrator need (story._appeal_channel, appeals._process; no fixer owns them), fx-windows review r2-3: F8 dates an
    Anthem own-plan CO-50 denial by the clinical appeal (180 days; the Claim Payment Dispute 'does not apply to appeals
    regarding a clinical decision denial'), but the item's next step still says 'File it on Availity as a Claim Payment
    Dispute' (story.APPEAL_CHANNELS' ^Anthem row) and its letter 'This is a Claim Payment Reconsideration, the first step of
    the Claim Payment Dispute process ... within the two years the manual allows' (appeals._process). The rule now carries
    its route's words (codes.appeal_rule(...)['process'] and ['channel'], set on Anthem's clinical rows only). The change:
        appeals._process(f): first `r = appeal_rule(f.get("payer_group"), f.get("payer_kind"), **rule_facts(f))` and
            `if r.get("process"): return r["process"]`;
        story._appeal_channel(f): the same with `r.get("channel")` before the APPEAL_CHANNELS loop.
    Both read the item's own facts (rule_facts: its plan and reason), so a payment dispute keeps today's words."""
    import json
    from remitwatch import appeals, story
    from tests.test_features import svc
    from tests.test_payer_windows import _book, _run
    nec = svc("11102", "150.00", "0.00", None, "CAS*CO*50*150.00~", dos="20260520")
    got = _run(tmp_path, compact, _book("12", "KENTUCKY SAMPLE PPO", "20260520", [nec]), "20260601", "ANTHEM", "ANTHM",
               today="2026-07-15")
    store = got.pop("_store")
    try:
        f = got["DENIED_MEDICAL_NECESSITY"]
        assert "clinical appeal" in f["deadline_basis"] and f["appeal_deadline"] == "2026-11-28", f["deadline_basis"][:120]
        nxt = story.next_step(store.conn, f["finding_id"], today="2026-07-15")
        words = " ".join([str(nxt.get("action") or "")] + [str(x) for x in nxt.get("steps") or []])
        assert "as a Claim Payment Dispute (Claims" not in words and "clinical appeal" in words, words
        fd = dict(f, evidence=json.loads(f["evidence"]) if isinstance(f.get("evidence"), str) else (f.get("evidence") or {}))
        packet = appeals.build_packet({"finding": fd, "remit": {}, "claim": {}, "lines": []})
        assert "Claim Payment Reconsideration" not in packet["process"] and "two years" not in packet["process"], packet["process"]
        assert "clinical appeal" in packet["process"], packet["process"]
    finally:
        store.close()


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_a_never_answered_send_to_the_va_network_keeps_twelve_months_past_the_filing_limit_as_its_last_day(tmp_path, kind):
    """F3c need (detect: the 837 pass's _open_claim_dates and the never-answered emit after it; F3a's functions), the other
    half of fx-windows review r2-8. A claim sent August 12, 2026 to the VA's network (payer id VACCN) for an August 10
    visit, never answered, remittances reaching November 10: it had to reach the payer by February 6, 2027 (38 U.S.C.
    1703D(b): 180 days from the service), and its date runs the network's reconsideration window past that limit: 90 days
    (May 7, 2027), not confirmed (no source for the region). Since r2-8 the VA's appeal rule keeps 12 months, the window
    the claims had under the administrator's name, as its last day, so that no item closes early on a window nobody has
    confirmed; EMA's never-answered path (ema_checks.unanswered_claims) already reads it (legal_deadline), the 837 pass
    reads window_end only and sets legal_deadline only for a claim sent late. On June 1, 2027 the item is expired (its
    last day May 7, 2027); it should be listed, its last day February 6, 2028. On the real copy: 14 never-answered VA
    items ($4,157.11) are expired on the 90 days and would be listed. The change, in _open_claim_dates' on-time branch:
    `legal = legal_deadline(max(file_by, due or file_by), ap)` returned as the item's last day (where later than the date),
    and the emit sets legal_deadline from it for an on-time claim too."""
    from tests.test_837_sends import VA, _chased, _remits, _store, _visits, clm837, send
    s = _store(tmp_path, kind)
    try:
        send(s, tmp_path, [clm837("CB0000V01C017", [("99214", "100.00", "20260810")], payer=VA, member="V00000001")], "20260812")
        _remits(s, tmp_path, _visits(), "20261110")
        a = _chased(s, "t1", today="2027-06-01")["CB0000V01C017"]
        assert a["payer_group"] == "VA Community Care" and a["appeal_deadline"] == "2027-05-07", (a["payer_group"], a["appeal_deadline"])
        assert a["legal_deadline"] == "2028-02-06", (a["legal_deadline"], a["deadline_basis"][-160:])
        assert a["work_state"] != "expired", (a["work_state"], a["legal_deadline"])
    finally:
        s.close()


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_a_va_item_open_past_its_shown_date_says_to_act_by_the_day_still_open(tmp_path, kind, monkeypatch):
    """The words of the item above once it is in Work now. On the real copy all 14 never-answered VA items the D fix kept
    open said "act by" the 90-day date, 21 to 192 days gone, while they sat in Work now: a biller reads that as lost. The
    words name the payer's own last day (February 6, 2028) and say the earlier date (May 7, 2027) has passed. This world
    has no EMA Production report, so the item would be "can't check"; the test takes that reason away to reach the words
    an item gets with one."""
    from remitwatch import states
    from tests.test_837_sends import VA, _chased, _remits, _store, _visits, clm837, send
    monkeypatch.setattr(states, "_cant_check", lambda fx, today: None)
    s = _store(tmp_path, kind)
    try:
        send(s, tmp_path, [clm837("CB0000V01C017", [("99214", "100.00", "20260810")], payer=VA, member="V00000001")], "20260812")
        _remits(s, tmp_path, _visits(), "20261110")
        a = _chased(s, "t1", today="2027-06-01")["CB0000V01C017"]
        assert (a["work_state"], a["state_rule"]) == ("work_now", "open"), (a["work_state"], a["state_rule"], a["state_basis"])
        assert "act by May 7, 2027" not in a["state_basis"], a["state_basis"]
        assert "act by Feb 6, 2028" in a["state_basis"] and "May 7, 2027, has passed" in a["state_basis"], a["state_basis"]
        # before its shown date the words are as they were: act by that date
        b = _chased(s, "t2", today="2027-03-01")["CB0000V01C017"]
        assert "act by May 7, 2027" in b["state_basis"] and "has passed" not in b["state_basis"], b["state_basis"]
    finally:
        s.close()



@pytest.mark.parametrize("kind", ["file", "compact"])
def test_an_exports_bill_carrying_a_va_visit_first_sent_on_time_keeps_twelve_months_past_its_window(tmp_path, kind):
    """The carrier half of the VA need above (detect._redate_carrier, the one-visit rule's fx-837-r1-2). An August 10, 2026
    visit went to the VA's network (payer id VACCN) on an older bill on August 12, 2026 (only the 837s know it) and was
    never answered. The practice made the bill again; EMA's weekly exports list it, sent February 20, 2027, past the
    180-day filing limit (February 6), its answer due March 22. The first send is proof of timely filing, so the item is
    dated as one sent on time: the network's 90 days (not confirmed) past its due day, June 20, 2027, with 12 months past
    that day, March 22, 2028, as its last day. Before the fix the carrier's dating set no last day, so the item closed on
    the 90 days nobody has confirmed."""
    import json
    from remitwatch.detect import SENT_837, Detector
    from tests.test_837_sends import _store
    s = _store(tmp_path, kind)
    try:
        det = Detector(s, run_id="t1", today="2027-09-01")
        f = {"payer_group": "VA Community Care", "payer_kind": "va", "payer_id": "VACCN", "service_date": "2026-08-10",
             "signal": "NO_ANSWER", "appeal_deadline": "2027-02-06", "legal_deadline": None,
             "evidence": json.dumps({"sent": "2027-02-20", "answer_due": "2027-03-22", "sent_basis": SENT_837,
                                     "payer_in_ema": "Optum Unitedhealth Care"})}
        det._redate_carrier(f, ("2026-08-12", "CB0000V11C017"))
        assert f["appeal_deadline"] == "2027-06-20" and "CB0000V11C017" in f["deadline_basis"], (
            f["appeal_deadline"], f["deadline_basis"][:160])
        assert f["legal_deadline"] == "2028-03-22", f["legal_deadline"]
    finally:
        s.close()
