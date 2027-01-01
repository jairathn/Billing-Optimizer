"""Claims no payer answered, never sent, or rejected before the payer: where each one stands, and the step that says so.

Every claim of these three signals (NO_ANSWER, NOT_SENT, REJECTED_PRE_PAYER) on the billers' list was read by hand against
its raw rows (the owner's order, 24 Dec 2026). The reads found the same few mistakes again and again; each is a rule here,
with its test in tests/test_never_answered_says_where_it_is.py.

Words, from the item's own row (its evidence), so the drawer, the Worklist export, Ask and the item's What to do box say one
thing (says, steps, own_work):
- a claim that sits in EMA's print or sending batch and was never sent (print_batch): release it and send it as a first
  claim. It has no rejection to read, no answer to ask for and no first claim to correct
- a claim EMA calls Rejected or Invalid: the payer never got it, so its rejection is read and fixed, never "is it on file?"
- a claim sent twice or more with no answer: find out why first; one more send alone changes nothing
- a claim whose first-filing limit has passed or is days away: that day leads

Whom it went to (sent_to, other_payer): the payer the newest claim file sent the claim to, never EMA's payer today, nor
another product of the company behind one payer id. The day it must arrive by, its portal and its amount are that payer's.

Rules only: no model, nothing learned, the same answer on both hosts.
"""
from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter, defaultdict
from typing import Any, Mapping

from . import codes

SIGNALS = ("NO_ANSWER", "NOT_SENT", "REJECTED_PRE_PAYER")
# a first-filing limit this near is said first: a claim sent again takes days to be accepted, and a paper one longer
NEAR_DAYS = 14
# the share of Medicare's price Medicare leaves on the patient (Part B's coinsurance, 42 CFR 410.152(b)): what a supplement owes
MEDICARE_LEAVES = 0.2
_PRINT, _BATCH = re.compile(r"PRINT", re.I), re.compile(r"BATCH", re.I)
_INVALID, _REJECTED = re.compile(r"INVALID", re.I), re.compile(r"REJECT", re.I)


# ------------------------------------------------------------------------------------------------ whom the claim went to
# how many answered claims sent under one payer name say which plan it is (most of them must be the plan the name itself stands for)
NAME_MIN = 10


def name_key(payer_id: str | None, payer_name: str | None) -> tuple[str, str]:
    """One payer name under one payer id, whatever its case and spacing."""
    return (payer_id or "").strip().upper(), " ".join(str(payer_name or "").split()).upper()


def _by_its_name(payer_id: str | None, payer_name: str | None, name_votes: Mapping[tuple, Counter] | None, later: bool) -> tuple[str, str] | None:
    """The plan most claims sent under this very payer name were answered as, where the name stands for that plan too: the same
    kind of plan of the same company, or the company's Medicaid plan where the name says Medicaid. None where the two differ: a
    company's Medicare Advantage plan often answers under the company's plain name, and a network's claims come back from many
    administrators."""
    said = (name_votes or {}).get(name_key(payer_id, payer_name)) or Counter()
    if not payer_name or sum(said.values()) < NAME_MIN:
        return None
    from .detect import payer_company
    own, (by, n) = codes.normalize_payer(payer_name), said.most_common(1)[0]
    medicaid = codes.names_medicaid_plan(payer_name)
    if 2 * n <= sum(said.values()) or (later and medicaid and by[1] != "medicaid"):
        return None                         # (a Medicaid plan that pays second is that plan, whatever it answered as a first payer)
    if by[1] != own[1] and not (medicaid and by[1] == "medicaid"):
        return None
    return by if codes.shared_group(own[0]) or payer_company(by[0]) == payer_company(own[0]) else None


def sent_to(payer_id: str | None, payer_name: str | None, id_votes: Mapping[str, Counter], place: str | None = None,
            name_votes: Mapping[tuple, Counter] | None = None) -> tuple[str, str]:
    """(payer group, kind) of the payer a claim file sent a claim to: the VA's network by its payer id; else what most claims
    sent under the payer id were answered as (id_votes), unless the claim file's own payer name says it went to another
    product of the company behind that id; else that name's group.

    One payer id serves several plans of a company (Ambetter's marketplace plan and Wellcare's Medicare Advantage plan; a
    company's Medicare Advantage plan and its Medicaid plan), and most of its answers are the largest plan's. A name that says
    which plan it is wins over them: a state's Medicaid plan, a Medicare Advantage plan where the answers are not one's, the
    marketplace plan where they are not, and a Medicaid plan the claim went to as the second payer (the first payer is
    another plan; `place`: SBR01). The hand read of 24 Dec 2026: a claim sent to a Medicare Advantage plan was chased at the
    company's marketplace plan, with that plan's portal and its 90 days.

    `name_votes`: the same count for each payer name written under the id ({name_key: answers}). Where the name and most answers to
    claims sent under it agree on the plan (_by_its_name), this one went to that plan, before what the id says: 4,311 of the 4,417
    claims sent to "United HealthCare of all states" were the commercial plans', and four more were shown as the Medicare Advantage
    plan's, with a year to send them again where 90 days had passed (the read of 29 Dec 2026)."""
    if (payer_id or "").strip().upper() in codes.VA_PAYER_IDS:
        return codes.VA_GROUP
    later = str(place or "").strip().upper() in ("S", "T")
    by = _by_its_name(payer_id, payer_name, name_votes, later)
    if by:
        return first_by_its_claim(by, place)
    own = codes.normalize_payer(payer_name) if payer_name else None
    if own and own[1] == "medicaid" and codes.plan_state(None, payer_name):
        return own
    votes = id_votes.get(payer_id) or Counter()
    top = None
    if votes:
        top, n = votes.most_common(1)[0]
        if n < 3 or n < 0.5 * sum(votes.values()):
            top = None
    if own and top:
        named = None
        if own[1] != top[1] and (own[0] in codes.FIXED_KIND_GROUPS or own[1] == "medicare_advantage"):
            named = own
        elif codes.names_medicaid_plan(payer_name) and later:
            # (the company's Medicaid plan, the group its own remittances are read under: codes.payer_group_kind)
            named = codes.payer_group_kind(" ".join(re.sub(r"\bMEDI?CAID\b", " ", str(payer_name), flags=re.I).split()) or payer_name, "MC")
        if named:
            # (as the company's own answers under the id name that plan; never another payer of the same kind that shares the id: a company's
            # Medicaid plan was read as the state's own Medicaid, with its limits and its portal, on 34 claims, 25 Dec 2026)
            from .detect import payer_company
            mine = payer_company(named[0])
            return next((g for g, _n in votes.most_common() if g[1] == named[1] and payer_company(g[0]) == mine), named)
    return first_by_its_claim(top or own or ("Unknown", "other"), place)


