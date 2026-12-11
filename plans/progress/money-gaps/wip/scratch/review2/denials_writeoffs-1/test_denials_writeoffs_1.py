"""
Review denials_writeoffs-1 (commit e731bc59): the self-audit's automatic write-off rule (selfcheck._cov_auto_writeoffs)
reads EMA's allowed amount less the insurance money as the patient's share, with no check that any of the charge was
left to the patient.

A priced denial: Cigna priced a 99214 (charged $200) at its usual $110 (AMT*B6), paid $0 and denied it CO-97 (the visit
bundled into a same-day procedure). Nothing went on the patient. EMA's posting rule wrote the denial off: the whole charge
as a non-contractual adjustment, or $110 of CO-97 beside a $90 CO-45 contractual cut. EMA shows allowed $110, insurance
paid $0, balance $0. That is $110 the payer may still owe (detection lists it: EM_BUNDLED_NO_MODIFIER with the 835 on
file, EMA_DENIED without it, both Work now at $110). The audit must count it; read as the patient's share it disappears
from the measure, gap and list alike. The same reading drops a line paid in part whose rest was denied, and one where the
patient owes only a copay beside the denial; EMA's allowed amount added once per posting row (ema_lines.allowed is a sum
over a payer's rows) only makes it worse.

Every EMA line here keeps the ledger's own identity (balance = charges - insurance paid - contractual - non-contractual -
patient paid - patient adjustments). Invented data only (tests/test_selfcheck.py's and tests/test_audit_money_rules.py's
builders, the invented bills ZZ00T...). Runs on the file store, the compact store and its image.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.getcwd())                   # run from the repository's worktree: its remitwatch and tests packages

from remitwatch import ema_reports as er  # noqa: E402
from remitwatch import selfcheck as sc  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests.test_audit_money_rules import WO_POSTED, WO_SVC, audit, gaps, usual  # noqa: E402
from tests.test_selfcheck import CAN_SERIALIZE, Kind, ema_line, remit  # noqa: E402

TODAY_IN_WINDOW = "2026-05-03"          # Cigna's appeal window from the Mar 28 answer is still open
KEY = "ZZ00T0631|2026-03-02|99214"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    for k in ("VERCEL", "VERCEL_ENV", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_PAYER_ALIASES", "REMITWATCH_EMA_LEDGER",
              "REMITWATCH_TODAY", "REMITWATCH_MEMORY_BUDGET_MB", "REMITWATCH_MAX_SECONDS", "REMITWATCH_CYCLE_BUDGET_SECONDS",
              "REMITWATCH_STALE_DAYS", "REMITWATCH_AUDIT_WASTED_ITEMS", "REMITWATCH_STATE_DIR", "DROPBOX_APP_KEY",
              "DROPBOX_APP_SECRET", "DROPBOX_REFRESH_TOKEN", "SMTP_HOST", "REPORT_TO", "ALERT_WEBHOOK_URL", "TRIZETTO_SFTP_USER",
              "SRFAX_ACCESS_ID", "CRON_SECRET"):
        monkeypatch.delenv(k, raising=False)
    sc._GROUPS.clear()


@pytest.fixture(params=["file", "compact", "image"])
def kind(request, tmp_path):
    if request.param == "image" and not CAN_SERIALIZE:
        pytest.skip("this SQLite build cannot serialize a store image")
    k = Kind(request.param, tmp_path)
    yield k
    k.store.close()


def _reason(c, link: int, grp: str, carc: str, cls: str, contractual: int, noncontractual: int) -> None:
    c.execute("""INSERT INTO ema_line_reasons (link, svc, cpt, grp, code, reason_class, payer, contractual, noncontractual, rows,
                 first_posted, last_posted) VALUES (?, ?, '99214', ?, ?, ?, 'CIGNA', ?, ?, 1, ?, ?)""",
              (link, WO_SVC, grp, carc, cls, contractual, noncontractual, WO_POSTED, WO_POSTED))


def _visit_in_ema(c, link: int, *, ins_paid: int, co45: int, co97: int, open_on_patient: int, allowed: int,
                  pr: str | None = None) -> None:
    """EMA claim `link`'s 99214 (charged $200, seen Mar 2): Cigna's answer posted Mar 28 with EMA's allowed amount as given,
    the insurance money as given, a CO-45 contractual cut and a CO-97 denial EMA's posting rule wrote off that day; what is
    left of the charge is open on the patient (the balance). Claim status Resolved/Paid (zero balance on the insurer)."""
    ema_line(c, link, svc=WO_SVC, cpt="99214", bill=f"ZZ00T{link:04d}", payer_group="Cigna", payer_kind="commercial",
             charges=20000, ins_charges=20000, ins_paid=ins_paid, contractual=co45, noncontractual=co97, nonroutine=co97,
             balance=20000 - ins_paid - co45 - co97, allowed=allowed, denial_first_posted=WO_POSTED, first_charge_posted=WO_SVC,
             last_ins_paid=WO_POSTED if ins_paid else None, status_class="paid")
    assert 20000 - ins_paid - co45 - co97 == open_on_patient          # the ledger's own identity holds
    _reason(c, link, "CO", "97", "bundling", 0, co97)
    if co45:
        _reason(c, link, "CO", "45", "routine", co45, 0)
    if pr:
        _reason(c, link, "PR", pr, "patient", 0, 0)
    c.commit()


def _on_the_table(kind, key: str = KEY) -> list[tuple]:
    """Every line of the service the audit counts: a gap, listed, or held by a person's decision."""
    kind.reopen()
    audit(kind.conn, TODAY_IN_WINDOW)
    return sorted((x["category"], x["cents"]) for lst in ("gap", "listed", "held")
                  for x in gaps(kind.conn, lst=lst) if x["key"] == key)


