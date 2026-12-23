"""Ask's tool for the Insurers page (remitwatch/api_chat.py registers it): what each insurer and plan pays for each code, whether that
is under Medicare's fee, who pays the least for a code, which insurer to start with, what changed since the year before, what each
clinician is paid for a code at each office, and the payments behind a price.

Every figure is worked out by the page's own readers (insurer_map_read) over one state of the store, so Ask and the page can never
disagree. Money is given in dollars and a percent as the page draws it. A reader's sentence (no map yet, a map that is behind, the
other site) is passed on as it is. A document's `insurers` block (written) is the same views again, every row of them, written into the
file by the server: the model never copies a figure into a report. The meeting sheet is one more view there, for a paper to hand over.

Nothing the page shows is held back (the owner, 22 Dec 2026: "a chatbot with full data access"). So each price says how many payments
it rests on, how many of them were that amount, and whether fewer than MIN_PATIENTS patients are behind it, and a code whose payments
do not agree gives the amounts that were paid. Only a code with too few payments for any price is counted and not described. A plan
with few patients has no name in the map itself, so it has none here. Never given: a claim's id, and the map's own ids. The page keeps
the owner's password; Ask answers everyone signed in (the owner's decision of 7 Dec 2026: Ask is not locked to owners)."""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from contextlib import contextmanager
from datetime import date
from typing import Any, Callable, Iterator

from . import activity, codes, insurer_key, insurer_map as im, insurer_map_read as read, runtime
from .api_chat import MAX_LIST, MAX_ROWS, ToolError, _api, _dollars, _fold, _given, _takes, _text

PAGE = "Insurers"
TAKES = {"list": ("insurer", "show", "order", "against", "percent"), "plan": ("insurer", "code", "service", "against", "percent"),
         "code": ("code", "insurer", "part", "place", "clinician"), "changes": ("insurer", "code", "service"),
         "who": ("insurer", "code", "part", "place", "year"), "payments": ("insurer", "code", "part", "place", "clinician", "year")}
SHEET = {"sheet": ("insurer",)}         # the meeting sheet's half for the insurer: a view of a document's block alone
NEEDS = {"plan": ("insurer",), "code": ("code",), "who": ("insurer", "code"), "payments": ("insurer", "code"), "sheet": ("insurer",)}
SUCH_AS = {"insurer": "the name of an insurer or a plan, or part of it", "code": "such as 99213"}
# the list's orders, each the way round the question means it: the field, and 1 for the lowest first
ORDERS = {"money": ("year_allowed_cents", -1), "gain": ("gain_cents", -1), "percent": ("pct", 1), "change": ("change", 1)}
AGAINST = {"medicare": "Medicare's fee", "others": "your other insurers"}
PARTS = {k or "whole": words for k, words in im.PARTS.items()}
# the most rows one answer holds. What is left out is always counted beside them
MOST_PLANS, MOST_INSURERS, MOST_ROWS, MOST_CHANGES, MOST_APART = 40, 25, 40, 25, 10       # (MOST_APART: drugs, and codes with no one price)
HIGHEST = 10            # of a code's rows, those kept for the highest prices, when there are more than MOST_ROWS
SEVERAL = 5             # plans answered at once, where a name fits several and one code or service is asked for
NAMED = 10              # plans named in one sentence or list of names, and three times as many insurers

# sentences of the page itself (PAGE_WORDS: static/insurers.js has them word for word), then this tool's own
PRICE = "A price is what the insurer allows for one unit of a code: its own part plus the patient's."
ENOUGH = (f"A price is compared only when at least {im.FEW_LINES} payments back it and at least {im.PRICE_SHARE:.0%} of them are the same "
          "amount.")
COMPARED_ONCE = f"A price is compared once at least {im.FEW_LINES} payments back it."
NO_PROMISE = "It is a measure of the months shown, not a promise about next year."
FULL_PRICE = ("We read it on payments at full price only: the insurer paying first, the first procedure of the day, no modifier that changes "
              "the price.")
CONTRACT = "This is a contract question. None of it can be appealed."
NOT_ALL = "No practice gets all of this. Use it to choose where to start."
NO_FEES = "Your contract's own fees are not on file, so this page cannot say whether it paid what it agreed to."
OWN_CHARGE = "No code is compared with more than your own average charge for it."
OR_OWN_CHARGE = ", or your own average charge where that is lower"
NOTHING_MOVED = f"No price that can be compared with last year's moved by {im.CHANGE_MIN:.0%} or more"
EVERY_YEAR = "These add up every year on file."
ONE_LIST = "Plans on one price list share a row. A plan whose own payments show another price has its own."
NONE_PAID = "No insurer of this kind paid you in these months."
NO_OFFICE = "Office not known"
TWO_YEARS = f"That takes {im.PRICE_LINES} payments in both years."
PAGE_WORDS = (PRICE, ENOUGH, NO_PROMISE, FULL_PRICE, CONTRACT, NOT_ALL, NO_FEES, OWN_CHARGE, OR_OWN_CHARGE, NOTHING_MOVED, EVERY_YEAR,
              ONE_LIST, NONE_PAID, "Nothing is known yet of", "other: too little of what it paid has", "others: too little of what they paid has",
              "No plan can be compared yet", COMPARED_ONCE, TWO_YEARS, "No payment at full price is on file for",
              "Every insurer you can negotiate with pays at least", "as far as its prices can be read", "No insurer has paid you for", NO_OFFICE)
GAIN = "gain is what these months' services would allow at the comparison price, less what they allow at the prices now."
FEW_PATIENTS = f"fewer than {im.MIN_PATIENTS} patients: for inside use, the meeting sheet leaves it out"
SAY_ON = f"Say a price that rests on fewer than {im.PRICE_LINES} payments with its count."
NO_ONE_PRICE = "no_one_price: the payments do not agree on an amount, so give what was paid and on how many payments, never one price."
OTHER_PAYMENTS = "The code's other payments are in the lines table (query)."
HOW = {"list": (GAIN, OWN_CHARGE, NO_PROMISE, NOT_ALL, CONTRACT, NO_FEES, ENOUGH),
       "plan": (PRICE, SAY_ON, NO_ONE_PRICE, ENOUGH, GAIN, OWN_CHARGE, NO_PROMISE, CONTRACT, NO_FEES,
                "Short payments can be appealed, and they are not part of the gain."),
       "code": (PRICE, SAY_ON, NO_ONE_PRICE, ONE_LIST),
       "changes": (PRICE, f"A price is listed when it moved by {im.CHANGE_MIN:.0%} or more since the year before.", TWO_YEARS),
       "who": (PRICE, FULL_PRICE, "paid_most_often is on on_payments of the of_payments of that clinician there.", OTHER_PAYMENTS),
       "payments": (PRICE, FULL_PRICE, "These are the payments it is read on.", OTHER_PAYMENTS)}

