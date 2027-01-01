"""A drug the practice billed at a token charge on some doses, and at its price on others (the owner's question of 25 Dec 2026).

A cent a unit, or a dollar for the line, is how a drug the practice did not buy goes on a claim beside its injection: the maker gave
it free, or the patient's pharmacy supplied it. The payer pays the few cents, nothing is short and nothing is refused, so no rule that
reads the payer's answer can list such a line. Where the practice did buy the drug, the same line lost its whole price. The one sign
is the practice's own billing: the same code went out at its price on other doses, and an insurer paid it.

A remittance cannot say which of the two it was, so nothing here is a biller's item and nothing here is called lost. The owner is asked,
per drug and payer group: the doses at the token charge, what a dose is paid at its price (the practice's own payments, the insurer's part
and what is left to the second payer or the patient), the claims that can still be corrected, each with its last day, and what makes the
token charge right. A drug that is always billed at the token charge raises nothing.

There are two such questions, because the practice's own billing tells two kinds of patient apart (31 Dec 2026: 14 of 15 open doses were of
patients who had not had the drug at its price for years, or never, and the question called all of them money):
- the same patient had the drug at its price within a year of this dose (NEAR_DAYS), or this very dose went out again at the price. A slip is
  likely, and the item counts what those doses would bring. A person's answer is said of the doses it listed: the next one is asked about on
  its own.
- the patient did not, as far as the files go: most likely a drug the practice did not buy. The item counts no money, its words say what the
  doses would bring if it did, and its id is the drug and the payer group, so a person's answer ("we never buy it", Let go) holds for every
  dose to come of such patients.
What a person marked Paid, Sent or Lost is said of the doses it listed, in both, and says that the practice bought them: their dollars count then.
A dose a person's answer lists stays with that answer, whatever its patient got since. The dollars are on the owner's own line and in no total of
money to get back, closing soon or lost (category 'info').

A dose is measured by the doses paid at the price in its own calendar quarter, or the nearest one that has some: Medicare sets a drug's limit
anew each quarter, and the practice's price moves with it (the middle of three years was named as the price to bill, 10% too high).

A dose stays in the question until it is settled. Sent again at its price, it waits for the payer's answer; answered at its price and paid,
it leaves; refused at its price, it leaves only where that refusal has an item of its own. A dose the practice corrected DOWN to the token
charge is not asked about, and says nothing of the price.

Rules only. This file holds the whole of it: what a token charge is (token, Scale), the doses, their price and their last days
(raise_questions, one of the last steps of detect's run), and every word a person reads about them (title, step).
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from functools import lru_cache
from typing import Any, Iterable, Mapping, NamedTuple

SIGNAL = "DRUG_TOKEN_CHARGE"
LINE_CENTS = 100            # a dollar for the line, or a cent for each unit: the two ways a drug nobody bought is put on a claim
SMALL_SHARE = 10            # ... and a tenth of the practice's usual charge for a unit at most: a cheap drug's own price is no token
NO_RULE_DAYS = 365          # a payer whose limit only its contract gives: the claims of the last year are listed, with no day
NEAR_DAYS = 365             # a dose at the price further than a year from another says little of that one: a pharmacy's supply or the maker's free one is
#                             arranged for about a year at a time, and a drug bought once with every dose since at a dollar is no slip
CLAIM_ROWS = 200            # the claims an item names
NO_ANSWER = ("22", "25")    # a reversal takes an answer back, a predetermination is none
FIRST = ("1", "19", "4")    # a first payer's own answer, before any other kind of one
WORKED = ("resolved", "appealed", "lost")       # said of the doses a question listed, never of those to come (Let go is, but for SAME)
LET_GO = "dismissed"
SAME = "the same patient at the price"          # in the id of the question about doses whose patients had the drug at its price too
SHARE = ("1", "2", "3")     # what a first payer leaves to the second one or the patient: the deductible, the coinsurance, the copay
QUARTERS = ("January to March", "April to June", "July to September", "October to December")
SETTLED = "drug_token_settled"      # the counter of a question no dose is left for: each was corrected, or is asked about in the other question, or no
#                                     price is on file any more
PAST = "drug_token_past"            # doses whose question was never asked, because the last day of every one had passed
SECOND_ONLY = "drug_token_second_only"      # doses only a second payer's answer is on file for: nothing says when they close
UNREAD = "drug_token_unread"        # doses whose units nothing on file says, at a charge that could be a token or a small dose's price
WAITING = "drug_token_sent"         # the state rule of a question whose every claim went out again at the price


# ------------------------------------------------------------------------------------------------------- what a token charge is
def token(charge: Any, units: Any) -> bool:
    """A dollar or less for the line, or a cent or less a unit. A line charged nothing says nothing of the drug."""
    cents = int(charge or 0)
    return 0 < cents <= max(LINE_CENTS, float(units or 1))


class Scale(NamedTuple):
    """What a drug's lines at a price say of a charge: the most units a line of it is known to have billed, the middle charge a unit of
    the lines at a price whose units are known (None where none is) and the middle charge of such a line as a whole."""
    most: float
    each: float | None
    dose: int

    def says(self, cents: int, units: float | None) -> bool | None:
        """True for a token charge, False for a price. None where the units are nowhere on file and the charge could be either."""
        flat = token(cents, units or self.most)
        if units:
            return flat and (cents * SMALL_SHARE <= self.dose if self.each is None else cents / units * SMALL_SHARE <= self.each)
        if self.each is not None and cents >= self.each:
            return False
        if flat and cents * SMALL_SHARE <= self.dose:
            return True
        return None if flat and self.each is not None else False


def is_drug(code: Any) -> bool:
    """A J or Q code that stands for a drug: not a cast, a slide or a skin substitute. One that stands for any drug without a code
    of its own (J3490) counts, and its question says to make sure that the paid doses were the same drug."""
    from .answer_steps import DRUG, NO_DRUG
    from .codes import is_skin_substitute_product
    c = str(code or "").strip().upper()
    return bool(DRUG.match(c)) and not NO_DRUG.match(c) and not is_skin_substitute_product(c)


# ----------------------------------------------------------------------------------------------- the drug's lines and their units
def _answered(l: Mapping) -> str:
    return l.get("payment_date") or l.get("txn_payment_date") or ""


def _day(l: Mapping) -> str:
    return l.get("service_date") or l.get("statement_from") or ""


def _bill(pcn: Any, other: Any = "") -> str:
    from .detect import bill_of
    return bill_of(pcn) or str(other or "")


def _middle(xs: list, key: Any) -> Any:
    """The middle one of a list that has some (the lower of two): one that is on file, never an average nobody was paid."""
    return sorted(xs, key=key)[(len(xs) - 1) // 2]


class _Code(NamedTuple):
    """One drug's lines on file, what each billed, and which of them went out at the token charge."""
    lines: list                     # every answer that counts
    units: dict                     # {line key: the units it billed, None where nothing on file says}
    scale: Scale
    token: dict                     # {line key: Scale.says}


def _codes(det: Any) -> dict[str, _Code]:
    """{code: its lines} for each drug that went out both ways, at the token charge and at a price. Read once a run: the payers' usual
    rates leave the token lines out (detect.build_baselines), and the question is raised at the run's end."""
    got = det.__dict__.get("_token_codes")
    if got is not None:
        return got
    void = getattr(det, "void_claims", None) or ()
    drug: dict[Any, bool] = {}
    of: dict[str, list] = defaultdict(list)
    tells = set()                   # the payers whose remittances name the units of a drug: a 1 of any other is written for every drug
    for l in det.lines:
        code = l.get("procedure_code")
        if code not in drug:
            drug[code] = is_drug(code)
        if not drug[code]:
            continue
        if max(abs(l.get("original_units") or 0), abs(l.get("paid_units") or 0)) > 1:
            tells.add(l.get("payer_group"))
        if (l.get("charge_cents") or 0) > 0 and l.get("claim_status_code") not in NO_ANSWER and l["claim_key"] not in void:
            of[code].append(l)
    filed: dict[tuple, float] = {}
    for x in _filed(det):
        k = (x["bill"], x["code"], x["cents"])
        filed[k] = max(filed.get(k, 0), x["units"] or 0)
    out = det.__dict__["_token_codes"] = {}
    for code, lines in of.items():
        units = {l["line_key"]: _units(det, l, filed, tells) for l in lines}
        scale = _scale(lines, units)
        said = {l["line_key"]: scale.says(l["charge_cents"], units[l["line_key"]]) for l in lines} if scale else {}
        if any(said.values()):
            out[code] = _Code(lines, units, scale, said)
    return out


