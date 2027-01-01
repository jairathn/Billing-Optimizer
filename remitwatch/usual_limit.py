"""A time limit nobody confirmed closes nothing by itself.

RemitWatch knows some payers' limits from their own manuals or from the law (codes: 'verified'). For the others it goes by the limit usual
for that kind of payer, so that a biller has a day to act by. That day is a guess, and until rules 2.29 an item was given up on it like on
any other: the past-date reruns of 1 Jan 2027 found second payers paying shares the site had closed on such a day two weeks before, and
over three years insurers paid about a third of the second claims that reached them 91 days to a year after the visit.

So a guess orders the list and warns. Past it the item stays in Work now under a state of its own (RULE), and its words say what is known:
the usual limit ended on that day, nobody has confirmed this payer's own, do it now. No page, list or letter names a day it must go by,
for there is none. A year after the day the guess counts from, the longest limit in common use, the item is closed with that said
(codes.unconfirmed_until); a second payer's share, a year after the day the first payer left it, for it could not be billed before. A limit
a source confirms closes the item on its day, as before.

A second payer that had the claim in time, sent on by the first payer or by the practice, and never answered is no first claim any more: its
share stays open as long as any claim no payer answered (codes.unanswered_until), whatever its limit for a first claim."""
from __future__ import annotations

import re

from . import codes

RULE = "past_usual_limit"
HAD_IT, GUESSED = "had_it", "guessed"           # why a second payer's share stays open past its limit (stays)
BASIS = "a year, the longest limit in common use; nobody has confirmed this payer's own"


def stays(rule: dict | None, group: str | None, kind: str | None, name: str | None, visit: str | None, limit: str | None,
          had_on: str | None = None, left_on: str | None = None) -> dict | None:
    """{'until', 'why', 'guess'}: the day a share to bill stays open until, past `limit`, the last day its second payer's filing `rule` gives for a
    claim of that visit; None where that limit is the end. `had_on`: the day the payer first had the claim, where the first payer sent it on
    or a claim of ours to it is on file, and it never answered. `left_on`: the day the first payer left the share."""
    guess = codes.unconfirmed_until(visit, rule, left_on)
    ends = [{"until": guess, "why": GUESSED}] if guess else []
    if had_on and str(had_on)[:10] <= max(str(limit or "")[:10], guess or ""):
        until = codes.unanswered_until(visit, codes.appeal_rule(group, kind, payer_name=name))
        ends += [{"until": until, "why": HAD_IT}] if until else []
    best = max(ends, key=lambda e: (e["until"], e["why"] == HAD_IT), default=None)
    return dict(best, guess=bool(guess)) if best and best["until"] > str(limit or "")[:10] else None


def window(wins: list[dict], today: str, last: str, corrects: bool = False) -> dict | None:
    """The window an item past all of its own (`last`, the day the last of them closed) has beyond them: the year a guessed limit leaves
    ('usual' on one of `wins`, states.windows), that of the item's own request while it is open, else the one that ends last; or, for a second
    payer that had the claim in time, the time of a claim nobody answered. None where no guess reaches past that day. Once its day has passed
    too, the item closed on it. `corrects`: the item is a claim to correct. Where the payer's limit for a corrected claim is not on file either
    it is dated by the window to dispute, and the corrected claim is still what goes, unless a confirmed limit for one has passed."""
    usual = [w for w in wins if str(w.get("usual") or "") > last]
    if not usual:
        return None
    own = next((w["process"] for w in wins if w.get("own")), None)
    w = max(usual, key=lambda x: (x["process"] == own and x["usual"] >= today, x["usual"]))
    if w.get("had_it"):
        return {"what": codes.UNANSWERED_WHAT, "date": w["usual"], "basis": codes.UNANSWERED_BASIS, "process": "first_filing", "own": False,
                "had_it": True, "guess": w.get("guess"), "ended": w["date"]}
    # (the item's own window only says what the work is: the limit for a corrected claim is a window of its own, where one is on file)
    process = "corrected" if corrects and w["process"] == "appeal" and not any(
        x["process"] == "corrected" and not x.get("own") and not x.get("usual") for x in wins) else w["process"]
    return beyond(w["usual"], w["date"], process, **({"of": w["process"]} if process != w["process"] else {}))


