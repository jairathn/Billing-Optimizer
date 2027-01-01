"""
What a plan pays for a surgery it has paid in full too seldom to show a price of its own (1 Jan 2027).

Medicare, and a Medicare Advantage plan that prices by it, allow one share of Medicare's published fee on every service: on three years of one practice's
remittances each of the three large plans allowed its own share, to the cent, on two thirds to nine tenths of its single lines, and at a surgery center on nearly
all. So the price of a skin graft the plan has paid once is known too. Without it such a graft had no price when the day's procedures were ranked
(detect._rank_day), and a day on which the plan paid the office's Mohs in full and the surgery center's dearer repair at half looked right.

The share is learned from the plan's own lines, once a run, apart for each year, kind of clinician and setting: a plan can price the two settings by two
states' schedules. A plan whose lines do not agree on one has none, and nothing here speaks for it. It is used for the procedures the multiple-procedure
rule cuts, only to rank a day and to size its dearest procedure; where the plan's own payments show a price, that price stands.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any, Mapping, NamedTuple

from .codes import ADD_ON_CODES
from .mpfs import medicare_amount

KEY = "fee_share"                       # the evidence of an item whose price is read this way
KINDS = ("medicare", "medicare_advantage")
FIRST = ("1", "19")                     # answers of a first payer
LINES, CODES, MOST = 10, 5, 0.6         # the lines allowed exactly the share, the codes among them, and its part of all the lines, that prove it
DEAR = 4000                             # cents: a cent of rounding does not blur the share of a fee this high
NEAR = 2                                # cents: an amount is the price, or half of it


class Share(NamedTuple):
    part: float                         # of Medicare's fee
    state: str                          # whose fee schedule
    n: int                              # the lines allowed exactly that, or half of it as a later procedure of the day
    of: int                             # all of them


def _learned(det: Any) -> dict[tuple, Share]:
    from .detect import STATE_NAMES, component_of, is_surgical
    rows: dict[tuple, list] = defaultdict(list)
    for l in det.lines:
        allowed = l.get("allowed_cents") or 0
        if allowed <= 0 or l.get("claim_status_code") not in FIRST or l.get("provider_tier") not in ("physician", "nonphysician") or l.get("pricing_mod") \
                or l.get("paid_units") not in (None, 1, 1.0) or (l.get("surg_rank") or 0) > 1 or det._rate_kind(l) not in KINDS \
                or component_of(l.get("modifiers_list")):
            continue
        code, year, there = l.get("procedure_code") or "", str(l.get("year") or ""), l.get("pos_class") == "facility"
        fees = {st: fee for st in STATE_NAMES if (fee := medicare_amount(year, st, code, facility=there))}
        if fees:
            rows[det._base(l), year, l["provider_tier"], there].append((allowed, fees, code, is_surgical(code) and code not in ADD_ON_CODES))
    out: dict[tuple, Share] = {}
    for key, lines in rows.items():
        best = None
        for st in STATE_NAMES:
            for part, _n in Counter(round(a / f[st], 3) for a, f, _c, _s in lines if f.get(st, 0) >= DEAR).most_common(4):
                full = [c for a, f, c, _s in lines if st in f and abs(a - part * f[st]) <= NEAR]
                half = sum(1 for a, f, _c, s in lines if s and st in f and abs(a - part * f[st] / 2) <= NEAR)
                got = (len(full) + half, len(full), len(set(full)), part, st)
                best = max(best or got, got)
        if best and best[1] >= LINES and best[2] >= CODES and best[0] >= MOST * len(lines):
            out[key] = Share(best[3], best[4], best[0], len(lines))
    return out


def price(det: Any, x: Mapping) -> tuple[int, dict] | None:
    """What line `x`'s plan pays for one of its procedure by its share of Medicare's fee: (cents, what an item says of it), or None. A line its remittance
    places in an office, whose claim was billed from a facility, is priced at the facility unless it was allowed the office's price or half of that."""
    shares = det.__dict__.get("_fee_shares")
    if shares is None:
        shares = det._fee_shares = _learned(det)
    code, year, there = x.get("procedure_code") or "", str(x.get("year") or ""), x.get("pos_class") == "facility"
    both = not there and x.get("patient_control_number") in det._facility_claims()
    got = []
    for at in (True, False) if both else (there,):
        s = shares.get((det._base(x), year, x.get("provider_tier"), at))
        fee = medicare_amount(year, s.state, code, facility=at) if s else None
        if fee:
            got.append((int(s.part * fee + 0.5), {"percent": round(s.part * 100, 1), "state": s.state, "fee_cents": fee, "year": year, "n": s.n, "of": s.of,
                                                  "setting": "facility" if at else "office"}))
    allowed = x.get("allowed_cents") or 0
    return next((g for g in got if any(abs(allowed - g[0] * p) <= NEAR for p in (1, 0.5))), got[0] if got else None)


