"""
What an insurer files under the patient's group (PR), reason by reason: whose money it is, and the words for it.

The owner's decision 2 (26 Nov 2026): a refusal the insurer put on the patient is billed to the patient. The rules knew six such reasons until 1 Jan
2027. The reruns of past dates showed the others: a visit refused as "not covered" (96), at a limit of visits (119) or for want of its network's word
(243) stood on no list, with its whole charge open in EMA. Every reason is one of three kinds now (`kind`):

 share     the patient's own part of a price the insurer allowed, or an entry that moves nothing. No refusal, and no item.
 claim     what is wrong is the claim, never the cover: filed too late, sent twice, part of another service, a code, a modifier or a paper
           missing. Nobody may bill the patient for it, whatever its group says, so it is worked as the same reason under CO is
           (detect.Detector._asks_under_patient, states.put_on_patient).
 refused   every other one leaves the service to the patient (archive_rules' rule 8 lists it), one nobody has listed here too.

An answer that only asks for something (states.only_asks) is none of them: nothing was decided.
"""
from __future__ import annotations

from typing import Iterable, NamedTuple

REFERRAL, COVER, PLAN = "DENIED_REFERRAL", "DENIED_COVERAGE_DATES", "DENIED_PLAN_EXCLUSION"
REFERRALS = frozenset({"243", "288"})       # the referral the practice's to fix: a Medicaid plan's member is never billed for it (the owner's decision 2)

SHARES = frozenset("1 2 3 23 44 45 59 66 85 94 100 122 131 137 142 144 161 169 178 187 209 225 237 238 241 247 248 253 P1 W1 A2".split())
CLAIMS = frozenset("4 5 6 7 8 9 10 11 12 16 18 29 97 125 129 146 163 164 181 182 183 184 185 189 199 206 207 208 226 231 234 236 250 251 252 "
                   "B7 B9 B13 B14 B15 B16 B20".split())

# no cover with this plan that day, as a lapse is (the owner's decision of 7 Dec 2026: the patient's)
NO_COVER = frozenset({"26", "27", "200", "32", "33", "177"})
# another plan is to be found: this one does not know the patient, or says whose claim it is
OTHER_PLAN = frozenset({"31", "109"})
NOT_ITS_MEMBER = NO_COVER | OTHER_PLAN

# not medically necessary, or more often than it pays for. Original Medicare leaves such a service to the patient only where they were told beforehand that it
# might not pay, and signed for it (an advance notice, ABN: 42 CFR 411.404 and 411.408)
NEEDS_NOTICE = frozenset({"50", "55", "56", "57", "150", "151", "152", "153", "154"})


class Refusal(NamedTuple):
    """One reason: its item's signal, `label` for the item's title, `why` for the page ("(PR-96 $150.00: a service the plan does not cover)"), who should
    pay and what to do."""
    signal: str
    label: str
    why: str
    who: str
    fix: str
    severity: str = "low"


_ASK_FIRST = ("Bill the patient, and ask for their current insurance: a plan that covered that day pays more than the patient does, "
              "and the claim then goes to it within its filing window.")
_COVERED = "Bill the patient; send a corrected claim only if a covered code or diagnosis applies."
_FOUND = "Look for the authorization first and have the claim worked again with its number; bill the patient only if there is none."


def _plan(label: str, why: str, fix: str = _COVERED, who: str | None = None) -> Refusal:
    return Refusal(PLAN, label, why, f"the patient, as the payer set it ({who or label})", fix)


def _cover(label: str, why: str, who: str | None = None, fix: str = _ASK_FIRST) -> Refusal:
    return Refusal(COVER, label, why, f"the patient, as the payer set it ({who or why})", fix, "high")


def _authorized(why: str, fix: str = _FOUND) -> Refusal:
    return Refusal(REFERRAL, why, why, f"the patient, as the payer set it ({why})", fix, "high")