PROPS: dict[str, dict] = {
    "view": {"type": "string", "enum": list(TAKES),
             "description": "list (the default): every plan, and the insurer to start with. plan: one plan's prices, code by code. code: one "
                            "code at every insurer, the lowest price first. changes: the prices cut or raised since the year before. who: "
                            "one code at one plan, by clinician and office. payments: the payments behind that price, the newest first."},
    "insurer": {"type": "string", "description": "An insurer's or a plan's name, or part of it: Humana, Aetna Medicare Advantage, BCBS PPO. "
                                                 "plan, who and payments need it; without it the other views answer for every insurer."},
    "code": {"type": "string", "description": "A billing code, five characters with no modifier: 17311, J3301. code, who and payments need "
                                              "it; in plan and changes it narrows the answer to that code."},
    "service": {"type": "string", "enum": list(activity.FAMILY_LABEL.values()),
                "description": "plan and changes: one kind of service, where a question names no code (a biopsy, a visit)."},
    "against": {"type": "string", "enum": list(AGAINST),
                "description": "list and plan: what the prices are compared with. medicare (the default): Medicare's fee; others: the "
                               "middle price of the practice's other insurers of the same kind."},
    "percent": {"type": "integer", "description": f"With against=medicare: the percent of Medicare's fee to compare with, {im.PCT_RANGE[0]} "
                                                  f"to {im.PCT_RANGE[1]} (100 is the default)."},
    "show": {"type": "string", "enum": list(im.SHOW),
             "description": "list: the insurers the practice can negotiate with (negotiable, the default), those whose prices the "
                            "government sets (government), or all (the default where an insurer is named)."},
    "order": {"type": "string", "enum": list(ORDERS),
              "description": "list: money (the most allowed first, the default), gain (the most to gain first), percent (who pays the lowest "
                             "percent of the comparison first) or change (the deepest cut first)."},
    "part": {"type": "string", "enum": list(PARTS), "description": "code, who, payments: the whole service, the reading only (26) or the "
                                                                   "technical part only (TC). Left out: as the practice bills it most."},
    "place": {"type": "string", "enum": list(im.PLACES), "description": "code, who, payments: where it is done; center is a surgery center's "
                                                                        "own fee. Left out: where the practice bills it most."},
    "clinician": {"type": "string", "enum": list(im.CLINICIANS),
                  "description": "code, payments: the type of clinician, whose prices differ: physician, pa_np (a PA or NP), any (a drug, a "
                                 "supply or a test) or unnamed. Left out: the type the practice bills it under most; payments: every type."},
    "year": {"type": "string", "description": "who, payments: the year of service, 2026. Left out: the year the price is read in."},
}
TOOLS = [
    {"name": "insurers",
     "description": "What each insurer and plan pays the practice for each code, read from its own remittances: the Insurers page's own "
                    "figures over the last full months of payments, with the months, and how many payments each price rests on. Use it "
                    "first for any question on what an insurer pays, its prices or a contract. "
                    "view='list' (the default): every plan with what it allowed, what its prices come to as a percent of Medicare's fee, "
                    "how they moved since last year, what the same services would allow at that fee, and the insurer to start with. "
                    "Use it for which insurer to renegotiate first, and order='percent' for who pays the least overall. view='plan': one "
                    "plan's prices against Medicare's fee or the middle of the other insurers, for whether it pays under Medicare for a "
                    "code or a kind of service (service='Biopsies'). view='code': one code at every insurer, for who pays the least or "
                    "the most for it. view='changes': every price that was cut or raised since the year before. view='who': what each "
                    "clinician is paid for a code at each office by one plan. view='payments': the payments behind that price: day, "
                    "clinician, office, units, charge, allowed, paid, the patient's part. What a contract says is not on file. For rates "
                    "by payer group as the Rates tab shows them, use rates.",
     "input_schema": {"type": "object", "properties": PROPS, "additionalProperties": False}},
]


# ------------------------------------------------------------------------------------------------------------- what is asked for
def _choice(args: dict, key: str, words: dict[str, str]) -> str | None:
    """An input that is one of `words` ({its value: the page's words for it}), by either and however it is written; None when not sent."""
    if args.get(key) in (None, ""):
        return None
    want = _fold(_text(args[key], 60, key))
    for value, label in words.items():
        if want in (_fold(value), _fold(label)):
            return value
    raise ToolError(f"{key} is one of: " + "; ".join(words if key == "view" else PROPS[key]["enum"]) + ".")


def _percent(v: Any) -> int:
    low, high = im.PCT_RANGE
    if isinstance(v, str) and re.fullmatch(r"\s*[0-9]{1,3}\s*%?\s*", v):
        v = int(v.strip(" \t\n%"))
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not low <= v <= high or v != int(v):
        raise ToolError(f"percent is a whole number from {low} to {high}: the percent of Medicare's fee to compare with.")
    return int(v)


def _year(v: Any) -> str | None:
    year = _text(v, 40, "A year")
    if year and not re.fullmatch(r"20[0-9]{2}", year):
        raise ToolError("year is a year of service in four digits, such as 2026.")
    return year or None


def _asked(args: dict, takes: dict[str, tuple] = TAKES) -> tuple[str, dict]:
    """The view, and each input as the readers take it. All of it is checked before the store is read, and none of it is repeated in a
    refusal: what a person typed may hold anything."""
    view = _choice(args, "view", dict.fromkeys(takes, "")) or "list"
    _given(args, view, takes)
    code = _text(args.get("code"), 12, "A code").upper()
    if code and not re.fullmatch(r"[A-Z0-9][0-9]{3}[A-Z0-9]", code):        # (the page's own rule: IM_CODE)
        raise ToolError("A code is five characters with no modifier, such as 99213, J3301 or 0054T. part asks for a modifier 26 or TC.")
    against, percent, part = _choice(args, "against", AGAINST) or "medicare", args.get("percent"), _choice(args, "part", PARTS)
    if against == "others" and percent not in (None, ""):
        raise ToolError("percent is of Medicare's fee: leave it out with against=others.")
    asked = {"insurer": _text(args.get("insurer"), 200, "An insurer's name"), "code": code,
             "service": _choice(args, "service", activity.FAMILY_LABEL), "base": (against, 100 if percent in (None, "") else _percent(percent)),
             "show": _choice(args, "show", im.SHOW), "order": _choice(args, "order", dict.fromkeys(ORDERS, "")) or "money",
             "part": "" if part == "whole" else part, "place": _choice(args, "place", im.PLACES),
             "clinician": _choice(args, "clinician", im.CLINICIANS), "year": _year(args.get("year"))}
    for needs in NEEDS.get(view, ()):
        if not asked[needs]:
            raise ToolError(f"The {view} view needs {needs}: {SUCH_AS[needs]}.")
    return view, asked


def _wanted(asked: dict) -> Callable[[str], bool]:
    """Whether a code is what was asked for: the one code, the codes of one kind of service, or every code."""
    return lambda code: asked["code"] in ("", code) and asked["service"] in (None, activity.service_family(code))


def _what(asked: dict) -> str:
    return asked["code"] or activity.FAMILY_LABEL.get(asked["service"], "")


# --------------------------------------------------------------------------------------------------------- the plans a name fits
# words that say what kind of plan it is: they choose among an insurer's plans and never stand for its name
KINDS = frozenset("medicare advantage ma medicaid medigap supplement commercial fep federal employee program bluecard tricare va managed care "
                  "part ppo hmo pos epo indemnity exchange".split())
NO_NAME = frozenset("the a an and or of for on plan plans insurance insurer insurers product products".split())
SHORT_FOR = {"medicare_advantage": "MA", "supplement": "Medigap"}      # as people say a line of business, beside its own words


def _split(text: str) -> list[str]:
    """The words of a name in lower case, without a possessive: Aetna's PPO is aetna, ppo."""
    return re.findall(r"[^\W_]+", re.sub(r"['\u2019]s\b", "", text.lower()))


