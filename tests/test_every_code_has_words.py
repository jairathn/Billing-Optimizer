"""
Every reason and remark code a remittance carries is shown with what it means, and a payer that lacks a paper is sent that paper.

About 25 open pages showed a bare code (30 Dec 2026: "N465; N710; N929" of a refusal that asked for therapy notes, notes and photos). And a payer that had
got the wrong paper, or an incomplete one (reasons 250 and 251), was to be sent an appeal, where the reasons 252 and 226 beside them had the paper sent.

The meanings are the official lists' (https://x12.org/codes), shortened. Invented claims and amounts only.
"""
from __future__ import annotations

import ast
import importlib
import inspect
import re
from pathlib import Path

import pytest

from remitwatch import answer_steps, codes, states
from remitwatch.detect import Detector
from tests.test_expected_amounts import World, usual, who
from tests.review3.r3helpers import clm, sv
from tests.test_step_by_answer import HOSTS, MED, F, charge, dd, later, ledger, load, refused, store, told           # noqa: F401  (store, ledger: fixtures)

TABLE = re.compile(r"^(?:[A-Z_]*_)?([CR]ARC)S?\b.*=", re.M)
RULES = sorted(p.stem for p in Path(codes.__file__).parent.glob("*.py") if TABLE.search(p.read_text()))
NO_SUCH_REASON = {"M15"}            # (a remark some payers print as a reason)


def _tables() -> dict[str, list[str]]:
    out = {}
    for node in ast.parse(inspect.getsource(codes)).body:
        if isinstance(node, ast.AnnAssign) and getattr(node.target, "id", "") in ("CARC", "RARC"):
            out[node.target.id] = [k.value for k in node.value.keys]
    return out


def _read(value) -> set[str]:
    """The codes a rule's table holds: its members, or those of each of its kinds."""
    kinds = list(value.values()) if isinstance(value, dict) else [v[1] for v in value if isinstance(v, tuple)]
    if kinds and all(isinstance(v, (set, frozenset)) for v in kinds):
        return set().union(*kinds)
    return {v for v in value if isinstance(v, str)}


def test_no_code_is_in_its_table_twice():
    """A second entry silently replaces the first one's words."""
    for name, keys in _tables().items():
        assert len(keys) == len(set(keys)), (name, sorted({k for k in keys if keys.count(k) > 1}))


@pytest.mark.parametrize("module", RULES)
def test_every_code_a_rule_reads_has_words(module):
    """A page that rests on a code says what the code means."""
    m, bare = importlib.import_module(f"remitwatch.{module}"), {}
    for name, value in vars(m).items():
        table = {"CARC": codes.CARC, "RARC": codes.RARC}.get((TABLE.match(name + " =") or [None, None])[1])
        if table is not None and isinstance(value, (set, frozenset, tuple, list, dict)):
            lost = _read(value) - set(table) - NO_SUCH_REASON - {""}
            if lost:
                bare[name] = sorted(lost)
    assert not bare, bare


# a paper the payer has not got ------------------------------------------------------------------------------------------------------
NOTE = "the visit note of Mar 2, 2026"


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("carc,rarc,papers,why", [
    ("252", "", NOTE, "it asked for a document and pays nothing until it comes (CO-252)."),
    ("252", "N710,N929", f"{NOTE}, with the photos", "it asked for the notes and the photos and pays nothing until they come (CO-252 with N710 and N929)."),
    ("250", "", NOTE, "it got the wrong paper, and it pays nothing until the right one comes (CO-250)."),
    ("251", "", NOTE, "the paper it got was incomplete, and it pays nothing until the right one comes (CO-251)."),
    ("163", "", NOTE, "the paper this claim names never reached it, and it pays nothing until the right one comes (CO-163)."),
    ("251", "N237", NOTE, "it asked for the complete medical record and pays nothing until it comes (CO-251 with N237)."),
    ("16", "N26", "an itemized bill", "it asked for the itemized bill and pays nothing until it comes (CO-16 with N26)."),
    ("252", "M23", "the supplier's invoice", "it asked for the invoice and pays nothing until it comes (CO-252 with M23)."),
    ("252", "M23,N710", f"{NOTE} and the supplier's invoice", "it asked for the invoice and the notes and pays nothing until they come (CO-252 with M23 and N710)."),
], ids=lambda x: x if len(str(x)) < 12 else "")
def test_the_paper_a_payer_lacks_is_what_it_is_sent(store, ledger, tmp_path, host, carc, rarc, papers, why):     # noqa: F811
    refused(store, "99214", carc, rarc, signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit")
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="99214", amount=210), later()])
    step = told(store, ledger, tmp_path, host, dd(60))["next_step"]
    assert step["action"] == f"Send Humana {papers} by Sep 18, 2026: {why}"
    assert any("It is not a corrected claim" in s for s in step["steps"])


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("carc,why", [("250", "it got the wrong paper (CO-250)."), ("252", "it asked for a document (CO-252).")])
def test_medicare_gets_the_paper_with_a_redetermination(store, ledger, tmp_path, host, carc, why):               # noqa: F811
    refused(store, "99214", carc, payer=MED, signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit")
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="99214", amount=210), later()])
    action = told(store, ledger, tmp_path, host, dd(60))["next_step"]["action"]
    assert action.startswith("Send ") and " with a redetermination by " in action and action.endswith(why), action


@pytest.mark.parametrize("kind", ["file", "compact"])
@pytest.mark.parametrize("carc", sorted(codes.PAPER_CARCS))
def test_a_refusal_for_want_of_a_paper_is_one_kind_of_item(tmp_path, kind, carc):
    """Reason 163 read as 'denied for another reason', to be looked at; the other four as what they are."""
    w = World(tmp_path, kind)
    w.remit(usual("99214", "210.00", "130.00", 1), "20260301")
    w.remit([clm("AB12CDEF3C001", "1", "210.00", "0.00", sv("99214", "210.00", "0.00", 1, f"CAS*CO*{carc}*210.00~", "20260310"), who=who(900), payer_ctl="PQ1", dos="20260310")],
            "20260402")
    det = w.run("r1", "2026-05-20")
    assert isinstance(det, Detector)
    (f,) = [r for r in w.rows("COALESCE(stale, 0) = 0") if (r["patient_control_number"] or "").startswith("AB12CDEF3")]
    assert (f["signal"], f["actionable"], f["work_state"], f["shortfall_cents"]) == ("DENIED_MISSING_INFO", "correct_and_resubmit", "work_now", 13000)


@pytest.mark.parametrize("group", ["PR", "CO"])
@pytest.mark.parametrize("carc", sorted(codes.PAPER_CARCS))
def test_a_paper_asked_for_under_the_patients_group_asks_all_the_same(group, carc):
    """The insurer's own remark says which paper it wants: the service is not the patient's to pay."""
    x = {"adj": [[group, carc, 21000]], "cadj": [], "rmk": ["N710"], "crmk": [], "paid": 0}
    assert states.asks_for_paper([carc], ["N710"]) and states.asks_only(x) and not states.put_on_patient(x)
    assert not states.asks_for_paper([carc, "1"], ["N710"]) and not states.asks_for_paper(["96"], ["N710"])


def test_the_words_of_a_paper_are_kept_where_the_steps_read_them():
    assert set(answer_steps.CLAIM_PAPERS) <= answer_steps.DOCUMENT_RARCS and set(answer_steps.PAPER_SAID) <= codes.PAPER_CARCS
