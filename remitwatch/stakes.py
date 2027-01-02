"""
What is really at stake on an item, what the payer's answer really says, and whose question it is (guard JLM: the
item-by-item review of December 2026, wave 2a's clusters of nothing at stake, coding read right, answers the app misses
and the owner's own questions). The owner (1 and 2 Dec 2026): leave items saying they need to be worked only if they
actually need to be worked; no money left on the table; nothing leaves the lists in secret.

Rules only: nothing here reads text it cannot classify, and nothing closes on EMA's claim status alone.

Detection (remitwatch.detect calls these at fixed points of its line rules):
- a code change is a code the payer adjudicated instead of the billed one, never a second payer's echo of the first
  payer's lines, a write-down or the patient's share reported as a line of another line's service, or a bundling answer
  reported under the procedure's code (that last one is the visit's bundling denial, under the id it had) (K3);
- CO-B20 on a procedure says another provider was paid for it: never a bundling denial (K7);
- a visit with no modifier, denied as bundled, after the same clinician's 10- or 90-day procedure and with no procedure
  that day is a post-op visit inside the global period (K9);
- a payer's routine 50% cut of an E/M with 25 beside a minor procedure is one question for the owner a year (K14);
- an authorization or coverage denial that makes up the shortfall of a line allowed at nearly nothing is that denial,
  never a rate shortfall (K17); CO-16 N657 on an E/M with 24 or 57 is a modifier question, never a level denial (K19);
  $0 allowed with the whole charge written down on an HMO product is a contract question for the owner (K20);
- an enrollment or credentialing denial is the owner's question, under DENIED_ENROLLMENT with the id it had (N, C23);
- the wait before a claim is 'not answered' is at least the time the payer's checks with no 835 take to reach EMA (C15).

States (states._decide calls decide() after a person's own status, the payment proofs and guard A's settled rules, so a
person's decision and a payment always come first):
- the global service answered a part of it billed again (C18, K7): done, the global's 835 line as proof;
- the whole service billed again as both its parts on other claims (C18 the other way, sweep 3): done, each part's 837
  as proof, each part followed on its own claim; never while an answer of the whole service still holds money;
- a post-op visit whose resend with modifier 24 was denied again (K9): done, included in the global period;
- a timely-filing denial of a claim first sent after the payer's limit (O): expired, lost to timely filing;
- a line of a claim id many patients share that no bill of the practice carries (T): can't check;
- an EMA denial for authorization with no authorization number on any claim sent (C16): can't check;
- EMA's Ready for Posting on a claim nobody answered (C25): the answer came; it waits for EMA's posting, then 'post it';
- nothing at stake: a line charged under the owner's floor with no amount any rate gives it, or a code-change item with
  nothing short (C, C14): accepted, the reason in the decision log and counted on the Results page.
"""
from __future__ import annotations

import json
import re
import sqlite3
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any, Container

from . import claim_numbers, silence
from .codes import item_payer, whose

# ------------------------------------------------------------------------------------------------ the owner's floor (C)
FLOOR_KEY = "policy:nothing_at_stake_floor"
FLOOR_DEFAULT_CENTS = 0             # the owner's decision (2 Dec 2026): no dollar floor; the owner may set one on the policy page
FLOOR_MAX_CENTS = 10000             # a floor above $100 is a typing slip, never a policy: refused
FLOOR_RULE = "nothing_at_stake"
POST_OP_CODES = {"99024"}      # the post-op visit inside a global period: billed for the record, never paid


def floor_record(conn: sqlite3.Connection) -> dict:
    """The owner's floor as it stands: {'cents', 'by', 'at', 'default' (no change saved yet), 'history'}."""
    try:
        row = conn.execute("SELECT value FROM meta WHERE key=?", (FLOOR_KEY,)).fetchone()
        rec = json.loads(row[0]) if row and row[0] else None
    except (sqlite3.Error, ValueError) as exc:
        from . import runlog
        runlog.caught(exc, "stakes:floor", level="warning")       # unreadable: the default floor holds until the owner sets one
        rec = None
    if not isinstance(rec, dict) or not isinstance(rec.get("cents"), int):
        return {"cents": FLOOR_DEFAULT_CENTS, "by": "", "at": "", "default": True, "history": []}
    hist = [h for h in rec.get("history") or [] if isinstance(h, dict)]
    return {"cents": int(rec["cents"]), "by": str(rec.get("by") or ""), "at": str(rec.get("at") or ""), "default": False,
            "history": hist}


def record_floor(conn: sqlite3.Connection, a: dict) -> bool:
    """actions.apply's 'owner_floor' entry: {'cents', 'actor', 'at'}. Every change is kept with who and when; the newest
    by its own time decides, so a replay, or an older entry read after a newer one, changes only the history."""
    cents = a.get("cents")
    if not isinstance(cents, int) or isinstance(cents, bool) or not 0 <= cents <= FLOOR_MAX_CENTS:
        return True                 # nothing a later run could do with it either
    conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
    rec = floor_record(conn)
    hist = list(rec["history"])
    at = str(a.get("at") or datetime.now(timezone.utc).isoformat(timespec="seconds"))[:40]
    entry = {"cents": cents, "by": str(a.get("actor") or "")[:80], "at": at}
    if entry not in hist:
        hist.append(entry)
    hist = sorted(hist, key=lambda h: str(h.get("at") or ""))
    top = hist[-1]
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                 (FLOOR_KEY, json.dumps({"cents": int(top.get("cents") or 0), "by": top.get("by"), "at": top.get("at"),
                                         "history": hist})))
    return True


def floor_view(conn: sqlite3.Connection, run_at: Any = None) -> dict:
    """The floor for the Write-off policy page: its record, its words, whether the newest analysis has applied it, and
    the items it holds now (accepted by it, counted with their charges: every dollar stays on the record, rule 1)."""
    rec = floor_record(conn)
    pending = bool(rec["history"]) and (not run_at or str(rec["at"]) > str(run_at))
    n, cents = 0, 0
    try:
        if _table(conn, "findings"):
            n, cents = conn.execute("SELECT COUNT(*), COALESCE(SUM(charge_cents), 0) FROM findings WHERE COALESCE(stale, 0) = 0 "
                                    "AND state_rule = ?", (FLOOR_RULE,)).fetchone()
    except sqlite3.Error as exc:
        from . import runlog
        runlog.caught(exc, "stakes:floor_view", level="warning")       # the page shows the floor without its count
    if not rec["cents"]:
        words = ("There is no floor (the owner's decision of 2 Dec 2026): every line with money charged is listed, from $1 of what it "
                 "asks for. Only a line charged $0.00 that no payer's rate gives an amount (a $0 post-op visit) is accepted as "
                 "nothing at stake, with that reason on the item and in its decision log, and counted with every accepted "
                 "item. Set a floor below to accept small token charges as well.")
    else:
        words = (f"A line charged under {_usd(rec['cents'])} that no payer's rate gives an amount (a no-cost supply line charged "
                 "a cent a unit, a $0 post-op visit) is not listed for work: it is accepted as nothing at stake, with that "
                 "reason on the item and in its decision log, and counted with every accepted item.")
    return dict(rec, pending=pending, title="Nothing at stake", items=int(n or 0), charged_cents=int(cents or 0), words=words)


def _floor(fx: dict) -> int:
    v = (fx.get("ctx") or {}).get("stake_floor")
    return int(v) if isinstance(v, int) else FLOOR_DEFAULT_CENTS


# --------------------------------------------------------------------------------------------------------- small helpers
def _usd(cents: Any) -> str:
    return f"${(int(cents or 0)) / 100:,.2f}"


def _day(iso: Any) -> str:
    try:
        d = date.fromisoformat(str(iso)[:10])
    except ValueError:
        return str(iso or "")[:10]
    return f"{d.strftime('%b')} {d.day}, {d.year}"


def _d(iso: Any) -> date | None:
    try:
        return date.fromisoformat(str(iso)[:10]) if iso else None
    except ValueError:
        return None


def _days(a: Any, b: Any) -> int | None:
    da, db = _d(a), _d(b)
    return (db - da).days if da and db else None


def _add(iso: Any, n: int) -> str | None:
    d = _d(iso)
    return (d + timedelta(days=n)).isoformat() if d else None


def _mods(v: Any) -> set[str]:
    if isinstance(v, (list, tuple, set)):
        return {str(x).strip().upper() for x in v if str(x).strip()}
    return {x for x in re.split(r"[^A-Z0-9]+", str(v or "").upper()) if x}


def _rarcs(v: Any) -> set[str]:
    return {x for x in re.split(r"[^A-Z0-9]+", str(v or "").upper()) if x}


def _ev(f: dict) -> dict:
    e = f.get("evidence")
    if isinstance(e, dict):
        return e
    try:
        e = json.loads(e or "{}")
    except (TypeError, ValueError):
        return {}
    return e if isinstance(e, dict) else {}


