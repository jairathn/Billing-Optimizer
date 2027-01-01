"""
The flags on the work lists and the chance a piece of work gets paid, in one place (the owner's orders of 8 Dec 2026).

A flag marks an item a biller with ten minutes a day should not spend them on first, in words on every row that lists it:

  SKIN SUB          the item's service family is skin substitutes (states.service_family): payers often leave them unpaid
                    and some of their claims are under payer audit;
  77600 RADIATION   a radiation item about code 77600: UnitedHealthcare does not pay it (its words say so on UHC's items);
  RADIATION         any other radiation item: the owner counts radiation as money that seldom comes back;
  BILL THE PATIENT  the run put it in Work now under a bill-the-patient rule (states.BILL_PATIENT_RULES) for a patient
                    who may be billed (never a Medicaid member's missing referral, nor a Medicaid plan's own patient
                    share), and it is still in Work now as the lists read it.

A flagged item stays listed, in Work now and in every count and figure ("It doesn't mean they leave forever", the owner):
it comes after every unflagged item in Today's plan and the default order; a list can hide it, or show one kind alone (the
`flag` filter, like owner=out|only); its row offers the one press that takes it off the list, a person's decision through
the actions the app already has (actions.apply_status): Let go with the flag's reason, or Billed the patient. Money the
practice owes back or must post is never flagged as not worth the time (states.skin_owed: it is never let go by a press).

The default order, "Most likely to win": certain wins first (money already received: CERTAIN_RULES), then the payer's
recovery rate for the item's pattern as the run writes it (findings.recovery_rate, with recovery_basis) weighed by the
number of past cases it rests on (findings.recovery_n): the low end of its 90% Wilson interval, so 2 paid of 2 never
outranks 95 of 100; then the item's dollars; then the day its work must be done by. An item with no rate on record (a kind
no denial history speaks for: a short payment, a claim the payer never answered, a second payer never billed) ranks as an
even chance on as little evidence as a rate on record needs (PRIOR_LOW: the low end for 5 of 10, about 27%), so it comes
after work with a strong record and before work that is seldom paid (0 of 30 is never ranked above a chance not known).
An item with nothing to win (money owed back, a posting, nothing at stake) comes last. Flagged items come after every
unflagged item.

The run decides the flags (run_flags, stored in findings.item_flags); every page, route and tool reads them from here:
the lists' SQL (has_sql, filter_sql, likely_group_sql, likely_score_sql), the API's rows (item_flags, flag_action,
likelihood) and so Ask. Labels, words and an order only: no state, closure, amount or figure reads them.
"""
from __future__ import annotations

import math
import re
from typing import Any

from .on_patient import REFERRALS
from .states import BILL_PATIENT_RULES, BILLED_PATIENT, SKIN_OWE_RULES, SKIN_OWED_SIGNALS

SKIN, R77600, RAD, BILL = "skin_sub", "radiation_77600", "radiation", "bill_patient"

# The table every page, route and tool reads. Each flag: a short label in capitals, one plain sentence for its hover and the
# item's panel, and the one press that takes it off the list (ACTIONS) with the reason a Let go keeps in the item's history.
FLAGS: tuple[dict, ...] = (
    {"key": SKIN, "label": "SKIN SUB", "action": "let_go",
     "words": ("Skin substitute: payers often leave these unpaid and some of these claims are under payer audit, so it stays "
               "listed but is seldom worth a biller's time."),
     "note": "Not pursued: skin substitute, often unpaid or under payer audit"},
    {"key": R77600, "label": "77600 RADIATION", "action": "let_go",
     "words": ("Radiation code 77600, which the owner counts as money that seldom comes back, so it stays listed but is "
               "seldom worth a biller's time."),
     "uhc_words": "UnitedHealthcare does not pay 77600 (the owner, Dec 8, 2026), so it stays listed but is not worth a biller's time.",
     "note": "Not pursued: 77600 radiation, seldom paid", "uhc_note": "Not pursued: UHC does not pay 77600"},
    {"key": RAD, "label": "RADIATION", "action": "let_go",
     "words": ("Radiation, which the owner counts as money that seldom comes back, so it stays listed but is seldom worth a "
               "biller's time."),
     "note": "Not pursued: radiation, seldom paid"},
    {"key": BILL, "label": "BILL THE PATIENT", "action": "billed_patient",
     "words": ("The payer put this on the patient, so the work is a bill to the patient in EMA, not the payer: press Billed "
               "the patient once it is sent.")},
)
KEYS = tuple(f["key"] for f in FLAGS)
BY_KEY = {f["key"]: f for f in FLAGS}
LABELS = {f["key"]: f["label"] for f in FLAGS}
# the `flag` filter: hide every flagged item ('out'), only flagged items ('only'), or one kind of flag alone
FILTERS = ("out", "only") + KEYS
FILTER_WORDS = {"": "Flags shown", "out": "Hide flagged", "only": "Only flagged", **{f["key"]: f"Only {f['label']}" for f in FLAGS}}
REFUSED = "Unknown flag filter: use out, only, " + ", ".join(KEYS[:-1]) + " or " + KEYS[-1] + "."
FILTER_MAX = 40                     # a filter longer than every name is refused unread
# the one press each flag offers (a person's status, actions.apply_status, through the panel's own route): Let go with the
# flag's reason as its note, or Billed the patient (the owner's decision 2: the item waits for the patient's payment in EMA)
ACTIONS = {"let_go": {"status": "dismissed", "button": "Let go", "said": "Let go"},
           "billed_patient": {"status": "appealed", "button": "Billed the patient", "said": "Billed the patient", "note": BILLED_PATIENT}}