class _Names:
    """The plans on file as a person may name them, the most allowed first. `label`: {plan id: its name on the page, with its price list
    where two plans have the same name}. A label can be asked back."""

    def __init__(self, conn):
        self.rows = read._rows(conn, """SELECT p.plan_id, p.insurer_id, p.name, p.short_name, p.insurer, p.lob, p.ptype, p.payer_names,
                                               l.name AS list_name
                                        FROM imap_plans p LEFT JOIN imap_lists l ON l.list_id = p.list_id
                                                          LEFT JOIN imap_uses u ON u.plan_id = p.plan_id
                                        GROUP BY p.plan_id ORDER BY SUM(COALESCE(u.year_allowed_cents, 0)) DESC, p.name, p.plan_id""")
        alike = Counter(p["name"] for p in self.rows)
        for p in self.rows:
            on = f", price list {p['list_name']}" if p["list_name"] else ", on several price lists"
            p["label"] = p["name"] + (on if alike[p["name"]] > 1 else "")
            p["words"] = set(_split(" ".join(filter(None, (p["name"], p["insurer"], p["ptype"], insurer_key.LOB_WORDS.get(p["lob"]),
                                                           SHORT_FOR.get(p["lob"]), *json.loads(p["payer_names"]))))))
        alike, seen = Counter(p["label"] for p in self.rows), Counter()
        for p in self.rows:
            seen[p["label"]] += 1
            if alike[p["label"]] > 1:
                p["label"] += f" ({seen[p['label']]} of {alike[p['label']]})"
        self.label = {p["plan_id"]: p["label"] for p in self.rows}

    def matching(self, typed: str) -> list[str]:
        """The plans a name fits: those called exactly that, else an insurer's, else those that hold every word of it. A word counts by its
        start (two letters are a whole word: MA is no MAPLE), and a payer's other names stand for its insurer (UHC, BCBS)."""
        want, words = _fold(typed), [w for w in _split(typed) if w not in NO_NAME]
        for field in ("label", "name", "short_name", "insurer"):
            exact = [p["plan_id"] for p in self.rows if want and _fold(p[field]) == want]
            if exact:
                return exact
        family = insurer_key.family_of(codes.payer_group_kind(typed, None)[0], typed)

        def fits(p: dict, w: str) -> bool:
            return w in p["words"] or len(w) > 2 and any(x.startswith(w) for x in p["words"]) or p["insurer"] == family and w not in KINDS
        return [p["plan_id"] for p in self.rows if words and all(fits(p, w) for w in words)]

    def named(self, ids: list[str], most: int = NAMED) -> str:
        more = f"; and {len(ids) - most:,} more" if len(ids) > most else ""
        return "; ".join(self.label[i] for i in ids[:most]) + more

    def beside(self, ids: list[str]) -> dict | None:
        """The other plans of the insurers a name fits: what the answer is not about."""
        insurers = {p["insurer"] for p in self.rows if p["plan_id"] in ids}
        others = [p["plan_id"] for p in self.rows if p["insurer"] in insurers and p["plan_id"] not in ids]
        return {"plans": len(others), "names": [self.label[i] for i in others[:NAMED]]} if others else None

    def unknown(self) -> str:
        """The same words for a name that is nowhere and for a plan too small to be named: that it is there may not be said."""
        insurers, most = list(dict.fromkeys(p["insurer"] for p in self.rows)), 3 * NAMED
        return (f"No insurer or plan of that name is on the Insurers page, which never names one with fewer than {im.MIN_PATIENTS} patients. "
                f"The insurers it names: {'; '.join(insurers[:most]) or 'none yet'}{'; and more' if len(insurers) > most else ''}.")


# ------------------------------------------------------------------------------------------------------- the figures as given
def _kept(**fields) -> dict:
    """The fields that have something to say."""
    return {k: v for k, v in fields.items() if v is not None}


def _usd(cents: int | None) -> float | None:
    return None if cents is None else _dollars(cents)


def _pct(x: float | None) -> int | None:
    """A whole percent, a half up, as the page rounds it (Math.round)."""
    return None if x is None else math.floor(100 * x + 0.5)


def _share(x: float | None) -> int | str | None:
    """The same of a share, where the page writes a sliver as '<1%'."""
    return "under 1" if x is not None and 0 < x < 0.005 else _pct(x)


def _way(r: dict) -> str:
    """How a code is billed, in the page's words: Office, PA or NP."""
    return ", ".join(filter(None, (im.PLACES[r["place"]], im.PARTS[r["part"]] if r["part"] else "", im.CLINICIANS[r["clinician"]])))


def _apart(rows: list[dict]) -> tuple[list[dict], list[dict], list[dict]]:
    """The rows whose payments tell a price, those that were paid several amounts, and those with too few payments for either."""
    none = [r for r in rows if r["price_from"] == "none"]
    return [r for r in rows if read._told(r)], [r for r in rows if not read._told(r) and r not in none], none


def _first(name: str, rows: list, most: int, draw: Callable, unit: str, cents: str = "") -> dict:
    """The first rows of a list, and beside them how many more there are: a list is never cut in silence."""
    rest = rows[most:]
    left = {unit: len(rest)} | ({"allowed": _usd(sum(r[cents] for r in rest))} if cents else {})
    return {name: [draw(r) for r in rows[:most]]} | ({name + "_left_out": left} if rest else {})


def _figures(r: dict, against: str) -> dict:
    """The money of a plan, of an insurer or of all of them together, as its row on the page has it."""
    return _kept(
        allowed=_usd(r["year_allowed_cents"]), of_your_money_pct=_share(r["share"]),
        paid_with_no_allowed_amount=_usd(r.get("no_allowed_cents")) or None, pct_of_comparison=_share(r.get("pct")),
        pct_of_your_other_insurers=None if against == "others" else _share(r.get("others_pct")),        # (else it is the one before)
        change_since_last_year_pct=_pct(r.get("change")), gain=_usd(r["gain_cents"]),
        prices_compared_with_your_own_charge=r["at_charge_n"] or None, short_payments=r["open_n"] or None,
        short_dollars=_usd(r["open_cents"]) if r["open_n"] else None, short_payments_waiting=r["waiting_n"] or None, note=r.get("note"))


def _at_it(r: dict) -> int | None:
    """How many of the payments behind a price were that amount. Those of a price list are of every plan on it."""
    return None if r["price_share"] is None else math.floor(r["price_share"] * r["price_lines"] + 0.5)


def _price(r: dict, year: str | None) -> dict:
    """What every row says of its price, as the page has it: the amount, or what was paid where there is no one price; what that rests on;
    Medicare's fee and the year before."""
    amounts, same = r["amounts"], _at_it(r)
    if read._told(r):
        paid = {"price": _usd(r["price_cents"]), "payments_behind_it": r["price_lines"], "of_them_at_this_price": same}
    elif amounts:
        paid = {"no_one_price": {"amounts": [{"dollars": _usd(a["per_cents"]), "payments": a["lines"]} for a in amounts["rows"]]} | _kept(
            other_amounts=amounts["n"] - len(amounts["rows"]) or None,
            half_of_the_payments_between=[_usd(amounts["middle_from_cents"]), _usd(amounts["middle_to_cents"])]),
            "payments_behind_it": r["price_lines"]}
    else:
        paid = {"no_one_price": {"paid_most_often": _usd(r["price_cents"]), "on_payments": same}, "payments_behind_it": r["price_lines"]}
    return paid | _kept(
        price_read_in=None if r["price_year"] == year else r["price_year"], read_from=im.PRICE_FROM[r["price_from"]] if read._told(r) else None,
        few_patients=FEW_PATIENTS if r["few_patients"] else None, medicares_fee=_usd(r["medicare_cents"]),
        medicares_fee_is=im.MEDICARE_FROM["paid"] if r["medicare_from"] == "paid" else None, price_the_year_before=_usd(r["last_cents"]),
        change_pct=_pct(r["change"]))


# ---------------------------------------------------------------------------------------------------------------------- the views
def _listed(conn, ids: list[str] | None, asked: dict) -> tuple[dict, list, list, list, list]:
    """The page's list, and of what was asked for: its plans and its insurers in the order asked for (one with no such figure comes last),
    the plans that paid nothing in these months and those that pay second."""
    d = read.list_answer(conn, *asked["base"], show=asked["show"] or ("negotiable" if ids is None else "all"))
    field, sign = ORDERS[asked["order"]]

    def in_order(rows: list[dict]) -> list[dict]:
        return sorted(rows, key=lambda r: (r[field] is None, sign * (r[field] or 0)))

    def fits(p: dict) -> bool:
        return ids is None or p["plan_id"] in ids
    # (an insurer's sum over plans the name left out would only puzzle: the page's own search shows the plans alone)
    return (d, in_order([p for i in d["insurers"] for p in i["plans"] if fits(p)]),
            in_order([i for i in d["insurers"] if all(map(fits, i["plans"]))]), *([p for p in d[k] if fits(p)] for k in ("quiet", "second")))