def _units(det: Any, l: dict, filed: Mapping[tuple, float], tells: set) -> float | None:
    """The units a line billed. Some insurers' remittances name none (UMR's), or one for any drug, and 150 units at a cent each would read as
    one unit at a price of $1.50: then the bill's claim file says it for the same code and charge (the most, where two sends differ), or
    EMA's charge. None where nothing does: a 1 counts only from a payer that names more on other lines."""
    n = det.billed_units_of(l)
    if n > 1:
        return float(n)
    cents, code = l["charge_cents"], l["procedure_code"]
    keyed = (getattr(det, "bill_units", None) or {}).get((l.get("patient_control_number"), l.get("service_date"), code)) or {}
    n = max(filed.get((_bill(l.get("patient_control_number")), code, cents), 0), keyed.get(cents) or 0)
    if not n and l.get("payer_group") in tells and 1 in (l.get("original_units"), l.get("paid_units")):
        n = 1
    return float(n) or None


def _scale(lines: list, units: Mapping[str, float | None]) -> Scale | None:
    """What the lines at a price say (Scale); None for a drug that always goes out at the token charge: the practice never buys it."""
    most = max((n or 0 for n in units.values()), default=0) or 1
    real = [l for l in lines if not token(l["charge_cents"], units[l["line_key"]] or most)]
    if not real:
        return None
    each = [l["charge_cents"] / units[l["line_key"]] for l in real if units[l["line_key"]]]
    return Scale(most, _middle(each, float) if each else None, _middle([l["charge_cents"] for l in real], int))