def answered_as(conn: sqlite3.Connection) -> tuple[dict[str, Counter], dict[tuple, Counter]]:
    """Who each payer id of the claim files is, by the remittances' votes: ({payer id: {(payer group, kind): how many of the claims
    sent under it that group answered as their first payer}}, the same for each payer name written under the id: {name_key:
    answers}). One id serves several plans of a company, and the name the practice sends a plan under says which (sent_to)."""
    from .detect import PRIMARY_STATUSES
    by_id: dict[str, Counter] = defaultdict(Counter)
    by_name: dict[tuple, Counter] = defaultdict(Counter)
    for pid, sent_as, pname, cfi, n in conn.execute(
            f"""SELECT c8.payer_id, c8.payer_name, t.payer_name, cl.claim_filing_indicator, COUNT(*) FROM claims_837 c8
                JOIN claims cl ON cl.patient_control_number = c8.patient_control_number
                JOIN transactions t ON t.transaction_key = cl.transaction_key
                WHERE COALESCE(t.superseded,0)=0 AND cl.claim_status_code IN ({','.join("'" + s + "'" for s in PRIMARY_STATUSES)})
                GROUP BY 1, 2, 3, 4"""):
        by = codes.payer_group_kind(pname, cfi)
        by_id[pid][by] += n
        by_name[name_key(pid, sent_as)][by] += n
    return by_id, by_name


def known_group(group: tuple[str, str], seen: Any) -> tuple[str, str]:
    """The payer group and kind the remittances know a payer by: a plan's own name can fall in a group no remittance is in (`seen`:
    the groups on file), while the same plan's remittances sit in its twin (codes.GROUP_TWINS)."""
    twin = codes.GROUP_TWINS.get(group[0])
    return (twin, group[1]) if twin and twin in seen and group[0] not in seen else group


def first_by_its_claim(group: tuple[str, str], place: str | None) -> tuple[str, str]:
    """The payer group and kind of a payer whose claim file gave it the first place (SBR01 P): a first payer, whatever its name
    looks like. A name the payer rules read among the Medicare supplement carriers, or under no rule at all, is then a
    commercial plan (an employer's plan, or the company that runs it): its claim is worth the whole price, never the share a
    supplement or a second payer owes. That is said for the price alone: such a payer's limits stay not known
    (codes.filing_rule). Any other place, or none on file, leaves the group as its name says."""
    if str(place or "").strip().upper() == "P" and group[1] in ("supplement", "other") and group[0] not in ("", None, "Unknown"):
        return group[0], "commercial"
    return group


def no_price_of_its_own(group: str | None, kind: str | None) -> str | None:
    """Why such a first payer has no price of its own to read: 'supplement' (its name's group is the supplement carriers', whose
    remittances show shares, never prices), 'unplaced' (no rule knows its name); None for any other payer."""
    if kind != "commercial":
        return None
    known = codes.rule_kind(group)
    return "supplement" if known == "supplement" else "unplaced" if known is None else None


def other_payer(ema: tuple[str, str], sent: tuple[str, str]) -> bool:
    """Whether the payer a claim file sent the claim to is another than the one EMA's name for it gives: another company, or
    another product of the same one (its Medicaid plan for its commercial plan). An unknown name says nothing."""
    from .detect import payer_company
    if not sent or sent[0] in ("", "Unknown") or sent == ema:
        return False
    same = payer_company(ema[0]) == payer_company(sent[0])
    return not same or (ema[1] != sent[1] and "other" not in (ema[1], sent[1]))


def _ev(f: dict) -> dict:
    from . import states as S
    return S._ev(f)


def _day(iso: Any) -> str:
    from . import states as S
    return S.day(iso)


def _payer(f: dict) -> str:
    """The payer as a biller knows it: its own name within a group of many payers (the supplements, the administrators, the
    Medicaid plans of no state the rules know: codes.payer_words)."""
    return codes.item_payer(f)


def _poss(name: Any) -> str:
    return codes.whose(name)


def sends_on_file(ev: dict) -> tuple[int, str | None, str | None]:
    """(how many times the claim files show this claim sent to its payer, the first day, the newest day); (0, None, None)
    where no claim file sent it. Sends of one day are one send: a file made twice the same day is no second try."""
    s = ev.get("sent_837")
    if not isinstance(s, dict) or not s.get("day"):
        return 0, None, None
    first, last = str(s.get("first") or s["day"])[:10], str(s["day"])[:10]
    n = int(s.get("sends") or 1)
    return (1 if first == last else max(2, n)), first, last


