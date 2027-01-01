"""
Stories of one visit told at random: two plans, what each answers, takes back and answers again, and what EMA posts of it. Each is told twice, with
another insurer as the first plan and with the insurer's own other plan, and has to come out the same (test_a_second_plan_of_the_same_insurer.py).

A story is made from its number alone, so a number names it for good. The ones listed here are those that showed a condition of the rules no other
test showed: with that condition taken out, the story comes out differently for two plans than for two insurers.
"""
from __future__ import annotations

import datetime as dt
import random
import re

import pytest

from remitwatch import ema_ledger, ema_reports
from tests import ema_fixtures as F
from tests.review3.r3helpers import clm, sv
from tests.test_a_second_plan_of_the_same_insurer import HUMANA, _told, _twice
from tests.test_expected_amounts import who
from tests.test_states import adj, charge, later, load, pay
from tests.test_the_group_an_answer_is_filed_under import LINK, NEXT, OF, PCN

SERVICES = {"99214": (210.0, 130.0), "17110": (140.0, 90.0)}          # what was charged, and what the insurer allows
WHY = ("CO*45*", "CO*16*N706", "CO*97*", "CO*50*", "CO*96*N130", "PR*204*", "CO*197*", "CO*29*", "CO*252*N4", "PR*227*N179", "CO*22*", "OA*18*", "CO*109*")


def _cas(code: str, how: str, second: bool, left: float | None = None) -> tuple[float, list[tuple[str, str, float]], str]:
    """What an answer paid of a service, its adjustments, and its remark. left: the share the first plan's newest answer left."""
    billed, allowed = SERVICES[code]
    off, share = billed - allowed, round(allowed * 0.2, 2)
    if second:
        share = left or share
        rest = billed - share
        return {"pays": (share, [("OA", "23", rest)], ""), "part": (share / 2, [("OA", "23", rest), ("CO", "45", share / 2)], ""),
                "own share": (0.0, [("OA", "23", rest), ("PR", "1", share)], ""), "nothing": (0.0, [("OA", "23", billed)], "")}.get(how) or _no(how, billed)
    return {"pays": (allowed, [("CO", "45", off)], ""), "part": (allowed - share, [("CO", "45", off), ("PR", "2", share)], ""),
            "deductible": (0.0, [("CO", "45", off), ("PR", "1", allowed)], ""), "short": (allowed / 2, [("CO", "45", billed - allowed / 2)], "")}.get(how) or _no(how, billed)


def _no(why: str, billed: float) -> tuple[float, list[tuple[str, str, float]], str]:
    group, reason, remark = why.split("*")
    return 0.0, [(group, reason, billed)], remark


def _claim(pcn: str, status: str, ctl: str, lines: dict, sign: int = 1) -> str:
    body = "".join(sv(code, f"{sign * SERVICES[code][0]:.2f}", f"{sign * paid:.2f}", 1, "".join(f"CAS*{g}*{r}*{sign * a:.2f}~" for g, r, a in cas), "20260310")
                   + (f"LQ*HE*{remark}~" if remark and sign > 0 else "") for code, (paid, cas, remark) in lines.items())
    return clm(pcn, status, f"{sign * sum(SERVICES[c][0] for c in lines):.2f}", f"{sign * sum(v[0] for v in lines.values()):.2f}", body, who=who(900), payer_ctl=ctl,
               dos="20260310")


def _shows_two_plans(steps: list) -> bool:
    """Whether the second plan answered while an answer of the first that paid or left a share stood: one that refused everything, or had taken its
    answer back by then, may be the same plan that learned another pays first."""
    stood = []                      # the first plan's answers in force: [its claim's number at the insurer]
    order = sorted(steps, key=lambda x: (x[0], x[1] == "second"))           # (what the first took back that very day is taken back)
    for _day, plan, claims, withheld, _posted in order:
        for c in claims:
            ctl, back = c.split("*12*")[1].split("*")[0], "*22*" in c[:24]
            paid = float(c.split("*")[4]) > 0
            if plan == "first":
                stood = [x for x in stood if x[0] != ctl and x[1]] if back else stood + [(ctl, paid)] * bool(paid or "CAS*PR*1*" in c or "CAS*PR*2*" in c)
            elif not back and stood:
                return True
        if withheld and plan == "first":
            stood = [x for x in stood if x[0] != withheld[2]]
    return False