def beyond(until: str, ended: str, process: str, **more) -> dict:
    """The window an item has past a limit nobody confirmed, which ended on `ended`: until a year from the day that limit counts from."""
    return {"what": codes.UNCONFIRMED_WHAT, "date": until, "basis": BASIS, "process": process, "own": False, "unconfirmed": True, "ended": ended, **more}


def taken(item: dict) -> bool:
    """Whether a stored item is open only past a usual limit (detect._set_states): the kind of its later window is kept, and no last day of it."""
    return bool(item.get("late_kind")) and not item.get("late_until")


def ended_on(item: dict) -> str | None:
    """The day the usual limit of such a stored item ended: the last day of its own windows, its target or the payer's own limit for its request."""
    from .states import row_legal
    return max((str(d)[:10] for d in (item.get("appeal_deadline"), row_legal(item)) if d), default=None)


def first_claim_words(item: dict, payer: str) -> str:
    """What the lists' short step adds for a claim that never reached its payer and is open only past the usual limit: the day that limit ended,
    and that nobody has confirmed the payer's own. (The page says it in its first step.)"""
    from .states import day
    ended = ended_on(item)
    return f" Send it now: the usual first-filing limit ended{' on ' + day(ended) if ended else ''}, and nobody has confirmed {codes.whose(payer)} own."


def other_request(item: dict, late: dict) -> bool:
    """Whether what can still go past a guessed limit is another request than the item's own: a dispute where the item is a claim to correct,
    or a corrected claim where it is a refusal to appeal."""
    if item.get("signal") in ("SECONDARY_NOT_BILLED", "TAKEBACK"):
        return False
    return late.get("process") == ("appeal" if item.get("actionable") == "correct_and_resubmit" else "corrected")


def now_words(text: str, until: str, now: str = "now") -> str:
    """A step's words past a guessed limit, with "now" for the day its item stays open until (`until`): no day of the payer's is known, and that
    one is only ours, never a day to act by. `now`: "at once" in the step for the day a wait ends."""
    from .states import day
    d = day(until)
    for old, new in ((f" can be disputed until {d}", f" can still be disputed: do it {now}"), (f" before {d} ends", f" {now}"), (f" by {d}", f" {now}"),
                     (f" before {d}", f" {now}"), (f" until {d}", " for now")):
        text = text.replace(old, new)
    return text


def closed_words(text: str, last: dict | None) -> str:
    """Words about the day an item's last window closed (`last`), where it closed a year on and nobody confirmed the payer's own limit: that day is
    said to be the longest limit in common use, never as the payer's own last day."""
    from .states import day
    if not last or not last.get("unconfirmed") or codes.UNCONFIRMED_WHAT in text:
        return text
    d = day(last["date"])
    return re.sub(rf"\b(closed on|the last on) {re.escape(d)}", rf"\1 {d}, after a year, {codes.UNCONFIRMED_WHAT}", text, count=1)


def guessed(item: dict, fx: dict, by: str) -> bool:
    """Whether `by`, a last day of the item's, is only the usual limit's: nobody has confirmed the payer's own."""
    from .states import windows
    return any(w.get("usual") and w["date"] == str(by)[:10] for w in windows(item, fx=fx))


_TO = {"appeal": " to dispute its answer", "corrected": " for a corrected claim"}


def said(late: dict, process: str | None = None) -> str:
    """What is known of an item open under `late` (window): 'The usual limit ended on Oct 3, 2026. Nobody has confirmed Cigna's own, so it may
    still be taken: do it now.' `process`: what the limit is for, where the words before it speak of another request. For a second payer
    that had the claim in time: that its filing limit is over, and until when its answer can be asked for."""
    from .states import day
    payer, ended = late.get("payer") or "the payer", late["ended"]
    if late.get("had_it"):
        whose = "The usual" if late.get("guess") else codes.whose(payer)[:1].upper() + codes.whose(payer)[1:]
        return (f"{whose} filing limit ended on {day(ended)}, but the claim was sent to {payer} before that: its answer can still be asked for "
                f"until {day(late['date'])}.")
    return (f"The usual limit{_TO.get(process or late.get('of') or '', '')} ended on {day(ended)}. Nobody has confirmed {codes.whose(payer)} own, so it may still be "
            "taken: do it now.")