def went_to(f: dict) -> str | None:
    """The payer's name on the claim file, where it is another company's than the payer the claim is listed under: a network that takes the
    claims of plans it does not pay itself, or the administrator a plan's claims go to (the second comparison with the hand read, 24 Dec
    2026: the page sent the biller to a plan's portal for claims that had gone to its network). None where the two are one company, or no
    claim file sent it."""
    from .settled import same_company
    s = _ev(f).get("sent_837")
    name = " ".join(str(s.get("payer") or "").split()) if isinstance(s, dict) else ""
    listed = [str(x) for x in (_payer(f), f.get("payer_group")) if x]
    if not name or any(name.lower() == x.lower() for x in listed):
        return None
    group = codes.normalize_payer(name)[0]
    return None if any(same_company(group, x) or same_company(group, codes.normalize_payer(x)[0]) for x in listed) else name


def batch_of(f: dict) -> str | None:
    """'print' or 'sending' for a claim EMA last showed in one of its batches with nothing that says it ever went out: no
    claim file sent it and EMA gives no day it was sent. None for any other claim. Whatever check listed it: the not-sent
    check while the status is fresh, the exports' (Rejected before the payer, its evidence not_sent), or Production's
    never-answered check once the status is old (never_reached)."""
    if f.get("signal") not in SIGNALS:
        return None
    ev = _ev(f)
    word = str(ev.get("ema_status") or "")
    if not (_PRINT.search(word) or _BATCH.search(word)) or not (ev.get("not_sent") or ev.get("never_reached")):
        return None
    if sends_on_file(ev)[0]:
        return None
    return "print" if _PRINT.search(word) else "sending"


def held_word(f: dict) -> str | None:
    """'Rejected' or 'Invalid' for a claim EMA's newest word calls so (the payer never got it), else None."""
    if f.get("signal") not in SIGNALS or batch_of(f):
        return None
    ev = _ev(f)
    word = str(ev.get("ema_status") or "")
    if f.get("signal") == "NO_ANSWER" and not ev.get("never_reached"):
        return None                 # a send after that status is what waits for its answer
    if _INVALID.search(word):
        return "Invalid"
    return "Rejected" if _REJECTED.search(word) or f.get("signal") == "REJECTED_PRE_PAYER" else None


def with_limit(f: dict, filing: str | None) -> dict:
    """The claim with its payer's first-filing limit in its evidence (file_by, file_by_early), where its own day `filing` runs past that
    limit and the run that listed it kept only the day: a claim EMA's books show charged on time (ema_checks.unanswered_claims) is dated
    by the window to dispute a late-filing refusal, and its step said a first claim could still reach the payer until then (the
    comparison of 24 Dec 2026: "it must reach the payer by" a day six months past the limit). Any other item as it is."""
    from . import codes
    from .states import _add
    ev, svc = _ev(f), str(f.get("service_date") or "")[:10]
    if f.get("signal") != "NO_ANSWER" or not filing or not svc or ev.get("file_by") or ev.get("never_reached") or f.get("_longer"):
        return f
    r = codes.filing_rule(f.get("payer_group"), f.get("payer_kind"), **codes.rule_facts(f))
    by = max((d for d in (codes.window_end(svc, r), codes.legal_deadline(svc, r)) if d), default=None)
    if not by or by >= str(filing)[:10]:
        return f
    early = _add(svc, r["earliest"]) if r.get("earliest") else None
    return dict(f, evidence=dict(ev, file_by=by, **({"file_by_early": early} if early and early < by else {})))


# how both passes that list such a claim say what its later day is (detect._open_claim_dates, ema_checks.unanswered_claims)
SHOWN_LATER = "The date shown runs the payer's appeal window past that limit"


def nearest_day(det: Any) -> int:
    """Dates a never-answered claim that went out on time by the day it must reach a payer that has no record of it, its first-filing
    limit, while that day is ahead. The later day it was dated by, until which most payers take proof of its first send, is kept in its
    evidence ('proof_until') and still closes the item (states.windows); once the limit has passed, the next run leaves it dated by that
    day. So a claim has one last day on its row, its page, the export and Ask, and counts as closing soon when its limit is near (the
    second read of the pages, 24 Dec 2026: 74 claims said "by March 2027" beside a step that said "by October 2026")."""
    n = 0
    for f in det.findings.values():
        own = str(f.get("appeal_deadline") or "")[:10]
        if f.get("signal") != "NO_ANSWER" or not own:
            continue
        ev = dict(_ev(with_limit(f, own)))
        by = str(ev.get("file_by") or "")[:10]
        if not by or not det.today <= by < own:         # (a claim that never got to the payer is dated by that limit already)
            continue
        ev["proof_until"] = max(own, str(f.get("legal_deadline") or "")[:10])
        f.update(appeal_deadline=by, legal_deadline=None, evidence=json.dumps(ev, default=str),
                 deadline_basis=str(f.get("deadline_basis") or "").replace(
                     SHOWN_LATER, f"The date shown is that limit. The payer's appeal window past it runs to {ev['proof_until']}"))
        n += 1
    return n


def _reach_by(ev: dict, filing: str | None, today: str, proof: bool = False) -> str:
    """' It must reach the payer by <day>, its first-filing limit.' (its shorter common limit first, where the payer's own is
    not known). `proof`: the claim went out before, so past the limit it goes with the proof of that first send."""
    from . import story
    ff = story._first_filing(ev, filing, today)
    if ff is not None:
        if ff[0] == "ahead":
            return f" It must reach the payer {ff[1]}, its first-filing limit."
        return (f" Its first-filing limit passed on {ff[1]}: send it with proof it was first sent on time ({story.PROOF_SENT}), by "
                f"{_day(filing)}.")
    if not filing:
        return ""
    if str(filing)[:10] < today and proof:
        return f" Its first-filing limit passed on {_day(filing)}: send it with proof it was first sent on time ({story.PROOF_SENT})."
    return f" It must reach the payer by {_day(filing)}, its first-filing limit."


