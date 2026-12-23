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
from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import date
from typing import Any, Callable, Iterator

from . import activity, codes, insurer_key, insurer_map as im, insurer_map_read as read, runtime
from .api_chat import DOC_CELLS, MAX_LIST, MAX_ROWS, ToolError, _api, _dollars, _fold, _given, _takes, _text

PAGE = "Insurers"
TAKES = {"list": ("insurer", "show", "order", "against", "percent"), "plan": ("insurer", "code", "service", "against", "percent"),
         "code": ("code", "insurer", "part", "place", "clinician"), "changes": ("insurer", "code", "service"),
         "who": ("insurer", "code", "part", "place", "year"), "payments": ("insurer", "code", "part", "place", "clinician", "year"),
         "prices": ("insurer", "service", "show", "order", "against", "percent")}
# what a document's block takes beside those: the meeting sheet's half for the insurer; and prices there is every one of them as one table, plan by plan
MADE = {"sheet": ("insurer",), "prices": ("insurer", "service", "against", "percent", "show")}
NEEDS = {"plan": ("insurer",), "code": ("code",), "who": ("insurer", "code"), "payments": ("insurer", "code"), "sheet": ("insurer",)}
SUCH_AS = {"insurer": "the name of an insurer or a plan, or part of it", "code": "such as 99213"}
# the list's orders, each the way round the question means it: the field, and 1 for the lowest first
ORDERS = {"money": ("year_allowed_cents", -1), "gain": ("gain_cents", -1), "percent": ("pct", 1), "change": ("change", 1)}
AGAINST = {"medicare": "Medicare's fee", "others": "your other insurers"}
PARTS = {k or "whole": words for k, words in im.PARTS.items()}
# the most rows one answer holds. What is left out is always counted beside them
MOST_PLANS, MOST_INSURERS, MOST_ROWS, MOST_CHANGES, MOST_APART = 40, 25, 40, 25, 10       # (MOST_APART: drugs, and codes with no one price)
MOST_PRICES = 25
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
GAIN = ("gain is what these months' services would allow at what they are compared with, less what they allow at the prices now. Only the insurers you "
        "can negotiate with have one, so a total or a ranking of gains is of those alone: say so, and name a plan under the comparison that it leaves "
        "out. Never give a gain without its two parts where they stand beside it: gain_from_the_insurer and gain_from_patients are split as these "
        "months' payments on those codes were, so say that the split is an estimate.")
FEW_PATIENTS = f"fewer than {im.MIN_PATIENTS} patients: for inside use, the meeting sheet leaves it out"
COMPARED = ("compared_with says what a percent and a gain are against: write those words beside them, your own charge too where they name it. A person "
            "never reads 'comparison' or 'comparison price'.")
THIN = f"pct_rests_on is what a percent is read on: say it where that is one code or fewer than {im.PRICE_LINES} payments."
SHARE_OF = ("of_your_money_pct is of all the money allowed in these months, the government's plans and those too small to name included. What an "
            "insurer paid is another figure (the imap_uses table, by query).")
LIST_PRICE = im.PRICE_FROM["list"]
ALLOWED = "Write that an insurer allows or allowed a price, never that it paid it: its own payment is less by the patient's part."
SAY_ON = (f"Say a price that rests on fewer than {im.PRICE_LINES} payments with its count. allowed_exactly_this_on counts the payments of the price's "
          f"whole year of services, and for a price read '{LIST_PRICE}' those of every plan on the list: never give them as the plan's payments in "
          "these months (units_in_these_months are).")
NO_ONE_PRICE = "no_one_price: the payments do not agree on an amount, so give what was allowed and on how many payments, never one price."
ONE_WAY = "prices are of the way named in billed_as alone: other_ways_billed has the lowest and the highest of each other way, so say which way a price is of."
FLAT = ("one_flat_pct_of_medicares_fee: most of the plan's codes are paid at about that share of Medicare's fee, as a contract at a percent of "
        "Medicare would pay them. It is read from payments and proves no contract.")
OTHER_PAYMENTS = "The code's other payments are in the lines table (query)."
HOW = {"list": (GAIN, OWN_CHARGE, COMPARED, THIN, SHARE_OF, NO_PROMISE, NOT_ALL, CONTRACT, NO_FEES, ENOUGH),
       "plan": (PRICE, ALLOWED, SAY_ON, NO_ONE_PRICE, FLAT, ENOUGH, GAIN, OWN_CHARGE, COMPARED, THIN, NO_PROMISE, CONTRACT, NO_FEES,
                "Short payments can be appealed, and they are not part of the gain."),
       "code": (PRICE, ALLOWED, SAY_ON, NO_ONE_PRICE, FLAT, ONE_LIST, ONE_WAY),
       "changes": (PRICE, ALLOWED, f"A price is listed when it moved by {im.CHANGE_MIN:.0%} or more since the year before.", TWO_YEARS,
                   "compares has the two years of service: give those as the period. months_of_payments is only what allowed_in_these_months covers.",
                   f"One read '{LIST_PRICE}' moved on the payments of every plan on that list: its_own_payments has the plan's own in each year, "
                   "so say where it had none.",
                   "Say which insurers were compared, and how many of their own prices had no year before (no_year_before): nothing is known of those "
                   "either. nothing_known_of are the insurers with too few payments in one of the two years: write that the two years cannot be "
                   "compared, never that there was no change or that last year has nothing. Say of them one_amount_all_year: how many of their prices "
                   "were the same on every payment of this year, so that a cut inside it would show."),
       "who": (PRICE, ALLOWED, FULL_PRICE, "allowed_most_often is on on_payments of the of_payments of that clinician there.", OTHER_PAYMENTS),
       "payments": (PRICE, FULL_PRICE, "These are the payments it is read on.", OTHER_PAYMENTS),
       "prices": (PRICE, ALLOWED, SAY_ON, NO_ONE_PRICE, GAIN, OWN_CHARGE, COMPARED, NO_PROMISE, CONTRACT, NO_FEES)}

