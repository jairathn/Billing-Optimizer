"""One invented store with every kind of item of the second release of 23 Dec 2026 side by side (test_between_the_parts_pages.py)."""
import datetime as dt

from remitwatch import actions
from tests import ema_fixtures as F
from tests.test_deductible_with_medicaid_second import medicaid_pays
from tests.test_detect_second_payer_more import W, ar, ema_claim, first_payer, late
from tests.test_ema_wiring import remit as raw_remit
from tests.test_longer_window import old_denials
from tests.test_physician_paid_the_pa_price import visits
from tests.test_plan_rates import DR, NR, types
from tests.test_remitwatch import remit as x12
from tests.test_short_payments_of_several_units import several
from tests.test_sizes_and_rates import DOC, NP, clean, denied, paid

D = dt.date
TODAY = "2026-12-23"
KYM, HORIZONS = "KENTUCKY MEDICAID", "HUMANA HEALTHY HORIZONS IN KENTUCKY"


class Both(W):
    """The EMA world with the X12 world's remit beside it, on one store."""
    n = 0

    @property
    def store(self):
        return self.s

    def remit(self, claims, pay_date, payer="ANTHEM", payer_id="ANTHM", plb=""):
        for i in range(0, len(claims), 40):
            self.n += 1
            p = self.tmp / f"r{self.n:04d}.RMT"
            p.write_bytes(x12("".join(claims[i:i + 40]), "100.00", payer=payer, payer_id=payer_id, seg_count=99,
                              isa_ctrl=f"{self.n:09d}", pay_date=pay_date, **({"plb": plb} if plb else {})))
            self.s.ingest_835_paths([str(p)])


def refused(w, n, on, lines, status="4", check=None, payer="CIGNA TEST"):
    last, first = F.x12_name(2)
    raw_remit(w.s, trace=F.check_no(check or 200 + n), paid_on=on, payer=payer, status=status,
              claims=[{"pcn": F.claim_id(n), "last": last, "first": first, "lines": lines}])


def fill(w):
    S = "2026-10-05"
    SV = D(2026, 10, 5)
    last, first = F.x12_name(2)
    # --- short payments of several units (Anthem's 17003, $5.00 a unit)
    types(w, (DOC, "100.00", DR, 1), (NP, "85.00", NR, 40))
    w.remit(clean(100, 24, "17003", "12.00", "5.00") + [several(130, 10, "50.00"), several(131, 10, "50.00")], "20260420")
    w.remit([several(900, 12, "50.00"), several(901, 4, "12.00")], "20261120")
    # --- a payment taken back in part (Anthem's 99214, $120 usual)
    w.remit(clean(400, 25, "99214", "240.00", "120.00"), "20260301")
    w.remit([paid(910, "99214", "240.00", "120.00")], "20260415")
    w.remit([paid(911, "99214", "240.00", "120.00")], "20261110", plb="PLB*1777777772*20261231*WO:CB0000910C017*40.00~")
    # --- a physician's visit at the price for PAs and NPs (Cigna names no clinician)
    visits(w, 1000, 40, "68.00", NP)
    visits(w, 1100, 12, "80.00", DOC)
    visits(w, 1200, 1, "68.00", DOC, "20261120")
    # --- expired: a longer window still open (Aetna), one whose longer window is closed (Anthem Medicaid), one with none (Cigna)
    old_denials(w, "50", "16", first=1350)
    old_denials(w, "50", payer="ANTHEM BLUE CROSS AND BLUE SHIELD MEDICAID", payer_id="00660", cfi="MC", on="20260210", first=1450)
    old_denials(w, "50", payer="CIGNA", payer_id="62308", first=1550)
    # --- ordinary open ones, and one worth under a dollar
    old_denials(w, "50", "16", "197", on="20261110", first=1650)
    w.remit(clean(1700, 30, "J1100", "1.50", "0.90"), "20260301")
    w.remit([denied(1790, "J1100", "1.50")], "20261115")
    # --- shares a second payer refused: a whole claim, a duplicate, a G2211
    for n in (8, 9, 10):
        ls = [(S, "99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000})]
        if n == 10:
            ls.append((S, "G2211", 20, 12, [("CO", "45", 4), ("PR", "2", 4)], {"allowed_cents": 1600}))
        first_payer(w, n, paid_on="2026-11-02", lines=ls, svc=S, last=last, first=first)

    def ref(code="99213", charge=150, left=30, reason="16"):
        return (S, code, charge, 0, [("CO", reason, left), ("OA", "23", charge - left)], {})
    refused(w, 8, "2026-12-01", [ref()])
    refused(w, 9, "2026-12-01", [ref(reason="18")], status="2")
    refused(w, 10, "2026-12-01", [ref(), ref("G2211", 20, 4)])
    # --- bills wholly on the deductible, Medicaid second: its price on file, and none
    medicaid_pays(w, 70)
    last3, first3 = F.x12_name(3)
    for n, (la, fi) in ((11, (last, first)), (12, (last3, first3))):
        first_payer(w, n, paid_on="2026-11-02", svc=S, last=la, first=fi,
                    lines=[(S, "99213", 150, 0, [("CO", "45", 30), ("PR", "1", 120)], {"allowed_cents": 12000})])
    # --- an ordinary bill never sent to its second payer
    first_payer(w, 13, paid_on="2026-11-02", svc=S, last=last3, first=first3,
                lines=[(S, "99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000})])
    k = dict(svc=SV, posted=D(2026, 11, 4))
    P = dict(k, status="Payment Pending")
    rows = (ema_claim(8, **P) + ema_claim(9, **P) + ema_claim(10, **P) + ema_claim(10, cpt="G2211", amount=20, paid=12, co45=4, **P)
            + ema_claim(11, second=KYM, paid=0, **k) + ema_claim(12, second=HORIZONS, paid=0, patient=3, **k) + ema_claim(13, patient=3, **k)
            + [late(D(2026, 12, 20))])
    w.load(rows, [ar(8, svc=SV), ar(9, svc=SV), ar(10, svc=SV), ar(11, svc=SV, second=KYM, current=120),
                  ar(12, svc=SV, second=HORIZONS, current=120, patient=3), ar(13, svc=SV, patient=3)])


def table(w, where="1=1"):
    for f in w.items(where):
        print(f["finding_id"][:6], f["signal"], f["procedure_code"], f["payer_group"], f["work_state"], f["state_rule"], f["status"], f["stale"], f["category"], f["actionable"],
              f["shortfall_cents"], f["appeal_deadline"], f["longer_until"], "|", f["title"])


def worked(w):
    """What people did: one denial sent, one paid back, one let go, and an expired one Started once its longer window was checked."""
    got = {(f["patient_control_number"], f["signal"]): f["finding_id"] for f in w.items()}
    for i, status, more in ((1650, "appealed", {}), (1651, "resolved", {"recovered_cents": 12000}), (1652, "dismissed", {})):
        fid = next(v for (p, s), v in got.items() if p == f"CB{i:07d}C017")
        actions.apply(w.conn, dict({"kind": "status", "finding_id": fid, "status": status, "actor": "Biller Test",
                                    "at": "2026-12-22T15:00:00+00:00"}, **more))
    w.conn.commit()