def _if_no_record(ev: dict, grp: str, filing: str | None, today: str) -> str:
    """What a claim EMA shows answered needs if its payer turns out to have none on file: the answer comes first, and its first-filing
    limit still runs beside it (the comparison of 24 Dec 2026: two large claims whose step had lost that day)."""
    from . import story
    if not filing:
        return ""
    ff = story._first_filing(ev, filing, today)
    lead = f" If {grp} has no record of the claim, send it again as a new claim"
    if ff is not None and ff[0] == "ahead" or ff is None and str(filing)[:10] >= today:
        return f"{lead}: it must reach {grp} {ff[1] if ff else f'by {_day(filing)}'}, its first-filing limit."
    return f"{lead} with proof it was first sent on time ({story.PROOF_SENT}): its first-filing limit passed on {ff[1] if ff else _day(filing)}."


def _limit(ev: dict, filing: str | None) -> str | None:
    """The day a claim the payer has no record of must reach it by: the first-filing limit its evidence names (file_by, for a
    claim sent on time, whose own date runs past it), else the item's own date."""
    return str(ev.get("file_by") or filing or "")[:10] or None


def _near(limit: str | None, today: str) -> str | None:
    """'passed' or 'near' (at most NEAR_DAYS ahead) for a first-filing limit, else None."""
    from .states import _days
    if not limit:
        return None
    left = _days(today, limit)
    if left is None:
        return None
    return "passed" if left < 0 else "near" if left <= NEAR_DAYS else None


ANSWERED_IN_EMA = ("paid", "settled", "denied")      # EMA's claim statuses that say a payer answered (ema_reports.status_class)


def answered_in_ema(f: dict) -> str | None:
    """What EMA itself shows of the payer's answer to a claim no remittance on file answers: $0 posted under a check with no
    reason, or a status that says it was answered (Resolved/Paid, Denied) with no amount and no reason posted. None where
    EMA shows neither. It closes nothing (what the payer said is not known here), and nothing is sent again before that
    posting is read: the payer has answered, and it is its remittance that is missing."""
    ev = _ev(f)
    if f.get("signal") != "NO_ANSWER" or ev.get("answered_in_part"):
        return None
    z, said = ev.get("ema_bare_zero"), ev.get("ema_says")
    if isinstance(z, dict) and z.get("on"):
        return (f"EMA shows $0 posted for it on {_day(z['on'])}" + (f" under a check ending {z['check_tail']}" if z.get("check_tail") else "")
                + ", with no reason")
    if isinstance(said, dict) and said.get("class") in ANSWERED_IN_EMA:
        return f"EMA calls it {said.get('status')} (its report of {_day(said.get('as_of'))}), with no amount and no reason posted"
    return None


# ------------------------------------------------------------------------------------------------ a charge with no claim in EMA
def _one_name(a: Any, b: Any) -> bool:
    """Two spellings of one payer's name: 'MEDI-SHARE' and 'Medi Share', 'TALL ELM' and 'Tall Elm Administrators'."""
    x, y = (re.sub(r"[^a-z0-9]", "", str(n or "").lower()) for n in (a, b))
    return bool(x) and bool(y) and (x.startswith(y) or y.startswith(x))


def moved(det: Any, cds: list[dict]) -> dict[str, dict]:
    """Where EMA holds the charge of a claim no payer answered, once it has no claim for it any more: its A/R, made after the claim went
    out, lists every service of the claim for insurance, under one first payer, with a balance and no claim created, and no claim file has
    sent that patient's services since. The money is then waiting for a claim, not for an answer, and often under another insurer than the
    one the claim went to: eight pages told the biller to chase that one, and four more claims were on no list (31 Dec 2026).
    {claim id: {'payer': as EMA names it, 'group', 'kind', 'other': whether it is another insurer, 'as_of', 'cents', 'note': whether the charge
    has a billing note}}. Only a claim sent to its first payer, and answered on none of its services (NA1 words those); the patient is
    matched by the claim file's keyed name."""
    from .x12_837 import later_payers_send
    c = det.conn
    if not cds or not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ema_ar'").fetchone():
        return {}
    info = det._837_send_info([cd["s837"][7] for cd in cds if cd.get("s837") is not None and cd["s837"][7]])
    want: dict[str, tuple] = {}
    for cd in cds:
        r8 = cd.get("s837")
        got = (info.get(r8[7]) or {}) if r8 is not None and r8[7] else {}
        lines = {(str(x[1])[:10], x[0]) for x in cd["items"] if x[0] and x[1]}
        if cd.get("left_out") or got.get("patient_key") is None or later_payers_send(got.get("payer_resp"), got) or not lines or not cd.get("sent"):
            continue
        want[cd["pcn"]] = (int(got["patient_key"]), lines, str(cd["sent"])[:10], cd["group"], str(r8[5] or ""))
    if not want:
        return {}
    c.execute("DROP TABLE IF EXISTS temp.d_moved")
    c.execute("CREATE TEMP TABLE d_moved (nk INTEGER, svc TEXT)")
    c.executemany("INSERT INTO temp.d_moved VALUES (?, ?)", sorted({(nk, d) for nk, lines, *_x in want.values() for d, _code in lines}))
    held: dict[tuple, list] = defaultdict(list)
    for nk, svc, cpt, *row in c.execute(
            """SELECT a.name_key, a.svc, a.cpt, a.claim_id, a.link, a.coverage, a.primary_payer, a.payer_group, a.payer_kind,
                      SUBSTR(a.as_of, 1, 10), COALESCE(a.exposure_cents, a.balance_cents, 0), a.has_note
               FROM temp.d_moved m JOIN ema_ar a ON a.name_key = m.nk AND a.svc = m.svc
               WHERE LOWER(COALESCE(a.party, '')) LIKE 'insur%'"""):
        held[(nk, svc, cpt)].append(row)
    since: dict[tuple, str] = {}            # the newest day a claim file sent the patient's service, to any payer
    for nk, svc, cpt, day_ in c.execute(
            """SELECT c8.patient_key, SUBSTR(l.service_date, 1, 10), l.procedure_code, MAX(c8.bht_created) FROM claims_837 c8
               JOIN lines_837 l ON l.claim_837_key = c8.claim_837_key
               WHERE c8.patient_key IN (SELECT nk FROM temp.d_moved) GROUP BY 1, 2, 3"""):
        since[(nk, svc, cpt)] = str(day_ or "")[:10]
    c.execute("DROP TABLE IF EXISTS temp.d_moved")
    out: dict[str, dict] = {}
    for pcn, (nk, lines, sent, group, name) in want.items():
        rows = [held.get((nk, d, code)) or [] for d, code in lines]
        every = [r for rs in rows for r in rs]
        if not all(rows) or any(cid or link is not None or not str(cov or "").lower().startswith("prim") or cents <= 0 or day_ <= sent
                                for cid, link, cov, _p, _g, _k, day_, cents, _n in every):
            continue
        as_of, payers = min(r[6] for r in every), {(r[3], r[4], r[5]) for r in every}
        if len(payers) != 1 or any(since.get((nk, d, code), "") > as_of for d, code in lines):
            continue
        payer, grp, kind = payers.pop()
        if not payer or not grp or grp in ("Unknown", "Patient", "Self Pay") or codes.SELF_PAY.search(str(payer)):
            continue
        one = codes.shared_group(grp) or codes.shared_group(group[0])
        out[pcn] = {"payer": payer, "group": grp, "kind": kind, "as_of": as_of, "cents": sum(int(r[7]) for r in every),
                    "other": not _one_name(payer, name) if one else other_payer(group, (grp, kind)), "note": any(r[8] for r in every)}
    return out