PROPS: dict[str, dict] = {
    "view": {"type": "string", "enum": list(TAKES),
             "description": "list (the default): every plan, and the insurer to start with. plan: one plan's prices, code by code. code: one "
                            "code at every insurer, the lowest price first. changes: the prices cut or raised since the year before. who: "
                            "one code at one plan, by clinician and office. payments: the payments behind that price, the newest first. "
                            "prices: the prices of every plan together, the lowest percent of Medicare's fee first."},
    "insurer": {"type": "string", "description": "An insurer's or a plan's name, or part of it: Humana, Aetna Medicare Advantage, BCBS PPO. "
                                                 "plan, who and payments need it; without it the other views answer for every insurer. "
                                                 "Where it fits several plans, view=plan gives each one's figures."},
    "code": {"type": "string", "description": "A billing code, five characters with no modifier: 17311, J3301. code, who and payments need "
                                              "it; in plan and changes it narrows the answer to that code."},
    "service": {"type": "string", "enum": list(activity.FAMILY_LABEL.values()),
                "description": "plan, changes and prices: one kind of service, where a question names no code (a biopsy, a visit)."},
    "against": {"type": "string", "enum": list(AGAINST),
                "description": "list, plan and prices: what the prices are compared with. medicare (the default): Medicare's fee; others: the "
                               "middle price of the practice's other insurers of the same kind."},
    "percent": {"type": "integer", "description": f"With against=medicare: the percent of Medicare's fee to compare with, {im.PCT_RANGE[0]} "
                                                  f"to {im.PCT_RANGE[1]} (100 is the default)."},
    "show": {"type": "string", "enum": list(im.SHOW),
             "description": "list and prices: the insurers the practice can negotiate with (negotiable, the list's default), those whose "
                            "prices the government sets (government), or all (the default of prices, and where an insurer is named)."},
    "order": {"type": "string", "enum": list(ORDERS),
              "description": "list and prices: money (the most allowed first, the list's default), gain (the most to gain first), percent (the "
                             "lowest percent of the comparison first, the default of prices) or change (the deepest cut first)."},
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
                    "clinician is paid for a code at each office by one plan. view='payments': the payments behind that price: day of "
                    "service, day paid, clinician, office, units, charge, allowed, paid, the patient's part. view='prices': the prices of every "
                    "plan together, for which codes are paid worst and by whom. What a contract says is not "
                    "on file. For rates by payer group as the Rates tab shows them, use rates.",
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
    if "show" not in takes[view] and _choice(args, "show", im.SHOW) == "all":        # (every other view is of all insurers: that is what it asks for)
        args = {k: v for k, v in args.items() if k != "show"}
    _given(args, view, takes)
    code = _text(args.get("code"), 12, "A code").upper()
    if code and not re.fullmatch(r"[A-Z0-9][0-9]{3}[A-Z0-9]", code):        # (the page's own rule: IM_CODE)
        raise ToolError("A code is five characters with no modifier, such as 99213, J3301 or 0054T. part asks for a modifier 26 or TC.")
    against, percent, part = _choice(args, "against", AGAINST) or "medicare", args.get("percent"), _choice(args, "part", PARTS)
    if against == "others" and percent not in (None, ""):
        raise ToolError("percent is of Medicare's fee: leave it out with against=others.")
    asked = {"insurer": _text(args.get("insurer"), 200, "An insurer's name"), "code": code,
             "service": _choice(args, "service", activity.FAMILY_LABEL), "base": (against, 100 if percent in (None, "") else _percent(percent)),
             "show": _choice(args, "show", im.SHOW),
             "order": _choice(args, "order", dict.fromkeys(ORDERS, "")) or ("percent" if view == "prices" else "money"),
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
# how an insurer's own name is written, beside its plans': Anthem Blue Cross is no question about Blue Access
ITS_NAME = re.compile(r"\b(?:blue\s*cross|blue\s*shield|health\s*care|health|group|company|co|inc|llc|corp(?:oration)?|benefits?|services?)\b", re.I)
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
        """The plans a name fits: those called exactly that, else an insurer's, else the insurer's by the plan's own words (Aetna Maple), else
        those that hold every word of it. A word counts by its start (two letters are a whole word: MA is no MAPLE), and a payer's other names
        stand for its insurer (UHC, BCBS)."""
        want, words = _fold(typed), [w for w in _split(typed) if w not in NO_NAME]
        for field in ("label", "name", "short_name", "insurer"):
            exact = [p["plan_id"] for p in self.rows if want and _fold(p[field]) == want]
            if exact:
                return exact

        def insurer(text: str) -> str:
            return insurer_key.family_of(codes.payer_group_kind(text, None)[0], text)

        def holds(p: dict, w: str) -> bool:
            return w in p["words"] or len(w) > 2 and any(x.startswith(w) for x in p["words"])
        # the insurer the name says, whole or in some words of it (UHC Choice Plus: the payer names' own rules know UHC alone)
        parts, on_file = _split(typed)[:12], {p["insurer"] for p in self.rows}
        runs = (" ".join(parts[i:i + n]) for n in range(len(parts) - 1, 0, -1) for i in range(len(parts) - n + 1))
        family = next((f for text in (typed, *runs) if (f := insurer(text)) in on_file), None)
        # what the name says beside the insurer's own: the plan's words, which the plan has to hold. Where none of the insurer's plans holds
        # them they are passed over, as they were for every one of its plans before ("Aetna Maple" fitted all of Aetna's)
        said = [w for w in _split(ITS_NAME.sub(" ", typed)) if w not in NO_NAME]
        kinds, own = [w for w in said if w in KINDS], [w for w in said if w not in KINDS and insurer(w) != family]
        near = [p["plan_id"] for p in self.rows if own and p["insurer"] == family and all(holds(p, w) for w in kinds + own)]
        return near or [p["plan_id"] for p in self.rows if words and all(holds(p, w) for w in (kinds if p["insurer"] == family else words))]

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


def _or_charge(against: dict, n: int | None) -> str | None:
    """The words for what a percent and a gain are against, where some of the prices are held to the practice's own charge."""
    return f"{_compared_with(against)}, or your own charge where that is lower ({_n(n, 'price')})" if n else None


def _gain(r: dict) -> dict:
    """A gain, and whose money it would be: "$4,212 to gain from Aetna" was written of a sum the patients would pay a fifth of."""
    if r["gain_cents"] is None:
        return {}
    return {"gain": _usd(r["gain_cents"]), "gain_from_the_insurer": _usd(r["insurer_part_cents"]),
            "gain_from_patients": _usd(r["gain_cents"] - r["insurer_part_cents"])}


def _figures(r: dict, against: dict) -> dict:
    """The money of a plan, of an insurer or of all of them together, as its row on the page has it."""
    return _kept(
        allowed=_usd(r["year_allowed_cents"]), of_your_money_pct=_share(r["share"]),
        paid_with_no_allowed_amount=_usd(r.get("no_allowed_cents")) or None, pct_of_comparison=_share(r.get("pct")),
        pct_rests_on=_rests_on(r),
        pct_of_your_other_insurers=None if against["kind"] == "others" else _share(r.get("others_pct")),        # (else it is the one before)
        change_since_last_year_pct=_pct(r.get("change")), **_gain(r),
        compared_with=_or_charge(against, r["at_charge_n"]), short_payments=r["open_n"] or None,
        short_dollars=_usd(r["open_cents"]) if r["open_n"] else None, short_payments_waiting=r["waiting_n"] or None, note=r.get("note"))


def _rests_on(r: dict) -> str | None:
    """What a plan's or an insurer's percent is read on: '1 code (99213), 12 payments'. None where there is no percent."""
    if r.get("pct") is None:
        return None
    one = f" ({r['compared_code']})" if r["compared_code"] else ""
    return f"{_n(r['compared_codes'], 'code')}{one}, {_n(r['compared_lines'], 'payment')}"


def _thin(r: dict) -> str | None:
    """The same in a report, where it is one code's or a few payments' alone: a percent of a hundred codes looks no different."""
    little = r["pct"] is not None and (r["compared_codes"] == 1 or r["compared_lines"] < im.PRICE_LINES)
    return f"Its percent rests on {_rests_on(r)}" if little else None


def _at_it(r: dict) -> int | None:
    """How many of the payments behind a price were that amount. Those of a price list are of every plan on it."""
    return None if r["price_share"] is None else math.floor(r["price_share"] * r["price_lines"] + 0.5)


def _seen_on(r: dict) -> str:
    """The payments a price is read on and what they are of: a whole year's services, and for a list's price every plan on it. In one value, since
    a bare count was read as the plan's own payments in these months."""
    return (_n(r["price_lines"], "payment") + (f" for services of {r['price_year']}" if r["price_year"] else "")
            + (", of every plan on the price list it shares" if r["price_from"] == "list" else ""))


def _older(r: dict, year: str | None) -> str | None:
    """Of a price of the year before: that it is, and that Medicare's fee beside it is of that year too."""
    last = r["price_year"]
    return None if last in (year, None) else f"{last}, with Medicare's fee of {last} beside it: too few payments for services of {year} tell a price"


def _of_medicares(r: dict, cents: int) -> float | None:
    """An amount of a row with no one price as a share of Medicare's fee, so that it can be told from the prices that have one. None where the page
    would not compare it: no fee, or so far from it that the amount is of another thing (MEDICARE_BAND)."""
    of, (low, high) = read._share(cents, r["medicare_cents"]) if r["medicare_cents"] else None, im.MEDICARE_BAND
    return of if of is not None and low <= of <= high else None


def _price(r: dict, year: str | None) -> dict:
    """What every row says of its price, as the page has it: the amount, or what was allowed where there is no one price; what that rests on;
    Medicare's fee and the year before."""
    amounts, same = r["amounts"], _at_it(r)

    def of_fee(cents: int) -> dict:
        return _kept(pct_of_medicares_fee=_share(_of_medicares(r, cents)))
    if read._told(r):
        allowed = {"price": _usd(r["price_cents"]), "allowed_exactly_this_on": f"{same:,} of {_seen_on(r)}"}
    elif amounts:
        allowed = {"no_one_price": {"amounts": [{"dollars": _usd(a["per_cents"]), "payments": a["lines"]} | of_fee(a["per_cents"])
                                                for a in amounts["rows"]]} | _kept(
            other_amounts=amounts["n"] - len(amounts["rows"]) or None,
            half_of_the_payments_between=[_usd(amounts["middle_from_cents"]), _usd(amounts["middle_to_cents"])]), "read_on": _seen_on(r)}
    else:
        allowed = {"no_one_price": {"allowed_most_often": _usd(r["price_cents"]), "on_payments": same} | of_fee(r["price_cents"]),
                   "read_on": _seen_on(r)}
    return allowed | _kept(
        price_read_in=_older(r, year), read_from=im.PRICE_FROM[r["price_from"]] if read._told(r) else None,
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
    against, listed = d["against"], _lists_change(conn, im.info(conn)["price_year"])

    def plan(p: dict) -> dict:
        return {"plan": names.label[p["plan_id"]], "insurer": p["insurer"], **_figures(p, against), **_kept(
            change_since_last_year_is=listed(p["plan_id"], p), holds_small_plans=p["folded"] or None)}
    out = {"against": against}
    if ids is None:
        out |= {"start_with": _start_with(d, names), "shown": im.SHOW[d["show"]]}
    out |= _first("plans", plans, MOST_PLANS, plan, "plans", "year_allowed_cents")
    if whole:
        out |= _first("insurers", whole, MOST_INSURERS, lambda i: {"insurer": i["name"], "plans": len(i["plans"]), **_figures(i, against)},
                      "insurers", "year_allowed_cents")
    if ids is None:
        out |= {"together": _figures(d["together"], against) | _kept(by_kind=_by_kind(plans)),
                "paid_nothing_in_these_months": {"plans": len(quiet)} | _kept(
                    names=[names.label[p["plan_id"]] for p in quiet[:NAMED]] or None),
                "pay_second": {"plans": len(second), "paid": _usd(sum(p["year_paid_cents"] for p in second))}}
        return out | _kept(words=None if plans else NONE_PAID)
    out |= _kept(by_kind=_by_kind(plans))
    if quiet:
        out |= _first("paid_nothing_in_these_months", quiet, NAMED,
                      lambda p: {"plan": names.label[p["plan_id"]], "last_payment": p["last_month"]}, "plans")
    if second:
        out |= _first("pay_second", second, NAMED,
                      lambda p: {"plan": names.label[p["plan_id"]], "lines": p["year_lines"], "paid": _usd(p["year_paid_cents"])}, "plans")
    return out | _kept(words=None if plans or quiet or second else "None of the plans that name fits is of the kind shown. show=all has all.")


KIND_WORDS = {"commercial": "Commercial", "medicare_advantage": "Medicare Advantage", "medicaid": "Medicaid", "medicare": "Medicare",
              "supplement": "Medicare supplement", "tricare": "TRICARE", "va": "VA", "other": "Another kind", None: "Small plans of several kinds"}


def _by_kind(plans: list[dict]) -> list[dict] | None:
    """What the plans shown come to by kind of plan, since an insurer's commercial contract and its Medicare Advantage one are two talks;
    None where they are all of one kind."""
    of: dict[str | None, list[dict]] = defaultdict(list)
    for p in plans:
        of[p["kind"] or None].append(p)
    sums = {kind: read._total(rows, "year_allowed_cents", "gain_cents", "insurer_part_cents") for kind, rows in of.items()}
    return [{"kind": KIND_WORDS[kind], "plans": len(of[kind]), "allowed": _usd(t["year_allowed_cents"])}
            | _gain(t) for kind, t in sorted(sums.items(), key=lambda k: -k[1]["year_allowed_cents"])] if len(of) > 1 else None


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
                compared_with=_or_charge(d["against"], lead["at_charge_n"])) | (
        {} if who == plan else {"plans_added_up": lead["plans_n"], "largest_part": {"plan": plan, "gain": _usd(lead["plan_gain_cents"])}}
    ) | {"words": CONTRACT}


def _compared_with(against: dict) -> str:
    return ("the middle of " if against["kind"] == "others" else "") + against["words"]


def _plan_view(conn, names: _Names, ids: list[str], asked: dict) -> dict:
    """One plan's page, whole or for one code or service; or that code or service at each plan a name fits."""
    wanted, what, own = _wanted(asked), _what(asked), _own_payments(conn)

    def page(plan_id: str, most: int) -> tuple[dict, dict]:
        d = read.plan_answer(conn, plan_id, *asked["base"])
        return d, {"plan": names.label[plan_id], "insurer": d["plan"]["insurer"], "patients": d["plan"]["patients"],
                   **_prices(d, wanted, what, most, own)}
    if len(ids) == 1:
        d, prices = page(ids[0], MOST_ROWS)
        if not any(prices.get(k) for k in ("prices", *APART, "too_few_payments_for_a_price")):
            prices["words"] = _nothing(conn, names, ids, what)
        return {"against": d["against"], **_about(conn, d, names), **prices}
    having = _paid_for(conn, ids, asked)
    if not having:
        return {"plans": [], "words": _nothing(conn, names, ids, what)}
    got, more = [page(i, MOST_ROWS // min(len(having), SEVERAL)) for i in having[:SEVERAL]], having[SEVERAL:]
    return {"against": got[0][0]["against"], "plans": [prices for _d, prices in got], "together": _together(conn, having, asked)} | _kept(
        plans_left_out={"plans": len(more), "names": [names.label[i] for i in more[:NAMED]]} if more else None,
        plans_not_paid_for_it=len(ids) - len(having) or None)


def _paid_for(conn, ids: list[str], asked: dict) -> list[str]:
    """Of the plans a name fits, those that paid for the code or service asked for."""
    wanted = _wanted(asked)
    paid = {plan for plan, code in conn.execute("SELECT DISTINCT plan_id, code FROM imap_cells") if wanted(code)}
    return [i for i in ids if i in paid]


def _together(conn, plans: list[str], asked: dict) -> dict:
    """What the code or the service asked for comes to at all of these plans, those left out of the answer included: nobody adds up rows then."""
    m, wanted, base = read._Map(conn), _wanted(asked), (*asked["base"], None)
    cells, gain, part = {i: [c for c in m.cells[i] if wanted(c["code"])] for i in plans}, None, 0
    for i in (i for i in plans if m.plans[i]["negotiable"] == "yes"):
        allowed, paid, _pct_of, gains, _on = m._measured(cells[i], base)
        if gains:           # (split as the plan's own page splits its gain: as its payments on those codes were)
            gain, part = (gain or 0) + sum(gains), part + (im.rounded(sum(gains) * paid, allowed) if allowed else 0)
    every = [c for of in cells.values() for c in of]
    return {"plans": len(plans), "units_in_these_months": sum(c["year_units"] for c in every),
            "allowed_in_these_months": _usd(sum(c["year_allowed_cents"] for c in every)), **_gain({"gain_cents": gain, "insurer_part_cents": part})}


def _several(ids: list[str] | None, view: str, asked: dict) -> bool:
    """An insurer's name, or another that fits several plans, where one plan's prices were asked for with no code: no plan's page is meant."""
    return view == "plan" and not _what(asked) and bool(ids) and len(ids) > 1


def _of_years(conn, questions: list[dict]) -> str:
    """The years of service a price list's contract questions are of. The page's sentence is of all of them together: beside one question of this
    year alone, "every year on file" was read as that question's."""
    years = {y for (y,) in conn.execute(f"SELECT year FROM findings WHERE finding_id IN ({', '.join('?' * len(questions))})",
                                        [f["finding_id"] for f in questions])}
    return f"Of services of {years.pop()} alone." if len(years) == 1 and None not in years else EVERY_YEAR


def _lists_change(conn, year: str | None) -> Callable[[str, dict], str | None]:
    """The words beside a plan's change since last year where the plan has no payment of its own for services of last year: its prices of both years
    are then its price list's, seen on the payments of other plans, and nobody can say that this plan raised or cut them."""
    if not year:
        return lambda plan_id, r: None
    last = str(int(year) - 1)
    had = {plan for plan, in conn.execute("""SELECT DISTINCT c.plan_id FROM imap_lines i JOIN imap_cells c ON c.cell_id = i.cell_id
                                             WHERE i.priced = 1 AND i.year = ?""", (last,))}
    return lambda plan_id, r: (f"Its price list's: this plan has no payment of its own for services of {last}."
                               if r["change"] is not None and plan_id not in had else None)


def _about(conn, d: dict, names: _Names) -> dict:
    """What a plan's page says above its codes. Its figures are of all its services, whatever code or service was asked for."""
    p, shared, questions = d["plan"], d["shares_with"], d["questions"]
    return _kept(
        paid_under_the_names=d["payer_names"] or None, holds_small_plans=p["folded"] or None,
        price_list_shared_with={"plans": len(shared), "names": [names.label[x["plan_id"]] for x in shared[:NAMED]]} if shared else None,
        the_whole_plan=_figures(p, d["against"]) | _kept(
            pct_read_on_pct_of_its_services=None if p["pct"] is None else _share(p["compared_share"]), other_insurers_compared=p["others_n"],
            medicares_change_pct=_pct(p["medicare_change"]), one_flat_pct_of_medicares_fee=_share((d["spread"] or {}).get("flat")),
            gain_where_it_pays_less=_usd(p["below_cents"]), gain_where_it_pays_more=_usd(p["above_cents"]),
            contract_questions={"questions": len(questions), "dollars": _usd(sum(f["cents"] for f in questions)),
                                "words": _of_years(conn, questions)} if questions else None,
            change_since_last_year_is=_lists_change(conn, d["price_year"])(p["plan_id"], p), rate_cut_alert_open=True if d["cut"] else None))


def _off_list(r: dict) -> int | None:
    """How far a plan's own price is from that of the price list it shares, in whole percents. (A code's rows are not held to their list.)"""
    listed = r.get("list_cents") if r["price_from"] == "plan" else None
    return _pct((r["price_cents"] - listed) / listed) or None if listed else None


APART = ("no_one_price", "drugs_skin_substitutes_and_radiation")          # the lists beside a plan's prices


def _price_row(r: dict, year: str | None, own: dict[str, int] | None) -> dict:
    """A plan's price for one code, billed one way, against what it is compared with. `own`: the plan's own payments, beside its price list's price."""
    fee = r["medicare_cents"] if r["against_cents"] not in (None, r["medicare_cents"]) else None        # (else pct_of_comparison is of it)
    return _kept(
        code=r["code"], service=r["family"], billed_as=_way(r), units_in_these_months=r["units"], allowed_in_these_months=_usd(r["allowed_cents"]),
        **_price(r, year), its_own_payments=own, against_its_price_list_pct=_off_list(r), compared_with_dollars=_usd(r["against_cents"]),
        pct_of_comparison=_share(r["pct"]), pct_of_medicares_fee=_share(read._share(r["price_cents"], fee)) if fee else None,
        middle_of_your_other_insurers=_usd(r["others_cents"]),
        other_insurers_with_a_price=r["others_n"] or None, gain=_usd(r["gain_cents"]), note=r["note"])


def _prices(d: dict, wanted: Callable[[str], bool], what: str, most: int, own: Callable[[str, dict], dict | None]) -> dict:
    """A plan's prices, the largest gain first; its codes with no one price, by what was allowed; and how many have too few payments."""
    def price(r: dict) -> dict:
        return _price_row(r, d["price_year"], own(d["plan"]["plan_id"], r))
    rows, apart = ([r for r in d[k] if wanted(r["code"])] for k in ("rows", "apart"))
    told, several, none = _apart(rows)
    kept_apart = [r for r in apart if r["price_from"] != "none"]
    few = none + [r for r in apart if r["price_from"] == "none"]
    out = _first("prices", told, most, price, "prices", "allowed_cents")
    for name, of in zip(APART, (several, kept_apart)):
        if of:
            out |= _first(name, of, min(most, MOST_APART), price, "codes", "allowed_cents")
    words = None if told or several or kept_apart else _too_few(what, few) if few else _no_payment(what)
    return out | _kept(too_few_payments_for_a_price=_few(few, codes=len(few)), words=words)


def _no_payment(what: str) -> str:
    return (f"No payment for {what} by the plan you asked for is in these figures." if what
            else "No payment that a price can be read on, by the plan you asked for, is in these figures.")


def _unread(conn, ids: list[str] | None) -> dict[str, int]:
    """{plan: what it paid in these months}, of the plans asked about whose remittances give no allowed amount (the page's note no_allowed):
    no price of theirs is known, which is not the same as nothing paid."""
    got = conn.execute(f"""SELECT plan_id, SUM(CASE WHEN use = 'no_allowed' THEN year_paid_cents ELSE 0 END) AS paid,
                                  SUM(CASE WHEN use IN ({", ".join("?" * len(im.YEAR_USES))}) THEN year_allowed_cents ELSE 0 END)
                           FROM imap_uses WHERE plan_id <> ? GROUP BY plan_id ORDER BY paid DESC, plan_id""", (*im.YEAR_USES, im.NO_PLAN))
    return {plan: paid for plan, paid, allowed in got if paid and not allowed and (ids is None or plan in ids)}


def _nothing(conn, names: _Names, ids: list[str], what: str) -> str:
    """Why the plans asked about have no row: none was paid for it, or what was paid tells no price."""
    unread = list(_unread(conn, ids))
    if not unread:
        return _no_payment(what)
    why = (f"The remittances of {names.named(unread)} give no allowed amount, so no price there can be read. What was paid"
           f"{f' for {what}' if what else ''} is in the lines table (query).")
    return why if len(unread) == len(ids) else f"{_no_payment(what)} {why}"


NOT_ONE_UNIT = "as several units at once, at a reduced share or wholly to the patient"


def _too_few(what: str, rows: list[dict]) -> str:
    """Why these rows tell no price: how many payments could tell one, and where to find those and the others."""
    at, units, allowed = (sum(r[k] for r in rows) for k in ("price_lines", "units", "allowed_cents"))
    said = f"Too few payments at full price for one unit{f' of {what}' if what else ''} to tell a price"
    if at:
        return f"{said}: {at:,} on file. The payments view lists them, one plan and one code at a time. {OTHER_PAYMENTS}"
    return (f"{said}: none on file. The {_n(units, 'unit')} paid ({_money(allowed)} allowed) went {NOT_ONE_UNIT}: they are in the lines table (query).")


def _few(rows: list[dict], **count) -> dict | None:
    """The rows with too few payments for a price: how many, and what is on file of them all the same."""
    if not rows:
        return None
    at = sum(r["price_lines"] for r in rows)
    return count | {"units": sum(r["units"] for r in rows), "allowed": _usd(sum(r["allowed_cents"] for r in rows)),
                    "payments_a_price_is_read_on": at} | ({} if at else {"words": f"Paid for all the same: {NOT_ONE_UNIT}."})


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
            pct_of_medicares_fee=_share(r["pct"]), units_in_these_months=r["units"], allowed_in_these_months=_usd(r["allowed_cents"]))
    # (the lowest and the highest are both asked for, so what does not fit is left out between them)
    shown = told if len(told) <= MOST_ROWS else told[:MOST_ROWS - HIGHEST] + told[-HIGHEST:]
    unread = _unread(conn, ids)
    if told or several or ids and len(unread) == len(ids):          # (of those that give no allowed amount, what is said beside them)
        words = None
    elif none:
        words = _too_few(d["code"], none)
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
        too_few_payments_for_a_price=_few(none, plans=sum(len(r["plans"]) for r in none)),
        one_flat_pct_of_medicares_fee=_flat(conn, names, ids, rows) if ids else None,
        no_price_known_of=_no_price_known(names, unread) if unread else None, too_small_to_name=_too_small(conn) if ids is None else None,
        other_ways_billed=_other_ways(conn, d, ids, asked) or None, words=words)


def _other_ways(conn, d: dict, ids: list[str] | None, asked: dict) -> list[dict]:
    """The code as it is billed otherwise, to the plans asked about: what was allowed, and the lowest and the highest price there. "The lowest price"
    of one way alone was given as the code's."""
    out = []
    for way in (w for w in d["choices"] if _way(w) != _way(d)):
        rows = _at_code(conn, ids, asked | {k: way[k] for k in ("part", "place", "clinician")})[1]
        prices = [r["price_cents"] for r in rows if read._told(r)]
        if rows:
            out.append({"billed_as": _way(way), "allowed_in_these_months": _usd(sum(r["allowed_cents"] for r in rows))} | _kept(
                lowest_price=_usd(min(prices)) if prices else None, highest_price=_usd(max(prices)) if prices else None))
    return out


def _too_small(conn) -> dict | None:
    """What stands behind every code beside the plans that are named: the map keeps no code of a plan with fewer patients than MIN_PATIENTS."""
    lines, allowed = conn.execute(f"""SELECT SUM(year_lines), SUM(year_allowed_cents) FROM imap_uses
                                      WHERE plan_id = ? AND use IN ({", ".join("?" * len(im.YEAR_USES))})""", (im.NO_PLAN, *im.YEAR_USES)).fetchone()
    return {"payments_for_every_code_together": lines, "allowed": _usd(allowed),
            "words": f"Plans with fewer than {im.MIN_PATIENTS} patients are not named or ranked here. Whether they paid for this code is in the lines "
                     "table (query)."} if lines else None


def _no_price_known(names: _Names, unread: dict[str, int]) -> dict:
    """The plans that can be nobody's lowest or highest price, since theirs is not known."""
    return {"plans": len(unread), "names": [names.label[i] for i in list(unread)[:NAMED]], "paid_in_all": _usd(sum(unread.values())),
            "words": "Their remittances give no allowed amount, so no price of theirs can be read. Whether they paid for this code is in the "
                     "lines table (query)."}


def _flat(conn, names: _Names, ids: list[str], rows: list[dict]) -> list[dict] | None:
    """The one share of Medicare's fee that a plan's codes are paid at, where there is one, as the plan's own page gives it: what one code
    is paid can then be told from what the plan pays them all."""
    here, m = {p["plan_id"] for r in rows for p in r["plans"]}, read._Map(conn)
    spreads = {i: read._spread(m, m.services(i)) for i in ids if i in here}
    return [{"plan": names.label[i], "pct": _share(s["flat"])} for i, s in spreads.items() if s and s["flat"]][:NAMED] or None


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


def _own_payments(conn) -> Callable[[str, dict], dict[str, int] | None]:
    """For a plan's code row whose price is its price list's: the plan's own payments at full price in the price's year and the year before. The
    list's price is seen on the payments of every plan on it, so a plan can show a change with none of its own last year. The physicians'
    hold those that name no clinician of a known type, as their price does (read._Map.amounts)."""
    held: Counter = Counter()
    for *paid, n in conn.execute("""SELECT c.plan_id, c.code, c.part, c.place, c.clinician, i.year, COUNT(*)
                                    FROM imap_lines i JOIN imap_cells c ON c.cell_id = i.cell_id WHERE i.priced = 1 GROUP BY 1, 2, 3, 4, 5, 6"""):
        held[tuple(paid)] = n

    def of(plan_id: str, r: dict) -> dict[str, int] | None:
        if r["price_from"] != "list":
            return None
        types = ("physician", "unnamed") if r["clinician"] == "physician" else (r["clinician"],)
        return {year: sum(held[plan_id, *read._way(r)[:3], who, year] for who in types) for year in (str(int(r["price_year"]) - 1), r["price_year"])}
    return of


def _known_of(m: read._Map, names: _Names, ids: list[str] | None, asked: dict, both: list[dict]) -> tuple[dict, dict | None]:
    """Whose prices could be compared with last year's, and whose nobody can: every insurer that paid in these months, or each plan a
    name fits. "Nothing moved" is said of the first alone."""
    key = "insurer" if ids is None else "plan"

    def who(plan_id: str) -> str:
        return m.plans[plan_id]["insurer"] if ids is None else names.label[plan_id]
    wanted, unread = _wanted(asked), _unread(m.conn, ids)
    rows = [c for i in (names.label if ids is None else ids) for c in m.services(i) if wanted(c["code"]) and c["year_lines"] > 0]
    told, paid = {c["plan_id"] for c in both}, {c["plan_id"] for c in rows} | set(unread)
    compared = list(dict.fromkeys(who(i) for i in names.label if i in told))
    # (Medicare's own fees are published for both years: they are never "not known")
    unknown = [w for w in dict.fromkeys(who(i) for i in names.label if i in paid and m.plans[i]["kind"] != "medicare") if w not in compared]
    # (of the insurers that were compared, the prices nobody could compare: read as "all of Aetna was checked" without them)
    held = {c["cell_id"] for c in both}
    alone = [c for c in rows if c["cell_id"] not in held and who(c["plan_id"]) in compared]
    return ({"plans": len(told), "prices": len(both), "of_prices": len({c["cell_id"] for c in (*rows, *both)})}
            | ({"insurers" if ids is None else "names": compared[:3 * NAMED]} if compared else {})
            | ({"no_year_before": {"prices": len(alone), "codes": sorted({c["code"] for c in alone})[:3 * NAMED]}} if alone else {}),
            {f"{key}s": len(unknown), "names": unknown[:3 * NAMED]} | _kept(one_amount_all_year=_one_amount(m, [
                c for c in rows if c["plan_id"] not in told and who(c["plan_id"]) in unknown])) if unknown else None)


def _one_amount(m: read._Map, cells: list[dict]) -> dict | None:
    """Of prices with no year before to be held to: how many were one amount on every payment of this year, and between which months of service. A
    cut inside the year would have made two amounts of one."""
    year = im.info(m.conn)["price_year"]
    same = {c["cell_id"] for c in cells if c["price_year"] == year and read._told(c) and c["price_share"] == 1 and c["price_lines"] > 1}
    months = [(first, last) for cell, first, last in m.conn.execute(
        """SELECT i.cell_id, MIN(substr(l.service_date, 1, 7)), MAX(substr(l.service_date, 1, 7)) FROM imap_lines i JOIN lines l ON l.line_key = i.line_key
           WHERE i.priced = 1 AND i.year = ? GROUP BY i.cell_id""", (year,)) if cell in same] if same else []
    return {"prices": len(same), "of_prices": len(cells)} | ({"services_from": min(a for a, _b in months), "services_to": max(b for _a, b in months)}
                                                             if months else {}) if same else None


def _two_years(year: str | None) -> str | None:
    """What a price of the changes is held to: whole years of service, never the months of payments the money beside it is of."""
    return f"services of {int(year) - 1} with services of {year}" if year else None


def _changes_view(conn, names: _Names, ids: list[str] | None, asked: dict) -> dict:
    m, both, moved = _moved(conn, names, ids, asked)
    year, own = im.info(conn)["price_year"], _own_payments(conn)
    compared, unknown = _known_of(m, names, ids, asked, both)

    def change(c: dict) -> dict:
        return _kept(
            plan=names.label[c["plan_id"]], insurer=m.plans[c["plan_id"]]["insurer"], code=c["code"], service=read._family(c["code"]),
            billed_as=_way(c), price_the_year_before=_usd(c["last_cents"]), price_now=_usd(c["price_cents"]),
            price_read_in=_older(c, year), change_pct=_pct(read._change(c["price_cents"], c["last_cents"])),
            medicares_change_pct=_pct(read._change(c["medicare_cents"], c["medicare_last_cents"])),
            allowed_in_these_months=_usd(c["year_allowed_cents"]), price_now_read_on=_seen_on(c), read_from=im.PRICE_FROM[c["price_from"]],
            its_own_payments=own(c["plan_id"], c),
            few_patients=FEW_PATIENTS if c["few_patients"] else None)
    cuts, raises = ([c for c in moved if (c["price_cents"] < c["last_cents"]) == cut] for cut in (True, False))
    unread = ids and len(_unread(conn, ids)) == len(ids)
    return _kept(compares=_two_years(year), compared=compared, nothing_known_of=unknown) | {
        "plans_that_cut": len({c["plan_id"] for c in cuts}), "plans_that_raised": len({c["plan_id"] for c in raises}),
        **_first("cuts", cuts, MOST_CHANGES, change, "prices", "year_allowed_cents"),
        **_first("raises", raises, MOST_CHANGES, change, "prices", "year_allowed_cents")} | _kept(
        words=None if moved else _nothing(conn, names, ids, _what(asked)) if unread else _none_moved(both))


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
        return {"who": [], "words": _nothing(conn, names, ids, asked["code"])}
    d = read.who_answer(conn, one[0], asked["code"], *one[1:], asked["year"])

    def paid(cell: tuple[dict, str, dict]) -> dict:
        r, office, c = cell
        return _kept(
            clinician=r["name"], type=im.CLINICIANS.get(r["clinician"]), office=office or NO_OFFICE, allowed_most_often=_usd(c["per_cents"]),
            on_payments=c["lines"], of_payments=c["all_lines"], under_the_plans_price=_usd(c["under_cents"]), open_item=c["finding_id"])
    cells = [(r, office, c) for r in d["rows"] for office, c in zip(d["offices"], r["cells"]) if c]
    return _of_one_plan(d, names) | _first("who", cells, MOST_ROWS, paid, "rows") | {
        "amounts": [{"dollars": _usd(a["per_cents"]), "payments": a["lines"], "first_visit_month": a["from"], "last_visit_month": a["to"]}
                    for a in d["amounts"]]}


def _payments_view(conn, names: _Names, ids: list[str], asked: dict) -> dict:
    one = _one_plan(conn, names, ids, asked)
    if not one:
        return {"payments": [], "words": _nothing(conn, names, ids, asked["code"])}
    d = read.lines_answer(conn, one[0], asked["code"], *one[1:], asked["clinician"], asked["year"])
    shown = d["rows"][:MAX_LIST]
    older = d["lines"] - d["archived"] - len(shown)
    return _of_one_plan(read.who_answer(conn, one[0], asked["code"], *one[1:], d["year"]), names) | {
        "payments_in_all": d["lines"], "payments": [_payment(r) for r in shown]} | _kept(
        payments_left_out={"payments": older, "words": "older ones; a document's insurers block writes every one"} if older else None,
        in_the_archive=d["archived"] or None)


def _payment(r: dict) -> dict:
    """One payment, with no id of its claim."""
    return _kept(service_day=r["service_date"], paid_on=r["payment_date"], clinician=r["clinician"] or None, office=r["office"] or NO_OFFICE,
                 units=r["units"],
                 charge=_usd(r["charge_cents"]), allowed=_usd(r["allowed_cents"]), paid=_usd(r["paid_cents"]), patients_part=_usd(r["patient_cents"]))


def _all_prices(conn, names: _Names, ids: list[str] | None, asked: dict) -> tuple[read._Map, tuple, str, list[dict], list[dict]]:
    """Every price of the plans asked for, from one reading of the map (reading each plan's page would take minutes): the map, the comparison, whose
    prices are shown, the plans with the most money first, and their code rows, those with too few payments for a price too."""
    m, wanted, show = read._Map(conn), _wanted(asked), asked["show"] or "all"
    plans = [p for p in (m.plans[i] for i in (names.label if ids is None else ids))
             if show == "all" or (p["negotiable"] == "yes") == (show == "negotiable")]
    return m, (*asked["base"], None), show, plans, [c for p in plans for c in m.cells[p["plan_id"]] if wanted(c["code"])]


# a price's own field for each order, and why a price has none
PRICE_ORDERS = {"percent": ("pct", 1, "no percent: a drug, a skin substitute or radiation, a code Medicare has no fee for, or one you never pursue"),
                "gain": ("gain_cents", -1, "no gain: nothing to compare the price with, or an insurer you cannot negotiate with"),
                "change": ("change", 1, "no price of the year before"), "money": ("allowed_cents", -1, "")}


def _prices_view(conn, names: _Names, ids: list[str] | None, asked: dict) -> dict:
    """The prices of every plan together, in the order asked for. "For which codes is it worst" took a call for each plan, and a code with no one
    price was lost in sorting them by hand: those are here too, each amount with its percent of Medicare's fee."""
    m, base, show, plans, cells = _all_prices(conn, names, ids, asked)
    year, own, (field, sign, why) = im.info(conn)["price_year"], _own_payments(conn), PRICE_ORDERS[asked["order"]]
    rows = [m.code_row(c, base) | {"plan_id": c["plan_id"]} for c in cells]

    def price(r: dict) -> dict:
        return {"plan": names.label[r["plan_id"]], "insurer": m.plans[r["plan_id"]]["insurer"], **_price_row(r, year, own(r["plan_id"], r))}

    def lowest(r: dict) -> float:
        """Where a row with no one price stands among its like: at what most of its payments were allowed."""
        return _of_medicares(r, r["amounts"]["rows"][0]["per_cents"] if r["amounts"] else r["price_cents"]) or 99
    told, several, none = _apart(rows)
    listed = sorted((r for r in told if r[field] is not None), key=lambda r: (sign * r[field], -r["allowed_cents"]))
    # (drugs have a table of their own on the page, and no fee of Medicare's that an amount of theirs could be a percent of)
    several = sorted((r for r in several if r["group"] == "services"), key=lambda r: (lowest(r), -r["allowed_cents"]))
    rest = len(told) - len(listed)
    return {"against": read._against(m, base), "shown": im.SHOW[show], "plans": len({r["plan_id"] for r in (*told, *several, *none)})} | _first(
        "prices", listed, MOST_PRICES, price, "prices", "allowed_cents") | _kept(
        not_in_this_order={"prices": rest, "words": why} if rest else None) | (
        _first("no_one_price", several, MOST_APART, price, "codes", "allowed_cents") if several else {}) | _kept(
        too_few_payments_for_a_price=_few(none, codes=len(none)),
        words=None if listed or several else "No price that was asked for is in these figures.")


ANSWER = {"list": _list_view, "plan": _plan_view, "code": _code_view, "changes": _changes_view, "who": _who_view, "payments": _payments_view,
          "prices": _prices_view}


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
        several = _several(ids, view, asked)
        view = "list" if several else view
        body = ANSWER[view](conn, names, ids, asked)
        if several:         # (each of its plans has prices of its own)
            body["words"] = (f"That name fits {len(ids):,} plans: these are their figures. For prices, ask again with one of them, or with a code or a service "
                             "to have it at each, or with view='prices' for the lowest of theirs. A document's insurers block with view='prices' writes every one.")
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
        return "too few payments", of if r["price_lines"] or not r["units"] else "no payment for one unit at full price"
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
        f"its {r['price_year']} price: too few payments of {year} tell one" if r["price_year"] != year else None,
        FEW_PATIENTS.split(":")[0] if r["few_patients"] else None,
        f"Medicare: {im.MEDICARE_FROM['paid'].lower()}" if r["medicare_from"] == "paid" else None)))