# an item with two flags (a skin substitute the payer put on the patient) offers the bill: the patient owes it
ACTION_ORDER = (BILL, SKIN, R77600, RAD)
# a radiation code the owner named (8 Dec 2026)
CODE_77600 = "77600"
# the payer groups whose words say "UnitedHealthcare does not pay 77600": the groups codes.payer_group_kind gives
# UnitedHealthcare's plans (UnitedHealthcare, UHC Medicare Advantage, UnitedHealthcare Medicaid, Optum (UHC), ...)
_UHC = re.compile(r"^(?:UnitedHealthcare|UHC)\b|\(UHC\)$")
_CODE = re.compile(r"^(?:HC:)?([A-Z0-9]{5})(?:[\s:\-,/]+[A-Z0-9]{2})*$")      # codes._SKIN_CODE: a code as the label reads it


def is_uhc(payer_group: Any) -> bool:
    """Whether a payer group is UnitedHealthcare's, as codes.payer_group_kind names its plans."""
    return bool(_UHC.search(str(payer_group or "").strip()))


def _base(code: Any) -> str:
    """A code as the Skin substitute label reads it: any case, spaces around it, an HC: prefix and modifiers dropped."""
    s = str(code or "").strip().upper()
    m = _CODE.match(s)
    return m.group(1) if m else s


def _owed(item: dict) -> bool:
    """Money the practice owes back or must post (states.skin_owed): never flagged as not worth the time."""
    return ((item.get("state_rule") or "") in SKIN_OWE_RULES or (item.get("signal") or "") in SKIN_OWED_SIGNALS
            or (item.get("category") or "") == "refund")


def code_flag(item: dict) -> str | None:
    """The flag an item's codes give, by the service family's own rule (states.service_family): SKIN SUB for a skin
    substitute; 77600 RADIATION for a radiation item any code of which (the codes the label reads) is 77600; RADIATION for
    any other radiation item; None otherwise."""
    from .states import _skin_label_codes, service_family
    fam = service_family(item)
    if fam == "skin_substitute":
        return SKIN
    if fam == "radiation":
        return R77600 if any(_base(c) == CODE_77600 for c in _skin_label_codes(item)) else RAD
    return None


def run_flags(item: dict, st: dict | None = None) -> str:
    """The flags the run stores on an item (findings.item_flags): its code's flag unless its work is money owed back or a
    posting, and BILL THE PATIENT where the run put it in Work now under a bill-the-patient rule for a patient who may be
    billed (states._decide's put marks bills_patient). Comma separated in the table's order, '' for none."""
    it = dict(item, state_rule=st.get("rule")) if st else item
    keys = []
    k = code_flag(it)
    if k and not _owed(it):
        keys.append(k)
    if st and st.get("work_state") == "work_now" and st.get("rule") in BILL_PATIENT_RULES and st.get("bills_patient"):
        keys.append(BILL)
    return ",".join(x for x in KEYS if x in keys)


def _line_code(row: dict) -> str:
    """The item's own code from its row alone (as _derived_sql reads it): billed, else original, else paid code."""
    s = str(row.get("billed_code") or row.get("original_procedure_code") or row.get("procedure_code") or "")
    return s.strip(" ").upper().replace("HC:", "")[:5]