def story_of(number: int) -> dict:
    """The story's steps, made from its number: [(the day, "first" or "second", its claims, what it withholds, what EMA posts of it {code: dollars})]."""
    rng = random.Random(number)
    codes = ["99214"] if rng.random() < 0.55 else ["99214", "17110"]
    day, steps, force, n, left = dt.date(2026, 3, 25), [], {"first": [], "second": []}, 0, {}
    for _ in range(rng.choice((2, 3, 3, 4, 4, 5))):
        plan = "first" if not steps or rng.random() < 0.45 else "second"
        day += dt.timedelta(days=rng.choice((0, 6, 9, 15) if steps and all(p != plan for d, p, *_x in steps if d == day) else (6, 9, 15)))
        second, mine = plan == "second", force[plan]
        does = rng.choice(("answers", "answers", "answers", "takes back", "takes back and answers", "withholds")) if mine else "answers"
        claims, withheld, posted = [], 0.0, {c: 0.0 for c in codes}
        if does.startswith("takes back"):
            pcn, status, ctl, lines = mine.pop(rng.randrange(len(mine)))
            claims.append(_claim(pcn, "22", ctl, lines, -1))
            for c, v in lines.items():
                posted[c] -= v[0]
        if does == "withholds":
            k = rng.randrange(len(mine))
            pcn, _status, ctl, lines = mine[k]
            withheld = round(sum(v[0] for v in lines.values()), 2)
            if not withheld:
                continue
            mine.pop(k)
            for c, v in lines.items():
                posted[c] -= v[0]
            steps.append((day, plan, [], (pcn, withheld, ctl), posted))
            continue
        if does.endswith("answers"):
            n += 1
            of = codes if rng.random() < 0.8 else [rng.choice(codes)]
            ways = ("pays", "part", "own share", "nothing") if second else ("pays", "part", "part", "deductible", "short")
            lines = {c: _cas(c, rng.choice(ways) if rng.random() < (0.5 if second else 0.8) else rng.choice(WHY[:-1] if second else WHY), second, left.get(c)) for c in of}
            if not second:
                left.update({c: sum(a for g, r, a in v[1] if g == "PR" and r in ("1", "2")) for c, v in lines.items()})
            status = rng.choice(("2", "2", "2", "20", "3")) if second else rng.choice(("1", "1", "19"))
            told = (NEXT if second and rng.random() < 0.7 else PCN, "2" if status == "20" and any(v[0] for v in lines.values()) else status,
                    f"P{plan[0].upper()}{n}", lines)
            mine.append(told)
            claims.append(_claim(*told))
            for c, v in lines.items():
                posted[c] += v[0]
        steps.append((day, plan, claims, None, posted))
    return {"shows": _shows_two_plans(steps), "codes": codes, "steps": steps, "ema": rng.choice((None, None, "all", "payments")), "words": not any("*18*" in c for _d, p, cs, _w, _e in steps for c in cs if p == "second")}


def tell(w, other, story: dict) -> None:
    ema_reports.ensure_schema(w.store.conn)
    second, first = F.PAYERS["bcbs"], "Humana" if other is HUMANA else F.PAYERS["bcbs"]
    both = dict(primary=first, secondary=second)
    rows = [charge(LINK, c, SERVICES[c][0], status="Resolved/Paid", payer=first, **both, **OF) for c in story["codes"]]
    rows += [adj(LINK, "CO-45", SERVICES[c][0] - SERVICES[c][1], c, posted=dt.date(2026, 4, 4), contractual=True, payer=first, **both, **OF) for c in story["codes"]]
    for day, plan, claims, withheld, posted in story["steps"]:
        payer = other if plan == "first" else ("ANTHEM", "ANTHM")
        on = day.strftime("%Y%m%d")
        if withheld:
            from tests.test_expected_amounts import usual
            w.remit(usual("17110", "140.00", "90.00", 300, n=3), on, *payer, plb=f"PLB*1777777772*20261231*WO:{withheld[0]}*{withheld[1]:.2f}~")
        else:
            w.remit(claims, on, *payer)
        for c, dollars in posted.items():
            if dollars and (dollars > 0 or story["ema"] == "all"):
                rows.append(pay(LINK, f"TRACE{w.n:09d}", dollars, c, posted=day + dt.timedelta(days=2), payer=first if plan == "first" else second, **both, **OF))
    if story["ema"]:
        load(w.store, ema_ledger.Ledger.open(str(w.tmp / "ema_ledger.sqlite")), w.tmp, [*rows, later(posted=dt.date(2026, 6, 15))], None)