CASES = {
    # case: (an 835 on file, insurance paid, CO-45 cut, CO-97 written off, open on the patient, EMA's allowed amount;
    # the money the audit must count on the table)
    "ema_only_whole_charge_written_off": (False, 0, 0, 20000, 0, 11000, 11000),
    "ema_only_co97_beside_co45": (False, 0, 9000, 11000, 0, 11000, 11000),
    "835_on_file_ema_claim_paid_for_the_biopsy": (True, 0, 9000, 11000, 0, 11000, 11000),
    "ema_only_part_paid_rest_denied": (False, 4000, 9000, 7000, 0, 11000, 7000),
    "ema_only_part_paid_allowed_on_each_row": (False, 4000, 9000, 7000, 0, 33000, 7000),
    "ema_only_copay_open_beside_the_denial": (False, 0, 9000, 9000, 2000, 11000, 9000),
    "control_ema_allowed_nothing": (False, 0, 0, 20000, 0, 0, 11000),
}


@pytest.mark.parametrize("case", sorted(CASES))
def test_a_priced_denial_ema_wrote_off_is_money_on_the_table(kind, case):
    """The payer priced the visit at its usual $110 and paid nothing (or $40) of it; nothing, or only a $20 copay, went on
    the patient. The audit counts what the payment and the patient's share leave of the usual amount (no item holds it
    here: a gap), whatever EMA's allowed amount says and whether or not an 835 is on file."""
    c = kind.conn
    with_835, ins_paid, co45, co97, open_on_patient, allowed, want = CASES[case]
    usual(c, code="99214", payer="CIGNA", payer_id="CG001", paid=110, charge=200)
    if with_835:
        # one claim: the biopsy paid, the visit priced at $110 and denied as bundled into it (no modifier 25)
        remit(c, WO_POSTED, "ZZ00T0631C001",
              [("11102", 150, 100, [("CO", "45", 50)], WO_SVC),
               ("99214", 200, 0, [("CO", "45", 90), ("CO", "97", 110)], WO_SVC, {"allowed": 110})],
              payer="CIGNA", payer_id="CG001")
        # EMA's claim status is claim-level: Resolved/Paid on every line, because the biopsy was paid
        ema_line(c, 631, svc=WO_SVC, cpt="11102", bill="ZZ00T0631", payer_group="Cigna", payer_kind="commercial",
                 charges=15000, ins_charges=15000, ins_paid=10000, contractual=5000, balance=0, allowed=10000,
                 last_ins_paid=WO_POSTED, first_charge_posted=WO_SVC, status_class="paid")
    _visit_in_ema(c, 631, ins_paid=ins_paid, co45=co45, co97=co97, open_on_patient=open_on_patient, allowed=allowed,
                  pr="3" if open_on_patient else None)
    got = _on_the_table(kind)
    assert sum(cents for _cat, cents in got) == want, (case, got)
    assert {cat for cat, _cents in got} <= {"auto_written_off_appealable", "denial_in_window"}, (case, got)


def test_the_patients_share_still_settles_a_write_off_beside_it(kind):
    """The commit's own reading stands where the charge does leave the allowed amount to the patient: Cigna allowed $110
    onto the deductible (PR-1, open on the patient) and cut the other $90 under CO-97; EMA wrote off the $90. No money
    (tests/test_audit_money_rules.py's ema_only_on_the_deductible, with the balance the ledger's identity gives)."""
    c = kind.conn
    usual(c, code="99214", payer="CIGNA", payer_id="CG001", paid=110, charge=200)
    _visit_in_ema(c, 631, ins_paid=0, co45=0, co97=9000, open_on_patient=11000, allowed=11000, pr="1")
    assert _on_the_table(kind) == []