def _derived(row: dict) -> list[str]:
    """The flags of a row saved before the run stored them (item_flags NULL), from what it stored then: its service family
    (77600 by its own code), and a bill-the-patient rule for a plan that is not Medicaid and a reason that is not a missing
    referral (only the run can tell a Medicaid member's referral: it waits for the next analysis). As _derived_sql."""
    keys = []
    if not _owed(row):
        fam = row.get("service_family")
        if fam == "skin_substitute":
            keys.append(SKIN)
        elif fam == "radiation":
            keys.append(R77600 if _line_code(row) == CODE_77600 else RAD)
    if ((row.get("state_rule") or "") in BILL_PATIENT_RULES and (row.get("payer_kind") or "") != "medicaid"
            and str(row.get("carc") or "") not in REFERRALS):
        keys.append(BILL)
    return keys


def keys_of(row: dict) -> list[str]:
    """An item's flags as a list reads it (has_sql's rule): the ones the run stored (or, for a row saved before, the
    derived ones), BILL THE PATIENT only while the item is in Work now as the lists read its state (row['work_state']: a
    person's newer status decides, as api._state_expr)."""
    stored = row.get("item_flags")
    keys = [k for k in str(stored).split(",") if k in BY_KEY] if stored is not None else _derived(row)
    if BILL in keys and row.get("work_state") != "work_now":
        keys.remove(BILL)
    return [k for k in KEYS if k in keys]


def words_of(key: str, row: dict) -> str:
    f = BY_KEY[key]
    return f["uhc_words"] if key == R77600 and is_uhc(row.get("payer_group")) else f["words"]


def item_flags(row: dict) -> list[dict]:
    """The red boxes an item carries: [{key, label, words}] in the table's order."""
    return [{"key": k, "label": LABELS[k], "words": words_of(k, row)} for k in keys_of(row)]


def flag_action(row: dict, keys: list[str] | None = None) -> dict | None:
    """The one press that takes a flagged item off the list, or None for an item with no flag: {flag, kind, status, note,
    button, said, title}. Let go with the flag's reason (its note), or Billed the patient. Recorded as any person's status
    (POST /api/findings/{id}/status with this status and note): who pressed it and when, in the item's history, never
    overwritten by a run, undone from the panel as any status is."""
    keys = keys_of(row) if keys is None else keys
    key = next((k for k in ACTION_ORDER if k in keys), None)
    if key is None:
        return None
    f = BY_KEY[key]
    a = ACTIONS[f["action"]]
    note = a.get("note") or (f["uhc_note"] if key == R77600 and is_uhc(row.get("payer_group")) else f["note"])
    title = (f"Takes it off the list as let go by you, with the reason: {note}." if f["action"] == "let_go" else
             "Takes it off Work now: it waits for the patient's payment in EMA, as Billed the patient in its panel does.")
    return {"flag": key, "kind": f["action"], "status": a["status"], "note": note, "button": a["button"], "said": a["said"],
            "title": title}


# ------------------------------------------------------------------------------------------------------------ the SQL
def _col(cols: set[str], name: str) -> str:
    return name if name in cols else "NULL"


def _owed_sql(cols: set[str]) -> str:
    rules = ",".join(f"'{r}'" for r in sorted(SKIN_OWE_RULES))
    sigs = ",".join(f"'{s}'" for s in sorted(SKIN_OWED_SIGNALS))
    return (f"(COALESCE({_col(cols, 'state_rule')},'') IN ({rules}) OR COALESCE({_col(cols, 'signal')},'') IN ({sigs}) "
            f"OR COALESCE({_col(cols, 'category')},'') = 'refund')")


def _derived_sql(key: str, cols: set[str]) -> str:
    """_derived's rule as SQL over one findings row."""
    fam = f"COALESCE({_col(cols, 'service_family')},'')"
    code = (f"substr(REPLACE(UPPER(TRIM(COALESCE(NULLIF({_col(cols, 'billed_code')},''), NULLIF({_col(cols, 'original_procedure_code')},''), "
            f"{_col(cols, 'procedure_code')}, ''))), 'HC:', ''), 1, 5) = '{CODE_77600}'")
    owed = _owed_sql(cols)
    if key == SKIN:
        return f"({fam} = 'skin_substitute' AND NOT {owed})"
    if key == R77600:
        return f"({fam} = 'radiation' AND {code} AND NOT {owed})"
    if key == RAD:
        return f"({fam} = 'radiation' AND NOT ({code}) AND NOT {owed})"
    rules = ",".join(f"'{r}'" for r in sorted(BILL_PATIENT_RULES))
    referrals = ",".join(f"'{r}'" for r in sorted(REFERRALS))
    return (f"(COALESCE({_col(cols, 'state_rule')},'') IN ({rules}) AND COALESCE({_col(cols, 'payer_kind')},'') <> 'medicaid' "
            f"AND COALESCE({_col(cols, 'carc')},'') NOT IN ({referrals}))")