def now_under(to: dict) -> str:
    """How the payer EMA holds the charge under (moved) is called."""
    return codes.payer_words(to.get("group"), to.get("payer"))


def in_ema_now(f: dict) -> dict | None:
    """Where EMA holds the charge of this never-answered claim with no claim created (moved), and how that payer is called ('who'); None for
    any other item."""
    got = _ev(f).get("ema_moved")
    if f.get("signal") != "NO_ANSWER" or not isinstance(got, dict) or not got.get("payer"):
        return None
    return dict(got, who=now_under(got))


def moved_day(f: dict) -> dict | None:
    """The last day the insurer EMA now holds the charge under takes a first claim for it ({'date', 'basis', 'plan', 'group', 'kind'}), by the
    filing table's rule of its own; None where it is the insurer the claim went to, or the table only guesses."""
    to = in_ema_now(f)
    if not to or not to.get("other"):
        return None
    rule = codes.own_filing_rule(to["group"], to["kind"])
    end = codes.window_end(str(f.get("service_date") or "")[:10], rule) if rule else None
    return {"date": end, "basis": rule["label"], "plan": to["who"], "group": to["group"], "kind": to["kind"]} if end else None


def moved_title(to: dict) -> str:
    """What the title adds for a charge EMA has no claim for (moved)."""
    return f", and EMA now lists it under {now_under(to)} with no claim" if to.get("other") else ", and EMA has no claim for it now"


def moved_hint(to: dict) -> str:
    """What EMA's A/R holds for a charge it has no claim for (moved)."""
    return f"EMA's A/R of {to['as_of']} holds this charge open for insurance (${to['cents'] / 100:,.2f}) under {now_under(to)}, with no claim created"


def _nothing_back(f: dict) -> str:
    return f"nothing came back from {_payer(f)} on the claim sent {_day(_ev(f).get('sent'))}"


def _no_claim(f: dict, to: dict, filing: str | None, today: str) -> tuple[str, list[str]]:
    """What to do about a charge EMA holds with no claim created (moved), and the steps under it."""
    from .story import PROOF_SENT
    ev, grp, who_ = _ev(f), _payer(f), to["who"]
    note = ["Read the billing note on this charge in EMA: it can say why the claim was taken off."] if to.get("note") else []
    keep = "Keep the clearinghouse's acceptance report of the new claim as proof of timely filing."
    if not to.get("other"):
        return (f"Look this claim up on {_poss(grp)} portal, then create it again in EMA and send it: EMA's A/R of {_day(to['as_of'])} holds the charge "
                f"with no claim, and {_nothing_back(f)}." + _reach_by(ev, filing, today, proof=True),
                [*note, "Paid or denied there: get that remittance, post it, and work what it says.",
                 "Not on file there: create the claim in EMA (frequency 1) and send it.", keep])
    end = moved_day(f)
    if end is None:
        by = f" {_poss(who_)} own limit for a first claim is not on file here: ask for it with the coverage."
    elif end["date"] >= today:
        by = f" It must reach {who_} by {_day(end['date'])}, its first-filing limit."
    elif end["kind"] == "medicare":
        by = f" {who_} takes no first claim after a year, and that ended on {_day(end['date'])}: let it go unless {grp} covered that day."
    else:
        by = (f" {_poss(who_)} first-filing limit passed on {_day(end['date'])}: send it with proof that it first went out on time, to {grp} "
              f"({PROOF_SENT}).")
    return (f"Check which plan covered the patient on {_day(f.get('service_date'))}, then create the claim for {who_} in EMA: its A/R of {_day(to['as_of'])} lists this charge "
            f"under {who_} with no claim, and {_nothing_back(f)}.{by}",
            [*note, f"{who_} covered that day: create the claim in EMA (frequency 1) with the patient's member ID there, and send it.",
             f"The first claim was right after all: put the charge back under {grp} in EMA, and ask {grp} about that claim.", keep])


NOT_COVERED = ("26", "27", "31", "177", "200")          # the reasons that say the plan did not cover the patient that day