def basis(said: Mapping, code: str, who: str) -> str:
    """Where the price comes from, for an item's evidence."""
    from .detect import STATE_NAMES
    return (f"{_percent(said)} of Medicare's {said['year']} fee in {STATE_NAMES[said['state']]} for {code} in its setting ({said['setting']}): what {who} allowed "
            f"on {said['n']:,} of {said['of']:,} lines that year")


def _percent(said: Mapping) -> str:
    return f"{said['percent']:g}%"


def page_words(ev: Mapping, code: Any, who: str, usd: Any) -> str:
    """The sentence a page adds to such a price, or ''."""
    said = ev.get(KEY)
    if not isinstance(said, dict):
        return ""
    there = " at a surgery center or hospital" if said["setting"] == "facility" else " in the office"
    return (f" {who} has seldom paid {code} in full, so this price is read from Medicare's fee: in {said['year']} it allowed {_percent(said)} of that fee, or half of "
            f"it for a day's later procedure, on {said['n']:,} of its {said['of']:,} payments for one service{there}. Medicare's fee for {code} is "
            f"{usd(said['fee_cents'])}.")


def letter_words(ev: Mapping, money: Any) -> str | None:
    """How a letter to the payer says where such a price comes from, in place of its other payments for the code (appeals.usual_words)."""
    said = (ev or {}).get(KEY)
    if not isinstance(said, dict):
        return None
    there = "a facility" if said["setting"] == "facility" else "the office"
    return (f"{_percent(said)} of the Medicare fee of {money(said['fee_cents'])}, the share the plan allowed, in full or halved for a later procedure of the day, "
            f"on {said['n']:,} of its {said['of']:,} payments to this practice in {said['year']} for one service done in {there}")


def candidate(det: Any, l: dict, code: str, allowed: int, rate: int | None, r: Mapping | None, carc: str | None, rarc: str | None,
              to_pt: dict | None) -> tuple | None:
    """A procedure the plan allowed exactly half of its price, where its own payments do not show that price: to be read with its day
    (detect._settle_mppr_candidates), as (line, price, basis, its item, no rate record). None for any other line, and for one ranked after a dearer procedure
    of its own claim."""
    from .detect import FULL_SHARE, _on_pt_words, _usd, is_surgical, short_enough
    if not is_surgical(code) or code in ADD_ON_CODES:
        return None
    if rate and r and r["share"] >= FULL_SHARE and not r.get("later_year") and not r.get("plan_unknown") and det._backed(r) and short_enough(rate - allowed, rate):
        return None                     # (its own price shows it short)
    got = price(det, l)
    if got is None or abs(allowed - got[0] * det.mppr_pct({"payer_group": det._base(l), "surg_rank": 2})[0]) > NEAR:
        return None
    before = [x for x in det.lines_by_claim.get(l["claim_key"]) or [] if 0 < (x.get("surg_rank") or 0) < (l.get("surg_rank") or 1)]
    if any(det._procedure_worth(x)[0] >= got[0] for x in before):
        return None
    who = det._plan_label(l, "short") or l["payer_group"]
    why = basis(got[1], code, who)
    ev = {"basis": why, KEY: got[1], "rank": l.get("surg_rank") or 0, **({"to_patient": to_pt} if to_pt else {})}
    return l, got[0], why, ("UNDERPAID_VS_OWN_RATE", "underpayment", "medium", "appeal",
                            f"{code} allowed {_usd(allowed)} vs usual {_usd(got[0])} ({who}){_on_pt_words(to_pt)}", l, got[0], got[0] - allowed, carc, rarc, ev), None


def another_in_ema(det: Any, l: Mapping) -> bool:
    """Whether EMA holds another procedure of the patient's day, on another visit, that the rule can cut: with no answer and no claim of it on file, it can be
    the one the payer paid as the first."""
    from .detect import bill_of, is_surgical
    if not det.conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'ema_lines'").fetchone():
        return False
    codes = det.conn.execute("""SELECT DISTINCT o.cpt FROM ema_lines m JOIN ema_lines o ON o.person = m.person AND o.svc = m.svc AND o.link <> m.link
                                WHERE m.bill = ? AND m.svc = ? AND COALESCE(o.facility, 0) = 0 AND COALESCE(o.status_class, '') <> 'void'""",
                             (bill_of(l.get("patient_control_number")), l.get("service_date"))).fetchall()
    return any(is_surgical(c) and c not in ADD_ON_CODES for (c,) in codes)