def has_sql(key: str, cols: set[str], state_expr: str) -> str:
    """'This item carries this flag' as SQL over findings (keys_of's rule): the run's stored flags, a row saved before them
    derived (_derived_sql), BILL THE PATIENT only while the item's state as the lists read it (`state_expr`,
    api._state_expr) is Work now."""
    if key not in BY_KEY:
        raise ValueError(key)
    derived = _derived_sql(key, cols)
    base = (f"(CASE WHEN item_flags IS NULL THEN {derived} ELSE instr(',' || item_flags || ',', ',{key},') > 0 END)"
            if "item_flags" in cols else derived)
    # (a state the lists cannot read, NULL, is not Work now: every row is in exactly one of 'out' and 'only')
    return f"({base} AND COALESCE({state_expr},'') = 'work_now')" if key == BILL else base


def any_sql(cols: set[str], state_expr: str) -> str:
    """'This item carries a flag' as SQL."""
    return "(" + " OR ".join(has_sql(k, cols, state_expr) for k in KEYS) + ")"


def filter_names(value: Any) -> str:
    """A `flag` filter checked: '' (show all), 'out', 'only' or one flag's key; anything else raises ValueError (the API
    says REFUSED, never the value back)."""
    if value is None:
        return ""
    v = str(value)
    if len(v) > FILTER_MAX:
        raise ValueError("flag")
    v = v.strip()
    if v and v not in FILTERS:
        raise ValueError("flag")
    return v


def filter_sql(value: Any, cols: set[str], state_expr: str) -> str | None:
    """The `flag` filter as one condition, or None for none: 'out' leaves every flagged item out, 'only' keeps nothing
    else, a flag's key keeps that kind alone."""
    v = filter_names(value)
    if not v:
        return None
    if v == "out":
        return f"NOT {any_sql(cols, state_expr)}"
    if v == "only":
        return any_sql(cols, state_expr)
    return has_sql(v, cols, state_expr)


# ------------------------------------------------------------------------------------------------ the chance of a win
# money already received, its work a posting or a mark: certain (the routes and the states that say so: a remittance EMA
# never posted, a second payer that paid what a person billed it)
CERTAIN_RULES = {"post_payment": "The payer paid this and EMA has not posted it: the money is in, so posting it in EMA is all that is left",
                 "person_billed_paid": "The second payer paid what was billed: the money is in, so marking it Paid is all that is left"}
# the words fit the Worklist's amount cell whole at every width (tests/flags_browser.js worklist_chance_whole)
CERTAIN_WORDS = "Money received"
Z90 = 1.6449                # the low end of a 90% interval
FLOOR_CASES = 10            # a rate on record rests on this many past cases at least (selfcheck.RATE_MIN_CASES)
SQL_FUNCTION = "rw_wilson"  # the Wilson bound as an SQL function on the dashboard's connections (register)


def wilson_low(rate: Any, n: Any) -> float | None:
    """The low end of the 90% Wilson interval of a share `rate` seen over `n` past cases (0 to 1); None without both. Two
    paid of two gives about 0.42, 95 of 100 about 0.90: a high rate on many claims ranks above a high rate on few."""
    if rate is None or n is None:
        return None
    try:
        p, k = min(max(float(rate), 0.0), 1.0), float(n)
    except (TypeError, ValueError):
        return None
    if k <= 0:
        return 0.0
    z2 = Z90 * Z90
    centre = p + z2 / (2 * k)
    margin = Z90 * math.sqrt(p * (1 - p) / k + z2 / (4 * k * k))
    return max(0.0, min(1.0, (centre - margin) / (1 + z2 / k)))


# a chance not known (no rate on record, money at stake): an even chance on as little evidence as a rate on record needs
PRIOR_RATE = 0.5
PRIOR_LOW = round(wilson_low(PRIOR_RATE, FLOOR_CASES), 4)