ONLY_THAT = re.compile(r"Also open on this visit: \w+ \(second payer never billed, [^)]*\)\. Work them together\.")


def both_ways(folder, number: int, kind: str = "compact") -> dict[str, list]:
    """The items of either telling. Four things may differ: a second plan nobody asked is only counted where it is the insurer's own (so no page of the
    visit names that item either), a credit joins both plans of one insurer, the rows of one day are numbered by payer, and a page names the insurer of
    the visit's other item only where it is another one."""
    story = story_of(number)
    same = lambda x: ONLY_THAT.sub("", re.sub(r"\brows? \d+|\bdue \w{3} \d+, 20\d\d", "row", x).replace(" for OTHER (", " ("))      # noqa: E731
    return {k: [tuple(y for x in it for y in [same(x) if isinstance(x, str) else x] if y != "" or x == "")
                for it in _told(w, words=story["words"])
                if it[0] not in ("SECONDARY_NOT_BILLED", "CREDIT_BALANCE")]
            for k, w in _twice(folder, "file" if story["ema"] else kind, lambda w, other: tell(w, other, story)).items()}


NUMBERS: dict[int, str] = {
    0: "a payment the other plan took back says nothing of what this plan's refusal is worth",
    122: "the same, with a second service on the claim",
    129: "EMA lists both plans under one name: whose a posting is, its check's remittance says",
    152: "what each plan paid of a service is added up apart",
    13: "a refusal is settled by an answer of the same plan",
    562: "a whole charge cut under the contract, and the service paid by the other plan",
    861: "the same, with the payment taken back",
    962: "a posting of the second plan is no payment of the first plan's own",
    2640: "the same for a posting of $0",
    5: "an answer that stands beside a refusal is the same plan's",
    226: "the same, where a reversal turns one of the two round",
    246: "a payment that answers a refusal in the archive is the same plan's",
    690: "the same, on a claim of two services",
    178: "the words name the plan that answered last; a reversal goes to an answer of the same plan whose amounts it turns round",
    198: "the same, where the first plan answered last",
    1305: "a refusal of each plan for one service: two items, never one money listed twice",
    2045: "the same, where one of the two has been taken back",
    2760: "a payment of the other plan is no part of what this one paid before",
    1415: "each plan's payments and takebacks are netted alone",
    1727: "the same, with a payment kept back by a later check",
    14: "a check that kept money back took it from one plan's payment; the page names that plan",
    170: "the same, on a claim of two services",
    5527: "a line of the page names the plan that paid",
    2021: "two old answers that each point at the other still go to the one that stays",
    1052: "what a check kept back of the first plan's payment stays the first plan's posting",
    453: "a reversal turns round an answer given before it, never one given since",
    701: "nor one of its own remittance",
    2350: "a payment taken back after the second plan answered still stood on that day",
    5062: "a posting that a reversal turns round is the plan's whose answer it turns round",
    659: "so is the reversal itself",
    2719: "a reversal in the archive belongs to the plan whose answer it turns round",
    2159: "repeat refusals of one plan fold together, never those of the two",
}


@pytest.mark.parametrize("number", list(NUMBERS), ids=lambda n: f"{n}")
def test_two_plans_of_one_insurer_read_as_two_insurers_do_whatever_happens(tmp_path, number):
    got = both_ways(tmp_path, number)
    assert got["two plans"] == got["two insurers"], NUMBERS[number]