def ask_first(f: dict, filing: str | None, today: str) -> tuple[str, list[str]] | None:
    """What to do before a claim no payer answered is chased or sent again, with the steps under it, where its own evidence says
    the payer's silence is not the whole story (the hand read of 24 Dec 2026): EMA has no claim for the charge any more; another payer
    answered it with $0 and no reason, or its own payer did; its own payer refused the bill's earlier send because the patient was not covered that day; or the
    payer's remittances of those weeks look missing here. None for any other claim."""
    ev, grp = _ev(f), _payer(f)
    if f.get("signal") != "NO_ANSWER" or ev.get("answered_in_part"):
        return None
    to = in_ema_now(f)
    if to:
        return _no_claim(f, to, filing, today)
    two = ev.get("secondary_answer")
    if isinstance(two, dict) and two.get("no_reason") and two.get("payer"):
        who_ = two.get("name") or two["payer"]
        return (f"Call {who_} and ask how it decided this claim: it answered it on {_day(two.get('date'))} with $0 and no reason, and {grp}, "
                "the payer it was sent to, has not answered.",
                [f"It says {grp}, or another plan, is the one to pay: look the claim up on that plan's portal, and send it there if it is not on file.",
                 "It denied the claim: get the reason in writing, post it, and work that denial.",
                 "It put the amount on the patient: bill the patient, and the claim is done."])
    quiet = ev.get("silent_answer")
    if isinstance(quiet, dict):
        return (f"Call {grp} and ask how it decided this claim: its remittance of {_day(quiet.get('on'))} lists it at $0 and gives no reason.",
                ["It denied the claim: get the reason in writing, post it, and work that denial.",
                 "It put the amount on the patient: bill the patient, and the claim is done.",
                 "It decided nothing: send the claim again, and keep the clearinghouse's acceptance report as proof of timely filing."])
    no = ev.get("earlier_refusal")
    codes = [c for c in (no.get("codes") or []) if str(c).split("-")[-1] in NOT_COVERED] if isinstance(no, dict) else []
    if codes:
        from .codes import carc_text
        svc = _day(f.get("service_date"))
        why = str(carc_text(codes[0].split("-")[-1]) or "not covered that day").rstrip(".")
        return (f"Look up which plan covered the patient on {svc}: {grp} refused this bill on {_day(no.get('on'))} ({codes[0]}: {why}), and nothing "
                "has answered it since. Bill the plan that covered that day.",
                [f"Check {_poss(grp)} eligibility for {svc}, then the patient's other cards in EMA.",
                 f"{grp} did cover that day: send it the proof of coverage and ask it to process the claim again.",
                 "No plan covered that day: the patient owes it. Bill the patient."])
    gone = ev.get("answers_missing")
    if isinstance(gone, dict) and not answered_in_ema(f):
        n = gone.get("weeks") or 1
        return (f"Look it up on {_poss(grp)} portal and in EMA first: {n} {'week' if n == 1 else 'weeks'} of {_poss(grp)} remittances look missing here "
                f"({_day(gone.get('from'))} to {_day(gone.get('to'))}), so its answer may have come. Send it again only if it was never answered.",
                ["Paid or denied there: get that remittance, post it, and work what it says.",
                 "Not on file there: send it again, and keep the clearinghouse's acceptance report as proof of timely filing."])
    return None


def usual_limit(f: dict, said: str | None) -> str | None:
    """A step that names a first-filing limit, with the word that nobody has confirmed it where the rule used is only the usual one for that
    kind of payer or a plan's own that could not be checked (29 Dec 2026: 137 pages called it "its first-filing limit" and no more)."""
    if not said or "first-filing limit" not in said or "limit is not confirmed for" in said:
        return said
    end = moved_day(f)
    rule = (codes.filing_rule(end["group"], end["kind"]) if end else codes.filing_rule(f.get("payer_group"), f.get("payer_kind"), **codes.rule_facts(f)))
    if rule.get("verified"):
        return said
    return f"{said} (That limit is not confirmed for {end['plan'] if end else _payer(f)}: check it with them.)"


def says(f: dict, filing: str | None, today: str) -> str | None:
    """_says, with the word that a limit it names is not confirmed (usual_limit)."""
    return usual_limit(f, _says(f, filing, today))