def register(conn) -> Any:
    """The Wilson bound as an SQL function (rw_wilson(rate, n)) on a connection the lists order by; returns it."""
    conn.create_function(SQL_FUNCTION, 2, wilson_low, deterministic=True)
    return conn


def _group(rule: Any, rate: Any, n: Any) -> int:
    if (rule or "") in CERTAIN_RULES:
        return 0
    if rate is not None and ((n or 0) > 0 or (n is None and float(rate) > 0)):
        return 1
    return 2


def likely_group_sql(cols: set[str]) -> str:
    """0 for a certain win, 1 for a rate on record (a share and the past cases it rests on; a row saved before the run
    counted them keeps a share above nothing), 2 for no rate on record (likelihood's groups)."""
    rule, rate, n = f"COALESCE({_col(cols, 'state_rule')},'')", _col(cols, "recovery_rate"), _col(cols, "recovery_n")
    certain = ",".join(f"'{r}'" for r in sorted(CERTAIN_RULES))
    return (f"(CASE WHEN {rule} IN ({certain}) THEN 0 WHEN {rate} IS NOT NULL AND (COALESCE({n},0) > 0 OR ({n} IS NULL AND {rate} > 0)) "
            f"THEN 1 ELSE 2 END)")


def likely_score_sql(cols: set[str]) -> str:
    """The likelihood the lists rank by: 1 for a certain win (no Wilson bound reaches it), the Wilson bound for a rate on
    record (its past cases, or FLOOR_CASES for a row saved before the run counted them), PRIOR_LOW for a chance not known
    with money at stake, 0 for nothing to win. Needs register()."""
    rate, n, cents = _col(cols, "recovery_rate"), _col(cols, "recovery_n"), _col(cols, "shortfall_cents")
    g = likely_group_sql(cols)
    return (f"(CASE WHEN {g} = 0 THEN 1.0 WHEN {g} = 1 THEN {SQL_FUNCTION}({rate}, COALESCE({n}, {FLOOR_CASES})) "
            f"WHEN {rate} IS NULL AND COALESCE({cents}, 0) > 0 THEN {PRIOR_LOW} ELSE 0.0 END)")


def paid_words(rate: Any) -> str:
    """A share in words a biller reads at a glance: "Paid 9 times in 10" (short enough for the Worklist's amount cell)."""
    r = float(rate)
    if r >= 0.95:
        return "Nearly always paid"
    if r <= 0:
        return "Not paid so far"
    k = int(r * 10 + 0.5)
    if k < 1:
        return "Seldom paid"
    return f"Paid {k} time{'' if k == 1 else 's'} in 10"


def likelihood(row: dict) -> dict:
    """An item's chance in words, with its basis for the hover: {group, words, basis, low}. group: 0 a certain win, 1 a
    rate on record, 2 none (likely_group_sql); low: the Wilson bound a rate on record is ranked by."""
    rule, rate, n = row.get("state_rule"), row.get("recovery_rate"), row.get("recovery_n")
    g = _group(rule, rate, n)
    if g == 0:
        return {"group": 0, "words": CERTAIN_WORDS, "basis": CERTAIN_RULES[rule] + ".", "low": 1.0}
    basis = str(row.get("recovery_basis") or "").strip().rstrip(".")
    if g == 1:
        cases = int(n) if n is not None else FLOOR_CASES
        low = wilson_low(rate, cases) or 0.0
        more = (f"Ranked by the low end of its likely range, {low:.0%}, from {cases:,} past cases" if n is not None else
                f"Ranked by the low end of its likely range, {low:.0%}, as if from {cases} past cases until the next analysis counts them")
        return {"group": 1, "words": paid_words(rate), "basis": (f"{basis}. " if basis else "") + more + ".", "low": round(low, 4)}
    said = (f"{basis}. " if basis else "No record of how often this kind of work is paid. ")
    if rate is None and int(row.get("shortfall_cents") or 0) > 0:
        return {"group": 2, "words": "Chance not known", "low": PRIOR_LOW,
                "basis": said + (f"Ranked as an even chance on little evidence, the low end of its likely range {PRIOR_LOW:.0%}: after "
                                 "work with a strong record, before work that is seldom paid; then by its dollars.")}
    words = "Nothing to win" if rate is not None and float(rate) <= 0 else "Chance not known"
    return {"group": 2, "words": words, "low": 0.0, "basis": said + "Ranked after every item with money to win."}
