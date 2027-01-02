"""What else was done for a patient around a service a payer refused: every procedure on every claim on file, answered or only
sent (the read of the billers' list against its raw rows, 24 Dec 2026).

A payer refuses a service for what it holds on the patient, not on the claim alone: a visit with modifier 57 is right when the
90-day surgery is on another bill, or the next day; a procedure refused as part of a follow-up period points at a surgery of the
weeks before; two biopsies are proved by the two specimens the laboratory read. A rule that reads the refused claim alone calls
a right modifier wrong and says no surgery is on file.

Rules only. Read once a run, for the patients of the refused claims alone (Days): the answers from the lines the detector holds,
the claims as sent (837) where no answer to them is on file.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Iterable, Mapping

# the refusals whose answer lies in the patient's other procedures: bundled, a follow-up period, a duplicate, a modifier missing
# or wrong, no primary service, a strap put on with a surgery; a wound's care refused over the clinician (stakes.paid_near)
CARCS = frozenset({"97", "B10", "236", "234", "231", "M15", "B20", "18", "B13", "4", "16", "B15", "107", "96", "B7"})
RARCS = frozenset({"M144", "N525", "M86"})
PATHOLOGY = frozenset({"88300", "88302", "88304", "88305", "88307", "88309"})
SENT = "sent"                   # a procedure on a claim as sent: no answer to it is on file


def _norm(v: Any) -> str:
    return "".join(ch for ch in str(v or "").upper() if ch.isalnum())


def _day(v: Any) -> str:
    """A date as YYYYMMDD or YYYY-MM-DD, as YYYY-MM-DD ('' for none)."""
    s = "".join(ch for ch in str(v or "") if ch.isdigit())[:8]
    return f"{s[:4]}-{s[4:6]}-{s[6:]}" if len(s) == 8 else ""


def days_between(a: Any, b: Any) -> int | None:
    """Whole days from a to b, None where one is no date."""
    from .detect import _days_between
    return _days_between(_day(a), _day(b))


class Days:
    """The procedures of the patients of the refused claims, on every claim on file."""

    def __init__(self, det: Any) -> None:
        self.det = det
        self._ident: dict[str, tuple] = {}          # claim key -> (member core, last, first)
        self._core: dict[tuple, list] = defaultdict(list)       # (member core, first) -> claim keys
        self._name: dict[tuple, list] = defaultdict(list)       # (last, first) -> claim keys
        self._sent: dict[tuple, list] = defaultdict(list)       # (member core, first name's key or None) -> 837 rows
        self._first: dict[str, Any] = {}            # claim key -> its first name's key (the store's salt), as an 837 keeps it
        self._written: dict[str, str | None] = {}
        self._rows: dict[str, list] = {}
        self._read()

    # -- the index
    def _wanted(self) -> set[str]:
        from . import new_patient
        det, out = self.det, set()
        for l in det.lines:
            if l.get("claim_status_code") != "22" and new_patient.wanted(det, l):
                out.add(l["claim_key"])         # a new-patient visit: whether the patient was seen in the three years before
                continue
            if (l.get("paid_cents") or 0) or (l.get("allowed_cents") or 0) or l.get("claim_status_code") == "22" or l["claim_key"] in out:
                continue
            if any(rc in CARCS and a for g, rc, a in det.adj.get(l["line_key"], ()) if g != "PR") or RARCS & set(det.rem.get(l["line_key"], ())):
                out.add(l["claim_key"])
        return out

    def _read(self) -> None:
        from .codes import member_core, member_written
        c, want = self.det.conn, self._wanted()
        if not want:
            return
        rows = c.execute("SELECT claim_key, patient_id, patient_last, patient_first FROM claims").fetchall()
        firsts = {_norm(r[3]) for r in rows if r[0] in want} - {""}
        cores: set[str] = set()
        for ck, pid, last, first in rows:
            f = _norm(first)
            if f not in firsts:
                continue
            core = member_core(pid) or ""
            self._ident[ck] = (core, _norm(last), f)
            if core:
                self._core[(core, f)].append(ck)
                if ck in want:
                    cores.add(core)
                    self._written[ck] = member_written(pid)
            if _norm(last):
                self._name[(_norm(last), f)].append(ck)
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not cores or {"claims_837", "lines_837"} - tables:
            return
        from . import ema_reports as er
        er.register_functions(c, create=False)          # rw_name_key with the store's salt (None where it has none)
        keys = sorted(want)
        for i in range(0, len(keys), 500):
            part = keys[i:i + 500]
            self._first.update(c.execute(f"SELECT claim_key, rw_name_key(NULL, patient_first) FROM claims WHERE claim_key IN "
                                         f"({','.join('?' * len(part))})", part).fetchall())
        has_first = "first_key" in {r[1] for r in c.execute("PRAGMA table_info(claims_837)")}
        for key, pcn, sub, made, day, npi, pos, fk in c.execute(
                f"""SELECT claim_837_key, patient_control_number, subscriber_id, bht_created, service_date, rendering_npi,
                           TRIM(place_of_service), {'first_key' if has_first else 'NULL'}
                    FROM claims_837 WHERE subscriber_id IS NOT NULL AND patient_control_number IS NOT NULL"""):
            core = member_core(sub)
            if core in cores:
                self._sent[core].append((pcn, _day(made), key, member_written(sub), fk, day, npi, pos))

    # -- one patient
    def _claims(self, ck: str) -> list[str]:
        """The patient's claims on file: the same member number (its core) and first name, or the same whole name under one
        member number written with a person code (Detector._day_person)."""
        me = self._ident.get(ck)
        if me is None:
            return [ck]
        got = dict.fromkeys([ck] + (self._core.get((me[0], me[2])) or [] if me[0] else []))
        for x in self._name.get((me[1], me[2]), ()) if me[1] else ():
            if x not in got and self.det._day_person(me, self._ident[x]):
                got[x] = None
        return list(got)

    def rows(self, ck: str | None) -> list[dict]:
        """The patient's lines on every claim, {'code', 'date', 'mods', 'units', 'npi', 'bill', 'claim' (the claim id), 'claim_key',
        'line_key' (None for one only sent), 'status' ('allowed', 'refused' or 'sent'), 'charge'}: each answer's lines, and of a
        claim as sent (its newest send) the codes no answer to that bill holds."""
        if not ck:
            return []
        if ck in self._rows:
            return self._rows[ck]
        from .detect import bill_of
        det, out, answered = self.det, [], set()
        claims = self._claims(ck)
        for x in claims:
            for l in det.lines_by_claim.get(x, ()):
                code = l.get("procedure_code")
                if not code or l.get("claim_status_code") == "22" or x in det.void_claims:
                    continue
                bill, day = bill_of(l.get("patient_control_number")), _day(l.get("service_date"))
                answered |= {(bill, code, day), (bill, l.get("original_procedure_code"), day)}
                ok = ((l.get("allowed_cents") or 0) > 0 or (l.get("paid_cents") or 0) > 0) and not det._gone(l)
                out.append({"code": code, "date": day, "mods": list(l.get("modifiers_list") or ()), "units": det.billed_units_of(l),
                            "npi": l.get("rendering_provider_npi"), "bill": bill, "claim": l.get("patient_control_number"), "claim_key": x,
                            "line_key": l["line_key"], "status": "allowed" if ok else "refused", "charge": l.get("charge_cents") or 0})
        out += self._only_sent(ck, answered)
        for x in claims if len(claims) < 200 else [ck]:
            self._rows[x] = out         # (one list for the patient: every refused claim of theirs reads the same)
        return out

    def _only_sent(self, ck: str, answered: set) -> list[dict]:
        from .detect import bill_of
        me, mine, written = self._ident.get(ck), self._first.get(ck), self._written.get(ck)
        newest: dict[str, tuple] = {}
        for x in self._sent.get(me[0], ()) if me and me[0] else ():
            pcn, made, key, sub, fk = x[:5]
            # another first name under the number is a family member; with no first name on it, only the number as written says
            # whose claim it is (Detector._billed_same_day)
            if (fk != mine) if fk is not None and mine is not None else sub != written:
                continue
            b = bill_of(pcn)
            if b not in newest or (made, key) > newest[b][1:3]:
                newest[b] = x
        out = []
        for b, (pcn, _made, key, _sub, _fk, whole_day, npi, pos) in newest.items():
            for code, mods, units, day, own_npi, charge in self.det.conn.execute(
                    "SELECT procedure_code, modifiers, units, service_date, rendering_npi, charge_cents FROM lines_837 "
                    "WHERE patient_control_number = ? AND claim_837_key = ? ORDER BY line_seq", (pcn, key)):
                at = _day(day or whole_day)
                if code and (charge or 0) > 0 and (b, code, at) not in answered:
                    out.append({"code": code, "date": at, "mods": [m.strip() for m in str(mods or "").split(",") if m.strip()],
                                "units": abs(units or 0) or 1, "npi": own_npi or npi, "bill": b, "claim": pcn, "claim_key": None,
                                "line_key": None, "status": SENT, "charge": charge or 0})
        return out


def of(det: Any) -> Days:
    got = det.__dict__.get("_patient_days")
    if got is None:
        got = det._patient_days = Days(det)
    return got


# ------------------------------------------------------------------------------------------------------- what rules ask
def _others(det: Any, l: Mapping) -> Iterable[dict]:
    return (x for x in of(det).rows(l.get("claim_key")) if x["line_key"] != l.get("line_key") or x["line_key"] is None)


def surgery_before(det: Any, l: Mapping) -> dict | None:
    """The patient's newest earlier surgery whose follow-up period covers the line's day: a procedure with a 10- or 90-day global
    period (codes.GLOBAL_DAYS) done 1 to that many days before, on any claim of the patient: one a payer allowed, else one on a
    claim as sent whose answer is not on file. One a payer refused and never paid is no proof of a follow-up period. {'code',
    'date', 'global_days', 'claim', 'same_bill', 'sent' (True where only the claim as sent shows it)}, or None."""
    from .codes import GLOBAL_DAYS
    from .detect import bill_of
    best: tuple | None = None
    for x in _others(det, l):
        g = GLOBAL_DAYS.get(x["code"])
        if g not in (10, 90) or "26" in x["mods"] or x["status"] == "refused":
            continue
        n = days_between(x["date"], l.get("service_date"))
        if n is None or not 1 <= n <= g:
            continue
        # an allowed one before one only sent; then the newest; then the longer period
        k = (x["status"] == "allowed", x["date"], g, x["code"])
        if best is None or k > best[0]:
            best = (k, x)
    if best is None:
        return None
    x = best[1]
    return {"code": x["code"], "date": x["date"], "global_days": GLOBAL_DAYS[x["code"]], "claim": x["claim"],
            "same_bill": x["bill"] == bill_of(l.get("patient_control_number")), "sent": x["status"] == SENT}


def procedures(det: Any, l: Mapping, first: int = 0, last: int = 0) -> list[dict]:
    """The patient's other procedures with a global period (0, 10 or 90 days) from `first` to `last` days after the line's day, on
    any claim, answered (whatever the answer: it was done) or only sent: each code of a day once, the longest period first."""
    from .codes import EM_CODES, GLOBAL_DAYS
    got: dict[tuple, dict] = {}
    for x in _others(det, l):
        g, n = GLOBAL_DAYS.get(x["code"]), days_between(l.get("service_date"), x["date"])
        if g in (0, 10, 90) and x["code"] not in EM_CODES and "26" not in x["mods"] and n is not None and first <= n <= last:
            k = (x["code"], x["date"])
            if k not in got or (got[k]["status"] != "allowed" and x["status"] == "allowed"):
                got[k] = dict(x, global_days=g, days_after=n)
    return sorted(got.values(), key=lambda x: (-x["global_days"], x["days_after"], x["code"]))


def specimens_read(det: Any, l: Mapping) -> dict | None:
    """The skin specimens the pathology of the line's day read, on any claim of the patient: {'units', 'codes'}, or None. The
    technical and the professional part of one reading are one specimen; a claim answered twice is one claim."""
    per: dict[tuple, dict] = defaultdict(lambda: defaultdict(float))
    for x in of(det).rows(l.get("claim_key")):
        if x["code"] in PATHOLOGY and x["date"] == _day(l.get("service_date")):
            part = "26" if "26" in x["mods"] else "TC" if "TC" in x["mods"] else ""
            per[(x["code"], part)][(x["bill"], x["claim_key"])] += x["units"]
    units: dict[str, float] = defaultdict(float)
    for code in {k[0] for k in per}:
        by = {}
        for part in ("", "26", "TC"):
            bills: dict[str, float] = {}
            for (bill, _ck), n in per.get((code, part), {}).items():
                bills[bill] = max(bills.get(bill, 0), n)
            by[part] = sum(bills.values())
        units[code] = by[""] + max(by["26"], by["TC"])
    n = sum(units.values())
    return {"units": int(n) if n == int(n) else n, "codes": sorted(units)} if n else None