def _list_view(conn, names: _Names, ids: list[str] | None, asked: dict) -> dict:
    d, plans, whole, quiet, second = _listed(conn, ids, asked)
    against = asked["base"][0]

    def plan(p: dict) -> dict:
        return {"plan": names.label[p["plan_id"]], "insurer": p["insurer"], **_figures(p, against), **_kept(holds_small_plans=p["folded"] or None)}
    out = {"against": d["against"]}
    if ids is None:
        out |= {"start_with": _start_with(d, names), "shown": im.SHOW[d["show"]]}
    out |= _first("plans", plans, MOST_PLANS, plan, "plans", "year_allowed_cents")
    if whole:
        out |= _first("insurers", whole, MOST_INSURERS, lambda i: {"insurer": i["name"], "plans": len(i["plans"]), **_figures(i, against)},
                      "insurers", "year_allowed_cents")
    if ids is None:
        out |= {"together": _figures(d["together"], against) | _kept(gain_from_the_insurer=_usd(d["together"]["insurer_part_cents"])),
                "paid_nothing_in_these_months": {"plans": len(quiet)},
                "pay_second": {"plans": len(second), "paid": _usd(sum(p["year_paid_cents"] for p in second))}}
        return out | _kept(words=None if plans else NONE_PAID)
    if quiet:
        out |= _first("paid_nothing_in_these_months", quiet, NAMED,
                      lambda p: {"plan": names.label[p["plan_id"]], "last_payment": p["last_month"]}, "plans")
    if second:
        out |= _first("pay_second", second, NAMED,
                      lambda p: {"plan": names.label[p["plan_id"]], "lines": p["year_lines"], "paid": _usd(p["year_paid_cents"])}, "plans")
    return out | _kept(words=None if plans or quiet or second else "None of the plans that name fits is of the kind shown. show=all has all.")


def _start_with(d: dict, names: _Names) -> dict:
    """The page's own card: the insurer's plans with the most to gain, and the plan with the largest part of it; where none pays under
    the comparison, those that pay the least of it."""
    lead, at = d["lead"], _compared_with(d["against"])
    if not lead:
        return {"words": f"No plan can be compared yet. {COMPARED_ONCE}"}
    who = plan = names.label[lead["plan_id"]]
    if lead["plans_n"] > 1:
        who = (lead["insurer"] + ("' " if lead["insurer"][-1:] in "sS" else "'s ")
               + ("Medicare Advantage" if lead["payer_kind"] == "medicare_advantage" else "commercial") + " plans")
    if lead["kind"] == "none":
        unread, held = lead["unread_n"], OR_OWN_CHARGE if lead["at_charge_n"] else ""
        return {"words": f"Every insurer you can negotiate with pays at least {at}{held}, as far as its prices can be read. The lowest "
                         f"{'is' if who == plan else 'are'} {who}, at {_share(lead['pct'])}%."
                         + (f" Nothing is known yet of {unread} {'other: too little of what it paid has' if unread == 1 else 'others: too little of what they paid has'}"
                            " a price." if unread else "")}
    return {"with": who, "pct_of_comparison": _share(lead["pct"]), "gain": _usd(lead["gain_cents"]),
            "gain_from_the_insurer": _usd(lead["insurer_part_cents"]), "gain_from_patients": _usd(lead["patient_part_cents"])} | _kept(
                prices_compared_with_your_own_charge=lead["at_charge_n"] or None) | (
        {} if who == plan else {"plans_added_up": lead["plans_n"], "largest_part": {"plan": plan, "gain": _usd(lead["plan_gain_cents"])}}
    ) | {"words": CONTRACT}


def _compared_with(against: dict) -> str:
    return ("the middle of " if against["kind"] == "others" else "") + against["words"]


