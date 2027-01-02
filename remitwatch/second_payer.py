"""
What the files can and cannot show of a share the first payer left for a second payer (SECONDARY_NOT_BILLED).

Detection lists such a share when nothing on file answers it (detect.run_secondary_not_billed). Reading every one of those
items by hand against its raw rows (24 Dec 2026) showed where "nothing on file" says less than a page made of it. Each
finding is a rule here, so the software reads it the way a careful person does:

- Some second payers pay without an electronic remittance: their money is seen in EMA's postings alone. Until EMA's report
  reaches the day such a payment is usually posted, nothing can show it: not due, then not known, never "never paid"
  (unseen, with each payer's own record: measure).
- The second payer's answer is on file though it brought no money: a $0 posting in EMA, an answer to the first payer's
  earlier refusal, a payment of the claim's other lines. The words say so, and the step is that answer's (answered).
- A deductible the patient's plan is seen not to cover is the patient's, by the same patient's other bill of the year.
- EMA lists a claim to the second payer that no claim file shows was ever sent: check whether it left, else bill it.
- What the patient and the second payer paid on the claim's other lines counts against the claim's share once the first
  payer has moved the share from one line to another (own_facts).
- Medicare forwarded the claim to one insurer and EMA lists another: the claim is with the one Medicare sent it to, and that
  one is asked; the one EMA lists only if it did not cover the patient (two_named).
- EMA shows the claim to the second payer rejected: it is fixed and sent again, on one row (rejected_claims, rejected).
- A payer asked as second payer that refuses the claim refuses the share it was asked for, never its own price (sent_share).

Rules only. states.decide calls own_facts before the item is decided, answered while it is, and unseen after it; story
takes the words of the step and of the verdict from here.
"""
from __future__ import annotations

import json
import re
import sqlite3
from typing import Any

from . import runlog, silence, usual_limit
from .codes import carc_text, plan_words, whose

# ------------------------------------------------------------------ how a second payer's payments reach the files
WAYS_KEY = "states:second_pay"      # meta: measured once a run (detect._set_states), read by the pages of both hosts
MIN_OWN = 5             # claims a payer paid as second payer before its own record is read ...
MIN_OWN_NONE = 3        # ... or this many when not one of them came with a remittance
MIN_GROUP = 20          # claims of the payer's group, where the payer's own are too few
PAPER_MAX = 0.10        # at most one claim in ten came with a remittance: the payer pays without one
USUAL_DAYS = 45         # where nothing is measured: a forwarded claim's usual time (states.FORWARD_WAIT_DAYS)
USUAL_MAX = 90          # a payment posted later than this is a late one, never the payer's usual time


def _key(name: Any) -> str:
    """A payer's name as one string whatever its spacing and letters' case."""
    return " ".join(str(name or "").upper().split())