REASONS: dict[str, Refusal] = {
    "288": Refusal(REFERRAL, "referral absent", "no referral on file", "the patient, as the payer set it (no referral on file)",
                   "Bill the patient; or get a referral from the patient's primary care office (a retroactive one if the plan allows it) "
                   "and send a corrected claim with the referral number.", "high"),
    "243": _authorized("not authorized by the plan's network or primary care office"),
    "242": _authorized("not given by the plan's network", "Check whether the clinician was in the plan's network that day; bill the patient only if not."),
    "197": _authorized("no authorization"),
    "198": _authorized("more than was authorized"),
    "15": _authorized("the authorization number was missing or invalid"),
    "62": _authorized("the authorization was missing or used up"),
    "39": _authorized("its authorization was turned down when it was asked for"),
    "210": _authorized("the authorization was not asked for in time"),
    "27": _cover("coverage had ended", "the coverage had ended"),
    "26": _cover("coverage had not started", "the coverage had not started"),
    "200": _cover("coverage had lapsed", "the coverage had lapsed"),
    "32": _cover("not an eligible dependent", "the plan does not cover this dependent"),
    "33": _cover("no cover for dependents", "the plan covers no dependents"),
    "177": _cover("not eligible that day", "the patient was not eligible under the plan's rules"),
    "31": _cover("member not recognized", "it does not know the patient by the member number sent",
                 fix="Compare the member number and the name with the patient's card and send the claim again; bill the patient only if no plan covered the day."),
    "109": _cover("another plan's claim", "another plan covers this service",
                  fix="Find the plan that covers the service and send it the claim; bill the patient only if none does."),
    "49": _plan("routine service not covered", "a routine service the plan does not cover",
                "Bill the patient; if the visit treated a problem rather than a routine check, put the problem's diagnosis first and send the claim again.",
                "a routine service"),
    "204": _plan("not covered by the plan", "a service the plan does not cover"),
    "96": _plan("not covered by the plan", "a service the plan does not cover"),
    "50": _plan("not medically necessary by the payer's rules", "not medically necessary by the payer's rules",
                "Bill the patient; dispute the answer first if the visit note shows why the service was needed."),
    "55": _plan("experimental by the payer's rules", "experimental by the payer's rules",
                "Bill the patient; dispute the answer first if the visit note shows why the service was needed."),
    "51": _plan("a condition from before the cover", "a condition from before the cover"),
    "119": _plan("benefit limit reached", "the plan's limit for this service had been reached",
                 "Bill the patient; ask the payer for its count of the services first if the limit looks wrong."),
    "35": _plan("lifetime limit reached", "the plan's lifetime limit had been reached",
                "Bill the patient; ask the payer for its count of the services first if the limit looks wrong."),
    "151": _plan("more often than the plan covers", "more often than the plan covers"),
    "40": _plan("not an emergency by the payer's rules", "not an emergency by the payer's rules"),
    "179": _plan("the plan's waiting period was not over", "the plan's waiting period was not over"),
    "167": _plan("diagnosis not covered", "a diagnosis the plan does not cover"),
    "170": _plan("not covered from this kind of clinician", "a service the plan does not cover from this kind of clinician"),
    "274": _plan("not payable under the patient's care plan", "not payable under the patient's care plan"),
    "276": _plan("refused by the plan before it", "the plan before it had refused the service"),
    "B1": _plan("visit not covered", "a visit the plan does not cover"),
    "A1": _plan("refused with no reason given", "refused with no reason given"),
}


def of(reason: str | None) -> Refusal:
    """What a refusal under the patient's group says; one nobody has listed is named by its number."""
    code = str(reason or "").strip().upper()
    return REASONS.get(code) or _plan(f"refused for reason {code or '?'}", f"reason {code or '?'}")


def kind(reason: str | None) -> str:
    """'share', 'claim' or 'refused' (the module's words)."""
    code = str(reason or "").strip().upper()
    return "share" if code in SHARES else "claim" if code in CLAIMS else "refused"


def claims_fault(reasons) -> bool:
    """Whether every one of these reasons, under the patient's group, is a fault of the claim: the patient owes nothing by it."""
    codes = {str(c).split("-")[-1].strip().upper() for c in reasons or () if c}
    return bool(codes) and codes <= CLAIMS


# insurers that come after another one by what they are: their answer is to the share whatever claim status it prints (none of 78 refusals a supplement gave
# with claim status 1 after Medicare was ever changed), or they pay by a price of their own (Medicaid, Medicare)
_FOLLOWS = frozenset({"supplement", "medicaid", "medicare", "va"})
_SAW_ANOTHER = frozenset({"22", "23", "94"})


def as_first(status: str | None, reasons: Iterable[tuple], payer_kind: str | None) -> str | None:
    """The reason (PR-96) with which a second insurer refused a service as if nobody had paid it yet, else None: claim status 1, the whole service not
    covered by its own plan, and no word of what another insurer had settled. Such an answer says nothing of the share the first one left. In the practice's
    files one plan gave it 33 times: it answered 22 of them again, and paid all 22 as the second insurer (1 Jan 2027). No cover that day, or a share of its own
    plan, is an answer to any claim. `reasons`: (group, code, cents)."""
    said = [(str(g or ""), str(c or ""), cents) for g, c, cents in reasons if cents]
    if str(status or "") not in ("1", "19") or payer_kind in _FOLLOWS or any(c in _SAW_ANOTHER or (g == "PR" and kind(c) == "share" and c in ("1", "2", "3"))
                                                                               for g, c, _a in said):
        return None
    why = [(cents, c) for g, c, cents in said if g == "PR" and kind(c) == "refused" and of(c).signal == "DENIED_PLAN_EXCLUSION"]
    return f"PR-{max(why)[1]}" if why else None