def _plan_view(conn, names: _Names, ids: list[str], asked: dict) -> dict:
    """One plan's page, whole or for one code or service; or that code or service at each plan a name fits."""
    wanted, what = _wanted(asked), _what(asked)

    def page(plan_id: str, most: int) -> tuple[dict, dict]:
        d = read.plan_answer(conn, plan_id, *asked["base"])
        return d, {"plan": names.label[plan_id], "insurer": d["plan"]["insurer"], "patients": d["plan"]["patients"], **_prices(d, wanted, what, most)}
    if len(ids) == 1:
        d, prices = page(ids[0], MOST_ROWS)
        return {"against": d["against"], **_about(d, names, asked["base"][0]), **prices}
    having = _paid_for(conn, names, ids, asked)
    if not having:
        return {"plans": [], "words": _no_payment(what)}
    got, more = [page(i, MOST_ROWS // min(len(having), SEVERAL)) for i in having[:SEVERAL]], having[SEVERAL:]
    return {"against": got[0][0]["against"], "plans": [prices for _d, prices in got]} | _kept(
        plans_left_out={"plans": len(more), "names": [names.label[i] for i in more[:NAMED]]} if more else None,
        plans_not_paid_for_it=len(ids) - len(having) or None)


def _paid_for(conn, names: _Names, ids: list[str], asked: dict) -> list[str]:
    """Of the plans a name fits, those that paid for the code or service asked for. Without one, a person says which plan is meant."""
    if not _what(asked):
        raise ToolError(f"That name fits {len(ids):,} plans: {names.named(ids)}. Ask again with one of them, or with a code or a service to "
                        "have it at all of them.")
    wanted = _wanted(asked)
    paid = {plan for plan, code in conn.execute("SELECT DISTINCT plan_id, code FROM imap_cells") if wanted(code)}
    return [i for i in ids if i in paid]


def _about(d: dict, names: _Names, against: str) -> dict:
    """What a plan's page says above its codes. Its figures are of all its services, whatever code or service was asked for."""
    p, shared, questions = d["plan"], d["shares_with"], d["questions"]
    return _kept(
        paid_under_the_names=d["payer_names"] or None, holds_small_plans=p["folded"] or None,
        price_list_shared_with={"plans": len(shared), "names": [names.label[x["plan_id"]] for x in shared[:NAMED]]} if shared else None,
        the_whole_plan=_figures(p, against) | _kept(
            pct_read_on_pct_of_its_services=None if p["pct"] is None else _share(p["compared_share"]), other_insurers_compared=p["others_n"],
            medicares_change_pct=_pct(p["medicare_change"]), one_flat_pct_of_medicares_fee=_share((d["spread"] or {}).get("flat")),
            gain_where_it_pays_less=_usd(p["below_cents"]), gain_where_it_pays_more=_usd(p["above_cents"]),
            gain_from_the_insurer=_usd(p["insurer_part_cents"]),
            gain_from_patients=None if p["gain_cents"] is None else _usd(p["gain_cents"] - p["insurer_part_cents"]),
            contract_questions={"questions": len(questions), "dollars": _usd(sum(f["cents"] for f in questions)), "words": EVERY_YEAR}
            if questions else None,
            rate_cut_alert_open=True if d["cut"] else None))


def _off_list(r: dict) -> int | None:
    """How far a plan's own price is from that of the price list it shares, in whole percents. (A code's rows are not held to their list.)"""
    listed = r.get("list_cents") if r["price_from"] == "plan" else None
    return _pct((r["price_cents"] - listed) / listed) or None if listed else None


def _prices(d: dict, wanted: Callable[[str], bool], what: str, most: int) -> dict:
    """A plan's prices, the largest gain first; its codes with no one price, by what was paid; and how many have too few payments."""
    def price(r: dict) -> dict:
        return _kept(
            code=r["code"], service=r["family"], billed_as=_way(r), units=r["units"], allowed=_usd(r["allowed_cents"]),
            **_price(r, d["price_year"]), against_its_price_list_pct=_off_list(r), comparison_price=_usd(r["against_cents"]),
            pct_of_comparison=_share(r["pct"]), middle_of_your_other_insurers=_usd(r["others_cents"]),
            other_insurers_with_a_price=r["others_n"] or None, gain=_usd(r["gain_cents"]), note=r["note"])
    rows, apart = ([r for r in d[k] if wanted(r["code"])] for k in ("rows", "apart"))
    told, several, none = _apart(rows)
    kept_apart = [r for r in apart if r["price_from"] != "none"]
    few = len(none) + len(apart) - len(kept_apart)
    out = _first("prices", told, most, price, "prices", "allowed_cents")
    for name, of in (("no_one_price", several), ("drugs_skin_substitutes_and_radiation", kept_apart)):
        if of:
            out |= _first(name, of, min(most, MOST_APART), price, "codes", "allowed_cents")
    words = None if told or several or kept_apart else _too_few(what) if few or not what else _no_payment(what)
    return out | _kept(too_few_payments_for_a_price={"codes": few} if few else None, words=words)


def _no_payment(what: str) -> str:
    return f"No payment for {what} by the plan you asked for is in these figures."


def _too_few(what: str) -> str:
    return f"Too few payments{f' for {what}' if what else ''} to tell a price. The payments view lists them, one plan and one code at a time."


def _at_code(conn, ids: list[str] | None, asked: dict) -> tuple[dict, list[dict]]:
    """A code's page, and its rows of the plans asked for."""
    d = read.code_answer(conn, *(asked[k] for k in ("code", "part", "place", "clinician")))
    return d, [r for r in d["rows"] if ids is None or not set(ids).isdisjoint(p["plan_id"] for p in r["plans"])]


def _code_view(conn, names: _Names, ids: list[str] | None, asked: dict) -> dict:
    d, rows = _at_code(conn, ids, asked)
    told, several, none = _apart(rows)

    def price(r: dict) -> dict:
        on = [names.label[p["plan_id"]] for p in r["plans"]]
        return {"plans": on[:NAMED]} | _kept(
            more_plans=len(on) - NAMED if len(on) > NAMED else None, insurer=r["insurer"], **_price(r, d["price_year"]),
            pct_of_medicares_fee=_share(r["pct"]), units=r["units"], allowed=_usd(r["allowed_cents"]))
    # (the lowest and the highest are both asked for, so what does not fit is left out between them)
    shown = told if len(told) <= MOST_ROWS else told[:MOST_ROWS - HIGHEST] + told[-HIGHEST:]
    others = [_way(c) for c in d["choices"] if _way(c) != _way(d)]
    if told or several:
        words = None
    elif none:
        words = _too_few(d["code"])
    elif d["rows"]:         # (paid for by insurers that were not asked about)
        words = _no_payment(d["code"] + " billed this way")
    else:
        words = f"No insurer has paid you for {d['code']} billed this way."
    return {"against": d["against"], "code": d["code"], "service": d["family"], "billed_as": _way(d),
            "medicares_published_fee": [{"state": m["state"], "dollars": _usd(m["cents"])} for m in d["medicare"]],
            "prices": [price(r) for r in shown]} | (
        _first("no_one_price", several, MOST_APART, price, "rows", "allowed_cents") if several else {}) | _kept(
        prices_left_out={"prices": len(told) - len(shown), "words": f"between the lowest {MOST_ROWS - HIGHEST} and the highest {HIGHEST}"}
        if len(shown) < len(told) else None,
        too_few_payments_for_a_price={"plans": sum(len(r["plans"]) for r in none)} if none else None, other_ways_billed=others or None, words=words)


def _moved(conn, names: _Names, ids: list[str] | None, asked: dict) -> tuple[read._Map, list[dict], list[dict]]:
    """What changed at every plan: the map, the prices that can be compared with the year before, and those that moved, the most allowed
    first. The page has this table on one plan's page only, and reading every plan's page would take minutes: the rule of that table
    (plan_answer's `changes`) is applied here to the same rows, read once. tests/test_ask_insurers.py holds the two to the same answer."""
    m, wanted = read._Map(conn), _wanted(asked)
    both = [c for plan_id in (list(names.label) if ids is None else ids) for c in m.services(plan_id)
            if c["price_cents"] and c["last_cents"] and wanted(c["code"])]
    moved = [c for c in both if abs(c["price_cents"] - c["last_cents"]) >= im.CHANGE_MIN * c["last_cents"]]
    return m, both, sorted(moved, key=lambda c: -c["year_allowed_cents"])


def _none_moved(both: list[dict]) -> str:
    return f"{NOTHING_MOVED}. {TWO_YEARS}" if both else f"No price here can be compared with last year's. {TWO_YEARS}"


def _changes_view(conn, names: _Names, ids: list[str] | None, asked: dict) -> dict:
    m, both, moved = _moved(conn, names, ids, asked)
    year = im.info(conn)["price_year"]

    def change(c: dict) -> dict:
        return _kept(
            plan=names.label[c["plan_id"]], insurer=m.plans[c["plan_id"]]["insurer"], code=c["code"], service=read._family(c["code"]),
            billed_as=_way(c), price_the_year_before=_usd(c["last_cents"]), price_now=_usd(c["price_cents"]),
            price_read_in=None if c["price_year"] == year else c["price_year"], change_pct=_pct(read._change(c["price_cents"], c["last_cents"])),
            medicares_change_pct=_pct(read._change(c["medicare_cents"], c["medicare_last_cents"])), allowed=_usd(c["year_allowed_cents"]),
            few_patients=FEW_PATIENTS if c["few_patients"] else None)
    cuts, raises = ([c for c in moved if (c["price_cents"] < c["last_cents"]) == cut] for cut in (True, False))
    return {"compared": {"plans": len({c["plan_id"] for c in both}), "prices": len(both)},
            "plans_that_cut": len({c["plan_id"] for c in cuts}), "plans_that_raised": len({c["plan_id"] for c in raises}),
            **_first("cuts", cuts, MOST_CHANGES, change, "prices", "year_allowed_cents"),
            **_first("raises", raises, MOST_CHANGES, change, "prices", "year_allowed_cents")} | _kept(
        words=None if moved else _none_moved(both))


def _one_plan(conn, names: _Names, ids: list[str], asked: dict) -> tuple[str, str, str] | None:
    """The one plan asked about, and the part and place the code was paid by: as asked, else the way it allowed the most. None where it
    paid nothing for it. Of the plans a name fits, only those that paid for the code are asked about."""
    ways = [w for w in read._rows(conn, "SELECT plan_id, part, place, clinician, year_allowed_cents FROM imap_cells WHERE code = ?", (asked["code"],))
            if w["plan_id"] in ids and all(asked[k] in (None, w[k]) for k in ("part", "place", "clinician"))]
    having = [i for i in ids if any(w["plan_id"] == i for w in ways)]
    if len(having) > 1:
        raise ToolError(f"That name fits {len(having):,} plans that paid for {asked['code']}: {names.named(having)}. Ask again with one of them.")
    allowed: Counter = Counter()
    for w in ways:
        allowed[w["part"], w["place"]] += w["year_allowed_cents"]
    return (having[0], *min(allowed, key=lambda way: (-allowed[way], way))) if having else None


def _of_one_plan(d: dict, names: _Names) -> dict:
    """What the two views of one plan and one code start with. `d` is who_answer's: the plan's price in the year asked for."""
    prices = {im.CLINICIANS[k]: _usd(cents) for k, cents in d["prices"].items() if cents is not None}
    return {"plan": names.label[d["plan_id"]], "code": d["code"], "service": d["family"],
            "billed_as": ", ".join(filter(None, (im.PLACES[d["place"]], im.PARTS[d["part"]] if d["part"] else ""))),
            "year_of_service": d["year"]} | _kept(
        other_years_on_file=[y for y in d["years"] if y != d["year"]] or None, the_plans_price=prices or None,
        words=None if d["rows"] else f"No payment at full price is on file for {d['year']}.")


def _who_view(conn, names: _Names, ids: list[str], asked: dict) -> dict:
    one = _one_plan(conn, names, ids, asked)
    if not one:
        return {"who": [], "words": _no_payment(asked["code"])}
    d = read.who_answer(conn, one[0], asked["code"], *one[1:], asked["year"])

    def paid(cell: tuple[dict, str, dict]) -> dict:
        r, office, c = cell
        return _kept(
            clinician=r["name"], type=im.CLINICIANS.get(r["clinician"]), office=office or NO_OFFICE, paid_most_often=_usd(c["per_cents"]),
            on_payments=c["lines"], of_payments=c["all_lines"], under_the_plans_price=_usd(c["under_cents"]), open_item=c["finding_id"])
    cells = [(r, office, c) for r in d["rows"] for office, c in zip(d["offices"], r["cells"]) if c]
    return _of_one_plan(d, names) | _first("who", cells, MOST_ROWS, paid, "rows") | {
        "amounts": [{"dollars": _usd(a["per_cents"]), "payments": a["lines"], "from": a["from"], "to": a["to"]} for a in d["amounts"]]}


def _payments_view(conn, names: _Names, ids: list[str], asked: dict) -> dict:
    one = _one_plan(conn, names, ids, asked)
    if not one:
        return {"payments": [], "words": _no_payment(asked["code"])}
    d = read.lines_answer(conn, one[0], asked["code"], *one[1:], asked["clinician"], asked["year"])
    shown = d["rows"][:MAX_LIST]
    older = d["lines"] - d["archived"] - len(shown)
    return _of_one_plan(read.who_answer(conn, one[0], asked["code"], *one[1:], d["year"]), names) | {
        "payments_in_all": d["lines"], "payments": [_payment(r) for r in shown]} | _kept(
        payments_left_out={"payments": older, "words": "older ones; a document's insurers block writes every one"} if older else None,
        in_the_archive=d["archived"] or None)


def _payment(r: dict) -> dict:
    """One payment, with no id of its claim."""
    return _kept(service_day=r["service_date"], clinician=r["clinician"] or None, office=r["office"] or NO_OFFICE, units=r["units"],
                 charge=_usd(r["charge_cents"]), allowed=_usd(r["allowed_cents"]), paid=_usd(r["paid_cents"]), patients_part=_usd(r["patient_cents"]))


ANSWER = {"list": _list_view, "plan": _plan_view, "code": _code_view, "changes": _changes_view, "who": _who_view, "payments": _payments_view}


@contextmanager
def _map(asked: dict) -> Iterator[tuple]:
    """One map behind a whole answer, as the page's own address reads it: the store, what the map says of itself, its names and the plans
    the name asked for fits (None: no name was given). There are no names where there is no map to read."""
    if runtime.serverless():            # (the map is on the server's store alone: no copy of it is fetched to find that out)
        yield None, read.head(None), None, None
        return
    conn = _api().db()
    try:
        conn.execute("BEGIN")
        head = read.head(conn)
        names = _Names(conn) if head["ready"] else None
        ids = names.matching(asked["insurer"]) if names and asked["insurer"] else None
        if ids == []:
            raise ToolError(names.unknown())
        yield conn, head, names, ids
    finally:
        conn.close()


def tool_insurers(args: dict, ctx: dict) -> dict:
    view, asked = _asked(args)
    with _map(asked) as (conn, head, names, ids):
        if not head["ready"]:
            return _head(view, head)
        body = ANSWER[view](conn, names, ids, asked)
        beside = names.beside(ids) if ids else None
    against = body.pop("against", None)
    return _head(view, head) | _kept(compared_with=_compared_with(against) if against else None) | body | _kept(
        other_plans_of_the_same_insurer=beside, how_to_read=" ".join(HOW[view]))


def _head(view: str, head: dict) -> dict:
    """What every answer starts with: the page's sentence where there is no map to read or it is behind, and the months it is of."""
    out = {"view": view, "page": PAGE, "ready": head["ready"]}
    if not head["ready"]:
        return out | {"message": head["message"]}
    from .ask_status import _ago       # (when called: ask_status imports api_chat, whose registration imports this module)
    months = head["months"]
    return out | _kept(
        behind=head["message"], months_of_payments={"from": months["from"], "to": months["to"], "months": months["n"]} if months else None,
        prices_read_in_year=head["price_year"], made_days_ago=_ago(head["built_at"]))


# -------------------------------------------------------------------------------------------------- a document's insurers block
# Every row of a view, under the page's own column heads. A percent is a number (its head says so) and dollars have their sign, so that a
# workbook can sort and add them up. What the page says under a price stands in a column of its own
RESTS = "What it rests on"
AT_FULL_PRICE = "Each figure is what most of that clinician's lines there were allowed for one unit, with the number of lines."
OWN_USE = "For the practice's own use. The paper to hand to an insurer is the meeting sheet."
# the meeting sheet's sentences, the page's own words (IM_READ and imHand)
READ_SO = (f"How it was read: the usual allowed amount for one unit, first procedure of the day, on at least {im.PRICE_LINES} payments each. "
           "Where plans are paid the same prices, their payments are read together.")
PAID_US, OR_PAID_US = "what Medicare paid us", ", or of what Medicare paid us where a row says so"
NOTHING_TO_PRINT = "No price here rests on enough payments to print."
PAGE_WORDS += (AT_FULL_PRICE, READ_SO, PAID_US, OR_PAID_US, NOTHING_TO_PRINT, "too few payments", "no one price", "from the price list it shares",
               "the price list it shares", "no price of the plan to compare with", "the PA and NP price", "the physician price")
CELL = 480          # characters of a cell: api_chat._cell cuts longer ones, and a list of names may not end in the middle of one


def _money(cents: int | None) -> str | None:
    return None if cents is None else f"{'-' if cents < 0 else ''}${abs(cents) / 100:,.2f}"


def _n(n: int, one: str) -> str:
    return f"{n:,} {one}{'' if n == 1 else 's'}"


def _some(names: list[str]) -> str:
    """Names in one cell: as many as it holds, and how many more there are."""
    held = 0
    while held < len(names) and len("; ".join(names[:held + 1])) <= CELL - 20:
        held += 1
    held = max(1, held)
    return "; ".join(names[:held]) + (f"; and {len(names) - held:,} more" if held < len(names) else "")


def _priced(r: dict, year: str | None, its_list: bool = False) -> tuple[str, str]:
    """A price as the page writes it, and what the page says under it. `its_list`: a row of several plans is their price list itself."""
    a, of = r["amounts"], _n(r["price_lines"], "payment")
    if r["price_from"] == "none":
        return "too few payments", of
    if not read._told(r):
        if not a:
            return "no one price", f"{_money(r['price_cents'])} on {_at_it(r):,} of {of}"
        first = ", ".join(f"{_money(x['per_cents'])} on {x['lines']:,}{' lines' if not n else ''}" for n, x in enumerate(a["rows"][:3]))
        return "no one price", first + (f", and {_n(a['n'] - 3, 'other amount')}. Half of the lines are between {_money(a['middle_from_cents'])} and "
                                        f"{_money(a['middle_to_cents'])}" if a["n"] > 3 else "")
    off = _off_list(r)
    return _money(r["price_cents"]), "; ".join(filter(None, (
        f"{_at_it(r):,} of {of}", "from the price list it shares" if r["price_from"] == "list" and not its_list else None,
        f"{abs(off)}% {'under' if off < 0 else 'over'} the price list it shares" if off else None,
        f"its {r['price_year']} price" if r["price_year"] != year else None, FEW_PATIENTS.split(":")[0] if r["few_patients"] else None,
        f"Medicare: {im.MEDICARE_FROM['paid'].lower()}" if r["medicare_from"] == "paid" else None)))


def _where(r: dict) -> str:
    return im.PLACES[r["place"]] + (f", {im.PARTS[r['part']]}" if r["part"] else "")


class _Heads:
    """The words of the page's column heads that follow the months, the year and the comparison."""

    def __init__(self, head: dict, against: dict | None = None):
        months, self.year = head["months"]["n"] if head["months"] else 12, head["price_year"]
        self.months = _n(months, "month")
        self.term = "A year" if months == 12 else f"In {self.months}"
        self.at = _compared_with(against) if against else ""
        self.of = f"Of {against['words']}, %" if against else ""

    def of_year(self, more: int) -> str:
        return str(int(self.year) + more) if self.year else "last year" if more < 0 else ""


def _write_list(conn, head: dict, names: _Names, ids: list[str] | None, asked: dict) -> list[dict]:
    d, plans, whole, quiet, second = _listed(conn, ids, asked)
    h, others = _Heads(head, d["against"]), asked["base"][0] == "others"

    def row(name: str, r: dict) -> list:
        paid = r["no_allowed_cents"] if not r["year_allowed_cents"] else None         # (an insurer that sends no allowed amounts)
        allowed = f"{_money(paid)} paid" if paid else _money(r["year_allowed_cents"])
        return [name, allowed, _share(r["share"]), _share(r["pct"]), *([] if others else [_share(r["others_pct"])]), _pct(r["change"]),
                _money(r["gain_cents"]), r["open_n"], _money(r["open_cents"]) if r["open_n"] else None, r.get("note")]
    # (the page has the number and the dollars of the short payments in one cell; two can be sorted)
    heads = ["Insurer and plan", f"Allowed, {h.months}", "Of your money, %", h.of, *([] if others else ["Of your other insurers, %"]),
             "Since last year, %", f"{h.term} at {h.at}", "Short payments still open", "Worth", "Note"]
    held = sum(p["at_charge_n"] for p in plans)
    after = list(filter(None, (f"{OWN_CHARGE} That holds {_n(held, 'price')} here." if held else None,
                               " ".join(filter(None, (f"{_n(len(quiet), 'plan')} paid nothing in these months." if quiet else None,
                                                      f"{_n(len(second), 'plan')} paid as a second insurer only." if second else None))))))
    shown = [f"{im.SHOW[d['show']]}."] if ids is None else []
    out = [{"heading": "By plan", "against": h.at, "above": shown, "heads": heads, "rows": [row(names.label[p["plan_id"]], p) for p in plans],
            "words": None if plans else NONE_PAID, "after": after}]
    if any(len(i["plans"]) > 1 for i in whole):         # (else an insurer's row is its only plan's again)
        out.insert(0, {"heading": "By insurer", "against": h.at, "above": shown, "heads": heads, "rows": [row(i["name"], i) for i in whole]})
    return out


def _write_plan(conn, head: dict, names: _Names, ids: list[str], asked: dict) -> list[dict]:
    wanted, what, several = _wanted(asked), _what(asked), len(ids) > 1
    having = _paid_for(conn, names, ids, asked) if several else ids
    answers = [read.plan_answer(conn, plan_id, *asked["base"]) for plan_id in having]
    if not answers:
        return [{"heading": what, "heads": ["Plan", "Code", "Price now"], "rows": [], "words": _no_payment(what)}]
    h = _Heads(head, answers[0]["against"])

    def rows(key: str, cells: Callable[[dict], list]) -> list[list]:
        return [[*([names.label[d["plan"]["plan_id"]]] if several else []), r["code"], r["family"], _where(r), im.CLINICIANS[r["clinician"]],
                 r["units"], *cells(r)] for d in answers for r in d[key] if wanted(r["code"])]

    def compared(r: dict) -> list:
        price, rests = _priced(r, h.year)
        return [price, rests, _money(r["medicare_cents"]), _share(r["pct"]), _money(r["others_cents"]), _pct(r["change"]),
                _money(r["gain_cents"]), r["note"]]

    def apart(r: dict) -> list:
        price, rests = _priced(r, h.year)
        return [_money(r["allowed_cents"]), price, rests, _money(r["medicare_cents"])]
    first = [*(["Plan"] if several else []), "Code", "Service", "Where", "Clinician", "Units"]
    title = what if several else names.label[ids[0]]
    main, kept = rows("rows", compared), rows("apart", apart)
    out = []
    if main or not kept:
        out.append({"heading": title, "against": h.at, "rows": main, "words": None if main else _no_payment(what) if what else _too_few(""),
                    "heads": [*first, "Price now", RESTS, f"Medicare {h.of_year(0)}", h.of, "Other insurers", f"Since {h.of_year(-1)}, %",
                              f"{h.term} at {h.at}", "Note"]})
    if kept:
        out.append({"heading": f"Drugs, skin substitutes and radiation: {title}", "against": h.at, "rows": kept,
                    "heads": [*first, f"Allowed, {h.months}", "Price now", RESTS, f"Medicare {h.of_year(0)}"]})
    return out


def _write_code(conn, head: dict, names: _Names, ids: list[str] | None, asked: dict) -> list[dict]:
    d, rows = _at_code(conn, ids, asked)
    h, fees = _Heads(head, d["against"]), ", ".join(f"{_money(m['cents'])} in {m['state']}" for m in d["medicare"])

    def row(r: dict) -> list:
        price, rests = _priced(r, h.year, its_list=len(r["plans"]) > 1)
        return [_some([names.label[p["plan_id"]] for p in r["plans"]]), price, rests, _share(r["pct"]), r["units"], _money(r["last_cents"])]
    return [{"heading": f"{d['code']} at every insurer" if ids is None else d["code"], "against": h.at, "rows": [row(r) for r in rows],
             "above": [f"{d['family']}. {_way(d)}." + (f" Medicare's published fee in {h.year}: {fees}." if fees else "")],
             "heads": ["Insurer and plan", "Price now", RESTS, "Of Medicare's fee, %", f"Units, {h.months}", "A year ago"],
             "words": None if rows else _no_payment(d["code"] + " billed this way")}]


def _write_changes(conn, head: dict, names: _Names, ids: list[str] | None, asked: dict) -> list[dict]:
    _m, both, moved = _moved(conn, names, ids, asked)
    h = _Heads(head)

    def row(c: dict) -> list:
        return [names.label[c["plan_id"]], c["code"], read._family(c["code"]), _where(c), im.CLINICIANS[c["clinician"]], _money(c["last_cents"]),
                _money(c["price_cents"]), _pct(read._change(c["price_cents"], c["last_cents"])),
                _pct(read._change(c["medicare_cents"], c["medicare_last_cents"])), _money(c["year_allowed_cents"]),
                _priced(c | {"amounts": None}, h.year)[1]]
    return [{"heading": "Prices that changed", "rows": [row(c) for c in moved], "words": None if moved else _none_moved(both),
             "above": [f"{_n(len(both), 'price')} can be compared with last year's. {TWO_YEARS}"] if moved else [],
             "heads": ["Insurer and plan", "Code", "Service", "Where", "Clinician", f"Price {h.of_year(-1)}", "Price now", "Change, %",
                       "Medicare's fee, %", f"Allowed, {h.months}", RESTS]}]


def _of_plan(conn, names: _Names, ids: list[str], asked: dict, what: str) -> tuple[tuple | None, dict, dict | None]:
    """The one plan and code of `who` and `payments`: how it is billed, what its table starts with, and the page's answer."""
    one = _one_plan(conn, names, ids, asked)
    if not one:
        return None, {"heading": asked["code"], "heads": ["Clinician", "Office"], "rows": [], "words": _no_payment(asked["code"])}, None
    d = read.who_answer(conn, one[0], asked["code"], *one[1:], asked["year"])
    prices = ", ".join(f"{im.CLINICIANS[k]} {_money(cents)}" for k, cents in d["prices"].items() if cents is not None)
    return one, {"heading": f"{d['code']} at {names.label[one[0]]}, {d['year']}", "months": False,
                 "above": [f"{d['family']}. {_where(d)}. {what} {d['year']}." + (f" The plan's price that year: {prices}." if prices else "")],
                 "words": None if d["rows"] else f"No payment at full price is on file for {d['year']}."}, d


def _write_who(conn, head: dict, names: _Names, ids: list[str], asked: dict) -> list[dict]:
    one, table, d = _of_plan(conn, names, ids, asked, "Service days of")
    if not one:
        return [table]
    prices = d["prices"]

    def against(clinician: str | None, c: dict) -> str | None:
        """A clinician's figure at one office against the plan's own price, in the page's words."""
        own, per = prices.get(clinician) if clinician and prices.get(clinician) is not None else prices["any"], c["per_cents"]
        if not clinician and prices["any"] is None:         # (nothing tells which of the two prices it is held to)
            return "the physician price" if per == prices["physician"] else "the PA and NP price" if per == prices["pa_np"] else None
        if own is None:
            return "no price of the plan to compare with"
        if per == own:
            return "the PA and NP price" if own == prices["pa_np"] else "the same"
        return f"{_money(abs(own - per))} {'under' if per < own else 'over'}" + (", an item is open" if c["finding_id"] else "")
    amounts = ". ".join(f"{_money(a['per_cents'])} on {_n(a['lines'], 'line')}, {read.span(a)}" for a in d["amounts"])
    return [table | {"heads": ["Clinician", "Type", "Office", "Allowed for one unit", "Lines", "Of lines", "Against the plan's price"],
                     "rows": [[r["name"], im.CLINICIANS.get(r["clinician"]), office or NO_OFFICE, _money(c["per_cents"]), c["lines"], c["all_lines"],
                               against(r["clinician"], c)] for r in d["rows"] for office, c in zip(d["offices"], r["cells"]) if c],
                     "after": [AT_FULL_PRICE] + ([f"Amounts allowed: {amounts}."] if amounts else [])}]


def _write_payments(conn, head: dict, names: _Names, ids: list[str], asked: dict) -> list[dict]:
    one, table, d = _of_plan(conn, names, ids, asked, "The payments its price is read on, service days of")
    if not one:
        return [table]
    rows, page, lines = [], 0, None
    while lines is None or page < lines["pages"] and len(rows) < MAX_ROWS:
        page += 1
        lines = read.lines_answer(conn, one[0], asked["code"], *one[1:], asked["clinician"], d["year"], page=page)
        rows += [[r["service_date"], r["clinician"] or None, r["office"] or NO_OFFICE, r["units"], *map(_money, (
            r["charge_cents"], r["allowed_cents"], r["paid_cents"], r["patient_cents"]))] for r in lines["rows"]]
    n = lines["archived"]
    return [table | {"heads": ["Service day", "Clinician", "Office", "Units", "Charge", "Allowed", "Paid", "Patient"], "rows": rows,
                     "of": lines["lines"] - n,
                     "after": [f"{n:,} of them {'is' if n == 1 else 'are'} in the archive: counted here, not listed."] if n else []}]


def _write_sheet(conn, head: dict, names: _Names, ids: list[str], asked: dict) -> list[dict]:
    """The half of the meeting sheet that is made to be handed over, as the page prints it: `own`, the other half, is not even read."""
    insurers = {p["insurer_id"] for p in names.rows if p["plan_id"] in ids}
    if len(ids) > 1 and (len(insurers) > 1 or len(ids) < sum(p["insurer_id"] in insurers for p in names.rows)):
        raise ToolError(f"That name fits {len(ids):,} plans: {names.named(ids)}. A meeting sheet is of one plan, or of one insurer by its own "
                        "name. Ask again with one of them.")
    d = read.sheet_answer(conn, plan=ids[0]) if len(ids) == 1 else read.sheet_answer(conn, insurer=insurers.pop())
    h, months, parts = _Heads(head), head["months"], d["parts"]

    def plain(name: str) -> str:
        """A name without its number (#...): that can be an employer's group, and a price list's name is the software's own word."""
        return re.sub(r"\s*#\S*", "", name)

    def day(words: str, form: str = "%B %Y") -> str:
        return f"{date.fromisoformat(words):{form}}".replace(" 0", " ")

    def at(r: dict, cents: int | None, more: int = 0) -> str | None:
        """A figure, with its own year where the row's price was last read the year before."""
        return _money(cents) and _money(cents) + (f" in {int(r['price_year']) + more}" if r["price_year"] != h.year else "")

    def row(r: dict) -> list:
        return [r["code"], r["family"] + (f" ({plain(r['plan'])} only)" if r["plan"] else ""), _where(r), im.CLINICIANS[r["clinician"]], r["units"],
                at(r, r["price_cents"]), (at(r, r["medicare_cents"]) or "") + (f", {PAID_US}" if r["medicare_from"] == "paid" else "") or None,
                _share(r["pct"]), at(r, r["medicare_next_cents"], 1), at(r, r["last_cents"], -1), _pct(r["change"])]
    of = f", paid {day(months['from'] + '-01')} to {day(months['to'] + '-01')}" if months else ""
    title, out = f"What {plain(d['title'])} pays us", []
    top = [", ".join(filter(None, (d["practice"], day(d["printed"], "%B %d, %Y")))),
           f"From {d['insurer']}'s own remittances{of}." + (f" Patients seen: {d['patients']:,}." if d["patients"] is not None else "")]
    for n, part in enumerate(parts):
        plans, hand = list(dict.fromkeys(map(plain, part["plans"]))), part["hand"]
        which = [] if len(parts) == 1 and len(plans) == 1 else [
            ("Plans: " if len(parts) == 1 else f"Price list {n + 1} of {len(parts)}: ") + ", ".join(plans) + "."]
        pct = "" if hand["pct"] is None else (f" The prices now are {_share(hand['pct'])}% of Medicare's fee for the same services"
                                              + (OR_PAID_US if any(r["medicare_from"] == "paid" for r in hand["rows"]) else "") + ".")
        out.append({"heading": title if not n else f"Price list {n + 1} of {len(parts)}", "months": False, "above": (top if not n else []) + which,
                    "heads": ["Code", "Service", "Where", "Clinician", f"Units, {h.months}", "Price now", f"Medicare {h.of_year(0)}",
                              "Of Medicare, %", f"Medicare {h.of_year(1)}", f"Price in {h.of_year(-1)}", "Change, %"],
                    "rows": [row(r) for r in hand["rows"]],
                    "after": [f"The services listed: {_money(hand['allowed_cents'])} allowed.{pct}"] + ([READ_SO] if n == len(parts) - 1 else [])})
    return out


WRITE = {"list": _write_list, "plan": _write_plan, "code": _write_code, "changes": _write_changes, "who": _write_who,
         "payments": _write_payments, "sheet": _write_sheet}


def written(args: Any) -> tuple[list[dict], dict]:
    """A document's `insurers` block as the blocks a maker takes (a heading, a line on what it is of, every row as a table), and what the
    model is told of it: the view, the tables by name with how many rows each has, never a row."""
    if not isinstance(args, dict):
        raise ToolError("An insurers block takes the insurers tool's inputs, such as view and insurer.")
    _takes(args, PROPS, "An insurers block")
    view, asked = _asked(args, TAKES | SHEET)
    with _map(asked) as (conn, head, names, ids):
        if not head["ready"]:
            raise ToolError(head["message"])
        tables = WRITE[view](conn, head, names, ids, asked)
    if not tables:
        raise ToolError(NOTHING_TO_PRINT)
    months, blocks, told = head["months"], [], []
    of = f"Payments of {read.span(months)}{'' if months['n'] == 12 else ' (' + _n(months['n'], 'month') + ')'}" if months else ""
    for n, t in enumerate(tables):
        rows, all_rows = t["rows"][:MAX_ROWS], max(t.get("of", 0), len(t["rows"]))
        line = f"{of}{', compared with ' + t['against'] if t.get('against') else ''}." if of and t.get("months", True) else ""
        left = f"The first {len(rows):,} of {all_rows:,} rows." if len(rows) < all_rows else ""
        # the sheet is handed over as it is: a line on our own feeds, or on whose use this is for, has no place on it
        ours = [] if view == "sheet" or n else [OWN_USE, head["message"]]
        blocks += [{"heading": t["heading"]}] + [{"paragraph": p} for p in (line, *t.get("above", ()), t.get("words"), left, *ours) if p]
        blocks += [{"table": {"columns": t["heads"], "rows": rows}}] + [{"paragraph": p} for p in t.get("after", ())]
        told.append({"table": t["heading"], "rows": len(rows)} | _kept(rows_left_out=all_rows - len(rows) or None, words=t.get("words")))
    return blocks, {"view": view, "tables": told} | _kept(behind=head["message"])


RUN = {"insurers": tool_insurers}