def _says(f: dict, filing: str | None, today: str) -> str | None:
    """What to do about a claim no payer answered, never sent or rejected before the payer, in the words every page shows,
    from its own row; None where its evidence says no more than that no answer came. `filing`: the item's own date. What to
    do comes first and ends in twenty words at a colon, whoever the payer is: that is all a biller sees before opening the
    rest (DESIGN rule 7, story._headline)."""
    if f.get("signal") not in SIGNALS:
        return None
    ev, grp = _ev(f), _payer(f)
    batch = batch_of(f)
    if ev.get("medicare_first"):
        # (a supplement named as the claim's only payer: Medicare comes before it: 22)
        by = ev["medicare_first"].get("send_by")
        return ("Find Medicare's answer first: Medicare pays before a supplement, and nothing of Medicare's is on file for this visit. Look "
                "the claim up on Medicare's portal" + (f"; if Medicare never got it, send it there by {_day(by)}" if by and by >= today else "")
                + f". {grp} owes only what Medicare leaves (about 20% of its price, this amount): "
                + (f"take the claim out of EMA's {batch} batch and send it there with Medicare's remittance." if batch else
                   "it gets the claim with Medicare's remittance."))
    if batch and ev.get("first_answered"):
        # (the first payer has answered: the second one never got a claim, so it has nothing to answer: 25)
        two = ev["first_answered"]
        first = two.get("first_payer") or "the first payer"
        return (f"Take this claim out of EMA's {batch} batch and send it to {grp}: it is the second payer, and needs {_poss(first)} remittance"
                + (f" of {_day(two['on'])}" if two.get("on") else f" (its payment was posted in EMA on {_day(two['posted'])})" if two.get("posted") else "")
                + " with the claim." + _reach_by(ev, filing, today))
    if batch:
        since = ev.get("since") if f.get("signal") == "NOT_SENT" else None
        held = (f"EMA has held it there since {_day(since)}" if since else
                f"EMA last showed it there on {_day(ev['status_as_of'])}" if ev.get("status_as_of") else "EMA still shows it there")
        return (f"Release it from EMA's {batch} batch and send it to {grp} as a first claim: {held}, and nothing shows it was ever sent. It "
                f"can go electronically or on paper.{_reach_by(ev, filing, today)}")
    word = held_word(f)
    if word:
        went = bool(sends_on_file(ev)[0])
        if word == "Invalid":
            return (f"Read what is invalid on this claim in EMA, fix that field, then send it once: EMA calls it Invalid, so {grp} never got "
                    "it, and it goes there as a new claim. Its history in EMA, or the clearinghouse's report, names the field."
                    + _reach_by(ev, filing, today, proof=went))
        share = ev.get("asked_share") if isinstance(ev.get("asked_share"), dict) else {}
        beside = f" with {_poss(share['first'])} remittance" if share.get("first") else ""      # (a second payer's claim)
        return (f"Open the clearinghouse's rejection of this claim in EMA, fix what it names, and send it again: it was rejected before it "
                f"reached {grp}, so {grp} never got it, and it goes there as a new claim (frequency 1){beside}."
                + _reach_by(ev, filing, today, proof=went))
    if f.get("signal") != "NO_ANSWER":
        return None
    first_ask = ask_first(f, filing, today)
    if first_ask:
        return first_ask[0]
    seen = answered_in_ema(f)
    if seen:
        return (f"Open EMA's posting on this claim: it is answered in EMA, and the remittance is not on file here. {seen}. Get that remittance "
                f"({_poss(grp)} portal, or the paper EOB), then post or work what it says." + _if_no_record(ev, grp, filing, today))
    n, first, last = sends_on_file(ev)
    if n >= 2:
        svc = f.get("service_date")
        return (f"Find out why before you send it again: it went to {grp} {'twice' if n == 2 else f'{n} times'} ({_day(first)} to {_day(last)}) with "
                f"no answer. Call {grp} about it, read the clearinghouse's reports of those sends, check that the patient was covered on "
                f"{_day(svc)}, and fix what you find; only then send it." + _reach_by(ev, filing, today, proof=True))
    limit = _limit(ev, filing)
    near = _near(limit, today)
    if near and ev.get("file_by"):
        when = f"passed on {_day(limit)}" if near == "passed" else f"is {_day(limit)}"
        from .story import PROOF_SENT
        # (past the limit the proof is taken only so long: the third comparison, 25 Dec 2026, two pages named no day for it)
        until = f" It can go that way until {_day(filing)}." if near == "passed" and filing and str(filing)[:10] >= today else ""
        return (f"Look it up today: its first-filing limit {when}. Check {_poss(grp)} portal or call; if {grp} has no record of it, send it "
                f"again at once as a new claim, with proof it was first sent on time ({PROOF_SENT}).{until}")
    return None


def cant_check_says(f: dict, filing: str | None, today: str) -> str | None:
    """The step of a claim no source can show the answer to (states 'Can't check'), where its own evidence says more than to
    look it up at the payer: a supplement with no answer of Medicare's on file, or a claim EMA's own books hold nothing for.
    None for any other."""
    if f.get("signal") != "NO_ANSWER":
        return None
    ev = _ev(f)
    if ev.get("medicare_first"):
        return says(f, filing, today)
    if isinstance(ev.get("ema_nothing"), dict):
        return (f"Look this claim up in EMA, by its claim number and by the patient's visit of {_day(f.get('service_date'))}: EMA's reports hold "
                "no charge, no posting and no open balance for that day, so nothing here shows it is still owed.")
    return None


def cant_check_steps(f: dict, filing: str | None, today: str, facts: str | None = None) -> list[str] | None:
    """The steps under cant_check_says' sentence; None where there is none."""
    if not cant_check_says(f, filing, today):
        return None
    if _ev(f).get("medicare_first"):
        return steps(f, filing, today, facts)
    grp = _payer(f)
    return ["Moved to another date or another claim, voided, or closed there: nothing is owed on this one. Close it here and say what EMA shows.",
            f"Still open there, or never entered: {grp} has not answered it. Look it up on {_poss(grp)} portal, then post its answer or send the "
            "claim."] + ([facts] if facts else [])


def steps(f: dict, filing: str | None, today: str, facts: str | None = None) -> list[str] | None:
    """The steps under says' sentence in the drawer; None where the sentence is not this module's."""
    if f.get("signal") not in SIGNALS or not says(f, filing, today):
        return None
    ev, grp = _ev(f), _payer(f)
    line = [facts] if facts else []
    if ev.get("medicare_first"):
        return ["Not on file at Medicare either: correct the coverage in EMA (Medicare first, the supplement second), then send it to Medicare.",
                *line, "Medicare answered: post its remittance in EMA; most supplements then get the claim from Medicare by themselves."]
    batch = batch_of(f)
    if batch:
        return ([f"Open the claim in EMA: \"{ev.get('ema_status')}\" means it waits in EMA's {batch} batch.",
                 f"If {grp} takes electronic claims, change its way of sending to electronic and submit it. If it must go on paper, print the "
                 "form, mail it and keep the proof of mailing."] + line +
                ["Keep the clearinghouse's acceptance report (or the proof of mailing): it is the proof the claim was filed on time."])
    word = held_word(f)
    if word:
        return (["The claim's history in EMA, or the clearinghouse's report, names the field to fix."] + line + [
            "If EMA's history shows it was sent again and accepted since, it is only waiting for its answer: leave it.",
            "Keep the clearinghouse's acceptance report of the new send as proof of timely filing."])
    first_ask = ask_first(f, filing, today)
    if first_ask:
        return line + first_ask[1]
    if answered_in_ema(f):
        return (["In EMA, the claim's payments and its history name the check, or the day it was answered. Look for a scanned EOB there too."]
                + line + ["It put the amount on the patient: bill the patient, and the claim is done. It denied it: work the denial it names. "
                          "It paid: find the money and post it.",
                          f"Nothing in EMA says who answered: ask {grp} for its answer to this claim, and for a copy of that remittance."])
    n, _first, _last = sends_on_file(ev)
    to = went_to(f)
    line = ([f"The claim file shows that it went to {to}: ask there first."] if to else []) + line
    if n >= 2:
        return ([f"Ask {to or grp}: \"Do you have any of these claims? If not, what stopped them?\"",
                 "Read each send's reports at the clearinghouse (999 and 277CA): a rejection there names the reason."] + line +
                ["On file and pending: ask what is missing and send it. Denied or paid: get the EOB and post or work it here."])
    return (line + ["On file there and pending: ask what is missing and send it. Denied or paid: get the EOB and post or work it here.",
                    "Keep the clearinghouse's acceptance report of the new send as proof of timely filing."])