def _filed(det: Any) -> list[dict]:
    """Every drug line of the claim files (837) sent to a first payer, but those of a void: whose bill it is, the patient, the day of the
    service, the charge, the units, and the send with its day. One pass, read once a run."""
    got = det.__dict__.get("_token_filed")
    if got is not None:
        return got
    from .detect import real_day
    out = det.__dict__["_token_filed"] = []
    c = det.conn
    if len(c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name IN ('claims_837', 'lines_837')").fetchall()) < 2:
        return out
    have = {r[1] for r in c.execute("PRAGMA table_info(claims_837)")}
    resp, first, key = (f"c.{k}" if k in have else "NULL" for k in ("payer_resp", "patient_first", "person_key"))
    drug: dict[Any, bool] = {}
    for pcn, code, svc, cents, units, send, made, freq, whose, member, name, person in c.execute(
            f"""SELECT l.patient_control_number, l.procedure_code, l.service_date, l.charge_cents, l.units, l.claim_837_key, c.bht_created,
                       c.frequency_code, {resp}, c.subscriber_id, {first}, {key}
                FROM lines_837 l JOIN claims_837 c ON c.claim_837_key = l.claim_837_key WHERE SUBSTR(l.procedure_code, 1, 1) IN ('J', 'Q')"""):
        if code not in drug:
            drug[code] = is_drug(code)
        if drug[code] and (cents or 0) > 0 and str(freq or "").strip() != "8" and (whose or "P") == "P":
            out.append({"bill": _bill(pcn), "code": code, "day": real_day(svc) or "", "cents": cents, "units": units, "send": send,
                        "made": real_day(made) or "", "who": _person(member, name), "key": None if person is None else ("person", person)})
    return out


def _person(member: Any, first: Any) -> tuple | None:
    """A patient as two claims show the same one: the member id as written and the first name (stakes.patient_claims reads it so)."""
    m = str(member or "").strip()
    return (m, str(first or "").strip().upper()) if m else None


def _names(det: Any, d: Mapping) -> set[tuple]:
    """Every name the files have for a dose's patient: the member numbers with the first name, as each payer's answer writes them (`people`), and
    the keyed name and birth date of its bill's claim file, which stay the same when the patient changes insurers."""
    keys = det.__dict__.get("_token_keys")
    if keys is None:
        keys = det.__dict__["_token_keys"] = defaultdict(set)
        for x in _filed(det):
            keys[x["bill"]] |= {k for k in (x["who"], x["key"]) if k}
    return set(d["people"]).union(*(keys.get(b) or () for b in d["bills"]))


def _priced_days(det: Any, code: str, doses: list[dict]) -> dict[tuple, set[str]]:
    """{a patient, by each name on file: the days on which the drug went out at its price for them}. The last word on a day counts: its newest claim
    file (one no payer has answered yet says so too), or an answer after that. A dose corrected down to the token charge is no day of these."""
    says = _codes(det)[code].scale.says
    last: dict[tuple, tuple] = {}

    def word(names: Iterable[tuple], day: str, *said: Any) -> None:
        for name in names:
            last[(name, day)] = max(last.get((name, day)) or ("",), said)
    for d in doses:
        word(_names(det, d), d["day"], _answered(d["line"]), True, bool(d["real"]))
    sends: dict[tuple, list] = defaultdict(list)
    for x in _filed(det):
        if x["code"] == code:
            sends[(x["made"], x["send"], x["bill"], x["day"])].append(x)
    for (made, _send, _bill_, day), lines in sends.items():
        word({k for x in lines for k in (x["who"], x["key"]) if k}, day, made, False, any(says(x["cents"], x["units"]) is False for x in lines))
    out: dict[tuple, set[str]] = defaultdict(set)
    for (name, day), said in last.items():
        if said[-1]:
            out[name].add(day)
    return out


def _patients(doses: list[dict]) -> list[int | None]:
    """A number for the patient of each dose, in the order the doses are listed: 1 for the first one's, and so on. None where no file names one."""
    people: list[set] = []                  # one set of names for each patient: two sets that a later dose's names join are one patient
    for d in doses:
        people = [p for p in people if not p & d["names"]] + [set(d["names"]).union(*(p for p in people if p & d["names"]))]
    number: dict[int, int] = {}
    out: list[int | None] = []
    for d in doses:
        at = next((i for i, p in enumerate(people) if p & d["names"]), None)
        out.append(None if at is None else number.setdefault(at, len(number) + 1))
    return out


def token_lines(det: Any) -> set[str]:
    """The lines at a token charge of the drugs that have a price too: what a payer paid on one is no rate of the drug's."""
    return {k for c in _codes(det).values() for k, small in c.token.items() if small}


# ------------------------------------------------------------------------------------------------------- the doses and the price
def _doses(det: Any, c: _Code) -> list[dict]:
    """One drug's doses: what a patient got on one day, whichever bill it went out on and whichever payer answered: {'day', 'lines', 'bills',
    'people'}. Two bills of a patient's day are two doses only where the same payer's money stands on both, both at the token charge or both at a
    price: a bill at the token charge beside one at the price is the dose entered again."""
    copies = getattr(det, "answer_copies", None) or ()
    by_bill: dict[tuple, list] = defaultdict(list)
    for l in c.lines:
        if l["line_key"] not in copies:
            by_bill[(_bill(l.get("patient_control_number"), l["claim_key"]), _day(l))].append(l)
    keys = sorted({l["claim_key"] for lines in by_bill.values() for l in lines})
    who: dict[str, tuple] = {}
    for i in range(0, len(keys), 500):
        part = keys[i:i + 500]
        for ck, member, first in det.conn.execute(
                f"SELECT claim_key, patient_id, patient_first FROM claims WHERE claim_key IN ({','.join('?' * len(part))})", part):
            if _person(member, first):
                who[ck] = _person(member, first)
    at: dict[tuple, list] = defaultdict(list)       # (patient, day) -> the doses of that day
    out = []
    for (bill, day), lines in sorted(by_bill.items(), key=lambda x: (min(map(_answered, x[1])), x[0])):
        people = {who[l["claim_key"]] for l in lines if l["claim_key"] in who}
        paid = {(l.get("payer_group"), c.token[l["line_key"]]) for l in lines if det.standing.get(l["line_key"])}
        d = next((d for p in sorted(people) for d in at[(p, day)] if not d["paid_by"] & paid), None)
        if d is None:
            d = {"day": day, "lines": [], "bills": set(), "people": set(), "paid_by": set()}
            out.append(d)
        for p in people - d["people"]:
            at[(p, day)].append(d)
        d["lines"] += lines
        d["bills"].add(bill)
        d["people"] |= people
        d["paid_by"] |= paid
    return out


class _Drug(NamedTuple):
    """One drug as the run reads it: its lines, the doses a first payer answered, those only a second payer did, and the doses paid at a price."""
    c: _Code
    doses: list[dict]
    second_only: int
    pool: list[dict]


def _drugs(det: Any) -> dict[str, _Drug]:
    """{code: _Drug}, read once a run. A dose is read by the first payer's newest answer ('line'): its lines at a price ('real') and those at the
    token charge ('small')."""
    got = det.__dict__.get("_token_drugs")
    if got is not None:
        return got
    from .states import SECOND_STATUS
    out = det.__dict__["_token_drugs"] = {}
    for code, c in _codes(det).items():
        mine, pool, second_only = [], [], 0
        for d in _doses(det, c):
            # a supplement that answers as a first payer does, with status 1, says by its reason 23 that another paid first. One that does not say
            # so is the second payer all the same wherever a plan of another kind answered the dose: a supplement never pays first
            others = any(l.get("payer_kind") != "supplement" for l in d["lines"])
            d["first"] = first = [l for l in d["lines"] if l.get("claim_status_code") not in SECOND_STATUS and not det._after_other_payer(l)
                                  and not (others and l.get("payer_kind") == "supplement")]
            if not first:
                second_only += all(c.token[l["line_key"]] for l in d["lines"])
                continue
            m = d["line"] = _newest(det, c, first)
            answer = [l for l in first if l["claim_key"] == m["claim_key"]]
            d["real"] = [l for l in answer if c.token[l["line_key"]] is False]
            # (the part thrown away, on a line of its own beside the dose at its price, is no dose)
            d["small"] = [l for l in answer if c.token[l["line_key"]] and not (d["real"] and "JW" in (l.get("modifiers_list") or ()))]
            d["paid"] = _paid_at_price(det, c, d)
            pool += [d["paid"]] if d["paid"] else []
            mine.append(d)
        out[code] = _Drug(c, mine, second_only, pool)
    return out


def corrected(det: Any, l: Mapping) -> tuple[int, str, list[str]] | None:
    """What a claim at a drug's price is worth where its dose went out at the token charge before: (what a dose is paid at this payer less what was
    paid on the first claim, the basis in words, the first claim's lines). None for any other line, and once the dose is paid at its price. The
    cents of the first claim are no payment of this one: a refused correction read as paid by them would close (the review of 25 Dec 2026)."""
    code, key = l.get("procedure_code"), l.get("line_key")
    c = _codes(det).get(code)
    if not c or c.token.get(key) is not False or not _drugs(det)[code].pool:
        return None
    drug = _drugs(det)[code]
    d = next((d for d in drug.doses if any(x["line_key"] == key for x in d["lines"])), None)
    first = [x for x in d["lines"] if c.token[x["line_key"]] and x["claim_key"] != l["claim_key"] and _answered(x) <= _answered(l)] \
        if d and not d["paid"] else []
    if not first:
        return None
    group = l.get("payer_group") or ""
    p = _price(drug.pool, group, _total([x for x in d["lines"] if x["claim_key"] == l["claim_key"] and c.token[x["line_key"]] is False], c.units),
               _quarter(d["day"]))
    paid = sum(det.standing.get(x["line_key"]) or 0 for x in first)
    return (max(p["paid"] - paid, 0), "what a dose is paid: " + _measure(p["of"], p["whose"] == "payer", p["same_size"], group or "the payer", p["day"]),
            [x["line_key"] for x in first])


def _measure(paid: int, own: bool, same_size: bool, group: str, day: str = "") -> str:
    """What the price rests on, in words: how many paid doses, of which months (`day`: that of one of them), by which payer."""
    q = _quarter(day)
    when = f" of {QUARTERS[q % 4]} {q // 4}" if q is not None else ""
    return ((f"the middle of {_n(paid, 'paid dose')}{when}" if paid > 1 else f"the one paid dose{when}") + ("" if same_size else ", reckoned by the units given")
            + ("" if own else f", all by other payers: {group} has paid none at the price yet"))


def _sent(det: Any) -> dict[tuple, dict]:
    """{(code, a bill or a patient, day of service): {(the day it was sent, the send): its lines of the drug}}, from the claim files."""
    out: dict[tuple, dict] = defaultdict(dict)
    for x in _filed(det):
        for k in filter(None, (x["bill"], x["who"])):
            out[(x["code"], k, x["day"])].setdefault((x["made"], x["send"]), []).append(x)
    return out


def _by_payer(det: Any) -> tuple[dict[tuple[str, str], list[dict]], Counter]:
    """({(code, payer group): its doses to ask about}, {(code, payer group): the doses corrected down to the token charge}), for the drugs
    paid at their price on some dose. A dose has its claim, its day, what it was paid, its price at that payer and the practice's own to bill, both of
    its time, its patient's names and other days at the price ('others'), its last day and where it stands (_stands). 'slip': the practice's own
    billing says that it bought the drug, on one of those days within a year of this one (NEAR_DAYS) or on this dose itself (a part of it, or its
    newest claim, at the price). One whose claim at the price was refused is asked about only where no item of another rule holds that refusal."""
    from .detect import _days_between
    held = {f.get("line_key") or f.get("claim_key") for f in det.findings.values()
            if f.get("signal") != SIGNAL and f.get("category") != "info" and (f.get("line_key") or f.get("shortfall_cents"))}
    sent = _sent(det)
    out: dict[tuple[str, str], list[dict]] = defaultdict(list)
    down: Counter = Counter()
    for code, (c, doses, second_only, pool) in _drugs(det).items():
        det.ema_counts[SECOND_ONLY] += second_only
        priced = _priced_days(det, code, doses)
        found: dict[tuple, tuple[dict, dict]] = {}          # (a common injection goes out thousands of times: each price is looked for once)
        for d in doses:
            group = d["line"].get("payer_group") or ""
            stand = _stands(det, c, d, sent, code)
            down[(code, group)] += stand == "down"
            det.ema_counts[UNREAD] += not d["real"] and not d["small"]
            if not pool or stand not in ("asked", "refused") or stand == "refused" and d["answer"] & held:
                continue
            units = _total(d["small"] or d["real"], c.units)
            at = (group, units, _quarter(d["day"]))
            if at not in found:
                found[at] = (_price(pool, *at), _to_bill(pool, *at))
            names = _names(det, d)
            others = sorted({day for name in names for day in priced.get(name) or ()} - {d["day"]})
            out[(code, group)].append(dict(
                d, claim=d["line"].get("patient_control_number"), units=units, price=found[at][0], bill=found[at][1], names=names, others=others,
                slip=bool(any(abs(_days_between(d["day"], x) or 0) <= NEAR_DAYS for x in others) or d["real"] or d["again"]),
                got=sum(det.standing.get(l["line_key"]) or 0 for l in d["lines"] if c.token[l["line_key"]]),
                charge=sum(l["charge_cents"] for l in d["small"]), **_last_day(det, d["first"], d["line"])))
    return out, down


def _worth(d: Mapping) -> int:
    """What a dose would bring at the price, less what was paid on it at the token charge."""
    return max(d["price"]["paid"] - d["got"], 0)


def _newest(det: Any, c: _Code, first: list[dict]) -> dict:
    """The line of the first payer's newest answer: one it processed as the first payer before any other kind; of one day's answers the one
    whose payment stands, then the one at a price."""
    return max(first, key=lambda l: (l.get("claim_status_code") in FIRST, _answered(l), (det.standing.get(l["line_key"]) or 0) > 0,
                                     c.token[l["line_key"]] is False, l["line_key"]))


def _total(lines: Iterable[Mapping], units: Mapping[str, float | None]) -> float | None:
    got = [units[l["line_key"]] for l in lines]
    return sum(got) if got and all(got) else None


def _paid_at_price(det: Any, c: _Code, d: dict) -> dict | None:
    """What the dose brought on its lines at a price: the first payer's payment and what the others paid, or, where no answer of theirs is on file, what
    the first one left to them or the patient ('second_left': many second payers' remittances never reach the files, and the share is owed all the
    same). None where the newest answer has no such line, or where the first payer's payment does not stand: what a second payer paid alone is a part
    of a price."""
    if not d["real"]:
        return None
    own = {l["line_key"] for l in d["first"]}
    mine, rest = [], []
    for l in d["lines"]:
        if c.token[l["line_key"]] is False:
            (mine if l["line_key"] in own else rest).append(l)
    first, second = (sum(det.standing.get(l["line_key"]) or 0 for l in part) for part in (mine, rest))
    if first + second <= 0 or (first <= 0 and any((l.get("paid_cents") or 0) > 0 for l in mine)):
        return None
    left = 0 if rest else sum(cents for l in mine if (det.standing.get(l["line_key"]) or 0) > 0 for group, carc, cents in det.adj.get(l["line_key"], ())
                              if group == "PR" and carc in SHARE and cents > 0)
    return {"group": d["line"].get("payer_group") or "", "units": _total(d["real"], c.units), "paid": first + second + left, "first_cents": first,
            "second_cents": second + left, "second_left": left > 0, "day": d["day"], "charge": sum(l["charge_cents"] for l in d["real"]),
            "claim": d["line"].get("patient_control_number")}


def _stands(det: Any, c: _Code, d: dict, sent: Mapping, code: str) -> str:
    """Where a dose stands: '' where there is nothing to ask (never at the token charge, or answered at its price and settled there), 'down' where
    the practice corrected it down to the token charge, 'refused' where its claim at the price was, else 'asked'. What the question says of it is kept
    on the dose: 'sent' (the day its newest claim went out at the price, the day the answer is due, whether that day has passed), 'refused' (why the
    payer paid nothing, on which day, whether that was the claim at the price) with 'answer' (the keys of that refusal)."""
    from .detect import real_day
    small, real = d["small"], d["real"]
    sends = sorted({k: lines for who in (*d["bills"], *d["people"]) for k, lines in sent.get((code, who, real_day(d["day"]) or ""), {}).items()}.items())
    says = [[c.scale.says(x["cents"], x["units"]) for x in lines] for _k, lines in sends]
    was_small = any(c.token[l["line_key"]] and "JW" not in (l.get("modifiers_list") or ()) for l in d["lines"])
    priced = [_answered(l) for l in d["first"] if c.token[l["line_key"]] is False]
    d["again"] = again = bool(says and False in says[-1] and (was_small or small) and max(priced, default="") < sends[-1][0][0])
    if again and not says[-1].count(True):
        made = sends[-1][0][0]
        got = [x for b in d["bills"] | {x["bill"] for x in sends[-1][1]} for x in _whole(det).get(b, ()) if x[0] >= made]
        if got:
            day, claim, code, remarks = max(got)
            d["refused"], d["answer"] = (code, remarks, day, True), {claim}
            return "refused"
        d["sent"] = (made, *_due(det, d["line"].get("payer_group"), made))
        return "asked"
    if again:
        d["small"] = small[-says[-1].count(True):] or small         # corrected in part: the lines still at the token charge
        return "asked"
    if small:
        if not real and (priced or any(False in s for s in says[:-1])):
            return "down"
        d["refused"] = _refusal(det, small)
        return "asked"
    if not real or d["paid"] or not was_small:
        return ""
    # it went out at the token charge, then at the price, and nothing stands of what the payer paid for that
    d["refused"], d["answer"] = _refusal(det, real, True), {k for l in real for k in (l["line_key"], l["claim_key"])}
    return "refused" if d["refused"] else ""


def _refusal(det: Any, lines: list[dict], at_price: bool = False) -> tuple | None:
    """Why a payer paid nothing on these lines of its answer: (the reason with its group, the remark codes, the day, whether they were at the
    price). None where it paid, or left the amount to the patient's own share."""
    from .detect import IGNORE_CARCS
    if any((l.get("paid_cents") or 0) > 0 for l in lines):
        return None
    why = [(cents, f"{group}-{carc}", l) for l in lines for group, carc, cents in det.adj.get(l["line_key"], ())
           if cents > 0 and carc not in IGNORE_CARCS]
    if not why:
        return None
    _cents, code, l = max(why, key=lambda x: (x[0], x[1]))
    return code, _remarks(det, l), _answered(l), at_price


def _whole(det: Any) -> dict[str, list[tuple]]:
    """{bill: [(the day, the claim, its reason, its remark codes)]}: the first payers' refusals of a whole claim that name no service line. Most
    say that the claim is a duplicate (OA-18). Read when a dose waits for an answer."""
    got = det.__dict__.get("_token_whole")
    if got is None:
        got = det.__dict__["_token_whole"] = defaultdict(list)
        for pcn, day, claim, code in det.conn.execute(
                """SELECT c.patient_control_number, COALESCE(c.payment_date, t.payment_date), c.claim_key,
                          (SELECT a.group_code || '-' || a.reason_code FROM adjustments a WHERE a.claim_key = c.claim_key AND a.amount_cents > 0
                           ORDER BY a.amount_cents DESC, a.reason_code LIMIT 1)
                   FROM claims c JOIN transactions t ON t.transaction_key = c.transaction_key
                   WHERE t.superseded = 0 AND COALESCE(c.paid_cents, 0) = 0 AND c.charge_cents > 0 AND c.claim_status_code IN ('1', '19', '4')
                         AND NOT EXISTS (SELECT 1 FROM lines l WHERE l.claim_key = c.claim_key)"""):
            if code and day:
                got[_bill(pcn, claim)].append((day, claim, code, sorted(det.claim_rem.get(claim) or ())))
    return got


def _remarks(det: Any, l: Mapping) -> list[str]:
    return sorted({*(det.rem.get(l["line_key"]) or ()), *(det.claim_rem.get(l["claim_key"]) or ())})


def _due(det: Any, group: str | None, made: str) -> tuple[str, bool]:
    """(the day the answer to a claim sent on `made` is due, whether it is late): as long as this payer takes, a month at least. No answer is
    late before the remittances on file reach its day."""
    from .detect import NO_ANSWER_DAYS, _add_days
    due = _add_days(made, max(det._turnaround_days(group, paper=False) or 0, NO_ANSWER_DAYS)) or made
    newest = max(map(_answered, det.lines), default="")
    through = (det._answers_through(group, newest) if det.ema_on else None) or newest
    late = due < det.today and due <= through
    return (due if late else max(due, det.today)), late


@lru_cache(maxsize=4096)
def _quarter(day: Any) -> int | None:
    """The calendar quarter of a day, counted through the years (2026-04-01 is 2026 * 4 + 1). None for no day of the calendar."""
    from .detect import real_day
    d = real_day(day)
    return int(d[:4]) * 4 + (int(d[5:7]) - 1) // 3 if d else None


def _nearest(paid: list[dict], quarter: int | None) -> list[dict]:
    """Those of the paid doses that a dose of this calendar quarter is measured by: of the same quarter, else of the nearest one that has any (of two as
    near, the later). Medicare sets a drug's limit anew each quarter, and the practice's price moves with it. The newest quarter's for a dose
    without a day; all of them where none has a day."""
    known = [(q, p) for p in paid if (q := _quarter(p["day"])) is not None]
    if not known:
        return paid
    quarters = {q for q, _p in known}
    best = max(quarters) if quarter is None else min(quarters, key=lambda q: (abs(q - quarter), -q))
    return [p for q, p in known if q == best]


def _price(pool: list[dict], group: str | None, units: float | None, quarter: int | None = None) -> dict:
    """The dose on file a dose of this size and calendar quarter at this payer is measured by: of those this payer paid in the nearest quarter (_nearest)
    the middle one of the same size, else of any size by the unit; where it paid none, of those every payer paid. A dose whose units nobody knows
    is taken for one of the same size."""
    mine = [p for p in pool if p["group"] == group]
    whose, got = ("payer", mine) if mine else ("all", pool)
    got = _nearest(got, quarter)
    same = [p for p in got if not units or not p["units"] or p["units"] == units]
    if same:
        return dict(_middle(same, lambda p: (p["paid"], p["day"], str(p["claim"]))), whose=whose, same_size=True, of=len(same))
    p = _middle(got, lambda p: (p["paid"] / p["units"], p["day"], str(p["claim"])))
    size = units / p["units"]
    first, second = round(p["first_cents"] * size), round(p["second_cents"] * size)
    return dict(p, paid=first + second, first_cents=first, second_cents=second, charge=round(p["charge"] * size), whose=whose, same_size=False, of=len(got))


def _to_bill(pool: list[dict], group: str | None, units: float | None, quarter: int | None) -> dict:
    """The practice's own price for a dose of this size and quarter: {'cents', 'claim' and 'day' of the paid dose it is read from}. Whoever paid that dose:
    the practice bills one price, so the nearest quarter counts before the payer (whose own dose comes first within it)."""
    near = _nearest(pool, quarter)
    near = [p for p in near if p["group"] == group] or near
    same = [p for p in near if not units or not p["units"] or p["units"] == units]
    if same:
        p = _middle(same, lambda p: (p["charge"], p["day"], str(p["claim"])))
        return {"cents": p["charge"], "claim": p["claim"], "day": p["day"]}
    p = _middle(near, lambda p: (p["charge"] / p["units"], p["day"], str(p["claim"])))
    return {"cents": round(p["charge"] * units / p["units"]), "claim": p["claim"], "day": p["day"]}


def _last_day(det: Any, first: list[dict], newest: dict) -> dict:
    """When one dose's claim can last be corrected: {'due', 'later' (the payer's own last day after it), 'returned', 'label', 'open'}.
    Medicare reopens a claim within a year of its first answer, whatever it answered since; one it only ever returned (MA130) goes as
    a new claim within a year of the service. Any other payer takes a corrected claim until the limit codes holds for it. Where only the
    contract gives one, there is no day, and the claim counts as open for a year from the service: a guide's example is no limit. Read
    from the answers to the claim's own bill: the same dose on an older bill has days of its own."""
    from .codes import corrected_rule, corrected_window, rule_facts
    from .detect import _add_days
    group, kind = newest.get("payer_group"), newest.get("payer_kind")
    bill = _bill(newest.get("patient_control_number"), newest["claim_key"])
    mine = [l for l in first if l.get("payer_group") == group and _bill(l.get("patient_control_number"), l["claim_key"]) == bill]
    done = [l for l in mine if "MA130" not in _remarks(det, l)]
    l = max(done or mine, key=lambda x: (_answered(x), x["line_key"]))
    began = min((_answered(x) for x in done if _answered(x)), default=None) or _answered(l) or None
    _adj, top, _pr, _carcs = det._line_carcs(l)
    plan = l.get("plan") or (l.get("contract_class") or "").strip() or None
    rule = corrected_rule(group, kind, ",".join(_remarks(det, l)), SIGNAL, top, **rule_facts(l, carc=top, plan=plan))
    served = det._first_service_day(l)
    due, later = (None, None) if rule and rule.get("agreement") else corrected_window(rule, served, began)
    end = later or due or _add_days(served, NO_RULE_DAYS)
    return {"due": due, "later": later, "end": end, "open": not end or end >= det.today, "returned": kind == "medicare" and not done,
            "label": (rule["label"] + ("" if rule["verified"] else " (not confirmed against the payer's current manual)")) if due else None}


# --------------------------------------------------------------------------------------------------------------- the question
def raise_questions(det: Any) -> None:
    """The owner's questions per drug and payer group: one on the doses of patients who had the drug at its price too (SAME), one on the others. None
    starts once every claim is past its last day (counted, PAST). One on file whose claims ran out uncorrected is made again with their last day, so
    that the states expire it; one whose claims were all corrected leaves by a counter of its own (SETTLED). What a person decided on it stays with
    the item (Detector.save): a question marked Paid, Sent or Lost keeps the doses it listed, and the later ones are a question of their own. So does
    the first kind when it is let go: that the pharmacy supplied one dose says nothing of the next slip."""
    from .detect import _fid
    from .stakes import retire
    on_file = {fid: (status, _ev({"evidence": raw}), bool(stale)) for fid, status, raw, stale in det.conn.execute(
        "SELECT finding_id, status, evidence, COALESCE(stale, 0) FROM findings WHERE signal=?", (SIGNAL,))}
    by_payer, down = _by_payer(det)
    answered = {k: bool(ev.get("same_patient")) for status, ev, _stale in on_file.values() if status in (*WORKED, LET_GO) for k in ev.get("line_keys") or ()}
    asks: dict[tuple[str, str, bool], list[dict]] = defaultdict(list)
    for (code, group), doses in by_payer.items():
        for d in doses:                 # (a dose a person's answer lists stays with that answer, whatever its patient got since)
            asks[(code, group, next((answered[l["line_key"]] for l in d["lines"] if l["line_key"] in answered), d["slip"]))].append(d)
    asked = set()
    for (code, group, same), left in sorted(asks.items()):
        n, base, worked = 1, (code, group, SAME) if same else (code, group), (*WORKED, LET_GO) if same else WORKED
        while left:
            parts = base if n == 1 else (*base, "continuation", n)
            fid = _fid(SIGNAL, *parts)
            status, ev, stale = on_file.get(fid) or (None, {}, True)
            mine = left
            if status in worked:
                keys = set(ev.get("line_keys") or ())
                mine = [d for d in left if any(l["line_key"] in keys for l in d["lines"])]
            left, n = [d for d in left if not any(d is x for x in mine)], n + 1
            if not mine:
                continue
            was = set() if stale else {(_bill(c[0]), c[1]) for c in ev.get("claims") or [] if isinstance(c, list) and len(c) > 1}
            named = [d for d in mine if d["open"]] or [d for d in mine if (_bill(d["claim"]), d["day"]) in was]
            if named:
                asked.add(fid)
                # (what was corrected down is said once: on the first of the open questions, the one about patients who never had it at its price)
                told = 0 if status in (*WORKED, LET_GO) else down.pop((code, group), 0)
                _question(det, parts, mine, sorted(named, key=lambda d: (d["later"] or d["due"] or "9999", d["day"], str(d["claim"]))),
                          told, same, same or status in WORKED)
            elif stale:
                det.ema_counts[PAST] += len(mine)
    for fid in sorted(f for f, (_status, _e, stale) in on_file.items() if not stale and f not in asked):
        retire(det, fid, SETTLED)


def _question(det: Any, parts: tuple, doses: list[dict], named: list[dict], down: int, same: bool, money: bool) -> None:
    """One item: its evidence, its words and its last day. `named`: the claims it lists, the first to close first: those that can still be
    corrected, or once none can, those it listed that ran out. `down`: the doses corrected down since. `same`: the patients had the drug at its
    price too. `money`: its dollars are what the doses would bring. Else it counts none, and its evidence and its words say what it could be."""
    from .detect import _deadline_rows, _fid
    from .states import usd
    code, group = parts[:2]
    live = [d for d in named if d["open"]]
    past = [d for d in doses if not d["open"]]
    sizes = Counter(d["units"] for d in named)
    size = max(sorted(sizes, key=lambda n: n or 0), key=lambda n: sizes[n])
    p = max((d for d in named if d["units"] == size), key=lambda d: (d["day"], str(d["claim"])))["price"]        # (the newest claim's: today's price)
    charges = Counter(d["charge"] for d in doses if d["units"] == size and d["charge"]) or Counter(d["charge"] for d in doses if d["charge"]) or {LINE_CENTS: 1}
    could = sum(_worth(d) for d in live)         # ($0 once every claim ran out: nobody said that the practice bought the drug, so nothing was lost)
    cents = could if money else None
    newest = max(doses, key=lambda d: (_answered(d["line"]), d["line"]["line_key"]))["line"]
    rest = named[CLAIM_ROWS:]
    waits = [d for d in live if d.get("sent") and not d["sent"][2]]
    by_due: dict[tuple | None, list[int]] = {}
    limits: dict[str, set] = {}
    for d in live:                              # (one that went out again, its answer not due yet, has nothing to do by its day)
        days = (d["due"], d["later"]) if d["due"] and not any(d is x for x in waits) else None
        n_c = by_due.setdefault(days, [0, 0])
        n_c[0], n_c[1] = n_c[0] + 1, n_c[1] + (_worth(d) if money else 0)
        if days:
            limits.setdefault(d["label"], set()).add(d["due"])
    evidence = {
        # each dose's last day and money, so that every view of what closes soon counts it the week it closes (detect.pattern_windows)
        "deadlines": _deadline_rows(by_due),
        # ... and the rule behind each of those days: Medicare reopens a claim it answered, and takes one it only returned as a new claim
        "limits": [[label, sorted(days)] for label, days in sorted(limits.items())],
        "doses": len(doses), "open": len(live), "passed": len(past), "passed_cents": sum(_worth(d) for d in past),
        "returned": sum(d["returned"] and not (d.get("sent") or (d.get("refused") or (False,))[-1]) for d in live), "token_cents": max(sorted(charges), key=lambda c: charges[c]),
        "units": 1 if not size else int(size) if float(size).is_integer() else size,
        "price_cents": p["paid"], "price_first_cents": p["first_cents"], "price_second_cents": p["second_cents"], "price_doses": p["of"],
        "price_from": p["whose"], "price_same_size": p["same_size"], "price_claim": p["claim"], "price_day": p["day"], "charge_cents": p["charge"],
        # [claim, date, what it would add at the price, its last day] and the payer's own last day where that is later
        "claims": [[d["claim"], d["day"], _worth(d), d["due"]] + ([d["later"]] if d["later"] else []) for d in named[:CLAIM_ROWS]],
        # ... and what the table says beside it: [claim, date, its patient's number in this list, the practice's price to bill for it, the claim and the day of
        # the paid dose that price is read from, on how many other days the patient had the drug at its price, the last of them]
        "claim_facts": [[d["claim"], d["day"], who, d["bill"]["cents"], d["bill"]["claim"], d["bill"]["day"], len(d["others"]), max(d["others"], default=None)]
                        for d, who in zip(named[:CLAIM_ROWS], _patients(named[:CLAIM_ROWS]))],
        "line_keys": sorted(l["line_key"] for d in named for l in d["lines"]),
        "basis": "what the doses that can still be corrected would bring at the price of the practice's other doses, if the practice bought them" if money else
                 "no money is counted, because no file shows that the practice bought these doses. If it did, those that can still be corrected would bring up "
                 f"to {usd(could)} more"}
    everyone = _patients(doses)
    more = {
        # (neither: a person's answer to the one question an earlier release asked about them all, or what became of its doses since)
        "same_patient": same, "never_priced": (never := not money and not any(d["slip"] for d in doses)), "if_bought_cents": None if money else could,
        # ... the doses among those whose patient did have it at its price, more than a year away
        "long_ago": sum(bool(d["others"]) for d in doses) if never else 0,
        "patients": 0 if None in everyone else len(set(everyone)), "price_second_left": p["second_left"],
        # what a claim's row does not say: [claim, date, the day it went out again at the price, the day its answer is due]
        "sent": [[d["claim"], d["day"], *d["sent"][:2]] for d in named if d.get("sent")],
        # ... and [claim, date, the payer's reason, its remark codes, the day, whether the claim at the price was the one refused]
        "refused": [[d["claim"], d["day"], *d["refused"]] for d in named if d.get("refused")],
        "beyond": {"n": len(rest), "cents": sum(_worth(d) for d in rest if d["open"]), "first": rest[0]["later"] or rest[0]["due"],
                   "last": rest[-1]["later"] or rest[-1]["due"]} if rest else None,
        "by_units": sum(not d["price"]["same_size"] for d in live), "down": down,
        "waits_until": min(d["sent"][1] for d in waits) if waits and len(waits) == len(live) else None}
    evidence.update({k: v for k, v in more.items() if v})
    f = {"procedure_code": code, "payer_group": group, "payer_kind": newest.get("payer_kind"), "evidence": evidence}
    det._emit(SIGNAL, "info", "high" if (cents or 0) >= 200000 else "medium", "review", title(f), None,
              sum(d["price"]["paid"] for d in live) if money else None, cents,
              None, None, evidence, key_parts=parts,
              claim={"payer_group": group, "payer_kind": newest.get("payer_kind"), "payer_name": newest.get("payer_name") or group,
                     "procedure_code": code})
    f = det.findings[_fid(SIGNAL, *parts)]
    ends = [d for d in live if d["due"]] if live else [max(named, key=lambda d: d["end"])]
    if live and len(ends) < len(live):
        # one of them has no day (the contract gives it): the item keeps none, so that it never expires before that claim does
        f["hint"] = f"The first of its claims closes on {ends[0]['due']}" if ends else None
        return
    last = max(ends, key=lambda d: d["due"] or d["end"])
    f["appeal_deadline"] = last["due"] or last["end"]
    f["legal_deadline"] = max((d["later"] for d in ends if d["later"] and d["later"] > f["appeal_deadline"]), default=None)
    if not live:
        f["deadline_basis"] = "the last of its claims to close. " + (last["label"] or "A year from the service: the limit itself is in the contract")
        return
    f["deadline_basis"] = ("" if len(live) == 1 else f"its {len(live)} claims close on one day. " if live[0]["due"] == last["due"] else
                           f"the last of its {len(live)} claims to close; the first closes on {live[0]['due']}. ") + last["label"]
    f["hint"] = f"The first of its {len(live)} claims closes on {live[0]['due']}, the last on {last['due']}" if live[0]["due"] != last["due"] else None


# ---------------------------------------------------------------------------------------------------------- what a person reads
def _ev(f: Mapping) -> dict:
    ev = f.get("evidence") or {}
    if isinstance(ev, str):
        try:
            ev = json.loads(ev)
        except ValueError as exc:
            from . import runlog
            runlog.caught(exc, "token_drug.evidence", level="warning")      # (the item keeps its title and its label's words)
            ev = {}
    return ev if isinstance(ev, dict) else {}


def _next(f: Mapping, today: Any) -> tuple[str, str] | None:
    from .states import _today, last_day
    t = _today(today)
    days = [(last_day(x[0], x[3] if len(x) == 4 else None, t), x[0]) for x in _ev(f).get("deadlines") or [] if isinstance(x, list) and len(x) in (3, 4)]
    return min((x for x in days if x[0] and x[0] >= t), default=None)


def next_day(f: Mapping, today: Any = None) -> str | None:
    """The day its next claim that still needs work runs out: what its row, its panel, Ask and the export date it by (the item itself is dated by the
    last one). None when no such claim has a day, and on a question an earlier release saved."""
    got = _next(f, today)
    return got[0] if got else None


def next_basis(f: Mapping, last: Any, today: Any = None) -> str:
    """Why its panel names that day: which of its claims it is, when the last one closes, and the rule that gives this one its day."""
    from .states import day
    got = _next(f, today)
    rule = next((label for label, days in _ev(f).get("limits") or [] if got and got[1] in days), None)
    return ("the next of its claims to close" + (f"; the last closes on {day(last)}" if last else "; the last day of another is in the practice's contract")
            + (f". {rule}" if rule else ""))


def _n(n: int, what: str) -> str:
    return f"{n:,} {what}{'' if n == 1 else 's'}"


def _charge(ev: Mapping) -> str:
    """The token charge as a person says it: "$1.00", or "a cent a unit ($1.50)"."""
    from .states import usd
    cents, units = int(ev.get("token_cents") or 0), float(ev.get("units") or 1)
    return f"a cent a unit ({usd(cents)})" if units >= 2 and cents <= units else usd(cents)


def _never(ev: Mapping, one: bool, short: bool = False) -> str:
    """Of the patients of the question that counts no money: that they never had the drug at its price, or not within a year of the doses it asks about."""
    who, year = "The patient" if one else "None of these patients", "at its price within a year"
    if ev.get("long_ago"):
        days = "" if short else f" of {'this dose' if ev.get('doses') == 1 else 'these doses'}"
        return f"{who} {'did not have' if one else 'had'} it {year}{days}"
    return f"{who} {'never' if one else 'ever'} had it at its price"


def title(f: Mapping) -> str:
    from .states import usd
    ev = _ev(f)
    one = 1 in (ev.get("doses"), ev.get("patients"))
    by = "" if ev.get("price_from") == "payer" else " by other payers"
    if ev.get("same_patient"):
        rest = f", though the same patient{'' if one else 's'} had it at its price: a dose is paid"
    elif ev.get("never_priced"):
        rest = (f" of {'a patient' if one else 'patients'} who {'had it at its price on no day within a year' if ev.get('long_ago') else 'never had it at its price'}"
                ". A dose at its price is paid")
    else:
        rest = ", and a dose at its price is paid"          # (saved by a release that asked one question about them all)
    return (f"{f.get('procedure_code')} went to {f.get('payer_group') or 'the payer'} at {_charge(ev)} on {_n(int(ev.get('doses') or 0), 'dose')}{rest} "
            f"{usd(ev.get('price_cents'))}{by}")


def _why(refused: list) -> tuple[str, str]:
    """A refusal as a person reads it ("CO-197: Precertification/authorization absent"), and what puts it right where the payer's own remark says so."""
    from .answer_steps import MODIFIER_WORDS
    from .codes import carc_text
    code, remarks = str(refused[2]), [r for r in refused[3] or () if r != "MA130"]
    said = next((r for r in remarks if r in MODIFIER_WORDS), None)
    if said:
        return (f"{code} with {said}: {MODIFIER_WORDS[said]}",
                "JZ on the drug where nothing of the vial was thrown away, else the part thrown away on a line of its own with JW")
    return code + (f": {words}" if (words := carc_text(code.split("-")[-1])) else ""), ""


def step(f: Mapping, today: Any = None) -> dict:
    """What the owner reads, on the day it is read: {'do', 'steps', 'needs', 'line' (the row's, the export's and Ask's one sentence),
    'open': the claims that can still be corrected}. A claim whose last day has passed since the run is counted out."""
    from .codes import is_unlisted, item_payer
    from .detect import _add_days
    from .states import _today, day, usd
    t, ev = _today(today), _ev(f)
    code, group = f.get("procedure_code") or "the drug", item_payer(f)
    rows = [c for c in ev.get("claims") or [] if isinstance(c, list) and len(c) >= 4]
    last = lambda c: max(str(c[3] or ""), str(c[4] or "") if len(c) > 4 else "")        # noqa: E731
    live = [c for c in rows if (last(c) or _add_days(str(c[1] or ""), NO_RULE_DAYS) or "9999") >= t]
    beyond = ev.get("beyond") or {}             # (those after the ones the item names)
    if beyond.get("last") and str(beyond["last"]) < t:
        beyond = {}
    n = len(live) + int(beyond.get("n") or 0)
    gone, charge = int(ev.get("doses") or 0) - n, _charge(ev)
    if not n:
        words = f"Nothing to correct any more: every claim that carried {code} at {charge} to {group} is past its last day."
        return {"do": words, "steps": [f"For the doses to come: a drug the practice buys goes on the claim at its price, never at {charge}."], "needs": [],
                "line": words, "open": 0}
    of = lambda key: {(x[0], x[1]): x for x in ev.get(key) or [] if isinstance(x, list) and len(x) > 3}         # noqa: E731
    sent, refused, at = of("sent"), of("refused"), lambda c: (c[0], c[1])
    waits = [sent[at(c)] for c in live if at(c) in sent and str(sent[at(c)][3]) >= t]
    late = [sent[at(c)] for c in live if at(c) in sent and str(sent[at(c)][3]) < t]
    turned = [refused[at(c)] for c in live if at(c) in refused and at(c) not in sent and refused[at(c)][-1]]
    ask = [c for c in live if at(c) not in sent and not (at(c) in refused and refused[at(c)][-1])]
    medicare, again = f.get("payer_kind") == "medicare", "went out again at the price"
    on = lambda xs: ("the last on " if len(xs) > 1 else "on ") + day(max(str(x[2]) for x in xs))        # noqa: E731

    def by(xs: list) -> str:                    # the last day of those claims, the first of them where there are several
        ends = sorted(filter(None, (last(c) for c in live if any(at(c) == at(x) for x in xs))))
        return "" if not ends else f" by {day(ends[0])}" if len(xs) == 1 else f", the first by {day(ends[0])}"
    follow = []                                 # what became of the claims that went out at the price
    if turned:
        why = sorted({_why(x)[0] for x in turned})
        same = ("ask Medicare to reopen the first claim" if medicare else "send a corrected claim that names the first one (frequency 7)")
        follow.append(f"{_n(len(turned), 'claim')} {again} and {group} refused {'it on' if len(turned) == 1 else 'them, the last on'} "
                      f"{day(max(str(x[4]) for x in turned))} ({'; '.join(why)}): "
                      + (f"send no second one, {same}{by(turned)}." if all(str(x[2]).endswith("-18") for x in turned) else
                         f"put that right and send the claim at the price once more{by(turned)}."))
    if late:
        follow.append(f"{_n(len(late), 'claim')} {again} ({on(late)}) and no answer is on file, though it was due by "
                      f"{day(max(str(x[3]) for x in late))}: ask {group} where {'it is' if len(late) == 1 else 'they are'}{by(late)}.")
    if waits:
        until, back = day(min(str(x[3]) for x in waits)), "it comes back" if len(waits) == 1 else "they come back"
        if len(waits) == n:
            words = (f"Nothing to do until {until}: {_n(n, 'claim')} of {code} to {group} {again} ({on(waits)}). Without an answer on file by then "
                     f"{back} here.")
            return {"do": words, "steps": [], "needs": [], "line": words, "open": n}
        follow.append(f"{_n(len(waits), 'claim')} {again} ({on(waits)}): nothing to do there until {until}. Without an answer on file by then {back} here.")
    more = [f"{_n(gone, 'more dose')} went out at {charge} and {'is' if gone == 1 else 'are'} past the last day: nothing can be corrected there."] if gone > 0 else []
    if down := int(ev.get("down") or 0):
        more.append(f"{_n(down, 'more dose')} went out at the price first and at {charge} after that: the practice corrected {'it' if down == 1 else 'them'} "
                    "down, so nothing is asked there.")
    if not ask and not beyond:
        lead = f"{code} to {group}: "
        return {"do": lead + follow[0], "steps": follow[1:] + more, "needs": [], "line": lead + " ".join(follow), "open": n}
    count = len(ask) + int(beyond.get("n") or 0)
    ends = [last(c) for c in ask] + ([str(beyond.get(k) or "") for k in ("first", "last")] if beyond else [])
    known, each = sorted(filter(None, ends)), all(ends)         # (a claim whose limit only the contract gives has no day to name)
    first_by = "" if not known else f", by {day(known[0])}" if each and known[0] == known[-1] else f", the first by {day(known[0])}"
    until = first_by + (f" and the last by {day(known[-1])}" if each and known[0] != known[-1] else "")
    first, second = int(ev.get("price_first_cents") or 0), int(ev.get("price_second_cents") or 0)
    ours, sized = ev.get("price_from") == "payer", ev.get("price_same_size", True)
    parts = (f": {usd(first)} by {group if ours else 'the insurer'} and {usd(second)} "
             f"{'left to the second payer or the patient' if ev.get('price_second_left') else 'by the second payer'}") if first and second else ""
    facts = of("claim_facts")                   # (none on a question an earlier release saved, which measured every dose by the middle of them all)
    basis = _measure(int(ev.get("price_doses") or 0), ours, sized, group, ev.get("price_day") if facts else "")
    slip, never = bool(ev.get("same_patient")), bool(ev.get("never_priced"))
    known_of = [facts[at(c)] for c in ask if at(c) in facts]
    people = len({x[2] for x in known_of}) if len(known_of) == count and all(x[2] for x in known_of) else 0        # (0: not all are known)
    one = people == 1 or count == 1                                     # one patient's claims are open (what the row speaks of) ...
    in_all = 1 in (ev.get("doses"), ev.get("patients"))                 # ... and one patient's doses are asked about at all (what the page counts first)
    also = sum(bool(x[6]) for x in known_of) if slip else 0                                 # the claims whose patient had it at its price on another day

    def other_days(one: bool) -> str:
        if also == len(ask):
            return f"the same patient{'' if one else 's'} had it at its price on other days"
        return (f"{also:,} of the {len(ask):,} claims listed here {'is' if also == 1 else 'are'} of {'a patient' if also == 1 else 'patients'} who had it at its "
                "price on other days") if also else ""
    money = usd(sum(int(c[2] or 0) for c in ask) + int(beyond.get("cents") or 0))
    back = min(int(ev.get("returned") or 0), count)
    how = []
    if back < count:
        how.append("ask Medicare for a reopening to correct the billed amount (it takes no corrected claims)" if medicare else
                   "send a corrected claim (frequency 7)")
    if back:
        how.append(("" if back == count else f"for the {back} Medicare returned, ") + f"send {'a new claim' if back == 1 else 'new claims'} "
                   "(what Medicare returned has no reopening)")
    listed = f"The first {len(rows):,} to close are listed here, and all of them" if beyond else "It is listed here, and" if count == 1 else \
        "They are listed here, and"
    bills, read = sorted({x[3] for x in known_of}), {x[5] for x in known_of}
    to_bill = (f"{usd(bills[0])} to {usd(bills[-1])}: the table names each claim's own, because the price changes by the quarter" if len(bills) > 1 else
               usd(bills[0]) + (f", as on the dose of {day(*read)}" if len(read) == 1 and all(read) else "") if bills else
               f"{usd(ev.get('charge_cents'))} {'on the dose that was paid' if sized else 'for that many units'}")
    steps = [f"If it did not buy it (the maker gave it free, or the patient's pharmacy supplied it), {charge} is right: press Let go and say which. "
             + ("That settles the doses listed here: a later one is asked about again." if slip else
                f"{code} at {group} is not asked about again{', unless the patient had it at its price within a year of the dose' if never else ''}."),
             f"If it did, the charge was wrong on {_n(count, 'claim')} that can still be corrected{until}. {listed} would bring {'up to ' if never else ''}"
             f"{money} more. In EMA put the practice's price for the units given ({to_bill}), then {'; '.join(how)}."]
    far = [x for x in known_of if None not in (_quarter(x[1]), _quarter(x[5])) and _quarter(x[1]) != _quarter(x[5])]
    if far:
        steps.append(("No paid dose is on file for the quarter of this claim" if count == 1 else f"No paid dose is on file for the quarter of {len(far):,} of them")
                     + ", so the price named is that of the nearest one: check the practice's price for that quarter first.")
    if never and people and people < count and not beyond:
        steps.append("They are all of one patient, so one answer settles them." if people == 1 else
                     f"These {count:,} claims are of {people:,} patients, numbered in the table: one answer for each patient settles them.")
    no = [refused[at(c)] for c in ask if at(c) in refused]
    by_reason = Counter(_why(x) for x in no)
    for (why, fix), k in sorted(by_reason.items(), key=lambda x: (-x[1], x[0])):
        steps.append(f"{group} refused {'it' if count == 1 else 'all of them' if k == count else f'{k:,} of them'} at {charge} too ({why}). Put that right on the "
                     f"same claim, or the new price is refused as well{': ' + fix if fix else ''}.")
    steps += follow
    if not each:
        steps.append(f"{group}'s limit for a corrected claim is in the practice's contract, so no last day is shown{' for each' if known else ''}: check it first. The "
                     "claims of the last year are listed.")
    if second:
        # (the price may come from another payer's doses, and not every patient has a second insurer)
        steps.append(f"Once {'Medicare' if medicare else group} has paid, send the patient's second insurer, if there is one, its claim with the new remittance.")
    if odd := int(ev.get("by_units") or 0):
        steps.append(f"No paid dose is of the same size as {_n(odd, 'dose')} here: what {'it' if odd == 1 else 'they'} would bring is reckoned by the units given.")
    if is_unlisted(code):
        steps.append(f"{code} stands for any drug that has no code of its own: make sure that the paid doses were the same drug (the name and the NDC "
                     "on the claim).")
    top = by_reason.most_common(1)[0][0][0].split(":")[0] if by_reason else ""
    return {"do": f"Did the practice buy the {code} it billed to {group} at {charge}? {_n(int(ev.get('doses') or 0), 'dose')} went out at that charge"
                  + (f", {'though' if also == len(ask) else 'and'} {said}" if (said := other_days(in_all)) else "") + "."
                  + (f" {_never(ev, in_all)}, as far as the files show: that points to a drug the practice did not buy." if never else "")
                  + f" A dose at its price is paid {usd(ev.get('price_cents'))}{parts} ({basis}).",
            "steps": steps + more, "open": n,
            "needs": ["For each day listed, the purchase invoice of the drug or its lot number in the visit note: they say whose drug it was."],
            "line": f"Did the practice buy the {code} it billed at {charge}?"
                    + (f" {_never(ev, one, True)}, so probably not: then press Let go." if never else f" {said[0].upper()}{said[1:]}." if (said := other_days(one)) else "")
                    + f" If it did, correct the charge on {_n(count, 'claim')}{first_by} "
                    + (f"(up to {money} more)" if never else f"(a dose is paid {usd(ev.get('price_cents'))})")
                    + (f", and put right why {group} refused {'it' if count == 1 else f'{len(no):,} of them'} ({top})" if no else "")
                    + ("." if never else ". If the maker gave it free or the patient's pharmacy supplied it, press Let go.")
                    + (f" {_n(len(turned) + len(late), 'more claim')} {again} and {'needs' if len(turned) + len(late) == 1 else 'need'} work: open the item."
                       if turned or late else "")}