def _fee(r: dict, year: str | None) -> str | None:
    """Medicare's fee beside a price: with its own year where the price is of the year before, since the column's head names this one."""
    return _money(r["medicare_cents"]) and _money(r["medicare_cents"]) + ("" if r["price_year"] in (year, None) else f" in {r['price_year']}")


def _of_it(r: dict, base: tuple[str, int]) -> int | str | None:
    """A price as a percent of what its column's head names. The row's own percent is of the practice's charge where that is lower (the note says so,
    and the gain goes up to it): under "Of Medicare's fee" it read higher than the price is."""
    against, percent = base
    named = r["others_cents"] if against == "others" else im.rounded(r["medicare_cents"] * percent, 100) if r["at_charge"] else None
    return _share(read._share(r["price_cents"], named) if r["at_charge"] else r["pct"])


def _where(r: dict) -> str:
    return im.PLACES[r["place"]] + (f", {im.PARTS[r['part']]}" if r["part"] else "")


def _note(r: dict) -> str | None:
    """A code row's note, with the charge it was compared with where that stands in the place of the comparison price."""
    return r["note"].replace("your own charge", f"your own {_money(r['against_cents'])} charge") if r["at_charge"] else r["note"]


def _its_own(own: dict[str, int] | None) -> str:
    """Beside what a price list's price rests on: the plan's own payments of it."""
    return "; its own payments: " + ", ".join(f"{n:,} in {year}" for year, n in own.items()) if own else ""