def _p90(days: list[int]) -> int:
    got = sorted(days)
    return got[max(0, -(-len(got) * 9 // 10) - 1)]


def measure(conn: sqlite3.Connection) -> dict:
    """How each second payer's payments reach the files, from EMA's postings: {'names': {payer: rec}, 'groups': {group: rec}},
    rec = {'n': the claims it paid as second payer, 'with': those of them a remittance on file carries, 'timed': the claims
    whose first payer's payment is dated, 'days': the days from that payment to EMA's posting of the second payer's, which
    nine in ten were posted within}. By claim, never by line: a claim of six lines is one payment. 'senders': every payer name
    a remittance on file came from. No payer is measured where the store holds no EMA postings (a serverless store image
    without the Production report)."""
    from . import states as S
    out: dict = {"names": {}, "groups": {}, "senders": []}
    if S._table(conn, "transactions"):
        out["senders"] = sorted({_key(r[0]) for r in conn.execute("""SELECT DISTINCT payer_name FROM transactions
                                                                     WHERE COALESCE(superseded, 0) = 0""") if _key(r[0])})
    cols = S._cols(conn, "ema_line_payments") if S._table(conn, "ema_line_payments") else set()
    if not {"role", "in_835", "payer_group"} <= cols:
        return out
    dated = "trace_key" in cols and S._table(conn, "transactions")
    first: dict[Any, tuple] = {}
    later: list[tuple] = []
    for link, role, payer, grp, posted, with_, paid_on in conn.execute(
            f"""SELECT y.link, y.role, y.payer, y.payer_group, MIN(y.posted), MAX(COALESCE(y.in_835, 0)),
                       {'MIN(t.payment_date)' if dated else 'NULL'}
                FROM ema_line_payments y {'LEFT JOIN transactions t ON t.transaction_key = y.trace_key' if dated else ''}
                WHERE COALESCE(y.ins_paid, 0) > 0 AND y.payer IS NOT NULL AND y.payer <> ''
                GROUP BY y.link, y.role, y.payer, y.payer_group"""):
        if role == "primary":
            day = str(paid_on or posted or "")[:10]
            if day and (link not in first or day < first[link][0]):
                first[link] = (day, grp)
        else:
            later.append((link, payer, grp, str(posted or "")[:10], bool(with_)))
    for link, payer, grp, posted, with_ in later:
        start = first.get(link)
        if start is None or S._same_payer(grp, start[1]):
            continue            # no first payer's payment on the claim, or the first payer's own under another name
        late = S._days(start[0], posted) if posted else None
        for where, key in (("names", _key(payer)), ("groups", grp)):
            if key:
                rec = out[where].setdefault(key, {"n": 0, "with": 0, "late": []})
                rec["n"] += 1
                rec["with"] += int(with_)
                if late is not None and late >= 0:
                    rec["late"].append(late)
    for recs in (out["names"], out["groups"]):
        for rec in recs.values():
            late = rec.pop("late")
            rec["timed"], rec["days"] = len(late), min(_p90(late), USUAL_MAX) if late else None
    return out


def save(conn: sqlite3.Connection) -> int:
    """Keep the measure (measure) in meta, once a run: the pages read it, and the dashboard's copy, which holds only the
    items' own EMA lines, reads what the whole store showed. The number of payers measured."""
    got = measure(conn)
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (WAYS_KEY, json.dumps(got, sort_keys=True)))
    conn.commit()               # (at once: a person's press waits for nothing while the states are decided)
    return len(got.get("names") or {})


def ways(conn: sqlite3.Connection) -> dict:
    """The measure the last run kept (save), else worked out here (a store no run has read since this rule came)."""
    from . import states as S
    got = S._meta(conn, WAYS_KEY, None)
    if isinstance(got, dict) and "names" in got:
        return got
    try:
        return measure(conn)
    except sqlite3.Error as exc:
        runlog.caught(exc, "second_payer:measure", level="warning")
        return {}


def way_of(fx: dict, name: str | None = None) -> dict | None:
    """How the item's second payer pays: {'paper': its payments come without a remittance, 'days': its usual days from the
    first payer's payment to EMA's posting of its own, 'n': the claims read, 'by': 'own' or 'group'}. Its own record where
    enough of its claims are on file, else its group's; None where neither says (the item is read as before)."""
    from . import states as S
    got = (fx.get("ctx") or {}).get("second_pay") or {}
    names, groups = got.get("names") or {}, got.get("groups") or {}
    ev = S._ev(fx["item"])
    asked = [n for n in (name, ev.get("second_name"), S.second_payer_named(fx)[0]) if n]
    own = next((names[_key(n)] for n in asked if _key(n) in names), None)
    if own is None and asked:
        own = next((rec for n, rec in sorted(names.items()) if same_insurer(n, asked[0])), None)
    grp = groups.get(ev.get("second_payer") or "")
    rec = by = None
    if own and (own["n"] >= MIN_OWN or (own["n"] >= MIN_OWN_NONE and not own["with"]) or own["with"]):
        rec, by = own, "own"
    elif grp and grp["n"] >= MIN_GROUP:
        rec, by = grp, "group"
    if rec is None:
        return None
    timed = next((r for r, least in ((own, MIN_OWN_NONE), (grp, MIN_GROUP)) if r and r.get("days") is not None and r["timed"] >= least), None)
    return {"paper": rec["with"] <= PAPER_MAX * rec["n"], "days": int(timed["days"]) if timed else USUAL_DAYS, "n": rec["n"], "by": by}


# ------------------------------------------------------------------------------------- which insurer a name means
# words every insurer's name may carry: they tell no two apart
_COMMON = frozenset("""A AND OF THE FOR CO COMPANY COMPANIES CORP CORPORATION INC INCORPORATED LLC LTD LP INS INSURANCE ASSURANCE
    LIFE HEALTH HEALTHCARE CARE PLAN PLANS GROUP MUTUAL MEDICAL MEDICARE MEDIGAP SUPPLEMENT SUPPLEMENTAL SUPP SENIOR SECONDARY
    CROSSOVER COMPLEMENTARY CLAIMS CLAIM BENEFIT BENEFITS SERVICE SERVICES SOLUTIONS ADMINISTRATOR ADMINISTRATORS ADMINISTRATIVE
    AMERICA AMERICAN NATIONAL UNITED STATES STATE USA US CARRIER CARRIERS PART B TEST""".split())
# words of a company's legal form alone: two names that hold no word of their own are one insurer only where the rest is the same
_LEGAL = frozenset("A AND OF THE FOR CO COMPANY COMPANIES CORP CORPORATION INC INCORPORATED LLC LTD LP INS INSURANCE ASSURANCE CLAIMS".split())
# insurers whose supplement is sold, or whose claims are paid, under another company's name (public: each one's own site and
# its NAIC group). Read on the words of the name, all of one entry's words together
_SOLD_AS = (("aetna", ("AETNA",)), ("aetna", ("AMERICAN", "CONTINENTAL")), ("aetna", ("CONTINENTAL", "LIFE")), ("aetna", ("ACCENDO",)),
            ("omaha", ("OMAHA",)),
            ("uhc", ("AARP",)), ("uhc", ("UNITED", "HEALTHCARE")), ("uhc", ("UNITEDHEALTHCARE",)), ("uhc", ("UHC",)), ("uhc", ("UMR",)),
            ("uhc", ("GOLDEN", "RULE")),
            ("cigna", ("CIGNA",)), ("cigna", ("LOYAL", "AMERICAN")), ("cigna", ("AMERICAN", "RETIREMENT")), ("cigna", ("CENTRAL", "RESERVE")),
            ("anthem", ("ANTHEM",)), ("anthem", ("BLUE", "CROSS")), ("anthem", ("BLUE", "SHIELD")), ("anthem", ("BCBS",)),
            ("tricare", ("TRICARE",)), ("va", ("VETERANS",)),
            # Bankers Life and Casualty answers under Colonial Penn (one group, CNO); Bankers Fidelity is another company
            ("colonial", ("COLONIAL", "PENN")), ("colonial", ("BANKERS", "CASUALTY")), ("colonial", ("BANKERS", "LIFE")),
            ("fidelity", ("BANKERS", "FIDELITY")),
            ("newera", ("NEW", "ERA")), ("newera", ("PHILADELPHIA", "AMERICAN")))


def _words(name: Any) -> list[str]:
    return re.findall(r"[A-Z0-9]+", str(name or "").upper())


def _houses(name: Any) -> set[str]:
    """The companies a name's words name (_SOLD_AS)."""
    w = set(_words(name))
    if {"BANKERS", "FIDELITY"} <= w:
        w -= {"LIFE", "CASUALTY"}       # Bankers Fidelity Life: its own company, never Bankers Life
    return {house for house, need in _SOLD_AS if set(need) <= w}


def same_insurer(a: Any, b: Any) -> bool:
    """Whether two names mean one insurer, by the company and never by the spelling: the companies their words name
    (_houses), else a word of their own in common that not every insurer's name carries, else the payer group both read as
    (never a group of many insurers: two Medicare supplement carriers are two insurers)."""
    from . import fax
    from .codes import normalize_payer
    from .settled import same_company
    if not a or not b:
        return False
    if _key(a) == _key(b):
        return True
    ha, hb = _houses(a), _houses(b)
    if ha and hb:
        return bool(ha & hb)
    wa, wb = (set(_words(n)) - _COMMON for n in (a, b))
    if wa & wb:
        return True
    if not wa or not wb:
        ca, cb = (set(_words(n)) - _LEGAL for n in (a, b))
        if min(len(ca), len(cb)) >= 2 and (ca <= cb or cb <= ca):
            return True         # "United American" and "UNITED AMERICAN INS CO": no word of its own, and the same words
    ga, gb = normalize_payer(str(a))[0], normalize_payer(str(b))[0]
    return not fax.shared_group(ga) and not fax.shared_group(gb) and same_company(ga, gb)


# a Medicare supplement by its own name, whatever the company also sells (Aetna Senior Supplemental, underwritten by American
# Continental): it follows Medicare's answer and takes the claim for a year, never the company's commercial 90 or 120 days
_SUPPLEMENT = re.compile(r"SUPPLEMENT|\bSUPP\b|\bMEDI-?GAP\b|AMERICAN CONTINENTAL")


def read_as(group: str, kind: str, name: str | None, carrier: str | None, first_kind: str | None, group_of) -> tuple[str, str]:
    """The payer group and kind of a second payer after Medicare, from its own name and the one Medicare's remittance gives the
    insurer it sent the claim on to (`carrier`). EMA often names the company alone, whose name reads as its commercial plan,
    while the remittance names the supplement: the same company's supplement is what paid second (five items of 24 Dec 2026 had
    the commercial plan's 120 days). `group_of`: a name's (group, kind)."""
    if first_kind != "medicare" or kind in ("supplement", "medicaid"):
        return group, kind
    if carrier and _SUPPLEMENT.search(_key(carrier)) and same_insurer(carrier, name):
        got = group_of(carrier)
        return (got[0], "supplement") if got[0] and got[1] == "supplement" else (group, "supplement")
    return (group, "supplement") if _SUPPLEMENT.search(_key(name)) else (group, kind)


def called(group: str | None, name: str | None) -> str:
    """One insurer to name in a sentence: its own name where its group holds many insurers ("Medicare Supplement carriers" names
    nobody to call), else the group, as every other sentence names it."""
    from .codes import payer_words
    return payer_words(group, name, "")


# a company that says in its own name that it runs plans for others (Insurance Administrative Solutions, a third-party administrator)
# or that is known for it (Illumifin, once LTCG and CHCS Services: its own site says that it runs insurers' plans for them)
_ADMINISTRATOR = re.compile(r"\bADMIN(?:ISTRATIVE|ISTRATORS?|ISTRATION)?\b|\bTPA\b|\bILLUMIFIN\b|\bLTCG\b|\bCHCS\b")


def administrator(name: str | None) -> bool:
    """Whether a company runs other insurers' plans, by its own name or by what it is known for: it answers the claims of the plan it runs, and is no insurer beside
    it (the Veterans Administration is one of its own)."""
    key = _key(name)
    return bool(_ADMINISTRATOR.search(key)) and "VETERAN" not in key


def run_by(ev: dict) -> str | None:
    """The administrator the first payer's remittance says it sent the claim on to, where EMA lists the plan by its insurer's own name:
    the two are one cover, whose claims the administrator answers (the read of 24 Dec 2026: 18 such rows were told to find out
    which of the two covered the patient and to correct the account). None where it named no administrator."""
    to, plan = ev.get("forwarded_to"), ev.get("second_name")
    if not to or not plan or not administrator(to) or administrator(plan) or same_insurer(to, plan):
        return None
    return " ".join(str(to).split())


def run_by_words(ev: dict, second: str) -> str | None:
    """That the two names are one cover (run_by), as a step."""
    runs = run_by(ev)
    return (f"{runs} runs plans for other insurers and answers their claims, so one call to it or to {second} covers both. Nothing on the patient's "
            f"account needs changing, unless it says that the plan is not {_poss(second)}.") if runs else None


def sent_to(ev: dict) -> str:
    """Whom the first payer forwarded the claim to, in a sentence that has named the second payer already."""
    runs = run_by(ev)
    return f"{runs}, its administrator," if runs else "it"


def two_named(ev: dict) -> tuple[str, str] | None:
    """(The insurer the first payer's remittance says it sent the claim on to, the second payer EMA lists) where the two are not
    one company, else None. The claim is with the first of the two: every sentence that names the second payer names it. An
    administrator is not another insurer (run_by)."""
    if not ev.get("second_differs") or not ev.get("forwarded_to") or run_by(ev):
        return None
    return str(ev["forwarded_to"]), called(ev.get("second_payer"), ev.get("second_name"))


def went_elsewhere(fx: dict) -> str | None:
    """The insurer the newest claim on file to a second payer went to, where it is another company than the second payer EMA lists: its
    name, else None (the read of 24 Dec 2026: five shares went to one insurer, EMA lists another whose name begins alike, and the step
    asked that one for a claim it never got). Two of a group of many insurers are told apart by the first word of their names."""
    from . import states as S
    from .codes import shared_group
    sends = [s for s in fx.get("s837") or [] if s.get("resp") == "S" and s.get("date") and s.get("payer")]
    if not sends or two_named(S._ev(fx["item"])):
        return None
    last = max(sends, key=lambda s: s["date"])
    to, listed = S._837_payer(last)[0], S._ev(fx["item"]).get("second_payer")
    if not listed or to in ("", "Unknown"):
        return None
    name, said = S.second_payer_named(fx)[0], S.name_words(last["payer"])
    if S._same_payer(to, listed) and not (shared_group(listed) and _key(name).split()[:1] != _key(said).split()[:1]):
        return None
    return said


# Every Blue Cross Blue Shield plan is a company of its own, though the item's group holds them all under one name ("Anthem / BCBS"). The
# names below are the plans of states where Anthem is not the Blue plan, and the brands other Blue companies use (public knowledge).
_OTHER_BLUE = re.compile(
    r"\b(?:ALABAMA|ALASKA|ARIZONA|ARKANSAS|DELAWARE|FLORIDA|HAWAII|IDAHO|ILLINOIS|IOWA|KANSAS|LOUISIANA|MARYLAND|MASSACHUSETTS|MICHIGAN|MINNESOTA|"
    r"MISSISSIPPI|MONTANA|NEBRASKA|NEW JERSEY|NEW MEXICO|NORTH CAROLINA|NORTH DAKOTA|OKLAHOMA|OREGON|PENNSYLVANIA|RHODE ISLAND|SOUTH CAROLINA|"
    r"SOUTH DAKOTA|TENNESSEE|TEXAS|UTAH|VERMONT|WASHINGTON|WEST VIRGINIA|WYOMING|HCSC|HEALTH CARE SERVICE|HIGHMARK|REGENCE|CAREFIRST|PREMERA|"
    r"WELLMARK|EXCELLUS|HORIZON)\b")


def blue_plan(ev: dict) -> str | None:
    """The Blue plan the first payer's remittance says it sent the claim on to, where that plan is not Anthem's ('BLUE CROSS BLUE SHIELD
    OF ILLINOIS'), else None: it is the company to ask, and the group's filing limit (the item's day) is not its own."""
    name = " ".join(str(ev.get("forwarded_to") or "").split())
    if "BCBS" not in str(ev.get("second_payer") or "") or two_named(ev) or run_by(ev) or "ANTHEM" in name.upper():
        return None
    return name if _OTHER_BLUE.search(name.upper()) else None


def limit_of(ev: dict) -> str:
    """Whose filing limit the item's day is, for the end of a sentence with that day in it (of a payer that has answered the claim before, the
    limit to look at an answer again where that is the later one: Detector.run_secondary_not_billed)."""
    kind = "limit to look at an answer again" if (ev.get("second_before") or {}).get("look_again") else "filing limit"
    return f"its {kind}" if not blue_plan(ev) else f"{_poss(ev.get('second_payer'))} {kind} (its own is not on file)"


def two_named_words(f: dict, ev: dict) -> str | None:
    """What to do where the two differ (two_named), as one sentence."""
    from . import states as S
    got = two_named(ev)
    if not got:
        return None
    first = S.first_words(f)
    return (f"{first} forwarded this claim to {got[0]}: ask {got[0]} for its answer on the share. EMA lists {got[1]} as the second payer: bill that one "
            f"only if {got[0]} did not cover the patient on {S.day(f.get('service_date'))}")


# --------------------------------------------------------------------------------------- the rows that are the item's own
# work with the first payer: it has answered this service and paid (or put it on the patient), so none of it is work on the
# share it left
_FIRST_WORK = ("corrected", "appeal", "reprocess", "records", "resubmitted")


def own_facts(fx: dict) -> None:
    """Leaves in the item's facts (`fx`, changed in place, read by the state and by the pages) only what stands on its own
    service. EMA's A/R rows reach an item by its bill, so a follow-up date, a claim action or a billing note of the claim's
    other line stood on this one ("appeal" beside a share nobody ever billed): a mark counts for the line it stands on, except
    an action that says the claim went to the second payer, which carries every line. And the first payer has answered: a
    corrected claim, an appeal or a request to reprocess at the first payer, or a follow-up date set before it answered, is
    never work on the share a second payer owes (the read of 24 Dec 2026)."""
    from . import states as S
    f = fx["item"]
    if f.get("signal") != "SECONDARY_NOT_BILLED":
        return
    day0 = str(f.get("payment_date") or "")[:10]
    svc = str(f.get("service_date") or "")[:10]
    mine = {(svc, c) for c in (f.get("procedure_code"), f.get("original_procedure_code")) if c}
    mine |= {(str(ln.get("svc") or "")[:10], ln.get("cpt")) for ln in fx["ema"]["lines"]}
    rows = []
    for a in fx.get("ar") or []:
        kind = S.action_kind(a.get("action"))
        off: dict = {}
        if a.get("cpt") and a.get("svc") and (str(a["svc"])[:10], a["cpt"]) not in mine:
            off = {"has_note": 0, "follow_up": None, **({"action": None} if kind != "secondary" else {})}
        elif not str(a.get("coverage") or "").lower().startswith("secondary"):
            if kind in _FIRST_WORK:
                off = {"action": None, "follow_up": None}       # (the day set beside it is the day to look at that work again)
            how = str(a.get("hist_worked_how") or "").split(",")
            set_on = str((a.get("hist_worked_on") if "follow_up" in how else None if a.get("hist_worked_on") else a.get("hist_first_seen")) or "")[:10]
            if a.get("follow_up") and set_on and day0 and set_on < day0:
                off["follow_up"] = None
        rows.append(dict(a, **off) if off else a)
    fx["ar"] = rows
    if any(S.action_kind(e.get("value")) in _FIRST_WORK for e in fx["ema"].get("events") or []):
        # (EMA's Production marks stand on the whole claim: the first payer's work on it is never the second payer's)
        fx["ema"] = dict(fx["ema"], events=[e for e in fx["ema"]["events"] if S.action_kind(e.get("value")) not in _FIRST_WORK])


# --------------------------------------------------------------------- what the claim's other lines hold against the share
LEFT_SIZE = "left_on_claim"     # the size of a share part of which the claim's other lines already cover (states._size)


def from_the_first(fx: dict, p: dict) -> bool:
    """Whether EMA made a posting from the remittance on which the item's own payer answered the claim as the one that pays first, whatever name
    EMA posted it under (1 Jan 2027: a plan's own payment under its company's name, which was the second plan's too, had closed the share as paid)."""
    from . import states as S
    if not p.get("trace_key"):
        return False                        # (a posting no remittance on file stands behind)
    on = [x for x in [*fx["r835"]["rows"], *(fx["r835"].get("bill_rows") or [])] if x.get("tk") == p["trace_key"]]
    return any(str(x.get("status")) in ("1", "19") and S._same_payer(S.row_group(x)[0], fx["item"].get("payer_group")) for x in on) \
        and not any(str(x.get("status")) in ("2", "3", "20", "21") for x in on)


def _of_second(fx: dict, p: dict) -> bool:
    """Whether a posting of EMA's is the item's second payer's: the payer EMA holds as the line's second, else its insurer."""
    from . import states as S
    f = fx["item"]
    if from_the_first(fx, p):
        return False
    if p.get("role") in ("primary", "secondary"):
        return p["role"] == "secondary"
    grp = p.get("group") or S.row_group({"payer": p.get("payer")})[0]
    if not p.get("payer") or S._same_payer(grp, f.get("payer_group")):
        return False
    named = {_key(ln.get("secondary_payer")) for ln in fx["ema"]["lines"] if ln.get("secondary_payer")}
    return _key(p["payer"]) in named or S._from_second(f, grp, S._ev(f).get("second_payer"))


def covered(fx: dict) -> dict | None:
    """What the patient and the second payer paid on the claim's OTHER lines beyond those lines' own shares, counted against
    this line's: {'cents': counted here, 'left': what is still open of the item, 'rows': the proof}, or None where nothing is.
    A first payer that answers a claim again often moves the deductible from one line to another: the patient had paid it on the
    first line, EMA keeps that payment there, and this line showed the whole deductible open again (two items of 24 Dec 2026;
    a third stood beside the credit row the same payment made). Counted only where the first payer's newest answer left that
    line less than an earlier one had, or where EMA's own line shows the credit; never the first payer's own money. The claim's
    open lines take from it in one fixed order, so two items of one claim never count the same dollar twice."""
    from . import states as S
    f = fx["item"]
    lines = fx["ema"].get("claim_lines") or []
    own = {(ln["link"], ln["svc"], ln["cpt"]) for ln in fx["ema"]["lines"]}
    first = f.get("payer_group")
    if len(own) != 1 or len(lines) < 2 or not first:
        return None

    def shares(rows: list[dict]) -> dict:
        got: dict[tuple, dict] = {}
        for x in rows:
            if x.get("line_key") and str(x.get("status")) in ("1", "19") and x.get("svc") and S._same_payer(S.row_group(x)[0], first):
                part = sum(a or 0 for g, c, a in x.get("adj") or [] if g == "PR" and c in S.SHARE_CODES + ("187",))
                by = got.setdefault((str(x["svc"])[:10], x.get("ocode") or x.get("code")), {})
                at = (str(x.get("date") or "")[:10], x.get("claim_key") or "")
                by[at] = by.get(at, 0) + part
        return got
    bill = fx["r835"].get("bill_rows") or []
    said, now = shares(bill), {k: max(by.items())[1] for k, by in shares(S.standing_rows(bill)).items()}
    paid: dict[tuple, int] = {}
    for p in fx["ema"].get("claim_pays") or []:
        if (p.get("cents") or 0) > 0 and _of_second(fx, p):
            at = (p["link"], p["svc"], p["cpt"])
            paid[at] = paid.get(at, 0) + p["cents"]
    pool, need, rows = 0, [], []
    for ln in sorted(lines, key=lambda x: (str(x["svc"]), str(x["cpt"]), x["link"])):
        at, k = (ln["link"], ln["svc"], ln["cpt"]), (str(ln["svc"])[:10], ln["cpt"])
        if k not in now:
            continue
        got = max(ln.get("pat_paid") or 0, 0) + paid.get(at, 0)
        # only the patient's own money can be over there: what the second payer posted on another line has its rule
        # (states._second_paid_on_claim: SB5, N2, N5), which asks for more than a credit
        over = got - max(now[k], 0)
        over = min(over, max(ln.get("pat_paid") or 0, 0)) if over > 0 else over
        credit = max(-(ln.get("balance") or 0), 0)
        if at not in own and over > 0 and (max(said[k].values()) > now[k] + S.SLACK_CENTS or credit > 0):
            over = min(over, credit) if credit else over
            pool += over
            who = " and ".join(w for w, c in (("the patient", ln.get("pat_paid") or 0), ("the second payer", paid.get(at, 0))) if c > 0)
            when = max(said[k])[0]
            rows.append({"source": "production", "kind": "payment", "date": None,
                         "text": f"EMA shows {S.usd(got)} paid by {who} on the claim's {ln['cpt']} line, whose own share is {S.usd(max(now[k], 0))} "
                                 f"by {whose(first)} newest answer ({S.day(when)}): {S.usd(over)} of it is left for the claim's other lines"})
        elif over < 0 and (at in own or (ln.get("balance") or 0) > 0):
            need.append((at in own, -over))
    take = 0
    for is_own, cents in need:
        got = min(pool, cents)
        pool -= got
        if is_own:
            take, own_need = got, cents
            break
    if take <= 0:
        return None
    return {"cents": take, "left": min(int(f.get("shortfall_cents") or 0), own_need - take), "rows": rows}


# ------------------------------------------------------------------------------ the second payer's answers already on file
ZERO = "second_answered_zero"           # its $0 answer is posted in EMA: open it and read the reason
LEFT_OUT = "second_left_this_line"      # it paid the claim's other lines and nothing on this one: open its answer
SKIPS = "second_skips_deductible"       # its plan does not cover the deductible: the patient's to pay
NOT_SENT = "second_claim_not_seen"      # EMA lists a claim to it that no claim file shows was sent
COVERED = "share_covered_on_claim"      # what was paid on the claim's other lines covers the share: nothing is owed
_QMB = re.compile(r"\bN78[123]\b")


def never_the_patients(fx: dict) -> bool:
    """Whether the share may never be billed to the patient: a Medicaid plan is the second payer or paid first, or the first
    payer's remittance says that the patient is a Qualified Medicare Beneficiary (N781, N782, N783)."""
    from . import states as S
    f, ev = fx["item"], S._ev(fx["item"])
    return ev.get("second_payer_kind") == "medicaid" or f.get("payer_kind") == "medicaid" or any(
        _QMB.search(f"{x.get('rmk') or ''} {x.get('crmk') or ''}") for x in (fx.get("r835") or {}).get("rows") or [])


def share_parts(fx: dict) -> dict[str, int]:
    """What the first payer's own line left the patient, by kind: {'1': the deductible, '2': the coinsurance, '3': the copay}."""
    f = fx["item"]
    own = next((x for x in (fx.get("r835") or {}).get("rows") or [] if x.get("line_key") and x["line_key"] == f.get("line_key")), None)
    out: dict[str, int] = {}
    for g, c, a in (own or {}).get("adj") or []:
        if g == "PR" and c in ("1", "2", "3") and (a or 0) > 0:
            out[c] = out.get(c, 0) + a
    return out


def answered_on(p: dict) -> str:
    """The day of an answer EMA posted: its remittance's, where the one whose number the posting carries is on file, for EMA posts it days
    later (an answer from before the first payer paid, posted after it, had read as one to that payment: 30 Dec 2026); else the day posted."""
    return min(filter(None, (str(p.get(k) or "")[:10] for k in ("posted", "trace_date"))), default="")


def on_other_lines(fx: dict, since: str) -> dict | None:
    """What the second payer paid on the claim's other lines from `since` on, by EMA's postings, else by its remittances:
    {'cents', 'codes', 'date', 'source'}, or None. It has answered the claim then, whatever is missing on this line."""
    from . import states as S
    f = fx["item"]
    got = [(p["cents"], p.get("cpt"), str(p.get("posted") or "")[:10], "production") for p in fx["ema"].get("claim_pays") or []
           if (p.get("cents") or 0) > 0 and answered_on(p) >= since and _of_second(fx, p)]
    if not got:
        mine = {(str(f.get("service_date") or "")[:10], c) for c in (f.get("procedure_code"), f.get("original_procedure_code")) if c}
        got = [(x["paid"], x.get("code"), str(x.get("date") or "")[:10], "835") for x in fx["r835"].get("bill_rows") or []
               if x.get("line_key") and (x.get("paid") or 0) > 0 and str(x.get("date") or "")[:10] >= since and str(x.get("status")) != "22"
               and (str(x.get("svc") or "")[:10], x.get("code")) not in mine
               and S._from_second(f, S.row_group(x)[0], S._ev(f).get("second_payer"))]
    if not got:
        return None
    return {"cents": sum(g[0] for g in got), "codes": sorted({str(g[1]) for g in got if g[1]}), "date": min(g[2] for g in got),
            "source": got[0][3]}


def left_on_other_bill(name: str, other: dict) -> tuple[str, dict]:
    """What the second payer did with the deductible on the patient's other bill of the year (evidence 'second_deductible'), in words,
    and the row that proves it."""
    from . import states as S
    did = (f"on this patient's bill of {S.day(other['svc'])} {name} paid " + (f"the coinsurance ({S.usd(other['coinsurance_cents'])}) and not the "
           f"deductible ({S.usd(other['deductible_cents'])})" if other.get("coinsurance_cents") else
           f"nothing of the deductible ({S.usd(other['deductible_cents'])})") + (", which the patient paid" if other.get("patient_paid") else ""))
    return did, {"source": "production", "kind": "history", "date": other.get("on"), "text": did}


def answered(res: dict, fx: dict, work_ev: list, today: str, put, past_all: bool) -> dict | None:
    """The state of a share whose second payer has answered already, though its answer brought this line no money and no
    remittance (so detection reads "never billed"): see each rule's own line above. None where nothing on file answers it, or
    where work went to the second payer after that answer (the claim sent to it again waits as any other)."""
    from . import states as S
    f, ev = fx["item"], S._ev(fx["item"])
    since = str(f.get("payment_date") or "")[:10]
    if not since:
        return None
    name, owed = S.second_payer_named(fx)[0], int(f.get("shortfall_cents") or 0)
    share = ev.get("share") or "share"
    got = covered(fx)
    if got and got["left"] <= S.SLACK_CENTS:
        res["proof"] = {"rule": COVERED, "cents": 0, "date": None, "payer": None, "source": "production", "text": got["rows"][0]["text"]}
        return put("done", COVERED, f"Nothing is open: {got['rows'][0]['text']}, and it covers this line's {S.usd(got['cents'])}", got["rows"])
    if got:
        S._size(res, got["left"], LEFT_SIZE)
        res["covered"] = {"cents": got["cents"], "rows": got["rows"]}
        owed = got["left"]
    known = [e for e in work_ev if e.get("kind") not in ("note", "follow_up")]

    def worked_after(day_: str) -> bool:
        return any(str(e.get("date") or "")[:10] > day_ for e in known)
    # (an answer that came since and went by the first payer's old one is no answer to this share: only what came after it is)
    blind = answered_early(fx)
    blind = blind if blind and blind.get("since") else None
    after = S._add(blind["on"], 1) if blind else since
    posted = [p for p in fx["ema"]["pays"] if not (p.get("cents") or 0) and p.get("posted") and _of_second(fx, p)]
    zero = sorted(str(p["posted"])[:10] for p in posted if answered_on(p) >= after)
    sisters = on_other_lines(fx, after)
    patients = share == "deductible" and not never_the_patients(fx)
    other = ev.get("second_deductible") if patients else None
    if patients and (sisters or other) and not worked_after(sisters["date"] if sisters else since):
        if sisters:
            did = f"{name} paid {S.usd(sisters['cents'])} on this claim's {', '.join(sisters['codes'])} ({S.day(sisters['date'])}) and left this deductible"
            row = {"source": sisters["source"], "kind": "answer", "date": sisters["date"], "text": did}
        else:
            did, row = left_on_other_bill(name, other)
        res["skips"] = {"by": "claim" if sisters else "bill", **(sisters or other), "zero": zero[-1] if zero else None}
        res["appeal_block"] = "bill"
        return put("work_now", SKIPS, f"Bill the patient {S.usd(owed)}: {whose(name)} plan does not cover the deductible: {did}", [row], size=owed)
    if past_all:
        return None
    if zero and not worked_after(zero[-1]):
        # EMA has moved the share to the patient's own account since that answer: nothing is left to do
        moved, more = S.patient_side_in_ema(fx, res, owed, put)
        if isinstance(moved, dict):
            return moved
        res["second_said"] = {"on": zero[-1], "source": "production"}
        res["appeal_block"] = "answered"
        return put("work_now", ZERO, f"EMA posted {whose(name)} answer on {S.day(zero[-1])} with $0, and no remittance of it is on file. "
                   f"Open it in EMA and read the reason ({S.usd(owed)}, {share})"
                   + ("; if the plan does not cover the deductible, bill the patient" if patients else ""),
                   [{"source": "production", "kind": "answer", "date": zero[-1], "text": f"EMA posted {whose(name)} answer on {S.day(zero[-1])}: $0.00"}] + more)
    if sisters and not worked_after(sisters["date"]):
        res["second_said"] = {"on": sisters["date"], **{k: sisters[k] for k in ("cents", "codes", "source")}}
        res["appeal_block"] = "answered"
        did = f"{name} answered this claim on {S.day(sisters['date'])}: it paid {S.usd(sisters['cents'])} on {', '.join(sisters['codes'])}"
        return put("work_now", LEFT_OUT, f"{did} and nothing on this line. Open its answer and ask why the {share} ({S.usd(owed)}) was left out",
                   [{"source": sisters["source"], "kind": "answer", "date": sisters["date"], "text": did}])
    # (where the first payer forwarded its new answer too, the second payer has it: its usual time runs first; and a billing note nobody has read
    # or a follow-up date in EMA comes before a claim that only went on with the old answer: it may say what was done about it)
    # (one that has answered since by the old answer has to look again)
    return new_answer_needed(res, fx, put, owed, remitted=bool(blind) or not ev.get("crossover"), sent_on=not work_ev) if not known else None


def answered_early(fx: dict) -> dict | None:
    """What this item's second payer had answered before the first payer left the share (evidence 'second_before'), or None: another plan's
    old answer says nothing of the one EMA holds."""
    from . import states as S
    ev = S._ev(fx["item"])
    old = ev.get("second_before")
    return old if isinstance(old, dict) and old.get("on") and (not old.get("payer") or S._same_payer(old["payer"], ev.get("second_payer"))) else None


def never_saw_the_share(fx: dict, a: dict) -> bool:
    """Whether the answer `a` to a claim for a share never looked at it (evidence 'second_before', 'since'): the second payer took the claim for one nobody
    had paid yet (AS_FIRST), or went by the first payer's old answer, by which nothing was left. So its reason bills nobody: not the patient for a visit
    the first payer paid, nor a dispute of its own. It is asked to work the claim again with the newest remittance (new_answer_needed)."""
    old = answered_early(fx) if fx["item"].get("signal") == "SECONDARY_NOT_BILLED" else None
    return bool(old and old.get("since")) and str(a.get("date") or "")[:10] <= str(old["on"])[:10]


def _first_since(ev: dict, first: str) -> str:
    """What the first payer did after the second one's early answer: it paid, or it put the whole charge on the patient and paid nothing."""
    return f"{first} answered" if ev.get("wholly_on_patient") else f"{first} paid"


def new_answer_needed(res: dict, fx: dict, put, owed: int | None = None, remitted: bool = True, sent_on: bool = True) -> dict | None:
    """The second payer answered the first payer's earlier answer (a refusal) with $0, as EMA posted it, and the first payer has paid
    since: it has to see that payment. So has one that dealt with the smaller share the first payer had left by then, or took its payment
    of it back (evidence 'second_before', Detector._snb_old_answer). Where the claim to it is Payment Pending in EMA's A/R, the same once
    nothing came in time (states._second_nothing_due): the claim it holds is the one it has answered. `remitted`: read its own remittances
    of the service too. `sent_on`: without any answer of its own, read whether the first payer sent it the claim with an answer it changed
    since (sent_before). None where nothing on file shows either."""
    from . import states as S
    f, ev = fx["item"], S._ev(fx["item"])
    since = str(f.get("payment_date") or "")[:10]
    old = answered_early(fx) if remitted else None
    if since and old and (old["known"] or old["back"]):
        name, owed = S.second_payer_named(fx)[0], int(f.get("shortfall_cents") or 0) if owed is None else owed
        first, share, on = S.first_words(f, "the first payer"), ev.get("share") or "share", S.day(old["on"])
        res["second_said"], res["appeal_block"] = dict(old, early=True), "call"
        ask = f"Send {_poss(first)} new remittance to {name} and ask it to process the {share} ({S.usd(owed)}) again"
        did = (f"{name} paid this share and took it back, and {_first_since(ev, first)} again on {S.day(since)}" if old["back"] else
               f"{whose(name)} answer of {on} was to the {S.usd(old['known'])} {first} had left by then, and {_poss(first)} answer of {S.day(since)} leaves more")
        return put("work_now", "second_needs_new_answer", f"{did}. {ask}",
                   [{"source": old["source"], "kind": "answer", "date": old["on"],
                     "text": f"{whose(name)} answer of {on}: " + (f"{S.usd(old['paid'])} of the {S.usd(old['known'])} left by then" if not old["back"] else
                                                                  "nothing of what it had paid stands")},
                    {"source": "835", "kind": "answer", "date": since,
                     "text": f"{whose(first)} answer of {S.day(since)} left the {share} ({S.usd(int(ev.get('patient_share_cents') or 0))})"}])
    if since and old and old.get("since"):
        name, owed = S.second_payer_named(fx)[0], int(f.get("shortfall_cents") or 0) if owed is None else owed
        first, share, on = S.first_words(f, "the first payer"), ev.get("share") or "share", S.day(old["on"])
        res["second_said"], res["appeal_block"] = dict(old, early=True), "call"
        if old.get("as_first"):
            return put("work_now", "second_needs_new_answer", f"{name} answered on {on} as if it paid first ({old['as_first']}) and paid nothing: it has not looked at the "
                       f"{share} {first} left. Ask it to work the claim again as the second insurer, with {_poss(first)} remittance of {S.day(since)} ({S.usd(owed)})",
                       [{"source": old["source"], "kind": "answer", "date": old["on"], "text": f"{whose(name)} remittance of {on}: $0.00, {old['as_first']}, claim status 1 "
                                                                                              "(processed as the first insurer)"},
                        {"source": "835", "kind": "answer", "date": since,
                         "text": f"{whose(first)} answer of {S.day(since)} left the {share} ({S.usd(int(ev.get('patient_share_cents') or 0))})"}])
        says, row = (("that nothing was left to pay", "all of it settled by the payer before it") if not old.get("no_payment") else
                     (f"as if {first} had paid nothing", "the whole charge taken off as its own contract's (CO-45), and no payment before it named"))
        return put("work_now", "second_needs_new_answer", f"{name} answered on {on} {says}: it went by {_poss(first)} first answer, not by "
                   f"the one of {S.day(since)}. Send {_poss(first)} new remittance to {name} and ask it to process the {share} ({S.usd(owed)}) again",
                   [{"source": old["source"], "kind": "answer", "date": old["on"], "text": f"{whose(name)} remittance of {on}: $0.00, {row}"},
                    {"source": "835", "kind": "answer", "date": since,
                     "text": f"{whose(first)} answer of {S.day(since)} left the {share} ({S.usd(int(ev.get('patient_share_cents') or 0))})"}])
    early = sorted([answered_on(p) for p in fx["ema"]["pays"] if not (p.get("cents") or 0) and p.get("posted") and _of_second(fx, p)
                    and answered_on(p) < since and (remitted or not p.get("trace_date"))]
                   + [str(r["last"])[:10] for r in fx["ema"]["reasons"] if r.get("last") and str(r["last"])[:10] < since
                      and _of_second(fx, {"payer": r.get("payer")})])
    # (its own remittance, where one is on file: a $0 answer that took another payer's answer into account, OA-23, or came from its group)
    key = (str(f.get("service_date") or "")[:10], f.get("original_procedure_code") or f.get("procedure_code"))
    own = sorted((str(x.get("date") or "")[:10], str(x.get("payer") or "")) for x in (fx.get("r835") or {}).get("rows") or []
                 if x.get("line_key") and (str(x.get("svc") or "")[:10], x.get("ocode") or x.get("code")) == key and str(x.get("date") or "")[:10] < since
                 and str(x.get("status")) != "22" and not (x.get("paid") or 0) and not S._same_payer(S.row_group(x)[0], f.get("payer_group"))
                 and (S._same_payer(S.row_group(x)[0], ev.get("second_payer")) or any(c == "23" for _g, c, _a in x.get("adj") or []))) if remitted else []
    name, owed = S.second_payer_named(fx)[0], int(f.get("shortfall_cents") or 0) if owed is None else owed
    first, share = S.first_words(f, "the first payer"), ev.get("share") or "share"
    if not since or not (early or own):
        old = sent_before(fx) if sent_on else None
        if not old:
            return None
        res["second_said"], res["appeal_block"] = dict(old, source="835", early=True), "call"
        return put("work_now", "second_needs_new_answer", f"{first} sent {name} the claim on {S.day(old['on'])} with its first answer, and changed that "
                   f"answer on {S.day(since)}. Send the new remittance to {name} and ask it to process the {share} ({S.usd(owed)}) again",
                   [{"source": "835", "kind": "answer", "date": old["on"], "text": f"{whose(first)} first answer of {S.day(old['on'])}, sent on to {old['sent']}"},
                    {"source": "835", "kind": "answer", "date": since, "text": f"{whose(first)} answer of {S.day(since)} left the {share}"}])
    on, under = own[-1] if own else (early[-1], "")
    not_its = (old or {}).get("not_its")
    # (one that said the claim is not its to pay says it of the new remittance too)
    send = "Check whether it covered the patient that day. If so, send" if not_its else "Send"
    too_early = bool((old or {}).get("too_early"))
    res["second_said"] = {"on": on, "source": "835" if own else "production", "early": True, **({"not_its": not_its} if not_its else {}),
                          **({"under": under} if under and not same_insurer(under, name) else {}), **({"too_early": True} if too_early else {})}
    res["appeal_block"] = "call"
    did = (f"its remittance of {S.day(on)} paid $0" if own else f"EMA posted its $0 answer on {S.day(on)}") + (f" ({not_its})" if not_its else "")
    came = _first_since(ev, first)
    return put("work_now", "second_needs_new_answer", f"{name} refused the claim on {S.day(on)}, before {came} on {S.day(since)}: it has not seen that "
               f"answer. Send it the claim again as second payer, with {_poss(first)} remittance, for the {share} ({S.usd(owed)})" if too_early else
               f"{name} answered before {came}: {did}, and "
               f"{came} on {S.day(since)}. {send} {_poss(first)} new remittance to {name} and ask it to process the {share} ({S.usd(owed)}) again",
               [{"source": res["second_said"]["source"], "kind": "answer", "date": on,
                 "text": f"{whose(name)} remittance of {S.day(on)}: $0.00" if own else f"EMA posted {whose(name)} answer on {S.day(on)}: $0.00"},
                {"source": "835", "kind": "answer", "date": since,
                 "text": f"{whose(first)} answer of {S.day(since)} " + ("left" if ev.get("wholly_on_patient") else "paid and left") + f" the {share}"}])


def sent_before(fx: dict) -> dict | None:
    """The first payer's newest earlier answer of the service that it sent on to another insurer itself, where the answer that stands (the item's)
    names none: {'on': its day, 'sent': the insurer it named, 'left': what it had left to the patient}, else None. That insurer holds the old
    answer, so "never billed" is untrue, and it may have paid the old share (the third comparison with the hand read, 25 Dec 2026: seven
    shares, two of them with a payment to look for first)."""
    from . import states as S
    f = fx["item"]
    since, key = str(f.get("payment_date") or "")[:10], (str(f.get("service_date") or "")[:10], f.get("original_procedure_code") or f.get("procedure_code"))
    if not since or S._ev(f).get("crossover"):
        return None
    got = [x for x in (fx.get("r835") or {}).get("rows") or [] if x.get("crossover") and x.get("line_key") and str(x.get("status")) != "22"
           and (str(x.get("svc") or "")[:10], x.get("ocode") or x.get("code")) == key and str(x.get("date") or "")[:10] < since
           and S._same_payer(S.row_group(x)[0], f.get("payer_group"))]
    if not got:
        return None
    x = max(got, key=lambda y: str(y["date"]))
    return {"on": str(x["date"])[:10], "sent": " ".join(str(x["crossover"]).split()), "left": sum(a for _c, a in S.put_on_patient(x))}


def deductible_due(res: dict, fx: dict, got: dict, put) -> dict | None:
    """A deductible sent to a second payer whose answer is due and has not come (`got`: that follow-up), where the patient's other bill of
    the year shows that its plan does not cover one (evidence 'second_deductible'): the bill to the patient, never one more
    question. None otherwise. While the wait lasts, the claim that was sent is waited for as any other."""
    from . import states as S
    f, ev = fx["item"], S._ev(fx["item"])
    other = ev.get("second_deductible")
    if not other or ev.get("share") != "deductible" or never_the_patients(fx):
        return None
    name, owed = S.second_payer_named(fx)[0], int(res.get("size_cents") if res.get("size_cents") is not None else (f.get("shortfall_cents") or 0))
    did, row = left_on_other_bill(name, other)
    said = (got.get("nothing_by") or {}).get("said")
    res["skips"], res["appeal_block"] = {"by": "bill", **other, "zero": None}, "bill"
    follow = got.get("follow_up_on")
    put("work_now", SKIPS, f"Bill the patient {S.usd(owed)}: nothing came from {name}" + (f" by {S.day(follow)}" if follow else "")
        + f", and its plan does not cover the deductible: {did}", list(got.get("evidence") or []) + [row], size=owed)
    return S.silence.mark(res, SKIPS, follow, said or f"{name} has the claim for this deductible")


def not_sent(res: dict, fx: dict, work_ev: list, put, past_all: bool) -> dict | None:
    """EMA lists a claim to the second payer (its A/R shows the share on the second payer's own claim, or a claim action says
    so) and no claim file shows that one was ever sent: the page said "never billed" and "ask about the claim billed on no
    known date" at once (eight items of the read of 24 Dec 2026). One voice: find out in EMA whether it left, else bill the
    second payer. Only where the files can say so: they run from before the first payer's answer until a week after EMA first
    showed that claim, hold the bill's own claim to the first payer, and hold none to anybody else since; and nothing else on
    file says the claim went (a person's mark, a fax, the first payer's own crossover). A bill marked in EMA since the files
    ended is a claim of its own: they say nothing of it (30 Dec 2026). None otherwise."""
    from . import settled as G, states as S
    f, ev = fx["item"], S._ev(fx["item"])
    answer = str(f.get("payment_date") or "")[:10]
    known = [e for e in work_ev if e.get("kind") not in ("note", "follow_up")]
    if past_all or not answer or ev.get("crossover") or any(e.get("kind") != "secondary" or e.get("source") not in ("ar", "production") for e in known):
        return None
    listed = [a for a in G._secondary_rows(fx, fx.get("ar") or []) if a.get("status_class") == "pending" and int(a.get("balance") or 0) > 0]
    if not known and not listed:
        return None
    shown = min([str(e.get("date") or "")[:10] for e in known if e.get("date")]
                + [str(a.get("hist_first_seen") or a.get("as_of") or "")[:10] for a in listed], default="")
    lo, hi = (fx.get("ctx") or {}).get("span_837") or (None, None)
    floor = S._add(answer, -G.SEND_LEAD_DAYS) or answer
    last = max([str(e.get("date") or "")[:10] for e in known] + [shown])
    if not shown or not lo or not hi or lo > floor or hi < (S._add(last, S.CLAIM_TRANSIT_DAYS) or last):
        return None
    sends = [s for s in fx.get("s837") or [] if s.get("freq") != "8"]
    if not any(s.get("claim_id") == f.get("patient_control_number") and s["date"] <= answer for s in sends) or G.secondary_sends(fx):
        return None
    if any(s["date"] >= floor and not (S._837_payer(s)[0] and G.same_company(S._837_payer(s)[0], f.get("payer_group"))) for s in sends):
        return None             # a claim went out since to a payer the file does not name: it may be this one
    name, owed = S.second_payer_named(fx)[0], int(f.get("shortfall_cents") or 0)
    first = S.first_words(f, "the first payer")
    res["not_sent"] = {"shown": shown, "from": lo, "to": hi}
    return put("work_now", NOT_SENT, f"EMA lists a claim to {name} for the {ev.get('share') or 'share'} ({S.usd(owed)}), and no claim file shows it was "
               f"sent. Check in EMA whether it left; if it did not, bill {name} with {_poss(first)} remittance of {S.day(answer)}",
               [{"source": "837", "kind": "sends", "date": hi,
                 "text": f"the claim files on hand run from {S.day(lo)} to {S.day(hi)} and hold no claim of this bill to a second payer"}]
               + known[:1] + [{"source": "ar", "kind": "secondary_pending", "date": str(a.get("as_of") or "")[:10],
                               "text": f"A/R of {S.day(a.get('as_of'))}: {S.usd(a.get('balance') or 0)} on {_poss(name)} claim, {a.get('status') or 'pending'}"}
                              for a in listed[:1]])


# ------------------------------------------------------------------- what detection adds from the patient's other bills
def left_it_all(det, grp: str, first: dict, second: dict, ema: dict, bill: str, left_of) -> str | None:
    """The day of the second payer's $0 answer to a bill the first payer put wholly on the deductible, where it left all of that to the
    patient: on its own remittance (its patient responsibility holds the deductible, or another group with the deductible's own reason, as
    some supplements write it: OA-1), or as EMA posted it ($0 on every line, and no
    reason of its own beside it; a bare $0 row, no answer by itself, where the patient has paid that deductible since). None where a
    line has no such answer."""
    from . import ema_checks as ec
    days = []
    for k, (_at, x) in first.items():
        owed = left_of(x)[0]
        if owed <= 100:
            continue
        if k in second:
            at, own = second[k]
            left = sum(a or 0 for _g, c, a in det.adj.get(own["line_key"], []) if c in ("1", "2", "3") and (a or 0) > 0)
            if (own.get("paid_cents") or 0) > 0 or left < owed - 100:
                return None
            days.append(at[0])
            continue
        line = ema.get((bill, *k)) or {}
        mine = [a for a in line.get("answers") or [] if ec._same_payer(a[1], grp)]
        if not mine and int(line.get("pat_paid") or 0) >= owed - 100:
            mine = [(p, g, 0, "payment") for p, g in line.get("zeros") or [] if ec._same_payer(g, grp)]
        if not mine or any(a[2] or a[3] not in ("payment", "same_check") for a in mine):
            return None
        days.append(max(a[0] for a in mine))
    return max(days, default="")[:10] or None


def other_bills(det, listed: list[tuple]) -> int:
    """Evidence 'second_deductible' on each listed share that holds a deductible: the same patient's other bill of the same
    year on which this second payer paid the coinsurance to a dollar and not the deductible, or a bill that was all deductible,
    which it answered with $0 and left to the patient ({'svc', 'coinsurance_cents' (0 for the second kind), 'deductible_cents', 'on',
    'patient_paid'}). Supplements of some plans never pay Medicare's yearly deductible, whatever
    their names say, and their answers often come on paper: its own remittance is read, and EMA's postings where EMA names it
    as that bill's second payer. A bill of the year on which it did pay a deductible says its plan covers one: no evidence. The yearly
    deductible is one for all of Original Medicare: the other bill may have gone to its contractor of another state (the second read of 24
    Dec 2026). A coinsurance paid only in part shows it where the patient paid the deductible.
    `det`: the run; `listed`: (finding id, the first payer's line, the second payer's group). The items marked."""
    from . import ema_checks as ec, stakes
    from .detect import bill_of

    def same_first(x: dict, l: dict) -> bool:
        return ec._same_payer(x.get("payer_group"), l.get("payer_group")) or x.get("payer_kind") == l.get("payer_kind") == "medicare"

    def left_of(x: dict) -> tuple[int, int]:
        got = {"1": 0, "2": 0, "3": 0}
        for g, c, a in det.adj.get(x["line_key"], []):
            if g == "PR" and c in got and (a or 0) > 0:
                got[c] += a
        return got["1"], got["2"] + got["3"]
    rows = [(fid, l, grp) for fid, l, grp in listed if fid in det.findings and left_of(l)[0] > 100]
    if not rows:
        return 0
    people = stakes.patient_claims(det, sorted({l["claim_key"] for _f, l, _g in rows}), "snb_ded")
    by_bill = det._bills_index()
    cases, keys = [], set()
    for fid, l, grp in rows:
        own, year = bill_of(l.get("patient_control_number")), str(l.get("service_date") or "")[:4]
        bills = {bill_of(x.get("patient_control_number")) for ck in people.get(l["claim_key"], ()) for x in det.lines_by_claim.get(ck, ())[:1]}
        for b in sorted(bills - {own, ""}):
            first: dict[tuple, tuple] = {}
            second: dict[tuple, tuple] = {}
            for x in by_bill.get(b, ()):
                k = (x.get("service_date") or "", x.get("original_procedure_code") or x.get("procedure_code"))
                at = (x.get("payment_date") or x.get("txn_payment_date") or "", x["line_key"])
                if not k[0].startswith(year or "?") or x.get("claim_status_code") == "22":
                    continue
                side = (first if x.get("claim_status_code") in ("1", "19") and same_first(x, l) else
                        second if x.get("payer_group") and ec._same_payer(x["payer_group"], grp) else None)
                if side is not None and (k not in side or at > side[k][0]):
                    side[k] = (at, x)
            ded, coins = (sum(c) for c in zip(*(left_of(x) for _at, x in first.values()))) if first else (0, 0)
            if ded > 100:
                cases.append((fid, b, first, second, ded, coins))
                keys |= {(b, *k) for k in first}
    ema = det._ema_lines_for(sorted(keys)) if keys else {}
    said: dict[str, list] = {}
    groups = {fid: grp for fid, _l, grp in rows}
    for fid, b, first, second, ded, coins in cases:
        name = json.loads(det.findings[fid].get("evidence") or "{}").get("second_name")
        lines = [e for e in (ema.get((b, *k)) for k in first) if e and same_insurer(e.get("secondary_payer"), name)]
        by_835 = sum(int(x.get("paid_cents") or 0) for _at, x in second.values())
        by_ema = sum(int(e.get("other_paid") or 0) for e in lines)
        paid = max(by_835, by_ema)
        if coins <= 100:
            # a bill that was nothing but the deductible: a payment covers one, and a $0 answer that puts it on the patient does not. A
            # $0 answer with a reason of its own (a denial) shows neither
            zero = None if paid > 100 else left_it_all(det, groups[fid], first, second, ema, b, left_of)
            if paid > 100 or zero:
                said.setdefault(fid, []).append({"covers": paid > 100, "svc": min(k[0] for k in first), "coinsurance_cents": 0,
                                                 "deductible_cents": ded, "on": zero,
                                                 "patient_paid": sum(int(e.get("pat_paid") or 0) for e in lines) >= ded - 100})
            continue
        if paid <= 100 or paid < coins - 100 and sum(int(e.get("pat_paid") or 0) for e in lines) < ded - 100:
            continue            # it paid nothing, or less than the coinsurance and nobody the deductible: nothing shown of it
        on = max([at[0] for at, x in second.values() if (x.get("paid_cents") or 0) > 0] if by_835 >= by_ema else
                 [a[0] for e in lines for a in e.get("answers") or [] if (a[2] or 0) > 0], default="")
        said.setdefault(fid, []).append({"covers": paid > coins + 100, "svc": min(k[0] for k in first), "coinsurance_cents": coins,
                                         "deductible_cents": ded, "on": on[:10] or None,
                                         "patient_paid": sum(int(e.get("pat_paid") or 0) for e in lines) >= ded - 100})
    done = 0
    for fid, got in said.items():
        if any(g["covers"] for g in got):
            continue
        f = det.findings[fid]
        best = max(got, key=lambda g: (g["patient_paid"], g["svc"]))
        f["evidence"] = json.dumps(dict(json.loads(f.get("evidence") or "{}"),
                                        second_deductible={k: v for k, v in best.items() if k != "covers"}), default=str)
        done += 1
    return done


def one_piece(det, listed: list[tuple]) -> int:
    """Evidence 'claim_share' ({'lines', 'cents'}) on every listed line of a claim that has two or more waiting for the same
    second payer: they are one call or one claim, and each line's page says so with the claim's whole open share (the read of
    24 Dec 2026: five rows of one claim read as five calls). What is the patient's by the plan's own rule is not among them
    (the read of 29 Dec 2026: "$220.48 in all" where $2.56 was the plan's). The items marked."""
    from .detect import bill_of
    by: dict[tuple, list] = {}
    for fid, l, grp in listed:
        if fid in det.findings and bill_of(l.get("patient_control_number")):
            by.setdefault((bill_of(l["patient_control_number"]), grp), []).append(fid)
    done, theirs = 0, {}
    for fid, l, _grp in listed:
        # a deductible this plan leaves to the patient (other_bills) waits for no answer: only the rest of the line does
        if fid in det.findings and '"second_deductible"' in (det.findings[fid].get("evidence") or ""):
            theirs[fid] = sum(a or 0 for g, c, a in det.adj.get(l["line_key"], []) if g == "PR" and c == "1")
    for fids in by.values():
        of = {x: int(det.findings[x].get("shortfall_cents") or 0) - theirs.get(x, 0) for x in fids}
        fids = [x for x in fids if x not in theirs or of[x] > 0]
        if len(fids) < 2:
            continue
        cents = sum(of[x] for x in fids)
        for x in fids:
            f = det.findings[x]
            f["evidence"] = json.dumps(dict(json.loads(f.get("evidence") or "{}"), claim_share={"lines": len(fids), "cents": cents}), default=str)
            done += 1
    return done


CLOSED = "second_closed_in_ema"


def visit_closed(fx: dict, work: list, put) -> dict | None:
    """A claim to the visit's second payer that nobody answered, where EMA's books closed the visit after it went out (evidence
    'visit_closed', ema_checks.claim_answers): nothing is open, so there is nobody to call (the read of 29 Dec 2026: two claims on the list
    whose visits were long closed in EMA). Written off with a payer's reason: a person's decision on the whole visit, as the first
    payer's denial of the same visit is read (settled.staff_writeoff), for the owner's list of staff write-offs. Taken off as
    contractual: the answer as EMA holds it. Never one a person worked or set back to do since, or whose write-off the owner pursues."""
    from . import settled as G, states as S
    f = fx["item"]
    got = S._ev(f).get("visit_closed")
    if f.get("signal") != "NO_ANSWER" or not isinstance(got, dict) or not got.get("on"):
        return None
    on, codes, off = str(got["on"])[:10], [str(c) for c in got.get("codes") or []], got.get("by") == "write_off"
    if off and not G.switch_on(fx, "staff_writeoffs") or G._manual_since(fx, on) or any(str(e.get("date") or "")[:10] > on for e in work):
        return None
    if G._owner_pursues(fx, [dict(zip(("grp", "code"), c.split("-", 1))) for c in codes if "-" in c]):
        return None
    to, said = S.payer_words(f), ", ".join(codes)
    rows = [{"source": "production", "kind": "write_off", "date": on,
             "text": f"{'Written off' if off else 'Taken off as contractual'} in EMA on {S.day(on)} ({said}), after the claim went to {to}: nothing open on "
                     "the visit"}]
    if off:
        return put("accepted", "staff_writeoff", f"A person wrote this visit off in EMA on {S.day(on)} ({said}, {S.usd(int(got.get('cents') or 0))}), after the "
                   f"claim went to {to} and with no answer of {to} on file: that person's decision, on the owner's list of staff write-offs", rows)
    left = S._ev(f).get("second_payer_left_cents")
    return put("done", CLOSED, (f"{S.usd(int(left))} was left for {to}. " if left else "") + f"On {S.day(on)}, after the claim went to {to}, EMA took the rest "
               f"off as contractual ({said}), and nothing is open on the visit. No remittance of {to} is on file: EMA's posting is the record of its answer", rows)


# ---------------------------------------------------------------- not due yet, then not known: what no file can show yet
UNSEEN_WAIT = "second_unseen_wait"
# the automatic Work now states that rest on "nothing came from the second payer": the only ones unseen reads again
_OPEN = ("open", "open_late", usual_limit.RULE)           # simply open: inside its limit, in a later window, or past a limit nobody confirmed
_NOTHING_CAME = (*_OPEN, "follow_up_due", "note_unread")


def reach(fx: dict) -> str:
    """The day EMA's postings on file run to for the item's own service: the newest Production report that holds its line, or
    covers its date of service, or was exported by posting date ('' where none does). A payment posted after it is not on
    file, however fresh another report is."""
    svc = str(fx["item"].get("service_date") or "")[:10]
    days = [str(ln.get("as_of") or "")[:10] for ln in fx["ema"]["lines"]]
    for b in (fx.get("ctx") or {}).get("boxes") or []:
        if b.get("scope") == "posted" or (svc and str(b.get("svc_lo") or "") <= svc <= str(b.get("svc_hi") or "")):
            days.append(str(b.get("as_of") or "")[:10])
    return max(days, default="")


def asked(fx: dict, res: dict | None = None) -> tuple[str, bool] | None:
    """(The day the claim reached the second payer, whether the first payer sent it on itself), or None where nothing says it
    did: a person's or EMA's bill to it (`res`: the state's own work), else the first payer's crossover."""
    from . import states as S
    f, ev = fx["item"], S._ev(fx["item"])
    work = (res or {}).get("work") or {}
    if work.get("kind") in ("secondary", "billed", "sent", "fax") and work.get("date"):
        return str(work["date"])[:10], False
    if ev.get("crossover"):
        return str(ev.get("forwarded_on") or f.get("payment_date") or "")[:10], True
    return None


def _sends_remittances(fx: dict, name: str) -> bool:
    """Whether a remittance of this insurer is on file: then its payment would come with one."""
    return any(same_insurer(n, name) for n in ((fx.get("ctx") or {}).get("second_pay") or {}).get("senders") or [])


def unseen(fx: dict, res: dict, today: str) -> None:
    """A share the second payer has for payment, listed as work because nothing came from it, where its payment could not be
    seen yet (the read of 24 Dec 2026: 13 items of a payer whose money no remittance ever carried, EMA's reports ending two
    weeks after the first payer sent the claim on). The payer's own record says whether its payments come without a
    remittance and how long after the first payer's EMA posts them (way_of). Until EMA's report reaches that day (reach) the
    share waits while the day is ahead. Once the day has passed it is work only where EMA's reports reached it (silence.hold decides that
    for every item listed because nothing came back), and its step looks for the payment in EMA first. `res` is changed in place."""
    from . import states as S
    f, ev = fx["item"], S._ev(fx["item"])
    if f.get("signal") != "SECONDARY_NOT_BILLED" or res.get("work_state") != "work_now" or res.get("rule") not in _NOTHING_CAME:
        return
    got = asked(fx, res)
    if not got or not got[0]:
        return
    day0, sent_on = got
    name = S.second_payer_named(fx)[0]
    way = way_of(fx)
    first = S.first_words(f)
    did = (f"{first} sent the claim on to {_poss(name) + ' administrator' if run_by(ev) else name} on {S.day(day0)}" if sent_on else
           f"{name} was billed on {S.day(day0)}")
    note = "; EMA has a billing note on this line: read it" if any(e.get("kind") == "note" for e in res.get("evidence") or []) else ""
    if ev.get("ema_line_on_file") is False:
        if way["paper"] if way else not _sends_remittances(fx, name):
            why = "pays without an electronic remittance" if way else "has never sent a remittance on file here"
            row = {"source": "production", "kind": "history", "date": reach(fx) or None,
                   "text": f"EMA's Production reports on file hold no line of this bill; {name} {why}"}
            due = S._add(day0, way["days"]) if way else None
            res["second_unseen"] = {"why": "no_line", "asked": day0, "sent_on": sent_on, "due": due, "paper": bool(way)}
            follow = S.margin_cap(due, day0, S._deadline(f)[0]) if due else None
            if follow and follow >= today:
                _set(res, "waiting", UNSEEN_WAIT, f"Not due yet: {did}, and it {why}; EMA's reports on file hold nothing of this bill: look in EMA on "
                     f"{S.day(follow)}{note}", [row], "waiting", follow)
            else:
                res["evidence"] = [row] + list(res.get("evidence") or [])
        return
    seen = reach(fx)
    due = S._add(day0, way["days"]) if way and way["paper"] else None
    if due and seen and seen >= due:
        # the report reached that day and shows no payment: work, and EMA's own posting is looked for before anybody calls
        res["second_unseen"] = {"why": "covered", "asked": day0, "sent_on": sent_on, "due": due, "seen": seen, "days": way["days"]}
    if not due or not seen or seen >= due:
        return
    row = {"source": "production", "kind": "history", "date": seen,
           "text": f"{name} pays without an electronic remittance ({way['n']} claims it paid as second payer in EMA"
                   + (", by its group's record" if way["by"] == "group" else "") + f"); its payment is usually posted within {way['days']} days "
                   f"of the first payer's, by {S.day(due)}; EMA's report on file ends on {S.day(seen)}"}
    ends = f"this payer pays without an electronic remittance; EMA's report of {S.day(seen)} ends before its payment would show"
    res["second_unseen"] = {"why": "ends_before", "asked": day0, "sent_on": sent_on, "due": due, "seen": seen, "days": way["days"]}
    follow = S.margin_cap(due, day0, S._deadline(f)[0])
    if follow and follow >= today:
        _set(res, "waiting", UNSEEN_WAIT, f"Not due yet: {did}, and {ends}: check on {S.day(follow)}{note}",
             [row], "waiting", follow)
        return
    # the day has passed (or the filing limit is near) and EMA's report has not reached it. Until 29 Dec 2026 such a share was work; 77 in
    # 100 forwarded claims with nothing back by day 10 were answered by day 45, so it cannot be checked until a report reaches that day
    # (silence.hold), and only a share near its filing limit stays listed: the step looks for its payment in EMA first
    res["second_unseen"]["why"] = "passed"


def _set(res: dict, state: str, rule: str, basis: str, rows: list, block: str | None, follow: str | None = None) -> None:
    res.update(work_state=state, rule=rule, state_basis=basis[:300], follow_up_on=follow, appeal_block=block)
    res["evidence"] = list(rows) + list(res.get("evidence") or [])
    res.pop("bills_patient", None)


# ---------------------------------------------------------------- a second payer's "duplicate" of a share it never paid
def _as_second(fx: dict, own: dict) -> bool:
    """Whether a payer's answer to the item's service is its answer as second payer: it says so (claim status 2, 3, 20 or 21), or it is a
    denial (status 4, which names no place) that came after another company's remittance had answered the service as the payer that
    pays first."""
    from . import states as S
    return str(own.get("status")) in S.SECOND_STATUS or str(own.get("status")) == "4" and (behind(fx) or {}).get("by") == "835"


def duplicate(fx: dict) -> dict | None:
    """Why a second payer's duplicate refusal (OA-18) of the first payer's share is no duplicate, by the remittances of the
    service, or None where they do not say (the read of 24 Dec 2026). In this order:
    'restore': it paid the share and took it back: most often the first payer had also forwarded the claim itself, and the
        second payer kept one of the two; if the claim it points to never paid, its payment has to come back;
    'lesion': the first payer paid two or more lines of the code that day and the second payer paid the share of fewer: this
        line is another lesion;
    'early': the first payer first refused the service (or left another share) and paid it on a later remittance: whatever the
        second payer answered before, it cannot have paid this share;
    'plan': the two are the patient's two plans of one insurer, which took the second plan's claim for a copy of the first one's (30 Dec 2026: it
        had refused about 60 of these claims so since 2024, every one with the second plan's own member id on it, and paid about 150 others).
    A claim sent again that it answers with "prior processing information appears incorrect" (looked_again) is read as 'early' alone."""
    from . import states as S
    f = fx["item"]
    rows = [x for x in (fx.get("r835") or {}).get("rows") or [] if x.get("line_key")]
    own = next((x for x in rows if x["line_key"] == f.get("line_key")), None)
    if not (f.get("signal") == "DENIED_DUPLICATE_UNPAID" or looked_again(f)) or own is None or (own.get("paid") or 0) > 0 or not _as_second(fx, own):
        return None
    grp, svc = f.get("payer_group"), str(own.get("svc") or "")[:10]
    code = own.get("ocode") or own.get("code")
    rows = [x for x in rows if str(x.get("svc") or "")[:10] == svc and (x.get("ocode") or x.get("code")) == code]
    mine = [x for x in rows if x is not own and str(x.get("status")) in S.SECOND_STATUS and S._same_payer(S.row_group(x)[0], grp)]
    first = sorted((x for x in rows if str(x.get("status")) in ("1", "4", "19") and not S._same_payer(S.row_group(x)[0], grp)),
                   key=lambda x: (str(x.get("date") or ""), x["line_key"]))
    now = next((x for x in reversed(S.standing_rows(first)) if (x.get("paid") or 0) > 0 or _share_of(x) > 0), None)
    alone = _first_in_ema_alone(fx) if now is None else None        # (paid again since on a check whose remittance is not on file)
    if now is None and not (alone and alone["share"]) or now is not None and _share_of(now) <= 0:
        return None
    base = {k: alone[k] for k in ("first", "on", "paid", "share", "by")} if alone else \
        {"first": S.row_words(now, "the first payer"), "on": str(now.get("date") or "")[:10], "paid": int(now.get("paid") or 0), "share": _share_of(now)}
    # (what the first payer had left by a day: its newest answer of that day or before)
    by_then = lambda on: next((_share_of(x) for x in reversed(first) if str(x.get("date") or "")[:10] <= on and str(x.get("date") or "")[:10] < base["on"]), 0)  # noqa: E731
    gone = [x for x in mine if (x.get("paid") or 0) > 0 and (x.get("reversed_by") or (x.get("taken") or 0) >= x["paid"])]
    held = [x for x in S.standing_rows(mine) if (x.get("paid") or 0) - int(x.get("taken") or 0) > 0]
    if looked_again(f) and (gone or held):
        return None
    if gone and not held:
        x = max(gone, key=lambda r: str(r.get("date") or ""))
        back = [str(r.get("date") or "")[:10] for r in rows if str(r.get("status")) == "22" and S._same_payer(S.row_group(r)[0], grp)
                and str(r.get("date") or "") >= str(x.get("date") or "")]
        on = str(x.get("date") or "")[:10]
        return dict(base, kind="restore", second_paid=int(x["paid"]), second_on=on, took_on=min(back, default=None), then_left=by_then(on))
    if not gone and not held:
        # (no remittance of that payment on file: EMA's postings of the second payer's money, put on the line and taken off again)
        # (EMA posts both plans of one insurer as the primary's: the first plan's carry its name)
        posts = sorted((p for p in (fx.get("ema") or {}).get("pays") or [] if p.get("cents") and p.get("posted")
                        and (p.get("role") != "primary" or S.two_plans(f)) and (str(p.get("svc") or "")[:10], p.get("cpt")) == (svc, code)
                        and S._same_payer(p.get("group"), grp)), key=lambda p: str(p["posted"]))
        plus = next((p for p in posts if p["cents"] > 0), None)
        minus = next((p for p in posts if plus and p["cents"] < 0 and str(p["posted"]) >= str(plus["posted"])), None)
        if looked_again(f) and posts:
            return None
        if minus and sum(p["cents"] for p in posts) <= 0:
            on = str(plus["posted"])[:10]
            return dict(base, kind="restore", second_paid=int(plus["cents"]), second_on=on, took_on=str(minus["posted"])[:10], then_left=by_then(on))
        held = [p for p in posts if p["cents"] > 0]
    paid = [x for x in S.standing_rows(first) if (x.get("paid") or 0) > 0]
    # (a line the first payer had itself refused as a duplicate and then paid beside the other one is a lesion of its own, on whatever day)
    told = any(c == "18" for x in first if str(x.get("date") or "")[:10] < base["on"] and not (x.get("paid") or 0) for _g, c, _a in x.get("adj") or [])
    lines = paid if told else [x for x in paid if str(x.get("date") or "")[:10] == base["on"]]
    if len(lines) >= 2 and 0 < len(held) < len(lines):
        return dict(base, kind="lesion", lines=len(lines), second_lines=len(held), code=code, later=len({str(x.get("date") or "")[:10] for x in lines}) > 1)
    was = next((x for x in first if str(x.get("date") or "")[:10] < base["on"]
                and ((x.get("paid") or 0) <= 0 and _share_of(x) <= 0 or abs(_share_of(x) - base["share"]) > 100)), None)
    told = (S._ev(f).get("second_share") or {}).get("answered_before") if held else None
    if was is not None and (not held or told and not told["whole"]):
        return dict(base, kind="early", was_on=str(was.get("date") or "")[:10], was_paid=int(was.get("paid") or 0), was_share=_share_of(was),
                    **({"second_paid": told["paid"], "second_on": told["on"]} if told else {}))
    if S.two_plans(f) and not held and not alone and not looked_again(f) and base["first"] == plan_words(f.get("payer_group"), f.get("payer_name"), "first", f.get("payer_name")):
        return dict(base, kind="plan", own_member=(S.answered_file(fx) or {}).get("own_member"))
    return None


def looked_again(f: dict) -> bool:
    """Whether the payer answered a claim sent again with "prior processing information appears incorrect" (CARC 129) and nothing more: it notes that it looked at
    the practice's correction (N770) and points to its earlier answer, as a duplicate's refusal does."""
    return str(f.get("carc") or "") == "129"


def allows_less(fx: dict, own: list[dict], paid: dict) -> str | None:
    """Why a plan EMA holds as the line's second payer owes nothing though it answered as if it paid first: what it allows for
    the service is no more than the first payer paid (a self-funded plan after Medicare), in words; None where the remittance or
    EMA does not say so."""
    from . import states as S
    f = fx["item"]
    allowed = max((int(x.get("allowed") or 0) for x in own), default=0)
    held = any(ln.get("secondary_payer") and S._from_second(f, S.row_group({"payer": ln["secondary_payer"]})[0], f.get("payer_group"))
               for ln in fx["ema"]["lines"])
    if not held or not 0 < allowed <= int(paid.get("paid") or 0):
        return None
    return (f"EMA lists {S.payer_words(f)} as the second payer, and it allows {S.usd(allowed)} for the service, no more than that payment: it "
            "owes nothing")


def _share_of(x: dict) -> int:
    """What an answer left on the patient (deductible, coinsurance, copay), in cents."""
    from . import states as S
    return sum(a or 0 for g, c, a in x.get("adj") or [] if g == "PR" and c in S.SHARE_CODES)


def refused_again(fx: dict, res: dict) -> None:
    """A second payer's duplicate refusal listed as work: why it is no duplicate (duplicate) goes into its words and its step;
    else, where EMA's newest A/R holds the share on the patient's own account and on no payer's claim, the second payer has
    settled it: the patient's, done (the read of 24 Dec 2026: a later copy of the refusal stood on the list). So has a second plan
    of the same insurer: the practice bills the patient instead of asking it again. `res` is changed in place."""
    from . import states as S
    f = fx["item"]
    copy = f.get("signal") == "DENIED_DUPLICATE_UNPAID"
    if not (copy or looked_again(f)) or res.get("work_state") != "work_now" or res.get("rule") not in (*_OPEN, "work_answered"):
        return
    if res["rule"] == "work_answered" and str((res.get("answered") or {}).get("date") or "")[:10] != str(f.get("payment_date") or "")[:10]:
        return              # (another answer than this refusal is the one to work)
    got = duplicate(fx)
    second = f.get("payer_group") or "The second payer"
    owed = int(f.get("shortfall_cents") or 0)
    own = next((x for x in fx["r835"]["rows"] if x.get("line_key") and x["line_key"] == f.get("line_key")), None)
    if copy and not (got and got["kind"] != "plan" or own is None or f.get("payer_kind") == "medicaid" or never_the_patients(fx) or not _as_second(fx, own)):
        def put(state: str, rule: str, basis: str, rows: list | None = None, follow: str | None = None) -> dict:
            _set(res, state, rule, basis, rows or [], "paid", follow)
            return res
        S.patient_side_in_ema(fx, res, owed, put, settled_only=False)
    if got and res["work_state"] == "work_now":
        res["second_dup"] = got
        res["state_basis"] = f"{_dup_why(got, second, f)} ({S.usd(owed)})"[:300]
        res["evidence"] = [{"source": "835", "kind": "answer", "date": got["on"],
                            "text": f"{got['first']} paid {S.usd(got['paid'])} on {S.day(got['on'])} and left {S.usd(got['share'])}"}] + list(res.get("evidence") or [])


CLAIM_PAID = "second_paid_the_claims_share"      # what the second payer paid on the claim is all the first payer left on it: nothing is owed


def _paid_the_claims_share(fx: dict, owed: int) -> dict | None:
    """What the second payer that refused this line paid on the claim's other lines, where that is all the first payer left on the claim: exactly
    that sum (it answered the claim's share in one place), or, beyond those lines' own shares, at least this line's. {'paid', 'codes', 'left',
    'first', 'on', 'first_on'}, or None. Only answers that stand count, and a line the first payer paid nothing on and left no share of has no
    share to compare: the second payer's own price there covers no other line."""
    from . import states as S
    from .settled import same_company
    f = fx["item"]
    rows = [x for x in S.still_paid(fx, (fx.get("r835") or {}).get("bill_rows") or (fx.get("r835") or {}).get("rows") or []) if x.get("line_key")]
    claims, own = {x.get("claim_key") for x in S.own_rows(fx)}, set(S._service_keys(f))
    paid: dict[tuple, int] = {}
    left: dict[tuple, dict[str, int]] = {}
    on, first, first_on = "", None, ""
    for x in rows:
        k, day_ = (str(x.get("svc") or "")[:10], x.get("ocode") or x.get("code")), str(x.get("date") or "")[:10]
        if same_company(S.row_group(x)[0], f.get("payer_group")):
            if x.get("claim_key") in claims and (x.get("paid") or 0) > 0:
                paid[k] = paid.get(k, 0) + x["paid"]
                on = max(on, day_)
        elif str(x.get("status")) in ("1", "19"):
            by = left.setdefault(k, {})
            by[day_] = by.get(day_, 0) + _share_of(x)
            if day_ >= first_on:
                first, first_on = S.row_words(x), day_
    shares = {k: by[max(by)] for k, by in left.items()}         # (each line's newest answer)
    total, other = sum(shares.values()), sum(c for k, c in paid.items() if k not in own)
    beyond = sum(max(0, c - shares[k]) for k, c in paid.items() if k not in own and shares.get(k, 0) > 0)
    if not other or total < owed or not (sum(paid.values()) == total or beyond >= owed):
        return None
    if S._ema_line_totals(fx)["balance"] > S.SLACK_CENTS:
        return None             # EMA still shows this line open: a person has to see where the payment went
    return {"paid": other, "codes": sorted({str(k[1]) for k in paid if k not in own}), "left": total, "first": first, "on": on, "first_on": first_on}


def nothing_more(fx: dict, res: dict) -> None:
    """A refusal by a payer asked second, listed as work, with nothing left to collect from that payer (the read of 29 Dec 2026):
    - it paid on the claim's other lines all that the first payer left on the claim (_paid_the_claims_share);
    - EMA's newest A/R, of a day after the refusal, holds this share on the patient's own account and nothing of the service on a payer's claim:
      the practice bills the patient for it. Never a Medicaid member's, or another's who may not be billed.
    A duplicate's refusal has its own reading (refused_again). `res` is changed in place."""
    from . import states as S
    f = fx["item"]
    owed, on = int(f.get("shortfall_cents") or 0), str(f.get("payment_date") or "")[:10]
    if res.get("work_state") != "work_now" or res.get("rule") not in _OPEN or owed <= 0 or not on or not S.as_second_payer(fx):
        return
    name, code = S.payer_words(f, "the second payer"), f.get("procedure_code") or "this service"

    def put(state: str, rule: str, basis: str, rows: list | None = None, follow: str | None = None) -> dict:
        _set(res, state, rule, basis, rows or [], "paid", follow)
        return res
    got = _paid_the_claims_share(fx, owed)
    if got:
        much = (f"all that {got['first']} left on the claim ({S.usd(got['left'])})" if got["paid"] == got["left"] else
                f"more than the {S.usd(got['left'])} {got['first']} left on the claim" if got["paid"] > got["left"] else
                f"more than {got['first']} left there")
        text = f"{name} paid {S.usd(got['paid'])} on this claim's {', '.join(got['codes'])}, {much}: nothing is owed on {code}"
        res["proof"] = {"rule": CLAIM_PAID, "cents": 0, "date": got["on"], "payer": name, "source": "835", "text": text}
        put("done", CLAIM_PAID, text, [
            {"source": "835", "kind": "proof", "date": got["on"], "text": f"{name} paid {S.usd(got['paid'])} on {', '.join(got['codes'])} of this claim"},
            {"source": "835", "kind": "answer", "date": got["first_on"], "text": f"{got['first']} left {S.usd(got['left'])} on the claim in all"}])
        return
    if never_the_patients(fx) or S.medicaid_member(fx) == "yes":
        return
    ar = S.ar_sides(fx, on)
    held = sum(S._ar_cents(a) for a in ar["patient"])
    before = behind(fx) or {}
    if not ar["patient"] or ar["insurance"] or abs(held - owed) > S.SLACK_CENTS or not before.get("first"):
        return
    S._billed_in_ema(fx, res, ar, [S._ar_row(a, "patient") for a in ar["patient"]], owed, on, put, left_by=before["first"])


# (of the first payer's payment that EMA alone shows)
NOT_ON_FILE = "That remittance is not on file here: get the EOB first, from EMA's posting or from the payer's portal."


def _paid_as_if_first(got: dict, f: dict) -> bool:
    """Whether the payment the second payer took back was more than the share it owes: it had paid as if no other plan did, or the larger share
    the first payer had left by then (_older_share)."""
    from . import states as S
    owed = f.get("shortfall_cents") or 0
    return owed > 0 and got["second_paid"] > owed + S.SLACK_CENTS


def _older_share(got: dict) -> bool:
    """Whether the payment the second payer took back was no more than what the first payer had left by then, which is not what it leaves now."""
    from . import states as S
    then = got.get("then_left") or 0
    return 0 < (got.get("second_paid") or 0) <= then + S.SLACK_CENTS and abs(then - got["share"]) > S.SLACK_CENTS


def _dup_why(got: dict, second: str, f: dict) -> str:
    """Why the refusal is no duplicate, as one sentence."""
    from . import states as S
    first, on = got["first"], S.day(got["on"])
    if got["kind"] == "restore" and _paid_as_if_first(got, f):
        took = f" on {S.day(got['took_on'])}" if got.get("took_on") else ""
        if _older_share(got):
            return (f"{second} paid {S.usd(got['second_paid'])} on {S.day(got['second_on'])}, of the {S.usd(got['then_left'])} {first} had left by then, took it "
                    f"back{took} and calls the newer claim a duplicate: ask which claim it points to, and for the {S.usd(got['share'])} {first} leaves since "
                    f"{on} if that one never paid")
        return (f"{second} paid {S.usd(got['second_paid'])} on {S.day(got['second_on'])} as if no other plan had paid, took it back{took}"
                " and calls the claim a duplicate: ask which claim it points to, "
                f"and for the share {first} left if that one never paid")
    if got["kind"] == "restore":
        return (f"{second} paid {S.usd(got['second_paid'])} of this share on {S.day(got['second_on'])}, took it back"
                + (f" on {S.day(got['took_on'])}" if got.get("took_on") else "") + " and calls the claim a duplicate: ask which claim it points to, "
                "and have the payment restored if that one never paid")
    if got["kind"] == "lesion":
        return (f"A separate lesion, not a duplicate: {first} paid {got['lines']} lines of {got['code']} {'by' if got.get('later') else 'on'} {on} and "
                f"{second} paid the share of {got['second_lines']}")
    if got["kind"] == "plan":
        return (f"The patient has two plans with {second}: this claim asked the second one for the {S.usd(got['share'])} that the first one left on {on}, and "
                f"{second} took it for a copy of the first plan's claim")
    was = (f"refused this service on {S.day(got['was_on'])}" if got["was_paid"] <= 0 and got["was_share"] <= 0 else
           f"left {S.usd(got['was_share'])} on {S.day(got['was_on'])}")
    then = (f"{'Not answered yet' if looked_again(f) else 'Not a duplicate'}: {first} first {was}, then paid {S.usd(got['paid'])} on {on} and left "
            f"{S.usd(got['share'])}, ")
    if got.get("second_paid"):
        return f"{then}and the {S.usd(got['second_paid'])} {second} paid on {S.day(got['second_on'])} answered the first of the two: ask it to process the claim again"
    return f"{then}so an earlier answer of {second} cannot have paid this share: ask it to process the claim again"


def forwarded_copy(fx: dict) -> str | None:
    """The other copy a second payer's duplicate refusal most likely points to, in a sentence: the claim the first payer sent on itself,
    by its own remittance (the plan it named and the days). None where no remittance on file says that it did (the second
    comparison of the pages with the hand read, 24 Dec 2026: six pages told a biller to look for "the first payment")."""
    from . import states as S
    f = fx["item"]
    mine, on = f.get("payer_group"), str(f.get("payment_date") or "")[:10]
    sent = sorted((str(x.get("date") or "")[:10], " ".join(str(x["crossover"]).split()), S.row_group(x)[0]) for x in fx["r835"]["rows"]
                  if x.get("crossover") and x.get("status") != "22" and not S._same_payer(S.row_group(x)[0], mine) and x.get("date")
                  and (not on or str(x["date"])[:10] < on))
    if not sent:
        return None
    _day, name, first = sent[-1]
    days = sorted({d for d, n, g in sent if (n, g) == (name, first)})
    return (f"{first} sent the claim on itself, to {name} on {' and on '.join(S.day(d) for d in days)}: that copy is most likely the one {mine or 'the second payer'} "
            "already has. Ask for its number, and whether, when and to whom it was paid.")


def duplicate_step(fx: dict, st: dict, facts: str) -> tuple[str, list[str], str]:
    """The next step of a second payer's duplicate refusal that is no duplicate (duplicate): (the action, its steps, who). Where EMA alone shows
    the first payer's payment, its EOB comes first: nobody finds that remittance here."""
    from . import states as S
    got = st["second_dup"]
    do, steps, who = _duplicate_step(fx, st, facts)
    if got.get("by") == "ema":
        steps = [f"EMA shows {_poss(got['first'])} payment of {S.usd(got['paid'])}, posted on {S.day(got['on'])}, which left {S.usd(got['share'])}. {NOT_ON_FILE}", *steps]
    return do, steps, who


def _duplicate_step(fx: dict, st: dict, facts: str) -> tuple[str, list[str], str]:
    from . import states as S
    f, got = fx["item"], st["second_dup"]
    second, first, on = S.payer_words(f, "the second payer"), got["first"], S.day(got["on"])
    owed, newest = S.usd(f.get("shortfall_cents")), "newest " if _older_share(got) else ""
    closing = f"Paid: post it and the item closes. Refused again: ask for the claim number and check that paid {_poss(first)} share, and work that."
    if got["kind"] == "restore" and _paid_as_if_first(got, f):
        # it had paid as if no other plan did: that payment was too much and stays taken back, the share alone is owed
        return (f"Ask {second} which claim its duplicate refusal points to, and to pay the {owed} {first} left.",
                [forwarded_copy(fx) or f"{first[:1].upper()}{first[1:]} may have forwarded the claim itself too: {second} then has two copies and must pay one of "
                 "them. Ask for the number of the other claim, and whether and when it paid.",
                 f"Do not ask for the {S.usd(got['second_paid'])} it took back: " + (
                     f"that answered the {S.usd(got['then_left'])} {first} had left by {S.day(got['second_on'])}, and {first} has answered again since."
                     if _older_share(got) else f"on {S.day(got['second_on'])} it paid as if no other plan had paid."),
                 f"That one never paid: ask {second} to process this claim with {_poss(first)} {newest}remittance and pay {owed}. That one paid: find its "
                 "check and post it here.", facts], "A/R follow-up biller")
    if got["kind"] == "restore":
        return (f"Ask {second} which claim its duplicate refusal points to, and to restore the {S.usd(got['second_paid'])} it paid on "
                f"{S.day(got['second_on'])} and took back.",
                [forwarded_copy(fx) or f"{first[:1].upper()}{first[1:]} may have forwarded the claim itself too: {second} then has two copies and must pay one of "
                 "them. Ask for the number of the other claim, and whether and when it paid.",
                 f"That one never paid: ask {second} to put its payment back ({S.usd(got['second_paid'])}), or to pay the copy it kept. That one paid: find its check and "
                 "post it here.", facts], "A/R follow-up biller")
    if got["kind"] == "lesion":
        return (f"Ask {second} to process this line: it is a separate lesion, not a duplicate ({owed}).",
                [f"Send {_poss(first)} remittance of {on} to {second}: " + ("it paid this line beside the other one" if got.get("later") else
                 f"it paid {got['lines']} lines of {got['code']} that day") + f", and {second} paid the share of {got['second_lines']}.", "If it wants a corrected claim, put modifier 59 or XS on the second line where the note shows a "
                 "separate site.", closing, facts], "A/R follow-up biller")
    if got["kind"] == "plan":
        ask = f"send {second} {_poss(first)} remittance of {on} and ask it to work the claim under the second plan"
        again = f"put the second plan's ID on the patient's second insurance in EMA and send the claim again as second payer, with {_poss(first)} remittance of {on}"
        do, how = {
            True: (f"Ask {second} to work this claim under the patient's second plan: it is no copy of the first plan's claim ({owed}).",
                   f"The claim went out with the second plan's own member ID, so nothing on it has to change: {ask}."),
            False: (f"Send this claim again with the member ID of the patient's second plan: it went out with the first plan's, so {second} took it for a copy ({owed}).",
                    f"{again[:1].upper()}{again[1:]}."),
        }.get(got.get("own_member"), (
            f"Look up which member ID this claim went out with: {second} took the second plan's claim for a copy of the first plan's ({owed}).",
            f"The second plan's ID is on the claim: {ask}. The first plan's ID is on it: {again}."))
        alone = [f"The patient has only one plan with {second}: take the second one out of EMA and bill the patient the {owed}."] \
            if f.get("payer_kind") != "medicaid" and not never_the_patients(fx) else []
        return (do, [f"The patient has two plans with {second}. The first one answered on {on}: it "
                     + (f"paid {S.usd(got['paid'])} and " if got["paid"] else "paid nothing and ") + f"left {S.usd(got['share'])}. This claim asked the second one for that.",
                     how, *alone, "Paid: post it and the item closes. Refused again: ask what the second plan needs, and work that.", facts], "A/R follow-up biller")
    return (f"Ask {second} to process the claim again with {_poss(first)} remittance of {on}: "
            + (f"its $0 was to an earlier one ({owed})." if looked_again(f) else f"it is no duplicate ({owed})."),
            [f"Send that remittance: {first} paid {S.usd(got['paid'])} and left {S.usd(got['share'])}. Say that {_poss(first)} earlier answer of "
             f"{S.day(got['was_on'])} " + ("paid nothing" if got["was_paid"] <= 0 else f"left {S.usd(got['was_share'])}")
             + (f", and the {S.usd(got['second_paid'])} {second} paid on {S.day(got['second_on'])} was for that." if got.get("second_paid") else
                f", so {second} has not paid this share."), *filter(None, [forwarded_copy(fx)]), closing, facts], "A/R follow-up biller")


# ------------------------------------------------------------------------ what a payer asked as second payer refused
def sent_share(det) -> int:
    """The amount of a refusal by a payer that was asked as SECOND payer: the share the payer before it left, never this
    payer's own price for the service, and never no amount where a file names the share (the read of 24 Dec 2026: nine
    refusals by Medicaid, for the provider's enrollment and the like, showed Medicaid's usual price or nothing). The share is
    the first payer's own remittance's (PR 1 to 3), else what the claim sent to this payer says was left (the 837's AMT*EAF,
    else that payer's PR adjustments): the whole claim's, so for one line of several it only caps the amount. A refusal of
    another kind of payer is read so only where its claim went out as a second payer's. A service the first payer paid nothing on
    keeps Medicaid's own price where that is the smaller. Where the archive's own rule named the share left (R_OTHER_PAYER: both payers'
    remittances are on file), its amount stands and only the words are said here: it read every service the refusal took, the
    coinsurance of one the first payer paid too ($105.00 stood for a refused claim of $111.00), what another payer paid since, and
    what Medicaid's own price leaves it to owe. Evidence 'asked_share' ({'first', 'cents', 'by', 'on'}). The items changed."""
    from . import ema_reports as er, states as S
    from .archive_rules import R_OTHER_PAYER
    from .detect import bill_of
    from .x12_837 import later_payers_send
    items = [(fid, f, json.loads(f.get("evidence") or "{}")) for fid, f in det.findings.items()
             if f.get("category") in ("denial", "bundling") and f.get("patient_control_number") and f.get("payer_group")
             and (f.get("line_key") or f.get("signal") == "CLAIM_DENIED_UNPAID")]
    items = [x for x in items if not {"second_share", "share_refused"} & set(x[2])]
    if not items:
        return 0
    c = det.conn
    cols = {r[1] for r in c.execute("PRAGMA table_info(claims_837)")}
    sends: dict[str, list] = {}
    if {"payer_resp", "other_left_cents", "other_pr_cents", "read_version"} <= cols:
        pcns = sorted({f["patient_control_number"] for _i, f, _e in items})
        for i in range(0, len(pcns), 500):
            part = pcns[i:i + 500]
            for r in c.execute(f"""SELECT patient_control_number, substr(COALESCE(bht_created, ''), 1, 10), payer_name, payer_resp, other_payer_name,
                                          other_paid_cents, other_left_cents, other_pr_cents, read_version, line_count
                                   FROM claims_837 WHERE patient_control_number IN ({','.join('?' * len(part))})""", part):
                got = dict(zip(("other_payer_name", "other_paid_cents", "other_left_cents", "other_pr_cents", "read_version"), r[4:9]))
                if later_payers_send((r[3] or "").strip().upper(), got):
                    sends.setdefault(r[0], []).append((r[1], r[2], got, r[9]))
    groups: dict[str, str] = {}

    def group(name) -> str:
        if name not in groups:
            groups[name] = er.payer_group_of(c, name)[0]
        return groups[name]
    by_bill, done = det._bills_index(), 0
    # (an answer that names another payer's before it, or a supplement's, is no first plan's: what it left is not what the refusing payer owes)
    came_first = lambda x: x.get("payer_kind") != "supplement" and not det._after_other_payer(x)       # noqa: E731
    for fid, f, ev in items:
        grp, on, whole = f["payer_group"], str(f.get("payment_date") or "")[:10], not f.get("line_key")
        asked_for = [s for s in sends.get(f["patient_control_number"], ()) if S._same_payer(group(s[1]), grp) and (not on or s[0] <= on)]
        points = str(f.get("carc") or "") == "22"       # (another plan pays first, it says: what that plan left is what it owes, once it has answered)
        if f.get("payer_kind") != "medicaid" and not asked_for and not points:
            continue
        services = {(str(d or "")[:10], code) for code, d in ev.get("unpaid") or []} if whole else \
            {(str(f.get("service_date") or "")[:10], k) for k in (f.get("procedure_code"), f.get("original_procedure_code")) if k}
        first: dict[tuple, dict] = {}
        answered = set()
        for x in by_bill.get(bill_of(f["patient_control_number"]), ()):
            k = (str(x.get("service_date") or "")[:10], x.get("original_procedure_code") or x.get("procedure_code"))
            if k in services and x.get("claim_status_code") in ("1", "19") and x.get("payer_kind") != "medicaid" \
                    and not S._same_payer(x.get("payer_group"), grp) \
                    and (asked_for or (x.get("payment_date") or x.get("txn_payment_date") or "")[:10] <= on
                         and (f.get("payer_kind") == "medicaid" or came_first(x))):
                answered.add(k)
                if det._snb_share(x) > 100:
                    first.setdefault(k, {}).setdefault(x.get("payment_date") or x.get("txn_payment_date") or "", []).append(x)
        said, paid = None, 0
        # (a service it left nothing of on the patient is no part of what a payer that points to it was asked for: a G2211 counted in the visit)
        if first and (not whole or set(first) == services or points and answered == services):
            newest = [x for by in first.values() for x in by[max(by)]]
            cents = sum(det._snb_share(x) for x in newest)
            # (what any other payer has paid of these services comes off: a supplement's part of a deductible is not asked for again)
            cents -= sum(max(0, det.standing.get(x["line_key"], x.get("paid_cents") or 0)) for x in by_bill[bill_of(f["patient_control_number"])]
                         if (str(x.get("service_date") or "")[:10], x.get("original_procedure_code") or x.get("procedure_code")) in first
                         and not any(S._same_payer(x.get("payer_group"), y.get("payer_group")) for y in newest))
            cents = cents if whole else min(cents, max(det._snb_share(x) for x in newest))
            day = max(x.get("payment_date") or x.get("txn_payment_date") or "" for x in newest)
            paid = sum(x.get("paid_cents") or 0 for x in newest)
            said = {"first": S.payer_words(newest[0]), "cents": cents, "by": "835", "on": day[:10]} if cents > 0 else None
        elif asked_for:
            day, _name, got, lines = max(asked_for, key=lambda s: s[0])
            cents = got["other_left_cents"] if got["other_left_cents"] is not None else got["other_pr_cents"]
            paid = got["other_paid_cents"] or 0
            if cents and cents > 0 and (whole or (lines or 0) == 1 or cents < (f.get("shortfall_cents") or 0)):
                said = {"first": got["other_payer_name"], "cents": int(cents), "by": "837", "on": day}
        ruled = ev["archive_rule"] if isinstance(ev.get("archive_rule"), dict) else {}
        left = ruled.get("patient_share_left_cents") if ruled.get("rule") == R_OTHER_PAYER else None
        if left is not None:
            if 0 < (f.get("shortfall_cents") or 0) <= left:
                if not said or said["by"] != "835":
                    said = {"first": ruled.get("paid_by"), "by": "835", "on": str((ruled.get("proof") or [{}])[0].get("date") or "")[:10]}
                _say_share(f, ev, dict(said, cents=int(f["shortfall_cents"])), grp, left)
                done += 1
            continue
        if not said or said["cents"] == f.get("shortfall_cents"):
            continue
        if f.get("payer_kind") == "medicaid" and not paid and 0 < (f.get("shortfall_cents") or 0) < said["cents"]:
            # the first payer paid nothing and left the whole service on the patient: Medicaid pays such a bill as if it came
            # first, up to its own price, which its remittances say (the owner's decision of 23 Dec 2026)
            continue
        _say_share(f, ev, said, grp)
        done += 1
    det.ema_counts["second_sent_share"] += done
    return done


def _say_share(f: dict, ev: dict, said: dict, grp: str, left: int | None = None) -> None:
    """A refusal by a payer asked second (`grp`) is worth `said`'s cents, with where a person finds them: on the first payer's
    remittance or on the claim sent. `left`: the whole share, where the payer's own price leaves it to owe less."""
    from . import states as S
    who = said["first"] or "the payer before it"
    ev["asked_share"] = said
    if left and said["cents"] < left:
        ev["basis"] = f"what {grp} owes as second payer by its own price, of the ${left / 100:,.2f} {who} left on its remittance of {S.day(said['on'])}"
    else:
        ev["basis"] = (f"the share {who} left on its remittance of {S.day(said['on'])}: what {grp} was asked for as second payer" if said["by"] == "835"
                       else f"the share {who} left, as the claim sent to {grp} on {S.day(said['on'])} says")
    f["expected_cents"] = f["shortfall_cents"] = said["cents"]
    f["evidence"] = json.dumps(ev, default=str)


def refusal_facts(fx: dict) -> None:
    """A second payer's own refusal of the share: EMA's "corrected claim" (or appeal) mark of the first payer's claim, which has
    paid, is no work on it (the read of 24 Dec 2026: six refusals waited for the answer to a claim that was already paid). The
    mark is the first payer's where the A/R holds it on the primary claim, where it is dated before this refusal, where the first
    payer answered the service more than once (refused, corrected, paid), or where a corrected claim went to the first payer by
    then. Any other mark stands. `fx` is changed in place."""
    from . import states as S
    f = fx["item"]
    own = next((x for x in (fx.get("r835") or {}).get("rows") or [] if x.get("line_key") and x["line_key"] == f.get("line_key")), None)
    if own is None or (own.get("paid") or 0) > 0 or not _as_second(fx, own):
        return
    on = str(own.get("date") or "")[:10]
    first = [x for x in S.standing_rows(fx["r835"]["rows"]) if str(x.get("status")) in ("1", "19") and (x.get("paid") or 0) > 0
             and not S._same_payer(S.row_group(x)[0], f.get("payer_group"))]
    if not first and not any((ln.get("ins_paid") or 0) > 0 for ln in fx["ema"]["lines"]):
        return
    again = len({str(x.get("date") or "")[:10] for x in fx["r835"]["rows"] if x.get("line_key") and str(x.get("status")) in ("1", "4", "19", "22")
                 and not S._same_payer(S.row_group(x)[0], f.get("payer_group"))}) > 1
    # (or a corrected claim the practice sent to the first payer by then: the claim files show it)
    names = {S.row_group(x)[0] for x in first} | {ln.get("payer_group") for ln in fx["ema"]["lines"] if ln.get("payer_group")}
    again = again or any(str(s.get("freq")) == "7" and str(s.get("date") or "")[:10] <= on
                         and any(S._same_payer(S.row_group({"payer": s.get("payer")})[0], g) for g in names) for s in fx.get("s837") or [])
    primary = False
    rows = []
    for a in fx.get("ar") or []:
        # (the A/R that first showed the action; a note written since moves the line's mark of the newest change, never that day)
        seen = str(a.get("hist_action_on") or "")[:10]
        if S.action_kind(a.get("action")) in _FIRST_WORK and not str(a.get("coverage") or "").lower().startswith("secondary") \
                and not (seen and on and seen > on):
            primary = True
            set_on = str(a.get("hist_worked_on") or "")[:10] if "follow_up" in str(a.get("hist_worked_how") or "").split(",") else ""
            a = dict(a, action=None, **({} if on and set_on > on else {"follow_up": None}))
        rows.append(a)
    fx["ar"] = rows
    first_report = str((fx.get("ctx") or {}).get("first_prod") or "")[:10]

    def of_first(e: dict) -> bool:
        if S.action_kind(e.get("value")) not in _FIRST_WORK:
            return False
        seen = str(e.get("first_seen") or "")[:10]
        return bool(seen and on and seen < on) or ((primary or again) and (not first_report or seen <= first_report))
    if any(of_first(e) for e in fx["ema"].get("events") or []):
        fx["ema"] = dict(fx["ema"], events=[e for e in fx["ema"]["events"] if not of_first(e)])


# the first payer put the service on the patient and sent the claim on: the second insurer answers before anybody bills
SENT_ON = "second_answer_wait"


def first_in_ema(fx: dict) -> dict | None:
    """The other insurer EMA bills first for the item's service, where only EMA shows its payment (no remittance of it is on file): {'name', 'paid', 'on' (the
    day it was posted), 'left' (what it left to pay by EMA, with what the patient has paid of that)}, or None. The item's own payer came second then,
    whatever its answer says, and nobody owes more than that (1 Jan 2027: a page billed the patient the whole visit, of which $25 was open)."""
    from . import settled as G, states as S
    f, ema = fx["item"], fx.get("ema") or {}
    lines = ema.get("lines") or []
    named = {str(ln.get("primary_payer") or "").strip() for ln in lines}
    if len(named) != 1 or any(ln.get("facility") for ln in lines):
        return None
    raw = next(iter(named))
    group = S._grp_kind(raw)[0] if raw and raw.lower() not in ("none", "-") else None
    if not group or group in ("Unknown", "Patient", "Self Pay") or G.same_company(group, f.get("payer_group")) or same_insurer(raw, f.get("payer_name")):
        return None
    pays = [p for p in ema.get("pays") or [] if p.get("role") == "primary" and p.get("cents")]
    paid = sum(p["cents"] for p in pays)
    if paid <= 0 or any(p.get("in_835") for p in pays):
        return None
    off = sum((z.get("contr") or 0) + (z.get("nonc") or 0) for z in ema.get("reasons") or [] if G.same_company(S._grp_kind(z.get("payer"))[0], group))
    tot = S._ema_line_totals(fx)
    left, still = tot["charges"] - paid - off, tot["balance"] + max(tot["pat_paid"], 0)
    return {"name": S.name_words(raw, group), "paid": paid, "on": max(str(p.get("posted") or "")[:10] for p in pays) or None,
            "left": max(0, min(left, still) if tot["balance"] > 0 else left)}


def answered_as_first(fx: dict, own: list[dict]) -> dict | None:
    """first_in_ema's insurer where the item's payer refused its service as if nobody had paid yet (on_patient.as_first, `own`: its lines), with the 'reason' it
    gave, or None: that answer says nothing of what the first insurer left, so the payer is asked to work the claim again before anyone is billed."""
    from . import on_patient, states as S
    why = [on_patient.as_first(x.get("status"), x.get("adj") or (), S.row_group(x)[1]) if not x.get("paid") else None for x in own]
    first = first_in_ema(fx) if why and all(why) else None
    return dict(first, reason=why[-1]) if first and first["left"] > 0 else None


def unasked(fx: dict) -> dict | None:
    """The second insurer EMA holds for a service the first one put on the patient, while nothing shows its answer: {'name', 'group', 'kind', 'sent' (the
    day the claim went to it since, or None)}, or None. What the first insurer does not cover the second one may: Medicare behind a commercial plan
    paid seven of nine such services, and the plan behind one whose cover had ended nine of eleven (1 Jan 2027). Never a Medicare supplement, which pays
    nothing where Medicare has not (6 of 57), nor where EMA has another insurer than the item's pay first, or lists several second ones."""
    from . import settled as G, states as S
    f, lines = fx["item"], [ln for ln in (fx.get("ema") or {}).get("lines") or []]
    mine = f.get("payer_group")
    other = lambda name: str(name or "").strip().lower() not in ("", "none", "-")       # noqa: E731
    if not lines or any(other(ln.get("primary_payer")) and not G.same_company(S._grp_kind(str(ln["primary_payer"]))[0], mine) for ln in lines):
        return None
    named = {S._grp_kind(str(ln["secondary_payer"])): str(ln["secondary_payer"]) for ln in lines if other(ln.get("secondary_payer"))}
    if len(named) != 1:
        return None
    (group, kind), raw = next(iter(named.items()))
    if not group or group in ("Unknown", "Patient", "Self Pay") or kind == "supplement" or G.same_company(group, mine):
        return None
    theirs = lambda grp, name: bool(grp) and (G.same_company(grp, group) or same_insurer(name, raw))       # noqa: E731
    if any(x.get("line_key") and theirs(S.row_group(x)[0], x.get("payer")) for x in (fx.get("r835") or {}).get("rows") or []) \
            or any(p.get("role") == "secondary" or theirs(p.get("group") or S.row_group({"payer": p.get("payer")})[0], p.get("payer"))
                   for p in fx["ema"].get("pays") or []):
        return None
    went = went_on(fx) or {}
    return {"name": S.name_words(raw, group), "group": group, "kind": kind, "sent": went.get("on") if went.get("by") == "us" else None}


def went_on(fx: dict) -> dict | None:
    """Where a service the first insurer put on the patient went next: {'to' (the insurer's name), 'on' (the day), 'by': 'payer' where the first insurer forwarded
    the claim, 'us' where a claim file shows our own claim to it after that answer}, or None. The newest of our own claims counts before a forwarding."""
    from . import settled as G, states as S
    f = fx["item"]
    own = next((x for x in (fx.get("r835") or {}).get("rows") or [] if x.get("line_key") and x["line_key"] == f.get("line_key")), None)
    if own is None:
        return None
    on = str(own.get("date") or f.get("payment_date") or "")[:10]
    floor, keys = S._add(on, -G.SEND_LEAD_DAYS) or on, G._keys(f)
    ours = []
    for s in fx.get("s837") or []:
        grp, _company = S._837_payer(s)
        if s.get("freq") != "8" and str(s.get("date") or "") >= floor and grp and not G.same_company(grp, f.get("payer_group")) \
                and not (keys and s.get("services") and not keys & {(str(d)[:10], code) for d, code in s["services"]}):
            ours.append({"to": S.name_words(s.get("payer"), grp), "on": str(s["date"])[:10], "by": "us"})
    if ours:
        return max(ours, key=lambda x: x["on"])
    to = " ".join(str(own.get("xover") or own.get("crossover") or "").split())
    return {"to": to, "on": on, "by": "payer"} if to else None


def sent_on_wait(fx: dict, today: str) -> tuple[str, dict, str, str] | None:
    """A service the first payer refused as the patient's (PR-204, not covered) while it forwarded the claim to a second insurer, or we sent it there
    since (went_on): (the state's words, its proof row, the day to look again, the insurer) until that insurer's usual day, or None once it answered
    or that day passed: then the patient is billed as before (the read of 24 Dec 2026: two patients were to be billed days after
    Medicare had sent the claim on). The insurer's own record gives the day where there is one (way_of), else USUAL_DAYS."""
    from . import states as S
    f = fx["item"]
    went = went_on(fx)
    if went is None:
        return None
    rows = [x for x in (fx.get("r835") or {}).get("rows") or [] if x.get("line_key")]
    to, on = went["to"], went["on"]
    other = lambda grp: grp and not S._same_payer(grp, f.get("payer_group"))        # noqa: E731
    if any(other(S.row_group(x)[0]) and str(x.get("date") or "")[:10] >= on for x in rows) \
            or any(other(p.get("group") or S.row_group({"payer": p.get("payer")})[0]) and str(p.get("posted") or "")[:10] >= on
                   for p in fx["ema"].get("pays") or []):
        return None
    way = way_of(fx, to)
    days = max(USUAL_DAYS, way["days"] if way else 0)
    due = S._add(on, days)
    if not on or not due or due < today:
        return None
    first = S.payer_words(f, "The first payer")
    if went["by"] == "us":
        return (f"The claim went to {to} on {S.day(on)}, after {_poss(first)} answer: wait for its own until {S.day(due)}. Bill the patient only if {to} pays "
                "nothing", {"source": "837", "kind": "sent", "date": on, "text": f"The claim went to {to} on {S.day(on)} (claim file)"}, due, to)
    return (f"{first} sent this claim on to {to} on {S.day(on)}: wait for its answer until {S.day(due)}. Bill the patient only if {to} pays nothing",
            {"source": "835", "kind": "answer", "date": on, "text": f"{first} answered on {S.day(on)} and forwarded the claim to {to}"}, due, to)


def sent_on_step(fx: dict, st: dict) -> tuple[str, list[str], str]:
    """The next step while that insurer has not answered (sent_on_wait)."""
    from . import states as S
    f, follow = fx["item"], S.day(st.get("follow_up_on"))
    went = went_on(fx) or {"to": "the second insurer", "by": "payer"}
    to = went["to"]
    return (f"Wait for {_poss(to)} answer until {follow}: " + (f"the claim went to it on {S.day(went['on'])}." if went["by"] == "us" else
                                                                f"{S.payer_words(f, 'the first payer')} forwarded the claim to it."),
            [f"Nothing by {follow}: look in EMA for its payment, then ask {to}. Bill the patient only once it has refused or paid nothing."], "Biller")


def processed_since(fx: dict, res: dict) -> None:
    """A refusal by Medicaid as the last payer that Medicaid itself answered again since: it processed the claim after the first
    payer's payment (OA-23) and paid $0 for no reason of its own, for every service of the item: nothing is owed (the read of
    24 Dec 2026). `res` is changed in place."""
    from . import states as S
    f, ev = fx["item"], S._ev(fx["item"])
    if res.get("work_state") not in ("work_now", "waiting") or res.get("person"):
        return
    on = str(f.get("payment_date") or "")[:10]
    services = {(str(d or "")[:10], code) for code, d in ev.get("unpaid") or []} if not f.get("line_key") else \
        {(str(f.get("service_date") or "")[:10], f.get("original_procedure_code") or f.get("procedure_code"))}
    bill = {x["line_key"]: x for part in ("bill_rows", "rows") for x in (fx.get("r835") or {}).get(part) or [] if x.get("line_key")}
    got: dict[tuple, dict] = {}
    for x in sorted(bill.values(), key=lambda r: (str(r.get("date") or ""), r["line_key"])):
        k = (str(x.get("svc") or "")[:10], x.get("ocode") or x.get("code"))
        if k in services and str(x.get("date") or "")[:10] > on and S._same_payer(S.row_group(x)[0], f.get("payer_group")):
            got[k] = x
    if not on or not services or set(got) != services:
        return
    for x in got.values():
        adj = x.get("adj") or []
        if str(x.get("status")) not in S.SECOND_STATUS or (x.get("paid") or 0) != 0 or x.get("reversed_by") \
                or not any(c == "23" for _g, c, _a in adj) or any(g == "PR" or c not in ("23", "45", "253") for g, c, a in adj if a):
            return
    day = max(str(x.get("date") or "")[:10] for x in got.values())
    name = f.get("payer_group") or "Medicaid"
    _set(res, "done", "second_processed_zero", f"{name} processed this claim on {S.day(day)} after the first payer's payment and owes nothing more: as the "
         "last payer it pays only up to its own price, and its member is never billed",
         [{"source": "835", "kind": "answer", "date": day, "text": f"{name} answered again on {S.day(day)}: paid $0.00, the payment before it taken into "
           "account (OA-23), no reason of refusal"}], "paid")


# ------------------------------------------------------------------------------ the second payer's claim, rejected in EMA
REJECTED = "second_rejected"


def rejected_claims(det, listed: list[tuple]) -> int:
    """A share whose claim to the second payer EMA shows as rejected: the same money was on two rows, one saying "never reached
    the payer", with no amount, and one asking the second payer for its payment (the read of 24 Dec 2026). The claim's own item
    (REJECTED_PRE_PAYER) takes the shares it asks for as its amount, and each share's item says the same in its title and
    evidence ('second_rejected': {'on', 'claim', 'item'}) and waits under it (once.listed_once, S4). Where EMA's line alone says
    Rejected, the share's item is the only one. The shares marked."""
    from . import states as S
    from .detect import bill_of
    by_bill: dict[str, list] = {}
    for x in det.findings.values():
        if x.get("signal") == "REJECTED_PRE_PAYER" and x.get("patient_control_number"):
            by_bill.setdefault(bill_of(x["patient_control_number"]), []).append(x)
    done = 0
    asks: dict[str, list] = {}
    for fid, l, grp in listed:
        f = det.findings.get(fid)
        if f is None:
            continue
        ev = json.loads(f.get("evidence") or "{}")
        hit = next((x for x in by_bill.get(bill_of(l.get("patient_control_number")), ()) if S._same_payer(x.get("payer_group"), grp)
                    and str(x.get("service_date") or "")[:10] in ("", str(l.get("service_date") or "")[:10])), None)
        # (or EMA's own line of the service, whose status is its newest claim's: the second payer's once EMA holds the answer that
        # left the share, the first payer's payment or its $0 on a deductible (states.first_answer_in_ema). Before that posting,
        # Rejected is the first payer's own claim, fixed and paid since)
        line = None if hit or not ev.get("ema_link") else det.conn.execute(
            """SELECT MAX(as_of) FROM ema_lines WHERE link = ? AND svc = ? AND cpt = ? AND LOWER(COALESCE(status, '')) LIKE 'reject%'
                 AND (COALESCE(ins_paid, 0) > 0 OR ? AND COALESCE(ins_answer_rows, 0) > 0)""",
            (ev["ema_link"], str(l.get("service_date") or "")[:10], l.get("original_procedure_code") or l.get("procedure_code"),
             1 if ev.get("wholly_on_patient") else 0)).fetchone()[0]
        if hit is None and not line:
            continue
        was = json.loads(hit.get("evidence") or "{}") if hit else {}
        ev["second_rejected"] = {"on": str(line or was.get("ema_as_of") or was.get("as_of") or was.get("status_as_of") or "")[:10] or None,
                                 "claim": hit["patient_control_number"] if hit else None, "item": hit["finding_id"] if hit else None}
        f["evidence"] = json.dumps(ev, default=str)
        f["title"] = str(f.get("title") or "").replace(" is on file and was never billed", ": EMA shows its claim rejected")
        if hit:
            asks.setdefault(hit["finding_id"], []).append((f, ev))
        done += 1
    for x, shares in asks.items():
        claim, cents = det.findings[x], sum(int(f.get("shortfall_cents") or 0) for f, _ev_ in shares)
        first = S.first_words(shares[0][0], "the first payer")
        ev = json.loads(claim.get("evidence") or "{}")
        ev["asked_share"] = {"first": first, "cents": cents, "by": "835", "on": str(shares[0][0].get("payment_date") or "")[:10]}
        ev["basis"] = f"the share {first} left: what this claim asks for"
        ev.pop("medicare_first", None)          # (the first payer's answer is on file: there is nothing to look for before it)
        claim["expected_cents"] = claim["shortfall_cents"] = cents
        claim["evidence"] = json.dumps(ev, default=str)
    det.ema_counts["second_rejected_shares"] += done
    return done


def rejected_on(fx: dict) -> str:
    """The report's day on which EMA shows the claim to a share's second payer rejected, or "": the newest A/R's row of the second
    claim, EMA's own line once the first payer has answered, or what detection marked (rejected_claims). It was billed, so
    nothing waits for the practice's usual day to bill it (states.second_bill_wait)."""
    from . import states as S
    f, ev = fx["item"], S._ev(fx["item"])
    seconds = [a for a in fx.get("ar") or [] if str(a.get("coverage") or "").lower().startswith("secondary")]
    newest = max((str(a.get("as_of") or "")[:10] for a in seconds), default="")
    on = max([str(a.get("as_of") or "")[:10] for a in seconds if a.get("status_class") == "rejected" and str(a.get("as_of") or "")[:10] == newest]
             + [str(ln.get("as_of") or "")[:10] for ln in fx["ema"]["lines"] if ln.get("status_class") == "rejected" and not seconds
                and S.first_answer_in_ema(fx, S._ema_line_totals(fx))], default="")
    if not on and ev.get("second_rejected"):
        on = str(ev["second_rejected"].get("on") or newest or reach(fx) or f.get("payment_date") or "")[:10]
    return on


def rejected(fx: dict, res: dict) -> None:
    """A share listed as work while EMA shows the claim to its second payer rejected (rejected_on): the claim is fixed and sent
    again; there is no payment to ask for. `res` is changed in place."""
    from . import states as S
    f = fx["item"]
    if f.get("signal") != "SECONDARY_NOT_BILLED" or res.get("work_state") != "work_now" or res.get("rule") not in _NOTHING_CAME + (NOT_SENT,):
        return
    on = rejected_on(fx)
    if not on:
        return
    seconds = [a for a in fx.get("ar") or [] if str(a.get("coverage") or "").lower().startswith("secondary")]
    name, owed = S.second_payer_named(fx)[0], int(f.get("shortfall_cents") or 0)
    limit = S._deadline(f)[0]
    res["second_rejected"] = {"on": on}
    res.pop("second_unseen", None)
    _set(res, "work_now", REJECTED, f"EMA shows {whose(name)} claim rejected (report of {S.day(on)}): it never reached {name}. Fix what the rejection names and "
         f"send it again for {S.usd(owed)}" + (f"; act by {S.day(limit)}" if limit else ""),
         [{"source": "ar" if seconds else "production", "kind": "status", "date": on, "text": f"EMA shows the claim to {name} as Rejected"}], None)


# what the title says of a second payer whose claim or answer the state found: never "never billed" above a step that asks for the claim
# EMA lists or for the answer EMA holds (six rows of the second read of 24 Dec 2026)
NEVER_BILLED = " is on file and was never billed"
OLD_ANSWER = " answered before this payment came"
TOO_EARLY = " refused the claim before that answer came"
BLIND_ANSWER = " answered as if nothing were left"
AS_FIRST = " answered as if it paid first"
_SAID = {NOT_SENT: ": EMA lists a claim to it, and no claim file shows that it was sent", ZERO: " answered with $0: read its reason in EMA",
         LEFT_OUT: " answered the claim and paid nothing on this line", "second_needs_new_answer": OLD_ANSWER}


def early_words(had: dict | None) -> str:
    """What a share's title says its second payer did so far: nothing, or an answer from before the share was left (Detector._snb_old_answer)."""
    return (NEVER_BILLED if not had else TOO_EARLY if had.get("too_early") else AS_FIRST if had.get("as_first") else BLIND_ANSWER if had.get("since") else
            OLD_ANSWER)


def titled(f: dict, st: dict) -> str | None:
    """The title of a second payer's share by the state just decided, or None where it stands."""
    said = _SAID.get(str(st.get("rule") or "")) if f.get("signal") == "SECONDARY_NOT_BILLED" else None
    if said and (st.get("second_said") or {}).get("sent"):
        said = " got the claim with the first payer's old answer"
    if not said and silence.live(st) and action_of(f, st) == ASK:
        said = " was billed: no answer from it is on file"
    title = str(f.get("title") or "")
    return title.replace(NEVER_BILLED, said) if said and NEVER_BILLED in title else None


# `actionable` of a share whose second payer has the claim already: it is asked for its answer, never sent the claim. The kind of work, the
# label, the export and Ask read it off the row (insights._signal_kind, label), so none of them says to bill a payer the item's page says to ask
ASK = "ask_second"
_SEND_AGAIN = frozenset({REJECTED, "second_rejected_in_ema", "second_needs_new_answer"})     # (that claim has to go, or go again)


def action_of(f: dict, st: dict) -> str | None:
    """The `actionable` of a second payer's share by the state just decided (None: another kind of item). ASK where that insurer has the
    claim: the first payer sent it on, a bill to it is on file, or EMA lists one. 'review' where it has none, or must get it again. The
    billers' list, its export and Ask said "Send the claim to the second payer" of 198 shares the first payer had sent on (29 Dec 2026)."""
    if f.get("signal") != "SECONDARY_NOT_BILLED":
        return None
    rule = st.get("rule")
    return ASK if rule not in _SEND_AGAIN and (rule == NOT_SENT or asked({"item": f}, st)) else "review"


_BILL_IT = re.compile(r"^Bill (.+) with .+ remittance$")


def worded(f: dict, st: dict) -> dict:
    """What an item's own columns say of a second payer's share by the state just decided: its action (action_of), its title (titled) and,
    where the claim went to that payer since, a hint that asks for its answer. {} for any other item."""
    act = action_of(f, st)
    if act is None:
        return {}
    out, title = {"actionable": act}, titled(f, st)
    if title:
        out["title"] = title
    m = _BILL_IT.match(str(f.get("hint") or "")) if act == ASK else None
    if m:
        out["hint"] = f"Ask {m.group(1)} for its answer: the claim went to it"
    return out


# what happened to it, in the words of the rows, the export and Ask: (the whole, the row's short one)
_OPEN_LABELS = {
    ZERO: ("The second payer answered and paid nothing", "Second payer paid $0"),
    LEFT_OUT: ("The second payer answered and paid nothing on this line", "Second payer paid $0 here"),
    REJECTED: ("The claim to the second payer was rejected", "Second payer's claim rejected"),
    "second_rejected_in_ema": ("The claim to the second payer was rejected", "Second payer's claim rejected"),
    "second_needs_new_answer": ("The second payer has not seen the first payer's newest answer", "Second payer needs the newest answer"),
    NOT_SENT: ("EMA lists a claim to the second payer that no claim file shows", "Second payer's claim not seen"),
    SKIPS: ("The second payer does not pay this share", "Second payer does not pay it"),
    "second_pays_nothing": ("The second payer does not pay this share", "Second payer does not pay it"),
    "second_bill_wait": ("The second payer is not billed yet", "Second payer not billed yet")}


def label(f: dict) -> tuple[str, str] | None:
    """What happened to a second payer's share, by the row as the run stored it: "never billed" only where nothing on file says that the
    claim ever went to it, and never while a newer EMA report is still needed to tell (silence.RULE). None for any other item, and for one
    that is closed: its problem's own name stands (insights.SIGNAL_LABELS)."""
    rule, state = f.get("state_rule"), f.get("work_state")
    if f.get("signal") != "SECONDARY_NOT_BILLED" or state in ("done", "accepted", "expired"):
        return None
    if rule == "second_needs_new_answer" and AS_FIRST in str(f.get("title") or ""):
        return "The second payer answered as if it paid first", "Second payer answered as if first"
    if rule in _OPEN_LABELS:
        return _OPEN_LABELS[rule]
    if f.get("actionable") == ASK:
        return "No answer from the second payer is on file", "No answer from the second payer"
    if rule == silence.RULE:
        return "No bill to the second payer is on file", "No bill to the second payer on file"
    return "Second payer never billed", "Second payer never billed"


def leaves_it_title(det, listed: list[tuple]) -> int:
    """The title of a share whose second payer paid $0 on every earlier bill of the patient and left the share to the patient
    (states.second_pays_nothing): that, never "never billed", beside a step that bills the patient. The titles changed."""
    from . import states as S
    done = 0
    for fid, _l, _grp in listed:
        f = det.findings.get(fid)
        h = S.second_pays_nothing(f) if f else None
        if h and " is on file and was never billed" in str(f.get("title")):
            f["title"] = f["title"].replace(" is on file and was never billed", f" left this share to the patient on each of the patient's {h['n']} earlier bills")
            done += 1
    return done


# ----------------------------------------------------------------------------------------------- what the pages say of it
def _poss(name: str) -> str:
    return whose(name)


def _again(ev: dict, second: str, remit: str, by: str, also: str = "") -> str:
    """How the second payer gets the claim again with the first payer's answer. Original Medicare takes no corrected claim."""
    if ev.get("second_payer_kind") == "medicare":
        return (f"Send {second} a new electronic claim that names it as second payer, with what the first payer allowed, paid and left on it{by}. "
                f"It takes no corrected claims. Keep {remit}{also} at hand.")
    return f"Send {second} a corrected claim (or the new EOB, as {second} asks) with {remit}{also} attached{by}."


def wait_step(fx: dict, st: dict, second: str) -> tuple[str, list[str], str]:
    """The next step while such a payment is not due yet."""
    from . import states as S
    got = st.get("second_unseen") or {}
    follow = S.day(st.get("follow_up_on"))
    if got.get("why") == "no_line":
        return (f"Wait for {_poss(second)} payment until {follow}: it pays without an electronic remittance, and EMA's reports on file hold nothing "
                "of this bill, so only EMA itself shows it.",
                [f"On {follow}, open the claim in EMA and look for {_poss(second)} payment. If there is none, ask it about the claim."], "Biller")
    return (f"Wait for {_poss(second)} payment until {follow}: it pays without an electronic remittance, usually within {got.get('days')} days of "
            "the first payer, and EMA's report on file ends before that.",
            [f"On {follow}, load EMA's newer Production report (the Data tab), or look in EMA for {_poss(second)} payment on the claim. If there is "
             "none, ask it about the claim."], "Biller")


# a claim the first payer sent on and nobody answered for this long: its step says for how long nothing came. The question comes
# first (is the forwarded claim there, what became of it): a second claim beside one the payer has is refused as a duplicate.
SILENT_DAYS = 120
# a last day this near leaves no time to wait for that answer: the claim goes out first
NEAR_DAYS = 14


def verdict_words(fx: dict, st: dict, second: str) -> str | None:
    """What the verdict says in place of "ask it for its payment" where the state rests on one of these rules, or where the
    remittance and EMA name two insurers, else None."""
    from . import states as S
    f, ev, rule = fx["item"], S._ev(fx["item"]), st.get("rule")
    got, said = st.get("second_unseen") or {}, st.get("second_said") or {}
    if got.get("why") == "no_line" and (rule == UNSEEN_WAIT or rule in _NOTHING_CAME) and not two_named(ev):
        return (f" EMA's reports on file hold nothing of this bill, and {second} "
                + ("pays without an electronic remittance" if got.get("paper") else "has never sent a remittance on file here")
                + ": only EMA itself shows whether it paid.")
    if rule == UNSEEN_WAIT and got:
        return (f" {second} pays without an electronic remittance, and EMA's report of {S.day(got.get('seen'))} ends before its payment would show "
                f"(by {S.day(got.get('due'))}): whether it paid is not known yet.")
    if rule == SKIPS:
        return f" {_poss(second)} plan does not cover the deductible, so it is the patient's to pay."
    if rule == ZERO:
        return f" EMA posted {_poss(second)} answer on {S.day(said.get('on'))} with $0: its reason is the next thing to read."
    if rule == LEFT_OUT:
        return f" {second} answered the claim on {S.day(said.get('on'))} and paid its other lines ({', '.join(said.get('codes') or [])}), not this one."
    if rule == "second_needs_new_answer" and said.get("sent"):
        return (f" {S.first_words(f)} sent {second} the claim on {S.day(said.get('on'))} with its first answer: it has not "
                "seen the new one.")
    if rule == "second_needs_new_answer" and said.get("early"):
        first = S.first_words(f, "the first insurer")           # (as the rest of the sentence names it, never the group's label)
        came = _first_since(ev, first)
        if said.get("as_first"):
            return f" {second} answered on {S.day(said.get('on'))} as if it paid first ({said['as_first']}): it has not looked at what {first} left."
        if said.get("since"):
            how = f"{first} had paid nothing" if said.get("no_payment") else "nothing were left"
            return (f" {second} answered on {S.day(said.get('on'))} as if {how}: it went by {_poss(first)} "
                    f"first answer, not by this {'one' if ev.get('wholly_on_patient') else 'payment'}.")
        return (f" {second} {'refused the claim' if said.get('too_early') else 'answered'} on {S.day(said.get('on'))}, before {came}: it has not seen that "
                f"{'answer' if ev.get('wholly_on_patient') else 'payment'}."
                + (f" That answer came from {said['under']}." if said.get("under") else ""))
    if rule == NOT_SENT:
        return f" EMA lists a claim to {second}, and no claim file shows it was sent."
    if rule == REJECTED:
        return f" EMA shows the claim to {second} as rejected: it never reached {second}."
    if rule == "second_pays_nothing":
        return (f" {second} paid $0 on each of the patient's {(ev.get('second_history') or {}).get('n')} earlier bills and left the share to the "
                "patient: this one is the patient's too.")
    if got.get("why") in ("covered", "passed") and rule in _NOTHING_CAME and not two_named(ev):
        return (f" {second} pays without an electronic remittance: look for its payment in EMA first. EMA's report of {S.day(got.get('seen'))} "
                + ("holds none for this line." if got["why"] == "covered" else f"ends before it would show (by {S.day(got.get('due'))})."))
    two = two_named(ev)
    if two:
        return f" EMA lists {two[1]} as the second payer: ask {two[0]} first, since the claim went to it."
    return None


def never_patient_words(fx: dict) -> str | None:
    """That the share may not be billed to the patient, where the first payer's remittance says so (never_the_patients)."""
    if not never_the_patients(fx):
        return None
    return ("Never bill the patient for it: "
            + ("Medicaid's payment is payment in full." if (fx["item"].get("payer_kind") == "medicaid"
                                                            or _ev_kind(fx) == "medicaid") else
               "the remittance says this patient is a Qualified Medicare Beneficiary, so only Medicaid can owe the share."))


def _ev_kind(fx: dict) -> str | None:
    from . import states as S
    return S._ev(fx["item"]).get("second_payer_kind")


def one_claim_words(ev: dict) -> str | None:
    """That the claim's listed lines are one piece of work (one_piece)."""
    from . import states as S
    got = ev.get("claim_share") or {}
    if int(got.get("lines") or 0) < 2:
        return None
    return (f"This claim has {got['lines']} lines waiting for the same answer ({S.usd(got.get('cents'))} in all): one call or one claim settles "
            "them together.")


def deductible_split(fx: dict) -> tuple[int, int, str] | None:
    """A share that is part deductible and part coinsurance or copay at a plan that leaves deductibles to the patient by its answer on the
    patient's other bill of the year (evidence 'second_deductible'): (the deductible, the rest, the rest's name), else None."""
    from . import states as S
    parts = share_parts(fx)
    ded, rest = parts.get("1") or 0, (parts.get("2") or 0) + (parts.get("3") or 0)
    if not S._ev(fx["item"]).get("second_deductible") or not ded or not rest or never_the_patients(fx) \
            or ded + rest != int(fx["item"].get("shortfall_cents") or 0):
        return None
    return ded, rest, " and ".join(w for c, w in (("2", "coinsurance"), ("3", "copay")) if parts.get(c))


def deductible_part(fx: dict, second: str) -> list[str]:
    """The step of such a share (deductible_split): the deductible is the patient's at once, the rest is asked for."""
    from . import states as S
    two = deductible_split(fx)
    if not two:
        return []
    return [f"The deductible of this line ({S.usd(two[0])}) is the patient's: {left_on_other_bill(second, S._ev(fx['item'])['second_deductible'])[0]}. Bill the "
            f"patient that part, and ask {second} for the other {S.usd(two[1])}."]


def bill_step(fx: dict, st: dict, second: str, deadline: str | None, today: str) -> tuple[str, list[str]] | None:
    """The next step of a share to bill where one of these rules has more to say than "bill it" or "ask it for its payment":
    (the action, its steps), else None."""
    from . import states as S
    f, ev, rule = fx["item"], S._ev(fx["item"]), st.get("rule")
    first = S.first_words(f, "the first payer")
    owed, share = S.usd(f.get("shortfall_cents")), ev.get("share") or "the patient's share"
    # (never the whole share in the request above a step that says part of it is the patient's: the third comparison, 25 Dec 2026)
    two = deductible_split(fx)
    if two:
        owed, share = S.usd(two[1]), two[2]
    remit = f"{_poss(first)} remittance of {S.day(f.get('payment_date'))}"
    by = f", before {S.day(deadline)}, {limit_of(ev)}" if deadline and deadline >= today else ""
    if not by and deadline and ev.get("crossover") and str(ev.get("forwarded_on") or "9999")[:10] <= deadline:
        by = f", which shows that it was sent on to {second} on {S.day(ev['forwarded_on'])}, inside {limit_of(ev)}"
    said = st.get("second_said") or {}
    # (every page that asks the second payer says when the patient is billed after all: three that looked in EMA first did not)
    bill = [] if never_the_patients(fx) else [f"Bill the patient only when {second} says it did not cover the patient that day, or that its plan "
                                              f"leaves the {share} to the patient."]
    if rule == REJECTED:
        got = st.get("second_rejected") or {}
        return (f"Open {_poss(second)} claim in EMA, fix what its rejection names and send it again ({owed}, {share}).",
                [f"EMA shows it as Rejected ({S.day(got.get('on'))}): it never reached {second}, so there is no payment to ask for. The rejection's reason "
                 "is in the claim's history or the clearinghouse's report.",
                 f"Send it as a new claim (frequency 1) with {remit} attached{by}; keep the acceptance report as proof of timely filing."])
    if (st.get("second_unseen") or {}).get("why") == "no_line" and rule in _NOTHING_CAME and not two_named(ev):
        return (f"Open the claim in EMA and look for {_poss(second)} payment of the {share} ({owed}) first, and call {second} only when there is none.",
                [f"EMA's reports on file hold nothing of this bill, and {second} "
                 + ("pays without an electronic remittance" if st["second_unseen"].get("paper") else "has never sent a remittance on file here")
                 + ": its payment shows in EMA alone. There: record it here as Paid.",
                 f"None in EMA either: ask {second} whether it paid, when and by which check.",
                 f"It never had the claim: send it with {remit} attached{by}; keep the acceptance report as proof of timely filing."] + bill)
    if (st.get("second_unseen") or {}).get("why") in ("covered", "passed") and rule in _NOTHING_CAME and not two_named(ev):
        got = st["second_unseen"]
        return (f"Look in EMA for {_poss(second)} payment of the {share} ({owed}) first, and call {second} only when there is none.",
                [f"It pays without an electronic remittance, usually within {got.get('days')} days: its payment shows in EMA alone. EMA's report of "
                 f"{S.day(got.get('seen'))} " + ("holds none for this line." if got["why"] == "covered" else
                                                 f"ends before it would show (by {S.day(got.get('due'))}): look at the claim itself."),
                 f"None in EMA either: ask {second} whether it paid, when and by which check.",
                 f"It never had the claim: send it with {remit} attached{by}; keep the acceptance report as proof of timely filing."] + bill)
    old = said if rule == "second_needs_new_answer" and said.get("sent") else sent_before(fx) if rule in _OPEN else None
    if old:
        left = int(old.get("left") or 0)
        return (f"Send {_poss(first)} new remittance to {second} and ask it to process the {share} ({owed}) again: {first} sent it the claim on "
                f"{S.day(old['on'])} with its first answer, and changed that answer on {S.day(f.get('payment_date'))}.",
                [f"Look in EMA first for what {second} did with that claim: " + (
                    f"{_poss(first)} first answer had left {S.usd(left)} of this service to pay. If it paid that, "
                    + ("nothing more is due: let this go with that reason." if left >= int(f.get("shortfall_cents") or 0) else "only the difference is still due.")
                    if left else f"{first} had left nothing of this service to pay then."),
                 _again(ev, second, remit, by)] + bill)
    if rule == "second_needs_new_answer" and said.get("not_its"):
        why = carc_text(said["not_its"].split("-")[-1])
        return (f"Check first whether {second} covered the patient on {S.day(f.get('service_date'))}: its answer of {S.day(said.get('on'))} refused the "
                f"claim with {said['not_its']}" + (f" ({why[:1].lower() + why[1:]})" if why else "") + f". If it did, send it {_poss(first)} new remittance and ask "
                f"it to process the {share} ({owed}) again.",
                ["It did. " + _again(ev, second, remit, by, " and the proof of the cover"),
                 f"It did not: bill the plan that covered that day, with {remit} attached, and put that plan on the patient's account in EMA.",
                 never_patient_words(fx) or f"No other plan that day: move the {owed} to the patient's responsibility in EMA and send one statement."])
    if rule == "second_needs_new_answer" and said.get("as_first"):
        return (f"Ask {second} to work the claim again as the second insurer, with {_poss(first)} remittance of {S.day(f.get('payment_date'))} ({owed}, {share}): its "
                f"answer of {S.day(said.get('on'))} took it for a claim nobody had paid yet ({said['as_first']}).",
                [f"Call {second} or use its portal, with the claim number of that answer: say that {first} paid first, and that the remittance shows what it left to "
                 "the patient.", "It wants the claim again: " + (lambda x: x[:1].lower() + x[1:])(_again(ev, second, remit, by))])
    if rule == "second_needs_new_answer" and said.get("early"):
        too_early = bool(said.get("too_early"))
        return (f"Send {second} the claim again as second payer, with {_poss(first)} remittance ({owed}, {share}): it refused the claim on "
                f"{S.day(said.get('on'))}, before {_first_since(ev, first)}." if too_early else
                f"Send {_poss(first)} new remittance to {second} and ask it to process the {share} ({owed}) again: " + (
                    f"its answer of {S.day(said.get('on'))} names no payment by {first} for this service." if said.get("no_payment") else
                    f"its answer of {S.day(said.get('on'))} says that nothing was left to pay." if said.get("since") else
                    f"it answered on {S.day(said.get('on'))}, before {_first_since(ev, first)}."),
                [_again(ev, second, remit, by),
                 *([f"That answer came from {said['under']}, and EMA lists {second}: take the claim number from that remittance and ask "
                    f"{said['under']} first."] if said.get("under") else []),
                 f"It wanted another plan's answer first, and {first} had not answered yet: that remittance is the answer, and shows what it left to the "
                 "patient." if too_early else
                 f"Say that it took its payment back, and that {first} has paid the claim again since." if said.get("back") else
                 f"Say that its answer was to the {S.usd(said['known'])} {first} had left by then: that remittance shows what it leaves now." if said.get("known") else
                 f"Say that its answer of {S.day(said['on'])} went by the first payer's earlier answer, which that remittance replaces." if said.get("since") else
                 "Say that its first answer was to the first payer's refusal, which that remittance replaces." if refused_before(fx) else
                 f"Say that {first} had left it less to pay then: that remittance shows what it leaves now." if answered_early(fx) else
                 f"Say that {first} had not answered yet when {second} did: that remittance shows what it left to the patient."])
    if rule == NOT_SENT:
        got = st.get("not_sent") or {}
        return (f"Ask {second} whether it has the claim for the {share} ({owed}) and when it will pay. If it has none, or EMA shows that the claim "
                f"never left, send it now with {remit}{by}.",
                [f"First open the claim in EMA and look at its submission history: EMA lists a claim to {second}, and the claim files on hand "
                 f"({S.day(got.get('from'))} to {S.day(got.get('to'))}) hold no claim of this bill to a second payer.",
                 f"It left (on paper, say): ask {second} whether it has it. It did not: send it with {remit} attached{by}; keep the acceptance "
                 "report as proof of timely filing."])
    two = two_named(ev)
    if two:
        return (f"Ask {two[0]} for its payment of {owed} ({share}): {first} forwarded the claim to it on "
                f"{S.day(ev.get('forwarded_on') or f.get('payment_date'))}. EMA lists {two[1]} instead.",
                [f"{two[0]} covered the patient on {S.day(f.get('service_date'))}: ask it for its payment.",
                 f"It did not, and {two[1]} did: send {two[1]} the claim with {remit} attached{by}, and tell the patient to have {first} "
                 "forward claims to the right insurer.",
                 "Put the right second insurer on the patient's account in EMA."])
    blue = blue_plan(ev)
    if blue and rule in _OPEN and ev.get("crossover"):
        sent = str(ev.get("forwarded_on") or f.get("payment_date") or "")[:10]
        return (f"Ask {blue} for its answer: {first} paid on {S.day(f.get('payment_date'))} and forwarded the claim to it on {S.day(sent)} "
                f"({owed}, {share}).",
                [f"It is a Blue plan of its own, not {(ev.get('second_payer') or '').split(' / ')[0]}: its payment or its answer may be in EMA or on paper only. "
                 "Look at the claim in EMA first.",
                 f"It has no claim: send it from EMA with {remit} attached{by}; keep the acceptance report as proof of timely filing."]
                + ([] if never_the_patients(fx) else [f"Bill the patient only when it says that it did not cover the patient that day, or that its plan "
                                                      f"leaves the {share} to the patient."]))
    if rule in _OPEN and ev.get("crossover"):
        sent = str(ev.get("forwarded_on") or f.get("payment_date") or "")[:10]
        silent, left = S._days(sent, today) or 0, S._days(today, deadline) if deadline and deadline >= today else None
        if left is not None and left <= NEAR_DAYS:
            return (f"Send {second} the claim yourself with {_poss(first)} remittance, then call it ({owed}, {share}): its filing limit is "
                    f"{S.day(deadline)}.",
                    [f"{first} forwarded the claim on {S.day(sent)} and nothing came: do not wait for that copy, its last day is too near. Send the claim "
                     f"from EMA with {remit} attached; keep the acceptance report as proof of timely filing.",
                     f"Call {second} the same day: ask whether it ever had the forwarded claim, and whether the patient was covered on "
                     f"{S.day(f.get('service_date'))}."] + bill)
        if silent >= SILENT_DAYS:
            return (f"Ask {second} for its answer on the claim {first} forwarded to {sent_to(ev)} on {S.day(sent)} ({owed}, {share}): nothing came in "
                    f"{silent // 30} months. Send it the claim only if it has none.",
                    [f"Ask {second} whether it has the forwarded claim, what it decided, and when and to whom it paid.",
                     f"It has no claim: send it from EMA with {remit} attached{by}; keep the acceptance report as proof of timely filing."] + bill)
    return None


def listed_second(fx: dict, group: str | None) -> bool:
    """Whether EMA lists the payer `group` as the second payer of the item's visit, behind the item's own payer."""
    from . import states as S

    def is_(name: str | None, grp: str | None) -> bool:
        return bool(name and grp) and S._same_payer(S.row_group({"payer": name})[0], grp)
    own = fx["item"].get("payer_group")
    return any(is_(ln.get("secondary_payer"), group) and not is_(ln.get("secondary_payer"), own) and not is_(ln.get("primary_payer"), group)
               for ln in fx["ema"]["lines"])


def answers_second(fx: dict, x: dict) -> bool:
    """Whether an 835 row is the answer of the visit's second payer, whatever place it names: EMA lists that payer second, or an answer of
    that payer to the bill says that another one comes first (CO-22, or a remark that asks for that payer's EOB: answer_steps.EOB_RARCS)."""
    from . import states as S
    from .answer_steps import EOB_RARCS
    grp = S.row_group(x)[0]

    def points(r: dict) -> bool:
        return any(c == "22" for _g, c, _a in r.get("adj") or []) or bool(
            {str(c).upper() for c in list(r.get("rmk") or []) + list(r.get("crmk") or [])} & EOB_RARCS)
    return listed_second(fx, grp) or any(points(r) for r in (fx.get("r835") or {}).get("rows") or [] if S._same_payer(S.row_group(r)[0], grp))


PAY_LAST = ("medicaid", "supplement")       # never the payer that answers a claim first


def behind(fx: dict) -> dict | None:
    """The payer that answered a refused claim first, where the item's own payer got it as second: {'first' (its name in words), 'on',
    'paid', 'share', 'by', and by an 835 its 'kind' and what the share is ('of')}, or None. In this order: the remittances of the item's services (each one's newest
    standing answer of another company as the payer that pays first, on or before the refusal, that paid it or put a share on the
    patient), what the claim file or the archive
    said (evidence 'asked_share'), the claim sent to this payer as a second one, and the payment EMA shows posted as the first
    payer's. What is sent to a second payer needs that answer with it, whatever the refusal says (the read of 24 Dec 2026: 15
    refusals whose step never said so)."""
    from . import settled as G, states as S
    f, ev = fx["item"], S._ev(fx["item"])
    # (a line this payer answered under another code and paid nothing on is refused as well)
    refused = f.get("category") in ("denial", "bundling") or (f.get("category") == "downcoding" and int(f.get("paid_cents") or 0) <= 0)
    if not refused or f.get("signal") == "SECONDARY_NOT_BILLED":
        return None
    grp, on = f.get("payer_group"), str(f.get("payment_date") or "")[:10]
    wanted = {(str(d or "")[:10], c) for d, c in S._service_keys(f)}
    if f.get("category") == "downcoding" and f.get("original_procedure_code"):
        # (the code billed alone: the payer's own code can be another line of the claim, with a share of its own)
        wanted = {(d, c) for d, c in wanted if c == f["original_procedure_code"]} or wanted
    newest: dict[tuple, dict] = {}
    for x in S.standing_rows((fx.get("r835") or {}).get("rows") or []):
        k, day, (group, kind) = (str(x.get("svc") or "")[:10], x.get("ocode") or x.get("code")), str(x.get("date") or "")[:10], S.row_group(x)
        if (k in wanted and x.get("line_key") and str(x.get("status")) in S.FIRST_PAYER_STATUS and (not on or day <= on) and kind not in PAY_LAST
                and not G.same_company(group, grp) and ((x.get("paid") or 0) > 0 or _share_of(x) > 0)
                and (k not in newest or day >= str(newest[k].get("date") or "")[:10])):
            newest[k] = x
    if newest:
        last = max(newest.values(), key=lambda x: str(x.get("date") or ""))
        left = {c for x in newest.values() for g, c, a in x.get("adj") or [] if g == "PR" and (a or 0) > 0}
        return {"first": S.row_words(last, "the first payer"), "kind": S.row_group(last)[1], "on": str(last.get("date") or "")[:10], "by": "835",
                "paid": sum(max(0, int(x.get("paid") or 0)) for x in newest.values()), "share": sum(_share_of(x) for x in newest.values()),
                "of": ", ".join(w for c, w in S.SHARE_NAMES.items() if c in left)}
    alone = _first_in_ema_alone(fx)
    if alone:
        return alone
    said = ev.get("asked_share")
    if isinstance(said, dict) and said.get("first") and int(said.get("cents") or 0) > 0:
        return {"first": said["first"], "on": str(said.get("on") or "")[:10], "by": said.get("by") or "837", "paid": 0, "share": int(said["cents"])}
    # (the claim itself, sent to this payer as a second or later one: it names who answered before)
    send = max((s for s in fx.get("s837") or [] if str(s.get("resp") or "") not in ("", "P", "U") and s.get("other_payer") and s.get("freq") != "8"
                and (not on or s["date"] <= on) and S._same_payer(S._837_payer(s)[0], grp)), key=lambda s: s["date"], default=None)
    if send:
        return {"first": " ".join(str(send["other_payer"]).split()), "on": send["date"], "by": "837", "paid": 0, "share": 0}
    paid = [p for p in _firsts_money(fx, wanted) if not on or str(p.get("posted") or "")[:10] <= on]
    last = max((p for p in paid if int(p["cents"]) > 0), key=lambda p: str(p.get("posted") or ""), default=None)
    left = sum(int(p["cents"]) for p in paid)           # (less what it has taken back)
    if last and left > 0:
        return {"first": called(last.get("group"), last.get("payer")), "on": str(last.get("posted") or "")[:10], "by": "ema", "paid": left, "share": 0,
                "paper": not last.get("in_835")}
    return None


def _firsts_money(fx: dict, wanted: set[tuple]) -> list[dict]:
    """What EMA posted on the item's services (`wanted`: (day, code)) as the money of the payer before the item's own, and as taken back by it."""
    from . import settled as G, states as S
    f = fx["item"]
    return [p for p in (fx.get("ema") or {}).get("pays") or [] if p.get("role") == "primary" and int(p.get("cents") or 0)
            and (str(p.get("svc") or "")[:10], p.get("cpt")) in wanted
            and S._grp_kind(p.get("payer"))[1] not in PAY_LAST and not G.same_company(p.get("group") or p.get("payer"), f.get("payer_group"))]


def _first_in_ema_alone(fx: dict) -> dict | None:
    """The first payer's payment behind a second payer's refusal of its share, where EMA alone shows it (evidence 'second_share': its remittance is not
    on file), as `behind` gives one, or None: what it paid and left as the run read them, whichever of the two EMA posted first."""
    from . import states as S
    told = S._ev(fx["item"]).get("second_share")
    if not isinstance(told, dict) or told.get("first_remittance") != "not on file" or int(told.get("first_paid_cents") or 0) <= 0:
        return None
    wanted = {(str(d or "")[:10], c) for d, c in S._service_keys(fx["item"])}
    last = max((p for p in _firsts_money(fx, wanted) if int(p["cents"]) > 0), key=lambda p: str(p.get("posted") or ""), default=None)
    return {"first": called(last.get("group"), last.get("payer")) if last else told.get("first_payer") or "the first payer",
            "on": str(told.get("first_paid_on") or "")[:10], "by": "ema", "paper": True, "paid": int(told["first_paid_cents"]),
            "share": 0 if told.get("share_unknown") else int(told.get("share_cents") or 0)}


def medicare_first(fx: dict) -> bool:
    """Whether Medicare answered a refused service first and allowed it: its second payer owes the share Medicare left, whatever its own
    policy for the code says where it pays first (a commercial plan's rule that it never pays G2211, say)."""
    from . import states as S
    got = behind(fx)
    return bool(got and got["by"] == "835" and got["share"] > 0
                and (got.get("kind") or S._grp_kind(got["first"])[1]) in ("medicare", "medicare_advantage"))


def own_deductible_step(fx: dict) -> tuple[str, list[str], str] | None:
    """The next step of a second payer's refusal whose one reason is that the amount does not exceed its own copay or deductible (CARC 36
    or 37, codes no longer in the list that some supplements still send): the plan has answered, nothing is wrong with the claim, and
    the share the first payer left is the patient's. None for any other refusal, and for a Medicaid or QMB member, whom nobody bills."""
    from . import states as S
    f = fx["item"]
    code = str(f.get("carc") or "")
    own = next((x for x in (fx.get("r835") or {}).get("rows") or [] if x.get("line_key") and x["line_key"] == f.get("line_key")), None)
    if code not in ("36", "37") or own is None or not _as_second(fx, own) or f.get("payer_kind") == "medicaid" or never_the_patients(fx) \
            or any(c not in (code, "23", "45") for _g, c, a in own.get("adj") or [] if a):
        return None
    second, owed = called(f.get("payer_group"), own.get("payer")) or "The second payer", S.usd(f.get("shortfall_cents"))
    kind = "copay" if code == "36" else "deductible"
    first = behind(fx)
    share = f"the share {first['first']} left on {S.day(first['on'])}" if first else "the share the first payer left"
    return (f"Post {_poss(second)} $0 answer of {S.day(f.get('payment_date'))} in EMA and move the {owed} to the patient: its plan applied {share} to "
            f"its own {kind}.",
            [f"Its reason ({code}) says that the amount does not exceed its {kind}. Nothing is wrong with the claim, and there is nothing to appeal.",
             f"Put the {owed} on the patient's next statement, with this visit's other shares.",
             f"If {second} pays it after all, post its payment and refund the patient anything paid twice."], "Patient accounts")


def order_step(fx: dict) -> tuple[str, list[str], str] | None:
    """The next step of a second payer's refusal for information a payer before it never got (CO-228), where the first payer has answered
    and paid: the plan does not have that answer. One call, the first payer's remittance, and what its plan does not cover is the
    patient's. None for any other refusal."""
    from . import states as S
    f = fx["item"]
    first = behind(fx)
    own = next((x for x in (fx.get("r835") or {}).get("rows") or [] if x.get("line_key") and x["line_key"] == f.get("line_key")), None)
    if str(f.get("carc") or "") != "228" or own is None or not first or first["by"] != "835":
        return None
    second, owed = called(f.get("payer_group"), own.get("payer")) or "the second payer", S.usd(f.get("shortfall_cents"))
    bill = [] if f.get("payer_kind") == "medicaid" or never_the_patients(fx) else [
        f"Its plan does not cover what {first['first']} left: move the {owed} to the patient's responsibility in EMA and send one statement."]
    return (f"Call {second}, ask what it is missing to know which payer comes first, and send it {_poss(first['first'])} remittance of {S.day(first['on'])} "
            f"({owed}).",
            [f"It refused the claim because a payer before it did not get something it had asked for (CO-228). {first['first']} has answered: on "
             f"{S.day(first['on'])} it " + (f"paid {S.usd(first['paid'])} and " if first["paid"] else "") + f"left {S.usd(first['share'])}.",
             "Settle every line of this claim on the one call, and write down the call's number and what to send where."] + bill, "A/R follow-up biller")


def sent_back(fx: dict) -> dict | None:
    """The first payer's answer (behind), where a Medicaid plan that got the claim second refused it with "not ours to pay, send it to the right
    payer" (CO-109). That payer had answered already, so nothing is left to send elsewhere: the plan is sent the claim again with that answer. None
    for any other refusal. (1 Jan 2027: the page closed such a visit as the patient's share, or sent the claim to the plan that had answered it; the
    state's program paid two of three within three months. Other insurers' refusals of that kind were their last word.)"""
    f = fx["item"]
    if str(f.get("carc") or "") != "109" or f.get("payer_kind") != "medicaid":
        return None
    got = behind(fx)
    return got if got and (got["paid"] or got["share"]) else None


def behind_step(fx: dict, said: str, to: str | None = None) -> str | None:
    """The step that goes with whatever is sent to a payer that got the claim second (behind): the first payer's answer goes with it.
    `said`: the step's other words; None where they name that answer already. `to`: the plan the claim goes to, in words, where that is not the one
    that refused it (not its member, a managed plan had the patient)."""
    from . import states as S
    got = behind(fx)
    if not got or re.search(re.escape(str(got["first"])) + r"[^.;:]*?(remittance|EOB|payment|answer)", said):
        return None
    own = next((x for x in (fx.get("r835") or {}).get("rows") or [] if x.get("line_key") and x["line_key"] == fx["item"].get("line_key")), {})
    grp, first = called(fx["item"].get("payer_group"), own.get("payer")) or "the payer", str(got["first"])
    if got["by"] == "837":
        how = f"the claim sent to {grp} says that {first} answered first" + (f" and left {S.usd(got['share'])}" if got["share"] else "")
    elif got["by"] == "ema":
        how = f"EMA shows {_poss(first)} payment of {S.usd(got['paid'])}, posted on {S.day(got['on'])}" + (f", which left {S.usd(got['share'])}" if got["share"] else "")
    else:
        parts = [f"{word} {S.usd(got[k])}" for word, k in (("paid", "paid"), ("left", "share")) if got[k]]
        how = f"{first} answered first, on {S.day(got['on'])}, " + ("and " if len(parts) == 1 else "") + " and ".join(parts)
    get = f" {NOT_ON_FILE}" if got.get("paper") else ""
    if to:
        return f"This is the claim to the second payer: {how}.{get} Send {_poss(first)} remittance with it: {to} pays only its part of what is left."
    return (f"This is the claim to the second payer: {how}.{get} Send {_poss(first)} remittance with whatever goes to {grp}, the claim or the "
            f"dispute: {grp} needs it to pay its part.")


def own_step(fx: dict, st: dict, second: str, deadline: str | None, today: str) -> tuple[str, list[str]] | None:
    """The same step as the end of a check's sentence ("read the note first ...; otherwise ..."): the open share's own
    (bill_step), or the question about the claim the first payer sent on. None: the share is billed as any other."""
    from . import states as S
    f, ev = fx["item"], S._ev(fx["item"])
    said, runs = bill_step(fx, st, second, deadline, today), run_by_words(ev, second)
    if said or not ev.get("crossover"):
        return said and (said[0], said[1] + ([runs] if runs else []))
    first, share = S.first_words(f, "the first payer"), ev.get("share") or "the patient's share"
    by = f", before {S.day(deadline)}, its filing limit" if deadline and deadline >= today else ""
    return (f"Ask {second} for its answer on the claim {first} forwarded to {sent_to(ev)} on {S.day(ev.get('forwarded_on') or f.get('payment_date'))} "
            f"({S.usd(f.get('shortfall_cents'))}, {share}), and bill it only if it has no claim",
            [f"It has no claim: send it from EMA with {_poss(first)} remittance of {S.day(f.get('payment_date'))} attached{by}; keep the acceptance "
             "report as proof of timely filing."] + ([runs] if runs else []))


def refused_before(fx: dict) -> str | None:
    """The newest day before its standing answer on which the first payer had answered the item's service with nothing paid and nothing on
    the patient (a refusal it has replaced since), or None."""
    from . import states as S
    f = fx["item"]
    key = (str(f.get("service_date") or "")[:10], f.get("original_procedure_code") or f.get("procedure_code"))
    since = str(f.get("payment_date") or "")[:10]
    days = [str(x.get("date") or "")[:10] for x in (fx.get("r835") or {}).get("rows") or []
            if x.get("line_key") and (str(x.get("svc") or "")[:10], x.get("ocode") or x.get("code")) == key
            and str(x.get("status")) in ("1", "4", "19") and S._same_payer(S.row_group(x)[0], f.get("payer_group")) and not (x.get("paid") or 0)
            and not any(g == "PR" and c in S.SHARE_CODES and (a or 0) > 0 for g, c, a in x.get("adj") or [])]
    return max([d for d in days if d and d < since], default=None)


def answer_step(fx: dict, st: dict, second: str, facts: str) -> tuple[str, list[str], str]:
    """The next step where the second payer has answered and paid this line nothing (ZERO, LEFT_OUT): (the action, its steps,
    who)."""
    from . import states as S
    f, ev, said = fx["item"], S._ev(fx["item"]), st.get("second_said") or {}
    owed, share = S.usd(f.get("shortfall_cents")), ev.get("share") or "share"
    patient = never_patient_words(fx) or (f"If its reason says that the plan leaves the {share} to the patient, move the {owed} to the patient's "
                                          "responsibility in EMA and send one statement.")
    if st.get("rule") == ZERO:
        first, before = S.first_words(f, "the first payer"), refused_before(fx)
        judged = [f"{first} had refused this service on {S.day(before)}, before it paid on {S.day(f.get('payment_date'))}: {second} may have answered that "
                  f"refusal. If so, send it {_poss(first)} remittance of {S.day(f.get('payment_date'))} and ask it to process the {share} again."] if before else []
        return (f"Open {_poss(second)} answer in EMA and read its reason: EMA posted it on {S.day(said.get('on'))} with $0, and its remittance is "
                f"not on file here ({owed}, {share}).",
                judged + [f"No reason in EMA: take it from {_poss(second)} EOB or its portal, or ask {second}.", patient,
                          f"Any other reason: send {second} what it asks for, or ask it to process the claim again.", facts], "Biller")
    return (f"Open {_poss(second)} answer of {S.day(said.get('on'))} and find out why this line was left out: it paid "
            f"{S.usd(said.get('cents'))} on {', '.join(said.get('codes') or []) or 'the other lines'} and nothing here ({owed}, {share}).",
            [f"No reason for this line on it: ask {second} to process the line.", patient, facts], "Biller")


def skips_step(fx: dict, st: dict, second: str) -> tuple[str, list[str], str, int, list[str]]:
    """The bill to the patient for a deductible the plan does not cover (SKIPS), in the shape of story._bill_patient_step_of."""
    from . import states as S
    f, got = fx["item"], st.get("skips") or {}
    owed = int(st.get("size_cents") if st.get("size_cents") is not None else (f.get("shortfall_cents") or 0))
    seen = (f"it paid {S.usd(got.get('cents'))} on this claim's {', '.join(got.get('codes') or [])} and left the deductible" if got.get("by") == "claim" else
            f"on this patient's bill of {S.day(got.get('svc'))} it paid " + ("the coinsurance and left the deductible" if got.get("coinsurance_cents") else
                                                                            "nothing of the deductible")
            + (", which the patient paid" if got.get("patient_paid") else ""))
    return (f"Bill the patient {S.usd(owed)}: {_poss(second)} plan does not cover the deductible ({seen}). Do not bill {second} for it.",
            [f"Move the {S.usd(owed)} to the patient's responsibility in EMA, with this visit's other shares, and send one statement.",
             f"If {second} pays it after all, post its payment and refund the patient anything paid twice."],
            "Patient accounts", owed, ["open_in_ema", "copy_instructions", "log_outcome"])