def own_work(f: dict, filing: str | None, today: str) -> str | None:
    """says' sentence as the words after "otherwise" of a check that comes first (a billing note nobody has read), or None."""
    from .states import unstopped
    said = unstopped(says(with_limit(f, filing), filing, today) or "")
    return said[:1].lower() + said[1:] if said else None


def who(f: dict) -> str:
    """Who does it: a claim to release, to fix or to create is the biller's; a payer to ask is the A/R follow-up's."""
    return "Biller" if batch_of(f) or held_word(f) or in_ema_now(f) else "A/R follow-up biller"


def last_word_title(word: str, on: str, grp: str, label: str) -> str:
    """The title of a claim that, by EMA's last word on it (`word`, on the day `on`), never reached its payer: never "no
    answer from <payer>", which has nothing to answer."""
    said = f"(EMA's last word, {on}): {label}"
    if _PRINT.search(word) or _BATCH.search(word):
        return f"In EMA's {'print' if _PRINT.search(word) else 'sending'} batch, never sent to {grp} {said}"
    if _REJECTED.search(word):
        return f"Rejected before reaching {grp} {said}"
    return f"Held in EMA as {word}, never sent to {grp} {said}"


def last_word_hint(word: str, on: str, grp: str, sent: str | None = None) -> str:
    """The hint of such a claim: what EMA last called it, and what that calls for. `sent`: the day after EMA's word on which the
    claim files show it sent again: it is out, and EMA's word says nothing of that send."""
    if sent:
        return (f"EMA last called this claim {word} on {on}. The claim files show it sent again on {sent}, and no answer to that is on "
                f"file: ask {grp} whether they have it, and send it once more only if they do not")
    lead = f"EMA last called this claim {word} on {on}, and no report since shows it sent again or answered: "
    if _PRINT.search(word) or _BATCH.search(word):
        return lead + f"release it from the batch and send it to {grp} as a first claim"
    return lead + f"read why in EMA (the claim's history, or the clearinghouse's report), fix it and send it to {grp} as a new claim"


def head(f: dict) -> str | None:
    """The first words of the state's reason for a claim that never reached its payer, or that EMA no longer holds; None for any other
    claim."""
    batch = batch_of(f)
    if batch:
        return f"In EMA's {batch} batch, never sent to {_payer(f)}"
    word = held_word(f)
    if word:
        return ("Invalid in EMA, never sent" if word == "Invalid" else "Rejected before it reached the payer")
    to = in_ema_now(f)
    return (f"No claim in EMA for this charge{f', now under ' + to['who'] if to.get('other') else ''}") if to else None


def verdict(f: dict) -> str | None:
    """The verdict of a claim listed as never answered that never reached its payer, or that EMA no longer holds: there is nothing to
    answer, so the payer's usual time to answer says nothing. None for any other claim."""
    said, to = head(f), in_ema_now(f)
    if f.get("signal") != "NO_ANSWER" or not said:
        return None
    ev = _ev(f)
    if to:
        return f"{said} (its A/R of {_day(to['as_of'])}), and {_nothing_back(f)}"
    on = f" (EMA's last word on it, {_day(ev['status_as_of'])})" if ev.get("status_as_of") else ""
    return f"Not at the payer: {said[:1].lower() + said[1:] if said.startswith('In ') else said}{on}, and nothing since shows it sent"


def after_medicare(ev: dict, kind: str | None, cents: int | None, service_date: str | None, first: bool = True) -> int | None:
    """The size of a claim whose only payer is a Medicare supplement: what Medicare leaves, about 20% of its price (Part B's
    coinsurance), never the whole price, with the evidence that says so and Medicare's own last day for the claim
    ('medicare_first'; not where the payer before it has answered: `first` False). Any other payer's claim keeps its size."""
    if kind != "supplement":
        return cents
    if first:
        rule = codes.filing_rule("Medicare", "medicare")
        ev["medicare_first"] = {"whole_cents": cents, "send_by": codes.window_end(service_date, rule) if service_date else None}
    return None if cents is None else int(round(cents * MEDICARE_LEAVES))


def on_top_words(unsized: list) -> str:
    """The lines of a claim nothing on file prices ([code, date, charge in cents or None]), said beside its amount: what they
    pay comes on top of it."""
    said = [f"{x[0]} ({f'${x[2] / 100:,.2f} billed' if x[2] else 'charge not known'})" for x in unsized]
    return (f"{' and '.join(said) if len(said) < 3 else ', '.join(said)} {'has' if len(said) == 1 else 'have'} no price on file: what "
            f"{'it pays' if len(said) == 1 else 'they pay'} comes on top of this amount")