def _table(conn: sqlite3.Connection, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def _cols(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def _temp(conn: sqlite3.Connection, name: str, cols: list[str], rows: list) -> None:
    conn.execute(f"DROP TABLE IF EXISTS temp.{name}")
    conn.execute(f"CREATE TEMP TABLE {name} ({', '.join(cols)})")
    if rows:
        conn.executemany(f"INSERT OR IGNORE INTO temp.{name} VALUES ({', '.join('?' * len(cols))})", rows)


def _drop(conn: sqlite3.Connection, *names: str) -> None:
    for n in names:
        conn.execute(f"DROP TABLE IF EXISTS temp.{n}")


# ======================================================================================================== detection
WRITE_DOWN = frozenset({"23", "45", "253"})        # the prior payer's impact, a contractual write-down, sequestration
BUNDLE_CARCS = frozenset({"97", "236", "234"})
BUNDLE_RARCS = frozenset({"N19", "M15"})


def code_change_id(orig: str | None, code: str | None) -> str:
    """The id signal the base gives a line answered under another code than the one billed (detect.run_line_rules): a
    level lowered within its family is a downcode (DOWNCODE_SVC06, the HMO question K20 too), any other pair a code change
    (CODE_CHANGED). K3 retires that id, or keeps it on the item it makes, so the item a person worked is the one that
    leaves by the named rule or carries on (JLM follow-up 3)."""
    from .fees import is_downcode
    return "DOWNCODE_SVC06" if is_downcode(orig, code) else "CODE_CHANGED"


def _first_answers(det: Any) -> set[tuple]:
    """(bill, date of service, code) of every line a payer answered as the primary payer (claim status 1 or 19), under the
    code it paid and the code billed: whether the first payer's answer of a service is on file. Built once a run."""
    got = det.__dict__.get("_jlm_first_answers")
    if got is None:
        from .detect import bill_of
        got = set()
        for x in det.lines:
            if x.get("claim_status_code") not in ("1", "19"):
                continue
            key = (bill_of(x.get("patient_control_number")), x.get("service_date"))
            for c in (x.get("procedure_code"), x.get("original_procedure_code")):
                if c:
                    got.add(key + (c,))
        det.__dict__["_jlm_first_answers"] = got
    return got


def code_change(det: Any, l: dict, orig: str, code: str, adj: list, rarcs: list, primary: bool) -> str | None:
    """What a line the payer reports under another code than the one billed really is (K3): None (a code the payer
    adjudicated instead: the usual rules weigh it), 'echo' (a second payer's processing that only repeats the first
    payer's payment or write-down under a mismatched code pair), 'split' (a write-down or the patient's share of a service
    another line of the claim carries, reported as a line of its own), or 'em_bundled' (a visit the payer bundled into the
    procedure and reported under the procedure's code). A line the payer paid anything on is always a real answer.
    A downcode (a level lowered within its family) still owed is never one of these (JLM follow-up 3): a second payer's
    downcode repeats the first payer's only when the first payer's answer of the service is on file (that answer and its
    own item carry the downcode; with none on file the second payer's line is the only answer, and the downcode is listed
    from it), and a downcode answered in $0 pieces is a split only beside a piece that carries the service's money (paid,
    or allowed onto the patient's share: that piece is the downcode's item). The detect hook retires the id the base
    gives the line (code_change_id)."""
    if (l.get("paid_cents") or 0) > 0:
        return None
    from .fees import is_downcode
    down = is_downcode(orig, code)
    reasons = {rc for _g, rc, a in adj if a}
    if not primary and reasons and reasons <= WRITE_DOWN:
        from .detect import bill_of
        key = (bill_of(l.get("patient_control_number")), l.get("service_date"))
        if not down or {key + (orig,), key + (code,)} & _first_answers(det):
            return "echo"
    others = [o for o in det.lines_by_claim.get(l["claim_key"], []) if o["line_key"] != l["line_key"]]
    other_codes = {o.get("procedure_code") for o in others} | {o.get("original_procedure_code") for o in others}
    if code not in other_codes:
        return None
    from .codes import EM_CODES
    if orig in EM_CODES and (reasons & BUNDLE_CARCS or set(rarcs) & BUNDLE_RARCS):
        return "em_bundled"
    payer = {rc for g, rc, a in adj if a and g in ("CO", "PI", "OA")}
    if payer <= WRITE_DOWN:
        if down and not any(code in (o.get("procedure_code"), o.get("original_procedure_code"))
                            and ((o.get("paid_cents") or 0) > 0 or (o.get("allowed_cents") or 0) > 0) for o in others):
            return None             # no other piece carries the service's money: this one is the downcode's own item
        return "split"
    return None


def em_bundle_signal(code: str, mods: set[str], comp_codes: list[str], top: str | None, rarcs: list) -> tuple:
    """The bundling signal of a visit, as detect's own bundling branch names it (K3's 'em_bundled': the payer reported the
    visit under the procedure's code)."""
    from .codes import GLOBAL_DAYS
    globals_ = [GLOBAL_DAYS.get(c) for c in comp_codes]
    if "25" in mods:
        return "EM_BUNDLED_MOD25", "high", "appeal", f"{code}-25 bundled into same-day procedure"
    if "57" in mods:
        if any(g == 90 for g in globals_):
            return "EM_BUNDLED_MOD57_MAJOR", "medium", "appeal", f"{code}-57 bundled; 90-day global procedure same day"
        return "EM_BUNDLED_MOD57_MINOR", "high", "correct_and_resubmit", f"{code}-57 with 0/10-day global procedure: modifier 57 is wrong, use 25"
    if "24" in mods:
        return "EM_BUNDLED_MOD24", "medium", "appeal", f"{code}-24 denied inside a global period"
    if not mods:
        return "EM_BUNDLED_NO_MODIFIER", "high", "correct_and_resubmit", f"{code} billed with a procedure and no modifier 25"
    return "EM_BUNDLED_MOD25", "medium", "appeal", f"{code} ({','.join(sorted(mods))}) bundled"


def emit_em_bundled(det: Any, l: dict, orig: str, code: str, top: str | None, rarc: str | None, rarcs: list) -> None:
    """K3 (d): the payer reported a bundled visit under the procedure's code (17313 billed as 99204-57, CO-97 N19). The
    item is the visit's bundling denial, with the visit's own code and modifiers, under the id the line had (code_change_id:
    CODE_CHANGED, or DOWNCODE_SVC06 for a visit reported under a lower level of its own family): the work a person did on
    it stays with it."""
    # the visit's own modifiers as billed (SVC06), else the ones the payer repeated on the line
    mods = _mods(l.get("original_modifiers")) or _mods(l.get("modifiers_list"))
    view = dict(l, procedure_code=orig, modifiers_list=sorted(mods), original_procedure_code=None)
    comp = sorted({o.get("procedure_code") for o in det.lines_by_claim.get(l["claim_key"], [])
                   if o["line_key"] != l["line_key"] and o.get("procedure_code")} | {code})
    sig, sev, act, title = em_bundle_signal(orig, mods, comp, top, rarcs)
    exp, basis = det.line_expected(view, orig)
    from . import followup
    from .codes import GLOBAL_DAYS
    ev = {"basis": basis, "same_day_codes": comp, "global_days": [GLOBAL_DAYS.get(c) for c in comp], "reported_as": code,
          "billed_code": orig}
    # the patient's surgeries on any bill, that day, the next, and those whose follow-up period covers the day
    around = followup.visit(det, view, mods)
    if around:
        ev[followup.VISIT] = around
        if sig == "EM_BUNDLED_MOD57_MINOR" and around["major"]:
            # 57 is right: the 90-day surgery is on another bill, or was done the next day
            sig, sev, act = followup.SURGERY_57, "medium", "appeal"
            title = followup.visit_title(orig, sorted(mods), around, " ".join([str(top or "")] + ([str(rarc)] if rarc else [])))
    pre = preop_of(det, view) if sig == "EM_BUNDLED_MOD57_MAJOR" else None
    if pre:
        title, ev["preop"] = preop_title(orig, pre), pre      # the same clinician planned the surgery before (preop_of)
    from . import surgery_package
    act, title = surgery_package.attach(det, view, mods, orig, act, title, ev)      # (the surgery's own payment holds it, or not)
    det._emit(sig, "bundling", sev, act, f"{title} ({l.get('payer_group')}; reported under {code})", view, exp, exp, top, rarc, ev,
              id_signal=code_change_id(orig, code))


def n22_listed(det: Any, l: dict, short: int | None) -> bool:
    """K3 (c): remark N22 lists a code change only when something is short and the claim is not a re-adjudication's
    answer (B13): a copay or sequestration is never a shortfall."""
    if not short or short <= 0:
        return False
    claim_lines = det.lines_by_claim.get(l["claim_key"], [])
    if any(rc == "B13" for ln in claim_lines for _g, rc, _a in det.adj.get(ln["line_key"], [])) \
            or any(rc == "B13" for _g, rc, _a in det.claim_adj.get(l["claim_key"], [])):
        return False
    return True


def b20_title(code: str, l: dict) -> str:
    """K7: CO-B20 on a procedure: the payer paid another provider (the lab, the surgery center) for it, or paid the whole
    service on another claim."""
    return (f"{code}: {l.get('payer_group') or 'the payer'} says another provider was paid for it (B20): check who billed "
            "it, or whether the whole service was paid on another claim")


def retire(det: Any, fid: str, counter: str, cents: Any = 0) -> None:
    """An item this run stops raising on purpose (guard JLM's rules), named with the counter that holds it (meta
    ema:wiring): the self-check's vanished and left_record checks read Detector.retired as the route out, and the decision
    log names it as the rule. Nothing leaves the lists in secret."""
    det._retire(fid, counter)
    det.ema_counts[counter] += 1
    det.ema_counts[counter + "_cents"] += max(0, int(cents or 0))


def retire_answered_rejections(det: Any) -> None:
    """C14: the claims rejected_claims left out because their payer answered them on an 835 (meta ema:rejected_answered)."""
    from .detect import _fid
    try:
        row = det.conn.execute("SELECT value FROM meta WHERE key='ema:rejected_answered'").fetchone()
        got = json.loads(row[0]) if row and row[0] else {}
    except (sqlite3.Error, ValueError) as exc:
        from . import runlog
        runlog.caught(exc, "stakes:rejected_answered", level="warning")      # their items are then kept as before
        return
    for key in got.get("keys") or []:
        retire(det, _fid("EMA_OPEN_CLAIM", key), "rejected_answered", 0)


def retire_remainders(det: Any) -> None:
    """C17: the EMA denial items ema_denials no longer raises because every line was a pricing remainder (meta
    ema:c5_left_out, pricing_remainder keys)."""
    from .detect import _fid
    try:
        row = det.conn.execute("SELECT value FROM meta WHERE key='ema:c5_left_out'").fetchone()
        got = json.loads(row[0]) if row and row[0] else {}
    except (sqlite3.Error, ValueError) as exc:
        from . import runlog
        runlog.caught(exc, "stakes:c5_left_out", level="warning")         # their items are then kept as before
        return
    pr = got.get("pricing_remainder") or {}
    for lk, cls in pr.get("keys") or []:
        retire(det, _fid("EMA_DENIED", lk, cls), "ema_pricing_remainder", 0)
    for lk, cls, grp in pr.get("payer_keys") or []:         # a claim's other payer had an item of its own (ema_denials)
        if [lk, cls] in pr["keys"]:
            det._retire(_fid("EMA_DENIED", lk, cls, grp), "ema_pricing_remainder")      # (counted just above)
        else:
            retire(det, _fid("EMA_DENIED", lk, cls, grp), "ema_pricing_remainder", 0)


# ------------------------------------------------------------------------------------- the same patient's other claims
def patient_claims(det: Any, want: list[str], table: str) -> dict[str, list[str]]:
    """{claim key: the keys of the same patient's other claims}, for the claims in `want` whose patient the store knows: the
    same member id as written and the same first name (a family member under the subscriber's number has a first name of
    their own). `table` names the temporary table the lookup uses (one per rule)."""
    out: dict[str, list[str]] = {}
    if not want:
        return out
    c = det.conn
    who: dict[str, tuple] = {}
    for i in range(0, len(want), 500):
        part = want[i:i + 500]
        for ck, pid, first in c.execute(f"SELECT claim_key, patient_id, UPPER(TRIM(COALESCE(patient_first, ''))) FROM claims "
                                        f"WHERE claim_key IN ({','.join('?' * len(part))})", part):
            if pid and str(pid).strip():
                who[ck] = (str(pid).strip(), first or "")
    if not who:
        return out
    _temp(c, table, ["pid TEXT PRIMARY KEY"], [(p,) for p in sorted({v[0] for v in who.values()})])
    claims_of: dict[tuple, list] = defaultdict(list)
    for ck, pid, first in c.execute(f"""SELECT c.claim_key, c.patient_id, UPPER(TRIM(COALESCE(c.patient_first, '')))
                                        FROM claims c JOIN temp.{table} p ON p.pid = TRIM(c.patient_id)"""):
        claims_of[(str(pid).strip(), first or "")].append(ck)
    _drop(c, table)
    for ck, key in who.items():
        out[ck] = [other for other in claims_of.get(key, ()) if other != ck]
    return out


def _person_lines(det: Any) -> dict[str, list]:
    """{claim key: the 835 lines of the same patient on the patient's other claims}, for the claims K9's rule asks about
    (patient_claims). Built once a run, for those claims only."""
    got = det.__dict__.get("_jlm_people")
    if got is not None:
        return got
    from .codes import EM_CODES
    want = sorted({l["claim_key"] for l in det.lines if l.get("procedure_code") in EM_CODES and not l.get("modifiers_list")
                   and not (l.get("paid_cents") or 0) and not (l.get("allowed_cents") or 0)
                   and l.get("claim_status_code") in ("1", "19")})
    out: dict[str, list] = {}
    det.__dict__["_jlm_people"] = out
    for ck, others in patient_claims(det, want, "jl_pp").items():
        out[ck] = [x for other in others for x in det.lines_by_claim.get(other, ())]
    return out


def postop_of(det: Any, l: dict, adj_of: Any = None) -> dict | None:
    """K9: a visit billed with no modifier and denied as bundled, with no procedure that day on any of the patient's
    claims, inside the global period of a 10- or 90-day procedure of the practice's (the same clinician's, or the group's
    under the same billing number): a post-op visit. Returns the
    procedure, its date and global days, and the patient's resend of this visit with modifier 24 when the payer denied it
    again (its date, payer and reasons); None when the visit is not one."""
    from .codes import EM_CODES, GLOBAL_DAYS
    dos, npi, code = l.get("service_date"), l.get("rendering_provider_npi"), l.get("procedure_code")
    if not dos or not npi or not code:
        return None
    rows = _person_lines(det).get(l["claim_key"], [])
    same_claim = [o for o in det.lines_by_claim.get(l["claim_key"], []) if o["line_key"] != l["line_key"]]
    for x in rows + same_claim:
        xc = x.get("procedure_code")
        if x.get("service_date") == dos and xc and xc not in EM_CODES and GLOBAL_DAYS.get(xc) in (0, 10, 90):
            return None             # a procedure that day: the same-day visit's own question (modifier 25), not a post-op one
    best = None
    for x in rows:
        xc = x.get("procedure_code")
        g = GLOBAL_DAYS.get(xc)
        # the global period covers the surgeon's group (the practice billing it), not the surgeon alone (CMS: physicians of the
        # same group and specialty); every claim on these remittances is the practice's own
        if g not in (10, 90) or "26" in (x.get("modifiers_list") or []):
            continue
        n = _days(x.get("service_date"), dos)
        if n is None or not 1 <= n <= g:
            continue
        if not ((x.get("paid_cents") or 0) > 0 or (x.get("allowed_cents") or 0) > 0):
            continue                # a procedure the payer never took as done is no proof of a global period
        if best is None or (x.get("service_date") or "") > (best.get("service_date") or ""):
            best = x
    if best is None:
        return None
    out = {"procedure": best.get("procedure_code"), "procedure_date": best.get("service_date"),
           "global_days": GLOBAL_DAYS.get(best.get("procedure_code")), "procedure_line": best.get("line_key"),
           "procedure_paid_cents": best.get("paid_cents") or 0, "same_clinician": best.get("rendering_provider_npi") == npi}
    for x in rows + same_claim:
        if x.get("procedure_code") != code or x.get("service_date") != dos or "24" not in (x.get("modifiers_list") or []):
            continue
        if (x.get("paid_cents") or 0) > 0 or x.get("claim_status_code") not in ("1", "19"):
            continue
        reasons = {rc for g, rc, a in det.adj.get(x["line_key"], []) if a and g in ("CO", "PI", "OA")}
        rems = set(det.rem.get(x["line_key"], []))
        if reasons & (BUNDLE_CARCS | {"B20"}) or rems & {"M144", "N525", "M86"}:
            out["resend_24"] = {"date": x.get("payment_date") or x.get("txn_payment_date"), "payer": x.get("payer_group"),
                                "reasons": sorted(reasons) + sorted(rems), "line": x.get("line_key")}
            break
    return out


def _whose(post: dict) -> str:
    return "the same clinician's" if post.get("same_clinician", True) else "the practice's"


# ------------------------------------------------------------------------- a visit with 57 on a surgery planned before
PREOP_DAYS = 60                 # the decision for a surgery made at a biopsy or surgery this long before it (the judges' read)
BIOPSY_CODES = frozenset({"11100", "11101", "11102", "11103", "11104", "11105", "11106", "11107"})
MOHS_CODES = frozenset({"17311", "17312", "17313", "17314", "17315"})
REPAIR_DAYS = 7                 # a graft this soon after the same clinician's Mohs, with nothing cut that day, closes that wound


def _graft(code: str) -> bool:
    """A skin graft, a pedicle flap or the preparation of a wound for one (15002 to 15777): it closes a wound and cuts out no lesion, as a
    flap of 14000 to 14302 does."""
    return code.isdigit() and len(code) == 5 and "15002" <= code <= "15777"


def _cuts(code: str) -> bool:
    """Mohs surgery or an excision: a lesion cut out that day, whose own wound the graft may close."""
    return code in MOHS_CODES or code[:3] in ("114", "116")


def _preop_people(det: Any) -> dict[str, list]:
    """{claim key: the 835 lines of the same patient on the patient's other claims}, for the claims holding a visit billed
    with modifier 57 and not paid (patient_claims). Built once a run, for those claims only."""
    got = det.__dict__.get("_jlm_preop")
    if got is not None:
        return got
    from .codes import EM_CODES
    # (a visit the payer reported under the procedure's code keeps its own code and modifiers as billed: K3's em_bundled)
    want = sorted({l["claim_key"] for l in det.lines if not (l.get("paid_cents") or 0) and l.get("claim_status_code") in ("1", "19")
                   and ((l.get("procedure_code") in EM_CODES and "57" in _mods(l.get("modifiers_list")))
                        or (l.get("original_procedure_code") in EM_CODES and "57" in _mods(l.get("original_modifiers"))))})
    out: dict[str, list] = {}
    det.__dict__["_jlm_preop"] = out
    for ck, others in patient_claims(det, want, "jl_pre").items():
        out[ck] = [x for other in others for x in det.lines_by_claim.get(other, ())]
    return out


def preop_of(det: Any, l: dict, people: list | None = None) -> dict | None:
    """What may have planned a 90-day surgery before the visit of its day: the same clinician had already biopsied the patient, done
    Mohs surgery on them or another 90-day surgery, on an earlier day of the PREOP_DAYS before it (on any payer's answer, paid
    or not, never a reversal: it shows the service was done; the judges' read of 11 Dec 2026: a Mohs series planned at a biopsy
    visit six weeks before). It closes nothing: a biopsy visit often ends before the report is back, and insurers paid 176 of the
    243 such visits they answered again since 2024 (30 Dec 2026). The item names it, and the note says when the surgery was
    decided. Only the same
    clinician counts: another clinician's biopsy, with the surgeon's first visit on the day of surgery, leaves that visit
    the decision. Only the same series counts (the review of 11 Dec 2026, F3): a Mohs session or surgery plans this one only
    on or after a biopsy by the same clinician in the window (one with none before it may be another lesion's), and
    another clinician's biopsy on or after the same clinician's latest such day (a new lesion, referred) leaves this visit
    the decision. With no biopsy on file, a surgery of that day the same clinician billed with 58 (a planned or staged one, in
    the follow-up of an earlier one of theirs) was planned at that earlier one, whatever its follow-up period (the read of every
    claim of 24 Dec 2026: grafts billed with 58 a week after the excision, the visit of the day with 57). And a graft of that
    day with nothing cut out that day closes the wound of the same clinician's Mohs of the REPAIR_DAYS before: Mohs has no
    follow-up period, so no modifier says it (the same read). Returns the latest such day: {'date', 'kind' (biopsy, mohs,
    surgery), 'codes', 'line', 'days_before', 'staged' (True where 58 said it), 'closes' (True for the graft of a wound)}; None when
    there is none (the item is decided as before). `people`: the patient's lines on other claims, for a visit
    billed without 57 (followup.planned_before reads them from patient_days)."""
    from .codes import EM_CODES, GLOBAL_DAYS
    dos, npi = l.get("service_date"), l.get("rendering_provider_npi")
    if not dos or not npi:
        return None
    rows = _preop_people(det).get(l["claim_key"], []) if people is None else people
    same_claim = [o for o in det.lines_by_claim.get(l["claim_key"], []) if o["line_key"] != l["line_key"]]
    days: dict[str, list] = {}
    referred: list[str] = []            # another clinician's biopsy days in the window
    staged, stages = False, {}          # a 90-day surgery of the day billed with 58, and the clinician's earlier procedures
    grafts, cut, wounds = set(), False, {}          # that day's surgeries of theirs, anything cut out that day, their Mohs just before
    for x in rows + same_claim:
        xc = x.get("procedure_code")
        if not xc or x.get("claim_status_code") not in ("1", "2", "3", "19", "20", "21"):
            continue
        n = _days(x.get("service_date"), dos)
        if x.get("rendering_provider_npi") == npi and xc not in EM_CODES and n is not None:
            staged = staged or (n in (0, -1) and GLOBAL_DAYS.get(xc) == 90 and "58" in _mods(x.get("modifiers_list")))
            if GLOBAL_DAYS.get(xc) and 1 <= n <= GLOBAL_DAYS[xc]:
                stages.setdefault(x.get("service_date"), []).append(("surgery", xc, x.get("line_key")))
        if n == 0:
            cut = cut or _cuts(xc)
        if x.get("rendering_provider_npi") == npi and n is not None:
            if n in (0, -1) and GLOBAL_DAYS.get(xc) == 90:
                grafts.add(xc)
            if 1 <= n <= REPAIR_DAYS and xc in MOHS_CODES:
                wounds.setdefault(x.get("service_date"), []).append(("mohs", xc, x.get("line_key")))
        if n is None or not 1 <= n <= PREOP_DAYS:
            continue
        if x.get("rendering_provider_npi") != npi:
            if xc in BIOPSY_CODES and x.get("rendering_provider_npi"):
                referred.append(str(x.get("service_date")))
            continue
        kind = ("biopsy" if xc in BIOPSY_CODES else "mohs" if xc in MOHS_CODES else
                "surgery" if xc not in EM_CODES and GLOBAL_DAYS.get(xc) == 90 else None)
        if kind:
            days.setdefault(x.get("service_date"), []).append((kind, xc, x.get("line_key")))
    biopsied = min((d for d, got in days.items() if any(g[0] == "biopsy" for g in got)), default=None)
    if biopsied is None:
        if staged and stages:
            last = max(stages)
            return {"date": last, "kind": "surgery", "codes": sorted({g[1] for g in stages[last]}), "line": stages[last][0][2],
                    "days_before": _days(last, dos), "staged": True}
        if wounds and not cut and grafts and all(map(_graft, grafts)):
            last = max(wounds)
            return {"date": last, "kind": "mohs", "codes": sorted({g[1] for g in wounds[last]}), "line": wounds[last][0][2],
                    "days_before": _days(last, dos), "closes": True}
        return None                     # no biopsy of the same clinician's in the window: no series this visit belongs to
    days = {d: got for d, got in days.items() if d >= biopsied}
    last = max(days)
    if any(d >= last for d in referred):
        return None                     # another clinician biopsied the patient since: this visit may be the decision
    got = days[last]
    kind = next((k for k in ("mohs", "surgery", "biopsy") if any(g[0] == k for g in got)), got[0][0])
    return {"date": last, "kind": kind, "codes": sorted({g[1] for g in got}), "line": got[0][2], "days_before": _days(last, dos)}


def preop_words(pre: dict) -> str:
    """'the same clinician's biopsy of Mar 2, 2026 (11102)' (preop_of)."""
    what = {"biopsy": "biopsy", "mohs": "Mohs surgery", "surgery": "surgery"}.get(pre.get("kind") or "", "procedure")
    return f"the same clinician's {what} of {_day(pre.get('date'))} ({', '.join(pre.get('codes') or [])})"


def decided_before(f: dict) -> str:
    """What may have made the decision for the surgery before this visit: the same clinician's biopsy or surgery the run found on file, by its
    day and code, else any biopsy visit."""
    from .states import _ev
    pre = _ev(f).get("preop")
    return preop_words(pre) if isinstance(pre, dict) and pre.get("codes") else "a biopsy visit before it"


def preop_title(code: str, pre: dict) -> str:
    """The title of a visit with 57 beside a 90-day surgery, where that clinician may have planned it before: 57 is then for the note to show."""
    return f"{code}-57 refused as part of a 90-day surgery: {preop_words(pre)} came first, so the note has to show this visit decided the surgery"


def postop_title(code: str, post: dict) -> str:
    return (f"{code} after {_whose(post)} {post['procedure']} of {_day(post['procedure_date'])} "
            f"({post['global_days']}-day global period): a post-op visit; send it with 24 only if the note shows an unrelated problem")


# --------------------------------------------------------------------------------------- K14: the payer's E/M-25 policy
EM25_SHARE = 0.5                    # the cut: half the payer's own rate
EM25_TOLERANCE = 0.01               # within 1 percent of it
EM25_MIN_LINES = 3
EM25_MIN_SHARE = 0.4                # of the payer's visits with 25 beside a minor procedure that year
EM25_SIGNAL = "EM25_REDUCTION_POLICY"
EM25_THIN_MIN_LINES = 3             # a usual rate fewer than 20 lines back joins the payer's routine cut on this many at least


def _minor_procedure_beside(det: Any, l: dict) -> bool:
    from .codes import EM_CODES, GLOBAL_DAYS
    return any(o["line_key"] != l["line_key"] and o.get("procedure_code") not in EM_CODES
               and GLOBAL_DAYS.get(o.get("procedure_code")) in (0, 10) and o.get("service_date") == l.get("service_date")
               for o in det.lines_by_claim.get(l["claim_key"], []))


def em25_thin(det: Any, l: dict, r: dict) -> bool:
    """Whether a line whose usual rate fewer than 20 lines back (detect's _backed: such a rate calls no line short, T-N4) may
    still join its payer's routine cut of visits with 25 (the owner, 5 Dec 2026: the owner's question takes every E/M code
    the payer halves with 25 beside a minor procedure, priced at the clinician tier's own rate): an E/M with 25 beside a
    same-claim 0- or 10-day procedure, a rate of the service's own year or the year before on EM25_THIN_MIN_LINES lines or
    more, and no one-off a person works. Whether it was halved is read on the rate the line is held to (detect)."""
    from .codes import EM_CODES
    return (l.get("procedure_code") in EM_CODES and "25" in (l.get("modifiers_list") or [])
            and (r.get("n") or 0) >= EM25_THIN_MIN_LINES and not r.get("later_year")
            and l["line_key"] not in det.worked_underpaid and _minor_procedure_beside(det, l))


def halved_visits(det: Any) -> dict[str, tuple[int, int]]:
    """The visits with 25 beside a minor procedure that a payer allowed at exactly half of another price it allowed for the same
    code that year (same rate base, kind of clinician and kind of place), paid or left whole to the patient: {line key: (that
    price, how many visits of the code it did not halve)}. Its cut is no price of its own (detect.build_baselines: no_price).
    Where most of a code's visits are halved, half the price became the usual one: none of them was short of it, and a refused
    one was sized at half (1 Jan 2027: one plan's new visits)."""
    from .codes import EM_CODES
    prices: dict[tuple, dict[int, int]] = defaultdict(lambda: defaultdict(int))
    cut: list[tuple] = []
    for l in det.lines:
        if l.get("procedure_code") not in EM_CODES or l.get("claim_status_code") not in ("1", "19") or not l.get("allowed_cents") \
                or l.get("original_procedure_code") or ((l.get("paid_cents") or 0) <= 0 and not det._left_as_priced(l)):
            continue
        key = (l.rate_base, l["year"], l["procedure_code"], l["provider_tier"], l["pos_class"])
        prices[key][l["allowed_cents"]] += 1
        if "25" in (l.get("modifiers_list") or []) and _minor_procedure_beside(det, l):
            cut.append((key, l["allowed_cents"], l["line_key"]))
    found: dict[tuple, list] = defaultdict(list)
    for key, a, k in cut:
        full = next((p for p in (2 * a, 2 * a - 1, 2 * a + 1) if p in prices[key]), None)
        if full:
            found[key].append((k, full))
    return {k: (full, sum(prices[key].values()) - len(mine)) for key, mine in found.items() for k, full in mine}


def _half_of(det: Any, l: dict) -> int | None:
    """The payer's price a halved visit is exactly half of (halved_visits), where EM25_THIN_MIN_LINES visits of the code it did not
    halve show what it pays; None otherwise."""
    full, others = (det.__dict__.get("half_of") or {}).get(l["line_key"]) or (None, 0)
    return full if others >= EM25_THIN_MIN_LINES else None


def halved(det: Any, l: dict, allowed: int, rate: int | None, r: dict) -> bool:
    """Whether the payer allowed half of its own price for the service: of a price it allowed that year for the same visit, of the
    price the line is held to, or of the price it had the year before, where it still paid by its earlier fees (1 Jan 2027: two
    January visits of one plan, halved like every other visit with 25 beside a procedure, stood on the billers' list as short
    payments of their own)."""
    return _half_of(det, l) is not None or bool(rate) and (
        abs(allowed / rate - EM25_SHARE) <= EM25_TOLERANCE or det._old_schedule_of(l, 2 * allowed, r) is not None)


def em25_no_usual_price(det: Any, l: dict, allowed: int) -> None:
    """A halved visit of a code no price of which is the payer's usual one (its fee moved during the year, say): held for the
    owner's question the payer's other codes raise (settle_em25), at the price it is half of; never a one-off."""
    full = _half_of(det, l)
    if full and l["line_key"] not in det.worked_underpaid:
        det.__dict__.setdefault("_jlm_em25_thin", []).append((l, allowed, full, {}, ("no usual price",)))


def em25_hold(det: Any, l: dict, allowed: int, rate: int, r: dict, one_off: tuple, thin: bool = False) -> bool:
    """K14: an E/M with 25 beside a same-claim 0- or 10-day procedure allowed at half the payer's own rate: held until the
    payer's whole year is seen (settle_em25 decides between one owner's question and one-offs). A line on a rate fewer than
    20 lines back (`thin`, em25_thin) is held apart: it joins the owner's question the payer's backed codes raise, and is
    never a one-off."""
    from .codes import EM_CODES
    code = l.get("procedure_code")
    if code not in EM_CODES or "25" not in (l.get("modifiers_list") or []) or not rate:
        return False
    if l["line_key"] in det.worked_underpaid:
        # a one-off a person already worked keeps its own item, never folded into the owner's question (detect's
        # worked_underpaid; _emit_underpaid keeps it): their decision is never overwritten by an automatic one
        return False
    if not _minor_procedure_beside(det, l) or not halved(det, l, allowed, rate, r):
        return False
    det.__dict__.setdefault("_jlm_em25_thin" if thin else "_jlm_em25", []).append((l, allowed, rate, r, one_off))
    return True


def settle_em25(det: Any) -> None:
    """K14: a payer that allows a visit code with 25 beside a minor procedure at half its own rate on EM25_MIN_LINES lines
    or more, EM25_MIN_SHARE of such visits of that code it paid that year or more, does it as a policy: one item for the
    owner per payer and year (in the owner's work, detect.OWNER_WORK_SIGNALS), with every line of those codes and its
    dollars; never a one-off underpayment a biller appeals line by line. Weighed code by code: the payer's usual rate for
    one code can be read wrong (a plan's own schedule), and its lines must not hide another code's routine cut. A code the
    payer halved now and then: each line stays a one-off, as before. A one-off a person already worked was never held: it
    keeps its own item and dollars, and counts here only as one of the payer's halved visits (lines_worked_apart).
    A line on a rate fewer than 20 lines back (em25_thin: a new-patient visit, a PA's or NP's) joins the owner's question
    its payer's backed codes raise that year, at its own gap (the owner, 5 Dec 2026), whatever its code; with no such
    question it stays unlisted, as a thin rate calls no line short, and is counted (em25_thin_unlisted).
    Once the question stands, a visit of any other code allowed at exactly half of a price the payer allowed for it that year
    (halved_visits) joins it too: one the payer halves now and then, and one of a code with no usual price.
    The visits are pooled by their rate base (the insurer map: the payer group with the line of business its contract class
    names), as the rate they are halved from is read: a Medicare Advantage plan filed as a commercial PPO is weighed with
    the plan's own visits, never against the commercial plans' visits paid in full, and a thin rate's line joins the
    question of its own base. Where the base is the payer group (most lines), the item is the one it was: the same id,
    words and dollars. Its payer group is the one most of its claims carry (Detector._payer_of), for its windows, routes and
    filters."""
    held = det.__dict__.pop("_jlm_em25", None) or []
    thin = det.__dict__.pop("_jlm_em25_thin", None) or []
    thin_by: dict[tuple, list] = defaultdict(list)
    for t in thin:
        thin_by[(det._base(t[0]), t[0].get("year"))].append(t)
    if not held:
        _thin_unlisted(det, thin)
        return
    from .codes import EM_CODES
    groups = {(det._base(h[0]), h[0].get("year")) for h in held}
    # every visit with 25 beside a minor procedure the payer answered that year, by code, and those it allowed at half its
    # own rate (whatever list they are on: a routine amount of five lines or more is already the owner's own question). A
    # visit the payer allowed and put wholly on the patient's deductible, coinsurance or copay is one of them as a paid one
    # is (detect's pt_lines, build 1: the check of 5 Dec, problem 8, read 3 halved of 6 where the payer halved 3 of 9)
    pt_lines = getattr(det, "pt_lines", None) or ()
    seen: dict[tuple, int] = defaultdict(int)
    cut: dict[tuple, int] = defaultdict(int)
    apart: dict[tuple, int] = defaultdict(int)         # halved lines a person works as one-offs (em25_hold leaves them be)
    for l in det.lines:
        if (det._base(l), l.get("year")) not in groups or l.get("procedure_code") not in EM_CODES \
                or "25" not in (l.get("modifiers_list") or []) \
                or ((l.get("paid_cents") or 0) <= 0 and l["line_key"] not in pt_lines) \
                or l.get("claim_status_code") not in ("1", "19") or not _minor_procedure_beside(det, l):
            continue
        rate, _b, r = det.usual_rate(l, l["procedure_code"])
        if not rate and not _half_of(det, l):
            continue
        key = (det._base(l), l.get("year"), l["procedure_code"])
        seen[key] += 1
        if halved(det, l, l.get("allowed_cents") or 0, rate, r or {}):
            cut[key] += 1
            if l["line_key"] in det.worked_underpaid:
                apart[key] += 1
    by: dict[tuple, list] = defaultdict(list)
    for h in held:
        by[(det._base(h[0]), h[0].get("year"))].append(h)
    for (grp, year), all_hs in sorted(by.items(), key=lambda kv: (str(kv[0][0]), str(kv[0][1]))):
        hs, n, den, per, now_and_then = [], 0, 0, {}, []
        for code in sorted({h[0]["procedure_code"] for h in all_hs}):
            mine = [h for h in all_hs if h[0]["procedure_code"] == code]
            nc = max(cut.get((grp, year, code), 0), len(mine))
            dc = max(seen.get((grp, year, code), 0), nc)
            if nc < EM25_MIN_LINES or nc / dc < EM25_MIN_SHARE:
                now_and_then += mine
                continue
            hs += mine
            n += nc
            den += dc
            per[code] = [nc, dc]
        tl = thin_by.pop((grp, year), [])
        for h in now_and_then:
            # the payer's cut, shown on another code: a visit it allowed at exactly half of its own price is that same cut, never
            # one code's short payment beside the owner's question about it
            if hs and _half_of(det, h[0]):
                tl.append(h)
            elif h[4]:                          # (none: the half is under a bundling reason, part_cut.hold: its own item follows)
                det._emit_underpaid(h[0], h[1], h[3], h[4])
        if not hs:
            _thin_unlisted(det, tl)
            continue
        for code in sorted({t[0]["procedure_code"] for t in tl}):
            # the thin rate's lines join, code by code: with a backed code's own count where they share it
            tm = [t for t in tl if t[0]["procedure_code"] == code]
            nc0, dc0 = per.get(code, (0, 0))
            nc = max(nc0, sum(1 for h in hs if h[0]["procedure_code"] == code) + len(tm))
            dc = max(dc0, seen.get((grp, year, code), 0), nc)
            n, den, per[code] = n + nc - nc0, den + dc - dc0, [nc, dc]
            hs += tm
        from .detect import _fid
        det.__dict__.setdefault("_em25_lines", set()).update(h[0]["line_key"] for h in hs)     # (part_cut.settle: no item beside it)
        for l, allowed, rate, _r, _o in hs:
            # the line's one-off leaves by rule: its dollars are on the owner's question (key below)
            retire(det, _fid("UNDERPAID_VS_OWN_RATE", l["line_key"]), "em25_policy", rate - allowed)
        gap = sum(rate - allowed for _l, allowed, rate, _r, _o in hs)
        codes = sorted({h[0].get("procedure_code") for h in hs})
        worked = sum(apart.get((grp, year, code), 0) for code in per)
        pgrp, pkind = det._payer_of([h[0] for h in hs])
        # the kind of the first line of that payer group (where the base is the payer group: the first line's, as before)
        pkind = next((h[0].get("payer_kind") for h in hs if h[0].get("payer_group") == pgrp), pkind)
        base = {"payer_group": pgrp or grp, "payer_kind": pkind, "payer_name": grp, "year": year}
        ev = {"lines": n, "listed_lines": len(hs), "visits_with_25_beside_a_minor_procedure": den, "share": round(n / den, 3), "codes": codes,
              "halved_of_visits_by_code": per, "lines_worked_apart": worked,
              "pct_of_rate": EM25_SHARE, "line_keys": sorted(h[0]["line_key"] for h in hs)[:200],
              "cents_by_line": [[h[0]["line_key"], h[2] - h[1]] for h in sorted(hs, key=lambda h: h[0]["line_key"])][:200],
              "note": "Check the contract: this payer allows a visit with modifier 25 billed with a minor procedure at half its "
                      "rate as a routine practice. If the contract does not say so, it is one dispute for every claim listed."
                      + (f" {worked} more such line(s) a biller is already working stay on their own item(s), with their dollars."
                         if worked else "")}
        det._emit(EM25_SIGNAL, "contract", "medium", "renegotiate",
                  f"{grp} {year}: a visit with modifier 25 beside a minor procedure allowed at half the payer's own rate on {n} "
                  f"of {den} such visits", None, None, gap, None, None, ev, key_parts=(EM25_SIGNAL, grp, year), claim=base)
    for tl in thin_by.values():
        _thin_unlisted(det, tl)


def _thin_unlisted(det: Any, thin: list) -> None:
    """Halved visits with 25 on a rate fewer than 20 lines back that no owner's question took: unlisted (a thin rate calls
    no line short), counted with their dollars so the run's log shows what is left."""
    for _l, allowed, rate, _r, one_off in thin:
        if not one_off:
            continue                    # (its half is under a bundling reason: part_cut.settle reads the payer's own price)
        det.ema_counts["em25_thin_unlisted"] += 1
        det.ema_counts["em25_thin_unlisted_cents"] += rate - allowed


# --------------------------------------------------------------------------------------------- K17, K19, K20: read right
AUTH_REASONS = frozenset({"197", "198", "15", "39", "210", "243", "62"})
NONCOV_REASONS = frozenset({"96", "204"})
NEARLY_NOTHING = 0.10               # allowed at a tenth of the payer's rate or less: the line was denied, not priced


def denial_instead(adj: list, short: int, code: str, allowed: int, grp: str | None) -> tuple | None:
    """K17: a line allowed at nearly nothing (a tenth of the rate or less) whose authorization or coverage denial makes up
    nine tenths of its shortfall or more (allowed $0.98 with CO-197 for the rest) is that denial: (signal, category,
    severity, actionable, title, reason), sized, ranked and dated as one. None: a shortfall of its own. A line the payer
    priced (allowed $32.78 of $46.83 with a late-authorization reduction) keeps the rate rules: its amount, when routine, is
    the payer's pattern for the owner, never one denial a line."""
    if short <= 0 or allowed > NEARLY_NOTHING * (allowed + short):
        return None
    by: dict[str, int] = defaultdict(int)
    for g, rc, a in adj:
        if g in ("CO", "PI", "OA") and (rc in AUTH_REASONS or rc in NONCOV_REASONS) and a > 0:
            by[rc] += a
    if not by or sum(by.values()) < 0.9 * short:
        return None
    rc = max(sorted(by), key=lambda k: by[k])
    words = f"allowed only {_usd(allowed)} ({grp or 'the payer'})"
    if rc in AUTH_REASONS:
        return "DENIED_AUTH", "denial", "high", "appeal", f"{code} denied: authorization ({rc}); {words}", rc
    return "DENIED_NONCOVERED", "denial", "low", "review", f"{code} not covered ({rc}); {words}", rc


def modifier_question(carcs: set, rarcs: list, mods: list) -> bool:
    """K19: CO-16 with N657 ('bill with the appropriate code') on a visit carrying 24 or 57: a modifier question on a
    procedure day (resend with the right modifier and the note), never a denial of the visit's level."""
    return "16" in carcs and "N657" in set(rarcs) and bool({"24", "57"} & set(mods or []))


HMO_SIGNAL = "HMO_ZERO_ALLOWED"


def hmo_zero(l: dict, adj: list, pr: int, allowed: int, paid: int) -> bool:
    """K20: an HMO product's line with nothing allowed, nothing paid, nothing on the patient and the whole charge written
    down as contractual (CO-45): capitation or another arrangement, the owner's contract question; never a level cut."""
    charge = l.get("charge_cents") or 0
    if str(l.get("claim_filing_indicator") or "").strip().upper() != "HM" or allowed or paid or pr or charge <= 0:
        return False
    return sum(a for g, rc, a in adj if rc == "45" and g in ("CO", "PI", "OA")) >= charge


# ------------------------------------------------------------------------------------------------- A: G2211 answers
def g2211_answer(l: dict, adj: list) -> str | None:
    """A: how a G2211 line the payer paid nothing on counts toward the payer's G2211 question: 'covered' when the payer
    allowed it and put it on the patient (a deductible, coinsurance or copay) or allowed it above $0 with a contractual
    write-down; 'skip' for a duplicate (OA-18: the first answer counts); None, a denial."""
    if (l.get("paid_cents") or 0) > 0:
        return None
    reasons = {(g, rc) for g, rc, a in adj if a}
    if any(rc == "18" for _g, rc in reasons):
        return "skip"
    if (l.get("allowed_cents") or 0) > 0:
        return "covered"
    if reasons and all(g == "PR" and rc in ("1", "2", "3") for g, rc in reasons):
        return "covered"
    return None


def g2211_who(l: dict) -> tuple[str, str]:
    """A: the payer a G2211 answer counts for: (its payer group, ''); in a group that holds many payers (detect.MANY_PAYER_GROUPS:
    the Medicare supplement carriers, the self-funded plans' administrators) each payer is its own, told apart by its own
    name as the rest of the code tells them apart (payer_family, _one_payer), else its payer id: (group, that name). One
    administrator's G2211 payments say nothing of whether another pays G2211."""
    from .detect import MANY_PAYER_GROUPS
    grp = str(l.get("payer_group") or "")
    if grp not in MANY_PAYER_GROUPS:
        return grp, ""
    own = " ".join(re.findall(r"[A-Z0-9]+", str(l.get("payer_name") or "").upper()))
    return grp, (own or str(l.get("payer_id") or "").strip().upper() or "?")


def g2211_route(det: Any, key_parts: tuple, d: dict, tot: int) -> None:
    """A: a payer's G2211 question the earlier count raised (every zero line a denial) that the new count no longer raises
    leaves with its rule named (det.retired), never kept as vanished. `key_parts` are the question's own (payer group and
    year)."""
    old_tot = int(d.get("old_tot") or 0)
    was = old_tot >= 25 and int(d.get("old_zero") or 0) / max(old_tot, 1) >= 0.5
    now = tot >= 25 and d["zero"] / max(tot, 1) >= 0.5
    if was and not now:
        from .detect import _fid
        retire(det, _fid("G2211_DENIED", *key_parts), "g2211_not_denials", 0)


# ---------------------------------------------------------------------------------------------- N, C23: enrollment
ENROLLMENT_SIGNAL = "DENIED_ENROLLMENT"
_ENROLL_PAIRS = {"185": "N767", "147": "M16", "B7": "N570"}
# items whose work is their own whatever reason they carry: a claim nobody answered or sent, a second payer to bill, a
# takeback, a credit or a payment to post is never an enrollment question
NOT_ENROLLMENT = frozenset({"NO_ANSWER", "REJECTED_PRE_PAYER", "NOT_SENT", "SECONDARY_NOT_BILLED", "TAKEBACK", "CREDIT_BALANCE",
                            "REMIT_NOT_POSTED", "FORWARDED_TO_CARRIER", "FEE_SKIM"})


def enrollment_reason(carc: Any, rarc: Any) -> bool:
    """The owner's default (2 Dec 2026): CO-208 (the clinician's NPI not matched), N570 (credentialing data missing or
    invalid, with B7 or any reason), CO-185 with N767 (not enrolled in the member's Medicaid state program), CO-147 with M16
    (no contracted rate loaded for the clinician): an enrollment or credentialing question."""
    c = str(carc or "").strip().upper()
    rs = _rarcs(rarc)
    if c == "208" or "N570" in rs:
        return True
    need = _ENROLL_PAIRS.get(c)
    return bool(need and need in rs)


def after_rules(det: Any) -> int:
    """N, C23: every denial whose reason says the clinician is not enrolled or credentialed with the payer is the owner's
    question (detect.OWNER_WORK_SIGNALS): one enrollment, retroactive where the payer allows it, then corrected claims inside
    their windows. Its signal becomes DENIED_ENROLLMENT and its id stays the one it had, so a person's work stays with it;
    its dollars and windows are its own, on the owner's line. Run once, after every rule emitted (detect.run)."""
    n = 0
    for f in det.findings.values():
        if f.get("category") == "denial" and f.get("signal") not in NOT_ENROLLMENT and f.get("signal") != ENROLLMENT_SIGNAL \
                and enrollment_reason(f.get("carc"), f.get("rarc")):
            f["signal"] = ENROLLMENT_SIGNAL
            n += 1
    det.ema_counts["enrollment_to_owner"] += n
    return n


PAID_NEAR = "clinician_paid"            # evidence: what the payer paid the same clinician for around the day of a CO-B7
PAID_NEAR_DAYS, PAID_NEAR_MIN = 31, 3
# a wound drained, or closed again: by its nature the care of an earlier surgery
WOUND_CARE = frozenset({"10140", "10180", "12020", "12021", "13160"})


def paid_near(det: Any) -> int:
    """CO-B7 with no remark about an enrollment: the clinician was not eligible to be paid for this service on this day. Where the payer paid the same
    clinician for three other services or more within a month of it, no enrollment is missing: the refusal is about this service, and its page asks the
    payer why (answer_steps, 'this_service') instead of sending credentialing after a record that is in order. Medicare paid 87 of 96 such refusals
    later, 12 of them by itself (2 Jan 2027).
    Evidence 'clinician_paid': {'n': the other services whose payment stands, 'same': those of this code, 'first', 'last': their days, 'after': the
    surgery a wound's care came after, where one's follow-up period covers the day (patient_days.surgery_before)}. Run once, after every rule emitted."""
    from . import patient_days
    from .activity import identify_people
    from .answer_steps import ENROLLMENT_REMARKS
    want: dict[tuple, list] = defaultdict(list)
    for f in det.findings.values():
        if f.get("signal") in ("DENIED_PROVIDER", "CLAIM_DENIED_UNPAID") and str(f.get("carc") or "").upper() == "B7" \
                and not _rarcs(f.get("rarc")) & ENROLLMENT_REMARKS and f.get("rendering_provider_npi") and f.get("service_date") \
                and not {"second_share", "asked_share"} & set(_ev(f)):
            want[(f["rendering_provider_npi"], f.get("payer_group"))].append(f)
    if not want:
        return 0
    people = identify_people(det.conn)[0]           # (a number that stands for the practice says nothing of the clinician)
    want = {k: fs for k, fs in want.items() if k[0] in people}
    paid: dict[tuple, list] = defaultdict(list)
    for l in det.lines:
        k = (l.get("rendering_provider_npi"), l.get("payer_group"))
        if k in want and l.get("service_date") and (l.get("paid_cents") or 0) > 0 and det.standing.get(l["line_key"]):
            paid[k].append((str(l["service_date"])[:10], l.get("procedure_code"), _bill(l.get("patient_control_number"))))
    n = 0
    for k, fs in want.items():
        for f in fs:
            near = {x for x in paid[k] if abs(patient_days.days_between(x[0], f["service_date"]) or 0) <= PAID_NEAR_DAYS}
            if len(near) < PAID_NEAR_MIN:
                continue
            days = sorted(x[0] for x in near)
            got = {"n": len(near), "same": sum(1 for x in near if x[1] == f.get("procedure_code")), "first": days[0], "last": days[-1]}
            # (by its claim's lines: an index of every line would be built again and kept, near 400,000 of them)
            line = next((x for x in det.lines_by_claim.get(f.get("claim_key"), ()) if x["line_key"] == f.get("line_key")), None)
            after = patient_days.surgery_before(det, line) if line and f.get("procedure_code") in WOUND_CARE else None
            f["evidence"] = json.dumps(dict(_ev(f), **{PAID_NEAR: dict(got, **({"after": after} if after else {}))}), default=str)
            if f["signal"] == "DENIED_PROVIDER":
                f["title"] = f"{f.get('procedure_code')} denied: the payer says the clinician could not be paid for it that day (B7)"
            n += 1
    det.ema_counts["refused_over_one_service"] += n
    return n


WHOLE_CLAIM_SIGNALS = ("CLAIM_DENIED_UNPAID", ENROLLMENT_SIGNAL)


def whole_claim(fid: Any, signal: Any, claim_key: Any) -> bool:
    """A stored finding the next run's whole-claim pass follows (detect.Detector.prev_claims: listed before, worked): every
    CLAIM_DENIED_UNPAID, and a whole-claim denial after_rules made the owner's DENIED_ENROLLMENT, which keeps the whole
    claim's id. Without it the next run would not know the claim was listed or worked, so a later payment on the bill
    could not close it (it would vanish with no Done and no recovery). A line's enrollment denial is no whole claim."""
    if signal == "CLAIM_DENIED_UNPAID":
        return True
    from .detect import _fid
    return signal == ENROLLMENT_SIGNAL and bool(claim_key) and fid == _fid("CLAIM_DENIED_UNPAID", claim_key)


# ------------------------------------------------------------------------------------------ C14, C17: EMA's own items
def pricing_remainder(conn: sqlite3.Connection, ln: dict, by_reason: dict) -> bool:
    """C17: an EMA line the payer allowed and that was paid to that allowed amount, the insurer and the patient together
    (within $1), carries no denial: a noncontractual reason EMA posted beside it is a pricing remainder (sequestration
    posted under another reason, the charge above the allowed amount). A level change (CO-150, CO-186) is a denial still.
    The allowed amount is the one a check posted on the line (ema_line_payments): EMA's line total adds it once a row."""
    try:
        row = conn.execute("SELECT MAX(COALESCE(allowed, 0)) FROM ema_line_payments WHERE link = ? AND svc = ? AND cpt = ?",
                           (ln.get("link"), ln.get("svc"), ln.get("cpt"))).fetchone()
    except sqlite3.Error as exc:
        from . import runlog
        runlog.caught(exc, "stakes:pricing_remainder", level="warning")     # no allowed amount read: the line is judged as before
        return False
    allowed = int((row or [0])[0] or 0)
    if allowed <= 0:
        return False
    codes = {k[1] for k, v in by_reason.items() if v > 0}
    if codes & {"150", "186"}:
        return False
    return int(ln.get("ins_paid") or 0) + int(ln.get("pat_paid_joined") or 0) >= allowed - 100


def rejected_answered(conn: sqlite3.Connection, claims: dict) -> dict[str, dict]:
    """C14: the claims EMA calls Rejected whose payer (the same company) answered every line of the bill on an 835 all
    the same: the claim reached the payer, and its lines are judged by that 835's own items. {claim key: {'date': the
    newest such answer, 'payer'}}."""
    from .detect import payer_company
    from .states import _grp_kind, bill_of
    want = {key: bill_of(k.get("claim_id")) for key, k in claims.items() if k.get("claim_id")}
    want = {key: b for key, b in want.items() if b}
    if not want or not _table(conn, "claims") or not _table(conn, "lines"):
        return {}
    _temp(conn, "jl_rb", ["bill TEXT PRIMARY KEY", "hi TEXT"], [(b, b + "~") for b in sorted(set(want.values()))])
    got: dict[str, list] = defaultdict(list)
    for b, pcn, payer, dos, code, ocode, paid_on in conn.execute(
            """SELECT b.bill, c.patient_control_number, c.payer_name, COALESCE(l.service_date, c.statement_from), l.procedure_code,
                      l.original_procedure_code, c.payment_date
               FROM temp.jl_rb b JOIN claims c ON c.patient_control_number >= b.bill AND c.patient_control_number < b.hi
               JOIN transactions t ON t.transaction_key = c.transaction_key JOIN lines l ON l.claim_key = c.claim_key
               WHERE COALESCE(t.superseded, 0) = 0"""):
        if bill_of(pcn) == b:
            got[b].append((payer_company(_grp_kind(payer)[0]), str(dos or "")[:10], code, ocode, paid_on))
    _drop(conn, "jl_rb")
    out: dict[str, dict] = {}
    for key, b in want.items():
        k = claims[key]
        mine = payer_company(k.get("group"))
        rows = [x for x in got.get(b, []) if mine and x[0] == mine]
        need = {(c, str(s or "")[:10]) for (c, s) in k.get("lines") or {} if c}
        have = {(x[2], x[1]) for x in rows} | {(x[3], x[1]) for x in rows if x[3]}
        if rows and need and need <= have:
            out[key] = {"date": max(str(x[4] or "") for x in rows), "payer": k.get("group")}
    return out


# --------------------------------------------------------------------------------------------- C22: a second payer's day
def second_limit(rule: dict | None, deadline: str | None, last: str | None, counted: str, service_date: str | None = None) -> tuple:
    """C22 (the owner's default, 2 Dec 2026): a second payer whose own rule does not say how it counts a claim it gets
    second keeps its limit from the date of service as its last day. The later day counted from the first payer's
    remittance is not confirmed in its manual: an item past the confirmed limit is lost (expired), never listed until a
    day nobody confirmed. A last day the rule itself counts from the date of service (`service_date`: an Indiana Medicaid
    managed care plan's 180 days for a provider outside its network, beside its 90) is confirmed, and stays."""
    from .codes import legal_deadline
    if not rule or rule.get("cob") or not last:
        return deadline, last, counted
    own = legal_deadline(service_date, rule) if service_date else None
    return deadline, own if own and deadline and own > deadline else None, (
        counted + "; the day counted from the remittance is not confirmed for this payer, so the limit from the date of service is its last day")


# --------------------------------------------------------------------------------------------- C15: the answer's wait
NO835_MIN_LINES = 20                # a payer's payments with no 835 measured on at least this many lines
NO835_SHARE = 0.5                   # ... and at least half of the lines it paid


def answer_wait(det: Any, group: str | None, base: int) -> int:
    """C15: how long a claim waits before 'no answer' is the payer's usual answer time from the 835s, or, for a payer whose
    payments reach EMA with no 835 (on NO835_MIN_LINES lines or more, and NO835_SHARE of the lines it paid), the time those
    take to be posted (95th percentile, from the date of service), whichever is longer: a claim paid by paper check is
    never chased before its check comes."""
    det.__dict__.setdefault("_jlm_base_wait", {})[group or ""] = base       # the 835 wait, for paper_wait's route out
    lag = _no835_lags(det).get(group or "")
    return max(base, lag) if lag else base


PAPER_WAIT = "no_answer_waits_for_paper_checks"


def paper_wait(det: Any, pcn: str, group: str | None, sent: str | None, first_day: str | None, due: str | None,
               through: str | None, billed: Any) -> None:
    """C15: a claim the exports' never-answered pass puts on the waiting view only because its payer's checks with no 835
    take longer than its 835s (answer_wait) would have been listed under the 835 wait: its item, if it was listed, leaves
    by this named rule with its dollars counted (Detector.retired, meta ema:wiring), never kept as vanished; the waiting
    view shows the claim with its due day, and it is listed again under the same id once that day passes unanswered. Only
    that pass waits longer (it knows the claim was sent and not rejected; the 837 pass keeps the 835s' time), and a claim
    not due under either wait is not touched."""
    from .detect import NO_ANSWER_DAYS, OPEN_837_ID, _add_days, _fid
    base = (det.__dict__.get("_jlm_base_wait") or {}).get(group or "")
    if base is None or not sent or not due or not through:
        return
    due0 = _add_days(sent, NO_ANSWER_DAYS)
    usual0 = _add_days(first_day, base) if first_day else None
    if usual0 and (not due0 or usual0 > due0):
        due0 = usual0
    if not due0 or not (due0 <= through < due):
        return
    # one claim, one item, whichever pass listed it before (the exports' pass or the 837s')
    det._retire(_fid("EMA_OPEN_CLAIM", pcn), PAPER_WAIT)
    retire(det, _fid(OPEN_837_ID, pcn), PAPER_WAIT, billed)


def _no835_lags(det: Any) -> dict[str, int]:
    got = det.__dict__.get("_jlm_no835")
    if got is None:
        got = det.__dict__["_jlm_no835"] = no835_lags(det.conn)
    return got


def no835_lags(c: sqlite3.Connection) -> dict[str, int]:
    """{payer group: how many days after the visit its payments are posted in EMA (95th percentile)}, for the payers whose payments reach
    EMA with no 835 (on NO835_MIN_LINES lines or more, and NO835_SHARE of the lines they paid): what answer_wait waits for, and the
    weekly self-audit with it (selfcheck._cov_unanswered). Never longer than LONGEST_WAIT: a claim that never arrived has to be found while
    it can still be sent again."""
    from .ema_checks import LONGEST_WAIT
    out: dict[str, int] = {}
    if not _table(c, "ema_lines") or not {"ins_paid_no835", "first_ins_paid", "svc", "payer_group"} <= _cols(c, "ema_lines"):
        return out
    paid = {g: int(n or 0) for g, n in c.execute("""SELECT payer_group, COUNT(*) FROM ema_lines WHERE COALESCE(ins_paid, 0) > 0
                                                    AND payer_group IS NOT NULL GROUP BY 1""")}
    by: dict[str, list] = defaultdict(list)
    for grp, n in c.execute("""SELECT payer_group, CAST(julianday(first_ins_paid) - julianday(svc) AS INTEGER) FROM ema_lines
                               WHERE COALESCE(ins_paid_no835, 0) > 0 AND first_ins_paid IS NOT NULL AND svc IS NOT NULL
                                 AND payer_group IS NOT NULL"""):
        if n is not None and 0 <= n <= 730:
            by[grp].append(int(n))
    for grp, xs in by.items():
        # a payer whose payments arrive without an 835: most of them (a payer that sends 835s for most of its claims keeps
        # their answer time; its few paper checks are no reason to hold back the rest)
        if len(xs) >= NO835_MIN_LINES and len(xs) >= NO835_SHARE * max(paid.get(grp, 0), 1):
            xs.sort()
            out[grp] = min(xs[min(len(xs) - 1, int(round(0.95 * (len(xs) - 1))))], LONGEST_WAIT)
    return out


# ============================================================================================================ states
def facts(conn: sqlite3.Connection, items: list[dict]) -> dict[str, dict]:
    """The facts guard JLM's state rules read beyond states.facts_of's (gathered in bulk, once per chunk of items):
    {finding id: {'global': the same service adjudicated as global on another claim (C18, K7), 'sends': the same
    service's 837 sends on the patient's other bills (O), 'first_837': the store's first 837 (O), 'shared': the patients
    an 835 claim id carries (T), 'own_bill': whether a bill of the practice carries the line (T), 'auth': whether a claim
    sent carries an authorization number (C16), 'twin': the patient's earlier EMA claim that carried every code of this one at
    the same charges and was paid (C16)}}."""
    out: dict[str, dict] = {f["finding_id"]: {} for f in items}
    try:
        _global_facts(conn, items, out)
        _parts_billed_facts(conn, items, out)
        _timely_facts(conn, items, out)
        _shared_facts(conn, items, out)
        _auth_facts(conn, items, out)
        _twin_facts(conn, items, out)
        _postop_facts(conn, items, out)
    except sqlite3.Error as exc:
        from . import runlog
        runlog.caught(exc, "stakes:facts", level="warning")      # without them the items keep their usual states
    return out


def _bill(pcn: Any) -> str | None:
    from .states import bill_of
    return bill_of(pcn)


def _split_codes(conn: sqlite3.Connection) -> frozenset:
    try:
        from .ema_checks import split_codes_kept
        return split_codes_kept(conn)
    except sqlite3.Error as exc:
        from . import runlog
        runlog.caught(exc, "stakes:split_codes", level="warning")
        return frozenset()


GLOBAL_SIGNALS = ("EMA_DENIED", "NO_ANSWER", "DENIED_OTHER", "PROCEDURE_BUNDLED")
CLAIM_GLOBAL_SIGNALS = ("EMA_DENIED", "NO_ANSWER")       # an item about a whole claim: every line it lists is asked


def claim_lines(f: dict) -> list[tuple]:
    """The lines an item about a whole claim lists, as (code, date of service, charge, what it is worth) in cents: the
    evidence's 'lines' (a claim no payer answered: [code, date, charge, priced amount, ...]; EMA's denial: [code, date,
    charge, ...] with 'line_expected' beside them), else the item's one code. A worth nothing gave is None."""
    ev = _ev(f)
    lines = [ln for ln in ev.get("lines") or [] if isinstance(ln, (list, tuple)) and len(ln) >= 2 and ln[0]]
    dos = str(f.get("service_date") or "")[:10]
    if not lines:
        return [(f.get("procedure_code"), dos, f.get("charge_cents"), f.get("shortfall_cents"))]
    per = ev.get("line_expected") if f.get("signal") == "EMA_DENIED" and isinstance(ev.get("line_expected"), list) else None
    out = []
    for i, ln in enumerate(lines):
        charge = ln[2] if len(ln) > 2 and isinstance(ln[2], (int, float)) and not isinstance(ln[2], bool) else None
        if per is not None:
            worth = per[i] if i < len(per) else None
        else:
            worth = ln[3] if f.get("signal") == "NO_ANSWER" and len(ln) > 3 else None
        worth = int(worth) if isinstance(worth, (int, float)) and not isinstance(worth, bool) else None
        out.append((str(ln[0]), str(ln[1] or dos)[:10], charge, worth))
    return out


def _bill_lines(conn: sqlite3.Connection, bill: str, cols: str) -> list:
    """The remittance lines of one bill, on any submission (`cols` of l, its claim c and its remittance t; a superseded copy
    aside), by claim id and as filed. Read by its claims: both hosts' stores have an index on a claim's id and on a line's
    claim, and the serverless image has none on the id a line repeats, where each look read every line on file (CROSS JOIN
    keeps that order). A caller leaves out another bill whose id starts with this one's (_bill)."""
    return conn.execute(f"""SELECT {cols} FROM claims c CROSS JOIN lines l ON l.claim_key = c.claim_key
                            CROSS JOIN transactions t ON t.transaction_key = l.transaction_key
                            WHERE c.patient_control_number >= ? AND c.patient_control_number < ? AND COALESCE(t.superseded, 0) = 0
                            ORDER BY c.patient_control_number, l.rowid""", (bill, bill + "~")).fetchall()


def kept_back(conn: sqlite3.Connection) -> dict[str, str]:
    """{835 line: the day it was taken} of the payments of which nothing stands any more: what an insurer kept back from a later check by an entry
    that names the claim (detect._save_taken's ledger). Most insurers send no reversal beside such an entry, so the answer itself still reads as paid."""
    from .states import _table as has
    if not has(conn, "ledger_taken"):
        return {}
    return {r[0]: str(r[1] or "")[:10] for r in conn.execute(
        "SELECT line_key, taken_on FROM ledger_taken WHERE COALESCE(taken_cents, 0) > 0 AND COALESCE(standing_cents, 0) <= 0")}


def _standing(rows: list[dict], kept: Container[str] = ()) -> list[dict]:
    """The answers to one service on one bill that still stand: each reversal (claim status 22, or a negative charge or
    payment) takes back the answer it repeats below zero, the one of its charge, of the same payment first, the newest
    before it (one of its own day where none is older). Read by the pairs, never by what the amounts leave: many reversals
    name no allowed amount, or name what the payer had paid (a Medicare Advantage plan's is 2 percent under its answer's
    own, the sequestration), and 78 cents left of an answer taken back whole read as the service allowed. A reversal with
    no answer of its charge on file takes nothing back. An answer whose payment the payer kept back whole from a later check
    (`kept`: kept_back) stands no more either. Rows: {charge, paid, allowed, date, status, line, ...}."""
    left, back = [], []
    for x in rows:
        if x.get("line") in kept:
            continue
        gone = str(x.get("status") or "") == "22" or (x.get("charge") or 0) < 0 or (x.get("paid") or 0) < 0
        (back if gone else left).append(x)
    for r in sorted(back, key=lambda x: str(x.get("date") or "")):
        day = str(r.get("date") or "")
        same = [x for x in left if abs(x.get("charge") or 0) == abs(r.get("charge") or 0) and str(x.get("date") or "") <= day]
        if same:
            gone = max(same, key=lambda x: ((x.get("paid") or 0) == -(r.get("paid") or 0), str(x.get("date") or "") < day,
                                            str(x.get("date") or "")))
            left = [x for x in left if x is not gone]
    return left


def _held(rows: list[dict], kept: Container[str] = ()) -> tuple[int, int]:
    """(paid, allowed) of the answers that still stand (_standing): both 0 where the service holds no money on that bill."""
    left = _standing(rows, kept)
    return sum(max(0, x.get("paid") or 0) for x in left), sum(max(0, x.get("allowed") or 0) for x in left)


def _global_facts(conn: sqlite3.Connection, items: list[dict], out: dict) -> None:
    """C18, K7: for a part (-26 or -TC) of a code billed in parts, the same patient's same code and date adjudicated as the
    whole service (no 26 or TC) on another claim, for at least as many units: paid, or allowed and put on the patient. An
    item about one line (K7's B20) asks it of that line: 'global'. An item about a whole claim (C18's EMA denial, a claim
    no payer answered) asks it of every line the claim lists (JLM follow-up 2: a claim of 88305-26 and 88312-26 is not
    answered by 88305's global alone): 'global' only when every line with money on it is a part so answered; when some
    are and others are still owed, 'global_part': the parts answered, and what the lines still owed are worth (the item
    stays listed for them, at that amount). A line billed at nothing is owed nothing either way. A bill's answers are
    summed whole, under any member id: a payer can send its reversal of an answer under another id than the answer, and
    the reversal cancels it. A claim id of another bill that only begins with this one's (another patient's) is never
    read as this bill's. An answer the payer took back is none (_standing)."""
    cand = [f for f in items if f.get("signal") in GLOBAL_SIGNALS and f.get("procedure_code") and f.get("service_date")]
    if not cand or not _table(conn, "lines") or not _table(conn, "claims"):
        return
    split = _split_codes(conn)
    if not split:
        return
    have_837 = _table(conn, "lines_837") and _table(conn, "claims_837")
    # each item's parts {(code, date): units}, its patient, and the claim and bill an answer must not come from: its own 835
    # line (K7's B20), else every line of its bill's 837 (C18's EMA denial, a claim no payer answered)
    want: dict[str, dict] = {}
    for f in cand:
        if f.get("line_key"):
            if str(f.get("procedure_code")).upper() not in split:
                continue
            r = conn.execute("""SELECT l.modifiers, COALESCE(l.paid_units, l.original_units, 1), c.patient_id, l.claim_key
                                FROM lines l JOIN claims c ON c.claim_key = l.claim_key WHERE l.line_key = ?""",
                             (f["line_key"],)).fetchone()
            if r and {"26", "TC"} & _mods(r[0]) and r[2]:
                want[f["finding_id"]] = {"parts": {(f["procedure_code"], str(f["service_date"])[:10]): float(r[1] or 1)},
                                         "pids": {str(r[2]).strip()}, "claim": r[3], "bill": _bill(f.get("patient_control_number")),
                                         "lines": None}
        elif f.get("signal") in CLAIM_GLOBAL_SIGNALS and have_837:
            b = _bill(f.get("patient_control_number"))
            lines = claim_lines(f)
            mine = {(str(c), d) for c, d, _ch, _w in lines if str(c).upper() in split}
            if not b or not mine:
                continue
            # a part's units: the most any one send of the bill carried for its code and date (two lines of 88305-TC on one
            # 837 are one part of 2 units; the same line sent again is not two)
            per_send: dict[tuple, dict] = defaultdict(lambda: defaultdict(float))
            subs: set[str] = set()
            for key837, code, mods, units, dos, sub, pcn in conn.execute(
                    """SELECT c.claim_837_key, l.procedure_code, l.modifiers, l.units, COALESCE(l.service_date, c.service_date),
                              c.subscriber_id, l.patient_control_number
                       FROM lines_837 l JOIN claims_837 c ON c.claim_837_key = l.claim_837_key
                       WHERE l.patient_control_number >= ? AND l.patient_control_number < ?
                         AND TRIM(COALESCE(c.frequency_code, '')) <> '8'""", (b, b + "~")):
                if _bill(pcn) != b:
                    continue            # another bill whose id starts with this one's (another patient's claim)
                k = (str(code or ""), str(dos or "")[:10])
                if k in mine and {"26", "TC"} & _mods(mods) and sub and str(sub).strip():
                    per_send[k][key837] += float(units or 1)
                    subs.add(str(sub).strip())
            parts = {k: max(v.values()) for k, v in per_send.items()}
            if parts:
                want[f["finding_id"]] = {"parts": parts, "pids": subs, "claim": None, "bill": b, "lines": lines}
    if not want:
        return
    _temp(conn, "jl_gp", ["pid TEXT PRIMARY KEY"], [(p,) for w in want.values() for p in sorted(w["pids"])])
    # a line's date of service, else its claim's (a remittance that dates the claim only), as the detection run reads it
    rows = conn.execute("""SELECT TRIM(c.patient_id), l.procedure_code, COALESCE(l.service_date, c.statement_from), l.modifiers,
                                  l.paid_cents, l.allowed_cents,
                                  COALESCE(l.paid_units, l.original_units, 1), t.payment_date, t.payer_name, l.claim_key,
                                  l.patient_control_number, l.line_key, l.charge_cents, c.claim_status_code
                           FROM claims c JOIN temp.jl_gp p ON p.pid = TRIM(c.patient_id)
                           JOIN lines l ON l.claim_key = c.claim_key JOIN transactions t ON t.transaction_key = l.transaction_key
                           WHERE COALESCE(t.superseded, 0) = 0""").fetchall()
    _drop(conn, "jl_gp")
    # a claim's answers are read whole, under any member id: the payer can send its reversal of an answer under another id
    # than the answer (Anthem's processing of a void comes under the id with its prefix), and the reversal cancels it
    seen = {r[11] for r in rows}
    for b in sorted({_bill(r[10]) for r in rows if r[10] and not {"26", "TC"} & _mods(r[3])}):
        rows += [r for r in _bill_lines(conn, b, """TRIM(c.patient_id), l.procedure_code, COALESCE(l.service_date, c.statement_from),
                      l.modifiers, l.paid_cents, l.allowed_cents, COALESCE(l.paid_units, l.original_units, 1), t.payment_date,
                      t.payer_name, l.claim_key, l.patient_control_number, l.line_key, l.charge_cents, c.claim_status_code""")
                 if r[11] not in seen and _bill(r[10]) == b]
    by: dict[tuple, list] = defaultdict(list)        # (bill, code, date): the whole service's answers on the bill
    mine: dict[tuple, set] = defaultdict(set)        # (member id, code, date): the bills that member id's answers are on
    for pid, code, dos, mods, paid, allowed, units, paid_on, payer, ck, pcn, lk, charge, status in rows:
        if {"26", "TC"} & _mods(mods):
            continue
        k = (_bill(pcn) or ck, code, str(dos or "")[:10])
        by[k].append({"paid": paid or 0, "allowed": allowed or 0, "units": float(units or 1), "date": paid_on, "payer": payer,
                      "claim": ck, "bill": _bill(pcn), "line": lk, "charge": charge or 0, "status": status})
        mine[(pid, k[1], k[2])].add(k[0])
    kept = kept_back(conn)
    by = {k: _standing(v, kept) for k, v in by.items()}
    from .detect import _no_charge
    for f in cand:
        w = want.get(f["finding_id"])
        if not w:
            continue
        answered: dict[tuple, dict] = {}
        for (code, dos), need in sorted(w["parts"].items()):
            keys = sorted({bk for pid in sorted(w["pids"]) for bk in mine.get((pid, code, dos), ())})
            xs = [x for bk in keys for x in by.get((bk, code, dos), [])
                  if x["claim"] != w["claim"] and (not w["bill"] or x["bill"] != w["bill"])]
            paid, allowed = sum(x["paid"] for x in xs), sum(x["allowed"] for x in xs)
            units = sum(x["units"] for x in xs if x["paid"] > 0 or x["allowed"] > 0)
            if xs and (paid > 0 or allowed > 0) and units >= need:
                first = min((x for x in xs if x["paid"] > 0 or x["allowed"] > 0), key=lambda x: str(x["date"] or ""))
                answered[(code, dos)] = {"code": code, "service_date": dos, "paid_cents": paid, "allowed_cents": allowed,
                                         "units": units, "date": first["date"], "payer": first["payer"], "line": first["line"],
                                         "part_units": need}
        if not answered:
            continue
        parts = [answered[k] for k in sorted(answered)]
        if w["lines"] is None:
            out[f["finding_id"]]["global"] = dict(parts[0])
            continue
        lines = w["lines"]
        left = [ln for ln in lines if (ln[0], ln[1]) not in answered and not _no_charge(ln[2])]
        if not left:
            out[f["finding_id"]]["global"] = dict(parts[0], parts=parts)
            continue
        # what is still owed: the lines the global does not answer, never more than the item itself is worth
        worth = sum(ln[3] for ln in left if ln[3] is not None)
        size = f.get("shortfall_cents")
        out[f["finding_id"]]["global_part"] = {
            "parts": parts, "left_cents": max(0, min(worth, int(size)) if size is not None else worth),
            "left_codes": sorted({ln[0] for ln in left}), "unsized_codes": sorted({ln[0] for ln in left if ln[3] is None}),
            "answered_cents": sum(ln[3] or 0 for ln in lines if (ln[0], ln[1]) in answered)}


PARTS = ("26", "TC")


def _item_services(conn: sqlite3.Connection, f: dict) -> list[tuple] | None:
    """The services an item is about, as (code, date of service, modifiers, units), each billed with money on it: its own
    835 line; every line of its 835 claim (an item about a whole claim); else the lines of the newest 837 the practice sent
    under its claim id (an EMA denial, a claim no payer answered). None when they cannot be read for certain: no line, no
    date, or a line whose code the payer changed (the code billed is then not the one answered)."""
    q = """SELECT l.procedure_code, l.original_procedure_code, l.modifiers, COALESCE(l.service_date, c.statement_from),
                  COALESCE(l.original_units, l.paid_units, 1), l.charge_cents
           FROM lines l JOIN claims c ON c.claim_key = l.claim_key WHERE """
    if f.get("line_key"):
        rows = conn.execute(q + "l.line_key = ?", (f["line_key"],)).fetchall()
    elif f.get("claim_key"):
        rows = conn.execute(q + "l.claim_key = ?", (f["claim_key"],)).fetchall()
    else:
        pcn = f.get("patient_control_number")
        if not pcn:
            return None
        sends = conn.execute("""SELECT claim_837_key FROM claims_837 WHERE patient_control_number = ?
                                  AND TRIM(COALESCE(frequency_code, '')) <> '8' AND bht_created IS NOT NULL
                                ORDER BY bht_created DESC, claim_837_key DESC LIMIT 1""", (pcn,)).fetchone()
        if not sends:
            return None
        rows = [(code, None, mods, dos, units, charge) for code, mods, dos, units, charge in conn.execute(
            """SELECT l.procedure_code, l.modifiers, COALESCE(l.service_date, c.service_date), COALESCE(l.units, 1), l.charge_cents
               FROM lines_837 l JOIN claims_837 c ON c.claim_837_key = l.claim_837_key
               WHERE l.patient_control_number = ? AND l.claim_837_key = ?""", (pcn, sends[0]))]
    out = []
    for code, orig, mods, dos, units, charge in rows:
        if not (charge or 0) > 0:
            continue                    # a line billed at nothing is owed nothing either way
        if not code or not dos or (orig and str(orig).strip() and str(orig).strip().upper() != str(code).strip().upper()):
            return None
        out.append((str(code).strip().upper(), str(dos)[:10], _mods(mods), float(units or 1)))
    return out or None


def _parts_billed_facts(conn: sqlite3.Connection, items: list[dict], out: dict) -> None:
    """C18 the other way round (sweep 3): the whole service (a code the practice bills in parts, billed with neither 26 nor
    TC) that the practice billed again as both its parts on its other bills: for every service of the item with money on
    it, the same person's 837s of the code and date with 26 and with TC under another claim id, each part for at least as
    many units, first sent after the whole service's newest send (to any payer, under any claim id; a void is no send;
    nothing is said when no send of it is on file), each part followed on its own claims (_part_followed: answered with
    money, or an item of its own still open). The whole service's answer (a denial, the payer's processing of the
    practice's void, a claim no payer answered) then asks for nothing more: 'parts_billed'. Nothing is said when one
    service of the item is not so billed again, when a part was sent before the whole service or only one part was sent,
    when a part is followed on none of its claims, when any answer of the whole service still holds money (paid or
    allowed, net of its reversals: the payer has not processed the void, and C18 closes the parts on it), or when the
    person cannot be told for certain: the same subscriber id, and the same keyed name and birth date (else the same keyed
    name) on both 837s. A claim id of another bill that only begins with this one's (another patient's) is never read as
    this bill's."""
    cand = [f for f in items if ((f.get("category") or "") in MONEY or (f.get("signal") or "") in (*CLAIM_ITEMS, "TAKEBACK"))
            and f.get("patient_control_number")]
    if not cand or not _table(conn, "lines_837") or not _table(conn, "claims_837") or not _table(conn, "lines"):
        return
    split = _split_codes(conn)
    if not split:
        return
    # each candidate's services (all of them a whole service of a split code) and the person its own bill's 837s name
    want: dict[str, dict] = {}
    for f in cand:
        codes = {str(c).strip().upper() for c in ([f.get("procedure_code")] + list(_ev(f).get("codes") or [])
                                                 + [ln[0] for ln in claim_lines(f)]) if c}
        if codes and not codes & split:
            continue                    # an item with no code of its own (no 835) is read from its 837 below
        svcs = _item_services(conn, f)
        if not svcs or any(code not in split or set(PARTS) & mods for code, _d, mods, _u in svcs):
            continue
        b = _bill(f.get("patient_control_number"))
        me = {"subs": set(), "pks": set(), "pats": set()}
        for sub, pk, pat, pcn in conn.execute("""SELECT TRIM(subscriber_id), person_key, patient_key, patient_control_number
                                                 FROM claims_837
                                                 WHERE patient_control_number >= ? AND patient_control_number < ?""", (b, b + "~")):
            if _bill(pcn) != b:
                continue                # another bill whose id starts with this one's (another patient's claim)
            if sub:
                me["subs"].add(sub)
            if pk is not None:
                me["pks"].add(pk)
            if pat is not None:
                me["pats"].add(pat)
        if not me["subs"] or not (me["pks"] or me["pats"]):
            continue                    # no 837 of the bill names the person: nothing can be said for certain
        need: dict[tuple, float] = defaultdict(float)
        for code, dos, _m, units in svcs:
            need[(code, dos)] += units
        want[f["finding_id"]] = {"f": f, "bill": b, "me": me, "need": dict(need)}
    if not want:
        return
    _temp(conn, "jl_pb", ["sub TEXT PRIMARY KEY"], [(s,) for w in want.values() for s in sorted(w["me"]["subs"])])
    rows = conn.execute("""SELECT TRIM(c.subscriber_id), c.person_key, c.patient_key, c.patient_control_number, c.bht_created,
                                  TRIM(COALESCE(c.frequency_code, '')), c.payer_name, l.procedure_code, l.modifiers, l.units,
                                  COALESCE(l.service_date, c.service_date)
                           FROM claims_837 c JOIN temp.jl_pb p ON p.sub = TRIM(c.subscriber_id)
                           JOIN lines_837 l ON l.patient_control_number = c.patient_control_number
                                           AND l.claim_837_key = c.claim_837_key
                           WHERE c.bht_created IS NOT NULL""").fetchall()
    _drop(conn, "jl_pb")
    by: dict[tuple, list] = defaultdict(list)
    for sub, pk, pat, pcn, bht, freq, payer, code, mods, units, dos in rows:
        if freq == "8" or not code or not dos:
            continue                    # a void cancels a claim; it bills nothing
        by[(sub, str(code).strip().upper(), str(dos)[:10])].append(
            {"pk": pk, "pat": pat, "pcn": pcn, "bill": _bill(pcn), "date": str(bht)[:10], "payer": payer, "mods": _mods(mods),
             "units": float(units or 1), "key": (pcn, str(bht))})
    for fid, w in want.items():
        f, me = w["f"], w["me"]

        def same_person(x: dict) -> bool:
            if x["pk"] is not None and me["pks"]:
                return x["pk"] in me["pks"]
            return x["pat"] is not None and x["pat"] in me["pats"]

        services = []
        for (code, dos), units in sorted(w["need"].items()):
            xs = [x for sub in sorted(me["subs"]) for x in by.get((sub, code, dos), []) if same_person(x)]
            whole = [x["date"] for x in xs if not set(PARTS) & x["mods"]]
            if not whole:
                break                   # no send of the whole service on file: when it was last billed is not known
            since = max(whole)
            parts = []
            for p in PARTS:
                per_send: dict[tuple, dict] = {}
                for x in xs:
                    if x["mods"] & set(PARTS) == {p} and x["bill"] != w["bill"] and x["date"] > since:
                        s = per_send.setdefault(x["key"], {"date": x["date"], "pcn": x["pcn"], "payer": x["payer"], "units": 0.0,
                                                           "bill": x["bill"]})
                        s["units"] += x["units"]
                # a part sent before the whole service's newest send is not its rebill: that send must not be one of them
                if any(x["mods"] & set(PARTS) == {p} and x["bill"] != w["bill"] and x["date"] <= since for x in xs):
                    break
                full = [s for s in per_send.values() if s["units"] >= units]
                if not full:
                    break
                # the part must be followed on its own claims: else closing the whole service leaves the service owed on
                # no item (the never-answered pass can read the whole service's own answer, paid and then taken back, as
                # the visit's answer, and raise no item for a part no payer answered)
                followed = _part_followed(conn, code, dos, p, sorted({s["bill"] for s in per_send.values()}))
                if followed is None:
                    break
                first = min(full, key=lambda s: (s["date"], str(s["pcn"])))
                parts.append({"part": p, "date": first["date"], "claim": first["pcn"], "payer": first["payer"], "units": first["units"],
                              "followed": followed})
            if len(parts) != len(PARTS):
                break
            # never while an answer of the whole service holds money: C18 reads it as the parts' answer and closes them, and
            # with both closed the service would be owed on no item (a void the payer has not processed leaves it standing)
            bills = [w["bill"]] + sorted({x["bill"] for x in xs if set(PARTS) & x["mods"]})
            if not _whole_unpaid(conn, code, dos, _member_ids(conn, bills, me["subs"])):
                break
            services.append({"code": code, "service_date": dos, "units": units, "since": since, "parts": parts})
        else:
            if services:
                out[fid]["parts_billed"] = {"services": services, "date": max(p["date"] for s in services for p in s["parts"])}


def _member_ids(conn: sqlite3.Connection, bills: list, subs: set) -> set[str]:
    """Every member id an answer of these bills can be read under: their 835 claims' and every 837 send's (a void's too)."""
    ids = {str(s).strip() for s in subs if s and str(s).strip()}
    for b in sorted({b for b in bills if b}):
        for sql in ("SELECT DISTINCT TRIM(patient_id), patient_control_number FROM claims "
                    "WHERE patient_control_number >= ? AND patient_control_number < ?",
                    "SELECT DISTINCT TRIM(subscriber_id), patient_control_number FROM claims_837 "
                    "WHERE patient_control_number >= ? AND patient_control_number < ?"):
            # a bill whose id starts with this one's is another patient's: its member ids are never this bill's
            ids |= {r[0] for r in conn.execute(sql, (b, b + "~")) if r[0] and _bill(r[1]) == b}
    return ids


def _whole_unpaid(conn: sqlite3.Connection, code: str, dos: str, pids: set) -> bool:
    """True when no answer of the whole service (the code and date with neither 26 nor TC) holds money on any bill an
    answer under these member ids is on: of each such bill's answers (a claim's, with no bill), under any member id, none
    that stands paid or allowed anything, a reversal, or an entry that kept its payment back, cancelling it (_standing). Read as C18 reads
    them (_global_facts: a part is answered when the answers on another such bill hold money), so the two can never both
    close one service: any set C18 sums is a union of these bills."""
    on: dict[str, list] = defaultdict(list)
    mine: set[str] = set()
    for pid, pcn, ck, mods, paid, allowed, d, charge, status, day, lk in conn.execute(
            """SELECT TRIM(c.patient_id), l.patient_control_number, l.claim_key, l.modifiers, l.paid_cents, l.allowed_cents,
                      COALESCE(l.service_date, c.statement_from), l.charge_cents, c.claim_status_code, t.payment_date, l.line_key
               FROM lines l JOIN claims c ON c.claim_key = l.claim_key JOIN transactions t ON t.transaction_key = l.transaction_key
               WHERE l.procedure_code IN (?, ?) AND COALESCE(t.superseded, 0) = 0""", (code, code.lower())):
        if str(d or "")[:10] != dos or set(PARTS) & _mods(mods):
            continue
        k = _bill(pcn) or ck
        on[k].append({"charge": charge, "paid": paid, "allowed": allowed, "date": day, "status": status, "line": lk})
        if pid in pids:
            mine.add(k)
    kept = kept_back(conn)
    return not any(any(_held(on[k], kept)) for k in mine)


def _part_followed(conn: sqlite3.Connection, code: str, dos: str, part: str, bills: list) -> dict | None:
    """How a part billed again (code, date and 26 or TC) is followed on its own claims (these bills): the answers to them
    hold money for it (its lines of the code and date with its modifier that no reversal took back, _standing: paid, or
    allowed and put on the patient), else an item of one of them is still open for it (status open, in progress or appealed, still found:
    an item of the code that is not the other part's, or a whole claim's item listing the code on the date, or listing no
    code at all). None when neither: a part no answer and no open item follows (no answer on file, a payment taken back,
    a denial whose item was closed, dismissed or is no longer found, an item of another code). A claim id of another bill
    that only begins with one of these (another patient's) is never read as one of them."""
    paid = allowed = 0
    last, kept = None, kept_back(conn)
    for b in bills:
        rows = []
        for pcn, pc, mods, pd, al, d, on, ch, st, lk in _bill_lines(
                conn, b, """l.patient_control_number, l.procedure_code, l.modifiers, l.paid_cents, l.allowed_cents,
                            COALESCE(l.service_date, c.statement_from), t.payment_date, l.charge_cents, c.claim_status_code, l.line_key"""):
            if _bill(pcn) == b and pc in (code, code.lower()) and str(d or "")[:10] == dos and _mods(mods) & set(PARTS) == {part}:
                rows.append({"charge": ch, "paid": pd, "allowed": al, "date": on, "status": st, "line": lk})
        for x in _standing(rows, kept):
            if (x["paid"] or 0) > 0 or (x["allowed"] or 0) > 0:
                paid, allowed = paid + max(0, x["paid"] or 0), allowed + max(0, x["allowed"] or 0)
                last = max(last or "", str(x["date"] or "")[:10]) or None
    if paid > 0 or allowed > 0:
        return {"how": "answer", "paid_cents": int(paid), "allowed_cents": int(allowed), "date": last}
    posted = _priced_in_ema(conn, code, dos, bills)
    if posted:
        return posted
    other = set(PARTS) - {part}
    held = ("""SELECT patient_control_number, procedure_code, modifiers, evidence, first_seen FROM temp.jl_run
               WHERE patient_control_number >= ? AND patient_control_number < ? ORDER BY first_seen, finding_id""" if _run_held(conn) else
            """SELECT patient_control_number, procedure_code, modifiers, evidence, first_seen FROM findings
               WHERE patient_control_number >= ? AND patient_control_number < ? AND status IN ('open', 'in_progress', 'appealed')
                 AND COALESCE(stale, 0) = 0 ORDER BY first_seen, finding_id""")
    for b in bills:
        for pcn, pc, mods, ev, first in conn.execute(held, (b, b + "~")):
            if _bill(pcn) != b or _mods(mods) & other:
                continue
            if pc:
                if str(pc).strip().upper() != code:
                    continue
            else:
                e = _ev({"evidence": ev})
                pairs = [(str(x[0]).strip().upper(), str(x[1] or "")[:10]) for x in (e.get("unpaid") or []) + (e.get("lines") or [])
                         if isinstance(x, (list, tuple)) and len(x) >= 2 and x[0]]
                codes = {str(x).strip().upper() for x in e.get("codes") or [] if x}
                if pairs and not any(c == code and (not d or d == dos) for c, d in pairs):
                    continue
                if not pairs and codes and code not in codes:
                    continue
            return {"how": "item", "date": str(first or "")[:10] or None}
    return None


def hold_run(conn: sqlite3.Connection, items: list[dict], today: str | None = None) -> None:
    """The items a detection run holds while it decides their states, for _part_followed: one it raised this very run is in no table yet, and the
    whole service its part replaced would have stayed listed until the next run (let_run_go drops them)."""
    rows = []
    for f in items:
        if f.get("patient_control_number") and (f.get("status") or "open") in ("open", "in_progress", "appealed") and not f.get("stale"):
            e = _ev(f)
            rows.append((f["finding_id"], f["patient_control_number"], f.get("procedure_code"), f.get("modifiers"),
                         json.dumps({k: e[k] for k in ("unpaid", "lines", "codes") if e.get(k)}), str(f.get("first_seen") or today or "")[:10] or None))
    _temp(conn, "jl_run", ["finding_id TEXT", "patient_control_number TEXT", "procedure_code TEXT", "modifiers TEXT", "evidence TEXT", "first_seen TEXT"], rows)
    conn.execute("CREATE INDEX temp.jl_run_pcn ON jl_run(patient_control_number)")


def let_run_go(conn: sqlite3.Connection) -> None:
    _drop(conn, "jl_run")


def _run_held(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_temp_master WHERE name = 'jl_run'").fetchone() is not None


def _priced_in_ema(conn: sqlite3.Connection, code: str, dos: str, bills: list) -> dict | None:
    """The answer EMA holds to a service on one of these bills where no remittance reached RemitWatch: money paid, or a price under the charge
    that the insurer put on the patient (EMA shows the whole charge as allowed where it holds no price). A part of a service answered on paper
    was read as answered by nobody, so the whole service it replaced stayed on the list at its whole price (1 Jan 2027)."""
    if not _table(conn, "ema_lines"):
        return None
    for b in bills:
        for lk in sorted(claim_numbers.links_of(conn, b)):
            r = conn.execute("""SELECT SUM(COALESCE(ins_paid, 0)), SUM(CASE WHEN COALESCE(allowed, 0) < COALESCE(charges, 0) THEN COALESCE(allowed, 0) ELSE 0 END),
                                       MAX(last_ins_paid), MAX(last_posted)
                                FROM ema_lines WHERE link = ? AND svc = ? AND cpt = ? AND COALESCE(status_class, '') <> 'void'""", (lk, dos, code)).fetchone()
            if r and ((r[0] or 0) > 0 or (r[1] or 0) > 0):
                return {"how": "answer", "paid_cents": max(0, int(r[0] or 0)), "allowed_cents": max(int(r[0] or 0), int(r[1] or 0)),
                        "date": str(r[2] or r[3] or "")[:10] or None, "source": "ema"}
    return None


def _timely_codes(f: dict) -> list[str]:
    """The codes a timely-filing denial is about on its date of service: its own code; for a whole claim's item, the codes
    it lists unpaid (its codes when it lists none; an EMA denial's lines). None when a whole claim's item lists a service of
    another date (its first-filing limit is not the item's)."""
    if f.get("procedure_code"):
        return [str(f["procedure_code"])]
    ev, dos = _ev(f), str(f.get("service_date") or "")[:10]
    pairs = [p for p in ev.get("unpaid") or [] if isinstance(p, (list, tuple)) and len(p) == 2 and p[0]]
    if any(p[1] and str(p[1])[:10] != dos for p in pairs):
        return []
    got = sorted({str(p[0]) for p in pairs}) or sorted({str(c) for c in ev.get("codes") or [] if c})
    return got or sorted({str(ln[0]) for ln in ev.get("lines") or [] if isinstance(ln, (list, tuple)) and ln and ln[0]})


def _held_through(boxes: list[dict], dos: str) -> str | None:
    """The last day through which EMA's Production reports on file hold every posting of a service date: an export by
    service date that covers it holds them up to its as_of; exports by posted date carry that on while they meet, day after
    day. None when no report holds the service's first days. Past that day an earlier charge entry, voided since, could
    hide: the entry EMA shows proves nothing before it (P5, as the 837 rule asks that the 837s reach back)."""
    held = max((str(b.get("as_of") or "")[:10] for b in boxes if b.get("scope") != "posted" and b.get("as_of")
                and str(b.get("svc_lo") or "~")[:10] <= dos <= str(b.get("svc_hi") or "")[:10]), default=None)
    nxt = _add(held, 1) if held else dos            # the first day no report holds yet
    for lo, hi in sorted((str(b.get("posted_lo") or "")[:10], str(b.get("posted_hi") or "")[:10]) for b in boxes
                         if b.get("scope") == "posted" and b.get("posted_lo") and b.get("posted_hi")):
        if not nxt or lo > nxt:
            break                                   # a gap: what was posted in it is not on file
        if hi >= nxt:
            held, nxt = hi, _add(hi, 1)
    return held


def _charge_entry_facts(conn: sqlite3.Connection, cand: list[dict], out: dict) -> None:
    """Sweep fix 2, P5: for a timely-filing denial, the day each of its codes was first charged in EMA for the patient on
    the date of service, on any of the patient's EMA claims (EMA's keyed person; a voided or re-created claim counts, so
    the earliest entry wins): out[fid]['ema_charge'] = {code: first day, or None where EMA holds no such line}, and
    out[fid]['ema_held_through'], the last day EMA's reports on file hold every posting of the service (_held_through).
    The practice bills from EMA, so no claim of the service left before that day. Read in one pass over EMA's lines for all
    the items (the lines carry no index by person)."""
    if not cand or not _table(conn, "ema_lines") or not {"link", "svc", "cpt", "person", "first_charge_posted",
                                                          "first_posted"} <= _cols(conn, "ema_lines"):
        return
    use_map = _table(conn, "ema_link_map")
    want: dict[str, tuple] = {}                         # fid -> (date, codes, links)
    for f in cand:
        dos, codes = str(f.get("service_date") or "")[:10], _timely_codes(f)
        if not dos or not codes:
            continue
        links: set = set()
        for v in (f.get("ema_link"), _ev(f).get("ema_link")):
            if isinstance(v, int) or (isinstance(v, str) and v.strip().isdigit()):
                links.add(int(v))
        b = _bill(f.get("patient_control_number"))
        if not links and b and use_map:
            links = {r[0] for r in conn.execute("""SELECT link FROM ema_link_map WHERE bill = ? AND COALESCE(conflict, 0) = 0
                                                   AND COALESCE(facility, 0) = 0""", (b,))}
        if links:
            want[f["finding_id"]] = (dos, codes, links)
    if not want:
        return
    from . import ema_reports
    boxes = ema_reports.coverage(conn).get("production") or []
    first = "MIN(SUBSTR(COALESCE(l.first_charge_posted, l.first_posted), 1, 10))"
    # the patient on each item's own EMA claims that day, then every line of that patient, day and code
    _temp(conn, "jl_cl", ["link INTEGER", "svc TEXT"], sorted({(lk, d) for d, _c, ls in want.values() for lk in ls}))
    person: dict[tuple, set] = defaultdict(set)
    for lk, d, pk in conn.execute("""SELECT k.link, k.svc, l.person FROM temp.jl_cl k JOIN ema_lines l
                                     ON l.link = k.link AND l.svc = k.svc WHERE l.person IS NOT NULL"""):
        person[(lk, d)].add(pk)
    of: dict[str, set] = {fid: set().union(*(person.get((lk, d), set()) for lk in ls)) for fid, (d, _c, ls) in want.items()}
    _temp(conn, "jl_cp", ["person INTEGER", "svc TEXT", "cpt TEXT"],
          sorted({(pk, d, c) for fid, (d, cs, _l) in want.items() for pk in of[fid] for c in cs}))
    by_person = {(pk, d, c): day for pk, d, c, day in conn.execute(
        f"""SELECT k.person, k.svc, k.cpt, {first} FROM ema_lines l
            JOIN temp.jl_cp k ON k.person = l.person AND k.svc = l.svc AND k.cpt = l.cpt GROUP BY k.person, k.svc, k.cpt""")}
    _temp(conn, "jl_cc", ["link INTEGER", "svc TEXT", "cpt TEXT"],
          sorted({(lk, d, c) for fid, (d, cs, ls) in want.items() if not of[fid] for lk in ls for c in cs}))
    by_link = {(lk, d, c): day for lk, d, c, day in conn.execute(
        f"""SELECT k.link, k.svc, k.cpt, {first} FROM temp.jl_cc k JOIN ema_lines l
            ON l.link = k.link AND l.svc = k.svc AND l.cpt = k.cpt GROUP BY k.link, k.svc, k.cpt""")}
    _drop(conn, "jl_cl", "jl_cp", "jl_cc")
    for fid, (d, codes, links) in want.items():
        got = {}
        for c in codes:
            days = ([by_person.get((pk, d, c)) for pk in of[fid]] if of[fid] else [by_link.get((lk, d, c)) for lk in links])
            days = [x for x in days if x]
            got[c] = min(days) if days else None
        out[fid]["ema_charge"] = got
        out[fid]["ema_held_through"] = _held_through(boxes, d)


def _timely_facts(conn: sqlite3.Connection, items: list[dict], out: dict) -> None:
    """O: the store's first 837 (an archive that starts after the service could miss the first send), and the same
    service's sends on the patient's other bills (the same subscriber id as the bill's own sends). P5 (sweep fix 2): EMA's
    first charge entry of each code (_charge_entry_facts), and every 837 of the same subscriber and date, the bill's own
    among them ('sends_all'), for a denial no 837 dates or one about a whole claim."""
    tf = [f for f in items if (f.get("signal") == "DENIED_TIMELY_FILING" or str(f.get("carc") or "") == "29") and f.get("service_date")]
    _charge_entry_facts(conn, tf, out)
    if tf and _table(conn, "claims_837") and _table(conn, "lines_837"):
        for f in tf:
            b, codes = _bill(f.get("patient_control_number")), _timely_codes(f)
            if not b or not codes:
                continue
            subs = sorted({str(r[0]).strip() for r in conn.execute(
                "SELECT subscriber_id, patient_control_number FROM claims_837 WHERE patient_control_number >= ? "
                "AND patient_control_number < ? AND subscriber_id IS NOT NULL",
                (b, b + "~")) if r[0] and str(r[0]).strip() and _bill(r[1]) == b})      # never a bill whose id starts with b
            if not subs:
                continue
            out[f["finding_id"]]["sends_all"] = sorted({str(bht)[:10] for bht, freq in conn.execute(
                f"""SELECT c.bht_created, TRIM(COALESCE(c.frequency_code, '')) FROM claims_837 c
                    JOIN lines_837 l ON l.claim_837_key = c.claim_837_key
                    WHERE TRIM(c.subscriber_id) IN ({','.join('?' * len(subs))}) AND l.procedure_code IN ({','.join('?' * len(codes))})
                      AND COALESCE(l.service_date, c.service_date) = ?""", subs + codes + [str(f["service_date"])[:10]])
                if bht and freq != "8"})
    if not tf or not _table(conn, "claims_837") or not _table(conn, "lines_837"):
        return
    first = conn.execute("SELECT MIN(bht_created) FROM claims_837 WHERE bht_created IS NOT NULL").fetchone()[0]
    # where the 835s begin: an archive of answers that reaches back before the service shows any payer that answered an
    # earlier send of the bill (_filed_late's coverage when the 837s begin after the service)
    first_835 = (conn.execute("SELECT MIN(payment_date) FROM transactions WHERE payment_date IS NOT NULL").fetchone()[0]
                 if _table(conn, "transactions") else None)
    for f in tf:
        o = out[f["finding_id"]]
        o["first_837"] = str(first or "")[:10] or None
        o["first_835"] = str(first_835 or "")[:10] or None
        b = _bill(f.get("patient_control_number"))
        if not b or not f.get("procedure_code"):
            continue                # (a whole claim's own sends are the bill's; those of another bill are 'sends_all')
        subs = sorted({str(r[0]).strip() for r in conn.execute(
            "SELECT subscriber_id, patient_control_number FROM claims_837 WHERE patient_control_number >= ? "
            "AND patient_control_number < ? AND subscriber_id IS NOT NULL",
            (b, b + "~")) if r[0] and str(r[0]).strip() and _bill(r[1]) == b})          # never a bill whose id starts with b
        if not subs:
            continue
        sends = []
        for pcn, bht, payer, freq in conn.execute(
                f"""SELECT c.patient_control_number, c.bht_created, c.payer_name, TRIM(COALESCE(c.frequency_code, ''))
                    FROM claims_837 c JOIN lines_837 l ON l.claim_837_key = c.claim_837_key
                    WHERE TRIM(c.subscriber_id) IN ({','.join('?' * len(subs))}) AND l.procedure_code = ?
                      AND COALESCE(l.service_date, c.service_date) = ?""",
                subs + [f["procedure_code"], str(f["service_date"])[:10]]):
            if bht and freq != "8" and _bill(pcn) != b:
                sends.append({"date": str(bht)[:10], "payer": payer})
        o["sends"] = sends


SHARED_MIN = 5                      # an 835 claim id carried by this many patients or more is not one bill (T)


def _shared_facts(conn: sqlite3.Connection, items: list[dict], out: dict) -> None:
    """T: how many patients an 835 claim id carries in the archive, and, for one many share, whether a bill of the
    practice carries the line: an 837 line of the code and date for the patient (the member id of the 835 claim as the
    837's subscriber), or an EMA line of the code and date on the claims EMA ties to it."""
    cand = [f for f in items if f.get("claim_key") and f.get("patient_control_number") and f.get("procedure_code")]
    if not cand:
        return
    pcns = sorted({f["patient_control_number"] for f in cand})
    n_of: dict[str, int] = {}
    for i in range(0, len(pcns), 500):
        part = pcns[i:i + 500]
        for pcn, n in conn.execute(
                f"""SELECT patient_control_number, COUNT(DISTINCT COALESCE(TRIM(patient_id), '') || '|' ||
                           UPPER(COALESCE(TRIM(patient_last), '')) || '|' || UPPER(COALESCE(TRIM(patient_first), '')))
                    FROM claims WHERE patient_control_number IN ({','.join('?' * len(part))}) GROUP BY 1""", part):
            n_of[pcn] = int(n or 0)
    for f in cand:
        n = n_of.get(f["patient_control_number"], 0)
        if n < SHARED_MIN:
            continue
        o = out[f["finding_id"]]
        o["shared"] = n
        own = False
        r = conn.execute("SELECT TRIM(patient_id) FROM claims WHERE claim_key = ?", (f["claim_key"],)).fetchone()
        pid = r[0] if r else None
        if pid and _table(conn, "claims_837") and _table(conn, "lines_837"):
            own = conn.execute("""SELECT 1 FROM claims_837 c JOIN lines_837 l ON l.claim_837_key = c.claim_837_key
                                  WHERE TRIM(c.subscriber_id) = ? AND l.procedure_code = ?
                                    AND COALESCE(l.service_date, c.service_date) = ? LIMIT 1""",
                               (pid, f["procedure_code"], str(f.get("service_date") or "")[:10])).fetchone() is not None
        o["own_bill"] = own


def auth_denial(f: dict) -> bool:
    """A denial for a missing authorization (CO-197, 198, 15 and the like)."""
    return f.get("signal") == "DENIED_AUTH" or str(f.get("carc") or "") in AUTH_REASONS


# an answer that says the number on the claim was missing, invalid or did not apply (CARC 15), that the authorization code
# was invalid (RARC M62), or that the claim does not match the services authorized (RARC N54): a corrected claim with the
# right number, or with what the authorization covers, is what such an answer asks for (the check of 3 Dec 2026)
NUMBER_QUESTIONED_CARCS = frozenset({"15"})
NUMBER_QUESTIONED_RARCS = frozenset({"M62", "N54"})


def number_questioned(carcs: Any, rarcs: Any) -> bool:
    """Whether a payer's reasons (CARCs) or remarks (RARCs) say the authorization number on the claim was wrong for it."""
    up = lambda xs: {c for c in re.split(r"[^A-Z0-9]+", ",".join(str(x) for x in xs or ()).upper()) if c}     # noqa: E731
    return bool(up(carcs) & NUMBER_QUESTIONED_CARCS or up(rarcs) & NUMBER_QUESTIONED_RARCS)


def _answer_codes(fx: dict) -> tuple[set, set]:
    """The item's reasons and remarks: its own, and every adjustment and remark on its own remittance rows (states.own_rows),
    the line's and the claim's, any group."""
    from .states import own_rows
    f = fx["item"]
    carcs, rarcs = {str(f.get("carc") or "")}, {str(f.get("rarc") or "")}
    for x in own_rows(fx):
        carcs |= {str(c) for _g, c, _a in list(x.get("adj") or []) + list(x.get("cadj") or [])}
        rarcs |= {str(c) for c in list(x.get("rmk") or []) + list(x.get("crmk") or [])}
    return carcs, rarcs


def money_or_paid_note(fx: dict) -> str | None:
    """The check of 3 Dec 2026: what states._decide reads after guard JLM and before any window closes an item, which a
    rule that closes an item as lost on a deadline (filed late, P5; an authorization window, P6) must leave to it. EMA shows
    the line settled with money on it (states.settled_in_ema: insurance money another payer may have paid, a share the
    payer's later answer put on the patient, or what the patient paid on a denial that leaves the service on the practice,
    which may be owed back: patient_paid_co), or a billing note read as saying the payer paid, written
    from the payer's answer on (note_says_paid: a person checks EMA first). The rule that lists or closes it with that
    money, or None."""
    from .states import _evidence, settled_in_ema
    if settled_in_ema(fx):
        return "settled_in_ema"
    on = fx["item"].get("payment_date") or ""
    if any(e["kind"] == "note_paid" and (e.get("date") or "") >= on for e in _evidence(fx)):
        return "note_says_paid"
    return None


def _auth_facts(conn: sqlite3.Connection, items: list[dict], out: dict) -> None:
    """C16: whether any claim sent for an EMA authorization denial's bill carries an authorization number. P6 (sweep fix
    2): for an authorization denial from a remittance, the bill's sends (no voids) and how many carry an authorization
    number, with the days of those that do ('auth_sent')."""
    cand = [f for f in items if f.get("signal") == "EMA_DENIED" and str(f.get("carc") or "") in AUTH_REASONS]
    sent = [f for f in items if f.get("signal") != "EMA_DENIED" and f.get("payment_date") and auth_denial(f)]
    if not (cand or sent) or not _table(conn, "claims_837") or "prior_auth" not in _cols(conn, "claims_837"):
        return
    for f in cand:
        b = _bill(f.get("patient_control_number"))
        # an EMA claim no bill of the 837s is tied to: no claim sent for it is on file either
        rows = [r for r in conn.execute("""SELECT prior_auth, patient_control_number FROM claims_837
                                               WHERE patient_control_number >= ? AND patient_control_number < ?""", (b, b + "~"))
                if _bill(r[1]) == b] if b else []           # never a bill whose id starts with b (another patient's claim)
        out[f["finding_id"]]["auth"] = {"sends": len(rows), "with_number": sum(1 for r in rows if r[0] and str(r[0]).strip())}
    for f in sent:
        b = _bill(f.get("patient_control_number"))
        if not b:
            continue
        rows = [(str(bht or "")[:10], bool(pa and str(pa).strip())) for pa, bht, freq, pcn in conn.execute(
                    """SELECT prior_auth, bht_created, TRIM(COALESCE(frequency_code, '')), patient_control_number FROM claims_837
                       WHERE patient_control_number >= ? AND patient_control_number < ?""", (b, b + "~"))
                if freq != "8" and _bill(pcn) == b]         # never a bill whose id starts with b (another patient's claim)
        out[f["finding_id"]]["auth_sent"] = {"sends": len(rows), "with_number": sum(1 for _d, w in rows if w),
                                             "dates": sorted(d for d, w in rows if w and d)}


def person_acted(fx: dict) -> bool:
    """A person did something on the item in RemitWatch: a status, a note or an event of their own, or a fax."""
    from .results import SYSTEM_ACTORS
    rw = fx.get("rw") or {}
    return any((e.get("actor") or "") not in ("",) + tuple(SYSTEM_ACTORS) for e in rw.get("events") or []) \
        or any((x.get("direction") or "out") == "out" for x in rw.get("faxes") or [])


def worked_since_answer(fx: dict) -> bool:
    """Work on the item recorded anywhere the rules read it, on or after its answer (states._work_seen: RemitWatch's
    marks, EMA's claim actions, the A/R's actions and billing notes): whoever did it may hold what the payer asked for."""
    from .states import _evidence, _work_seen
    manual = [e for e in (fx.get("rw") or {}).get("events") or [] if e.get("kind") == "manual"]
    return bool(_work_seen(fx["item"], _evidence(fx), manual)[0])


def auth_on_claim(fx: dict) -> dict | None:
    """P6 (sweep fix 2): an authorization denial from a remittance whose every claim sent (837, no voids) carried an
    authorization number, and nobody worked it (a person's retro authorization, a note, a status or a fax in RemitWatch;
    an appeal, a call or a resubmission EMA or its A/R records since the answer): a corrected claim has nothing new to
    add, so its window is no route. Never when the payer's answer says the number was wrong for the claim (CO-15, M62,
    N54: number_questioned), as a corrected claim with the right one is then what it asks for. The bill's sends
    ('auth_sent'), or None."""
    a = (fx.get("jlm") or {}).get("auth_sent")
    if not isinstance(a, dict) or not a.get("sends") or a.get("with_number") != a.get("sends") or not auth_denial(fx["item"]):
        return None
    if number_questioned(*_answer_codes(fx)):
        return None
    return None if person_acted(fx) or worked_since_answer(fx) else a


TWIN_DAYS = 10                      # a 10-day global period, and the days in which one visit entered twice shows up again


def _postop_facts(conn: sqlite3.Connection, items: list[dict], out: dict) -> None:
    """K9 at the state's time ('postop'), for a visit detection gave no post-op reading (a whole claim's denial of it): an
    office visit billed with no modifier 24 and denied as bundled (CO-97, CO-236, CO-234 or B20 on the item), with no
    procedure that day on the patient's claims, that falls in the global period of the patient's procedure with a 10- or
    90-day global a payer paid or allowed, as detection's postop_of reads it ({'procedure', 'procedure_date', 'global_days',
    'same_clinician'}). The patient's other claims are those of the same member id and first name (patient_claims). A store
    that keeps neither (the dashboard's copy) has none: it shows the state the run stored."""
    from types import SimpleNamespace

    from .codes import EM_CODES, GLOBAL_DAYS
    cand = [f for f in items if str(f.get("procedure_code") or "") in EM_CODES and f.get("category") in ("denial", "bundling")
            and not isinstance(_ev(f).get("postop"), dict) and f.get("claim_key") and f.get("service_date")
            and "24" not in _mods(f.get("modifiers")) and str(f.get("carc") or "") in (BUNDLE_CARCS | {"B20"})]
    if not cand or not _table(conn, "claims") or not _table(conn, "lines") \
            or not {"patient_id", "patient_first"} <= _cols(conn, "claims"):
        return
    others = patient_claims(SimpleNamespace(conn=conn), sorted({f["claim_key"] for f in cand}), "jl_po")
    lcols = _cols(conn, "lines")
    npi = "COALESCE(l.rendering_provider_npi, c.rendering_provider_npi)" if "rendering_provider_npi" in lcols else "c.rendering_provider_npi"
    for f in cand:
        keys = [f["claim_key"]] + list(others.get(f["claim_key"]) or [])
        if len(keys) < 2:
            continue
        dos = str(f["service_date"])[:10]
        rows = conn.execute(f"""SELECT l.claim_key, l.procedure_code, l.service_date, COALESCE(l.paid_cents, 0), COALESCE(l.allowed_cents, 0),
                                       COALESCE(l.modifiers, ''), {npi}
                                FROM lines l JOIN claims c ON c.claim_key = l.claim_key
                                WHERE l.claim_key IN ({','.join('?' * len(keys))})""", keys).fetchall()
        mine = next((r[6] for r in rows if r[0] == f["claim_key"] and r[1] == f.get("procedure_code")), None)
        if any(str(r[2] or "")[:10] == dos and r[1] and r[1] not in EM_CODES and GLOBAL_DAYS.get(r[1]) in (0, 10, 90) for r in rows):
            continue                # a procedure that day: the same-day visit's own question (modifier 25), never a post-op one
        best = None
        for ck, pc, svc, paid, allowed, mods, who in rows:
            g = GLOBAL_DAYS.get(pc)
            n = _days(str(svc or "")[:10], dos)
            if ck == f["claim_key"] or g not in (10, 90) or "26" in _mods(mods) or n is None or not 1 <= n <= g or not (paid > 0 or allowed > 0):
                continue
            if best is None or str(svc or "") > str(best[1] or ""):
                best = (pc, svc, g, who)
        if best:
            out[f["finding_id"]]["postop"] = {"procedure": best[0], "procedure_date": str(best[1] or "")[:10], "global_days": best[2],
                                             "same_clinician": bool(mine) and best[3] == mine}


def _twin_facts(conn: sqlite3.Connection, items: list[dict], out: dict) -> None:
    """C16: for an EMA denial, the patient's other EMA claim dated within the TWIN_DAYS before it that carried every code
    of this claim at the same charges and was paid, when a code among them is a procedure with a 10- or 90-day global
    period that still covered the second day: one visit entered twice, or a visit inside that global period. Only the
    visit notes can tell which (the store holds none to read). A series of the same treatment week after week (radiation,
    phototherapy) carries no such global period and is never one."""
    from .codes import GLOBAL_DAYS
    cand = [f for f in items if f.get("signal") == "EMA_DENIED" and f.get("ema_link") is not None]
    if not cand or not _table(conn, "ema_lines") \
            or not {"name_key", "link", "svc", "cpt", "charges", "ins_paid"} <= _cols(conn, "ema_lines"):
        return
    for f in cand:
        own = [r for r in conn.execute("SELECT name_key, svc, cpt, charges FROM ema_lines WHERE link = ?", (f["ema_link"],))
               if r[0] is not None and r[1] and r[2] and (r[3] or 0) > 0]
        reach = max((GLOBAL_DAYS.get(r[2]) or 0 for r in own if GLOBAL_DAYS.get(r[2]) in (10, 90)), default=0)
        if not own or not reach:
            continue
        day = min(str(r[1])[:10] for r in own)
        start = _add(day, -min(TWIN_DAYS, reach))
        if not start:
            continue
        need: dict[tuple, int] = defaultdict(int)
        for r in own:
            need[(r[2], int(r[3]))] += 1
        by: dict[tuple, list] = defaultdict(list)
        for link, svc, cpt, charges, paid in conn.execute(
                """SELECT link, svc, cpt, charges, ins_paid FROM ema_lines
                   WHERE name_key = ? AND link <> ? AND svc >= ? AND svc < ?""", (own[0][0], f["ema_link"], start, day)):
            by[(link, str(svc)[:10])].append((cpt, int(charges or 0), int(paid or 0)))
        # the nearest earlier claim that carried every line again and was paid
        for (link, svc), ls in sorted(by.items(), key=lambda kv: kv[0][1], reverse=True):
            have: dict[tuple, int] = defaultdict(int)
            for cpt, charges, _p in ls:
                have[(cpt, charges)] += 1
            paid = sum(p for _c, _ch, p in ls)
            if paid > 0 and all(have[k] >= v for k, v in need.items()):
                out[f["finding_id"]]["twin"] = {"days": _days(svc, day), "paid_cents": paid, "codes": sorted({k[0] for k in need})}
                break


def context(conn: sqlite3.Connection) -> dict:
    """What every item's guard JLM rule shares: the owner's floor and EMA's posting lag by payer group."""
    ctx = {"stake_floor": floor_record(conn)["cents"], "posting_lag": {}}
    try:
        from . import ema_checks as ec
        if _table(conn, "ema_checks"):
            ctx["posting_lag"] = ec._lags(conn)
    except sqlite3.Error as exc:
        from . import runlog
        runlog.caught(exc, "stakes:posting_lag", level="warning")    # the default lag then holds
    return ctx


MONEY = ("denial", "bundling", "downcoding", "underpayment")
CLAIM_ITEMS = ("NO_ANSWER", "REJECTED_PRE_PAYER", "NOT_SENT", "EMA_DENIED")
# never 'nothing at stake' whatever their size: their money has rules of its own
OWN_MONEY = frozenset({"SECONDARY_NOT_BILLED", "CREDIT_BALANCE", "TAKEBACK", "FEE_SKIM", "REMIT_NOT_POSTED"})


def decide(fx: dict, today: str, put, res: dict, past_all: bool) -> dict | None:
    """Guard JLM's states that prove or decide, in this order (states._decide calls it once, after a person's status, the
    payment proofs and guard A's settled rules): the global answered a part billed again; the whole service billed again as
    both its parts; a post-op visit's resend with 24 denied again; a timely-filing denial filed late; EMA's Ready for Posting; nothing at stake. What the store cannot show
    is said later, by cant_check. None: the usual states decide."""
    f = fx["item"]
    sig, cat = f.get("signal") or "", f.get("category") or ""
    if cat not in MONEY and sig not in CLAIM_ITEMS:
        return None
    j = fx.get("jlm") or {}
    for rule in (_global_answered, _billed_in_parts, _postop_done, _postop_resend_denied, _filed_late, _auth_window_closed,
                 _ready_for_posting, _nothing_at_stake):
        got = rule(fx, j, today, put, res, past_all)
        if got:
            return got
    return None


def cant_check(fx: dict) -> tuple[str, str] | None:
    """C16, T: what the store cannot show, with what is missing, as (rule, text): a shared claim id's line no bill of the
    practice carries; an EMA denial needing an authorization not on file, the visit notes of a twin visit, or the record of
    a level denial. states._cant_check asks it after its own reasons, so the base's order holds: an item past every window
    is expired (a loss no appeal can reach, never 'before any appeal'), and a person's work, the payment proofs and every
    rule that decides an item come first. Can't check is said only of an item nothing else decides."""
    f = fx["item"]
    if (f.get("category") or "") not in MONEY and (f.get("signal") or "") not in CLAIM_ITEMS:
        return None
    j = fx.get("jlm") or {}
    for rule in (_no_own_bill, _needs_authorization, _needs_notes, _needs_level_record):
        got = rule(fx, j)
        if got:
            return got
    return None


def _part_words(p: dict) -> str:
    return (f"{p.get('payer') or 'the payer'} adjudicated {p['code']} for {p['units']:g} unit(s) on {_day(p.get('date'))} on "
            f"another claim (paid {_usd(p['paid_cents'])}, allowed {_usd(p['allowed_cents'])})")


def _global_answered(fx, j, today, put, res, past_all):
    """C18, K7: done when the global answered every line of the item with money on it (_global_facts 'global'): each such
    answer is a proof row. A claim the global answers only in part is never closed here (its 'global_part' keeps it on
    the usual states for the codes still owed: states._global_part)."""
    g = j.get("global")
    if not g:
        return None
    f = fx["item"]
    parts = g.get("parts") or [dict(g, code=g.get("code") or f.get("procedure_code"))]
    if len(parts) == 1:
        p = parts[0]
        text = f"Answered as the whole service: {_part_words(p)}; this part of it ({p['part_units']:g} unit(s)) billed again is not owed"
        rows = [{"source": "835", "kind": "proof", "date": p.get("date"), "text": text}]
    else:
        text = (f"Answered as the whole service on other claims: {', '.join(p['code'] for p in parts)}; these parts of them "
                "billed again are not owed, and no other line of the claim is owed")
        rows = [{"source": "835", "kind": "proof", "date": p.get("date"), "text": f"Answered as the whole service: {_part_words(p)}"}
                for p in parts]
    res["proof"] = {"rule": "global_answered", "cents": 0, "date": g.get("date"), "payer": g.get("payer"), "source": "835", "text": text}
    res["appeal_block"] = "paid"
    return put("done", "global_answered", text, rows)


def _billed_in_parts(fx, j, today, put, res, past_all):
    """C18 the other way round: done when the practice billed every service of the item again as both its parts on other
    claims (_parts_billed_facts 'parts_billed'). Each part is followed on its own claim; this claim's answer is the same
    money again. Each part's 837 is a proof row, with how the part is followed (its answer's money, or its own open item)."""
    pb = j.get("parts_billed")
    if not pb or not pb.get("services"):
        return None
    said = "; ".join(" and ".join(f"{s['code']}-{p['part']} on {_day(p['date'])}" for p in s["parts"]) for s in pb["services"])
    text = (f"Billed again in two parts on other claims ({said}). Each part is followed on its own claim, so nothing more is "
            "owed on this one")

    def how(p: dict) -> str:
        fo = p.get("followed") or {}
        if fo.get("how") == "answer":
            return (f"; answered on {_day(fo.get('date'))}: {_usd(fo.get('allowed_cents'))} allowed, {_usd(fo.get('paid_cents'))} "
                    "paid" + (" (EMA's posting, no remittance on file)" if fo.get("source") == "ema" else ""))
        return f"; its own item has been open since {_day(fo.get('date'))}" if fo.get("how") == "item" else ""
    rows = [{"source": "837", "kind": "rebill", "date": p["date"],
             "text": f"{s['code']}-{p['part']} ({p['units']:g} unit(s)) billed again on {_day(p['date'])} under claim {p['claim']} "
                     f"(837 claim file to {p.get('payer') or 'a payer'}), after the whole service's last send on {_day(s['since'])}"
                     + how(p)}
            for s in pb["services"] for p in s["parts"]]
    res["appeal_block"] = "decided"
    return put("done", "billed_in_parts", text, rows)


def takeback_of_the_whole(fx: dict, res: dict, put) -> dict | None:
    """A payment of a whole service taken back because the practice billed the service again as its two parts (_billed_in_parts): each part is
    followed on its own claim, so nothing is asked of the takeback."""
    return _billed_in_parts(fx, fx.get("jlm") or {}, None, put, res, False) if (fx["item"].get("signal") == "TAKEBACK") else None


def global_part_words(gp: dict) -> str:
    """The words a claim the global answered in part carries (JLM follow-up 2): the parts answered on another claim, not
    owed, and what is still owed for the other codes."""
    done = ", ".join(f"{p['code']} ({p.get('payer') or 'the payer'}, {_day(p.get('date'))})" for p in gp.get("parts") or [])
    left = ", ".join(gp.get("left_codes") or []) or "the other lines"
    none = gp.get("unsized_codes") or []
    return (f"{done} answered as the whole service on another claim: not owed; still owed: {left} ({_usd(gp.get('left_cents'))}"
            + (f"; no amount known for {', '.join(none)}" if none else "") + ")")


def _postop_done(fx, j, today, put, res, past_all):
    f = fx["item"]
    post = _ev(f).get("postop")
    if not isinstance(post, dict) or not isinstance(post.get("resend_24"), dict):
        return None
    r24 = post["resend_24"]
    code = f.get("procedure_code") or "The visit"
    text = (f"Included in the global period: {code} of {_day(f.get('service_date'))} came after {_whose(post)} "
            f"{post.get('procedure')} of {_day(post.get('procedure_date'))} ({post.get('global_days')}-day global period), and "
            f"its resend with modifier 24 was denied again on {_day(r24.get('date'))} ({', '.join(r24.get('reasons') or []) or 'bundled'})")
    rows = [{"source": "835", "kind": "proof", "date": post.get("procedure_date"),
             "text": f"{post.get('procedure')} on {_day(post.get('procedure_date'))}, {post.get('global_days')}-day global period"},
            {"source": "835", "kind": "proof", "date": r24.get("date"), "text": f"{code}-24 denied again on {_day(r24.get('date'))}"}]
    res["appeal_block"] = "decided"
    return put("done", "included_in_global", text, rows)


def _only_24_added(before: list, after: list, code: str, dos: str) -> bool:
    """Whether a claim sent again (`after`, the 837's lines: date, code, modifiers, units) differs from the claim the payer
    answered (`before`) only by modifier 24 put on the visit (`code` on `dos`)."""
    def mods(m: str) -> set:
        return {x for x in str(m or "").split(",") if x}
    b = [ln for ln in before if (ln[0], ln[1]) != (dos, code)]
    a = [ln for ln in after if (ln[0], ln[1]) != (dos, code)]
    bv = [ln for ln in before if (ln[0], ln[1]) == (dos, code)]
    av = [ln for ln in after if (ln[0], ln[1]) == (dos, code)]
    if sorted(a) != sorted(b) or len(av) != 1 or len(bv) != 1:
        return False
    return "24" not in mods(bv[0][2]) and mods(av[0][2]) == mods(bv[0][2]) | {"24"} and av[0][3] == bv[0][3]


def _answers_to_send(fx: dict, sent: str) -> list[dict]:
    """The item's payer's answers to a claim the practice sent on `sent`, as states._payer_answers_after gives answers
    ({'date', 'source', 'paid', 'status', 'codes'}): an 835 of a claim the payer received on or after that day (one whose 835
    gives no received date: of a claim other than the item's own answer, dated after the send), EMA's postings of a check no
    835 on file carries (an answer that reached EMA only), and the reasons EMA posted on the line the day it posted such a
    check. EMA's posting of a check an 835 on file carries repeats that 835, which is read by its own received date: a first
    denial EMA posted after the claim was sent again, or the first answer of a claim the payer received before the resend, is
    no answer to the resend (the review of 11 Dec 2026, H2: such a posting had closed the visit as included in the global
    period while nothing had answered the claim sent again). A check is an 835's as the check match reads it
    (states.posting_of_835), not only by its exact number: EMA keys a number with dashes, or only a long trace's last 10
    characters, and a spreadsheet can damage one (the review's N2)."""
    from .settled import same_company
    from .states import PATIENT_SHARE, _grp_kind, posting_of_835, row_group
    f = fx["item"]
    grp = f.get("payer_group")

    def ours(group: Any) -> bool:
        return not group or not grp or same_company(group, grp)
    out = []
    for x in fx["r835"]["rows"]:
        recv, when = str(x.get("received") or "")[:10], str(x.get("date") or "")[:10]
        if not when or not ours(row_group(x)[0]):
            continue
        if (recv and recv >= sent) or (not recv and when > sent and x.get("claim_key") != f.get("claim_key")):
            out.append({"date": when, "source": "835", "paid": x.get("paid") or 0, "status": x.get("status"),
                        "codes": [f"{g}-{c}" for g, c, _a in x.get("adj") or [] if g != "PR" or c not in PATIENT_SHARE]})
    ema_only: set = set()       # (link, svc, cpt, day): the payer's check no 835 on file carries, posted on that line that day
    for p in fx["ema"]["pays"]:
        posted = str(p.get("posted") or "")[:10]
        if posted <= sent or not (p.get("cents") or p.get("check")) or posting_of_835(p):
            continue
        if not ours(p.get("group") or (_grp_kind(p["payer"])[0] if p.get("payer") else None)):
            continue            # another payer's posting (the patient's second payer) answers nothing of this payer's
        ema_only.add((p.get("link"), p.get("svc"), p.get("cpt"), posted))
        out.append({"date": posted, "source": "production", "paid": p.get("cents") or 0, "status": None, "codes": []})
    for z in fx["ema"]["reasons"]:
        if z.get("grp") in ("", "PR", None) or z.get("cls") in ("routine", "none", "patient", "ema_kind"):
            continue
        # a reason EMA posted that day with such a check is that answer's; one posted on another day is a person's adjustment
        days = sorted(d for d in {str(z.get("first") or "")[:10], str(z.get("last") or "")[:10]}
                      if d and (z.get("link"), z.get("svc"), z.get("cpt"), d) in ema_only)
        if days:
            out.append({"date": days[-1], "source": "production", "paid": 0, "status": None, "codes": [f"{z['grp']}-{z['code']}"]})
    return sorted(out, key=lambda a: (a["date"], a.get("status") != "22", a["paid"]))


def _postop_resend_denied(fx, j, today, put, res, past_all):
    """K9 when detection gave the visit no post-op reading of its own (a whole claim's denial of it, say): the visit lies in
    the global period of the patient's procedure a payer paid or allowed (_postop_facts), the practice sent the claim again
    with modifier 24 on the visit as its only change (the 837s), and the payer denied it again the same way, paying nothing
    (_answers_to_send: an 835 of the claim received since it went, or EMA's posting of a check no 835 on file carries; never
    EMA's late posting of the first denial). The visit is post-op care, part of the surgery's payment: done, included in the
    global period (the judge's reads of 11 Dec 2026: a visit eight days after a flap repair, its corrected claim with 24
    denied again CO-97, listed as "work its answer"). Not where the payer paid since, or the resend changed anything else."""
    post = j.get("postop")
    f = fx["item"]
    code, dos, answer = f.get("procedure_code"), str(f.get("service_date") or "")[:10], str(f.get("payment_date") or "")[:10]
    if not isinstance(post, dict) or not code or not dos or not answer:
        return None
    from .detect import payer_company
    from .settled import SEND_LEAD_DAYS
    from .states import _837_payer, answered_received
    company = payer_company(f.get("payer_group"))
    sends = [s for s in fx.get("s837") or [] if s.get("freq") != "8" and s.get("lines")]
    recv = answered_received(fx, answer)
    upto = recv or _add(answer, -SEND_LEAD_DAYS) or answer
    first = [s for s in sends if s.get("claim_id") == f.get("patient_control_number") and s["date"] <= upto]
    if not company or not first:
        return None
    answered = max(first, key=lambda s: s["date"])
    resend = next((s for s in sorted(sends, key=lambda s: s["date"]) if s["date"] > upto and _837_payer(s)[1] == company
                   and _only_24_added(answered["lines"], s["lines"], code, dos)), None)
    if resend is None:
        return None
    after = [a for a in _answers_to_send(fx, resend["date"]) if a.get("status") != "22"]
    if not after or any((a.get("paid") or 0) > 0 for a in after):
        return None
    denied = [a for a in after if any(str(c).split("-")[-1] in (BUNDLE_CARCS | {"B20"}) for c in a.get("codes") or [])]
    if not denied:
        return None
    a = denied[-1]
    said = ", ".join(sorted({str(c) for x in denied if x["date"] == a["date"] for c in x.get("codes") or []}))
    text = (f"Included in the global period: {code} of {_day(dos)} came after {_whose(post)} {post.get('procedure')} of "
            f"{_day(post.get('procedure_date'))} ({post.get('global_days')}-day global period), and the claim sent again on "
            f"{_day(resend['date'])} with modifier 24 as its only change was denied again on {_day(a['date'])} ({said})")
    rows = [{"source": "835", "kind": "proof", "date": post.get("procedure_date"),
             "text": f"{post.get('procedure')} on {_day(post.get('procedure_date'))}, {post.get('global_days')}-day global period"},
            {"source": "837", "kind": "sends", "date": resend["date"],
             "text": f"{code} sent again on {_day(resend['date'])} with modifier 24, nothing else changed (837 claim file)"},
            {"source": a.get("source") or "835", "kind": "proof", "date": a["date"], "text": f"{code}-24 denied again on {_day(a['date'])} ({said})"}]
    res["appeal_block"] = "decided"
    return put("done", "included_in_global", text, rows)


def _company(name: Any) -> str:
    """The company behind a payer name as an 837 or an 835 writes it (one company's products are one payer here)."""
    from .detect import payer_company
    from .states import _grp_kind
    return payer_company(_grp_kind(name)[0]) if name else ""


def _filed_late(fx, j, today, put, res, past_all):
    """O (the owner's default, 2 Dec 2026): a timely-filing denial is lost when the first claim for the service to any
    payer went out after this payer's first-filing limit. An earlier send to another payer inside the limit keeps it listed
    (proof of timely filing), unless the claim reached this payer only after its own limit counted again from that other
    payer's answer (the most a rebill after a wrong payer's answer is given: the owner's question names it). Only where the
    837s on file reach back far enough that no earlier send can hide before them: before the service, or before the
    payer's limit when the 835s (which reach back before the service) show no payer answered the bill before the first
    send on file. No 835 received date or EMA submission date inside the limit may contradict it. Never where EMA shows
    money on the line or a note says the payer paid (money_or_paid_note): a late filing leaves the service on the practice,
    so what the patient paid for it may be owed back, and the release's later rules list it (the check of 3 Dec 2026).

    The hand read of 24 Dec 2026: the other payer's answer may be one EMA alone shows (its posting day, which is later than
    the answer, so the count is generous); a whole claim's item is judged by its bill's own sends the same way, unless the
    same services also went out on another bill of the patient; and the payer is matched by its group, not by reading that
    group again as a name (a Medicare contractor's group read so is 'Medicare (other)', and no send ever matched). Never a
    claim the payer had taken in and paid before it said "late": taking a payment back for late filing is disputed."""
    f = fx["item"]
    if not (f.get("signal") == "DENIED_TIMELY_FILING" or str(f.get("carc") or "") == "29"):
        return None
    if money_or_paid_note(fx) or paid_before_late(fx):
        return None
    dos, code = str(f.get("service_date") or "")[:10], f.get("procedure_code")
    first_837 = j.get("first_837")
    if not dos:
        return None
    from .states import timely_proof
    tp = timely_proof(f, fx)
    limit = tp.get("limit")
    window = _days(dos, limit)
    if not limit or window is None or window <= 0:
        return None
    of_item = lambda services: (dos, code) in services if code else any(d == dos for d, _c in services)      # noqa: E731
    sends = sorted({(s["date"][:10], s.get("payer") or "") for s in fx.get("s837") or []
                    if s.get("date") and s.get("freq") != "8" and (not s.get("services") or of_item(s["services"]))}
                   | {(s["date"][:10], s.get("payer") or "") for s in j.get("sends") or [] if s.get("date")})
    if not code or not sends:
        # no 837 dates the first send of the service, or the item is about a whole claim: EMA's charge entry bounds it
        got = _filed_late_by_charge(fx, j, tp, put, res)
        if got or not sends or set(j.get("sends_all") or []) - {d for d, _p in sends}:
            return got              # (a send on another bill of the patient: whose answer it had is not known here)
    if not first_837:
        return None
    first, payer = sends[0]
    answers = sorted((str(x.get("date") or "")[:10], x.get("payer") or "", str(x.get("received") or "")[:10])
                     for x in (fx.get("r835") or {}).get("rows") or [] if x.get("date"))
    first_835 = j.get("first_835")
    if not (first_837 <= dos or (first_837 <= limit and first_835 and first_835 <= dos
                                 and not any(d < first for d, _p, _r in answers))):
        # an earlier send could lie before the 837s on file, which prove nothing then; but none left before the charge went into EMA
        return _filed_late_by_charge(fx, j, tp, put, res) if first > limit else None
    grp = item_payer(f, "The payer")
    what = f"{code} of {_day(dos)}" if code else f"the claim of {_day(dos)}"
    sub = tp.get("submitted")
    rows = [{"source": "837", "kind": "proof", "date": first, "text": f"First claim sent on {_day(first)} to {payer or 'a payer'}"},
            {"source": "codes", "kind": "proof", "date": limit, "text": f"{grp}'s first-filing limit: {_day(limit)} ({tp.get('label')})"},
            {"source": "835", "kind": "proof", "date": f.get("payment_date"),
             "text": f"{grp} denied it as filed late (CO-29) on {_day(f.get('payment_date'))}"}]
    if first > limit:
        if any(d and d <= limit for d in (tp.get("received"), sub)):
            return None
        text = (f"Lost to timely filing: the first claim for {what if code else 'the services of ' + _day(dos)} went out on {_day(first)} (837, to "
                f"{payer or 'a payer'}), after {grp}'s first-filing limit of {_day(limit)} ({tp.get('label')}); its CO-29 is "
                "right and no appeal can win it")
        res["closed_on"], res["closed_basis"] = limit, tp.get("label")
        return put("expired", "filed_late", text, rows)
    # an earlier send to another payer inside the limit: lost only when this payer got the claim after its own limit counted
    # again from that payer's answer
    from .detect import payer_company
    mine = {payer_company(f.get("payer_group"))} - {""}
    if f.get("payer_kind") == "medicare":
        mine.add(payer_company("Medicare (other)"))         # a claim file that names Medicare and no contractor
    here = [d for d, p in sends if _company(p) in mine]
    if not mine or not here or here[0] <= limit:
        return None
    if any(r and r <= limit for d, p, r in answers if _company(p) in mine):
        return None             # this payer itself received a claim of the bill inside its limit
    other, src = [(d, p) for d, p, _r in answers if d <= here[0] and _company(p) not in mine | {""}], "835"
    if not other:
        other, src = sorted((str(p["posted"])[:10], p["payer"]) for p in (fx.get("ema") or {}).get("pays") or []
                            if p.get("posted") and p.get("payer") and str(p["posted"])[:10] <= here[0]
                            and _company(p["payer"]) not in mine | {""}), "production"
    if not other:
        return None             # no other payer's answer on file: the proof of timely filing may still exist
    oa, op = other[-1]
    until = _add(oa, window)
    if not until or here[0] <= until or (sub and oa < sub <= until):
        return None
    said = "answered on" if src == "835" else "answered (EMA posted it on"
    text = (f"Lost to timely filing: {what} went first to {_grp_name(op)} on {_day(first)}, which {said} "
            f"{_day(oa)}{'' if src == '835' else ')'}; the claim reached {grp} only on {_day(here[0])}, {_days(oa, here[0])} days after that answer and later "
            f"than {grp}'s own limit ({window} days, {tp.get('label')}) even counted from it. Its CO-29 is right and no appeal "
            "can win it")
    rows.insert(1, {"source": src, "kind": "proof", "date": oa, "text": f"{_grp_name(op)} answered on {_day(oa)}" if src == "835"
                    else f"{_grp_name(op)}'s answer, posted in EMA on {_day(oa)}"})
    rows.insert(2, {"source": "837", "kind": "proof", "date": here[0], "text": f"Sent to {grp} on {_day(here[0])}"})
    res["closed_on"], res["closed_basis"] = until, tp.get("label")
    return put("expired", "filed_late", text, rows)


def paid_before_late(fx) -> bool:
    """The payer paid the service, then took the payment back as filed late: it had accepted the claim."""
    from . import settled as G
    from . import states as S
    f = fx["item"]
    own, keys = str(f.get("payment_date") or "")[:10], G._keys(f)
    return bool(own) and any(x.get("date") and str(x["date"])[:10] <= own and x.get("status") != "22" and (x.get("paid") or 0) > 0
                             and G._of_service(x, keys) and G.same_company(S.row_group(x)[0], f.get("payer_group"))
                             for x in (fx.get("r835") or {}).get("rows") or [])


def _filed_late_by_charge(fx, j, tp, put, res):
    """Sweep fix 2, P5 (the owner's default for O, where no 837 is on file for the service or the item is about a whole
    claim): the practice bills from EMA, so no claim of a service left before its charge went into EMA. Lost to timely
    filing when every code's first charge entry for the patient that day (any of the patient's EMA claims, a voided one
    too: stakes._charge_entry_facts) came after the payer's first-filing limit, EMA's reports on file hold every posting of
    the service through that limit (_held_through: else an entry made in time and voided since could hide), and nothing
    on file went out or reached a payer inside it: no 837 of the same subscriber and date, no 835 received date of the bill,
    no EMA submission date."""
    f = fx["item"]
    charged = j.get("ema_charge") or {}
    limit = tp.get("limit")
    if not charged or not limit or any(not d for d in charged.values()):
        return None             # a code EMA holds no charge of: nothing bounds its first send
    if (j.get("ema_held_through") or "") < limit:
        return None             # EMA's reports on file do not hold the service's postings through the limit: an entry made
                                # in time and voided since would not show, so the late one proves nothing
    entered = min(charged.values())
    seen = [d for d in [entered, tp.get("received"), tp.get("submitted")] + list(j.get("sends_all") or []) if d]
    if min(seen) <= limit:
        return None             # entered, sent, received or submitted inside the limit: the CO-29 may be wrong
    grp = item_payer(f, "The payer")
    codes = ", ".join(sorted(charged))
    denied = f.get("payment_date") or min((str(ln.get("denial_first_posted") or "")[:10] for ln in (fx.get("ema") or {}).get("lines") or []
                                           if ln.get("denial_first_posted")), default=None)
    rows = [{"source": "production", "kind": "proof", "date": entered,
             "text": f"Charge first entered in EMA on {_day(entered)} ({codes} of {_day(f.get('service_date'))}, on any of the "
                     "patient's EMA claims); nothing on file shows a claim of it sent or received by the payer's limit"},
            {"source": "codes", "kind": "proof", "date": limit, "text": f"{grp}'s first-filing limit: {_day(limit)} ({tp.get('label')})"},
            {"source": "835" if f.get("payment_date") else "production", "kind": "proof", "date": denied,
             "text": f"{grp} denied it as filed late (CO-29)" + (f" on {_day(denied)}" if denied else "")}]
    res["closed_on"], res["closed_basis"] = limit, tp.get("label")
    return put("expired", "filed_late", f"Lost to timely filing: the charge first went into EMA on {_day(entered)}, after {grp}'s "
               f"limit of {_day(limit)}. Its CO-29 is right and no appeal can win it", rows)


def _auth_window_closed(fx, j, today, put, res, past_all):
    """P6 (sweep fix 2): an authorization denial past its dispute window, every claim sent having carried an authorization
    number (auth_on_claim): no window is left, as a corrected claim has nothing new to add. Expired, with the 837 that
    carried the number, the denial and the dispute window as proof. Never where EMA shows money on the line or a note says
    the payer paid (money_or_paid_note): what the patient paid on a CO-197 may be owed back, and the release's later rules
    list it (the check of 3 Dec 2026)."""
    if not past_all:
        return None
    a = auth_on_claim(fx)
    if not a or money_or_paid_note(fx):
        return None
    f = fx["item"]
    lw = res.get("last_window") or {}
    closed = lw.get("date")
    grp = item_payer(f, "The payer")
    first = (a.get("dates") or [None])[0]
    rule_words = lw.get("basis") or "the payer's rule"
    rows = [{"source": "837", "kind": "proof", "date": first,
             "text": f"Sent on {_day(first)} with an authorization number" + (f" (every one of its {a['sends']} sends carried one)"
                                                                            if a.get("sends", 0) > 1 else "")},
            {"source": "835", "kind": "proof", "date": f.get("payment_date"),
             "text": f"{grp} denied it for authorization (CO-{f.get('carc')}) on {_day(f.get('payment_date'))}"},
            {"source": "codes", "kind": "proof", "date": closed,
             "text": f"The window to dispute it closed on {_day(closed)} ({rule_words})"}]
    res["closed_on"], res["closed_basis"] = closed, lw.get("basis")
    return put("expired", "auth_on_claim", f"Denied for authorization although the claim carried one. The window to dispute it "
               f"closed on {_day(closed)}, and a corrected claim has nothing new to add", rows)


def _grp_name(name: Any) -> str:
    from .states import _grp_kind
    return _grp_kind(name)[0] if name else "another payer"


def _no_own_bill(fx, j):
    if not j.get("shared") or j.get("own_bill"):
        return None
    f = fx["item"]
    code, dos = f.get("procedure_code"), f.get("service_date")
    if any(ln.get("cpt") == code and str(ln.get("svc") or "")[:10] == str(dos or "")[:10] for ln in (fx.get("ema") or {}).get("lines") or []):
        return None
    text = (f"No bill of the practice carries this line: its 835 claim id is shared by {j['shared']} patients, and no claim sent "
            f"(837) and no EMA line has {code} on {_day(dos)} for this patient. Check whose service it is before any work")
    return ("no_own_bill", text)


def _needs_authorization(fx, j):
    a = j.get("auth")
    if not isinstance(a, dict) or a.get("with_number"):
        return None
    f = fx["item"]
    how = ("no claim sent for this bill is on file" if not a.get("sends") else
           "no claim sent for this bill carries an authorization number")
    text = (f"EMA shows {item_payer(f)} denied it for authorization (CO-{f.get('carc')}), no remittance is on "
            f"file, and {how}: whether an authorization existed cannot be checked here. Find the authorization (or confirm none was "
            "needed) and the EOB before any appeal")
    return ("authorization_not_on_file", text)


def _needs_notes(fx, j):
    """C16: an EMA denial of a claim whose every line was billed at the same charges on the patient's claim a few days
    earlier, which was paid: one visit entered twice (nothing more is owed), or a visit inside the global period of a
    procedure billed the first day. The visit notes of both days decide, and the store holds none: can't check."""
    t = j.get("twin")
    if not isinstance(t, dict):
        return None
    f = fx["item"]
    text = (f"Can't check here: {', '.join(t.get('codes') or []) or 'the same codes'} at the same charges were billed {t.get('days')} "
            f"day(s) earlier for this patient and paid ({_usd(t.get('paid_cents'))}): either one visit entered twice, or a visit "
            f"inside the global period of a procedure billed that first day. The visit notes of both days decide; read them "
            f"before any appeal to {item_payer(f)}")
    return ("twin_visit_needs_notes", text)


LEVEL_REASONS = frozenset({"150", "151"})       # the payer says the record does not support the level or the number billed


def _needs_level_record(fx, j):
    """C16: an EMA denial of the level of service (CO-150, CO-151) with no remittance on file: the payer's EOB (its remark
    codes) and the visit note decide whether the level stands, and the store holds neither: can't check, saying so."""
    f = fx["item"]
    carc = str(f.get("carc") or "")
    if f.get("signal") != "EMA_DENIED" or carc not in LEVEL_REASONS:
        return None
    text = (f"Can't check here: EMA shows {item_payer(f)} denied {f.get('procedure_code') or 'the service'} as "
            f"not supported by the record (CO-{carc}), and no remittance is on file. The payer's EOB (its remark codes) and the "
            "visit note decide whether to appeal; get both first")
    return ("level_needs_record", text)


def _another_payers_answer(fx: dict, since: str) -> bool:
    """Whether the remittance EMA had Ready for Posting on `since` is another payer's: the only answers of this bill on file, by
    a remittance, by EMA's postings or by what detection noted of them, are another payer's and lie within ANSWER_NEAR days of
    that day (the first payer's $0, say: the hand read of 24 Dec 2026). This claim's own payer has then said nothing."""
    from .states import _same_payer, row_group, standing_rows
    f, ev = fx["item"], _ev(fx["item"])
    mine = f.get("payer_group")
    near = lambda d: bool(d) and abs((date.fromisoformat(str(d)[:10]) - date.fromisoformat(since)).days) <= ANSWER_NEAR  # noqa: E731
    got = [(row_group(x)[0], x.get("date")) for x in standing_rows((fx.get("r835") or {}).get("rows") or [])]
    got += [(p.get("group"), p.get("posted")) for p in (fx.get("ema") or {}).get("pays") or []]
    for k in ("secondary_answer", "first_answered"):
        two = ev.get(k)
        if isinstance(two, dict):
            got.append((two.get("payer") or two.get("first_payer"), two.get("date") or two.get("on") or two.get("posted")))
    got = [(g, d) for g, d in got if g and near(d)]
    return bool(got) and not any(_same_payer(g, mine) for g, _d in got)


ANSWER_NEAR = 30            # days between a payer's answer and EMA's Ready for Posting that may speak of it


def _ready_for_posting(fx, j, today, put, res, past_all):
    """C25: EMA's Ready for Posting on a claim nobody answered, dated after the send, says the payer's remittance reached
    EMA: the item waits for EMA's posting lag (95th percentile for the payer group), then asks for the posting. Never
    closed on the status: the posting or the 835 closes it."""
    f = fx["item"]
    if f.get("signal") != "NO_ANSWER":
        return None
    if (_ev(f).get("answered_in_part") or {}).get("source") == "835":
        # NA1: an answer of the payer is on file and leaves these lines out; the remittance EMA holds may be that very one.
        # The item stays to work, and says to open the one in EMA first (ema_checks.left_out_check_first)
        return None
    sent = str(_ev(f).get("sent") or "")[:10]
    lines = (fx.get("ema") or {}).get("lines") or []
    ready = [ln for ln in lines if "READY FOR POSTING" in str(ln.get("status") or "").upper()]
    if not ready:
        return None
    seen = [str(e.get("first_seen") or "")[:10] for e in (fx.get("ema") or {}).get("events") or []
            if "READY FOR POSTING" in str(e.get("value") or "").upper() and e.get("first_seen")]
    since = min(seen) if seen else min(str(ln.get("as_of") or "")[:10] for ln in ready)
    if not since or (sent and since < sent):
        return None
    if _another_payers_answer(fx, since):
        return None
    from .ema_checks import _lag
    lag = _lag((fx.get("ctx") or {}).get("posting_lag") or {}, f.get("payer_group"))
    follow = _add(since, lag)
    grp = item_payer(f)
    # the payer answered, but its answer is not on file: the item's amount is the payer's rate for the claim, not what it paid
    # or denied (the judges' read of 11 Dec 2026), and where its claims never get an ERA, only EMA's posting can show it
    gap = _ev(f).get("payer_no_era")
    rows = [{"source": "production", "kind": "status", "date": since, "text": f"EMA: {grp}'s remittance Ready for Posting since {_day(since)}"}]
    if gap:
        rows.append({"source": "837", "kind": "feed_gap", "date": None,
                     "text": f"Almost none of {grp}'s claims sent under payer id {gap} get an 835: its answers reach RemitWatch only "
                             "through EMA's postings"})
    unsure = "its answer is not on file, so the amount is not confirmed" + ("; its 835s do not reach RemitWatch" if gap else "")
    if follow and follow >= today:
        res["appeal_block"] = "waiting"
        return put("waiting", "ready_for_posting", f"EMA shows {grp}'s remittance Ready for Posting since {_day(since)}: the payer "
                   f"answered, but {unsure}. It waits for EMA's posting (usually within {lag} days); check on {_day(follow)} if it is "
                   "not posted", rows, follow=follow)
    res["appeal_block"] = "post"
    got = put("work_now", "ready_for_posting", f"EMA has held {grp}'s remittance Ready for Posting since {_day(since)}, longer than "
              f"EMA usually takes ({lag} days): post it in EMA; the posting or the 835 closes the item. Until then {unsure}", rows)
    return silence.mark(got, "ready_for_posting", follow,
                        f"EMA held {grp}'s remittance Ready for Posting on {_day(since)}, and usually posts one within {lag} days", silence.POSTING)


def cent_a_unit(fx: dict) -> int | None:
    """The units of a service billed at a cent a unit or less (two units or more, on the remittance, in EMA or on the claim
    file), or None: how a drug the practice did not buy is put on a claim, so that its injection can be paid. It is no
    money owed, whatever the total (the hand read of 24 Dec 2026: 150 units at $1.50 listed as a refused drug)."""
    f = fx["item"]
    charge, code = f.get("charge_cents"), str(f.get("procedure_code") or "").upper()
    if charge is None or int(charge) <= 0 or not code:
        return None
    seen = [x.get("units") for x in (fx.get("r835") or {}).get("rows") or [] if x.get("charge") == charge]
    seen += [ln.get("units") for ln in (fx.get("ema") or {}).get("lines") or [] if ln.get("charges") == charge]
    seen += [units for s in fx.get("s837") or [] for _day_, sent, _mods_, units in s.get("lines") or [] if str(sent or "").upper() == code]
    units = max((n for n in map(_a_number, seen) if n), default=0)
    return int(units) if units >= 2 and int(charge) <= units else None


def _a_number(v) -> float:
    """A count of units as a number; 0 where a file's word is none ("n/a")."""
    try:
        n = float(v or 0)
    except (TypeError, ValueError):
        return 0
    return n if n == n and abs(n) != float("inf") else 0


def _nothing_at_stake(fx, j, today, put, res, past_all):
    """C, C14 (the owner's default, 2 Dec 2026): a line charged under the owner's floor that no payer's rate gives an amount
    (a no-cost supply line at a cent a unit, a $0 post-op visit) has nothing at stake; and a code-change or downcoding item
    with nothing short is no shortfall (K3: a copay or sequestration is not one). Accepted, the reason in the decision
    log, counted on the Results page by payer and code."""
    f = fx["item"]
    sig, cat = f.get("signal") or "", f.get("category") or ""
    if sig in OWN_MONEY:
        return None
    code = f.get("procedure_code") or "the line"
    grp = item_payer(f)
    short = f.get("shortfall_cents")
    if cat == "downcoding" and short is not None and int(short) <= 0:
        text = (f"Nothing at stake: {grp}'s answer of {code} leaves nothing short of what it is due (the patient's share or "
                "sequestration is no shortfall)")
        return put("accepted", FLOOR_RULE, text, [{"source": "835", "kind": "proof", "date": f.get("payment_date"), "text": text}])
    charge, exp = f.get("charge_cents"), f.get("expected_cents")
    if str(f.get("procedure_code") or "") in POST_OP_CODES and (exp is None or int(exp) <= 0):
        # a code no payer pays by its definition (the post-op visit inside a surgery's global period), whatever its token
        # charge: nothing at stake by the code, not by a dollar floor (the owner's decision of 2 Dec 2026: no floor)
        text = (f"Nothing at stake: {code} is the post-op visit inside a surgery's global period, which no payer pays "
                f"(charged {_usd(charge or 0)}, {grp})")
        return put("accepted", FLOOR_RULE, text, [{"source": f.get("source") or "835", "kind": "proof",
                                                    "date": f.get("payment_date") or f.get("service_date"), "text": text}])
    units = cent_a_unit(fx)
    if units and (exp is None or int(exp) <= 0):
        text = (f"Nothing at stake: {code} was billed at a cent a unit ({units} units, {_usd(charge)}), as a drug the practice did not "
                "buy is reported beside its injection. If the practice did buy it, correct the charge")
        return put("accepted", FLOOR_RULE, text, [{"source": f.get("source") or "835", "kind": "proof",
                                                    "date": f.get("payment_date") or f.get("service_date"), "text": text}])
    floor = _floor(fx)
    # a line charged nothing has nothing at stake whatever the floor; any other charge only under a floor the owner set
    if charge is None or (int(charge) > 0 and int(charge) >= floor) or (exp is not None and int(exp) > 0):
        return None
    if int(charge) <= 0:
        text = f"Nothing at stake: {code} is charged {_usd(charge)} and no payer's rate gives it an amount ({grp})"
    else:
        text = (f"Nothing at stake: {code} is charged {_usd(charge)}, under the owner's floor of {_usd(floor)}, and no payer's "
                f"rate gives it an amount ({grp})")
    return put("accepted", FLOOR_RULE, text, [{"source": f.get("source") or "835", "kind": "proof",
                                                "date": f.get("payment_date") or f.get("service_date"), "text": text}])


def ready_step(f: dict, fx: dict, st: dict):
    """The story's next step for EMA's Ready for Posting held past its usual lag (C25)."""
    grp = item_payer(f)
    action = (f"Post {grp}'s remittance in EMA: EMA shows it Ready for Posting and has not posted it. Until it is posted, whether "
              f"{grp} paid or denied the claim, and the amount, are not confirmed.")
    steps = ["Open the claim in EMA and post the remittance that is waiting: payment, adjustments and patient share as the EOB shows.",
             "If the remittance is not there, get the EOB from the payer's portal and post it.",
             "Work it further only if the posting shows a denial or a short payment: the posting, or the payer's 835, closes this item."]
    gap = _gap_step(f)
    if gap:
        steps.append(gap)
    return action, steps, "Payment poster", None, "Post it now: the payer has answered"


def _gap_step(f: dict) -> str | None:
    """The words for a payer whose claims never get an ERA (the item's evidence payer_no_era): the feed gap, and its fix."""
    pid = _ev(f).get("payer_no_era")
    if not pid:
        return None
    grp = item_payer(f)
    return (f"{grp}'s 835s do not reach RemitWatch (almost none of its claims sent under payer id {pid} get one): ask TriZetto to "
            "enroll its ERAs, so its answers come here and close items by themselves.")


def ready_wait_step(f: dict, fx: dict, st: dict) -> tuple[str, list[str], str]:
    """The story's step while EMA's Ready for Posting waits for its usual posting lag (C25): the payer answered, its answer is
    not on file, so the amount is not confirmed; nothing to work unless the posting shows a denial or a short payment."""
    grp = item_payer(f)
    follow = st.get("follow_up_on")
    steps = [f"Work it only if the posting shows a denial or a short payment: EMA's posting of {_poss_(grp)} remittance, or its 835, "
             "closes this item."]
    gap = _gap_step(f)
    if gap:
        steps.append(gap)
    return (f"Wait for EMA's posting: {grp} answered (EMA shows its remittance Ready for Posting), but its answer is not on file here, "
            f"so whether it paid or denied the claim, and the amount, are not confirmed. On {_day(follow)}, if EMA still shows it Ready "
            f"for Posting, post {_poss_(grp)} remittance from EMA's posting queue.", steps, "Payment poster")


def _poss_(name: str) -> str:
    return whose(name)


def postop_step(f: dict) -> str | None:
    """The corrected claim's words for a post-op visit (K9): modifier 24, and only for an unrelated problem."""
    post = _ev(f).get("postop")
    if not isinstance(post, dict):
        return None
    code = f.get("procedure_code") or "the visit"
    return (f"{code} falls inside the {post.get('global_days')}-day global period of {_whose(post)} {post.get('procedure')} "
            f"of {_day(post.get('procedure_date'))}: a post-op visit is included in the surgery's payment. Send a corrected claim "
            f"with modifier 24 and the note only if the note shows a problem unrelated to that surgery")
