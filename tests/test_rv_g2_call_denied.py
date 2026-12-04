"""Catch-up review G-2: the route card offers the second level once the payer turned down the first appeal. routes._first_level
read only the old Log what happened words ("The payer said no: ...") as that no. The call form (features.js xpOutcome) writes
"Call or portal check: denied (<code>). <what was said>" for the same answer, so the card kept offering the first-level appeal
the payer had upheld; and its "in process" answer (status Started again, "Call or portal check: in process. ...") was read as
a new Sent, so a later no turned down a status call, not the appeal.

Invented data only (the builders of tests/test_routes.py and tests/test_states.py). The card is built on the server's store
and on Vercel's dashboard copy alike (routes.card on the copy the page reads).
"""
from __future__ import annotations

import pytest

from tests.test_routes import _env, card, store, world  # noqa: F401  (fixtures)
from tests.test_states import event

SENT = "Sent a first appeal by Fax: the visit note and the denial"


def _call_form_note(answer: str, code: str = "", ref: str = "", said: str = "") -> str:
    """The note features.js xpOutcome saves for a call answer other than Paid (In process: status Started; the others: In
    progress)."""
    words = {"in_process": "in process", "denied": "denied", "no_claim": "no claim on file: fix it and send it again",
             "records": "the payer needs records: appeal with the visit note", "wrong_payer": "wrong payer: bill the right payer"}[answer]
    told = ". ".join(x for x in (("Reference " + ref) if ref else "", said) if x)
    if answer == "in_process":
        return "Call or portal check: in process. " + told
    return "Call or portal check: " + words + (f" ({code})" if code else "") + (". " + told if told else "")


def _commercial(store):
    world(store, payer="UNITEDHEALTHCARE", payer_group="UnitedHealthcare", payer_kind="commercial", status="in_progress")


@pytest.mark.parametrize("note", [
    "The payer said no: upheld",                                                     # the words before the call form (control)
    _call_form_note("denied", code="CO-50", ref="R-1", said="upheld on review"),     # the call form's Denied
    _call_form_note("denied", code="CO-50"),                                         # a code and nothing else
], ids=["old-words", "call-form", "call-form-code-only"])
@pytest.mark.parametrize("sent", [SENT, None], ids=["sent-by-card", "sent-marked-by-hand"])
def test_a_first_appeal_the_payer_upheld_on_a_call_goes_to_the_second_level(store, note, sent):
    _commercial(store)
    event(store, "F1", "manual", at="2026-04-01T10:00:00", frm="open", to="appealed", note=sent)
    event(store, "F1", "manual", at="2026-04-20T10:00:00", frm="appealed", to="in_progress", note=note)
    c, _ = card(store)
    assert c["request"] == "second_level_appeal", (c["request"], c.get("request_label"))


def test_a_call_that_found_the_appeal_in_process_keeps_the_appeal_as_what_was_sent(store):
    """Sent the first appeal April 1; a call April 10 found it in process (Started again); a call April 20 heard it upheld.
    The no is to the appeal: the second level (before: the in-process call stood as the Sent, and its no turned down a
    status call, so the card offered the first appeal again)."""
    _commercial(store)
    event(store, "F1", "manual", at="2026-04-01T10:00:00", frm="open", to="appealed", note=SENT)
    event(store, "F1", "manual", at="2026-04-10T10:00:00", frm="appealed", to="appealed",
          note=_call_form_note("in_process", ref="R-0", said="under review"))
    event(store, "F1", "manual", at="2026-04-20T10:00:00", frm="appealed", to="in_progress",
          note=_call_form_note("denied", code="CO-50", said="upheld"))
    c, _ = card(store)
    assert c["request"] == "second_level_appeal", (c["request"], c.get("request_label"))


@pytest.mark.parametrize("answer", ["no_claim", "records", "wrong_payer"])
def test_a_call_answer_that_is_no_denial_of_the_appeal_offers_no_second_level(store, answer):
    """A call that heard the payer has no claim, needs records, or is the wrong payer is no denial of the appeal: the card
    does not move to the second level."""
    _commercial(store)
    event(store, "F1", "manual", at="2026-04-01T10:00:00", frm="open", to="appealed", note=SENT)
    event(store, "F1", "manual", at="2026-04-20T10:00:00", frm="appealed", to="in_progress", note=_call_form_note(answer, said="told"))
    c, _ = card(store)
    assert c["request"] != "second_level_appeal", (answer, c["request"])


def test_a_denied_status_call_with_no_appeal_sent_keeps_the_first_appeal(store):
    """No appeal went out: a call that found the claim in process, then a call that heard it denied. The payer's no is to the
    claim, not to an appeal: the card offers the first appeal, not the second level."""
    _commercial(store)
    event(store, "F1", "manual", at="2026-04-10T10:00:00", frm="open", to="appealed",
          note=_call_form_note("in_process", ref="R-0", said="processing"))
    event(store, "F1", "manual", at="2026-04-20T10:00:00", frm="appealed", to="in_progress",
          note=_call_form_note("denied", code="CO-50"))
    c, _ = card(store)
    assert c["request"] != "second_level_appeal", c["request"]