class _Heads:
    """The words of the page's column heads that follow the months, the year and the comparison."""

    def __init__(self, head: dict, against: dict | None = None):
        months, self.year = head["months"]["n"] if head["months"] else 12, head["price_year"]
        self.months = _n(months, "month")
        self.term = "A year" if months == 12 else f"In {self.months}"
        self.at = _compared_with(against) if against else ""
        self.rests = RESTS + (f", services of {self.year}" if self.year else "")
        self.of = f"Of {against['words']}, %" if against else ""
        # (a figure in a file carries no plus sign, so its head says which way it goes)
        self.more = f"More {self.term[0].lower()}{self.term[1:]} at {self.at}"

    def of_year(self, more: int) -> str:
        return str(int(self.year) + more) if self.year else "last year" if more < 0 else ""


def _whose(r: dict, h: _Heads, who: str) -> list[str]:
    """Under a table with a gain in it: whose money it would be. A gain alone was read as the insurer's."""
    gain, part = r["gain_cents"], r["insurer_part_cents"]
    return [f"{h.more}: {_money(gain)} in all, about {_money(part)} of it from {who} and {_money(gain - part)} from patients, if it is shared as "
            "these months' payments were."] if gain and gain > 0 else []


def _write_list(conn, head: dict, names: _Names, ids: list[str] | None, asked: dict) -> list[dict]:
    d, plans, whole, quiet, second = _listed(conn, ids, asked)
    h, others, lists = _Heads(head, d["against"]), asked["base"][0] == "others", _lists_change(conn, head["price_year"])

    def since(r: dict) -> str | None:
        words = lists(r["plan_id"], r) if "plan_id" in r else None
        return words and f"Since last year: {words[0].lower()}{words[1:].rstrip('.')}"

    def row(name: str, r: dict) -> list:
        paid = r["no_allowed_cents"] if not r["year_allowed_cents"] else None         # (an insurer that sends no allowed amounts)
        allowed = f"{_money(paid)} paid" if paid else _money(r["year_allowed_cents"])
        return [name, allowed, _share(r["share"]), _share(r["pct"]), *([] if others else [_share(r["others_pct"])]), _pct(r["change"]),
                _money(r["gain_cents"]), r["open_n"], _money(r["open_cents"]) if r["open_n"] else None,
                "; ".join(filter(None, (r.get("note"), _thin(r), since(r)))) or None]
    # (the page has the number and the dollars of the short payments in one cell; two can be sorted)
    heads = ["Insurer and plan", f"Allowed, {h.months}", "Of your money, %", h.of, *([] if others else ["Of your other insurers, %"]),
             "Since last year, %", h.more, "Short payments still open", "Worth", "Note"]
    held = sum(p["at_charge_n"] for p in plans)
    who = "the insurer" if len({p["insurer_id"] for p in plans}) == 1 else "the insurers"
    after = _whose(read._total(plans, "gain_cents", "insurer_part_cents"), h, who) + list(filter(None, (
        f"{OWN_CHARGE} That holds {_n(held, 'price')} here." if held else None,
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
    having = _paid_for(conn, ids, asked) if several else ids
    answers = [read.plan_answer(conn, plan_id, *asked["base"]) for plan_id in having]
    if not answers:
        return [{"heading": what, "heads": ["Plan", "Code", "Price now"], "rows": [], "words": _nothing(conn, names, ids, what)}]
    h, own = _Heads(head, answers[0]["against"]), _own_payments(conn)

    def rows(key: str, cells: Callable[[str, dict], list]) -> list[list]:
        return [[*([names.label[d["plan"]["plan_id"]]] if several else []), r["code"], r["family"], _where(r), im.CLINICIANS[r["clinician"]],
                 r["units"], *cells(d["plan"]["plan_id"], r)] for d in answers for r in d[key] if wanted(r["code"])]

    def compared(plan_id: str, r: dict) -> list:
        price, rests = _priced(r, h.year)
        return [price, rests + _its_own(own(plan_id, r)), _fee(r, h.year), _of_it(r, asked["base"]), _money(r["others_cents"]), _pct(r["change"]),
                _money(r["gain_cents"]), _note(r)]

    def apart(plan_id: str, r: dict) -> list:
        price, rests = _priced(r, h.year)
        return [_money(r["allowed_cents"]), price, rests + _its_own(own(plan_id, r)), _fee(r, h.year)]
    first = [*(["Plan"] if several else []), "Code", "Service", "Where", "Clinician", "Units"]
    title = what if several else names.label[ids[0]]
    main, kept = rows("rows", compared), rows("apart", apart)
    out = []
    if main or not kept:
        # (the gain is of the whole plan: under one code's or one service's rows it would be read as theirs)
        out.append({"heading": title, "against": h.at, "rows": main, "words": None if main else _nothing(conn, names, ids, what),
                    "after": [] if what or several else _whose(answers[0]["plan"], h, "the insurer"),
                    "heads": [*first, "Price now", h.rests, f"Medicare {h.of_year(0)}", h.of, "Other insurers", f"Since {h.of_year(-1)}, %",
                              h.more, "Note"]})
    if kept:
        out.append({"heading": f"Drugs, skin substitutes and radiation: {title}", "against": h.at, "rows": kept,
                    "heads": [*first, f"Allowed, {h.months}", "Price now", h.rests, f"Medicare {h.of_year(0)}"]})
    return out


def _write_code(conn, head: dict, names: _Names, ids: list[str] | None, asked: dict) -> list[dict]:
    d, rows = _at_code(conn, ids, asked)
    h, fees = _Heads(head, d["against"]), ", ".join(f"{_money(m['cents'])} in {m['state']}" for m in d["medicare"])
    unread = list(_unread(conn, ids))

    def row(r: dict) -> list:
        price, rests = _priced(r, h.year, its_list=len(r["plans"]) > 1)
        return [_some([names.label[p["plan_id"]] for p in r["plans"]]), price, rests, _share(r["pct"]), r["units"], _money(r["last_cents"])]
    return [{"heading": f"{d['code']} at every insurer" if ids is None else d["code"], "against": h.at, "rows": [row(r) for r in rows],
             "above": [f"{d['family']}. {_way(d)}." + (f" Medicare's published fee in {h.year}: {fees}." if fees else "")],
             "heads": ["Insurer and plan", "Price now", h.rests, "Of Medicare's fee, %", f"Units, {h.months}", "A year ago"],
             "words": None if rows else _nothing(conn, names, ids, d["code"] + " billed this way") if ids
             else _no_payment(d["code"] + " billed this way"),
             "unknown": [f"No price is known of {names.named(unread)}: their remittances give no allowed amount."] if unread and rows else []}]


def _write_changes(conn, head: dict, names: _Names, ids: list[str] | None, asked: dict) -> list[dict]:
    m, both, moved = _moved(conn, names, ids, asked)
    h, own = _Heads(head), _own_payments(conn)
    compared, unknown = _known_of(m, names, ids, asked, both)
    same, alone = (unknown or {}).get("one_amount_all_year"), compared.get("no_year_before")
    named = "; ".join(compared.get("insurers") or compared.get("names") or [])

    def row(c: dict) -> list:
        return [names.label[c["plan_id"]], c["code"], read._family(c["code"]), _where(c), im.CLINICIANS[c["clinician"]], _money(c["last_cents"]),
                _money(c["price_cents"]), _pct(read._change(c["price_cents"], c["last_cents"])),
                _pct(read._change(c["medicare_cents"], c["medicare_last_cents"])), _money(c["year_allowed_cents"]),
                _priced(c | {"amounts": None}, h.year)[1] + _its_own(own(c["plan_id"], c))]
    years = _two_years(h.year)
    return [{"heading": "Prices that changed", "rows": [row(c) for c in moved], "words": None if moved else _none_moved(both),
             "above": ([f"{years[0].upper()}{years[1:]}."] if years else [])
             + ([f"{len(both):,} of {_n(compared['of_prices'], 'price')} can be compared with last year's. {TWO_YEARS}"] if moved else []),
             "unknown": ([f"Of {named}, {_n(alone['prices'], 'more price')} had no year before to compare with: {', '.join(alone['codes'])}."]
                         if alone else [])
             + ([f"Nothing is known of {'; '.join(unknown['names'])}: none of their prices can be compared with last year's."
                 + (f" {same['prices']:,} of their {_n(same['of_prices'], 'price')} {'was' if same['prices'] == 1 else 'were'} one amount on "
                    f"every payment for services of {h.year}." if same else "")] if unknown else []),
             "heads": ["Insurer and plan", "Code", "Service", "Where", "Clinician", f"Price {h.of_year(-1)}", "Price now", "Change, %",
                       "Medicare's fee, %", f"Allowed, {h.months}", h.rests]}]


def _of_plan(conn, names: _Names, ids: list[str], asked: dict, what: str) -> tuple[tuple | None, dict, dict | None]:
    """The one plan and code of `who` and `payments`: how it is billed, what its table starts with, and the page's answer."""
    one = _one_plan(conn, names, ids, asked)
    if not one:
        return None, {"heading": asked["code"], "heads": ["Clinician", "Office"], "rows": [],
                      "words": _nothing(conn, names, ids, asked["code"])}, None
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
        rows += [[r["service_date"], r["payment_date"], r["clinician"] or None, r["office"] or NO_OFFICE, r["units"], *map(_money, (
            r["charge_cents"], r["allowed_cents"], r["paid_cents"], r["patient_cents"]))] for r in lines["rows"]]
    n = lines["archived"]
    return [table | {"heads": ["Service day", "Paid on", "Clinician", "Office", "Units", "Charge", "Allowed", "Paid", "Patient"], "rows": rows,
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


def _write_prices(conn, head: dict, names: _Names, ids: list[str] | None, asked: dict) -> list[dict]:
    """Every price of every plan as one table, the plan with the most money first: what a workbook is asked for. tests/test_ask_insurers.py holds
    its rows to the plans' own. Above it, what its prices are read on: under a line on months of payments alone, a price of last year's services
    was told as one of these months."""
    m, base, show, plans, cells = _all_prices(conn, names, ids, asked)
    h, own, wanted = _Heads(head, read._against(m, base)), _own_payments(conn), _wanted(asked)

    def row(c: dict) -> list:
        r = m.code_row(c, base)
        price, rests = _priced(r, h.year)
        return [m.plans[c["plan_id"]]["insurer"], names.label[c["plan_id"]], r["code"], r["family"], _where(r), im.CLINICIANS[r["clinician"]],
                r["units"], _money(r["allowed_cents"]), price, rests + _its_own(own(c["plan_id"], c)), _fee(r, h.year), _of_it(r, asked["base"]),
                _money(r["others_cents"]), _pct(r["change"]), _money(r["gain_cents"]), _note(r)]
    given = [c for c in cells if c["price_from"] != "none"]
    rows, older = [row(c) for c in given], sum(c["price_year"] != h.year for c in given)
    read_on = (f"Units and dollars are of those payments; a price is read on services of {h.year}." + (
        f" {_n(older, 'row')} {'shows' if older == 1 else 'show'} the price of {h.of_year(-1)}, and {'its' if older == 1 else 'their'} own column says so."
        if older else "")) if rows and h.year else None
    return [{"heading": "Every price, plan by plan", "against": h.at, "rows": rows, "read_on": read_on, "above": [f"{im.SHOW[show]}."],
             "words": None if rows else "No price that was asked for is in these figures.",
             "heads": ["Insurer", "Plan", "Code", "Service", "Where", "Clinician", f"Units, {h.months}", f"Allowed, {h.months}", "Price now", h.rests,
                       f"Medicare {h.of_year(0)}", h.of, "Other insurers", f"Since {h.of_year(-1)}, %", h.more, "Note"]},
            *_left_out(m, names, plans, wanted, h, codes=bool(asked["service"]), everyone=ids is None and show == "all")]


TOO_FEW, SECOND = "Too few payments at full price to tell one", "Paid as a second insurer: what is left after another's payment is no price"
UNNAMED, NOT_ONE = "No clinician is named on the payment, so nobody can say which price it is held to", f"Paid only {NOT_ONE_UNIT}"


def _why_none(c: dict) -> str:
    """Why a code row has no price. One reason for all of them said that 99213 had too few payments at a plan whose 99213 stood priced above."""
    return UNNAMED if c["clinician"] == "unnamed" else TOO_FEW if c["price_lines"] else NOT_ONE


def _left_out(m: read._Map, names: _Names, plans: list[dict], wanted: Callable[[str], bool], h: _Heads, codes: bool, everyone: bool) -> list[dict]:
    """The table under all prices: what is not in it, a row a plan and reason. A workbook of "every price" was silent on what it lacks. Of the codes
    of one service alone (`codes`) only why a code has no price can be told: the map keeps the other payments by plan, not by code."""
    rows, why = [], defaultdict(list)

    def add(reason: str, insurer: str, plan: str | None, paid: list[dict]) -> None:
        lines, allowed, cents = (sum(r[k] for r in paid) for k in ("year_lines", "year_allowed_cents", "year_paid_cents"))
        some = list(dict.fromkeys(r["code"] for r in paid if "code" in r))
        why[reason].append(len(some))
        rows.append([insurer, plan, reason, _some(some) or None, lines, _money(allowed) if allowed else None, _money(cents)])
    for p in plans:
        who, uses = (p["insurer"], names.label[p["plan_id"]]), m.uses[p["plan_id"]]
        none = [c for c in m.cells[p["plan_id"]] if c["price_from"] == "none" and wanted(c["code"])]
        for reason in (TOO_FEW, NOT_ONE, UNNAMED):
            if of := [c for c in none if _why_none(c) == reason]:
                add(reason, *who, of)
        for use, reason in () if codes else (("no_allowed", im.NOTES["no_allowed"]), ("second", SECOND)):
            if uses.get(use) and uses[use]["year_paid_cents"]:
                add(reason, *who, [uses[use]])
    said = [f"{reason}: {_n(len(of), 'plan')}{', ' + _n(sum(of), 'code') if sum(of) else ''}." for reason, of in why.items()]
    small = [m.uses[im.NO_PLAN][use] for use in im.YEAR_USES if use in m.uses[im.NO_PLAN]]
    if everyone and not codes and sum(u["year_lines"] for u in small):
        add(f"Fewer than {im.MIN_PATIENTS} patients each, so not named", im.TOO_SMALL, None, small)
        said.append(f"{im.TOO_SMALL}: one row for all of them.")
    return [{"heading": "Not in the prices, and why", "rows": rows, "words": " ".join(said),
             "above": ["Payments of these months with no row among the prices. What was taken back or answered again is in neither."],
             "heads": ["Insurer", "Plan", "Why", "Codes", f"Payments, {h.months}", f"Allowed, {h.months}", f"Paid, {h.months}"]}] if rows else []


WRITE = {"list": _write_list, "plan": _write_plan, "code": _write_code, "changes": _write_changes, "who": _write_who,
         "payments": _write_payments, "sheet": _write_sheet, "prices": _write_prices}


def written(args: Any, room: int = MAX_ROWS) -> tuple[list[dict], dict]:
    """A document's `insurers` block as the blocks a maker takes (a heading, a line on what it is of, every row as a table), and what the
    model is told of it: the view, the tables by name with their columns and how many rows each has, never a row (a note of its own said
    of a table it had not seen that "each row shows the months"). `room`: the rows a table of the format holds, for the one view that is all
    prices at once; the others keep a table's usual MAX_ROWS."""
    if not isinstance(args, dict):
        raise ToolError("An insurers block takes the insurers tool's inputs, such as view and insurer.")
    _takes(args, PROPS, "An insurers block")
    view, asked = _asked(args, TAKES | MADE)
    with _map(asked) as (conn, head, names, ids):
        if not head["ready"]:
            raise ToolError(head["message"])
        view = "prices" if _several(ids, view, asked) else view         # (an insurer's name: every price of its plans, not one plan's page)
        tables = WRITE[view](conn, head, names, ids, asked)
    if not tables:
        raise ToolError(NOTHING_TO_PRINT)
    months, blocks, told = head["months"], [], []
    # (the table of all prices leaves room in the file for the one under it, which says what it lacks)
    under = tables[1:] if view == "prices" else []
    room, cells = room - sum(len(t["rows"]) for t in under), DOC_CELLS - sum(len(t["rows"]) * len(t["heads"]) for t in under)
    of = f"Payments of {read.span(months)}{'' if months['n'] == 12 else ' (' + _n(months['n'], 'month') + ')'}" if months else ""
    for n, t in enumerate(tables):
        most = max(1, min(room, cells // len(t["heads"]))) if view == "prices" and not n else MAX_ROWS
        rows, all_rows = t["rows"][:most], max(t.get("of", 0), len(t["rows"]))
        line = f"{of}{', compared with ' + t['against'] if t.get('against') else ''}." if of and t.get("months", True) else ""
        left = f"The first {len(rows):,} of {all_rows:,} rows." if len(rows) < all_rows else ""
        # the sheet is handed over as it is: a line on our own feeds, or on whose use this is for, has no place on it
        ours = [] if view == "sheet" or n else [OWN_USE, head["message"]]
        blocks += [{"heading": t["heading"]}] + [{"paragraph": p} for p in (line, t.get("read_on"), *t.get("above", ()), t.get("words"), left, *ours) if p]
        blocks += [{"table": {"columns": t["heads"], "rows": rows}}] + [{"paragraph": p} for p in (*t.get("after", ()), *t.get("unknown", ()))]
        told.append({"table": t["heading"], "rows": len(rows)} | _kept(
            rows_left_out=all_rows - len(rows) or None, columns=t["heads"] if rows else None, read_on=t.get("read_on"), words=t.get("words"),
            not_known=" ".join(t.get("unknown", ())) or None))
    return blocks, {"view": view, "tables": told} | _kept(behind=head["message"])


RUN = {"insurers": tool_insurers}
