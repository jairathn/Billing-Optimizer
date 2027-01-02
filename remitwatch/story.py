"""
Every item's story, its verdict and its exact next step (amendment 9), worked out from the remittances and EMA's
postings, never from EMA's claim status alone.

  item_story(conn, finding_id=None, *, claim_key=None, ledger=None, today=None)
      {'rows': [...], 'balance': {...}, 'reconciles': bool, 'gap_cents': int, 'twin': {...} or None, 'notes': [...]}
      One chronological list of every event on the item's line (its claim's, where the line has none), each row tagged
      with its source: '837' (each send of the item's bill in the 837 claim files: the day, the payer and its place on
      the claim, an original, a replacement or a void, the item's services billed), '835' (each adjudication: payer, paid,
      allowed, every reason with group, amount and meaning, every
      remark, the claim status, reversal pairs, the code paid against the code billed, units; the takebacks naming the
      claim), 'production' (EMA's postings: the charge, each payment and whether its check has an 835 on file, each
      adjustment with its reason, kind and whether it was posted on a remittance's posting day, patient money), 'ar'
      (the A/R row as of its pull: balance, denial amount, status, action, whether a note exists; and the A/R's 30-day
      window), 'weekly' (the charge-line and ERA-line exports), 'claim_status' (the claim-status export) and 'remitwatch'
      (the item raised, statuses, faxes, notes). It ends with a balance line that reconciles to the cent (charge =
      insurer paid + patient paid + contractual + written off + open, a credit as a negative open) or shows the gap and
      its cause. On a server with the posting ledger every posting is listed; without it (a serverless dashboard) the
      store's summaries are, and the story says the detail is kept on the server. EMA's other claim for the same
      patient, date and code (the surgery center's facility claim, or the claim EMA voided when it entered the service
      again) is shown apart ('twin') and never counted on the line.
  item_verdict(conn, finding_id, *, ledger=None, today=None)
      {'state', 'sentence', 'rows', 'strength', 'rule', ...}: the state the detection run stored (work_state), else
      states.state_of's answer, as plain sentences naming the decisive story rows, with how strong the proof is:
      'proven' (two sources agree), 'one_source', or 'inferred' (the rule is named).
  next_step(conn, finding_id, *, ledger=None, today=None)
      {'action', 'who', 'deadline', 'basis', 'expected_cents', 'buttons', 'instructions', ...}: what to do, who, by
      when and why, what it is worth, the buttons that do it in RemitWatch (the ids below), and the steps for work done
      outside it. Never an appeal for a line paid, settled, credited, reprocessed or waiting ('appeal_ok').
  explain(conn, finding_id, *, ledger=None, today=None)
      the three at once, from one gathering of the facts (what the item drawer asks for).

Button ids: build_packet, attach_note, find_note, upload_note, fax_payer, copy_instructions, mark_sent, log_outcome,
mark_posted, mark_billed, accept_pattern, let_go, reopen, request_era, open_in_ema, billed_patient and mark_done (a
patient-group denial: "Billed the patient" and "Done", the owner's decision 2).

Dates are shown as the pages show them (behind the sign-in); patient details are left to the pages' names switch: the
story holds no patient name, member id or record number, and only the last four characters of a check number.
"""
from __future__ import annotations

import json
import re
import sqlite3
from typing import Any, Iterable, Sequence

from . import activity
from . import answer_steps
from . import cancelled
from . import fee_share
from . import note_reader
from . import on_patient
from . import part_cut
from . import plan_price
from . import refunds
from . import refused_day
from . import returned
from . import silence
from . import states as S
from . import surgery_days
from . import token_drug
from . import ema_only
from . import followup, new_patient, surgery_package, twin_lines
from . import unanswered
from . import usual_limit
from . import what_worked
from .actions import OWNER_RULE_BACK
from .appeals import SUPPLY_RARCS, has_letter
from .refunds import INSURER_ASKS
from .codes import GLOBAL_DAYS, PAPER_CARCS, is_radiation_code, shared_group, whose
from .states import day, tail, usd

SOURCES = ("837", "835", "production", "ar", "weekly", "claim_status", "remitwatch")
BUTTONS = ("build_packet", "attach_note", "find_note", "upload_note", "fax_payer", "copy_instructions", "mark_sent", "log_outcome",
           "mark_posted", "mark_billed", "accept_pattern", "let_go", "reopen", "request_era", "open_in_ema", "billed_patient", "mark_done")
STATUS_WORDS = {"1": "processed as primary", "2": "processed as secondary", "3": "processed as tertiary", "4": "denied",
                "19": "processed as primary and forwarded to the next payer", "20": "processed as secondary and forwarded",
                "21": "processed as tertiary and forwarded", "22": "a reversal of an earlier answer",
                "23": "not its claim, forwarded", "25": "a predetermination"}
AR_WINDOW = ("The A/R export lists only lines with activity in its last 30 days and lines with a denial; a line missing "
             "from it is not closed or paid.")
SERVER_ONLY = "Each of EMA's postings is kept on the server; this site shows EMA's summaries of this line."
# the dashboard's copy keeps every 835 claim of an item's bill (cloud.SERVING_BUILD 8) but not EMA's single postings
COPY_NOTE = ("This site keeps every remittance of the bill. Each analysis works out each item's state from the full store, which also "
             "keeps each of EMA's postings.")
_SRC_ORDER = {"837": -1, "835": 0, "production": 1, "weekly": 2, "claim_status": 3, "ar": 4, "remitwatch": 5}
# on the dashboard's copy, which keeps no 837 claim file: the send the item's own evidence names
COPY_837_NOTE = "The 837 claim files are kept on the server; this site shows the send the analysis dated this item by."
_FREQ_WORDS = {"1": "an original claim", "7": "a replacement (corrected) claim", "8": "a void of the claim", "6": "a corrected claim"}
_PLACE_WORDS = {"P": "primary", "S": "secondary", "T": "tertiary"}


# ------------------------------------------------------------------------------------------------------------ helpers
def _meaning(code: str) -> str:
    from .codes import carc_text, rarc_text
    c = str(code or "")
    if c[:2] in ("CO", "PR", "OA", "PI", "CR") and "-" in c:
        return carc_text(c.split("-", 1)[1]) or ""
    return rarc_text(c) or carc_text(c) or ""


def _ckey(code: Any) -> str:
    """A reason code as letters and digits only (CO-97, CO 97 and co97 are one code)."""
    return re.sub(r"[^A-Z0-9]", "", str(code or "").upper())


def _poss(name: Any) -> str:
    """A name as its owner: Anthem / BCBS's, UMWA Health & Retirement Funds' (never Funds's)."""
    return whose(name)


def _of_day(ip: dict) -> str:
    """Which remittance answered a claim's other lines (evidence 'answered_in_part'): ' of Mar 28, 2026'."""
    return f" of {day(ip['on'])}" if ip.get("on") else " of a day it does not give"


def _same_reason(a: Any, b: Any) -> bool:
    """Two reason codes are one when their codes agree and their groups agree or one has none (EMA's exports write
    'CO-197', 'CO 197' or '197')."""
    def split(x: Any) -> tuple[str, str]:
        t = _ckey(x)
        m = re.fullmatch(r"(CO|PR|OA|PI|CR)?([A-Z0-9]+)", t)
        return (m.group(1) or "", m.group(2)) if m else ("", t)
    (ga, ca), (gb, cb) = split(a), split(b)
    return bool(ca) and ca == cb and (not ga or not gb or ga == gb)


def _codes(adj: Sequence, rmk: Sequence = (), status: str | None = None) -> list[dict]:
    out = []
    for g, c, a in adj:
        k = f"{g}-{c}" if g else str(c)
        out.append({"code": k, "meaning": _meaning(k), "amount_cents": a})
    for r in rmk:
        out.append({"code": r, "meaning": _meaning(r)})
    if status:
        out.append({"code": f"claim status {status}", "meaning": STATUS_WORDS.get(str(status), "")})
    return out


def _row(date: Any, source: str, kind: str, text: str, *, payer: Any = None, amount: int | None = None, codes: list | None = None,
         tags: Sequence = (), line: str | None = None, **extra: Any) -> dict:
    # a stored day as written; a moment (a person's mark, a fax) on the practice's calendar, as the states date it
    r = {"n": 0, "date": S._pday(date) or None, "source": source, "kind": kind, "payer": payer or None,
         "amount_cents": amount, "codes": codes or [], "text": _words(text), "decisive": False, "line": line, "tags": list(tags)}
    r.update(extra)
    return r


def _load(conn: sqlite3.Connection, finding_id: str) -> dict | None:
    if not S._table(conn, "findings"):
        return None
    cur = conn.execute("SELECT * FROM findings WHERE finding_id=?", (finding_id,))
    names = [d[0] for d in cur.description]
    r = cur.fetchone()
    return dict(zip(names, r)) if r else None


# what a remittance's provider-level entry says by its code: above zero (True) the payer kept money out of the check, below zero it
# added money to it, but for a balance carried forward, where no money moved
PLB_SAYS = {("WO", True): "took back {}", ("WO", False): "gave back {}", ("J1", True): "held back {}", ("J1", False): "gave back {}",
            ("FB", True): "held back {}, a balance carried forward,",
            ("FB", False): "carried {} forward to a later check, so no money moved on this one,",
            ("72", True): "took back {}, an authorized return,", ("72", False): "gave back {}, an authorized return,",
            ("C5", True): "held back {}, a temporary allowance,", ("C5", False): "gave back {}, a temporary allowance,",
            ("L6", True): "took back {} of interest", ("L6", False): "added {} of interest"}


def _kept_by(p: dict) -> str:
    """Who kept money back from a check, at the start of a sentence: its payer's name, or the one of a patient's two plans with it that did."""
    who = p.get("other_plan") or p["payer"] or "The payer"
    return who[:1].upper() + who[1:]


def _entry_says(p: dict) -> str:
    """PLB_SAYS for one entry of a claim, with its amount. An entry below zero that its own remittance offsets brought no money, or less than
    its amount (states: 'came', returned.less_than_said): it puts a recovery off, or books a refund the practice sent."""
    cents, came = p["cents"] or 0, p.get("came")
    if cents < 0 and came is not None:
        if came > 0:
            return f"gave back {usd(came)} (an entry of {usd(-cents)}, less what the same check kept back for the claim)"
        return (f"booked a refund of {usd(-cents)} from the practice, so no money came," if p["reason"] == "72" else
                f"put off taking {usd(-cents)} to a later check, so no money came,")
    return PLB_SAYS.get((p["reason"], cents > 0), "adjusted {}").format(usd(abs(cents)))


def _line_label(cpt: Any, svc: Any, mods: Any = None) -> str:
    m = ""
    if mods:
        try:
            ms = json.loads(mods) if isinstance(mods, str) and mods.startswith("[") else mods
        except ValueError:
            ms = mods
        if isinstance(ms, (list, tuple)):
            m = "-".join(str(x) for x in ms if x)
        else:
            m = str(ms).replace(",", "-").strip("-")
    return f"{cpt or '?'}{('-' + m) if m else ''} on {day(svc)}" if svc else f"{cpt or '?'}{('-' + m) if m else ''}"


# ------------------------------------------------------------------------------------------------- the story's rows
def _rows_835(fx: dict) -> list[dict]:
    f = fx["item"]
    out = []
    own_line = f.get("line_key")
    for x in fx["r835"]["rows"]:
        grp = S.row_group(x)[0]
        label = _line_label(x["code"], x["svc"], x.get("modifiers")) if x.get("line_key") else f"the claim of {day(x['svc'])}"
        parts = []
        if x["status"] == "22":
            parts.append(f"{x['payer']} reversed an earlier answer (claim status 22)")
        else:
            st = STATUS_WORDS.get(x["status"], f"claim status {x['status']}")
            if x["status"] == "19" and x.get("crossover"):
                st = f"processed as primary and forwarded to {x['crossover']}"
            parts.append(f"{x['payer']} answered ({st})")
        bits = []
        if x.get("line_key"):
            billed = x.get("ocode") if x.get("ocode") and x.get("ocode") != x["code"] else None
            bits.append(f"{label}" + (f", billed as {billed}, paid as {x['code']}" if billed else ""))
            bits.append(f"billed {usd(x['charge'])}")
            if x.get("allowed") is not None:
                bits.append(f"allowed {usd(x['allowed'])}")
            bits.append(f"paid {usd(x['paid'])}")
            if x.get("ounits") and x.get("units") is not None and abs(x["ounits"]) != abs(x["units"]):
                bits.append(f"units paid {x['units']:g} of {x['ounits']:g}")
        else:
            bits.append(f"claim billed {usd(x['claim_charge'])}, paid {usd(x['claim_paid'])}")
        adj = x["adj"] or x["cadj"]
        if adj:
            bits.append("; ".join(f"{g}-{c} {usd(a)}" + (f" ({_meaning(f'{g}-{c}')})" if _meaning(f'{g}-{c}') else "") for g, c, a in adj))
        rmk = list(x["rmk"]) + [r for r in x["crmk"] if r not in x["rmk"]]
        if rmk:
            bits.append("remarks " + ", ".join(f"{r}" + (f" ({_meaning(r)})" if _meaning(r) else "") for r in rmk))
        extra = []
        if x.get("freq") == "7":
            extra.append("a corrected (replacement) claim")
        if x.get("received"):
            extra.append(f"received by the payer on {day(x['received'])}")
        if x.get("read_as"):
            extra.append(f"the payer has the claim number as {x['read_as']}" + "".join(
                f", the letter {letter} for a {digit}" for letter, digit in (("O", "zero"), ("I", "one")) if letter in x["read_as"][2:]))
        if x.get("check_tail"):
            extra.append(f"check ending {x['check_tail']}")
        if str(x.get("method") or "").upper() == "NON":
            extra.append("this remittance moved no money (payment method NON)")
        if x.get("reversed_by"):
            extra.append("reversed later")
        text = parts[0] + ": " + "; ".join(bits) + (f" ({', '.join(extra)})" if extra else "") + "."
        tags = [f"r835:{x.get('line_key') or x['claim_key']}"]
        if own_line and x.get("line_key") == own_line:
            tags.append("own_remit")
        elif not own_line and x["claim_key"] == f.get("claim_key"):
            tags.append("own_remit")
        if x["status"] == "22":
            tags.append("reversal")
        out.append(_row(x["date"], "835", "reversal" if x["status"] == "22" else ("adjudication" if (x["paid"] or 0) == 0 else "payment"),
                        text, payer=grp, amount=x["paid"] if x.get("line_key") else x["claim_paid"], codes=_codes(adj, rmk, x["status"]),
                        tags=tags, line=label, claim_id=x["pcn"], check_tail=x.get("check_tail"), status=x["status"]))
    for p in fx["r835"].get("plb") or []:
        kept = (p["cents"] or 0) > 0
        whose = (f"its reference names claim {p['claim_id']}" if not p.get("settled") else
                 f"it names no claim on file, and its amount is to the cent the balance carried forward for claim {p['claim_id']}" if kept else
                 f"it names no claim, and its amount is to the cent what was still held back from claim {p['claim_id']} and from no other")
        out.append(_row(p["date"], "835", "takeback" if p["reason"] in ("WO", "72") and kept else "plb",
                        f"{_kept_by(p)} {_entry_says(p)} on {day(p['date'])} "
                        f"(provider-level adjustment {p['reason']}; {whose}; check ending {p['check_tail']}).", payer=S.row_group(p)[0],
                        amount=-(p["cents"] or 0) - (p.get("booked") or 0),
                        tags=["plb"] + ([] if kept or p["reason"] == "FB" or p.get("came") == 0 else [f"back:{p['date']}"])))
    return out


def _corrected(conn: sqlite3.Connection, fx: dict) -> dict | None:
    """states.paid_on_corrected_claim read on the store as the state read it (its 837 units included), so the panel's row,
    verdict and next step name the payment the state named."""
    had = "_conn" in fx
    fx.setdefault("_conn", conn)
    try:
        return S.paid_on_corrected_claim(fx)
    finally:
        if not had:
            fx.pop("_conn", None)


def _rows_paid_elsewhere(conn: sqlite3.Connection, fx: dict) -> list[dict]:
    """The payer's answer under another claim id (the corrected claim) on the check EMA posted to this service
    (states.paid_on_corrected_claim): a row of its own, never counted in this line's balance, which EMA's postings make."""
    out: list[dict] = []
    cc = _corrected(conn, fx)
    if cc:
        x = cc["row"]
        label = _line_label(x.get("code"), x.get("svc"), x.get("modifiers"))
        st = STATUS_WORDS.get(str(x.get("status") or ""), f"claim status {x.get('status')}")
        bits = [label, f"billed {usd(x.get('charge'))}"] + ([f"allowed {usd(x.get('allowed'))}"] if x.get("allowed") is not None else []) \
            + [f"paid {usd(x.get('paid'))}"]
        if x.get("adj"):
            bits.append("; ".join(f"{g}-{c} {usd(a)}" + (f" ({_meaning(f'{g}-{c}')})" if _meaning(f'{g}-{c}') else "") for g, c, a in x["adj"]))
        out.append(_row(x.get("date"), "835", "payment",
                        f"{x.get('payer')} answered ({st}) under claim {x.get('pcn')}, the corrected claim of this service, on the check EMA "
                        f"posted to it: " + "; ".join(bits) + f" (check ending {x.get('check_tail')}).",
                        payer=S.row_group(x)[0], amount=x.get("paid"), codes=_codes(x.get("adj") or [], x.get("rmk") or [], x.get("status")),
                        tags=[f"r835:{x.get('line_key')}", "paid_elsewhere"], line=label, claim_id=x.get("pcn"),
                        check_tail=x.get("check_tail"), status=x.get("status"), counted=False))
    return out


def _billed_for(dx: list[str]) -> str:
    """' for L57.0 and D22.5': the diagnoses a line of a claim sent points at ('' for none on file)."""
    return f" for {answer_steps._listed(dx)}" if dx else ""


def _rows_837(conn: sqlite3.Connection, fx: dict) -> tuple[list[dict], list[str]]:
    """Each send of the item's bill in the 837 claim files (every submission, every payer: what the practice sent, and
    when): the day it went out, the claim id, the payer and its place on the claim (SBR01; the payer before it and what it
    left the patient, where the 837 says), an original, a replacement or a void, and the item's own services billed on it
    with their charges and the diagnoses each was billed for. On the dashboard's copy, which keeps no 837 file, the send the item's evidence names (sent_837),
    with a note. ([rows], [notes])."""
    f = fx["item"]
    b = S.bill_of(f.get("patient_control_number"))
    keys = {(str(d or "")[:10], c) for d, c in S._service_keys(f)}
    out: list[dict] = []
    if b and S._table(conn, "claims_837"):
        cols = S._cols(conn, "claims_837")
        more = ("payer_resp, other_payer_name, other_paid_cents, other_left_cents, other_pr_cents, read_version" if "payer_resp" in cols
                else "NULL, NULL, NULL, NULL, NULL, NULL")
        sends = conn.execute(f"""SELECT claim_837_key, patient_control_number, bht_created, TRIM(COALESCE(frequency_code, '')), payer_name,
                                        total_charge_cents, {more}
                                 FROM claims_837 WHERE patient_control_number >= ? AND patient_control_number < ?
                                 ORDER BY bht_created, patient_control_number, claim_837_key""", (b, b + "~")).fetchall()
        lines: dict[str, list] = {}
        if S._table(conn, "lines_837"):
            points = "diagnosis_pointers" if "diagnosis_pointers" in S._cols(conn, "lines_837") else "NULL"
            for key, code, dos, mods, chg, units, places in conn.execute(
                    f"""SELECT claim_837_key, procedure_code, service_date, modifiers, charge_cents, units, {points} FROM lines_837
                       WHERE patient_control_number >= ? AND patient_control_number < ? ORDER BY claim_837_key, line_seq""", (b, b + "~")):
                lines.setdefault(key, []).append((code, str(dos or "")[:10], mods, chg, units, places))
        listed = (dict(conn.execute("SELECT claim_837_key, diagnoses FROM claims_837 WHERE patient_control_number >= ? AND "
                                    "patient_control_number < ? AND diagnoses IS NOT NULL", (b, b + "~")).fetchall())
                  if "diagnoses" in cols else {})
        from .x12_837 import dotted, later_payers_send, line_diagnoses
        for key, cid, bht, freq, payer, total, resp, other, other_paid, left, pr, version in sends:
            if S.bill_of(cid) != b:
                continue
            own = [x for x in lines.get(key, []) if (x[1], x[0]) in keys] if keys else lines.get(key, [])
            rest = len(lines.get(key, [])) - len(own)
            billed = "; ".join(f"{_line_label(c, d, m)} billed {usd(chg)}" + (f" ({u:g} units)" if u and u != 1 else "") + _billed_for(
                [dotted(x) for x in line_diagnoses(listed.get(key), places)]) for c, d, m, chg, u, places in own)
            what = _FREQ_WORDS.get(freq, "a claim")
            place = _PLACE_WORDS.get(str(resp or "").upper())
            bits = [f"Sent electronically to {payer or 'the payer'} as claim {cid}, {what}" + (f", as its {place} payer" if place and place != "primary" else "")]
            later = later_payers_send(resp, {"other_payer_name": other, "other_paid_cents": other_paid, "other_left_cents": left,
                                             "other_pr_cents": pr, "read_version": version})
            if later and (other or other_paid is not None):
                # sent after the payer before it answered (a claim to the primary lists the secondary in its other-payer
                # loop without any answer: that is no 'after X answered', fx-837-r1-4, r2-1)
                lft = left if left is not None else pr
                bits.append(f"after {other or 'another payer'} answered it" + (f" (paid {usd(other_paid)}" if other_paid is not None else "")
                            + (f", left the patient {usd(lft)})" if lft is not None else (")" if other_paid is not None else "")))
            if billed:
                bits.append(billed)
            if rest > 0:
                bits.append(f"and {rest} other {'line' if rest == 1 else 'lines'}")
            bits.append(f"claim total {usd(total)}")
            tags = ["837"] + (["own_send"] if cid == f.get("patient_control_number") else [])
            out.append(_row(bht, "837", "void" if freq == "8" else "send", "; ".join(bits) + ".", payer=payer, amount=total,
                            tags=tags, claim_id=cid, line=_line_label(own[0][0], own[0][1], own[0][2]) if own else None))
        return out, []
    sent = (S._ev(f).get("sent_837") or {}) if f.get("evidence") else {}
    if sent.get("day"):
        what = _FREQ_WORDS.get(str(sent.get("frequency") or ""), "a claim")
        place = _PLACE_WORDS.get(str(sent.get("payer_resp") or "").upper())
        n = int(sent.get("sends") or 1)
        out.append(_row(sent["day"], "837", "send", f"Sent electronically to {sent.get('payer') or 'the payer'} as claim "
                        f"{f.get('patient_control_number')}, {what}" + (f", as its {place} payer" if place and place != "primary" else "")
                        + (f" (sent {n} times, first on {day(sent.get('first'))})" if n > 1 else "") + ".",
                        payer=sent.get("payer"), tags=["837", "own_send"], claim_id=f.get("patient_control_number")))
        return out, [COPY_837_NOTE]
    return out, []


def _remit_days(fx: dict) -> dict[str, str]:
    """The days a payer's answer was posted in EMA on the item's line (a payment or a $0 row with a check), with the check."""
    out: dict[str, str] = {}
    for p in fx["ema"]["pays"]:
        if p["posted"] and (p["check"] or p["cents"]):
            out.setdefault(p["posted"], p["check_tail"])
    return out


def _era_writeoffs(conn: sqlite3.Connection, f: dict) -> list[dict]:
    """EMA's ERA-lines export for the item's line: how EMA's posting rule handled each reason (WRITE_OFF, IGNORE,
    TRANSFER)."""
    if not f.get("line_key") or not S._table(conn, "line_handling"):
        return []
    out = []
    for carc, status, cents, when in conn.execute(
            """SELECT carc, adjustment_status, adjustments_cents, transaction_date FROM line_handling WHERE line_key=?
               ORDER BY transaction_date""", (f["line_key"],)):
        out.append({"carc": carc, "status": (status or "").upper(), "cents": cents or 0, "date": (when or "")[:10] or None})
    return out


def _ledger_postings(conn: sqlite3.Connection, ledger: Any, fx: dict) -> tuple[list[dict], list[dict]] | None:
    """Every posting on the item's EMA lines from the server's ledger, and the patient's own postings for the same
    patient, date and code (patient rows carry no claim). None when there is no ledger."""
    if ledger is None or not fx["ema"]["lines"]:
        return None
    lc = ledger.conn if hasattr(ledger, "conn") else ledger
    rows, pat = [], []
    persons = {}
    if "person" in S._cols(conn, "ema_lines"):
        for ln in fx["ema"]["lines"]:
            r = conn.execute("SELECT person FROM ema_lines WHERE link=? AND svc=? AND cpt=?", (ln["link"], ln["svc"], ln["cpt"])).fetchone()
            if r and r[0] is not None:
                persons[(ln["svc"], ln["cpt"])] = r[0]
    q = """SELECT p.posted, p.svc, p.cpt, p.units, p.link, p.check_no, p.grp, p.code, k.name, s.name, a.name, py.name, pp.name,
                  p.charges, p.ins_charges, p.ins_paid, p.pat_paid, p.contractual, p.noncontractual, p.pat_adj, p.allowed, p.flags
           FROM postings p LEFT JOIN names k ON k.id = p.kind LEFT JOIN names s ON s.id = p.status LEFT JOIN names a ON a.id = p.action
           LEFT JOIN names py ON py.id = p.payer LEFT JOIN names pp ON pp.id = p.primary_payer"""
    cols = ("posted", "svc", "cpt", "units", "link", "check_no", "grp", "code", "kind", "status", "action", "payer", "primary_payer",
            "charges", "ins_charges", "ins_paid", "pat_paid", "contractual", "noncontractual", "pat_adj", "allowed", "flags")
    for ln in fx["ema"]["lines"]:
        for r in lc.execute(q + " WHERE p.link = ? AND p.svc = ? AND COALESCE(p.cpt, '') = ? ORDER BY p.posted, p.rowid",
                            (ln["link"], ln["svc"], ln["cpt"])):
            rows.append(dict(zip(cols, r)))
        person = persons.get((ln["svc"], ln["cpt"]))
        if person is not None:
            for r in lc.execute(q + " WHERE p.link IS NULL AND p.person = ? AND p.svc = ? AND COALESCE(p.cpt, '') = ? AND (p.flags & 16) <> 0"
                                    " ORDER BY p.posted, p.rowid", (person, ln["svc"], ln["cpt"])):
                d = dict(zip(cols, r))
                d["joined"] = ln.get("pat_join") == "one"
                d["tied"] = ln.get("pat_join") == "allocated"
                pat.append(d)
    return rows, pat


def _check_in_835(conn: sqlite3.Connection, checks: Sequence[tuple]) -> dict:
    """{(check, payer): (its money is in an 835, the trace of the 835 a number no 835 carries stands for, that 835's date)}
    from the checks table: a number EMA posted that no 835 carries, paired one to one with an 835 EMA has under no number
    (C1 'misnumbered'), is that 835's payment."""
    out: dict = {}
    if not S._table(conn, "ema_checks"):
        return out
    for chk, payer in set(checks):
        if not chk:
            continue
        r = conn.execute("SELECT c.match, c.cause, c.pair_trace, t.payment_date FROM ema_checks c LEFT JOIN transactions t "
                         "ON t.transaction_key = c.pair_trace WHERE c.check_no=? AND c.payer=?", (chk, payer or "")).fetchone()
        if r:
            mis = r[1] == "misnumbered" and bool(r[2])
            out[(chk, payer or "")] = (r[0] in ("exact", "loose") or mis, r[2] if mis else None, r[3] if mis else None)
    return out


def _carried(pay_835: dict, chk: str | None, payer: str | None, in_835: Any) -> tuple[bool, str]:
    """(its money is in an 835, the words for it) for one EMA payment row."""
    got = pay_835.get((chk, payer or "")) if chk else None
    if got and got[1]:
        return True, (f"no 835 carries this number; it is the 835 payment of {day(got[2])}, posted under another number" if got[2]
                      else "no 835 carries this number; it is an 835 payment posted under another number")
    if (got and got[0]) or in_835:
        return True, "an 835 is on file for this check"
    return False, "no 835 is on file for this check"


def _tied_row(ln: dict) -> dict:
    """The patient's money of a day and code two or more claims share, tied to this line (states._tie_several): the day's
    payments are exactly what the claims leave open together, so this line's open amount is the patient's payment."""
    d = ln.get("pat_day") or {}
    label = _line_label(ln.get("cpt"), ln.get("svc"))
    mine, n = int(ln.get("pat_allocated") or 0), int(d.get("lines") or 2)
    return _row(d.get("last_paid"), "production", "patient_tied",
                f"The patient's payments for {label} with no claim link come to {usd(d.get('paid'))}, exactly what the patient's {n} "
                f"claims of the day leave open: {usd(mine)} of it is this line's, counted as the patient's payment here.",
                amount=mine, tags=["patient", "patient_tied"], line=label, counted=True)


def _rows_patient_side(fx: dict) -> list[dict]:
    """A claim with no EMA line of its own whose services EMA holds on the patient's side alone (states._patient_side, the
    list fix of 11 Dec 2026): what EMA's postings without a claim link carry for each, from the store's summaries. Never
    counted on a line: the claim has none."""
    out: list[dict] = []
    for r in fx.get("patient_side") or []:
        label = _line_label(r.get("cpt"), r.get("svc"))
        c, p, a = int(r.get("charges") or 0), int(r.get("pat_paid") or 0), int(r.get("pat_adj") or 0)
        if c:
            out.append(_row(r.get("first_charge_posted") or r.get("first_posted"), "production", "patient_charge",
                            f"EMA charged {label} on the patient's side, with no claim: {usd(c)}.", amount=c,
                            tags=["patient", "patient_side"], line=label))
        if p:
            out.append(_row(r.get("last_paid") or r.get("last_posted"), "production", "patient_payment",
                            f"The patient paid {usd(p)} for {label} in all" + (f", the last on {day(r['last_paid'])}" if r.get("last_paid") else "")
                            + " (EMA's postings with no claim link; the days of each are kept on the server).", amount=p,
                            tags=["patient", "patient_side"], line=label))
        if a:
            out.append(_row(r.get("last_posted"), "production", "patient_adjustment",
                            f"{usd(a)} of {label} was taken off the patient's balance (EMA's postings with no claim link).", amount=a,
                            tags=["patient", "patient_side"], line=label))
    return out


def _rows_production(conn: sqlite3.Connection, fx: dict, ledger: Any) -> tuple[list[dict], dict, list[str]]:
    """EMA's postings on the item's lines, the totals they add up to, and notes. With the ledger: every posting. Without
    it: the store's summaries (payments by check and day, reasons with their first and last posting days)."""
    f = fx["item"]
    out: list[dict] = []
    notes: list[str] = []
    lines = fx["ema"]["lines"]
    if not lines:
        return _rows_patient_side(fx), {}, notes
    rdays = _remit_days(fx)
    era = _era_writeoffs(conn, f)
    era_wo = [h for h in era if h["status"] == "WRITE_OFF"]
    first_remit = min(rdays) if rdays else None
    itemized = {"charges": 0, "ins_paid": 0, "contractual": 0, "noncontractual": 0, "pat_paid": 0, "pat_adj": 0}

    def adj_text(grp: str, code: str, kind: str | None, contr: int, nonc: int, posted: str | None) -> tuple[str, list]:
        k = f"{grp}-{code}" if grp else (code or kind or "")
        what = "Contractual" if contr and not nonc else ("Non-contractual" if nonc and not contr else "Contractual and non-contractual")
        cents = (contr or 0) + (nonc or 0)
        when = ""
        tags = []
        if posted:
            if posted in rdays:
                when = f", posted the day the remittance was posted (check ending {rdays[posted]})"
                tags.append("adj_at_posting")
            elif first_remit:
                gap = S._days(first_remit, posted)
                when = (f", {gap} days after the remittance was posted, on a day with no remittance posted" if gap and gap > 0
                        else ", before the remittance was posted")
                tags.append("adj_later" if gap and gap > 0 else "adj_before")
        rule = ""
        if grp and any(_same_reason(k, h["carc"]) for h in era_wo) and "adj_at_posting" in tags:
            rule = ". EMA's posting rule wrote this off (EMA's ERA export marks it written off)"
            tags.append("rule_proven")
        meaning = _meaning(k) if grp else ""
        if not contr and not nonc:
            return f"EMA posted the reason {k}" + (f" ({meaning})" if meaning else "") + f", with no amount{when}{rule}.", tags
        return (f"{what} adjustment {usd(cents)}, reason {k}" + (f" ({meaning})" if meaning else "") +
                (f", EMA kind '{kind}'" if kind and kind != code else "") + when + rule + "."), tags

    led = _ledger_postings(conn, ledger, fx)
    pay_835 = {}
    if led is not None:
        rows, pat = led
        pay_835 = _check_in_835(conn, [(r["check_no"], r["payer"]) for r in rows if r["check_no"]])
        for r in rows:
            label = _line_label(r["cpt"], r["svc"])
            if r["charges"]:
                itemized["charges"] += r["charges"]
                if r["charges"] < 0:
                    out.append(_row(r["posted"], "production", "charge_void", f"EMA reversed the charge of {label}: {usd(r['charges'])}: the "
                                    "claim was voided or re-created, so this service may be billed on another claim.",
                                    amount=r["charges"], tags=["charge", "charge_void"], line=label))
                else:
                    out.append(_row(r["posted"], "production", "charge", f"Charged {label}: {usd(r['charges'])}"
                                    + (f", {r['units']:g} units" if r.get("units") and r["units"] != 1 else "")
                                    + (f"; primary payer {r['primary_payer']}" if r.get("primary_payer") else "") + ".",
                                    amount=r["charges"], tags=["charge"], line=label))
            if r["ins_paid"] or r["check_no"]:
                itemized["ins_paid"] += r["ins_paid"] or 0
                in835, has = _carried(pay_835, r["check_no"], r["payer"], False)
                kind = "payment" if (r["ins_paid"] or 0) > 0 else ("takeback" if (r["ins_paid"] or 0) < 0 else "zero_answer")
                verb = {"payment": f"paid {usd(r['ins_paid'])}", "takeback": f"took back {usd(-(r['ins_paid'] or 0))}",
                        "zero_answer": "answered $0.00"}[kind]
                out.append(_row(r["posted"], "production", kind, f"{r['payer'] or 'Insurance'} {verb} on {label}, posted {day(r['posted'])} "
                                f"(check ending {tail(r['check_no']) or '?'}; {has}).", payer=r["payer"], amount=r["ins_paid"] or 0,
                                tags=[f"pay:{r['posted']}:{tail(r['check_no'])}", "pay_no835" if not in835 else "pay_835"], line=label,
                                check_tail=tail(r["check_no"]), in_835=bool(in835)))
            if r["contractual"] or r["noncontractual"]:
                itemized["contractual"] += r["contractual"] or 0
                itemized["noncontractual"] += r["noncontractual"] or 0
                text, tags = adj_text(r["grp"] or "", r["code"] or "", r["kind"], r["contractual"] or 0, r["noncontractual"] or 0, r["posted"])
                code = f"{r['grp']}-{r['code']}" if r["grp"] else (r["code"] or r["kind"] or "")
                out.append(_row(r["posted"], "production", "adjustment", text, payer=r["payer"],
                                amount=(r["contractual"] or 0) + (r["noncontractual"] or 0),
                                codes=[{"code": code, "meaning": _meaning(code)}] if code else [],
                                tags=tags + [f"adj:{code}"], line=label))
            if r["pat_paid"] or r["pat_adj"]:
                itemized["pat_paid"] += r["pat_paid"] or 0
                itemized["pat_adj"] += r["pat_adj"] or 0
                out.append(_row(r["posted"], "production", "patient_payment" if r["pat_paid"] else "patient_adjustment",
                                f"Patient {'paid' if r['pat_paid'] else 'adjustment'} {usd(r['pat_paid'] or r['pat_adj'])} on {label}.",
                                amount=r["pat_paid"] or r["pat_adj"], tags=["patient"], line=label))
        for r in pat:
            label = _line_label(r["cpt"], r["svc"])
            if not (r["pat_paid"] or r["pat_adj"]):
                continue
            joined = r.get("joined")
            if joined:
                itemized["pat_paid"] += r["pat_paid"] or 0
                itemized["pat_adj"] += r["pat_adj"] or 0
            amt = r["pat_paid"] or r["pat_adj"]
            what = "paid" if r["pat_paid"] else "had an adjustment of"
            tied = not joined and r.get("tied")
            out.append(_row(r["posted"], "production", "patient_payment" if r["pat_paid"] else "patient_adjustment",
                            f"The patient {what} {usd(amt)} for {label}, posted {day(r['posted'])}" + (
                                "" if joined else " (EMA ties patient money to no claim, and two claims share this patient, date and "
                                                  "code: the day's payments are tied to the claims together, below)" if tied else
                                " (EMA ties patient money to no claim, and two claims share this patient, date and code, so it is not "
                                "counted on this line)") + ".",
                            amount=amt, tags=["patient"] + ([] if joined else ["patient_day"] if tied else ["patient_unjoined"]),
                            line=label, counted=bool(joined)))
        for ln in lines:
            if ln.get("pat_join") == "allocated" and ln.get("pat_day"):
                # the day's payments meet what the patient's claims leave open to the cent (states._tie_several): this line's
                # share is counted once, as the summary counts it
                itemized["pat_paid"] += int(ln.get("pat_allocated") or 0)
                out.append(_tied_row(ln))
    else:
        notes.append(SERVER_ONLY)
        for ln in lines:
            label = _line_label(ln["cpt"], ln["svc"])
            if ln.get("charges"):
                itemized["charges"] += ln["charges"]
                out.append(_row(ln.get("first_charge_posted") or ln.get("first_posted"), "production", "charge",
                                f"Charged {label}: {usd(ln['charges'])}" + (f", {ln['units']:g} units" if ln.get("units") and ln["units"] != 1 else "")
                                + (f"; primary payer {ln['primary_payer']}" if ln.get("primary_payer") else "") + ".",
                                amount=ln["charges"], tags=["charge"], line=label))
        pay_835 = _check_in_835(conn, [(p.get("check"), p.get("payer") or "") for p in fx["ema"]["pays"] if p.get("check")])
        for p in fx["ema"]["pays"]:
            label = _line_label(p["cpt"], p["svc"])
            itemized["ins_paid"] += p["cents"] or 0
            in835, has = _carried(pay_835, p.get("check"), p.get("payer"), p["in_835"])
            kind = "payment" if (p["cents"] or 0) > 0 else ("takeback" if (p["cents"] or 0) < 0 else "zero_answer")
            verb = {"payment": f"paid {usd(p['cents'])}", "takeback": f"took back {usd(-(p['cents'] or 0))}", "zero_answer": "answered $0.00"}[kind]
            out.append(_row(p["posted"], "production", kind, f"{p['payer'] or 'Insurance'} {verb} on {label}, posted {day(p['posted'])} "
                            f"(check ending {p['check_tail'] or '?'}; {has}).", payer=p["payer"], amount=p["cents"] or 0,
                            tags=[f"pay:{p['posted']}:{p['check_tail']}", "pay_no835" if not in835 else "pay_835"], line=label,
                            check_tail=p["check_tail"], in_835=in835))
        listed = {"contractual": 0, "noncontractual": 0}
        for z in fx["ema"]["reasons"]:
            label = _line_label(z["cpt"], z["svc"])
            if not (z["contr"] or z["nonc"]) and z["grp"] == "PR" and z["code"] in S.PATIENT_SHARE:
                continue
            listed["contractual"] += z["contr"] or 0
            listed["noncontractual"] += z["nonc"] or 0
            text, tags = adj_text(z["grp"], z["code"], None, z["contr"] or 0, z["nonc"] or 0, z["first"])
            if z.get("last") and z["last"] != z["first"]:
                text = text[:-1] + f" (first posted {day(z['first'])}, last {day(z['last'])})."
                if z["last"] not in rdays and "adj_at_posting" in tags:
                    tags = [t for t in tags if t != "rule_proven"] + ["adj_later"]
            code = f"{z['grp']}-{z['code']}" if z["grp"] else z["code"]
            out.append(_row(z["first"], "production", "adjustment", text, payer=z["payer"], amount=(z["contr"] or 0) + (z["nonc"] or 0),
                            codes=[{"code": code, "meaning": _meaning(code)}] if code else [], tags=tags + [f"adj:{code}"], line=label))
        tot = S._ema_line_totals(fx)
        rest_c = tot["contractual"] - listed["contractual"]
        rest_n = tot["noncontractual"] - listed["noncontractual"]
        if rest_c or rest_n:
            out.append(_row(None, "production", "adjustment_summary",
                            f"Other adjustments EMA posted on this line: contractual {usd(rest_c)}, non-contractual {usd(rest_n)} "
                            "(routine reductions such as CO-45; each is listed on the server).", amount=rest_c + rest_n, tags=["summary"]))
        itemized["contractual"] = tot["contractual"]
        itemized["noncontractual"] = tot["noncontractual"]
        if tot["pat_paid"] or tot["pat_adj"]:
            out.append(_row(None, "production", "patient_summary",
                            f"The patient paid {usd(tot['pat_paid'])}" + (f" and had adjustments of {usd(tot['pat_adj'])}" if tot["pat_adj"] else "")
                            + " on this line in all (the days of each are kept on the server).", amount=tot["pat_paid"], tags=["patient", "summary"]))
            itemized["pat_paid"] = tot["pat_paid"]
            itemized["pat_adj"] = tot["pat_adj"]
        out += [_tied_row(ln) for ln in lines if ln.get("pat_join") == "allocated" and ln.get("pat_day")]
    # status and action, as context only
    seen = set()
    for e in fx["ema"]["events"]:
        k = (e["kind"], e["value"])
        if k in seen or not e.get("value"):
            continue
        seen.add(k)
        if e["kind"] == "resent":       # ("Denied|2026-11-20": the status that changed, and the report that still said so)
            was, _bar, after = str(e["value"]).rpartition("|")
            sent = _read_as_sent(fx, e.get("first_seen"))
            out.append(_row(e.get("first_seen"), "production", "ema_resent", f"EMA's claim status went from {was} (its report of {day(after)}) back to "
                            + ("the payer: the claim was sent again, " if sent else "waiting on the payer, ")
                            + f"first seen on the Production report of {day(e.get('first_seen'))}.", tags=["ema_resent"] + (["work"] if sent else [])))
            continue
        if e["kind"] == "left_batch":
            was, _bar, after = str(e["value"]).rpartition("|")
            out.append(_row(e.get("first_seen"), "production", "ema_resent",
                            f"EMA's claim status went from {was} (its report of {day(after)}) to its payer: the claim left the batch, first seen on "
                            f"the Production report of {day(e.get('first_seen'))}.", tags=["ema_resent"]))
            continue
        kind = S.action_kind(e["value"]) if e["kind"] == "action" else None
        word = "claim action" if e["kind"] == "action" else "claim status"
        out.append(_row(e.get("first_seen"), "production", "ema_" + e["kind"],
                        f"EMA {word} '{e['value']}', first seen on the Production report of {day(e.get('first_seen'))}"
                        + ("; a claim status is claim-level and undated: it never says how this line ended" if e["kind"] == "status" else "")
                        + (f" (work: {S.WORK_WORDS.get(kind, kind)})" if kind else "") + ".", tags=["ema_" + e["kind"]] + (["work"] if kind else [])))
    for h in era:
        out.append(_row(h["date"], "weekly", "era_line", f"EMA's ERA-lines export: {h['carc'] or 'a reason'} {usd(h['cents'])} "
                        + ("written off by EMA's posting rule" if h["status"] == "WRITE_OFF" else
                           "left open for a person" if h["status"] == "IGNORE" else f"handled {h['status'] or 'in a way not on file'}") + ".",
                        amount=h["cents"], codes=[{"code": h["carc"], "meaning": _meaning(h["carc"] or "")}] if h["carc"] else [],
                        tags=["era", f"era:{_ckey(h['carc'])}"]))
    return out, itemized, notes


def _read_as_sent(fx: dict, on: Any) -> bool:
    """Whether the rules read EMA's claim status that went back to the payer, first seen on this day, as the claim sent again. A payment taken
    back opens a claim in EMA too, and so may the payer's own second look. A claim no payer answered has nothing else to explain it."""
    return not fx["item"].get("payment_date") or any(str(e.get("date") or "")[:10] == str(on or "")[:10] for e in S._sent_again_in_ema(fx))


def _rows_ar(fx: dict) -> list[dict]:
    out = []
    for a in fx["ar"]:
        label = _line_label(a.get("cpt"), a.get("svc"))
        bits = [f"balance {usd(a.get('exposure'))}"]
        if a.get("denial"):
            bits.append(f"denial {usd(a['denial'])}")
        bits.append(f"status {a.get('status') or 'none'}")
        if a.get("action"):
            bits.append(f"claim action '{a['action']}'" + (f", first on the A/R of {day(a['hist_action_on'])}" if a.get("hist_action_on") else ""))
        if a.get("follow_up"):
            bits.append(f"follow-up {day(a['follow_up'])}")
        if a.get("denial_category"):
            bits.append(f"denial category '{a['denial_category']}'")
        if a.get("has_note"):
            kinds = [k for k in str(a.get("note_kind") or "").split(",") if k and k not in S.NOTE_MARKS]
            first = a.get("hist_note_changed") or a.get("hist_first_seen")
            bits.append("a billing note exists" + (f" (about {', '.join(S.WORK_WORDS.get(k, k.replace('_', ' ')) for k in kinds)})" if kinds else "")
                        + (f", first on the A/R of {day(first)}" if first else ""))
        sent = _read_as_sent(fx, a.get("hist_resent_on"))
        for on, was, after, how in ((a.get("hist_resent_on"), a.get("hist_resent_from"), a.get("hist_resent_after"),
                                     "to the payer: the claim was sent again" if sent else "back to waiting on the payer"),
                                    (a.get("hist_left_batch_on"), "its batch", a.get("hist_left_batch_after"), "to the payer: the claim left the batch")):
            if on:
                out.append(_row(on, "ar", "ema_resent", f"EMA's claim status went from {was} (its A/R of {day(after)}) {how}, first seen "
                                f"on the A/R of {day(on)}.", tags=["ema_resent"] + (["work"] if "again" in how else []), claim_id=a.get("claim_id")))
        # what the note was read as, and by what (the note reader: the AI, or the keywords alone), as a person checks it
        read = note_reader.describe(a)
        out.append(_row(a.get("as_of"), "ar", "ar_row", f"On EMA's A/R of {day(a.get('as_of'))} ({a.get('party') or 'insurance'}, "
                        f"{a.get('coverage') or 'coverage not named'}): {label}: " + "; ".join(bits) + "." + (f" {read}" if read else ""),
                        amount=a.get("exposure"), tags=["ar"] + (["ar_note"] if a.get("has_note") else []), line=label,
                        claim_id=a.get("claim_id")))
    # the service on the patient's own account (a Patient row: EMA names no claim on it, so it is tied to the item's line by
    # the patient EMA names, the day and the code: states._ar_patient): what EMA billed the patient (the owner's order of 8 Dec)
    for a in fx.get("ar_patient") or []:
        label = _line_label(a.get("cpt"), a.get("svc"))
        credit = str(a.get("balance_type") or "").strip().lower() == "credit"
        aging = f", aging from {day(a['aging_date'])}" if a.get("aging_date") else ""
        # what the row holds open (an export with more aging buckets holds it beyond the current one: states._ar_cents)
        held = a.get("balance") if credit else S._ar_cents(a)
        out.append(_row(a.get("as_of"), "ar", "ar_row", f"On EMA's A/R of {day(a.get('as_of'))} ({a.get('party') or 'Patient'}, "
                        f"{a.get('coverage') or 'self-pay'}): {label}: " + (f"a credit of {usd(held)}" if credit else f"balance {usd(held)}")
                        + f" on the patient's own account{aging}.", amount=held, tags=["ar", "ar_patient"], line=label))
    return out


def _rows_weekly(conn: sqlite3.Connection, fx: dict) -> list[dict]:
    """The weekly exports' charge lines for the item's services, and the claim-status rows of its bill."""
    f = fx["item"]
    out = []
    keys = set(S._service_keys(f))
    b = S.bill_of(f.get("patient_control_number"))
    if b and S._table(conn, "ema_rows"):
        cols = S._cols(conn, "ema_rows")
        icd = "icd10" if "icd10" in cols else "NULL"
        for cid, svc, cpt, mods, units, chg, pay, st, when, fam in conn.execute(
                """SELECT claim_id, service_date, cpt, modifiers, units, charges_cents, insurance_payments_cents, claim_status,
                           COALESCE(transaction_date, posted_date), family
                    FROM ema_rows WHERE claim_id >= ? AND claim_id < ? AND family = 'charge_lines'""", (b, b + "~")):
            if S.bill_of(cid) != b or ((svc or "")[:10], cpt) not in keys and keys:
                continue
            label = _line_label(cpt, svc, mods)
            out.append(_row(when, "weekly", "charge_line", f"EMA's charge-line export: {label}, {units or 1:g} units, charge {usd(chg)}"
                            + (f", insurance paid {usd(pay)}" if pay else "") + (f", claim status {st}" if st else "") + ".",
                            amount=chg, tags=["weekly"], line=label, claim_id=cid))
        if icd != "NULL":
            dx = {}
            for cid, svc, cpt, dxs in conn.execute("""SELECT claim_id, service_date, cpt, icd10 FROM ema_rows WHERE claim_id >= ? AND claim_id < ?
                                                     AND family = 'charge_lines' AND icd10 IS NOT NULL""", (b, b + "~")):
                if S.bill_of(cid) == b and ((svc or "")[:10], cpt) in keys:
                    dx[cpt] = dxs
            if dx:
                out.append(_row(None, "weekly", "diagnosis", "Diagnoses on the charge lines: " + "; ".join(f"{k}: {v}" for k, v in sorted(dx.items())) + ".",
                                tags=["weekly", "diagnosis"]))
    for x in fx["exports"]:
        bits = [f"status {x['status'] or 'none'}"]
        if x.get("submitted"):
            bits.append(f"submitted {day(x['submitted'])}")
        if x.get("denied"):
            bits.append(f"denied {day(x['denied'])}")
        out.append(_row(x.get("submitted") or x.get("denied"), "claim_status", "claim_status",
                        f"EMA's claim-status export, claim {x['claim_id']} ({_line_label(x.get('cpt'), x.get('svc'))}): " + ", ".join(bits)
                        + ". A claim status is claim-level: it never says how this line ended.", tags=["claim_status"], claim_id=x["claim_id"]))
    return out


def _rows_remitwatch(fx: dict) -> list[dict]:
    f = fx["item"]
    out = [_row(f.get("first_seen"), "remitwatch", "raised", f"RemitWatch listed this item: {f.get('title') or f.get('signal')}.",
                amount=f.get("shortfall_cents"), tags=["raised"])]
    words = {"open": "To do", "in_progress": "Started", "appealed": "Sent", "resolved": "Paid", "lost": "Lost", "dismissed": "Let go"}
    for e in fx["rw"]["events"]:
        k = e["kind"]
        if k == "manual":
            text = f"{e['actor'] or 'A person'} set it to {words.get(e['to'], e['to'])}" + (f": {e['note']}" if e.get("note") else "")
        elif k == "paid_on_later_remit":
            text = f"Closed automatically: {e.get('note') or 'paid on a later remittance'}"
        elif k == "reopened":
            said = str(e.get("note") or "")
            # an item the owner's rule for a code let go that an analysis listed again writes its own line (actions.
            # owner_rule_back_note: it now holds money on other codes); the row adds the full stop below
            text = (said.rstrip(". ") if said.startswith(OWNER_RULE_BACK) else
                    "Reopened automatically: the payment it was closed on no longer stands")
        elif k == "hidden":
            said = str(e.get("note") or "")
            # the owner's rule for a code from every payer writes its own line (actions.rule_event_note): it is the owner's.
            # The owner's words usually end a sentence already, and the row adds the full stop below
            text = (f"Let go: {said.rstrip('. ')}" if said.startswith(S.OWNER_RULE_NOTE) else
                    f"Let go by a hide rule: {said}".rstrip(": "))
        elif k == "unhidden":
            text = "Brought back: the hide rule was removed"
        elif k == "signal_changed":
            text = f"Carried over from an earlier item: {e.get('note') or ''}".rstrip(": ")
        elif k == "packet":
            text = "Appeal packet built" + (f": {e['note']}" if e.get("note") else "")
        elif k == "note_lookup":
            text = "Visit note looked up" + (f": {e['note']}" if e.get("note") else "")
        elif k in ("override_carried", "confirmed_carried"):
            continue
        else:
            text = e.get("note") or k.replace("_", " ")
        out.append(_row(e["at"], "remitwatch", k, text + ".", tags=["rw:" + k], amount=e.get("cents") if k == "manual" else None))
    for x in fx["rw"]["faxes"]:
        when = S.fax_day(x.get("sent_at"), x.get("created_at")) or None       # the day it went, as the states date it
        if (x.get("direction") or "out") == "in":
            out.append(_row(when, "remitwatch", "fax_in", f"Fax received from {x.get('payer_group') or 'the payer'}.", tags=["fax_in"]))
            continue
        out.append(_row(when, "remitwatch", "fax", f"Faxed to {x.get('payer_group') or 'the payer'} ({(x.get('purpose') or 'appeal').replace('_', ' ')}, "
                        f"level {x.get('level') or 1}" + (f", fax line ending {x['number_tail']}" if x.get("number_tail") else "")
                        + f"): {x.get('status') or 'sent'}.", tags=["fax"]))
    if f.get("notes"):
        out.append(_row(f.get("status_changed_at"), "remitwatch", "note", f"Note on the item: {f['notes']}", tags=["note"]))
    if f.get("auto_note") and f.get("status") == "resolved":
        out.append(_row(f.get("status_changed_at"), "remitwatch", "auto_note", f"Closed by the analysis: {f['auto_note']}", tags=["auto_note"]))
    if f.get("hint"):
        out.append(_row(None, "remitwatch", "hint", f"RemitWatch's hint: {str(f['hint']).rstrip(' .')}.", tags=["hint"]))
    return out


# ------------------------------------------------------------------------------------------------- the balance line
CONTRACTUAL = frozenset({"45", "253", "144", "59", "131", "94", "237", "2", "23"})


def _balance(conn: sqlite3.Connection, fx: dict, itemized: dict, rows: list[dict], server: bool = False) -> dict:
    """charge = insurer paid + patient paid + contractual + written off + open (a credit is a negative open), from EMA's
    postings when EMA holds the line, else from the 835's standing answers of the line (every payer's money, reversals
    paired); then checked against what else states the line's money: the itemized rows, the A/R (every row of its newest
    pull, when no posting on the line came after it), the 835 check by check (EMA's money under each check against the
    835's net under it: a payment EMA never posted, a takeback EMA never posted, a payment posted short or long), patient
    money EMA cannot tie to one claim, and a code billed twice on the claim's date. Every difference is a gap with its
    amount and cause; where a figure is kept only on the server, the balance says it cannot be checked here (reconciles
    None), never that it reconciles."""
    f = fx["item"]
    # the whole claim of Find a claim (_claim_item's stand-in): every service line of the bill, added up line by line
    whole = f.get("signal") == "CLAIM"
    tot = S._ema_line_totals(fx)
    out: dict = {"basis": None, "as_of": None, "charge_cents": 0, "insurer_paid_cents": 0, "patient_paid_cents": 0,
                 "contractual_cents": 0, "written_off_cents": 0, "patient_adjusted_cents": 0, "open_cents": 0, "credit": False,
                 "checks": [], "reconciles": True, "gap_cents": 0, "gap_cause": None, "text": "", "unknown": None}
    gaps: list[tuple[int, str]] = []
    if tot["n"]:
        out.update(basis="production", as_of=max((ln.get("as_of") or "" for ln in fx["ema"]["lines"]), default=None),
                   charge_cents=tot["charges"], insurer_paid_cents=tot["ins_paid"], patient_paid_cents=tot["pat_paid"],
                   contractual_cents=tot["contractual"], written_off_cents=tot["noncontractual"], patient_adjusted_cents=tot["pat_adj"])
        computed = tot["charges"] - tot["ins_paid"] - tot["pat_paid"] - tot["contractual"] - tot["noncontractual"] - tot["pat_adj"]
        out["open_cents"] = computed
        if computed != tot["balance"]:
            # EMA's summary is defined as this sum: a difference means the summaries themselves are damaged
            gaps.append((tot["balance"] - computed, f"EMA's summary shows {usd(tot['balance'])} open; its parts add up to {usd(computed)}"))
        # the rows listed add up to the summary
        for k, label in (("charges", "charges"), ("ins_paid", "insurance payments"), ("contractual", "contractual adjustments"),
                         ("noncontractual", "non-contractual adjustments"), ("pat_paid", "patient payments")):
            want = {"charges": tot["charges"], "ins_paid": tot["ins_paid"], "contractual": tot["contractual"],
                    "noncontractual": tot["noncontractual"], "pat_paid": tot["pat_paid"]}[k]
            if itemized and itemized.get(k, 0) != want:
                gaps.append((want - itemized.get(k, 0), f"the {label} listed ({usd(itemized.get(k, 0))}) differ from EMA's summary ({usd(want)}): "
                                                         "the summary and the ledger were read at different times"))
        out["checks"].append({"source": "rows", "agrees": not any("listed" in g[1] for g in gaps)})
        # the A/R's balance: every row of the newest pull of each line (primary, secondary, patient), when no posting on the
        # line came after that pull
        last_post = max((ln.get("last_posted") or "" for ln in fx["ema"]["lines"]), default="")
        lines_keys = {(ln["svc"], ln["cpt"]) for ln in fx["ema"]["lines"]}
        newest: dict[tuple, str] = {}
        for a in fx["ar"]:
            k = (a.get("svc"), a.get("cpt"))
            if k in lines_keys and (a.get("as_of") or "") > newest.get(k, ""):
                newest[k] = a.get("as_of") or ""
        ar_rows = [a for a in fx["ar"] if newest.get((a.get("svc"), a.get("cpt"))) == (a.get("as_of") or "") and (a.get("svc"), a.get("cpt")) in newest]
        if ar_rows:
            as_of = max(a.get("as_of") or "" for a in ar_rows)
            ar_open = sum(a.get("exposure") or 0 for a in ar_rows)
            if last_post <= as_of:
                agrees = ar_open == computed
                out["checks"].append({"source": "ar", "as_of": as_of, "open_cents": ar_open, "agrees": agrees, "rows": len(ar_rows)})
                if not agrees:
                    gaps.append((computed - ar_open, f"EMA's A/R of {day(as_of)} shows {usd(ar_open)} open on these lines; the postings add up to "
                                                     f"{usd(computed)}"))
            else:
                out["checks"].append({"source": "ar", "as_of": as_of, "open_cents": ar_open, "agrees": None,
                                      "why": f"postings after the A/R of {day(as_of)}"})
        # the 835, check by check: EMA's money under each check against the 835's net under it (reversals included). A
        # payment EMA posted under a number no 835 carries counts where the checks table pairs the two (C1 'misnumbered'),
        # or, as the checks' "posted elsewhere" count takes it, as a payment of its amount (within $1) on the line under a
        # number no 835 carries, from 7 days before to 120 days after the 835's date
        pays = fx["ema"]["pays"]
        mis = _check_in_835(conn, [(p.get("check"), p.get("payer") or "") for p in pays if p.get("check")])
        paired = {v[1] for v in mis.values() if v[1]}
        spare = [p for p in pays if (p["cents"] or 0) > 0 and not p.get("in_835") and not (mis.get((p.get("check"), p.get("payer") or "")) or (False,))[0]]
        code = f.get("procedure_code") or "the line"
        checks = S.check_money(fx)
        elsewhere = S.ema_takebacks_elsewhere(fx, checks)

        def posted_elsewhere(group: Any, cents: int) -> tuple[int, str]:
            # #675: what EMA posted of a reversal's takeback under another check an 835 carries, a later recoupment's as a
            # rule (each dollar counted once), and where
            c = S._co_of(group, elsewhere)
            got = min(cents, c["cents"]) if c is not None else 0
            if got:
                c["cents"] -= got
            return got, ("under the check of a later recoupment" if c is not None and c["recoup"] else "under another of its checks")
        for d in checks:
            if d["net_835"] == d["ema"]:
                if d["ema_rows"] or d["net_835"]:
                    out["checks"].append({"source": "835", "agrees": True, "check_tail": d["trace_tail"], "date": d["date"]})
                continue
            tail_ = f"check ending {d['trace_tail']}" if d["trace_tail"] else "its check"
            if d["ema_rows"] == 0:
                if str(d.get("method") or "").upper() == "NON" or d["tk"] in paired:
                    continue        # an informational notice (the money comes on another remittance), or posted under another number
                if d["net_835"] > 0:
                    lo, hi = S._add(d["date"], -7) or "", S._add(d["date"], 120) or ""
                    hit = next((p for p in spare if abs((p["cents"] or 0) - d["net_835"]) <= 100 and lo <= (p["posted"] or "") <= hi), None)
                    if hit is not None:
                        spare.remove(hit)
                        out["checks"].append({"source": "835_elsewhere", "agrees": True,
                                              "why": f"the 835 of {day(d['date'])} paid {usd(d['net_835'])} on {code} ({tail_}); EMA posted "
                                                     f"{usd(hit['cents'])} on {day(hit['posted'])} under check ending {hit['check_tail'] or '?'}, "
                                                     "a number no 835 carries"})
                        continue
                    gaps.append((d["net_835"], f"the 835 of {day(d['date'])} paid {usd(d['net_835'])} on {code} ({tail_}), and EMA has not posted it"))
                else:
                    took = -d["net_835"]
                    there, where = posted_elsewhere(d["group"], took) if d["reversal"] else (0, "")
                    if there and took - there <= 0:
                        out["checks"].append({"source": "835", "agrees": True, "check_tail": d["trace_tail"], "date": d["date"],
                                              "why": f"the 835 of {day(d['date'])} took back {usd(took)} on {code} ({tail_}, a reversal); EMA "
                                                     f"posted it {where}"})
                    elif there:
                        gaps.append((took - there, f"the 835 of {day(d['date'])} took back {usd(took)} on {code} ({tail_}, a reversal); EMA "
                                                   f"posted {usd(there)} of it {where}, and not the other {usd(took - there)}"))
                    else:
                        gaps.append((took, f"the 835 of {day(d['date'])} took back {usd(took)} on {code} ({tail_}, a reversal), and "
                                           "EMA has not posted the takeback"))
                continue
            diff = d["ema"] - d["net_835"]
            if diff > 0 and d["reversal"]:
                there, where = posted_elsewhere(d["group"], diff)
                if there and diff - there <= 0:
                    out["checks"].append({"source": "835", "agrees": True, "check_tail": d["trace_tail"], "date": d["date"],
                                          "why": f"EMA posted {_poss(S.answer_words(d))} takeback of {usd(diff)} (the 835 of {day(d['date'])}, {tail_}) "
                                                 f"{where}"})
                elif there:
                    gaps.append((diff - there, f"EMA never posted {usd(diff - there)} of {_poss(S.answer_words(d))} takeback of {usd(diff)} (the 835 of "
                                               f"{day(d['date'])}, {tail_}, reverses an earlier answer of this line; EMA posted {usd(there)} of it "
                                               f"{where})"))
                else:
                    gaps.append((diff, f"EMA never posted {_poss(S.answer_words(d))} takeback of {usd(diff)} (the 835 of {day(d['date'])}, {tail_}, reverses "
                                       "an earlier answer of this line)"))
            elif diff > 0:
                gaps.append((diff, f"EMA posted {usd(d['ema'])} under {tail_}, {usd(diff)} more than the 835 of {day(d['date'])} paid "
                                   f"({usd(d['net_835'])})"))
            else:
                gaps.append((-diff, f"EMA posted {usd(d['ema'])} under {tail_}, {usd(-diff)} less than the 835 of {day(d['date'])} paid "
                                    f"({usd(d['net_835'])})"))
        # a PLB is one takeback with a reversal only when the same payer company made both (states.plb_unposted, sweep fix 3)
        for p in S.plb_unposted(fx):
            gaps.append((abs(p["cents"] or 0), f"{p['payer']} took back {usd(abs(p['cents']))} on {day(p['date'])} (a provider-level "
                                               f"adjustment {p['reason']} naming this claim), and "
                                               + ("EMA's posting of it was taken off again" if p.get("off") else "EMA shows no takeback on this line")))
        if tot["several"]:
            unj = sum(r["amount_cents"] or 0 for r in rows if "patient_unjoined" in r["tags"])
            why = ("patient money for this patient, date and code cannot be tied to one claim (the surgery center's facility claim, or "
                   "the same code billed twice, shares the key)")
            if unj:
                gaps.append((unj, f"{why}: {usd(unj)} of it is on file and not counted on this line"))
            elif server:
                out["checks"].append({"source": "patient", "agrees": None, "why": why + "; none is on file"})
            else:
                out["unknown"] = ("patient money for this date and code is listed on the server and may belong to another claim (the "
                                  "surgery center's facility claim, or the same code billed twice)")
                out["checks"].append({"source": "patient", "agrees": None, "why": out["unknown"]})
        # (one line's check: a whole claim's EMA figures are all of its lines, whatever codes repeat on it)
        if not whole and not S.code_once(fx):
            own = S.own_rows(fx)
            own_charge = sum(x["charge"] or 0 for x in own if x.get("line_key"))
            # the claim's lines of the code on the date: separate services, or one service a payer split into pieces (a
            # duplicate denial restating the payment, the reductions and the patient's share as lines of their own)
            ck = own[0]["claim_key"] if own else None
            pieces = sum(abs(x["charge"] or 0) for x in fx["r835"]["rows"] if x["claim_key"] == ck and x.get("line_key") and x["status"] != "22")
            if own_charge and own_charge != tot["charges"] and pieces != tot["charges"]:
                gaps.append((tot["charges"] - own_charge, f"the claim carries {f.get('procedure_code')} more than once on {day(f.get('service_date'))}: "
                                                          f"EMA's figures ({usd(tot['charges'])} charged) cover all of them"))
            elif own_charge and own_charge != tot["charges"]:
                out["checks"].append({"source": "835_pieces", "agrees": True,
                                      "why": f"the payer split {f.get('procedure_code')} into lines that add up to EMA's charge of {usd(tot['charges'])}"})
    else:
        own = S.own_rows(fx)
        stand = [x for x in S.standing_rows(fx["r835"]["rows"]) if x.get("line_key")]
        own_lines = [x for x in own if x.get("line_key")]
        if whole:
            # every service line of the bill, each with its own answers (a payer that answered the lines on two remittances
            # pays each line once; one line's charge never stands for the claim's)
            # (an id outside EMA's pattern may be on other patients' claims too: its own claim only, _one_visit)
            parts = _service_lines(stand if _one_visit(f.get("patient_control_number"))
                                   else [x for x in stand if x["claim_key"] == f.get("claim_key")])
            if not parts and own_lines:
                parts = _service_lines(own_lines)
                out["reversed_only"] = True
        else:
            lcns = {x.get("lcn") for x in own_lines if x.get("lcn")}
            once = S.code_once(fx)
            own_keys = {x["line_key"] for x in own_lines}
            # the line's standing answers: its own, the same line on another submission (its line control number, or the
            # code billed once on the claim's date), every payer's
            line = [x for x in stand if x["line_key"] in own_keys or (lcns and x.get("lcn") in lcns) or (once and not lcns)]
            if not line and own_lines:
                line = list(own_lines)
                out["reversed_only"] = True
            parts = [line] if line else []
        if parts:
            every = [x for p in parts for x in p]
            charge = paid_total = co = pr_left = open_ = 0
            for p in parts:
                m = _line_money(p, f.get("payer_group"))
                charge, paid_total, co = charge + m[0], paid_total + m[1], co + m[2]
                pr_left, open_ = pr_left + m[3], open_ + m[4]
            payers = {}
            for x in every:
                if (x["paid"] or 0):
                    g = S.row_group(x)[0]
                    payers[g] = payers.get(g, 0) + (x["paid"] or 0)
            out.update(basis="835", as_of=max(x["date"] or "" for x in every), charge_cents=charge, insurer_paid_cents=paid_total,
                       contractual_cents=co, written_off_cents=0, patient_paid_cents=0, payers=payers)
            out["patient_owes_cents"] = pr_left
            out["denied_cents"] = open_
            out["open_cents"] = open_
            for x in every:
                gap = (x["charge"] or 0) - (x["paid"] or 0) - sum(a for g, c, a in x["adj"])
                out["checks"].append({"source": "835", "agrees": gap == 0, "date": x["date"], "check_tail": x.get("check_tail")})
                if gap:
                    gaps.append((gap, f"the 835 line of {day(x['date'])} does not balance: billed {usd(x['charge'])}, paid {usd(x['paid'])}, "
                                      f"adjusted {usd(sum(a for g, c, a in x['adj']))}"))
            if not fx["ema"]["lines"]:
                o = fx.get("outcome") or {}
                why = {"not_covered": "EMA's Production reports do not cover this date of service",
                       "not_found": "this line is not tied to its EMA claim", "shared_line": "the claim carries this code more than once"}.get(
                    o.get("outcome") or "", "EMA's postings for this line are not on file here")
                out["checks"].append({"source": "production", "agrees": None, "why": why})
        elif any(not x.get("line_key") for x in own):
            # a whole-claim answer with no service lines: the claim's own money balances instead
            x = max((r for r in own if not r.get("line_key") and r["status"] != "22"), default=None,
                    key=lambda r: (r["date"] or "", r.get("claim_key") or "")) or max(
                (r for r in own if not r.get("line_key")), key=lambda r: (r["date"] or "", r.get("claim_key") or ""))
            co = sum(a for g, c, a in x["cadj"] if g == "CO" and c in CONTRACTUAL)
            pr = sum(a for _c, a in S.put_on_patient(x, "cadj"))
            other = sum(a for g, c, a in x["cadj"]) - co - pr
            charge, paid = x.get("claim_charge") or 0, x.get("claim_paid") or 0
            out.update(basis="835_claim", as_of=x["date"], charge_cents=charge, insurer_paid_cents=paid, contractual_cents=co,
                       written_off_cents=0, patient_paid_cents=0)
            out["patient_owes_cents"], out["denied_cents"] = pr, other
            out["open_cents"] = charge - paid - co - pr
            gap = charge - paid - sum(a for _g, _c, a in x["cadj"])
            out["checks"].append({"source": "835", "agrees": gap == 0})
            if gap:
                gaps.append((gap, f"the 835's answer of {day(x['date'])} to the whole claim does not balance: billed {usd(charge)}, paid "
                                  f"{usd(paid)}, adjusted {usd(sum(a for _g, _c, a in x['cadj']))}"))
        elif (f.get("signal") or "") in S.CLAIM_SIGNALS and fx.get("patient_side") and {
                (str(s_)[:10], str(c_)) for s_, c_ in S._service_keys(f)} <= {(str(r.get("svc") or "")[:10], str(r.get("cpt") or ""))
                                                                           for r in fx["patient_side"]}:
            # no payer answered the claim and EMA holds every service of it on the patient's side alone, with no claim
            # (states._patient_side, the list fix of 11 Dec 2026): that money balances, beside what the claim billed
            side = fx["patient_side"]
            ch, pp, pa = (sum(int(r.get(k) or 0) for r in side) for k in ("charges", "pat_paid", "pat_adj"))
            out.update(basis="patient_side", as_of=max((r.get("as_of") or "" for r in side), default="") or None, charge_cents=ch,
                       patient_paid_cents=pp, patient_adjusted_cents=pa, open_cents=ch - pp - pa)
            billed = int(f.get("charge_cents") or 0)
            out["checks"].append({"source": "837", "agrees": not billed or billed == ch, "billed_cents": billed or None})
            if billed and billed != ch:
                gaps.append((billed - ch, f"the claim billed {usd(billed)}; EMA's patient side holds a charge of {usd(ch)}"))
        elif (f.get("signal") or "") in S.CLAIM_SIGNALS and (f.get("charge_cents") or 0) > 0:
            # no payer answered the claim and no EMA posting is tied to it: all of its charge is open
            out.update(basis="unanswered", as_of=None, charge_cents=f["charge_cents"], open_cents=f["charge_cents"])
            ev = S._ev(f)
            if ev.get("answered_in_part") and ev.get("codes"):
                out["of"] = ", ".join(ev["codes"])      # (NA1: a payer answered the claim, on its other lines)
            out["checks"].append({"source": "production", "agrees": None, "why": "no EMA posting is tied to this claim"})
        else:
            out["basis"] = "none"
    out["gap_cents"] = sum(abs(g) for g, _w in gaps)
    out["gap_items"] = [{"cents": abs(g), "cause": w} for g, w in gaps]
    out["reconciles"] = (None if out["unknown"] else True) if not gaps else False
    out["gap_cause"] = "; ".join(w for _g, w in gaps) or None
    out["credit"] = out["open_cents"] < 0
    out["text"] = _balance_text(out)
    return out


def _line_money(line: list[dict], payer_group: Any) -> tuple[int, int, int, int, int]:
    """One service line's money from its standing 835 answers: (charge, insurer paid, contractual, patient's share left,
    open)."""
    prim = [x for x in line if x["status"] not in S.SECOND_STATUS] or line
    paying = [x for x in prim if (x["paid"] or 0) > 0]
    mine = [x for x in prim if S._same_payer(S.row_group(x)[0], payer_group)]
    # the answer whose reductions stand: the newest that paid (a later denial of a copy does not undo a payment), else the
    # item's payer's newest
    ref = max(paying or mine or prim, key=lambda r: (r["date"] or "", r["line_key"] or ""))
    co = sum(a for g, c, a in ref["adj"] if g == "CO" and c in CONTRACTUAL)
    pr = sum(a for _c, a in S.put_on_patient(ref))
    charge = ref["charge"] or 0
    paid_total = sum(x["paid"] or 0 for x in line)
    same_grp = [x for x in line if S._same_payer(S.row_group(x)[0], S.row_group(ref)[0])]
    others_paid = paid_total - sum(x["paid"] or 0 for x in same_grp)
    # another payer's payment pays the patient's share first (a second payer's coinsurance)
    pr_left = max(0, pr - max(0, others_paid))
    return charge, paid_total, co, pr_left, charge - paid_total - co - pr_left


def _service_lines(rows: list[dict]) -> list[list[dict]]:
    """The bill's 835 lines as its service lines, each with every answer of it, oldest first. A line of another answer
    (a submission again, another payer) is the same service by its line control number, else by its code and date: the
    first of that code its own answer has not taken yet, the same charge first. A line control number only ever joins:
    practices and payers renumber lines between submissions and payers, so a different number is no proof of another
    service. One answer's lines of a code are each a service of their own, and a second payer that lists one service on
    several lines does not make it several (as the provider tables fold them, activity._fold)."""
    parts: list[list[dict]] = []
    used: dict[Any, set] = {}
    for r in sorted(rows, key=lambda x: (x["date"] or "", x["claim_key"] or "", x["line_key"] or "")):
        code = r.get("ocode") or r.get("code")
        mine = used.setdefault(r["claim_key"], set())
        fits = [i for i, p in enumerate(parts) if (p[0].get("ocode") or p[0].get("code")) == code and p[0]["svc"] == r["svc"]]
        free = [i for i in fits if i not in mine]
        lcn = r.get("lcn")
        by_lcn = [i for i in free if lcn and any(x.get("lcn") == lcn for x in parts[i])]
        same = [i for i in free if any(abs(x["charge"] or 0) == abs(r["charge"] or 0) for x in parts[i])]
        key = (by_lcn or same or free or [None])[0]
        if key is None and fits and r["status"] in S.SECOND_STATUS:
            key = fits[0]
        if key is None:
            parts.append([])
            key = len(parts) - 1
        parts[key].append(r)
        mine.add(key)
    return parts


def _balance_text(b: dict) -> str:
    return _words(_balance_words(b))


def _balance_words(b: dict) -> str:
    if b["basis"] == "production":
        parts = [f"insurer paid {usd(b['insurer_paid_cents'])}", f"patient paid {usd(b['patient_paid_cents'])}",
                 f"contractual {usd(b['contractual_cents'])}", f"written off {usd(b['written_off_cents'])}"]
        if b.get("patient_adjusted_cents"):
            parts.append(f"patient adjustments {usd(b['patient_adjusted_cents'])}")
        open_ = (f"a credit of {usd(-b['open_cents'])}" if b["open_cents"] < 0 else f"open {usd(b['open_cents'])}")
        head = f"Charge {usd(b['charge_cents'])} = " + " + ".join(parts) + f" + {open_} (EMA's postings through {day(b['as_of'])})."
    elif b["basis"] == "835":
        payers = b.get("payers") or {}
        by = (" (" + ", ".join(f"{g} {usd(c)}" for g, c in sorted(payers.items(), key=lambda kv: -kv[1])) + ")") if len(payers) > 1 else ""
        head = (f"Charge {usd(b['charge_cents'])} = paid {usd(b['insurer_paid_cents'])}{by} + contractual {usd(b['contractual_cents'])} + "
                f"patient's share {usd(b.get('patient_owes_cents'))} + denied or open {usd(b.get('denied_cents'))} (the 835 answers through "
                f"{day(b['as_of'])}; EMA's postings for it are not on file).")
    elif b["basis"] == "835_claim":
        head = (f"Claim charge {usd(b['charge_cents'])} = paid {usd(b['insurer_paid_cents'])} + contractual {usd(b['contractual_cents'])} + "
                f"patient's share {usd(b.get('patient_owes_cents'))} + denied {usd(b.get('denied_cents'))} (the 835 of {day(b['as_of'])} "
                "answered the whole claim; EMA's postings for it are not on file).")
    elif b["basis"] == "patient_side":
        open_ = (f"a credit of {usd(-b['open_cents'])}" if b["open_cents"] < 0 else f"open {usd(b['open_cents'])}")
        head = (f"Charge {usd(b['charge_cents'])} = patient paid {usd(b['patient_paid_cents'])} + patient adjustments "
                f"{usd(b['patient_adjusted_cents'])} + {open_} (EMA's postings on the patient's side, with no claim, through "
                f"{day(b['as_of'])}; no payer's answer to this claim is on file).")
    elif b["basis"] == "unanswered":
        return (f"Charge {usd(b['charge_cents'])}, all of it open: no payer's answer to {b.get('of') or 'this claim'} is on file, and no "
                "EMA posting is tied to it.")
    else:
        return "No line of money to balance: this item is about a payer, a rate or a fee, not one service."
    if b["reconciles"] is None:
        return head + f" It cannot be checked to the cent on this site: {b['unknown']}."
    if b["reconciles"]:
        return head + " It reconciles to the cent."
    return head + f" It does not reconcile: {usd(b['gap_cents'])} apart, because " + (b["gap_cause"] or "of a difference no source explains") + "."


# ---------------------------------------------------------------------------------------------- gathering one item
def _gather(conn: sqlite3.Connection, f: dict, today: str | None) -> dict:
    t = S._today(today)
    fx = S.facts_of(conn, [f], today=t)[f["finding_id"]]
    fx["ctx"]["response"] = S.response_table(conn)
    return _more(conn, f, fx)


def _more(conn: sqlite3.Connection, f: dict, fx: dict) -> dict:
    """The facts an item's page needs beyond the ones its state rests on."""
    fx["ema_codes"] = ema_only.codes(conn, [f]).get(f["finding_id"])        # the codes the weekly exports hold for a refusal only EMA has
    fx["days"] = surgery_days.days(conn, f, fx)          # ... and the same treatment on the patient's other days
    fx["sisters"] = answer_steps.sister_days(conn, [surgery_days.as_line(f, fx)]).get(f["finding_id"])     # ... by EMA's person, where the payer names no member number
    fx["whole"] = answer_steps.whole_taken_back(conn, [surgery_days.as_line(f, fx)]).get(f["finding_id"])      # the full code it was counted in, taken back
    fx["dx"] = answer_steps.billed_diagnoses(conn, f)     # the diagnoses the claim sent for this line
    if answer_steps.taken_as_routine(f):
        fx["dx_beside"] = answer_steps.diagnoses_beside(conn, f)        # ... and for its other lines: what a visit taken for a routine exam may have been for
    if str(f.get("carc") or "") == "186":
        fx["place"] = ema_only.place_of(conn, f.get("claim_key"))       # where the service was done: what this answer is about
    if f.get("signal") in ("DENIED_PROVIDER", "DENIED_ENROLLMENT") or answer_steps.remarks(f) & answer_steps.NOT_LINKED_REMARKS:
        fx["clinician"] = activity.clinician_sent(conn, f, fx.get("ctx"))       # whose enrollment it is, where the payer names nobody or the practice
    fx["around"] = surgery_days.facts(conn, f, fx)      # the surgeries of the day and of an earlier follow-up period, where the refusal is about them
    return fx


def _story(conn: sqlite3.Connection, fx: dict, ledger: Any) -> dict:
    rows: list[dict] = []
    sends, notes837 = _rows_837(conn, fx)
    rows += sends
    rows += _rows_835(fx)
    rows += _rows_paid_elsewhere(conn, fx)
    prod, itemized, notes = _rows_production(conn, fx, ledger)
    notes += notes837
    rows += prod
    rows += _rows_ar(fx)
    rows += _rows_weekly(conn, fx)
    rows += _rows_remitwatch(fx)
    rows.sort(key=lambda r: (r["date"] is None, r["date"] or "", _SRC_ORDER.get(r["source"], 9), r["kind"]))
    for i, r in enumerate(rows, 1):
        r["n"] = i
    if fx["ar"]:
        notes.append(AR_WINDOW)
    o = fx.get("outcome") or {}
    if o.get("outcome") == "not_covered":
        notes.append("EMA's Production reports do not cover this date of service (they hold 2025 services on), so EMA must be "
                     "checked by hand for this line.")
    bal = _balance(conn, fx, itemized, rows, server=ledger is not None)
    twin = _twin(fx)
    if twin:
        notes.append(twin["note"])
        start = len(rows)
        for tw in fx["ema"]["twins"]:
            label = _line_label(tw["cpt"], tw["svc"])
            name, why, _note = TWIN_WORDS[_twin_kind(fx, tw)]
            rows.append(_row(tw.get("last_posted") or tw.get("first_posted"), "production", "twin",
                             f"{name[0].upper()}{name[1:]} for the same patient, date and code ({label}): charged {usd(tw.get('charges'))}, "
                             f"insurance paid {usd(tw.get('ins_paid'))}, open {usd(tw.get('balance'))}. {why}, and it is not counted here.",
                             amount=tw.get("ins_paid"), tags=["twin"], line=label, counted=False))
        for i, r in enumerate(rows[start:], start + 1):
            r["n"] = i
    notes += _feed_notes(fx)
    left = _not_pursued(fx["item"])
    if left:
        notes.append(left)
    if _is_copy(conn):
        notes.append(COPY_NOTE)
    return {"rows": rows, "balance": bal, "reconciles": bal["reconciles"], "gap_cents": bal["gap_cents"], "twin": twin, "notes": notes,
            "mode": "server" if ledger is not None else "summary", "finding_id": fx["item"]["finding_id"]}


def _feed_notes(fx: dict) -> list[str]:
    """What the sources cannot show for this item, said plainly: the 835s stopped before the item's later answers could
    arrive, EMA's Production report is old, or it does not cover the date of service."""
    f = fx["item"]
    ctx = fx["ctx"]
    out = []
    grp = f.get("payer_group") or ""
    lasts = ctx.get("group_last_835") or {}
    last = lasts.get(grp) or max((d for g, d in lasts.items() if grp and S._family(g) == S._family(grp)), default=None)
    newest = ctx.get("newest_835")
    t = ctx.get("today") or ""
    if newest and S._days(newest, t) and S._days(newest, t) > 21:
        out.append(f"The newest 835 on file is from {day(newest)}" + (f" ({grp}'s newest: {day(last)})" if last and last != newest else "")
                   + ": any answer after that reaches RemitWatch only through EMA's Production report"
                   + (f" (through {day(ctx.get('prod_as_of'))})" if ctx.get("prod_as_of") else ", and none is on file") + ".")
    if ctx.get("prod_as_of") and not ctx.get("prod_fresh"):
        out.append(f"EMA's Production report is from {day(ctx.get('prod_as_of'))}: postings after that day are not shown.")
    return out


# what EMA's other claim for the item's patient, date and code is: its name in the drawer, why it is not this line, and the
# note's words (before what insurance paid it, and after)
TWIN_WORDS = {
    "facility": ("the surgery center's facility claim", "It is the facility's claim, not this line",
                 ("The surgery center billed its own facility claim for the same patient, date and code",
                  "That claim is the facility's, shown apart, and never counted on this line.")),
    "clinician": ("the clinician's own claim", "It is the clinician's claim, not this line",
                  ("The clinician billed a claim of their own for the same patient, date and code",
                   "That claim is the clinician's, shown apart, and never counted on this line.")),
    "voided": ("the claim EMA voided", "EMA took its charge back, so nothing is billed on it any more",
               ("EMA voided another claim for the same patient, date and code",
                "That claim is shown apart and never counted on this line.")),
    "again": ("another claim of the practice's own", "It was billed on a claim of its own, not on this line",
              ("The practice billed the same patient, date and code on another claim of its own too",
               "That claim is shown apart and never counted on this line.")),
    "other": ("EMA's other claim", "EMA took the charge off this line's own claim and shows the service there",
              ("EMA took this line's charge off its claim and shows the service on another claim",
               "That claim is shown apart and never counted on this line."))}


def _twin_kind(fx: dict, tw: dict) -> str:
    """Which TWIN_WORDS name EMA's other claim for the item's patient, date and code. The claim EMA voided when it entered
    the service again, or (this line's own charge taken back) the claim that shows the service now unless its own checks
    mark it the surgery center's (ema_ledger._facility), is no facility claim; beside the surgery center's own claim, the
    other one is the clinician's (29 Dec 2026); one the practice's own remittances or A/R hold is the practice's (states.own_twin,
    1 Jan 2027: the page of a pathology reading called the lab's part, paid to the practice, the surgery center's); any other is
    read as the surgery center's."""
    from .ema_reports import is_facility_claim
    if S.charge_voided(tw):
        return "voided"
    mine = [ln for ln in fx["ema"]["lines"] if (ln["svc"], ln["cpt"]) == (tw["svc"], tw["cpt"])]
    if mine and all(map(S.charge_voided, mine)) and not tw.get("facility"):
        return "other"
    if is_facility_claim(fx["item"].get("patient_control_number")):
        return "facility" if is_facility_claim(tw.get("claim_id")) else "clinician"
    return "again" if S.own_twin(tw) else "facility"


def _twin(fx: dict) -> dict | None:
    tw = fx["ema"]["twins"]
    if not tw:
        return None
    rows = [{"line": _line_label(t["cpt"], t["svc"]), "charges_cents": t.get("charges"), "insurer_paid_cents": t.get("ins_paid"),
             "contractual_cents": t.get("contractual"), "written_off_cents": t.get("noncontractual"), "patient_paid_cents": t.get("pat_paid_joined"),
             "open_cents": t.get("balance"), "status": t.get("status"), "link": t["link"], "kind": _twin_kind(fx, t)} for t in tw]
    note = []
    for kind, (_name, _why, (what, apart)) in TWIN_WORDS.items():
        of = [r for r in rows if r["kind"] == kind]
        paid = sum(r["insurer_paid_cents"] or 0 for r in of)
        if of:
            note.append(what + (f"; insurance paid it {usd(paid)}" if paid else "") + ". " + apart)
    return {"rows": rows, "insurer_paid_cents": sum(r["insurer_paid_cents"] or 0 for r in rows), "note": " ".join(note)}


def item_story(conn: sqlite3.Connection, finding_id: str | None = None, *, claim_key: str | None = None, links: Sequence[int] = (),
               ledger: Any = None, today: str | None = None) -> dict:
    """The story of one item (finding_id) or of a whole claim (claim_key: an 835 claim key, a claim id, or 'link:<n>' for
    an EMA claim number; links: EMA's claim numbers the claim file ties to it, remitwatch.claim_numbers): rows, the balance
    line, whether it reconciles and the gap. See the module docstring."""
    if finding_id:
        f = _load(conn, finding_id)
        if f is None:
            return {"rows": [], "balance": {}, "reconciles": False, "gap_cents": 0, "twin": None, "notes": ["No such item."]}
        return _story(conn, _gather(conn, f, today), ledger)
    if not claim_key:
        return {"rows": [], "balance": {}, "reconciles": False, "gap_cents": 0, "twin": None, "notes": ["Nothing named."]}
    f = _claim_item(conn, claim_key, links)
    out = _story(conn, _gather(conn, f, today), ledger)
    out["finding_id"] = None
    out["rows"] = [r for r in out["rows"] if r["source"] != "remitwatch" or r["kind"] != "raised"]
    return out


def _claim_item(conn: sqlite3.Connection, claim_key: str, links: Sequence[int] = ()) -> dict:
    """A stand-in item for a whole claim: every code and date the claim's lines carry."""
    f: dict = {"finding_id": f"claim:{claim_key}", "signal": "CLAIM", "category": "claim", "status": "open"}
    lines: list = []
    if str(claim_key).startswith("link:"):
        lk = int(str(claim_key)[5:])
        f["ema_link"] = lk
        if S._table(conn, "ema_lines"):
            for svc, cpt, cid in conn.execute("SELECT svc, cpt, claim_id FROM ema_lines WHERE link=?", (lk,)):
                lines.append([cpt, svc])
                f.setdefault("patient_control_number", cid)
    else:
        r = conn.execute("SELECT claim_key, patient_control_number, payer_name, statement_from FROM claims WHERE claim_key=? OR patient_control_number=? "
                         "ORDER BY payment_date DESC LIMIT 1", (claim_key, claim_key)).fetchone() if S._table(conn, "claims") else None
        if r:
            f.update(claim_key=r[0], patient_control_number=r[1], payer_name=r[2], service_date=r[3])
        else:
            f["patient_control_number"] = claim_key
        if links and not f.get("claim_key"):
            f["ema_link"] = links[0]        # a claim no payer answered: EMA's rows may name the visit and not the claim
    if _one_visit(f.get("patient_control_number")):
        # every service of the bill: each line any 835 answered (every submission and payer: a payer that answered the
        # bill's lines on two remittances), and each line EMA holds for it, so the whole claim's balance counts every one
        # of them, not only the lines of the newest answer
        lines += [s for s in _bill_services(conn, f.get("patient_control_number")) if s not in lines]
    elif f.get("claim_key"):
        # an id that may name other patients' claims as well: the claim's own lines only
        for svc, cpt in conn.execute("SELECT service_date, procedure_code FROM lines WHERE claim_key=?", (f["claim_key"],)):
            if [cpt, svc] not in lines:
                lines.append([cpt, svc])
    f["evidence"] = json.dumps({"lines": lines})
    f["payer_group"] = S._grp_kind(f.get("payer_name"))[0] if f.get("payer_name") else None
    return f


def _one_visit(pcn: Any) -> bool:
    """An EMA claim id names one visit: its bill (the id without the submission suffix) is that visit's on every submission
    and payer. Any other id may be one a payer echoes on many patients' claims (a placeholder such as '1', a date and a
    sequence number), so it stands for its own claim only."""
    return bool(pcn) and S.bill_of(pcn) != str(pcn)


def _bill_services(conn: sqlite3.Connection, pcn: Any) -> list[list]:
    """[code, date] of every line the bill of `pcn` carries: on any 835 (every submission and payer) and in EMA's lines."""
    b = S.bill_of(pcn)
    out: list[list] = []
    if not b:
        return out
    if S._table(conn, "claims") and S._table(conn, "lines"):
        for svc, claim_id, code, ocode in conn.execute(
                """SELECT COALESCE(l.service_date, c.statement_from), c.patient_control_number, l.procedure_code,
                          l.original_procedure_code
                   FROM claims c JOIN lines l ON l.claim_key = c.claim_key
                   WHERE c.patient_control_number >= ? AND c.patient_control_number < ?""", (b, b + "~")):
            # (the bill's own ids only: B1 is not B17's bill)
            if S.bill_of(claim_id) == b:
                for x in (code, ocode):
                    if x and [x, svc] not in out:
                        out.append([x, svc])
    if S._table(conn, "ema_lines") and "bill" in S._cols(conn, "ema_lines"):
        for svc, cpt in conn.execute("SELECT svc, cpt FROM ema_lines WHERE bill = ?", (b,)):
            if cpt and [cpt, svc] not in out:
                out.append([cpt, svc])
    return out


# ------------------------------------------------------------------------------------------------------- the verdict
DONE_835_PAY = ("paid_later_835", "paid_in_full_split", "paid_in_full_835s", "paid_as_secondary")
DONE_PAID_BEFORE = ("paid_before_other_payer", "paid_before_duplicate", "replacement_denied_paid", "paid_before_same_payer",
                    "paid_first_other_payer")
DONE_EMA_PAY = ("claim_paid_in_ema", "paid_in_full_ema", "forwarded_paid")
WRITE_OFFS = ("auto_written_off", "written_off_while_pending", "written_off_at_posting", "contractual_at_posting",
              "written_off_later", "contractual_later")
COB_CARCS = frozenset({"22"})
AUTH_CARCS = frozenset({"197", "198", "243", "288", "15", "62", "39"})
BENIGN_CODES = re.compile(r"^(113\d\d|114[0-4]\d|1711[01]|1700[034])$")


def _mark(rows: list[dict], *tags: str, kinds: Sequence[str] = (), limit: int | None = None) -> list[int]:
    hit = [r for r in rows if any(t in r["tags"] for t in tags) or (kinds and r["kind"] in kinds)]
    if limit:
        hit = hit[-limit:]
    for r in hit:
        r["decisive"] = True
    return [r["n"] for r in hit]


def _decide_rows(rows: list[dict], ns: Sequence[int]) -> list[int]:
    for r in rows:
        if r["n"] in ns:
            r["decisive"] = True
    return list(ns)


def _refs(ns: Sequence[int]) -> str:
    ns = sorted(set(ns))
    if not ns:
        return ""
    if len(ns) == 1:
        return f"(row {ns[0]})"
    if ns == list(range(ns[0], ns[-1] + 1)):
        return f"(rows {ns[0]}-{ns[-1]})"
    return "(rows " + ", ".join(str(n) for n in ns) + ")"


def _is_copy(conn: sqlite3.Connection) -> bool:
    """The serverless dashboard's copy of the store (cloud.build_serving marks it): it keeps every remittance of an item's
    bill, but EMA's summaries of its postings rather than each posting."""
    try:
        return conn.execute("SELECT 1 FROM meta WHERE key = 'cache:built'").fetchone() is not None
    except sqlite3.Error:
        return False


def _state_of(conn: sqlite3.Connection, fx: dict, today: str | None) -> dict:
    """The state the detection run stored on the item, with state_of's reasons; state_of's own answer when none is stored.
    When the newest data no longer gives the stored state, the stored one is explained and the live one kept beside it; on
    the dashboard's copy, which keeps EMA's summaries rather than each posting, the stored state stands alone. The route then follows
    the stored rule (state_rule, when detection keeps it); with none, an item a person sent or started is followed up,
    never appealed afresh (M22)."""
    t = S._today(today)
    fx["_conn"] = conn
    try:
        live = S._public(S.decide(fx, t, conn))
    finally:
        fx.pop("_conn", None)
    f = fx["item"]
    stored = S.stored_state(f)
    if not stored:
        return live
    if (live.get("rule") in S.PATIENT_PERSON_RULES and f.get("status") in ("appealed", "resolved")
            and str(f.get("status_changed_at") or "") >= str(f.get("last_seen") or "~")):
        # a person's Billed the patient (Sent) or Done (Paid with $0) since the run that stored the state (review r2-2):
        # the payer answered already and the item waits on the patient (or is done), as the state of that action says.
        # The stored state (Work now: bill the patient) is older than the person's decision, which an automatic state never
        # overrides. A status of the run's own second counts as newer: the run read the statuses after it started, so the
        # state of the person's action is the newest either way. Any other status (a reopen) keeps the stored state
        return dict(live, by_person=True)
    if stored["work_state"] == "expired" and (live.get("longer_window") or {}).get("taken"):
        # a person Started or Sent it since the analysis filed it as expired, under the payer's longer window (states.
        # took_longer): the item is that window's work at once, and its step says which one and by when
        return dict(live, by_person=True)
    if (stored["work_state"] == "done" and f.get("state_rule") == surgery_package.RULE and f.get("status") == "in_progress"
            and live.get("work_state") == "work_now" and str(f.get("status_changed_at") or "") >= str(f.get("last_seen") or "~")):
        # a person's Started since the analysis closed it as a surgery's own visit: its words say "press Started: it goes back
        # on the list", so the drawer has the work at once, and the next analysis stores it
        return dict(live, by_person=True)
    # a rule the dashboard's copy cannot work out again (it keeps no keyed name to tie another claim's answer to the patient:
    # states.COPY_BLIND_RULES): the copy shows the state the run stored, in its words, as it does when the states differ
    blind = _is_copy(conn) and f.get("state_rule") in S.COPY_BLIND_RULES and f.get("state_rule") != live.get("rule")
    if stored["work_state"] == live["work_state"] and not blind:
        if (not f.get("state_rule") or f.get("state_rule") == live.get("rule")) and live.get("rule") not in DATED_WORDS:
            return dict(live, stored=True, follow_up_on=stored.get("follow_up_on") or live.get("follow_up_on"),
                        state_basis=stored.get("state_basis") or live.get("state_basis"))
        # the same state under a rule that moved since the analysis stored it (a date passed: the item's own deadline, a
        # Medicare window), or under a rule whose words name windows that close with the date (medicare_open): the newest
        # data's rule, block, follow-up and words together, so the words never contradict the step and a block the newest
        # data shows is never lost before the next analysis (review 2: beyond-1, saved-2, mw2-3)
        return dict(live, stored=True)
    srule = f.get("state_rule")
    person = f.get("status") in ("appealed", "in_progress") and stored["work_state"] == "work_now"
    rule = srule or ("stored_person" if person else "stored")
    # the stored block, else the newest data's: a block the newest data shows is never lost before the next analysis stores
    # it, whichever state it gives (a decision not to appeal recorded in EMA since is accepted, off Work now: the stored
    # Work now must not offer its appeal to a bulk send meanwhile, P2 of the sweep)
    block = (f.get("appeal_block") if "appeal_block" in f else None) or live.get("appeal_block")
    out = dict(live, stored=True, stored_differs=True, work_state=stored["work_state"], label=stored["label"], rule=rule,
               state_basis=stored.get("state_basis") or "", follow_up_on=stored.get("follow_up_on"), proof=None, answered=None,
               person=live.get("person") or person, appeal_block=block)
    out["route"] = S.route_of(fx, out, conn)
    if not _is_copy(conn) and srule != "listed_under":
        # (an item waiting under the item that carries its money is decided beside that item, never alone: no "the
        # newest data would say" for it)
        out["live"] = {"work_state": live["work_state"], "rule": live.get("rule"), "state_basis": live.get("state_basis"),
                       "label": live.get("label")}
    return out


def _verdict(conn: sqlite3.Connection, fx: dict, story: dict, st: dict, today: str | None) -> dict:
    f = fx["item"]
    rows = story["rows"]
    state, rule = st["work_state"], st.get("rule") or ""
    proof = st.get("proof") or {}
    t = S._today(today)
    deadline = st.get("deadline")
    strength, why = "one_source", None
    sent = ""
    ns: list[int] = []
    ema_pay = any(r["source"] == "production" and r["kind"] == "payment" for r in rows)
    if st.get("stored_differs"):
        live = st.get("live")
        sent = f"{S.LABELS.get(state, state)}: {st.get('state_basis') or 'as the last detection run stored it'}."
        if live:
            sent += (f" On the newest data RemitWatch would say {live.get('label') or live.get('work_state')}: "
                     f"{live.get('state_basis') or ''}; the next run updates it.")
        strength, why = ("inferred", "the state the last detection run stored") if live else ("one_source", "the daily run's state")
    elif state == "done":
        if rule == "paid_later_ema":
            ns = _mark(rows, f"pay:{proof.get('date')}:{proof.get('check_tail')}")
            sent = f"Paid later: {usd(proof.get('cents'))} by {proof.get('payer') or 'the payer'} on a check with no 835 {_refs(ns)}."
        elif rule == "rebilled_paid":
            ns = _mark(rows, f"pay:{proof.get('date')}:{proof.get('check_tail')}")
            sent = (f"Rebilled to {proof.get('payer') or 'another payer'}, paid: {usd(proof.get('cents'))} on {day(proof.get('date'))} on a check "
                    f"with no 835 {_refs(ns)}; EMA shows the line settled.")
        elif rule in DONE_835_PAY:
            ns = _decide_rows(rows, [r["n"] for r in rows if r["source"] == "835" and r["kind"] == "payment"
                                     and (r["date"] or "") >= (f.get("payment_date") or "")])
            sent = proof.get("text", "Paid") + f" {_refs(ns)}."
            strength = "proven" if ema_pay else "one_source"
        elif rule == "moved_to_patient":
            ns = _mark(rows, "reversal") + [r["n"] for r in rows if r["source"] == "835" and r["date"] == proof.get("date") and proof.get("date")]
            ns += _mark(rows, "patient", limit=3) + (_mark(rows, "own_remit") if proof.get("source") == "production" else [])
            _decide_rows(rows, ns)
            sent = ("Moved to the patient: " if proof.get("source") == "835" else "") + proof.get("text", "") + f" {_refs(ns)}."
            strength = "proven" if (proof.get("source") == "835" and any("patient" in r["tags"] for r in rows)) or (
                proof.get("source") == "production" and any("own_remit" in r["tags"] for r in rows)) else "one_source"
        elif rule in ("paid_before_b13", "paid_other_contractor"):
            # K9: the payer's own answer and EMA's posting (B13), or the other contractor's 835: the rows that prove it
            ns = _mark(rows, "pay_no835", "pay_835", "own_remit", limit=3)
            sent = proof.get("text", "Paid") + f" {_refs(ns)}."
        elif rule in ("patient_paid_no_answer", S.PATIENT_SIDE_RULE):
            # no payer answered and the patient paid it (K9; on EMA's patient side alone, with no claim: the list fix of 11
            # Dec 2026): the patient's postings are the proof
            ns = _mark(rows, "patient", limit=3)
            sent = proof.get("text", "Settled by the patient") + f" {_refs(ns)}."
        elif rule in DONE_PAID_BEFORE:
            ns = [r["n"] for r in rows if r["source"] in ("835", "production") and r["kind"] == "payment" and r["date"] == proof.get("date")]
            ns += _mark(rows, "own_remit")
            _decide_rows(rows, ns)
            sent = proof.get("text", "Already paid") + f" {_refs(ns)}."
            own_dup = any(c["code"].split("-")[-1] in S.DUP_CARCS for r in rows if "own_remit" in r["tags"] for c in r["codes"])
            strength = "proven" if (proof.get("source") == "835" and ema_pay) or (proof.get("source") == "production" and own_dup) else "one_source"
        elif rule in DONE_EMA_PAY:
            ns = _mark(rows, "pay_no835", "pay_835") + _mark(rows, "own_remit")
            sent = proof.get("text", "Paid") + f" {_refs(ns)}."
            strength = "proven" if rule == "forwarded_paid" and any("own_remit" in r["tags"] for r in rows) else "one_source"
        elif rule == "auto_closed":
            # a takeback whose money came back: with the entries that brought it, as the item keeps them (detect._close_given_back)
            later = (S._ev(f).get("paid_later") or {}) if f.get("signal") == "TAKEBACK" else {}
            back = {later.get("payment_date")} | {e.get("date") for e in later.get("entries") or []}
            ns = _mark(rows, "auto_note", "rw:paid_on_later_remit", *(f"back:{d}" for d in back if d))
            sent = f"Closed by the analysis: {f.get('auto_note')} {_refs(ns)}."
        elif rule == "person_paid":
            ns = _mark(rows, "rw:manual", limit=1)
            sent = f"{st['state_basis']} {_refs(ns)}."
            why = "a person's status"
        elif rule == "next_payer_contractual":
            # decision 2's follow-up (fx-people): the later payer's own remittance is the proof, named by its row
            ns = _decide_rows(rows, [r["n"] for r in rows if r["source"] == "835" and proof.get("date") and r["date"] == proof.get("date")])
            sent = proof.get("text", "Settled by another payer") + f" {_refs(ns)}."
            strength = "proven" if ns else "one_source"
        elif rule == "patient_no_coverage":
            # the owner's decision of 7 Dec 2026: the payer's own answer that the patient had no coverage that day (PR-26,
            # PR-27, PR-200) is the proof, named by its remittance row
            ns = _decide_rows(rows, [r["n"] for r in rows if r["source"] == "835" and proof.get("date") and r["date"] == proof.get("date")])
            sent = proof.get("text", st.get("state_basis") or "No coverage on the date of service") + f" {_refs(ns)}."
            strength = "proven" if ns else "one_source"
        elif rule == S.CORRECTED_RULE:
            # the owner's order of 8 Dec 2026: the corrected claim's own 835 line (another claim id) and EMA's posting of its
            # check to this service, two sources that agree (states.paid_on_corrected_claim)
            paid = _mark(rows, "paid_elsewhere")
            posted = _decide_rows(rows, [r["n"] for r in rows if r["source"] == "production" and r["kind"] == "payment"
                                         and proof.get("posted") and r["date"] == proof.get("posted")])
            ns = paid + posted + _mark(rows, "own_remit")
            sent = proof.get("text", st.get("state_basis") or "Paid on the corrected claim") + f" {_refs(ns)}."
            strength = "proven" if paid and posted else "one_source"
        elif rule == INSURER_ASKS:
            # an insurer's own money (remitwatch.refunds): its payments are the proof
            ns = _mark(rows, "pay_no835", "pay_835", "own_remit", limit=4)
            sent = f"{str(st.get('state_basis') or 'Paid too much').rstrip('.')} {_refs(ns)}.".replace(" .", ".")
            strength = "proven" if ema_pay and any(r["source"] == "835" for r in rows) else "one_source"
        elif rule in S.EMA_PATIENT_SIDE_RULES or (rule == "patient_share_written_off" and any(
                r.get("date") for r in st.get("evidence") or [] if r.get("kind") == "write_off")):
            # the owner's order of 8 Dec 2026 (states.patient_side_in_ema): what EMA showed instead of a bill to the patient,
            # named by the rows of EMA's own reports the state rests on (the insurance payments after the denial, the
            # patient's own account on the A/R, the write-off postings, the line's postings and the A/R's day)
            ev_days = {(r.get("kind"), r.get("date")) for r in st.get("evidence") or []}
            if rule == "patient_billed_in_ema":
                ns = [r["n"] for r in rows if "ar_patient" in r["tags"] and r["date"] in {d for k, d in ev_days if k == "ar_patient"}]
            elif rule == "insurance_paid_after_denial":
                ns = [r["n"] for r in rows if r["source"] == "production" and r["kind"] in ("payment", "takeback")
                      and (r["kind"], r["date"]) in ev_days]
            elif rule == "patient_settled_in_ema":
                ns = [r["n"] for r in rows if r["source"] == "production" and r["kind"] in ("payment", "adjustment") and r["date"]]
            else:
                ns = [r["n"] for r in rows if r["source"] == "production" and r["kind"] in ("adjustment", "patient_adjustment")
                      and r["date"] in {d for k, d in ev_days if k == "write_off"}]
            ns = _decide_rows(rows, ns)
            sent = (st.get("state_basis") or proof.get("text") or "Settled in EMA") + f" {_refs(ns)}."
            strength = "proven" if ns else "one_source"
        else:
            sent = (st.get("state_basis") or "Done") + "."
    elif state == "waiting":
        ns = _mark(rows, "work", "fax", "rw:manual", "ar_note", limit=2) if rule != "forwarded" else _mark(rows, "own_remit")
        sent = f"Waiting: {st['state_basis']} {_refs(ns)}."
    elif state == "accepted":
        ns = _mark(rows, "rw:manual", "rw:hidden", limit=1)
        sent = f"{st['state_basis']} {_refs(ns)}."
        if rule == "policy":
            why = "the owner's write-off policy"
        elif rule == S.SKIN_RULE:
            why = "the owner's skin substitute policy"
        elif st.get("person"):
            why = "a person's status"
    elif state == "expired":
        ns = _mark(rows, "own_remit")
        if st.get("answered"):
            ns += [r["n"] for r in rows if r["date"] == st["answered"].get("date") and r["source"] in ("835", "production")]
            _decide_rows(rows, ns)
        sent = f"Expired: {_lower(st['state_basis'])} {_refs(ns)}."
        mark = S.longer_mark(dict(f, work_state=state), t)
        if mark:
            sent += " " + mark["words"]         # a longer window of the payer's may still cover it: its row's own words
        strength, why = "inferred", "past every window"
    elif state == "cant_check":
        ends = rule == silence.RULE
        sent = (f"Can't be checked{' yet.' if ends else ':'} {st['state_basis']}" + ("" if str(st.get("state_basis") or "").endswith(".") else "."))
        strength, why = "inferred", "EMA's reports on file end too early to show it" if ends else "no source carries this money"
    elif rule == returned.NOT_PAID or rule == "person_started" and returned.approved_of(f):
        ns = _mark(rows, "raised", "own_remit", "plb", limit=4)     # the approval and the money kept: the state's words name both
        sent, strength, why = f"{st['state_basis']} {_refs(ns)}.", "proven" if ns else "one_source", None
    elif not (rule == "fees" and cancelled.of(f)) and (
            rule in ("owner_decision", "fees") or f.get("signal") == token_drug.SIGNAL and rule == "person_started"
            or (f.get("signal") in S.CONTRACT + S.FEES and rule != "person_started" and not (f.get("signal") == "TAKEBACK" and rule == "follow_up_due"))):
        ns = _mark(rows, "raised", "own_remit", limit=2)
        said = str(st.get("state_basis") or "")
        # its title says the same again: the state's words alone, which name what can still go today
        if S.takeback_routes(f) or S._ev(f).get("taken_part"):
            what = f.get("procedure_code") or "The claim"
            sent = (f"{what} was p{said[1:]}" if said.startswith("Paid,") else f"{what}: {said}") + f" {_refs(ns)}."
        else:
            sent = f"{said}: {f.get('title') or ''} {_refs(ns)}."
    else:
        sent, ns, strength, why = _work_now_sentence(conn, fx, story, st, t)
    dup, lines = _duplicates(conn, f)
    if lines and state == "work_now":
        sent += _refused_lines_words(f, lines, S.route_of(fx, st))
    if dup:
        sent += f" Listed {'twice' if len(dup) == 1 else f'{len(dup) + 1} times'}: the same service is also listed as {_duplicate_words(dup)}."
    tw = story.get("twin")
    if tw and tw["insurer_paid_cents"] and state != "done" and not any((p["cents"] or 0) > 0 for p in fx["ema"]["pays"]):
        tn = [r["n"] for r in rows if "twin" in r["tags"]]
        whose = " and ".join(TWIN_WORDS[k][0] for k in TWIN_WORDS if any(r["kind"] == k and r["insurer_paid_cents"] for r in tw["rows"]))
        sent += (f" The payment on this day belongs to {whose} ({usd(tw['insurer_paid_cents'])}), not this line"
                 + (f" {_refs(tn)}" if tn else "") + ".")
    if st.get("person") and st.get("proof") and state != "done" and rule != "person_billed_paid":
        sent += " A person's status decides this item: " + (st["proof"].get("text") or "") + ": mark it Paid if that settles it."
    return {"state": state, "label": S.LABELS.get(state, ""), "sentence": _clean(sent), "rows": sorted(set(ns)), "strength": strength,
            "rule": why or rule, "code": rule, "follow_up_on": st.get("follow_up_on"), "state_basis": st.get("state_basis"),
            "stored": bool(st.get("stored")), "deadline": deadline, "route": st.get("route")}


def _lower(text: str) -> str:
    """A sentence continued after a colon: its first letter in lower case, unless it starts with a name or code."""
    t = str(text or "")
    return t[:1].lower() + t[1:] if t[:1].isupper() and (len(t) < 2 or t[1:2].islower()) and t.split(" ", 1)[0] in (
        "Every", "The", "Past", "Paid", "Already", "Settled", "Forwarded", "Moved", "Marked", "No", "Nothing", "A", "An", "Not",
        "Started", "Billed", "This", "It", "Its", "Too") else t


def _short(basis: Any, n: int = 160) -> str:
    """A deadline's basis cut to its first sentence, for sentences that name it."""
    b = str(basis or "").strip()
    cut = S.sentence_end(b)
    b = b[:cut] if cut is not None else b.rstrip(".")
    return b if len(b) <= n else b[:n].rsplit(" ", 1)[0] + "..."


def _carcs(fx: dict) -> str:
    """The item's reasons with their groups, as its own remittance gives them (CO-97, not 97)."""
    return S._carcs_text(fx)


def _reason_words(fx: dict) -> str:
    """The item's reason and remark codes with their meanings, for steps that quote them."""
    f = fx["item"]
    c = _carcs(fx)
    words = c + (f" ({_meaning(c)})" if "-" in c and _meaning(c) else "")
    r = _rarc_words(f.get("rarc"))
    return words + (f" with {r}" if r else "")


# The words a biller reads (DESIGN 2.2 and P14, unit ui-words), on every sentence the story hands a page: one date format
# (Mar 3, 2026; a hint quoted from a rule may still carry 2026-03-03), zero as $0 (never $0.00), no code words (the run is
# "the analysis"), and a sentence said twice in a row said once. Every number and date is kept; only how it is written moves.
_ISO_DAY = re.compile(r"(?<![\w-])(\d{4}-\d{2}-\d{2})(?![\w-]|:\S)(?!\.\w)")
_ZERO = re.compile(r"(?<![\w.,$])\$0\.00(?![\d])")
_RUN = re.compile(r"\b([Tt]he next|[Tt]his|[Tt]he last|[Aa] later) run\b")
_TWICE = re.compile(r"(?<![^ .:;])([A-Z][^.:;]{3,80}\.) \1")


def _words(s: str) -> str:
    s = _ISO_DAY.sub(lambda m: day(m.group(1)) if S._d(m.group(1)) else m.group(1), s)
    s = _ZERO.sub("$0", s)
    s = _RUN.sub(lambda m: f"{m.group(1)} analysis", s)
    return _TWICE.sub(r"\1", s)


def _clean(s: str) -> str:
    s = _words(s)
    s = re.sub(r"\s+\(\)", "", s)
    s = re.sub(r"\(\s+", "(", s)
    s = re.sub(r"\s+\)", ")", s)
    s = re.sub(r"\s+\.", ".", s)
    # a doubled full stop where two sentences meet becomes one; a cut basis's ellipsis (_short) stays whole
    s = re.sub(r"(?<!\.)\.\.(?!\.)", ".", s)
    s = re.sub(r"\.{4,}", "...", s)
    s = s.replace("—", ",").replace("–", "-")
    return re.sub(r"[ \t]{2,}", " ", s).strip()


def _later_day(who: str, legal: str, basis: str | None, left: str = "") -> str:
    """The day past our own safe date a payer still takes the request until (`left`: how many days that leaves). A payer's own limit is
    said as one only where a source says it: a day RemitWatch estimates (the words desk.js reads in the row's basis too) stands under
    "may" (29 Dec 2026: 17 pages, 16 of them the VA's, stated as "the payer's own limit" a day no source confirms)."""
    if "not confirmed" in str(basis or ""):
        return f"{who} may still take it until {day(legal)}{left}, a day no source confirms"
    return f"{_poss(who)} own limit is {day(legal)}{left}"


def _window(deadline: str | None, today: str, legal: str | None = None, route: str = "appeal", second: str | None = None,
            basis: str | None = None, no_appeal: bool = False) -> str:
    """The item's window in one sentence, in the words of the work its route asks for (an appeal, a corrected claim, a
    bill to the second payer, or only the payer's window). legal: the payer's own limit when detection found it later than
    the safe date. no_appeal: the payer takes no appeal of an ordinary denial, so its window is a corrected claim's."""
    if not deadline:
        return ""
    if no_appeal and route in ("appeal", "rate"):
        route = "corrected"
    if route in ("refund", "post", "bill_patient", "contract", "policy", "fees", "nothing", "wait"):
        return ""
    if route in ("appeal", "rate"):
        if deadline >= today:
            return f" You can still appeal until {day(deadline)}."
        if legal and legal >= today:
            return f" The safe date to appeal passed on {day(deadline)}; {_later_day('the payer', legal, basis)}, so it can still be sent."
        return f" The appeal window closed on {day(legal if legal and legal > deadline else deadline)}."
    if route == "corrected":
        if deadline >= today:
            return f" You can still send a corrected claim until {day(deadline)}."
        if legal and legal >= today:
            return f" The safe date passed on {day(deadline)}; {_later_day('the payer', legal, basis)}, so it can still be sent."
        return f" The window to send a corrected claim closed on {day(legal if legal and legal > deadline else deadline)}."
    if route == "bill_secondary":
        return (f" Bill it by {day(deadline)} ({_poss(second or 'the second payer')} filing limit)." if deadline >= today else
                f" {_poss(second or 'The second payer')} filing limit passed on {day(deadline)}.")
    if route == "cob":
        return f" Act by {day(deadline)}" + (f" ({_short(basis, 90)})." if basis else ".") if deadline >= today else ""
    if deadline >= today:
        return f" The payer's window closes on {day(deadline)}."
    if legal and legal >= today:
        return f" The safe date passed on {day(deadline)}; {_later_day('the payer', legal, basis)}."
    return f" The payer's window closed on {day(legal if legal and legal > deadline else deadline)}."


def _on_patient(f: dict) -> dict | None:
    """{'deductible': cents, ...}: a line below the payer's rate whose whole allowed amount the payer put on the patient's
    cost share, paying $0 (detect.Detector._on_patient); None for any other item."""
    share = S._ev(f).get("to_patient")
    return share if isinstance(share, dict) and share else None


def _share_kinds(share: dict) -> str:
    return " and ".join(k for k in ("deductible", "coinsurance", "copay") if share.get(k)) or "share"


def _on_patient_words(f: dict, grp: str, fx: dict | None = None) -> str:
    """The step that says where the gap of a line on the patient goes once the payer reprocesses it. Where the patient's Medicaid plan
    has answered after it, never to the patient: a Medicaid plan's member owes nothing of what the first payer leaves."""
    lead = (f"It allowed {usd(f.get('allowed_cents'))} and put all of it on the patient's {_share_kinds(_on_patient(f) or {})}, paying $0. "
            f"Reprocessed at the rate, the {usd(f.get('shortfall_cents'))} difference is owed by ")
    plan = next((S.row_group(x)[0] for x in S.standing_rows((fx or {}).get("r835", {}).get("rows") or []) if S.row_group(x)[1] == "medicaid"), None)
    if plan:
        return lead + f"{grp} or by {plan}, the patient's second plan, as the new answers say. The patient is a Medicaid member: send them no bill for it."
    return lead + f"the patient or by {grp}, as the new answer says; EMA bills the patient's part once that answer is posted."


def _takes_the_cut(code: Any) -> bool:
    """Whether a payer reduces the code as a later procedure of a day (detect.is_surgical): never an add-on code, a pathology read or
    a visit, so their steps ask for no check of the day's other procedures."""
    from .detect import is_surgical
    return is_surgical(code)


def _short_check(conn: sqlite3.Connection, fx: dict) -> dict | None:
    """Why a short payment may be right, or why it is not (states.short_check)."""
    return S.short_check(conn, fx)


def _open_answer(st: dict, today: str | None) -> dict | None:
    """The other payer's answer window of a medicare_open item while it is still open (states._medicare_open), else None."""
    aw = st.get("answer_window") or {}
    t = S._today(today)
    return aw if st.get("rule") == "medicare_open" and aw.get("date") and aw["date"] >= t else None


# the rules whose words name a window that closes with the date (states._medicare_open: the window to act by, the other
# payer's window while open): shown as the newest data words them, never as an earlier analysis stored them (story._state_of)
DATED_WORDS = ("medicare_open",)

# the rules whose item may be open only under a later window (states' late_window): its next step is that window's work
# and is dated by it. medicare_open: traditional Medicare's own denial another payer answered (states._medicare_open). The
# same rules route_of works a denial by its later window under (states.LATE_KIND_RULES: a person's Started or reopen, a
# follow-up date with nothing sent, a claim sent again unchanged), so the step's words and day are that window's, as its
# route, row, export and Ask are: after a Started the step kept the corrected claim's route but lost "Do not appeal ..."
# and was dated by the target that had passed (the release review, story_export-2)
LATE_RULES = S.LATE_KIND_RULES
# the rules under which the item is simply open: the payer's newest answer since leads its step (_answered_since). Work on file, a
# check a person makes first and a note to read have words of their own
NEWEST_LEADS = frozenset({"open", "open_late", usual_limit.RULE, "stored", "medicare_open", "person_started", "person_reopened"})


def _agreement_limit(f: dict) -> bool:
    """The corrected-claim limit on file for the item's payer stands in for the participation agreement's own number, which
    is not on file (codes.CORRECTED_RULES 'agreement': the date shown is a common one, such as a guide's example)."""
    from . import codes
    r = codes.corrected_rule(f.get("payer_group"), f.get("payer_kind"), f.get("rarc"), f.get("signal"), str(f.get("carc") or ""),
                             **codes.rule_facts(f))
    return bool(r and r.get("agreement"))


def _late_words(st: dict, f: dict | None = None) -> str:
    """'Its own deadline passed on <date>; <window> is open until <date>.' for an item open only under a later window. An
    appeal's item open only under its payer's corrected-claim limit (states.legal_route): 'Do not appeal: <payer>'s window
    to appeal closed on <date>. A corrected claim can still go until <date> (<rule>).' A corrected claim's item (`f`) open
    only under its payer's window to dispute the answer (states.legal_route, or states.dispute_after_correction for an item
    analysed before detection kept that route): 'Do not send a corrected claim: <payer>'s limit for one passed on <date>.
    Its window to dispute the answer is open until <date> (<rule>).' A limit RemitWatch only estimates is said so, with what
    to do if the agreement allows a corrected claim later (appeals.limit_unconfirmed), and one that stands in for the
    agreement's own, which is not on file, says that too (_agreement_limit; the review of 11 Dec 2026, L2: the words had
    stated a guide's example as the payer's limit)."""
    late = st.get("late_window") or {}
    own = S._later(st.get("deadline"), st.get("legal_deadline"))
    if not late or not own:
        return ""
    if late.get("ended"):
        # open only past a limit nobody confirmed, or for a claim the second payer had in time (usual_limit): what is known of it. Where what
        # can still go is another request than the item's own, that one's limit is over and said first
        payer = late.get("payer") or "the payer"
        shut = "" if f is None or not usual_limit.other_request(f, late) else (
            f"Do not send a corrected claim: {_poss(payer)} limit for one passed on {day(own)}. " if late.get("process") == "appeal" else
            f"Do not appeal: {_poss(payer)} window to appeal closed on {day(own)}. ")
        return shut + usual_limit.said(late, late.get("process") if shut else None)
    if f is not None and late.get("process") == "corrected" and S.legal_route(f):
        # the window of the payer's newest denial, where it denied the claim sent again (states._decide's appeal_closed)
        shut = S._later(own, late.get("appeal_closed"))
        return (f"Do not appeal: {_poss(S.payer_words(f))} window to appeal closed on {day(shut)}. A corrected claim can "
                f"still go until {day(late['date'])} ({_short(late['basis'], 160)}).")
    if f is not None and late.get("process") == "appeal" and f.get("actionable") == "correct_and_resubmit":
        from . import appeals
        # a limit RemitWatch only estimates is said so, with what to check (appeals.limit_unconfirmed)
        hedge = (" (an estimate, not confirmed for this practice: if the participation agreement allows a corrected claim later, send "
                 "one instead)") if appeals.limit_unconfirmed(f) else ""
        common = (" The limit on file is a common one, not the participation agreement's own, which is not on file."
                  if _agreement_limit(f) else "")
        return (f"Do not send a corrected claim: {_poss(S.payer_words(f))} limit for one passed on {day(own)}{hedge}. "
                f"Its window to dispute the answer is open until {day(late['date'])} ({_short(late['basis'], 160)}).{common}")
    return f"Its own deadline passed on {day(own)}; {late['what']} is open until {day(late['date'])} ({_short(late['basis'], 120)})."


def _late_lead(st: dict, f: dict | None = None) -> str:
    """_late_words before an action, with its space. Empty past a limit nobody confirmed where the work is the item's own, unchanged: the
    action leads there, and the sentence is its first step (_next)."""
    late = st.get("late_window") or {}
    if late.get("ended") and (f is None or not usual_limit.other_request(f, late)):
        return ""
    words = _late_words(st, f)
    return f"{words} " if words else ""


# the rules whose step is dated by the day to ask the payer again, never by a window
FOLLOWED = frozenset({"follow_up_due", "work_stale", "person_reported_follow_up"})


def _one_day(own: dict, deadline: str | None, basis: str | None, today: str) -> tuple[str | None, str | None]:
    """(day, basis) an item's page is dated by where its answer has a step of its own: the last day of the request that step asks
    for (a corrected claim's, a reopening's), never another request's, so one page shows one last day (the second read of 24 Dec 2026:
    181 pages named one day in the step and another as the day to act by). None where the payer counts from its original answer and
    that window has ended: it goes now. A step with no day of its own keeps the item's, and an item with no day at all (a refund
    question) is given none."""
    until = str(own.get("until") or "")[:10]
    if not deadline or own.get("over"):
        return None, None
    if not until or until < today or until == str(deadline)[:10]:
        return deadline, basis
    return until, own.get("basis") or "the last day of the request the step asks for first"


def _verdict_window(f: dict, st: dict, today: str, route: str, second: str | None = None, fx: dict | None = None) -> tuple[str, str]:
    """What a Work now verdict says of the item's window: (words that lead the line, words that end it), one of them ''. An
    item open only under a later window (_late_words) says which one is open and what can still go: first, under every rule
    whose step is that window's work (LATE_RULES), and after what a person checks first under any other. Any other item ends
    with its own window (_window). Read under open_late alone, the line under "Why" said "The window to send a corrected
    claim closed on Sep 12, 2026" after a person's Started, right below a step that sends one until Apr 1, 2027 (the gate
    review, r1left-5). The rule whose own words name its windows is given none of these (DATED_WORDS)."""
    rule = st.get("rule") or ""
    late = "" if rule in DATED_WORDS or rule == S.CORRECTED_AGAIN_RULE else _late_words(st, f)
    if late:
        return (late, "") if rule in LATE_RULES else ("", f" {late}")
    if f.get("signal") == "NO_ANSWER" and route == "call":
        # the day a claim the payer has no record of must reach it by, as its step says it, never "the payer's window": it has none yet
        filing = _filing_day(st, today)
        ff = _first_filing(S._ev(unanswered.with_limit(f, filing)), filing, today)
        if ff:
            return "", (f" If it has to go again, it must reach the payer {ff[1]}, its first-filing limit." if ff[0] == "ahead" else
                        f" Its first-filing limit passed on {ff[1]}: it can still go again with proof it was first sent on time, until {day(filing)}.")
    if route in ("decide", "corrected", "appeal", "eob_first") or rule == "rebill_covering_payer":
        since = _answered_since(f, fx) if fx is not None and rule in NEWEST_LEADS else None
        # the answer's own request, and its own day: the newest answer's, whose reason leads the step
        g = _newest_reason(f, dict(st, answered=since), fx) if since else f
        step = answer_steps.own(g, fx, today) if fx is not None and rule not in FOLLOWED else None
        if step and step.get("over"):
            return "", (f" {_poss(S.payer_words(f, 'The payer'))} window to dispute, counted from its original answer, ended on "
                        f"{day(step['over'])}: send it now.")
        own = answer_steps.window_words(g, fx, today, route)
        if own is not None:
            return "", own
        if step and step["kind"] not in answer_steps.OTHER_CLOCK:
            # the day the step names, and no other (_one_day): not the first denial's own either, which the step does not go by
            at = _one_day(step, st.get("deadline"), None, today)[0]
            if at and (at != str(st.get("deadline") or "")[:10] or rule != S.CORRECTED_AGAIN_RULE and step.get("until")):
                return "", _window(at, today, None, route, second, None, no_appeal=S.no_appeal(f))
    # the first denial's clock when it closes first, as the step is dated (_next)
    first = next((c["date"] for c in _clocks(f, fx, st, today) if c["what"] == "first denial of this service"), None) if (
        fx is not None and st.get("deadline") and route in ("appeal", "call", "decide", "rate", "corrected") and rule not in FOLLOWED | {"work_answered"}) else None
    if first and first < str(st["deadline"])[:10]:
        return "", _window(first, today, None, route, second, None, no_appeal=S.no_appeal(f))
    return "", _window(st.get("deadline"), today, st.get("legal_deadline"), route, second, st.get("deadline_basis"),
                       no_appeal=S.no_appeal(f))


def _noted_words(fx: dict, st: dict) -> str:
    """What EMA's billing note says of work on the claim, after "Unpaid": the resend it speaks of and the answer that came to it
    (states.note_of_answered_send), the kinds of work it was read as, or that it names none (the read of 24 Dec 2026: a note
    read as a resubmission stood under "names no appeal, call or resubmission")."""
    na = st.get("note_answered") or {}
    if na.get("sent"):
        return (f"; EMA's billing note speaks of a resend, and the last claim on file went out on {day(na['sent'])}, answered on "
                f"{day(na.get('answer'))}, with none since")
    kinds = {k for a in fx["ar"] if a.get("has_note") for k in str(a.get("note_kind") or "").split(",")}
    named = [S.WORK_WORDS[k] for k in S._NOTE_WORK if k in kinds]
    return (f"; EMA's billing note speaks of {' and '.join(named)}, with no payment since" if named else
            "; EMA's billing note names no appeal, call or resubmission")


def _work_now_sentence(conn: sqlite3.Connection, fx: dict, story: dict, st: dict, today: str) -> tuple[str, list[int], str, str | None]:
    f = fx["item"]
    rows = story["rows"]
    o = fx.get("outcome") or {}
    oc = o.get("outcome")
    rule = st.get("rule") or ""
    sig = f.get("signal") or ""
    route = st.get("route") or S.route_of(fx, st, conn)
    ns: list[int] = []
    started = rule == "person_started"
    late, window = _verdict_window(f, st, today, route, S._ev(f).get("second_payer"), fx)
    resolved = str(o.get("status") or "").lower().startswith("resolved") or o.get("status_class") in ("paid", "settled")
    carcs, posted = _carcs(fx), S._carcs_text(fx, posted=True)          # (the payer's own codes, and those EMA wrote off under)
    wo = usd(o.get("written_off") or o.get("contractual_routine"))
    void = [r for r in rows if r["kind"] == "charge_void"]
    hint = str(f.get("hint") or "")
    noted = any(a.get("has_note") for a in fx["ar"])
    # #706 (a): a new claim to the payer the denial points to that EMA's A/R shows is a day of work, though no rule holds
    # the item: the words name it, never 'nobody has worked it' (the review of 7 Dec 2026, K706-3)
    from . import settled as G
    claimed = "" if started else (G.new_claim_words(fx) or "")
    # sent again and refused the same way (the read of 24 Dec 2026: "nobody has worked it" on a claim refused three times)
    again = answer_steps.again_words(f, fx)
    more = (f" {claimed}." if claimed else "") + (f" {again}." if again else "")
    since = answer_steps.answered_before(f, fx)         # (an earlier answer of the payer's: what nobody did is after the last one)
    nobody = "" if started or claimed or again else (_noted_words(fx, st) if noted else
                                                     " and nobody has worked it" + (" since the last answer" if since else ""))

    def done(text: str, marks: list[int], strength: str = "one_source", why: str | None = None):
        if started:
            text = f"{_started_words(st, conn, fx['item'].get('finding_id'))}. {text}"
        if late:
            text = f"{late} {text}"
        return text, marks, strength, why
    if void and story["balance"].get("charge_cents", 1) <= 0:
        ns = _decide_rows(rows, [r["n"] for r in void] + _mark(rows, "own_remit"))
        return done(f"Check first: EMA reversed this charge on {day(void[0]['date'])} {_refs(ns)}, so the claim was voided or re-created and the "
                    "service may be billed and paid on another claim" + (f" ({hint})" if hint else "") + ".", ns)
    if rule == "person_reopened":
        ns = _mark(rows, "own_remit")
        return done(f"{st.get('state_basis')}" + (f" {_refs(ns)}" if ns else "") + ".", ns)
    if cancelled.of(f) and st["work_state"] == "work_now" and rule in ("open", "open_late", "fees", usual_limit.RULE):
        # (the practice's own cancellation leads: what the payer answered before it is over)
        return _cancelled_verdict(done, f, fx, story, rows, window)
    if rule == S.CORRECTED_SHORT_RULE:
        # the corrected claim paid in part (states._corrected_short): its 835 line under its own claim id and EMA's posting of
        # that check to this service are the proof of what came; the rest is what is left to ask for
        paid = _mark(rows, "paid_elsewhere")
        posted = _decide_rows(rows, [r["n"] for r in rows if r["source"] == "production" and r["kind"] == "payment"
                                     and (r["date"] or "") > (f.get("payment_date") or "")])
        ns = paid + posted
        return done(f"{st.get('state_basis')}" + (f" {_refs(ns)}" if ns else "") + f".{window}", ns,
                    "proven" if paid and posted else "one_source")
    if rule == "check_first":
        h = S._archive_hint(f) or {}
        ns = _mark(rows, "own_remit")
        return done(f"Check first: {S._hint_text(h) or st.get('state_basis')} {_refs(ns)}. RemitWatch did not close it because the payment is not on "
                    "file to prove it.", ns, "inferred", f"the 835 archive's rule '{h.get('rule') or 'archive'}': a payment it cannot tie to this "
                    "service for sure")
    if rule == S.SENT_TO_PATIENT_RULE:
        # (before the hint of a payment that fell short: the payer paid the rest, to the patient)
        ns = _mark(rows, "reversal") + _mark(rows, "patient", limit=2)
        return done(f"Paid to the patient, not to the practice: {st['state_basis']} {_refs(ns)}.", ns)
    if hint.startswith(S.CHECK_HINTS):
        ns = _mark(rows, "hint", "own_remit")
        # a denial paid in part on a later answer (detect._paid_short, DN2): measured short, not a closure waiting for its proof
        short = S._ev(f).get("paid_short")
        why = ("that payment is the price of a later procedure of the day, so the denial stands for the rest"
               if isinstance(short, dict) and short.get("as_later") else
               "that payment is under half of what the service brings, so the denial stands for the rest" if short
               else "the proof was not complete")
        return done(f"Check first: {hint} {_refs(ns)}. The analysis did not close it because {why}.", ns, "inferred",
                    "a payment found that does not meet every closing test")
    if rule == "possible_overpayment":
        ns = _mark(rows, "own_remit") + _mark(rows, "pay_835", "pay_no835", limit=2)
        return done(f"Paid twice: {str(st.get('state_basis') or '').rstrip('.')} {_refs(ns)}. Nothing more is owed; whether the extra goes "
                    "back is the owner's decision.", ns)
    if rule == "settled_in_ema" and (st.get("settled") or {}).get("kind") == "reversed_share":
        # P5 with an insurer's money on the line that does not cover the share (states._reversed_share_state): the payer owes
        # nothing, and which payer paid decides what is left on the patient
        se = st.get("settled") or {}
        ns = _mark(rows, "pay_no835", "pay_835", "patient", limit=4) + _mark(rows, "own_remit")
        return done(f"Check first: {st.get('state_basis')} {_refs(ns)}.", ns)
    if rule == "settled_in_ema":
        se = st.get("settled") or {}
        ns = _mark(rows, "pay_no835", "pay_835", "patient", limit=4) + _mark(rows, "own_remit")
        if se.get("who"):
            return done(f"Check first: {S.settled_question(se)} {_refs(ns)}.", ns)
        return done(f"Check first: EMA shows this line settled: insurance paid {usd(se.get('ins'))}, the patient paid {usd(se.get('pat'))}, "
                    f"{usd(se.get('open'))} open {_refs(ns)}. Find which payer paid and whether it settles this service; if it does, close it as "
                    "Paid.", ns)
    if rule == "patient_paid_co":
        se = st.get("settled") or {}
        ns = _mark(rows, "patient", limit=3) + _mark(rows, "own_remit")
        return done(f"EMA shows the patient paid {usd(se.get('pat'))} and the line settled {_refs(ns)}, but {_poss(S.payer_words(f))} "
                    f"denial ({carcs}) puts this service on the practice, not the patient. {refunds.PATIENT_AGREED}.", ns)
    if rule == "decided_no_appeal":
        ns = _mark(rows, "ar_note", limit=1) + _mark(rows, "own_remit")
        return done(f"{st.get('state_basis')} {_refs(ns)}. If that decision stands, let it go with that reason.{window}", ns)
    if rule == "note_unread":
        ns = _mark(rows, "ar_note", limit=1) + _mark(rows, "own_remit")
        return done(f"Read EMA's billing note first: {_lower(st.get('state_basis') or '')} {_refs(ns)}.{window}", ns)
    if rule == "note_says_paid":
        # a note's words never close an item: the payment on file does (the note reader, the owner's decision of 2 Dec 2026)
        ns = _mark(rows, "ar_note", limit=1) + _mark(rows, "own_remit")
        return done(f"Check first: {_lower(st.get('state_basis') or S.NOTE_PAID_WORDS)} {_refs(ns)}. A note is not the payment: post it in EMA "
                    "if it came, or work the denial if it did not.", ns, "inferred", "a billing note read as saying the payer paid")
    if rule in ("credit_unposted_takeback", "credit_posting_gap"):
        ns = _mark(rows, "reversal", "takeback", "pay_835", "pay_no835", limit=4)
        if isinstance(S._ev(f).get("posted_off"), dict):
            from .once import POSTED_NOT_OWED
            ns += _decide_rows(rows, [r["n"] for r in rows if r["source"] == "production" and r["kind"] == "adjustment"
                                      and any(str(c.get("code") or "").split("-")[-1] in POSTED_NOT_OWED for c in r.get("codes") or [])])
        # the owner (4 Dec 2026): a credit nobody is owed is named as what it is, a posting problem in EMA
        return done(f"Posting problem in EMA, not money owed back: {_lower(st.get('state_basis') or '')} {_refs(ns)}.", ns,
                    "proven" if fx["r835"]["rows"] else "one_source")
    if rule in ("person_billed_paid",):
        ns = _mark(rows, "rw:manual", limit=1) + _mark(rows, "pay_no835", "pay_835", limit=2)
        return done(f"{st.get('state_basis')} {_refs(ns)}.", ns)
    if rule in ("work_answered", "work_stale", "follow_up_due", "medicare_open", "person_reported_follow_up", "new_claim_denied_in_ema",
                S.NOTHING_SENT_RULE) or (rule == "second_pays_nothing" and st.get("answered")):
        # Medicare's own answer still stands: its remittance is the row that proves it. (second_pays_nothing with an answer: the
        # second payer was billed and left the share to the patient too, so it is never "not billed")
        ns = (_mark(rows, "own_remit") if rule == "medicare_open" else []) + _mark(rows, "work", "fax", "ar_note", "rw:manual", limit=2)
        if st.get("answered"):
            ns += [r["n"] for r in rows if r["date"] == st["answered"].get("date") and r["source"] in ("835", "production")]
        _decide_rows(rows, ns)
        inferred = (st.get("answered") or {}).get("inferred")
        return done(f"Work now: {st['state_basis']} {_refs(ns)}.", ns, "inferred" if inferred else "one_source",
                    "a repeat answer of the same claim read as the answer to undated work" if inferred else None)
    if rule == "credit_refund":
        ns = _mark(rows, "pay_no835", "pay_835", limit=3)
        # who the credit names, and why (M2): the payer its own 835s and EMA clear, and what each other insurer holds
        # against the share it left on the patient (the state's proof rows; the reason line alone is cut at 300 characters)
        who = "; ".join(str(r["text"]) for r in st.get("evidence") or [] if isinstance(r, dict) and r.get("kind") == "proof" and r.get("text"))
        return done(f"Overpaid: {st['state_basis']} {_refs(ns)}." + (f" {who}." if who else ""), ns)
    if rule == "bill_patient":
        ns = _mark(rows, "reversal") + _mark(rows, "patient", limit=2)
        return done(f"Moved to the patient, not yet collected: {st['state_basis']} {_refs(ns)}.", ns)
    if rule in ("forwarded", "forwarded_late"):
        ns = _mark(rows, "own_remit")
        return done(f"{st['state_basis']} {_refs(ns)}.", ns)
    if sig == "NO_ANSWER":
        never = unanswered.verdict(f)
        if never:
            ns = _mark(rows, "charge", "claim_status", limit=2)
            return done(f"{never} {_refs(ns)}.", ns, "one_source")
        ev = S._ev(f)
        quiet = ev.get("silent_answer")
        if isinstance(quiet, dict):
            ns = _mark(rows, "own_remit") or _mark(rows, "charge", "claim_status", limit=2)
            return done(f"Not decided: {_poss(S.payer_words(f))} remittance of {day(quiet.get('on'))} lists this claim at $0 and gives no reason, and nothing has "
                        f"come since {_refs(ns)}.", ns, "proven")
        waited = ev.get("days_waiting") or S._days(ev.get("sent") or f.get("service_date"), today)
        two = ev.get("secondary_answer")
        if isinstance(two, dict) and two.get("no_reason") and two.get("payer"):
            # (the page said "no answer from any payer" above a step that starts with calling the company that had answered)
            return done(f"Not decided: {two.get('name') or two['payer']} answered this claim on {day(two.get('date'))} with $0 and no reason, and nothing came from "
                        f"{S.payer_words(f)}, the payer it was sent to, in {waited} days.", _mark(rows, "charge", "claim_status", limit=2), "one_source")
        # (a claim listed by its send is due by its payer's own answer time after a send: told against the time from the visit, 36 days
        # stood beside "within 45 days" and read as too early to chase, the read of 24 Dec 2026)
        due = S._days(ev["sent"], ev["answer_due"]) if ev.get("sent") and ev.get("answer_due") and not ev.get("turnaround_days") else None
        since = " after they are sent" if due and due > 0 and waited >= due else ""
        tat = due if since else ev.get("turnaround_days") or _turnaround(conn, f.get("payer_group"))
        both = not fx["r835"]["rows"] and not fx["ema"]["pays"]
        ns = _mark(rows, "charge", "claim_status", limit=2)
        usual = _usual_time(conn, f, tat, bool(since)) + since
        ip = ev.get("answered_in_part")
        if isinstance(ip, dict) and (ip.get("source") == "835" or ip.get("codes")):
            # the payer did answer the claim, on its other lines: its remittance names them (NA1), or EMA posted its answer (NA9:
            # this line said "no answer from any payer" beside a step that starts with reading that answer)
            payer, left = S.payer_words(f), ", ".join(ev.get("codes") or []) or "the rest"
            its = ", ".join(ip.get("codes") or [])
            what = (f"{_poss(payer)} remittance{_of_day(ip)} answers {its} and does not name {left}" if ip.get("source") == "835" else
                    f"{payer} answered {its} on {day(ip.get('on'))}, and nothing is posted in EMA for {left}")
            return done(f"Unanswered in part: {what}; no answer for it in {waited} days; {usual} {_refs(ns)}.", ns,
                        "proven" if both and fx["ema"]["lines"] else "one_source")
        return done(f"Unanswered: no answer from any payer in {waited} days; {usual} {_refs(ns)}.", ns,
                    "proven" if both and fx["ema"]["lines"] else "one_source")
    if rule == "payment_never_arrived":
        ns = _mark(rows, "own_remit")
        paid = f.get("paid_cents") or f.get("shortfall_cents")
        return done(f"The 835 reported {usd(paid)} paid on an informational remittance {_refs(ns)}, and no money came with it or after "
                    "it.", ns, "proven" if ns else "one_source")
    if rule in ("overpaid_wait", "overpaid_refund"):
        # C04: money the payment's claims show paid too much; its own remittance is the proof
        ns = _mark(rows, "own_remit", "pay_835", "pay_no835", limit=3)
        return done(f"Overpaid: {st['state_basis']} {_refs(ns)}.", ns, "proven" if ns else "one_source")
    if sig == "REMIT_NOT_POSTED" or rule == "post_payment":
        ns = _mark(rows, "own_remit")
        ev_ = S._ev(f)
        if sig == "REMIT_NOT_POSTED" and ev_.get("missing_claims") and (
                ev_.get("short") or rule in ("post_charge_voided", "post_backed_out")):
            # a payment EMA posted short, claim by claim (the judge read of 11 Dec 2026); or one EMA never posted whose claims
            # are a check first, a voided charge or a person's back-out (the release review of 14 Dec 2026): what the step
            # decides on, never "never posted" alone
            return done(_posted_short_sentence(f, ev_, ns), ns, "proven" if ns else "one_source")
        paid = f.get("paid_cents") or f.get("shortfall_cents")
        blank = " with no trace number" if sig == "REMIT_NOT_POSTED" and ev_.get("no_trace") else ""      # ema_checks (NP10)
        return done(f"The 835 paid {usd(paid)}{blank}" + (f" {_refs(ns)}" if ns else "") + ", but EMA never posted it.", ns,
                    "proven" if ns else "one_source")
    if sig == "SECONDARY_NOT_BILLED":
        return done(*_secondary_sentence(fx, story, st, today)[:2])
    if sig in ("REJECTED_PRE_PAYER", "NOT_SENT"):
        ns = _mark(rows, "ar", "ema_status", "claim_status", limit=2)
        word, title = "Never reached the payer" if sig == "REJECTED_PRE_PAYER" else "Never left EMA", f.get("title") or ""
        # an unsent claim's own title says it already (ema_checks: "Never left EMA: Batched for Printing since ...")
        return done(f"{title if word in title else f'{word}: {title}'} {_refs(ns)}.", ns)
    if f.get("category") in S.SHORT:
        s_, n_, st_, why_ = _short_sentence(conn, fx, story, st, today)
        return done(s_, n_, st_, why_)
    if str(f.get("carc") or "") in COB_CARCS:
        s_, n_, st_, why_ = _cob_sentence(fx, story, st, today, claimed)
        return done(s_, n_, st_, why_)
    back = answer_steps.taken_back(f, fx)
    if back and oc in ("auto_written_off", "written_off_at_posting", "contractual_at_posting", "written_off_while_pending"):
        return _taken_back_verdict(done, f, fx, rows, back, carcs, more, window)       # (it did pay: never "the payer paid nothing")
    if _priced_low(f):
        s_, n_, st_, why_ = _short_sentence(conn, fx, story, st, today)
        return done(s_, n_, st_, why_)
    only_ema = ema_only.verdict_words(f, fx)
    if only_ema and oc in (None, "", "open", "contractual_at_posting", "contractual_later"):
        ns = _mark(rows, "adj_at_posting", "adj_later", "pay_no835", limit=3) + _mark(rows, "own_remit")
        return done(f"{only_ema} {_refs(ns)}. No remittance reached RemitWatch for it.{more}{window}", ns)
    # whose the insurance money EMA shows on the line is, and whether this payer paid some of it, or paid it and took it back
    money, kinds = _ema_money_says(fx), {m["kind"] for m in S.ema_money(fx)}
    paid_some = bool(kinds & {"own", "back"})
    if oc == "auto_written_off":
        proven = o.get("evidence_level") == "rule_proven"
        ns = _mark(rows, "adj_at_posting") + _mark(rows, "own_remit") + (_mark(rows, "era") if proven else [])
        if started or claimed:
            lead = "EMA shows this claim as Resolved;" if resolved else "EMA shows this line closed;"
        else:
            lead = (("EMA shows this claim as Resolved, but nobody worked this line" if resolved else
                     "EMA shows this line closed, but nobody worked it") + (" after the last answer." if since else "."))
        evid = "Recorded by EMA's ERA export." if proven else "Inferred from the posting date."
        return done(f"{lead} EMA's posting rule wrote off the denial ({posted}, {wo}) on {day(o.get('outcome_on'))}, the day the payer's remittance "
                    f"was posted.{'' if paid_some else ' The payer paid nothing.'}{money}{more}{window} {evid} {_refs(ns)}", ns,
                    "proven" if proven else "inferred",
                    None if proven else "posting day: an adjustment posted the day the remittance posted is EMA's posting rule")
    if oc == "written_off_while_pending":
        ns = _mark(rows, "adj_at_posting") + _mark(rows, "own_remit")
        asked = "information" if any(c.endswith(("-16", "-252", "-226")) for c in (o.get("carcs") or [])) else "a review"
        return done(f"EMA wrote this off the day it posted, but the payer had not finished: it asked for {asked}. This can usually be corrected "
                    f"and sent again.{money}{window} {_refs(ns)}", ns, "inferred", "posting day")
    if oc == "lost_to_timely_filing":
        first = next((r for r in rows if r["source"] == "835" and r["kind"] == "adjudication"), None)
        first_carc = (first["codes"][0]["code"] if first and first["codes"] else f.get("carc")) or "another reason"
        ns = _mark(rows, "adj:CO-29") + ([first["n"]] if first else [])
        early = S.early_late_filing(fx)
        if early and not early.get("limit"):
            # the filing limit passed, or is not known, and the payer's window to answer its own refusal is open
            payer_ = S.payer_words(f)
            return done(f"EMA wrote this off as late filing on {day(o.get('outcome_on'))} ({wo}), but no remittance says it was late: "
                        f"{payer_} took the claim and refused it for {first_carc}, and that refusal can still be answered"
                        f"{' until ' + day(early['until']) if early.get('until') else ''}. No proof of timely filing is needed. {_refs(ns)}", ns)
        if early:
            # a late-filing write-off of the practice's own while the payer's filing limit is open (states.early_late_filing)
            return done(f"EMA wrote this off as late filing on {day(o.get('outcome_on'))} ({wo}), but no remittance says it was late and "
                        f"{_poss(S.payer_words(f))} filing limit for the service is {day(early['limit'])}: the payer first "
                        f"denied it for {first_carc}, and it can still be fixed and sent. {_refs(ns)}", ns)
        return done(f"This was written off for late filing. The payer first denied it for {first_carc}; it ran out of time before anyone fixed it. "
                    f"{_refs(ns)}", ns)
    if oc in ("written_off_later", "contractual_later"):
        ns = _mark(rows, "adj_later") + _mark(rows, "own_remit")
        # the owner's Pursue is named only where the write-off policy holds it for the item's pattern (ema:writeoff_policy)
        from .ema_checks import _pattern
        pol = (fx.get("ctx") or {}).get("policy") or {}
        pats = {o.get("pattern")} | {_pattern(f, c) for c in o.get("carcs") or [] if c}
        pursue = " (owner policy: pursue)" if any((pol.get(p) or {}).get("decision") == "pursue" for p in pats if p) else ""
        return done(f"A person wrote this off in EMA on {day(o.get('outcome_on'))} ({posted}, {wo}), on a day with no remittance posted"
                    f"{'' if paid_some else ', while the payer had paid nothing'}; RemitWatch keeps it on the list while it can still be recovered"
                    f"{pursue}.{money}{window} {_refs(ns)}", ns)
    if oc in ("written_off_at_posting", "contractual_at_posting"):
        ns = _mark(rows, "adj_at_posting") + _mark(rows, "own_remit")
        if o.get("contractual_routine") and not o.get("written_off"):
            return done(f"EMA closed this line with a routine contractual adjustment ({usd(o.get('contractual_routine'))}) the day the remittance "
                        f"posted {_refs(ns)}, while {S.payer_words(f)} "
                        f"{'refused the rest of it' if 'own' in kinds else 'refused it' if paid_some else 'paid nothing for it'}{_in_brackets(carcs)}."
                        f"{money}{window}", ns)
        return done(f"EMA wrote off {posted} ({wo}) the day the remittance posted {_refs(ns)}{'' if paid_some else f'; {S.payer_words(f)} paid nothing'}."
                    f"{money}{window}", ns, "inferred", "posting day")
    if oc == "paid_after_partial":
        ns = _mark(rows, "pay_no835", "pay_835", limit=2) + _mark(rows, "own_remit")
        return done(f"Partly paid: EMA shows {usd((o.get('paid_after_same') or 0) + (o.get('paid_after_other') or 0))} paid since {_refs(ns)}, less "
                    f"than half of what this should bring.{window}", ns)
    if back:
        return _taken_back_verdict(done, f, fx, rows, back, carcs, more, window)
    if S.paid_before_open(fx) or rule == "paid_before":
        ns = _decide_rows(rows, _mark(rows, "own_remit") + [r["n"] for r in rows if r["kind"] == "payment"
                                                            and (r["date"] or "") < (f.get("payment_date") or "")])
        return done(f"Check first: this line was paid before this denial {_refs(ns)}; the denial may be a duplicate or a second payer's answer.", ns)
    ns = _mark(rows, "own_remit")
    bal = story["balance"]
    open_ = bal.get("open_cents")
    head = "Unpaid" + nobody
    production = bal.get("basis") == "production"
    if production:
        ns += _mark(rows, "ar", limit=1)
    # (an answer with no reason code on file, or no row to point to: "answered the denial , and ..." said neither)
    priced = S._ev(f).get("priced") if f.get("signal") == "EMA_DENIED" else None      # (EMA's posting of a price and no payment: no refusal)
    answered = " ".join(x for x in (S.payer_words(f), f"answered {carcs}" if f.get("carc") else
                                    f"priced it at {usd(int(priced))} and paid nothing" if priced else
                                    "paid nothing for it and gave no reason" if ema_only.unpaid_how(f) else "refused it", _refs(ns)) if x)
    moved = answer_steps.moved_in_ema(f, fx) if production else ""
    if moved:
        # (the charge no longer stands on the refused claim, so "the line closed" would say the money is settled)
        return done(f"Unpaid: {answered}. {moved}.{money}{more}{window}", ns, "proven" if fx["r835"]["rows"] else "one_source")
    if production:
        shows = (f"EMA shows {usd(open_)} still open" if (open_ or 0) > 0 else
                 f"EMA shows the line closed{'' if money else ' with no payment on it'}" if (open_ or 0) == 0 else f"EMA shows a credit of {usd(-open_)}")
        return done(f"{head}: {answered}, and {shows}.{money}{more}{window}", ns,
                    "proven" if fx["r835"]["rows"] and (open_ or 0) > 0 else "one_source")
    return done(f"{head}: {answered}.{more}{window}", ns)


def _taken_back_verdict(done: Any, f: dict, fx: dict, rows: list[dict], back: dict, carcs: str, more: str, window: str) -> Any:
    """The refusing payer's own payment, taken back (the read of 24 Dec 2026): never "a duplicate or a second payer's answer"."""
    ns = _decide_rows(rows, _mark(rows, "own_remit") + [r["n"] for r in rows if r["source"] == "835" and (r["date"] or "")[:10] in (
        back["on"], back["back_on"])])
    return done(f"Paid, then taken back: {S.payer_words(f)} paid {f.get('procedure_code') or 'the claim'} {answer_steps.paid_when(back)}, "
                f"{answer_steps._back_whole(back)}{_in_brackets(carcs)} {_refs(ns)}.{more}{window}", ns, "proven")


def _cancelled_verdict(done: Any, f: dict, fx: dict, story: dict, rows: list[dict], window: str) -> Any:
    """A claim the practice cancelled with nothing in its place (remitwatch.cancelled): that, what became of the payer's money, and what EMA holds."""
    on = (cancelled.of(f) or {}).get("on")
    ns = _mark(rows, "own_remit") + [r["n"] for r in rows if r["source"] == "837" and (r["date"] or "")[:10] == on]
    gone, open_ = answer_steps._gone_since(f, fx), (story.get("balance") or {}).get("open_cents") or 0
    return done(f"Unpaid: {cancelled.words(f)}, and nothing was billed in its place {_refs(ns)}." + (f" {gone}." if gone else "")
                + (f" EMA still shows {usd(open_)} open." if open_ > 0 else "") + window, ns, "proven" if on else "one_source")


def _in_brackets(carcs: str) -> str:
    return "" if carcs == "the denial" else f" ({carcs})"          # (a claim whose own code is not on file: nothing to put in brackets)


def _priced_low(f: dict) -> bool:
    """A line listed as refused that the payer did price, below its usual price, with the difference as the item's amount: a contract price
    that ended or is not on its file (CO-147). Eleven such pages opened "Unpaid", beside a payment of $250 (29 Dec 2026)."""
    allowed, usual = f.get("allowed_cents") or 0, f.get("expected_cents") or 0
    return f.get("category") not in S.SHORT and 0 < allowed < usual and abs(usual - allowed - (f.get("shortfall_cents") or 0)) <= 2


def _ema_money_says(fx: dict) -> str:
    """Whose the insurance money EMA shows on an unpaid line is, as a sentence after the verdict's, or '' where it shows none. Twenty-one
    pages said "EMA shows the line closed with no payment on it" of a line EMA shows $80 on: the day's other line of the code, or what the
    insurer before it paid (29 Dec 2026)."""
    said = S.ema_money_words(fx)
    if said:
        return f" {said[:1].upper()}{said[1:]}."
    paid, came = S._ema_line_totals(fx)["ins_paid"], sum(max(0, int(p.get("cents") or 0)) for p in fx["ema"]["pays"])
    # (posted and taken off again, with no remittance that says why: a payment taken back, or an entry somebody corrected)
    return (f" EMA shows {usd(paid)} from insurance on it." if paid > 0 else
            f" EMA shows {usd(came)} from insurance on it, taken off again since." if came and not paid else "")


def _started_words(st: dict, conn: sqlite3.Connection | None = None, finding_id: str | None = None) -> str:
    """'Started by <who> on <date>' from a person-started state. Before the next analysis has written that basis, the
    item's newest Started in its history says who (ui-words: the name the person chose, else the sign-in), as the states
    write it after the analysis; "a person" only when the history has none."""
    b = str(st.get("state_basis") or "")
    if b.startswith("Started by"):
        return b.split(".", 1)[0]
    if conn is not None and finding_id:
        try:
            e = conn.execute("SELECT actor, at FROM finding_events WHERE finding_id=? AND kind='manual' AND to_status='in_progress' "
                             "ORDER BY at DESC, id DESC LIMIT 1", (finding_id,)).fetchone()
        except sqlite3.Error:
            e = None
        if e and e[0]:
            when = S._pday(e[1])            # the practice's day of the moment kept (a 9 PM Eastern start is that day's)
            return f"Started by {e[0]} on {day(when)}" if when else f"Started by {e[0]}"
    return "Started by a person"


def _secondary_sentence(fx: dict, story: dict, st: dict, today: str) -> tuple[str, list[int]]:
    """A second payer never billed: what the first payer paid and left, how EMA closed the share instead of billing the
    second payer, and the second payer's filing limit (never the words of a denial to appeal, M14)."""
    from . import second_payer
    f = fx["item"]
    rows = story["rows"]
    ev = S._ev(f)
    second = _second_name(fx)
    first = S.first_words(f)
    share = int(f.get("shortfall_cents") or 0)
    ns = _mark(rows, "own_remit", limit=1)
    wo_rows = [r for r in rows if r["source"] == "production" and r["kind"] == "adjustment"
               and not any(c["code"].split("-")[-1] in CONTRACTUAL for c in r["codes"])]
    how = ""
    if ev.get("ema_wrote_off_share") and wo_rows:
        w = wo_rows[-1]
        code = w["codes"][0]["code"] if w["codes"] else "an adjustment"
        how = f"; EMA wrote it off ({code}, {usd(w['amount_cents'])}) on {day(w['date'])} {_refs([w['n']])} instead of billing {second}"
        _decide_rows(rows, [w["n"]])
    elif ev.get("ema_wrote_off_share"):
        how = f"; EMA wrote it off instead of billing {second}"
    deadline = st.get("deadline")
    by = (f" Bill {second} by {day(deadline)} (its filing limit)." if deadline and deadline >= today else
          "" if (st.get("late_window") or {}).get("ended") else          # (the sentence opens with what is known of it: _late_words)
          (f" {_poss(second)} filing limit passed on {day(deadline)}." if deadline else ""))
    if ev.get("first_remittance") == "not on file":
        # known to EMA alone (detect.run_secondary_ema_alone): its postings are the proof, and nothing says whether the first
        # payer forwarded the claim
        ns = _mark(rows, "pay_no835", limit=1)
        refs, price = f" {_refs(ns)}" if ns else "", S.medicaid_price_words(ev, second)
        did = (f"by EMA's postings {first} {S.first_payer_left(f)}{refs}" if ev.get("wholly_on_patient") else
               f"EMA posted {_poss(first)} payment of {usd(f.get('paid_cents'))} on {day(f.get('payment_date'))}{refs}, which left "
               f"{'at most ' if ev.get('share_unknown') else ''}{usd(int(ev.get('share_left_cents') or share))}")
        told = second_payer.verdict_words(fx, st, S.second_payer_named(fx)[0])
        if told:
            # (the second payer has answered: before that payment, or with a $0 whose reason is still to be read)
            return f"No payment from {S.second_payer_named(fx)[0]} on file: {did}.{told}{f' {price}.' if price else ''}", ns
        return (f"Nothing from {second} on file: {did}. {_poss(first)} remittance is not on file, so whether it forwarded the claim to {second} "
                f"is not known.{by}{f' {price}.' if price else ''}", ns)
    did = f"{first} {S.first_payer_left(f, share=ev.get('share') if ev.get('share') in S.SHARE_NAMES.values() else None, of=True)}"
    price = S.medicaid_price_words(ev, second)
    price = f" {price}." if price else ""
    told, two = second_payer.verdict_words(fx, st, S.second_payer_named(fx)[0]), second_payer.two_named(ev)
    if told:
        second = S.second_payer_named(fx)[0]
    runs = second_payer.run_by(ev)
    whom = f"{runs}, its administrator" if runs else f"{second} itself"
    if told:
        # the state rests on what the files can or cannot show of the second payer (second_payer), said in place of a bill to send
        sent = f", and sent the claim on to {f'{two[0]} itself' if two else whom}" if ev.get("crossover") else ""
        return f"No payment from {second} on file: {did} {_refs(ns)}{sent}{how}.{told}{price}", ns
    if ev.get("crossover"):
        # the first payer sent the claim on itself: what is missing is the answer, never "not billed" beside a step that says
        # to ask for it
        by = (f" Ask {second} for it before {day(deadline)}, {second_payer.limit_of(ev)}." if deadline and deadline >= today else by)
        old = second_payer.answered_early(fx)
        early = f" {_poss(second)} answer of {day(old['on'])} came before that and does not settle it." if old else ""
        return f"No answer from {second}: {did} {_refs(ns)}, and sent the claim on to {whom}{how}.{early}{by}{price}", ns
    return f"Not billed to {second}: {did} {_refs(ns)}{how}.{by}{price}", ns


def _medicaid_basis(ev: dict, second: str) -> str | None:
    """What the amount of an item asking Medicaid for a service the first payer put wholly on the patient rests on: Medicaid's own
    usual price (less the first payer's payment, where it made one), or the whole share where its price is not on file. None for any
    other item."""
    if not S.medicaid_price_words(ev):
        return None
    less = ", less what the first payer paid," if ev.get("medicaid_less_paid") else ","
    return (f"what {second} usually allows for the service{less} at most {_share_basis(ev)}" if ev.get("medicaid_price_cents")
            else f"{_share_basis(ev)}; {_poss(second)} price for the code is not on file, so less may come")


def _share_basis(ev: dict) -> str:
    """What the share a second payer is asked for rests on: the first payer's remittance, or EMA's postings of it alone."""
    if ev.get("share_unknown"):
        return "the most the first payer's share can be: EMA's balance after its payment (its remittance is not on file)"
    return ("the share the first payer left, by EMA's postings (its remittance is not on file)" if ev.get("first_remittance") == "not on file" else
            "the share the first payer left (its 835)")


def _second_odds_step(ev: dict, second: str) -> list[str]:
    """What to expect of the second payer on a service the first payer put wholly on the patient (evidence second_odds,
    detect._snb_odds): its answer to this patient's last such bill, else its record; nothing to say where neither is on
    file (every second payer's record ranks the item, and says nothing of this one)."""
    odds = ev.get("second_odds")
    if not isinstance(odds, dict):
        return []
    share, on = ev.get("share") or "share", odds.get("last_on")
    if odds.get("last") == "nothing" and ev.get("second_payer_kind") == "medicaid":
        return [f"{second} paid nothing on this patient's bill of {day(on)}: read why before you send this one."]
    if odds.get("last"):
        return [{"paid": f"{second} paid this patient's share on the bill of {day(on)}: expect it to pay this one.",
                 "part": f"{second} paid part of this patient's share on the bill of {day(on)}.",
                 "nothing": f"{second} left the share to this patient on the bill of {day(on)}: expect the same answer, and the {share} to be "
                            "the patient's."}.get(str(odds["last"]), "")]
    if odds.get("level") == "payer":
        from .codes import shared_group         # (the record is the group's: of many companies, it is not this one's own)
        who = "Payers of its kind" if shared_group(ev.get("second_payer")) else ev.get("second_payer") or second
        return [f"{who} paid something on {int(odds['paid_n']):,} of the {int(odds['n']):,} bills like this one "
                f"{'they' if who.startswith('Payers') else 'it'} answered."]
    return []


def _second_name(fx: dict) -> str:
    """The second payer to bill: the item's, or EMA's own secondary payer when the item names a group of many insurers
    (a Medigap carrier, a Medicaid plan the group does not name), with the group it is one of where that says what it is (states.
    second_payer_named, which the list's words use too): "one of the Medicaid (other)" said nothing."""
    name, many = S.second_payer_named(fx)
    return f"{name} (one of the {many})" if many and not many.endswith("(other)") else name


def _gap(f: dict) -> int:
    """What a short payment's sentence calls "less": the price it is held to less what the payer allowed, both named in it; the item's own
    amount where the allowed one is not known."""
    allowed, usual = f.get("allowed_cents") or 0, f.get("expected_cents") or 0
    return usual - allowed if 0 < allowed < usual else f.get("shortfall_cents") or 0


def _takes_back(f: dict) -> dict | None:
    """What comes off the day's other procedures once a surgery the payer cut as the second one is paid in full, as detection counted it
    (evidence back_cents, same_day): {'cents', 'left', 'codes', 'unseen'}, or None. 'unseen': the other claim's answer is not on file."""
    ev = S._ev(f)
    back, gap = int(ev.get("back_cents") or 0), _gap(f)
    if not f.get("allowed_cents") or not 0 < back < gap:
        return None
    rows = [x for x in ev.get("same_day") or [] if isinstance(x, dict) and x.get("code")
            and (x.get("allowed_cents") is None or (x.get("due_cents") or 0) < x["allowed_cents"])]
    return {"cents": back, "left": gap - back, "codes": list(dict.fromkeys(str(x["code"]) for x in rows)),
            "unseen": any(x.get("allowed_cents") is None for x in rows)}


def _sum_words(f: dict, grp: str, gap: int | None = None) -> str:
    """Why a short payment counts less than the difference its sentence names, so that a biller can do the sum (29 Dec 2026: 35 pages read
    "$250.00 against its usual $500.00, $160.00 less"): the cut belongs on the day's cheaper procedure, where the payer can take money
    back; a Qualified Medicare Beneficiary is never billed for a share; or others paid part of it since. '' where the sum is plain."""
    left, short, out = _gap(f) if gap is None else gap, f.get("shortfall_cents") or 0, ""
    back = _takes_back(f)
    if back and short <= back["left"] + 2:
        many, left = len(back["codes"]) > 1, back["left"]
        what = f"the day's cheaper {refused_day._and(back['codes'])}" if back["codes"] else "the claim's cheaper procedure"
        out = f" With {f.get('procedure_code')} paid in full, {what} {'are the ones' if many else 'is the one'} to cut"
        out += (f". If {grp} paid {'them' if many else 'it'} in full too (its answer is not on file), it can take {usd(back['cents'])} back there, and at "
                f"least {usd(left)} is owed." if back["unseen"] else
                f", and {grp} can take {usd(back['cents'])} back there: {usd(left)} is owed in all.")
    if left - short <= 2:
        return out
    if S._ev(f).get(S.QMB_PART):
        return (out + f" The patient is a Qualified Medicare Beneficiary and cannot be billed for a share of it, so only {_poss(grp)} own part counts: "
                f"{usd(short)}.")
    return out + (f" With what others paid on the service since, {usd(short)} of that is still missing." if S._ev(f).get("rest_missing") else
                  f" {usd(short)} of that is still open.")


def _ema_parts(f: dict) -> dict | None:
    """What EMA shows the payer paid of a line it cut, and left to the patient: {'paid', 'patient'}, where the usual price less both is
    the item's amount (ema_checks.ema_denials' line_worth, line_paid_with, line_patient_part). None where it paid nothing or that is not
    how the amount was made."""
    ev = S._ev(f)
    worth, paid, patient = (sum(int(x or 0) for x in ev.get(k) or []) for k in ("line_worth", "line_paid_with", "line_patient_part"))
    return ({"paid": paid, "patient": patient} if f.get("signal") == "EMA_DENIED" and paid + patient > 0
            and abs(worth - paid - patient - (f.get("shortfall_cents") or 0)) <= 2 else None)


def _parts_words(got: dict) -> str:
    return " and ".join(x for x in (f"{usd(got['paid'])} paid" if got["paid"] else "", f"{usd(got['patient'])} left to the patient" if got["patient"] else "") if x)


def _not_paid_sentence(f: dict, fx: dict, grp: str, code: Any, billed: Any, ref: str) -> str | None:
    """A lowered visit's sentence where the payer allowed nothing, and a request for many services at once: neither has an allowed amount
    to set against a usual one ("allowed $0 for None against its usual ...", 29 Dec 2026). None for any other short payment."""
    ev, short = S._ev(f), f.get("shortfall_cents")
    if f.get("signal") == "OLD_FEE_SCHEDULE" and ev.get("year") and ev.get("previous_year"):
        n = int(ev.get("lines_open") or ev.get("lines") or 0)
        return (f"Paid at last year's prices: {grp} paid {n} service{'' if n == 1 else 's'} of {ev['year']} at its {ev['previous_year']} prices, "
                f"{usd(short)} less than its {ev['year']} prices bring.")
    if f.get("category") != "downcoding" or f.get("allowed_cents") or f.get("paid_cents"):
        return None
    why = _carcs(fx)
    why = "" if why == "the denial" else f" ({why})"
    whose = S.whose_price(f)
    if not f.get("line_key"):
        # what EMA itself shows of it, in place of the amount allowed: a biller finds both there
        got = _ema_parts(f)
        if got:
            return (f"Paid at a lower level: {grp} lowered {code}{why}. EMA shows {_parts_words(got)}, against {whose} {usd(f.get('expected_cents'))}: "
                    f"{usd(short)} less. Its remittance is not on file.")
        return (f"Not paid: {grp} refused {code} for its level{why}, by what EMA shows; its remittance is not on file. {whose[:1].upper()}{whose[1:]} price "
                f"for {code} is {usd(f.get('expected_cents'))}.{_sum_words(f, grp, f.get('expected_cents') or 0)}")
    said = (f"{billed} was billed, and {grp} answered it as {code} and paid nothing{ref}" if billed and billed != code else
            f"{grp} refused {code} for its level{why} and paid nothing{ref}")
    if any(m["kind"] == "first" for m in S.ema_money(fx)):
        # (asked for as the second payer: the share the first one left, never the service's price)
        return f"Not paid: {said}. {usd(short)} is asked for: {S.ema_money_words(fx)}."
    return (f"Not paid: {said}. {whose[:1].upper()}{whose[1:]} price for {billed or code} is {usd(f.get('expected_cents'))}."
            f"{_sum_words(f, grp, f.get('expected_cents') or 0)}")


def _short_sentence(conn: sqlite3.Connection, fx: dict, story: dict, st: dict, today: str) -> tuple[str, list[int], str, str | None]:
    """A short payment (an underpayment or a downcode): what the payer paid against what the line brings, how EMA booked
    the difference, and what may explain it."""
    f = fx["item"]
    rows = story["rows"]
    o = fx.get("outcome") or {}
    oc = o.get("outcome")
    grp = S.payer_words(f)
    code = f.get("procedure_code")
    billed = f.get("original_procedure_code") or f.get("billed_code")
    ns = _mark(rows, "own_remit")
    share = _on_patient(f)
    # paid $0, all of the allowed amount on the patient's cost share (build 1): allowed short, never "paid short" (the check of
    # 5 Dec, problem 12)
    on_them, less = (f", all of it on the patient's {_share_kinds(share)}", "less, and paid $0.") if share else ("", "less.")
    ref, gap, short = f" {_refs(ns)}" if ns else "", _gap(f), f.get("shortfall_cents")
    less += _sum_words(f, grp)          # (the two prices, their difference, and why less than that is counted: a sum a biller can do)
    unpaid = _not_paid_sentence(f, fx, grp, code, billed, ref)
    if f.get("signal") == part_cut.SIGNAL:
        # cut in part as bundled (the owner's decision of 22 Dec 2026): never worded like an ordinary short payment
        head = part_cut.head(f, usd, _refs(ns), _sum_words(f, grp)) + (f" All of what was allowed is on the patient's {_share_kinds(share)}." if share else "")
    elif unpaid:
        head = unpaid
    elif share and not S.units_short(f) and not S.physician_ask(f):
        head = (f"Allowed below its rate{on_them}: {grp} allowed {usd(f.get('allowed_cents'))} "
                f"for {code} against {S.whose_price(f)} {usd(f.get('expected_cents'))}{ref}, {usd(gap)} {less}")
    elif f.get("category") == "downcoding" and billed and billed != code:
        # both prices, as the sentence of any short payment gives them (it had set what was paid beside a difference counted from what was
        # allowed). Nothing paid: all of it stands on the patient's share, by the line's own reasons
        kinds = {k: sum(a or 0 for x in S.own_rows(fx) if x.get("status") != "22" for g, c, a in x.get("adj") or [] if g == "PR" and str(c) == n)
                 for n, k in (("1", "deductible"), ("2", "coinsurance"), ("3", "copay"))} if not f.get("paid_cents") else {}
        none = any(kinds.values())
        head = (f"{'Allowed' if none else 'Paid'} at a lower level{f', all of it on the patient{chr(39)}s {_share_kinds(kinds)}' if none else ''}: {billed} was "
                f"billed, and {grp} allowed {usd(f.get('allowed_cents'))} for {code} against {S.whose_price(f)} {usd(f.get('expected_cents'))} for "
                f"{billed}{ref}, {usd(gap)} less{', and paid $0' if none else ''}.{_sum_words(f, grp)}")
    elif S.units_short(f):
        # a line of several units: how many of them were allowed, and the price of one (never "17003 against its usual $60.00")
        u, most = S.units_short(f), S.units_most(f)
        usual = (f"against {S.whose_price(f)} {usd(f.get('expected_cents'))} ({usd(u['price'])} a unit{', up to the charge' if u['capped'] else ''}) "
                 f"{_refs(ns)}, {f'{usd(short)} still due after another payment.' if u['rest'] else f'{usd(gap)} {less}'}")
        lead = f"Allowed below its rate{on_them}" if share else "Paid short"
        head = (f"{lead}: {grp} priced the {u['billed']} units of {code} billed as {u['held']}, {usd(f.get('allowed_cents'))} {usual}" if u["held"] else
                f"{lead}: {grp} allowed {u['allowed']} of the {u['billed']} units of {code} billed, {usd(f.get('allowed_cents'))} {usual}"
                if u["allowed"] is not None else
                f"{lead}: {grp} allowed {usd(f.get('allowed_cents'))} for {u['billed']} units of {code} {usual}")
        head += f" {most[:1].upper()}{most[1:]}." if most else ""
    elif S.physician_ask(f):
        head = (f"{'Allowed' if share else 'Paid'} at the lower price for PAs and NPs{on_them}: {grp} allowed {usd(f.get('allowed_cents'))} "
                f"for {code}, and pays a physician {usd(f.get('expected_cents'))}{ref}, {usd(gap)} {less} "
                "Its remittance names no clinician; the claim as sent names a physician.")
    else:
        head = (f"Paid short: {grp} allowed {usd(f.get('allowed_cents'))} for {code} against {S.whose_price(f)} {usd(f.get('expected_cents'))}{ref}, "
                f"{usd(gap)} {less}")
    why = plan_price.why_short(S._ev(f), usd, day)          # (a default share of the charge, or a facility's price in the office)
    head += f" {why}" if why else ""
    head += fee_share.page_words(S._ev(f), code, grp, usd)
    if _priced_low(f) and _carcs(fx) != "the denial":
        head += f" {grp} gives {_carcs(fx)} as its reason."
    ema = ""
    reason = S._carcs_text(fx, posted=True)
    reason = "as a contractual adjustment" if reason == "the denial" else f"({reason})"
    if oc in ("auto_written_off", "written_off_at_posting", "contractual_at_posting", "written_off_while_pending"):
        en = _mark(rows, "adj_at_posting")
        ns += en
        ema = f" EMA wrote the difference off {reason} the day the remittance posted {_refs(en)}: nobody asked the payer about it."
    elif oc in ("written_off_later", "contractual_later"):
        en = _mark(rows, "adj_later")
        ns += en
        ema = f" A person wrote the difference off in EMA on {day(o.get('outcome_on'))} {_refs(en)}."
    chk = _short_check(conn, fx) if f.get("signal") != part_cut.SIGNAL else None      # (its own check is the note: part_cut)
    _lead, window = _verdict_window(f, st, today, st.get("route") or "rate", fx=fx)     # (what leads the line is said by its caller)
    if chk and chk["kind"] == "reduced":
        return (f"Check first: {chk['text']}. {head}{ema}", ns, "inferred", "a same-day procedure or the facility rate may explain the cut")
    if chk and chk["kind"] in ("top_cut", "cut_twice"):
        return (f"{head}{ema} {chk['text']}.{window}", ns, "one_source", None)
    return (f"{head}{ema}{window}", ns, "one_source", None)


def _cob_sentence(fx: dict, story: dict, st: dict, today: str, claimed: str = "") -> tuple[str, list[int], str, str | None]:
    """A coordination-of-benefits denial (CARC 22): the payer says another plan pays first; what it said before, what the
    patient paid, and whether EMA posted the payer's reversal. claimed: the new claim to another payer EMA's A/R shows
    (settled.new_claim_words), named when no rule holds the item."""
    f = fx["item"]
    rows = story["rows"]
    grp = S.payer_words(f)
    ns = _mark(rows, "own_remit")
    own_n = min(ns) if ns else 10 ** 9
    # the payer's own earlier answers it took back, each with its reversal (another payer's, or the other plan's, are not its own)
    at = {t[5:]: r for r in rows if r["source"] == "835" for t in r["tags"] if t.startswith("r835:")}
    back = [(at[x["line_key"] or x["claim_key"]], at[x["reversed_by"]]) for x in fx["r835"]["rows"]
            if x.get("reversed_by") in at and (x["line_key"] or x["claim_key"]) in at and S._same_payer(S.row_group(x)[0], f.get("payer_group"))]
    back = max((p for p in back if p[0]["n"] < own_n), key=lambda p: p[1]["n"], default=None)
    pat = sum(r["amount_cents"] or 0 for r in rows if "patient" in r["tags"] and r.get("counted", True) and r["kind"] == "patient_payment")
    tot = S._ema_line_totals(fx)
    parts = [f"Coordination of benefits: {grp} says another plan pays first ({_carcs(fx)}) {_refs(ns)}."]
    if back:
        rn = _decide_rows(rows, [back[1]["n"], back[0]["n"]])
        ns += rn
        parts.append(f"It had answered on {day(back[0]['date'])} and reversed that answer on {day(back[1]['date'])} {_refs(rn)}.")
    if pat:
        parts.append(f"The patient has paid {usd(pat)} on this line.")
    if back and tot["n"] and tot["balance"] <= 0:
        parts.append("EMA never posted the reversal, so it still shows the line settled.")
    if claimed:
        parts.append(f"{claimed}.")
    got = _cob_first(f, fx)
    parts.append((f"The claim it refused already carried {_poss(got['first'])} answer, so ask it which plan it holds; this is not an appeal."
                  if got and _cob_file(f, fx, got["first"])[1] else
                  f"{got['first']} {'paid' if got['paid'] else 'answered'} first, so send the claim as second with its remittance; this is not an appeal." if got else
                  "This is a task to find the plan that pays first, not an appeal.") + _window(st.get("deadline"), today, st.get("legal_deadline"),
                                                                                             "cob", basis=st.get("deadline_basis")))
    return " ".join(parts), ns, "one_source", None


def _usual_time(conn: sqlite3.Connection, f: dict, days: int, after_send: bool) -> str:
    """How long an answer takes, in words: the payer's own time only where it is measured ("Blue Cross answers 95% of claims within 45 days" stood
    on pages where nobody had measured it: 1 Jan 2027). Told after a send, by the claim files' measure where there is one (S.own_answer_days)."""
    from . import ema_checks as ec
    group = f.get("payer_group")
    own = S.own_answer_days(conn, group) if after_send else None
    if own:
        known = own <= days
    else:
        charged = None if after_send else S._ev(f).get("turnaround_days")       # (EMA's pass counts from the charge, and the item keeps what it read)
        known = (ec.time_known(conn, group, "charge_p95" if charged else "svc_p95")
                 or (charged or ec.DEFAULT_TURNAROUND) != ec.DEFAULT_TURNAROUND)
    return ec.turnaround_text(group, days, known)


def _turnaround(conn: sqlite3.Connection, group: str | None) -> int:
    """The payer group's 95th-percentile answer time from the date of service (ema_checks.turnaround)."""
    try:
        from . import ema_checks as ec
        return ec.turnaround_days(conn, group, "svc_p95")
    except Exception:       # noqa: BLE001  (no EMA tables or meta on this copy)
        return S.response_days(conn, group)


# another item is told of only while a biller can find it on a list: never one that expired, was settled or let go, cannot be
# checked, or waits under another item (once.listed_once). The read of the list of 24 Dec 2026: "Listed twice" sent the biller
# to look for items no list showed
ON_A_LIST = ("(COALESCE(work_state, '') IN ('', 'work_now') OR (work_state = 'waiting' AND COALESCE(state_rule, '') <> 'listed_under'))")


def _duplicates(conn: sqlite3.Connection, f: dict) -> tuple[list[dict], list[dict]]:
    """The other items on a list for the same bill, date and code: (those of the same service, which is then listed more than once;
    those of the claim's other refused lines of the code, each a service of its own: _other_line). A short payment and the part of
    it the payer took back since are two sums (evidence taken_part: detect._emit_taken_in_part), neither listed twice."""
    if not f.get("patient_control_number") or not f.get("procedure_code") or not f.get("service_date") or not S._table(conn, "findings"):
        return [], []
    b = S.bill_of(f["patient_control_number"])
    sums = {(bool(S._ev(f).get("taken_part")), f.get("category") in ("underpayment", "downcoding"))}
    out = []
    for x in _found(conn.execute(
            f"""SELECT * FROM findings WHERE patient_control_number >= ? AND patient_control_number < ? AND service_date = ? AND procedure_code = ?
                  AND finding_id <> ? AND COALESCE(stale, 0) = 0 AND status IN ('open','in_progress','appealed') AND {ON_A_LIST}""",
            (b, b + "~", f["service_date"], f["procedure_code"], f["finding_id"]))):
        part = x["signal"] == "TAKEBACK" and S._ev(x).get("taken_part") is True
        if S.bill_of(x["patient_control_number"]) == b and sums | {(part, x["category"] in ("underpayment", "downcoding"))} != {(True, False), (False, True)}:
            out.append({**{k: x[k] for k in ("finding_id", "signal", "payment_date", "category", "line_key", "claim_key", "patient_control_number",
                                             "modifiers")}, "work_state": x.get("work_state") or "", "problem": _problem(x)})
    out.sort(key=lambda d: (d.get("payment_date") or "", d["finding_id"]))
    lines = [d for d in out if _other_line(conn, f, d, len(out) + 1)]
    # one already sent or being worked is not worked with this one again
    return [d for d in out if d not in lines], [d for d in lines if d["work_state"] != "waiting"]


REFUSED = ("denial", "bundling")


def _sides(mods: Any) -> set[str]:
    return {"LT", "RT"} & {m.strip().upper() for m in str(mods or "").split(",")}


def _other_line(conn: sqlite3.Connection, f: dict, d: dict, items: int) -> bool:
    """Whether item `d` is another refused line of `f`'s claim, never the same service again: the payer refused both on one answer, or
    one is the left side and the other the right, or the claim as sent billed the code on as many lines as there are items (`items`,
    this one with the others) and paid lines."""
    if f.get("category") not in REFUSED or d.get("category") not in REFUSED or not f.get("line_key") or not d.get("line_key") \
            or f["line_key"] == d["line_key"]:
        return False
    if f.get("claim_key") and f["claim_key"] == d.get("claim_key"):
        return True
    if f["patient_control_number"] != d["patient_control_number"]:
        return False
    if _sides(f.get("modifiers")) and _sides(d.get("modifiers")) and not _sides(f.get("modifiers")) & _sides(d.get("modifiers")):
        return True
    if not S._table(conn, "lines_837") or not S._table(conn, "lines"):
        return False
    key = (f["patient_control_number"], f["service_date"], f["procedure_code"])
    billed = max((n for (n,) in conn.execute("""SELECT COUNT(*) FROM lines_837 WHERE patient_control_number = ? AND service_date = ?
                                                  AND procedure_code = ? GROUP BY claim_837_key""", key)), default=0)
    paid = conn.execute("""SELECT COUNT(*) FROM lines l JOIN claims c ON c.claim_key = l.claim_key WHERE c.patient_control_number = ?
                             AND l.service_date = ? AND l.procedure_code = ? AND c.claim_status_code IN ('1', '19')
                             AND COALESCE(l.allowed_cents, 0) + COALESCE(l.paid_cents, 0) > 0""", key).fetchone()[0]
    return billed >= items + paid


def _refused_lines_words(f: dict, lines: list[dict], route: str) -> str:
    """' One of 2 refused lines of this claim for 69100 (69100-RT and 69100-LT): appeal them together.'"""
    code = f.get("procedure_code")
    named = [code + "".join("-" + ",".join(m.strip() for m in str(x.get("modifiers") or "").split(",") if m.strip()) if x.get("modifiers") else "")
             for x in [f] + lines]
    which = f" ({', '.join(named[:-1])} and {named[-1]})" if len(set(named)) > 1 else ""
    how = {"appeal": "appeal them together", "corrected": "correct them together"}.get(route, "work them together")
    return f" One of {len(lines) + 1} refused lines of this claim for {code}{which}: {how}."


def _problem(x: dict) -> str:
    """An item's problem in words, as the lists name it: by its payer's own answer where the signal's label says another thing (a reason
    that only asks for a paper is no "denied as not medically necessary", 30 Dec 2026)."""
    from .insights import what_happened
    return what_happened(x) or str(x.get("signal") or "").replace("_", " ").lower()


def _found(cur: sqlite3.Cursor) -> list[dict]:
    names = [d[0] for d in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def _duplicate_words(dup: list[dict]) -> str:
    """The other open items for the same service, each by its problem and the day of the answer it stands on: what a biller can
    find it by on the claim. They were named by their ids, 24 letters and digits no page shows and no search finds (the release
    review of 22 Dec 2026)."""
    named = [f'"{d["problem"]}"' + (f" (the answer of {day(d['payment_date'])})" if d.get("payment_date") else "") for d in dup[:6]]
    named += [f"{len(dup) - 6} more"] if len(dup) > 6 else []
    return named[0] if len(named) == 1 else ", ".join(named[:-1]) + " and " + named[-1]


def _siblings(conn: sqlite3.Connection, f: dict) -> list[dict]:
    """Other open items of the same visit (the bill's other codes on the date of service), to work together."""
    if not f.get("patient_control_number") or not f.get("service_date") or not S._table(conn, "findings"):
        return []
    b = S.bill_of(f["patient_control_number"])
    out = []
    for x in _found(conn.execute(
            """SELECT * FROM findings WHERE patient_control_number >= ? AND patient_control_number < ? AND service_date = ? AND finding_id <> ?
                 AND COALESCE(procedure_code, '') <> ? AND COALESCE(stale, 0) = 0 AND status IN ('open','in_progress','appealed')
                 AND """ + ON_A_LIST,
            (b, b + "~", f["service_date"], f["finding_id"], f.get("procedure_code") or ""))):
        if S.bill_of(x["patient_control_number"]) == b:
            # (no payer's day runs on what the patient owes, nor on what already waits for the payer's answer: nobody works that again)
            theirs, waits = x.get("state_rule") in S.BILL_PATIENT_RULES, x.get("work_state") == "waiting"
            other = x["payer_group"] not in (None, "", "Patient", f.get("payer_group")) and f.get("payer_group") and S.payer_words(x) != S.payer_words(f)
            out.append({"finding_id": x["finding_id"], "signal": x["signal"], "code": x["procedure_code"], "carc": x["carc"], "cents": x["shortfall_cents"],
                        "problem": _problem(x), "deadline": None if theirs or waits else x["appeal_deadline"],
                        **({"payer": S.payer_words(x)} if other and not theirs else {}),
                        **({"bill": True} if theirs else {}), **({"waits": True} if waits else {})})
    return sorted(out, key=lambda d: (d.get("deadline") or "9999", d["finding_id"]))[:8]


def _sibling_words(sib: list[dict]) -> str:
    """The visit's other open items in words, repeats of one code folded: '17003 x3 (denied: too many units or too often,
    $270.00, due Jun 1, 2026)'."""
    by: dict[tuple, list] = {}
    for s_ in sib:
        by.setdefault((s_["code"] or "the claim", s_["problem"], bool(s_.get("bill")), bool(s_.get("waits")), s_.get("payer")), []).append(s_)
    out = []
    for (code, problem, theirs, waits, payer), group in by.items():
        label = "to bill to the patient" if theirs else problem
        label = label if label.startswith("Medicare") else label[:1].lower() + label[1:]
        cents = sum(g["cents"] or 0 for g in group)
        due = min((g["deadline"] for g in group if g.get("deadline")), default=None)
        out.append(f"{code}" + (f" x{len(group)}" if len(group) > 1 else "") + (f" for {payer}" if payer and not label.startswith("Medicare") else "") + f" ({label}, {usd(cents)}"
                   + (f", due {day(due)}" if due else ", already waiting for the payer's answer" if waits else "") + ")")
    return "; ".join(out)


def item_verdict(conn: sqlite3.Connection, finding_id: str, *, ledger: Any = None, today: str | None = None) -> dict:
    """The item's state as plain sentences naming the decisive story rows, with the strength of the proof:
    {'state', 'sentence', 'rows', 'strength', 'rule', 'label', 'follow_up_on', 'state_basis', 'stored'}."""
    return explain(conn, finding_id, ledger=ledger, today=today)["verdict"]


# ----------------------------------------------------------------------------------------------------- the next step
def _mac_portal(f: dict) -> str:
    """The Medicare contractor's portal by name where the payer group says which contractor it is (CGS: myCGS; WPS: the WPS
    portal), else the contractor's portal."""
    grp = f.get("payer_group") or ""
    if re.search(r"^Medicare KY|CGS", grp):
        return "myCGS"
    if re.search(r"^Medicare IN|WPS", grp):
        return "the WPS portal"
    return "the contractor's portal"


def _fax_number(conn: sqlite3.Connection, f: dict) -> tuple[bool, str]:
    """Whether a confirmed fax number for the payer's appeals is on file (a send then goes there, preview first). Medicare's
    contractors take no faxed redeterminations (CGS's job aid), so a Medicare appeal is never faxed from here."""
    if f.get("payer_kind") == "medicare":
        return False, (f"Medicare's contractor takes redeterminations through {_mac_portal(f)} or by mail, not by fax: file it there.")
    try:
        from . import fax
        nb = fax.number_for(conn, f.get("payer_group"), f.get("payer_kind"), 1)
        if fax.shared_group(f.get("payer_group")):
            return False, fax.shared_why(f.get("payer_group"))
        if nb.get("number") and nb.get("auto_ok", 1):
            return True, f"Fax to {f.get('payer_group')} appeals at the confirmed number ending {nb['number'][-4:]}, preview first."
        if nb.get("number"):
            return False, f"{_poss(f.get('payer_group'))} appeal fax number was changed and nobody has confirmed it: confirm it on the Faxes page."
        return False, ""
    except Exception:       # noqa: BLE001  (no fax tables on this copy)
        return False, ""


# Where a first-level dispute goes, by payer group (docs/RESEARCH_DOMAIN.md: Anthem and Aetna disputes on Availity,
# Cigna's reconsideration on CignaforHCP or its secure fax, UnitedHealthcare's on UHCprovider.com, CGS's redeterminations
# on myCGS and never by fax). First match wins; the pattern is on the payer group's name.
APPEAL_CHANNELS = [
    (r"^Medicare KY|CGS", "medicare", "File a redetermination on myCGS (CGS takes no faxed redeterminations), attaching the packet's PDF."),
    (r"^Medicare IN|WPS", "medicare", "File a redetermination on the WPS portal (or by mail), attaching the packet's PDF; Medicare takes no "
                                     "faxed redeterminations."),
    (r"^Medicare|^Railroad", "medicare", "File a redetermination on the Medicare contractor's portal (or by mail), attaching the packet's PDF."),
    (r"^Anthem", None, "File it on Availity as a Claim Payment Dispute (Claims & Payments > Disputes), attaching the packet's PDF."),
    (r"^Humana", None, "File it on Availity (Dispute Claim), attaching the packet's PDF."),
    (r"^Aetna", None, "File it on Availity (Disputes & Appeals), attaching the packet's PDF."),
    (r"^UMR\b", None, "File it on umr.com, attaching the packet's PDF."),
    (r"^(UnitedHealthcare|UHC)", None, "File a claim reconsideration on UHCprovider.com, attaching the packet's PDF."),
    (r"^Cigna", None, "File it on CignaforHCP (Claims > Search Claims > Start a reconsideration), or fax it to the confirmed number."),
]


def _appeal_channel(f: dict) -> str:
    """Where the payer takes a first-level dispute, in one step (M15)."""
    grp, kind = f.get("payer_group") or "", f.get("payer_kind")
    from .codes import appeal_rule, rule_facts
    # a rule that names its route speaks for the item's own facts (its plan and its reason): an Anthem clinical denial goes
    # as a clinical appeal, not a Claim Payment Dispute (catch-up review D)
    r = appeal_rule(f.get("payer_group"), kind, **rule_facts(f))
    if r.get("channel"):
        return r["channel"]
    for rx, k, words in APPEAL_CHANNELS:
        if re.search(rx, grp) and (k is None or k == kind):
            return words
    return (f"Send it the way {_poss(S.payer_words(f))} provider manual says (its portal first); add its appeal fax number on the Faxes "
            "page to fax it from here.")


def _note_on_file(conn: sqlite3.Connection, f: dict) -> bool:
    try:
        if S._table(conn, "appeal_packets") and conn.execute("SELECT 1 FROM appeal_packets WHERE finding_id=? AND note_sha256 IS NOT NULL LIMIT 1",
                                                            (f["finding_id"],)).fetchone():
            return True
        if S._table(conn, "uploaded_notes") and f.get("patient_control_number"):
            return conn.execute("SELECT 1 FROM uploaded_notes WHERE status='matched' AND service_date=? AND claims LIKE ? LIMIT 1",
                                (f.get("service_date"), f"%{f['patient_control_number']}%")).fetchone() is not None
    except sqlite3.Error:
        return False
    return False


def _modmed_configured() -> bool:
    try:
        from . import modmed
        return modmed.Settings.from_env().configured()
    except Exception:       # noqa: BLE001
        return False


def _claim_url(conn: sqlite3.Connection, fx: dict) -> str | None:
    try:
        from . import ema_reports as er
        tpl = er.claim_url_template(conn)
    except Exception:       # noqa: BLE001
        tpl = None
    links = list(fx["ema"]["links"]) or ([fx["item"]["ema_link"]] if fx["item"].get("ema_link") else [])
    if not tpl or not links or "{claim}" not in tpl:
        return None
    n = str(links[0]).strip()
    # the template's placeholder is {claim} (ema_reports.claim_url_template); only an EMA claim number of 6 to 12 digits
    return tpl.replace("{claim}", n) if re.fullmatch(r"\d{6,12}", n) else None


def _payer_claim_number(fx: dict) -> str | None:
    own = S.own_rows(fx)
    for x in reversed(own):
        if x.get("pccn"):
            return x["pccn"]
    return None


def _same_day(conn: sqlite3.Connection, f: dict) -> list[str]:
    ev = S._ev(f)
    return [c for c in (ev.get("same_day_codes") or []) if c]


def _rarc_words(rarc: str | None) -> str:
    r = str(rarc or "")
    if not r:
        return ""
    return "; ".join(f"{x.strip()} ({_meaning(x.strip())})" if _meaning(x.strip()) else x.strip() for x in r.split(",") if x.strip())


# what a missing-information remark says the claim went out without: the one table a late dispute reads too (appeals.SUPPLY_RARCS)
_DIAGNOSIS_RARCS = dict(SUPPLY_RARCS)["diagnosis"]
_REFERRER_RARCS = dict(SUPPLY_RARCS)["referrer"]
_TAXONOMY_RARCS = dict(SUPPLY_RARCS)["taxonomy"]


def _global_days(code: Any) -> int | None:
    try:
        from .codes import GLOBAL_DAYS
        return GLOBAL_DAYS.get(str(code or ""))
    except Exception:       # noqa: BLE001
        return None


AS_CODES_SAY = "Correct the claim as the reason and remark codes say"        # (what a reason with no fix of its own is told)
IN_FULL = "The argument, in full: "                                         # (a step: the first line holds its first sentence)
POLICY_STEP = "If the owner accepts these write-offs as policy"              # (a step for the owner, about the pattern, not the item)


def _corrected_change(f: dict, fx: dict, tail: bool = True) -> str:
    """The exact change a corrected claim makes, by signal, reason and remark. tail=False: the change alone with its
    conditions, without how a corrected claim is sent (the step that checks an agreement's own limit first, and Medicare's
    new claim, name it so)."""
    if part_cut.fix_words(f):
        return part_cut.fix_words(f)        # the modifier goes on the claim that lacked it, which can be another claim's line
    if twin_lines.of(f):
        return twin_lines.fix_words(f)
    around = followup.visit_fix(f) or ("Add " + followup.sister_words(f) if followup.sister(f) else "")
    if around:
        # the modifiers the patient's other surgeries ask for (followup), or the one a paid line of the claim carries
        pccn_ = _payer_claim_number(fx) if tail else None
        let = surgery_package.let_go(f) or (("if the note shows none of these, let it go" if followup.visit_of(f).get("lacks") else "") if
                                            followup.visit_of(f) else "if it was part of that surgery's own care, let it go")
        return around + ((f"; resubmit as a corrected claim, frequency 7, with the original claim number {pccn_}" if pccn_ else
                          "; resubmit as a corrected claim, frequency 7, with the payer's original claim number") if tail else "") + (
            f"; {let}" if let else "")
    code = f.get("procedure_code") or "the line"
    sig = f.get("signal") or ""
    rarcs = {x.strip() for x in str(f.get("rarc") or "").split(",") if x.strip()}
    mods = str(f.get("modifiers") or "")
    pccn = _payer_claim_number(fx)
    tail_ = (f"; resubmit as a corrected claim, frequency 7, with the original claim number {pccn}" if pccn else
             "; resubmit as a corrected claim, frequency 7, with the payer's original claim number")
    if not tail:
        # only how a corrected claim is sent goes: every condition after it stays (the release review's story_export-4: "if
        # the claim already did, a corrected claim changes nothing: let it go" went with the sending words, so the step had
        # the biller send a claim identical to the one the payer answered)
        full = _corrected_change(f, fx)
        for cut in (tail_, "; repeat every other line unchanged", "; repeat every line unchanged"):
            full = full.replace(cut, "")
        return full
    named = surgery_package.late_change(f)
    if named:
        return f"Read the visit note of {day(f.get('service_date'))}. {named}{tail_}; if not, a corrected claim changes nothing: let it go"
    same = _same_day(None, f)
    minor = bool(same) and all((_global_days(c) or 0) in (0, 10) for c in same)
    if sig == "EM_BUNDLED_NO_MODIFIER":
        from . import stakes
        post = stakes.postop_step(f)            # guard JLM (K9): a post-op visit takes 24, and only for an unrelated problem
        if post:
            return f"{post}{tail_}; if it does not, let it go"
        return f"Add modifier 25 to {code} (when the note shows a separate problem){tail_}"
    if sig == "EM_BUNDLED_MOD57_MINOR" or (sig == "DENIED_MISSING_MODIFIER" and "57" in mods and minor):
        return (f"Change modifier 57 to 25 on {code} when the note shows a separate evaluation: the same-day procedures "
                f"({', '.join(same)}) have a 0- or 10-day global period, so 57 does not apply{tail_}; repeat every other line unchanged")
    g79 = S._ev(f).get("global_79")
    if sig == "DENIED_MISSING_MODIFIER" and isinstance(g79, dict) and g79.get("code"):
        # denied inside another surgery's global period without the 79 a paid line of the claim carries (detect.global_79_twin)
        said = _carcs(fx) + (f" with {g79['remark']}" if g79.get("remark") else "")
        staged, ret = _staged_words(f)
        return (f"Add modifier 79 to {code}, as {g79['code']}-79 on the same claim, which {S.payer_words(f)} paid: "
                f"{code} was denied as inside another surgery's global period ({said}), and 79 says it was unrelated to that "
                f"surgery; if the note shows {code} was {staged}, add modifier 58 instead, or {ret}{tail_}; if the note shows {code} "
                "was part of that surgery's own care, let it go")
    if sig == "DENIED_MISSING_MODIFIER" and S.paid_as_billed(f):
        # past its window to dispute, inside a later corrected-claim limit: a corrected claim changes only the claim
        return (f"{S.payer_words(f, 'The payer')} paid its other lines denied this way as billed, but its window to dispute has "
                f"closed, and a corrected claim can change only the claim. If the note shows the modifier on {code} was wrong, correct "
                f"it{tail_}; if it was right, let it go")
    if answer_steps.names_a_modifier(f) and sig in ("DENIED_MISSING_MODIFIER", "DENIED_CODING"):
        return f"{answer_steps.fix_words(f, fx)}{tail_}"
    if sig == "DENIED_MISSING_MODIFIER":
        return f"{answer_steps._cap(answer_steps.likely_modifier(f, fx)[0])}{tail_}"
    if sig == "DENIED_CODING":
        if str(f.get("carc")) == "5" or "M77" in rarcs:
            return f"Fix the place of service on the claim of {code} (compare it with a claim of the same code this payer paid){tail_}"
        if "79" in mods:
            return (f"Check modifier 79 on {code}: a repair or closure of the same wound in the post-op period takes 58, an unrelated one keeps 79, "
                    f"a complication of the same surgery is in its global period{tail_}")
        return f"Correct the code or modifier combination on {code} ({_reason_words(fx)}){tail_}"
    if sig == "DENIED_MISSING_INFO":
        said = [answer_steps.DIAGNOSIS_WORDS[c] + f" ({c})" for c in answer_steps.diagnosis_remarks(f)]
        if said:
            first = ", listed first" if "MA63" in rarcs else ""
            return (f"Correct the diagnosis on {code} from the visit note{first}: {S.payer_words(f)} says {' and '.join(said)}"
                    f"{tail_}; repeat every line unchanged")
        if rarcs & answer_steps.DOCUMENT_RARCS or str(f.get("carc")) in PAPER_CARCS:
            return f"Send the records the remark asks for ({_rarc_words(f.get('rarc'))}) with the claim of {code}"
        # what the remark asks for, in plain words: nobody should have to look a code up (answer_steps.asked)
        if answer_steps.fix_words(f, fx):
            return f"{answer_steps.fix_words(f, fx)}{tail_}"
        return f"Supply what the remark asks for ({_rarc_words(f.get('rarc')) or 'see the remittance'}){tail_}"
    # an appeal's denial a corrected claim can also fix (detect.CORRECTABLE_APPEAL_SIGNALS), worked by a corrected claim once only
    # its payer's corrected-claim limit is open (states.legal_route): only what the claim can change, else let it go
    seen = day(f.get("service_date"))
    if sig in ("EM_BUNDLED_MOD24", "EM_BUNDLED_MOD25", "EM_BUNDLED_MOD57_MAJOR") and mods and not surgery_package.leads(f):
        # a modifier the surgeries around the day call for and the visit did not carry: what a corrected claim can add
        lacks = surgery_days.lacking(f, surgery_days._around(f, fx))
        if lacks:
            them = "them" if len(lacks) > 1 else "it"
            return (f"Read the visit note of {seen}. If it shows {surgery_days._tests(lacks)}, add {surgery_days._and(x['mod'] for x in lacks)} to {code}: the claim "
                    f"went out without {them}{tail_}; if not, a corrected claim changes nothing: let it go")
    if sig == "EM_BUNDLED_MOD24":
        return (f"Read the visit note of {seen}. If the visit was the earlier surgery's wound check or suture removal, let it go: post-op care "
                f"is part of the surgery's payment (billed as 99024). If it treated a problem unrelated to that surgery and the claim did "
                f"not point that problem's own diagnosis to {code}-24, point it there{tail_}; if the claim already did, a corrected claim "
                "changes nothing: let it go")
    if sig == "EM_BUNDLED_MOD25":
        return (f"Read the visit note of {seen}. If it shows a significant, separate problem beyond the procedure's own evaluation and the "
                f"claim did not point that problem's own diagnosis to {code}-25, point it there{tail_}; if not, or if the claim already did, "
                "a corrected claim changes nothing: let it go")
    if sig == "EM_BUNDLED_MOD57_MAJOR":
        return (f"Read the visit note of {seen}. If it records the decision for the major surgery and the claim did not point the "
                f"surgery's diagnosis to {code}-57, point it there{tail_}; if not, or if the claim already did, a corrected claim changes "
                "nothing: let it go")
    if sig == "PROCEDURE_BUNDLED":
        marks = {m.strip().upper() for m in mods.split(",") if m.strip()}
        said = _global_period_remarks(f)
        if said:
            # inside another surgery's global period (N525, or M144 after an earlier surgery on file): the modifier 79 question,
            # as the appeal argues it (_appeal_needs), never XS or 59, which the payer denies again (review of 11 Dec 2026)
            if "79" in marks:
                # 79 may be the claim's error: a staged or more extensive procedure takes 58 in its place (_staged_words)
                staged, ret = _staged_words(f, "the earlier surgery whose global period it fell in")
                return (f"{code} already carries modifier 79, so a corrected claim can change only that modifier or the diagnosis "
                        f"pointed to it. If the note shows {code} was {staged}, put 58 in place of 79{_put_back(f, fx, '58')}, or {ret}; if it shows a problem "
                        f"unrelated to that surgery whose own diagnosis the claim did not point to {code}, point it there{tail_}; if it "
                        "was part of that surgery's own care, let it go")
            from . import appeals
            held = appeals.global_modifier(f)
            if held in ("58", "78"):
                # billed with 58 or 78, as the appeal argued it (_appeal_needs): only the modifier can change, to 79 only where
                # the note shows the line was unrelated; as billed, a corrected claim changes nothing (review 3 of 13 Dec 2026)
                other = "78" if held == "58" else "58"
                swap = (f"put 78 in place of 58, where {S.payer_words(f)} pays that" if held == "58" else
                        "put 58 in place of 78")
                return (f"{code} already carries modifier {held}, so a corrected claim can change only that modifier or the diagnosis "
                        f"pointed to it. If the note shows {code} was unrelated to that surgery, put 79 in place of {held}{_put_back(f, fx, '79')}; if it shows "
                        f"{code} was {appeals.HELD_WORDS[other]}, {swap}{tail_}; if it shows {code} was {appeals.HELD_WORDS[held]}, as "
                        "billed, or part of that surgery's own care, a corrected claim changes nothing: let it go")
            swap = sorted(marks & {"59", "XE", "XP", "XS", "XU"})
            mod = f"replace {' and '.join(swap)} on it with 79" if swap else "add modifier 79 to it (not 59 or XS)"
            mod58 = f"replace {' and '.join(swap)} on it with 58" if swap else "add modifier 58 to it"
            staged, ret = _staged_words(f)
            return (f"CO-97 with {' and '.join(said)} puts {code} inside another surgery's global period. If the note shows {code} was "
                    f"unrelated to that surgery, {mod}; if it was {staged}, {mod58} instead, or {ret}{tail_}; if it was part of that "
                    "surgery's own care, let it go")
        have = sorted(marks & {"XE", "XP", "XS", "XU"})
        if have:
            return (f"{code} already carries modifier {have[0]}: a corrected claim can change only the diagnosis pointed to it. If the note "
                    f"shows a separate lesion or site whose own diagnosis the claim did not point to {code}, point it there{tail_}; if not, "
                    "let it go")
        mod = "change modifier 59 on it to XS (a separate structure)" if "59" in marks else "add modifier XS (or 59) to it"
        return (f"If the note shows {code} was done on a separate lesion or site, {mod}, with that site's own diagnosis pointed to it"
                f"{tail_}; if it was the same lesion or site, let it go")
    if sig in ("ADDON_BUNDLED", "DENIED_MISSING_PRIMARY"):
        from .codes import ADD_ON_PRIMARIES
        mains = ADD_ON_PRIMARIES.get(code)
        main = f"its main procedure ({_codes_words(mains)})" if mains else "the main procedure it goes with"
        from . import appeals
        inside = sig == "ADDON_BUNDLED" and bool(_global_period_remarks(f))
        held = appeals.global_modifier(f) if inside else None
        # an add-on billed with 58 or 78 inside an earlier surgery's global period goes as billed, 79 in its place only where
        # the note shows the procedures were unrelated to that surgery (review 3 of 13 Dec 2026)
        how = (f"modifier {held} on both, as billed, where the note shows they were "
               f"{appeals.HELD_WORDS[held].replace('that surgery', 'the earlier surgery whose global period this date falls in')}; 79 "
               "in its place only where the note shows they were unrelated to that surgery" if held in ("58", "78") else
               "modifier 79 on both, where the note shows they were unrelated to the earlier surgery whose global period this date "
               "falls in; not 59 or XS" if inside else
               "a modifier such as XS for a separate lesion")
        return (f"Send {code} again with {main} on the same claim, the main procedure listed first and corrected as its own denial "
                f"needs ({how}){tail_}; if the main procedure was not done, let it go")
    if sig == "DENIED_PROVIDER":
        return (f"Once the clinician's enrollment with {S.payer_words(f)} covers the date of service, send the claim again "
                f"with the rendering clinician as enrolled{tail_}")
    if sig == "REJECTED_PRE_PAYER":
        return ("Open the claim in EMA and read the rejection message (claim history or the clearinghouse report); fix the field it names and "
                "send it again as a new claim (frequency 1): a rejected claim never reached the payer")
    if sig == "NOT_SENT":
        return "Send the claim from EMA (or fix what holds it in the batch) as a new claim (frequency 1)"
    return f"{AS_CODES_SAY} ({_reason_words(fx)}){tail_}"


def _beside_codes(f: dict, fx: dict) -> list[str]:
    """The other codes the payer answered on the item's bill for its date of service (its standing answers), else the
    same-day codes detection kept with the item."""
    svc, code = str(f.get("service_date") or "")[:10], f.get("procedure_code")
    got = sorted({x["code"] for x in S.standing_rows((fx.get("r835") or {}).get("day_rows") or []) if x.get("line_key") and x.get("code")
                  and x["code"] != code and str(x.get("svc") or "")[:10] == svc})
    return got or _same_day(None, f)


def _fix_words(f: dict, fx: dict) -> str:
    """What a corrected claim of the item would have changed, in a few words: the change a dispute has to ask for once the
    payer's corrected-claim limit has passed."""
    sig = f.get("signal") or ""
    rw = _rarc_words(f.get("rarc"))
    named = f", {rw}" if rw else ""
    if sig in ("DENIED_MISSING_MODIFIER", "DENIED_CODING", "DENIED_MISSING_INFO") and answer_steps.names_a_modifier(f):
        return answer_steps.change_words(f, fx)
    return {"DENIED_MISSING_MODIFIER": f"the modifier the remark names{named}",
            "DENIED_CODING": f"the code or modifier the reason names, {_reason_words(fx)}",
            "DENIED_MISSING_INFO": f"what the remark asks for{named}",
            "EM_BUNDLED_NO_MODIFIER": "modifier 25 on the visit, where the note shows a separate problem",
            "EM_BUNDLED_MOD57_MINOR": "modifier 25 in place of 57"}.get(sig, f"what the reason and remark codes name, {_reason_words(fx)}")


def _payer_paid_like(conn: sqlite3.Connection, f: dict) -> dict | None:
    """The same payer paid this code on the patient's other claims of the same bill (another date of a treatment course,
    another fraction): {'n', 'dates', 'paid'}, the evidence that the denial is the payer's error. None when it did not."""
    b = S.bill_of(f.get("patient_control_number"))
    code, svc0 = f.get("procedure_code"), f.get("service_date")
    if not code or not svc0 or not S._table(conn, "claims") or not S._table(conn, "lines"):
        return None
    grp = f.get("payer_group")
    rows = []
    if b:
        rows += conn.execute(
            """SELECT c.patient_control_number, c.claim_status_code, COALESCE(l.service_date, c.statement_from), l.paid_cents, c.payer_name,
                      c.claim_filing_indicator, 1
               FROM claims c JOIN transactions t ON t.transaction_key = c.transaction_key JOIN lines l ON l.claim_key = c.claim_key
               WHERE c.patient_control_number >= ? AND c.patient_control_number < ? AND l.procedure_code = ? AND COALESCE(t.superseded, 0) = 0
                 AND COALESCE(l.paid_cents, 0) > 0""", (b, b + "~", code)).fetchall()
    if "patient_id" in S._cols(conn, "claims") and f.get("claim_key"):
        # the patient's other claims of a course (each fraction or visit its own claim), within 120 days either side: the same
        # person as detection tells one (states._same_patient_rows: the member id by its core, with or without the payer's
        # plan prefix, and the name, so a family member's paid claim is no evidence for this patient)
        rows += S._same_patient_rows(
            conn, f["claim_key"],
            """SELECT c.patient_control_number, c.claim_status_code, COALESCE(l.service_date, c.statement_from), l.paid_cents, c.payer_name,
                      c.claim_filing_indicator, 0, c.patient_id, c.patient_last, c.patient_first
               FROM lines l JOIN claims c ON c.claim_key = l.claim_key JOIN transactions t ON t.transaction_key = c.transaction_key
               WHERE l.procedure_code = ? AND COALESCE(t.superseded, 0) = 0 AND COALESCE(l.paid_cents, 0) > 0
                 AND l.service_date BETWEEN ? AND ? AND rw_member_core(c.patient_id) = ?""", (code, S._add(svc0, -120), S._add(svc0, 120)))
    hits = {}
    for pcn, st, svc, paid, payer, cfi, same_bill in rows:
        if (same_bill and S.bill_of(pcn) != b) or str(st) == "22" or svc == svc0:
            continue
        if grp and not S._same_payer(S.row_group({"payer": payer, "cfi": cfi})[0], grp):
            continue
        hits.setdefault(svc, paid)
    # a payment on a day whose surgery's global period covers this date is that surgery's own, the very payment the denial
    # puts this line inside (the judge read of 11 Dec 2026): never evidence that the payer pays this line
    for d in _surgery_days(conn, f, list(hits)):
        hits.pop(d, None)
    if f.get("signal") in ("PROCEDURE_BUNDLED", "ADDON_BUNDLED"):
        hits = {d: paid for d, paid in hits.items() if _a_day_like_it(conn, f, d)}
    if not hits:
        return None
    dates = sorted(hits)
    return {"n": len(dates), "dates": dates[:4], "paid": hits[dates[0]], "code": code}


# the codes another one can be counted in: procedures, treatments and tests, never a visit, a reading of the laboratory or a drug
_COUNTED_IN = re.compile(r"^(?:[1-7]\d{4}|9[0-8]\d{3}|G0\d{3})$")
_SIDES = frozenset({"RT", "LT", "E1", "E2", "E3", "E4", "FA", "TA", *(f"F{n}" for n in range(1, 10)), *(f"T{n}" for n in range(1, 10))})


def _a_day_like_it(conn: sqlite3.Connection, f: dict, other: str) -> bool:
    """Whether the payer's payment of the item's code on the day `other` answers a refusal "part of another service": every procedure it allowed on
    the item's day was done on that day too, it allowed more of the code there than on the item's day itself, and the code went out there with no
    modifier the item's line lacks. (Six pages told the biller that the payer had paid the code on another day "with nothing different": an ear
    biopsy paid where it was the day's only one, a strap paid on days with no surgery, the reading of 31 Dec 2026.)"""
    code, svc0 = f.get("procedure_code"), str(f.get("service_date") or "")[:10]
    b = S.bill_of(f.get("patient_control_number"))
    what = "COALESCE(l.service_date, c.statement_from), l.procedure_code, COALESCE(l.paid_units, 1), l.modifiers, l.line_key"
    allowed = "COALESCE(t.superseded, 0) = 0 AND c.claim_status_code <> '22' AND (COALESCE(l.paid_cents, 0) > 0 OR COALESCE(l.allowed_cents, 0) > 0)"
    rows = [r[:5] for r in conn.execute(
        f"""SELECT {what}, c.patient_control_number FROM claims c JOIN transactions t ON t.transaction_key = c.transaction_key
            JOIN lines l ON l.claim_key = c.claim_key WHERE c.patient_control_number >= ? AND c.patient_control_number < ? AND {allowed}
            AND COALESCE(l.service_date, c.statement_from) IN (?, ?)""", (b, b + "~", svc0, other)) if S.bill_of(r[5]) == b] if b else []
    if "patient_id" in S._cols(conn, "claims") and f.get("claim_key"):
        rows += S._same_patient_rows(
            conn, f["claim_key"],
            f"""SELECT {what}, c.patient_id, c.patient_last, c.patient_first FROM lines l JOIN claims c ON c.claim_key = l.claim_key
                JOIN transactions t ON t.transaction_key = c.transaction_key
                WHERE {allowed} AND l.service_date IN (?, ?) AND rw_member_core(c.patient_id) = ?""", (svc0, other))
    lines = list({r[4]: r for r in rows}.values())
    here, there = ([r for r in lines if str(r[0])[:10] == d] for d in (svc0, other))
    beside = [{str(r[1]) for r in day_ if r[1] != code and _COUNTED_IN.match(str(r[1] or ""))} for day_ in (here, there)]
    many = [sum(max(float(r[2] or 1), 1) for r in day_ if r[1] == code) for day_ in (here, there)]
    mods = [answer_steps._set(r[3]) - _SIDES for r in there if r[1] == code]
    return beside[0] <= beside[1] and many[1] > many[0] and any(m <= answer_steps._mods(f) for m in mods)


def _surgery_days(conn: sqlite3.Connection, f: dict, days: list) -> set:
    """Of `days` (dates before the item's), those on which the patient had a procedure with a 10- or 90-day global period
    paid whose period covers the item's date (codes.GLOBAL_DAYS), on the item's bill or the patient's other claims as
    _payer_paid_like reads them."""
    from .codes import GLOBAL_DAYS
    svc0 = f.get("service_date")
    days = sorted({str(d) for d in days if d and svc0 and str(d) < str(svc0)})
    if not days or not S._table(conn, "claims") or not S._table(conn, "lines"):
        return set()
    marks = ",".join("?" * len(days))
    b = S.bill_of(f.get("patient_control_number"))
    rows: list = []
    if b:
        rows += [r[:2] for r in conn.execute(
            f"""SELECT COALESCE(l.service_date, c.statement_from), l.procedure_code, c.patient_control_number
                FROM claims c JOIN transactions t ON t.transaction_key = c.transaction_key JOIN lines l ON l.claim_key = c.claim_key
                WHERE c.patient_control_number >= ? AND c.patient_control_number < ? AND COALESCE(t.superseded, 0) = 0
                  AND COALESCE(l.paid_cents, 0) > 0 AND COALESCE(l.service_date, c.statement_from) IN ({marks})""",
            (b, b + "~", *days)) if S.bill_of(r[2]) == b]
    if "patient_id" in S._cols(conn, "claims") and f.get("claim_key"):
        rows += S._same_patient_rows(
            conn, f["claim_key"],
            f"""SELECT l.service_date, l.procedure_code, c.patient_id, c.patient_last, c.patient_first
                FROM lines l JOIN claims c ON c.claim_key = l.claim_key JOIN transactions t ON t.transaction_key = c.transaction_key
                WHERE COALESCE(t.superseded, 0) = 0 AND COALESCE(l.paid_cents, 0) > 0 AND l.service_date IN ({marks})
                  AND rw_member_core(c.patient_id) = ?""", tuple(days))
    out = set()
    for d, code in rows:
        g, n = GLOBAL_DAYS.get(str(code or "")), S._days(d, svc0)
        if g in (10, 90) and n is not None and 1 <= n <= g:
            out.add(d)
    return out


# Medicare's remarks that the patient is a Qualified Medicare Beneficiary: no deductible (N781), coinsurance (N782) or
# copayment (N783) may be collected from the patient; it may be billed to Medicaid
QMB_RARCS = frozenset({"N781", "N782", "N783"})


def _staged_words(f: dict, surgery: str = "that surgery") -> tuple[str, str]:
    """What a procedure inside an earlier surgery's global period takes when it was not unrelated to that surgery but is still
    paid outside its package (appeals.STAGED_WORDS, RETURN_WORDS: 58, or 78 where the payer pays that; review 2 of 12 Dec
    2026), with the payer's name."""
    from . import appeals
    return (appeals.STAGED_WORDS.format(surgery=surgery),
            appeals.RETURN_WORDS.format(payer=S.payer_words(f)))


def _put_back(f: dict, fx: dict | None, mod: str) -> str:
    """What follows "79 in place of 58" where the payer refused the line with that modifier on it already: a corrected claim alone asks
    for what it refused (answer_steps.refused_with), so the note has to go with it."""
    on = answer_steps.refused_with(f, fx, mod)
    return f" ({S.payer_words(f)} refused it with {mod} on {day(on)}, so send the note with it)" if on else ""


def _global_period_remarks(f: dict) -> list[str]:
    """The payer's words that put a procedure denied as bundled (CO-97) inside another surgery's global period, where they
    do (appeals.global_period_remarks: N525 always, M144 only after an earlier surgery on file), read in one place so the
    step, the packet's letter, the note review and "What to do" argue the same (reviews of 11 Dec 2026)."""
    from . import appeals
    return appeals.global_period_remarks(f)


# An argument whose first sentence says what a note or a report shows, which nobody has read yet (_appeal_needs, surgery_package.argument):
# (its words, the paper and who reads it, what the paper has to show, the modifier the request is for, what it shows where it does not).
_VISIT, _OPERATIVE, _PROCEDURE = ("Have a coder read the visit note", "Have a coder read the operative note", "Have a coder read the procedure note")
_REPORT = "Read the pathology report"
_NOTE_SHOWS = [(re.compile(words + "$", re.S), read, shows, mods, other) for words, read, shows, mods, other in (
    (r"Modifier 25: \S+ was (a separate problem .+)", _VISIT, r"It shows \1", "25", "It shows none"),
    (r"Modifier 24: the visit treated (a problem unrelated to the surgery whose post-op period )it falls in; .+", _VISIT, r"It shows \1the visit falls in", "24",
     "It shows only that surgery's own care (a wound check or suture removal, billed as 99024)"),
    (r"Modifier 57: (the decision for the 90-day procedure .+? was made at this visit), so the visit is not in the global package (\(.+\))", _VISIT,
     r"It shows that \1 \2", "57", "A visit before it made the decision"),
    (r"\S+ was billed with modifiers? ([0-9, and]+), so ask .+? to pay it as billed: it evaluated (.+?), (a problem .+? did not treat) \(.+\)", _VISIT,
     r"It shows \2 evaluated and managed that day, \3", r"\1", "It does not"),
    (r"(\S+) is separately reportable: (a distinct lesion, site or session), as documented", _PROCEDURE, r"It shows \2 for \1", "",
     "It shows the same lesion, site and session"),
    (r"(\S+) was (a service separate from the same-day .+), as the operative note documents", _OPERATIVE, r"It shows \1 as \2 (its own site or problem)", "",
     "It was part of that surgery's own care"),
    (r"(\S+) is separately reportable: it is the reading of a specimen of its own, as the pathology report shows", _REPORT,
     r"It names a specimen of its own for \1", "", "It names one specimen for both"),
    (r"only if the note shows (.+?) \(modifiers? ([0-9, and]+)\), or (a separate problem) instead \((?:as billed|(modifier 25.*?))\): .+", _VISIT,
     r"It shows \1", r"\2", lambda m: f"It shows {m[3]} instead: " + (f"ask for {m[4]}" if m[4] else "the same, as billed") + ". It shows neither"),
    (r"only if the note shows (.+?) \(modifiers? ([0-9, and]+)\): .+", _VISIT, r"It shows \1", r"\2", "It does not"),
    (r"only if the note shows (.+?): (every diagnosis billed on .+)", _VISIT, r"It shows \1", "", r"It shows none (\2)"),
)]


def _note_shows(sentence: str) -> dict | None:
    """What the paper such an argument rests on has to show: {'read', 'shows', 'mods', 'other'}, or None for any other argument."""
    for words, read, shows, mods, other in _NOTE_SHOWS:
        m = words.match(sentence.strip().rstrip("."))
        if m:
            return {"read": read, "shows": m.expand(shows), "mods": m.expand(mods), "other": other(m) if callable(other) else m.expand(other)}
    return None


def _note_first(f: dict, sentence: str, ask: str) -> str | None:
    """The first line of an appeal that rests on such a paper: read it, what it has to show, the request (`ask`), and what to do where it
    does not show it. (29 Dec 2026: 129 open items began with "Modifier 25: 99214 was a separate problem", and 40 more with "a distinct
    lesion, site or session, as documented", as if somebody had read the note.)"""
    got = _note_shows(sentence)
    if not got:
        return None
    of_day = "" if got["read"] == _REPORT else f" of {day(f.get('service_date'))}"
    return (f"{got['read']}{of_day} first. {got['shows']}: {ask}" + (f" for {followup._mods(got['mods'].split(' and '))}" if got["mods"] else "")
            + f". {got['other']}: let it go with that reason.")


def _appeal_needs(conn: sqlite3.Connection, f: dict, fx: dict) -> tuple[list[str], str]:
    """What an appeal packet needs, and the argument, by signal, reason and code."""
    sig = f.get("signal") or ""
    code = f.get("procedure_code") or "the service"
    svc = day(f.get("service_date"))
    same = ", ".join(_same_day(None, f)) if _same_day(None, f) else ""
    carc = str(f.get("carc") or "")
    rarcs = {x.strip() for x in str(f.get("rarc") or "").split(",") if x.strip()}
    note = f"the visit note of {svc}"
    like = _payer_paid_like(conn, f) if sig in ("PROCEDURE_BUNDLED", "ADDON_BUNDLED", "DENIED_NONCOVERED", "DENIED_MEDICAL_NECESSITY") else None
    paid_like = (f" {S.payer_words(f, 'The payer')} paid {code} for this patient on {like['n']} other "
                 f"{'date' if like['n'] == 1 else 'dates'} ({', '.join(day(d) for d in like['dates'])}" + (", ..." if like["n"] > 4 else "")
                 + (") with nothing different: ask it to pay this one the same way." if sig in ("PROCEDURE_BUNDLED", "ADDON_BUNDLED") else
                    # (a refusal over the diagnosis or a policy: what the claim said the service was for on that day is not compared here)
                    "): where it went out with the same diagnosis, ask it to pay this one the same way.") if like else "")
    # a service refused for another surgery of the patient: every modifier the surgeries around a visit call for (surgery_days),
    # else which surgery it was, and the modifier that answers it (followup)
    around = surgery_days.argument(f, fx)
    said_ = None if around else (followup.visit_argument(f) or followup.sister_argument(f) or followup.argument(f, *_staged_words(f))
                                 or new_patient.argument(f))
    if said_:
        return said_
    pab = S.paid_as_billed(f)
    if pab:
        # a modifier denial its payer paid as billed on its other lines (detect.Detector.paid_as_billed): the request for this
        # line as billed, naming that record, never a corrected claim changing a modifier the payer took (the judge read of 11
        # Dec 2026)
        n = int(pab["n"])
        mods_ = ",".join(pab.get("modifiers") or ())
        reason = _carcs(fx) + (f" with {pab['rarc']}" if pab.get("rarc") else "")
        return ([note], f"it paid as billed {n} other {'line' if n == 1 else 'lines'} of {_codes_words(pab.get('codes') or [code])} with "
                        f"modifier {mods_} that it had first denied the same way ({reason}), with the modifier unchanged and no corrected "
                        f"claim (the newest on {day(pab.get('last'))}). One request can list every denial like this one still open. Do not "
                        f"send a corrected claim changing the modifier: {S.payer_words(f)} took it as billed.")
    if around:
        return around           # a visit that lacked a modifier the day's surgeries call for: each modifier with its procedure
    if f.get("actionable") == "correct_and_resubmit":
        # a corrected claim's denial disputed once its payer's corrected-claim limit has passed (states.legal_route, process
        # 'appeal'; the judge read of 11 Dec 2026): the claim as billed where the note supports it, else the change the dispute
        # has to carry, which the payer may refuse that late
        payer = S.payer_words(f)
        from . import appeals
        chg = appeals.named_change(f)
        if chg and chg.get("supply"):
            # what a missing-information remark says the claim went out without: the dispute supplies it (review of 11 Dec 2026)
            what, needs_, ask_ = {
                "diagnosis": ("the claim's diagnosis was missing or invalid", note + " showing the condition treated",
                              "with the diagnosis of the condition treated listed first, as the note records it"),
                "taxonomy": ("the billing provider's taxonomy on the claim was missing or invalid",
                             f"the billing provider's taxonomy as enrolled with {payer}", f"with the billing provider's taxonomy as enrolled with {payer}"),
                "referrer": ("the referring or ordering provider on the claim was missing or invalid",
                             "the referral or order naming the referring or ordering provider",
                             "with the referring or ordering provider's name and NPI, from the referral or order"),
            }[chg["supply"]]
            return ([needs_], f"ask {payer} to reprocess {code} {ask_}: the remark, {_rarc_words(chg.get('remark'))}, says {what}. If "
                              f"{payer} takes no change past its corrected-claim limit, let it go.")
        if chg and chg.get("add") == "24":
            # a post-op visit billed with no modifier (stakes.postop_of): 24, and only for a problem unrelated to that surgery
            post = chg.get("postop") or {}
            return ([note + " showing a problem unrelated to the earlier surgery"],
                    f"only if the note shows a problem unrelated to the {post.get('procedure')} of {day(post.get('procedure_date'))}, whose "
                    f"{post.get('global_days')}-day global period {code} falls in, ask {payer} to reprocess {code} with modifier 24 added. A "
                    f"post-op visit of that surgery is in its payment: if the note shows the visit was its own care, or {payer} takes no "
                    "change past its corrected-claim limit, let it go.")
        if chg and chg.get("add") == "25" and not chg.get("replaces"):
            # a visit billed with no modifier beside a same-day procedure (the rule's own title): 25, left off the claim
            return ([note + " showing a significant, separately identifiable evaluation"],
                    f"ask {payer} to reprocess {code} with modifier 25 added: the claim sent it with no modifier beside the same-day "
                    f"{', '.join(chg.get('same') or []) or 'procedure'}, and 25 says the visit was a significant, separately identifiable "
                    f"evaluation beyond the procedure's own. If the note shows no evaluation beyond the procedure's own, or {payer} takes "
                    "no change past its corrected-claim limit, let it go.")
        if chg and chg.get("add") == "79":
            # the 79 a paid line of the same claim carries, left off this one (detect.global_79_twin): as billed, without it, is
            # what the payer denied (review of 11 Dec 2026)
            said = _carcs(fx) + (f" with {chg['remark']}" if chg.get("remark") else "")
            return ([f"the operative note showing {code} was unrelated to the earlier surgery"],
                    f"ask {payer} to reprocess {code} with modifier 79 added, as {chg['twin']}-79 on the same claim, which it paid: {code} "
                    f"was denied as inside another surgery's global period ({said}), and 79 says it was unrelated to that surgery. If "
                    f"the note shows {code} was {_staged_words(f)[0]}, ask for 58 instead, or {_staged_words(f)[1]}. If the note shows "
                    f"{code} was part of that surgery's own care, or {payer} takes no change past its corrected-claim limit, let it go.")
        if chg:
            # modifier 57 on a day whose procedures all have a 0- or 10-day global period: 25 is the modifier there
            return ([note + " showing a significant, separately identifiable evaluation"],
                    f"ask {payer} to reprocess {code} with modifier 25 in place of 57: the same-day procedures "
                    f"({', '.join(chg.get('same') or []) or 'of that day'}) have a 0- or 10-day global period, so 57, the decision for a "
                    f"major surgery, does not apply. If the note shows no evaluation beyond the procedures' own, or {payer} takes no "
                    "change past its corrected-claim limit, let it go.")
        lacks = [x for x in answer_steps.asked(f) if x["key"] != "patient_answers"] if sig == "DENIED_MISSING_INFO" else []
        if lacks:
            # what the remark says the claim went out without (a drug's NDC, a patient's ID): the dispute carries it, never "the
            # note supports the claim as billed" (the read of 24 Dec 2026)
            return ([note, "a copy of the claim with what was missing put right"],
                    f"ask {payer} to reprocess {code} with what was missing put right: {'; '.join(x['fix'] for x in lacks)}. {payer} says "
                    f"{'; '.join(x['says'] + ' (' + ', '.join(x['codes']) + ')' for x in lacks)}. If {payer} takes no change past its "
                    "corrected-claim limit, let it go.")
        mods_ = ",".join(m.strip() for m in str(f.get("modifiers") or "").split(",") if m.strip())
        billed = f"{code}-{mods_}" if mods_ else code
        major = [c for c in _beside_codes(f, fx) if _global_days(c) == 90] if "57" in mods_.split(",") else []
        if major:
            # a visit with 57 beside a 90-day procedure: the decision to operate, as billed, where the note records it; 25 only
            # where the note shows a separate problem instead (the judge's reads of 11 Dec 2026)
            return ([note + " showing the decision for surgery was made at this visit"],
                    f"where the note shows the decision for the 90-day procedure ({', '.join(major)}) was made at this visit, ask {payer} "
                    f"to reprocess {billed} as billed: modifier 57 keeps the visit out of its global package (CMS Claims Processing "
                    f"Manual ch. 12 sec. 40.2); if the note shows a separate problem instead, ask for modifier 25 in place of 57. If "
                    f"{payer} takes no change past its corrected-claim limit, let it go.")
        return ([note], f"where the note supports {billed} as billed, ask {payer} to reprocess the claim as billed. If the note shows the "
                        f"claim went out wrong, ask in the dispute for the change a corrected claim would have made: {_fix_words(f, fx)}. "
                        f"If {payer} takes no change past its corrected-claim limit, let it go.")
    if sig.startswith("DOWNCODE") or sig == "CODE_CHANGED":
        return ([note, "the AMA CPT E/M table (medical decision making or time) with the rows that apply highlighted"],
                f"The note supports {f.get('original_procedure_code') or f.get('billed_code') or code} as billed: medical decision making (or time) "
                "meets that level.")
    if sig == "EM_BUNDLED_MOD25":
        return ([note + " showing a significant, separately identifiable problem", "the procedure note"],
                f"Modifier 25: {code} was a separate problem evaluated and managed beyond the pre-procedure work of {same or 'the same-day procedure'} "
                "(NCCI Policy Manual, chapter I). If the note shows no problem of its own, let it go.")
    if sig == "EM_BUNDLED_MOD57_MAJOR":
        from . import stakes
        return ([note + " showing the decision for surgery was made at this visit", "the operative note"],
                f"Modifier 57: the decision for the 90-day procedure ({same or 'the same-day surgery'}) was made at this visit, so the visit is not in "
                f"the global package (CMS Claims Processing Manual ch. 12 sec. 40.2). If {stakes.decided_before(f)} made the decision, let it go.")
    if sig == "EM_BUNDLED_MOD24":
        return ([note + " showing a problem unrelated to the earlier surgery"],
                "Modifier 24: the visit treated a problem unrelated to the surgery whose post-op period it falls in; a wound check or suture "
                "removal of that surgery is in its global package (billed as 99024). If that is all the note shows, let it go.")
    strap = S._ev(f).get("strap_with") if sig == "PROCEDURE_BUNDLED" else None
    if strap:
        # a strap denied CO-96 with N180 beside a surgery the payer paid that day (detect.strap_with): the payer's coding rule,
        # disputed with the note; never a benefits check, never the patient's (the judge read of 11 Dec 2026)
        return ([f"the operative note showing {code} as a service separate from {strap} (its own site or problem)"],
                f"{code} was a service separate from the same-day {strap}, as the operative note documents. {S.payer_words(f, 'The payer')} "
                f"denied it as not meeting the criteria of the category billed ({_carcs(fx)}{' with ' + str(f.get('rarc')) if f.get('rarc') else ''}): "
                f"its coding rule for a strap applied "
                f"with a surgery, not a benefit the plan excludes. Send a corrected claim with XS (or 59) on {code} only where the note "
                f"shows a distinct site, if the payer takes one instead; if the strap was part of the surgery's own care, let it go. Do "
                "not bill the patient: the denial is the practice's (group CO).")
    if sig in ("PROCEDURE_BUNDLED", "ADDON_BUNDLED"):
        said = _global_period_remarks(f)
        if said:
            # N525, and M144 with an earlier surgery's global period on file over the date (_global_period_remarks; the judge
            # read of 11 Dec 2026): the modifier 79 question, never NCCI. Medicare Part B takes no corrected claim
            if "79" in {m.strip().upper() for m in str(f.get("modifiers") or "").split(",") if m.strip()}:
                # already billed with 79: the appeal shows it was unrelated, as billed; a correction can change only the
                # diagnosis pointed to it, as _corrected_change says (review of 11 Dec 2026)
                fix = "a reopening" if f.get("payer_kind") == "medicare" else "a corrected claim"
                staged, ret = _staged_words(f)
                return (["the operative note showing the procedure was unrelated to the earlier surgery"],
                        f"{code} was billed with modifier 79, yet CO-97 with {' and '.join(said)} puts it inside another surgery's global "
                        f"period: the operative note has to show it was unrelated to that surgery. If the claim did not point that "
                        f"unrelated problem's own diagnosis to {code}, {fix} pointing it there instead may do. If the note shows {code} "
                        f"was {staged}, {fix} with 58 in place of 79 is the fix{_put_back(f, fx, '58')}, or {ret}; if it shows {code} was part of that "
                        "surgery's own care, let it go.")
            from . import appeals
            held = appeals.global_modifier(f)
            if held in ("58", "78"):
                # billed with 58 or 78: the claim says the line was not unrelated to that surgery, so the appeal argues it as
                # billed, as its letter does; 79 takes its place only where the note shows it was (review 3 of 13 Dec 2026)
                fix = "a reopening" if f.get("payer_kind") == "medicare" else "a corrected claim"
                payer = S.payer_words(f)
                shown = _staged_words(f)[0] if held == "58" else appeals.HELD_WORDS["78"]
                head = (f"{code} was billed with modifier {held}, yet CO-97 with {' and '.join(said)} puts it inside another surgery's "
                        f"global period: the operative note has to show it was {shown}, as billed.")
                if held == "58":
                    rest = (f" Only if the note shows {code} was unrelated to that surgery, {fix} with 79 in place of 58 is the fix{_put_back(f, fx, '79')}; if it "
                            f"shows {code} was {appeals.HELD_WORDS['78']}, 78 in place of 58, where {payer} pays that. If it shows {code} "
                            "was part of that surgery's own care, let it go.")
                else:
                    rest = (f" If {payer} does not pay such a return, or the note shows the complication was treated without one, let it "
                            f"go: that is the surgery's own care. Only if the note shows {code} was unrelated to that surgery, {fix} with "
                            f"79 in place of 78 is the fix{_put_back(f, fx, '79')}; if it shows {code} was {appeals.HELD_WORDS['58']}, 58 in place of 78.")
                return ([f"the operative note showing {code} was {appeals.HELD_WORDS[held].replace('that surgery', 'the earlier surgery')}"],
                        head + rest)
            how = ("ask in the redetermination for 79, with the operative note" if f.get("payer_kind") == "medicare" else
                   "send a corrected claim with 79 or appeal with the note")
            staged, ret = _staged_words(f)
            # the letter asks for 79 (appeals.build_packet): where the note shows 58 or 78, the letter changes, or a correction goes
            fix = "ask for a reopening with it" if f.get("payer_kind") == "medicare" else "send a corrected claim with it"
            return (["the operative note showing the procedure was unrelated to the earlier surgery"],
                    f"CO-97 with {' and '.join(said)} puts {code} inside another surgery's global period: when it was unrelated, the right "
                    f"modifier is 79 (not 59 or XS); {how}. When it was {staged}, the modifier is 58 instead, or {ret}: change the "
                    f"letter's 79 to it, or {fix}; if it was part of that surgery's own care, let it go.")
        if is_radiation_code(code):      # every radiation code (codes.is_radiation_code), the label's own rule
            return (["the treatment record of the course (each fraction and what was delivered)", "the physician's order for the course"],
                    f"{code} is a service separate from the radiation delivery it was bundled into, documented on its own in the treatment "
                    f"record.{paid_like}")
        # M144 with no earlier surgery on file whose global period covers the date: a same-day bundle, said so, with the one
        # fact that would make 79 right instead
        m144 = (" The remark M144 counts it as a surgery's own pre- or post-operative care, and there is no earlier surgery on file "
                "whose global period covers this date: if there was one, the right modifier is 79 instead."
                if carc == "97" and "M144" in rarcs else "")
        if answer_steps.BIOPSY.match(code):
            return answer_steps.biopsy_proof(f, fx, paid_like + m144)
        return (["the operative or procedure note", "the NCCI edit table excerpt for the code pair (no edit, or modifier indicator 1)"],
                f"{answer_steps.separate_words(f, fx)}.{paid_like}{m144} {answer_steps.same_words(f)}")
    if sig == "DENIED_MEDICAL_NECESSITY":
        policy = "the coverage policy (the LCD)" if f.get("payer_kind") == "medicare" else "the payer's medical policy for the service"
        if f.get("payer_kind") == "medicare" and not S.medicare_reopening(f, fx):
            # Medicare decided on the records (it reviewed them, or asked and got none) or on its review of a claim it had
            # paid: no reopening fits, the records themselves answer it in a redetermination (states.medicare_reopening, K6)
            return ([note, "the pathology report", f"{policy} with the criteria met highlighted"],
                    "The service meets the coverage criteria: the record shows the indication. Medicare decided this on the records, "
                    f"so send the complete record of the visit with the redetermination.{paid_like}")
        reopen = " For Medicare, a wrong diagnosis code is a clerical error: ask for a reopening (within a year of the remittance) before a redetermination." \
            if f.get("payer_kind") == "medicare" else ""
        return ([note, "the pathology report", f"{policy} with the criteria met highlighted"],
                "The service meets the coverage criteria: the diagnosis on the claim and the record show the indication. Check the diagnosis "
                f"first: a wrong diagnosis code is fixed by a corrected claim (or a Medicare reopening), not an appeal.{reopen}{paid_like}")
    if sig == "DENIED_LEVEL_OF_SERVICE":
        return (["the procedure note", "the pathology report"], "The records document each stage or component of the procedure as billed.")
    if sig == "DENIED_FREQUENCY":
        return ([note, "the documentation of each unit, site or session"], "The units billed were rendered and documented.")
    if sig == "DENIED_AUTH":
        return (["the authorization number or the portal page showing it"], "The service was authorized: the authorization covers the date of service.")
    if sig == "DENIED_TIMELY_FILING":
        return (["the clearinghouse acceptance report (or 277CA) with the original submission date"], "The claim reached the payer in time.")
    if sig in ("DENIED_PROVIDER", "DENIED_ENROLLMENT"):
        return (["the clinician's enrollment record with its effective date"], "The clinician was enrolled on the date of service.")
    return ([note], f"The service is payable as billed; the attached record supports it.{paid_like}")


def _route_for(conn: sqlite3.Connection, f: dict, fx: dict, st: dict) -> str:
    """The kind of work the item takes (states.route_of, the one place it is decided)."""
    return st.get("route") or S.route_of(fx, st, conn)


POSTED_WITHIN = 14                  # days EMA takes to post a remittance, at the most (_unposted)


def _unposted(fx: dict) -> dict | None:
    """The item's own remittance that EMA never posted on the line (no EMA posting under its trace or check), when EMA
    holds the line: the 835 row. A payer's answer EMA never posted leaves EMA's A/R showing the claim as still pending."""
    if not fx["ema"]["lines"]:
        return None
    own = [x for x in S.own_rows(fx) if x.get("line_key") and x["status"] != "22" and not x.get("reversed_by")]
    if not own:
        return None
    x = max(own, key=lambda r: r["date"] or "")
    if (fx.get("outcome") or {}).get("anchor_basis") == "own_reasons" and x["line_key"] == fx["item"].get("line_key"):
        return None             # EMA holds all of its reductions, on a posting with no check number (ema_checks._posted_unnumbered)
    if (fx.get("outcome") or {}).get("outcome") == "auto_written_off" and not x["paid"]:
        return None             # EMA's posting rule wrote the refusal off as it posted it, with no row of a payment of $0 beside it
    if str(x.get("method") or "").upper() == "NON" and (x["paid"] or 0) > 0:
        return None             # an informational notice of a payment that comes on another remittance
    traces = {p.get("trace_key") for p in fx["ema"]["pays"] if p.get("trace_key")}
    if x.get("tk") in traces or any(p.get("check") and x.get("trace") and S._same_check(p["check"], x["trace"]) for p in fx["ema"]["pays"]):
        return None
    as_of = max((ln.get("as_of") or "" for ln in fx["ema"]["lines"]), default="")
    if not as_of or (S._days(x["date"], as_of) or 0) < POSTED_WITHIN:
        return None             # EMA's report may not reach the posting yet
    # the same payer's later answer is in EMA (posted too long after this one to be an earlier one): that one is the claim's now
    theirs = S.row_group(x)[0]
    since = {r["tk"]: r["date"] for r in fx["r835"]["rows"] if r.get("tk")}
    for p in fx["ema"]["pays"]:
        late = (since.get(p.get("trace_key")) or "") > (x["date"] or "") if p.get("trace_key") else (S._days(x["date"], p.get("posted")) or 0) >= POSTED_WITHIN
        if p.get("check") and late and S._same_payer(p.get("group") or S._grp_kind(p.get("payer"))[0], theirs):
            return None
    return x


def _plb_unbooked(fx: dict) -> list[dict]:
    """Takebacks (PLB WO or 72) naming the item's claim still to post in EMA (states.plb_unposted): never the recoupment of the
    same payer's own reversal, which EMA posted with the reversal and the new answer beside it (25 Dec 2026: the steps of a claim
    answered again asked to post it a second time)."""
    return S.plb_unposted(fx)


def _own_posting_steps(ev: dict, cents: Any) -> list[str]:
    """The steps for the part of a credit that is EMA's own posting (states: gap_cents, evidence real_over): a payment EMA holds
    here whose own 835 pays another claim is moved there; the rest is found by comparing the postings with the 835s."""
    cents = int(cents or 0)
    if cents <= 100:
        return []
    moved = (ev.get("real_over") or {}).get("elsewhere") or []
    steps = [f"EMA holds {usd(c)} from {who or 'an insurer'} on this claim, posted {day(on)}" + (f" (check ending {tail})" if tail else "")
             + ", but that check's own 835 pays another claim: move the payment to the claim it pays." for c, on, tail, who in moved]
    rest = cents - sum(int(x[0] or 0) for x in moved)
    if rest > 100:
        steps.append(f"{usd(rest)} of EMA's credit is its own posting, and nobody is owed it: compare EMA's postings of each line with the "
                     "835s (a payment, an adjustment or a write-off posted twice) and correct the one that is wrong.")
    return steps


def _recovery_step(f: dict, rec: dict) -> str | None:
    """The payer's record for the item's pattern, as a step: ask to reprocess like the ones it paid, or stop and fix the cause. That it
    paid none is said only of items it was asked about again (states.was_asked), ten or more, where it agreed to none of them: of items
    nobody worked, it says nothing. Where the record is of many companies (shared_group), it is never told as this one's own (1 Jan 2027)."""
    if not rec or rec.get("rate") is None:
        return None
    grp = S.payer_words(f)
    kin = shared_group(f.get("payer_group"))
    asked_, have, it_ = ("Payers of its kind were", "have", grp) if kin else (f"{grp} was", "has", "it")
    short = f.get("category") in S.SHORT
    code = f.get("procedure_code") or "whole claims"
    what = (f"{code}, " + ("paid short" if f.get("category") == "underpayment" else "paid at a lower level")
            if short and not f.get("carc") else f"{code} with {f.get('carc') or f.get('signal')}")
    asked = 0 if rec.get("agreed") else int(rec.get("asked") or 0)
    if rec["paid"] == 0 and asked >= 10 and short:
        return (f"{asked_} asked again about {asked} earlier items like this ({what}) and {have} paid none: unless this one differs, {it_} is "
                "unlikely to change the amount.")
    if rec["paid"] >= 2 and rec["rate"] >= 0.3:
        if f.get("payer_kind") == "medicare":
            return (f"{grp} later paid {rec['paid']} of {rec['n']} earlier items like this ({what}): the odds are good, so file it now, "
                    "and file the others still open the same way.")
        return (f"{'Payers of its kind' if kin else grp} later paid {rec['paid']} of {rec['n']} earlier items like this ({what}): ask {it_} to reprocess "
                f"this one the same way, and list the others still open{' with it' if kin else ''} in the same request.")
    if rec["paid"] == 0 and asked >= 10:
        return (f"{asked_} asked again about {asked} earlier items like this ({what}) and {have} paid none: unless this one differs, the money is "
                "unlikely to come; fix the cause at the front end, and the owner can decide the pattern in the policy table.")
    return None


CLOSE_RECOVERED = ("paid_later_ema", "paid_later_835", "rebilled_paid", "forwarded_paid", "second_payer_paid", "claim_paid_in_ema",
                   S.CORRECTED_RULE)
# an accepted item a person's Reopen sets back to To do: their own status, a hide rule, and a decision a person recorded in
# EMA's billing note (states._decided, P2 of the sweep)
ACCEPT_REOPENS = ("person_let_go", "person_lost", "hidden_rule", "decided_no_appeal")


# finished with no money come in and none to bill: the next payer's contract took the share, EMA closed the visit after the claim went to its
# second payer (second_payer.CLOSED), or the practice took the service off its claim (settled.service_left_off)
NOTHING_RECOVERED = frozenset({"next_payer_contractual", "second_closed_in_ema", "service_left_off"})
# the next step of each state EMA's reports gave instead of a bill to the patient (the owner's order of 8 Dec 2026:
# states.patient_side_in_ema), and of a person's write-off of the patient's share: nothing to bill from here
EMA_DONE_STEPS = {
    "insurance_paid_after_denial": ("Nothing to bill: insurance paid the service after the denial and EMA shows nothing open. Log "
                                    "what happened > Paid, with what arrived, or press Done to close it yourself."),
    "patient_billed_in_ema": ("Nothing to bill from here: EMA already holds it on the patient's own account, and its statements "
                              "collect it. Press Done to close it yourself (it counts as done, with nothing recovered)."),
    "share_written_off_in_ema": ("Nothing is worked here: EMA's posting rule wrote the patient's share off with nobody's decision, "
                                 "and it is counted with the money given up without a decision. To collect it, reverse that "
                                 "write-off in EMA and bill the patient; or press Done to close it yourself."),
    "patient_no_coverage": ("Nothing comes from a payer: the patient had no coverage that day, and EMA bills the patient as any patient balance. Press "
                            "Done to close it yourself (it counts as done, with nothing recovered)."),
    "patient_settled_in_ema": ("Nothing to bill: EMA shows the line settled and its newest A/R holds nothing for it. Press Done to "
                               "close it yourself (it counts as done, with nothing recovered)."),
    # stakes._billed_in_parts (1 Jan 2027: the page told the biller to close it as Paid, with money that never came)
    "billed_in_parts": ("Work each part on its own claim: a part that still asks for something has its own row. Press Done to close this one "
                        "yourself (it counts as done, with nothing recovered)."),
    "patient_share_written_off": ("Nothing to bill: a person wrote the patient's share off in EMA, a decision on the owner's report of "
                                  "staff write-offs. Press Done to close it yourself."),
    # an insurer's own money (remitwatch.refunds, 24 Dec 2026)
    INSURER_ASKS: ("If the insurer writes for its money, or takes it out of a later payment, compare the amount with this claim's payments "
                   "(the rows below) and check that it takes it once. If the contract with that insurer asks the practice to report an "
                   "overpayment it knows of, follow the contract. Press Done to take this claim out of the total."),
}


# what a size a state set is (states: res['size_by'], res['size_cents']; detect stores it as the item's shortfall)
SIZE_BASIS = {"reversed_share": "the share the payer's own first answer, since reversed, put on the patient, less what EMA shows the "
                                "patient paid",
              "reversed_share_practice": "the share the payer's own first answer, since reversed, put on the patient: the payer owes "
                                         "nothing for the service, and while its denial stands the patient owes nothing under it (what "
                                         "the patient paid may be owed back)",
              "left_on_claim": "the share the first payer left, less what was paid on the claim's other lines beyond their own shares",
              "second_payer_share": "the share the first payer left: EMA's charges less its payment and write-downs and what the "
                                    "patient paid",
              "patient_share": "what the payer put on the patient, less what EMA shows the patient paid",
              S.CORRECTED_REST: "the payer's rate for this service less what it allowed on the corrected claim it paid short",
              S.REST_MISSING_SIZE: "what is still missing of the payer's usual rate once everyone's money on the service is counted: "
                                   "this payer's, the next insurer's and the patient's",
              "patient_open": "what the payer put on the patient when it reprocessed the claim, at most what EMA shows still open",
              S.QMB_SIZE: "the payer's share of its usual rate: the patient is a Qualified Medicare Beneficiary (N781 or N782 on the "
                          "claim's paid lines), so the share the payer would put on the patient cannot be billed; the rate times "
                          "what the payer paid of its allowed amount on those lines, less a deductible or a copay they carried (each "
                          "taken once)",
              S.MEDICAID_REFERRAL_SIZE: "what the plan pays for the service once the referral is on the claim, read from its own "
                                        "lines for the code: a Medicaid member is never billed for the charge it put on them",
              # (the patient's payments alone may be under the charge: what was taken off their balance can make the credit,
              # the second review of 11 Dec 2026, R2-4)
              S.PATIENT_PAID_SIZE: "what EMA shows the patient paid for the service, theirs to get back unless they had agreed to pay for it",
              S.PATIENT_CREDIT_SIZE: "nothing from the payer: no payer answered the claim, and the patient's side holds more than "
                                     "its charge in payments and what was taken off (the credit is the patient's to refund or "
                                     "apply)"}


# the same size on a payment that is short, not refused: what is missing of it, never the whole rate
QMB_SHORT_BASIS = ("the payer's own part of what is missing: the patient is a Qualified Medicare Beneficiary (N781 or N782 on the claim), so the share "
                   "the payer would put on the patient cannot be billed")


# the last day of what goes to the payer before a patient is billed (answer_steps.correction's ways): why that day, for the page's tooltip
FIRST_BASIS = {"reopening": "the last day to ask for a reopening, or to appeal where that ends first",
               "corrected": "the last day for a corrected claim, or to dispute the answer where that ends first",
               "new_claim": "the last day for a new claim", "dispute": "the last day to dispute the answer",
               "check": "the last day to dispute the answer"}

_NOT_A_CALL = "Do not call {0}: no claim went out after its answer, so nothing is at the payer to follow up."


def _next(conn: sqlite3.Connection, fx: dict, story: dict, st: dict, verdict: dict, today: str | None) -> dict:
    f = fx["item"]
    t = S._today(today)
    o = fx.get("outcome") or {}
    sig = f.get("signal") or ""
    grp = S.payer_words(f)
    rule = st.get("rule") or ""
    route = _route_for(conn, f, fx, st)
    deadline, basis = st.get("deadline"), st.get("deadline_basis")
    proof = st.get("proof") or {}
    buttons: list[str] = []
    steps: list[str] = []
    needs: list[str] = []
    who = "Biller"
    action = ""
    expected, expected_basis = _expected(f, fx, story)
    if S.patient_denial(f) and rule not in S.PATIENT_SIDE_RULES:
        # a patient-group denial whose work is with the payer (a corrected claim or a resubmission sent, its follow-up): worth
        # what the payer pays for the service (its rate, kept in the evidence by archive rule 8), never the patient's share
        # under the payer's name (review r1-4). The patient's side (billing, waiting, checking) sizes it below
        ev_ = S._ev(f)
        rate = int(ev_.get("payer_rate_cents") or 0)
        if rate > 0:
            expected, expected_basis = rate, str(ev_.get("payer_rate_basis") or "the payer's usual rate for the code")
        else:
            expected_basis = "what the payer put on the patient on its 835 (no rate of the payer's for the code is on file)"
    sized = SIZE_BASIS.get(str(st.get("size_by") or "")) if st.get("size_cents") is not None else None
    if sized and int(st["size_cents"]) == expected:
        # sweep fix 3: a size the state set (P5's share, B's share), also while work on file holds the item: its own words
        expected_basis = QMB_SHORT_BASIS if st.get("size_by") == S.QMB_SIZE and f.get("category") in S.SHORT else sized
    listed = (expected, expected_basis)         # the item's own figure: one a branch below works out takes its place, with a basis of its own
    clocks = _clocks(f, fx, st, t)
    url = _claim_url(conn, fx)
    appeal_block = st.get("appeal_block")
    bal = story.get("balance") or {}
    tot = S._ema_line_totals(fx)
    rec = S.recovery_of(conn, f) if f.get("category") in S.MONEY else None
    pattern = None
    if bal.get("credit") and not appeal_block:
        appeal_block = "credit"
    late = st.get("late_window") if rule in LATE_RULES else None
    # past a limit nobody confirmed, with the item's own request still the one to send, nothing has closed: the answer's own step leads as it did
    # inside that limit (1 Jan 2027: a plan that had asked for a paper was to be sent "the records the remark asks for" with a corrected claim)
    as_open = bool(late and late.get("ended") and not usual_limit.other_request(f, late))
    # the binding deadline: the earliest clock that is still the item's own (a first denial of the same service counts)
    first = next((c for c in clocks if c["what"] == "first denial of this service"), None)
    if first and deadline and first["date"] < deadline and route in ("appeal", "call", "decide", "rate", "corrected") \
            and rule not in ("work_answered", "follow_up_due", "work_stale", "person_reported_follow_up"):
        deadline, basis = first["date"], first["basis"]
    mark = S.longer_mark(dict(f, work_state=st["work_state"]), t)
    # an answer with a step of its own (answer_steps: a coverage policy, a claim Medicare returned, the wrong payer, ...)
    ownstep = (answer_steps.own(f, fx, t) if (route in ("decide", "corrected", "appeal") or rule == "rebill_covering_payer")
               and st["work_state"] == "work_now" else None)
    since, newest = _newest_answer(f, fx, st, route)
    if newest is not f and (ownstep or {}).get("kind") != "taken_back":
        led = answer_steps.own(newest, fx, t)
        if led:
            ownstep = led
            led["steps"].insert(0, f"{grp} answered again on {day(since['date'])} ({', '.join(since['codes'])}): that answer is the one to work, not the one of "
                                   f"{day(f.get('payment_date'))}.")
    if ownstep and ownstep["kind"] in answer_steps.OTHER_CLOCK:
        # its last day is not the refusing payer's appeal day: a new claim's year, or the right plan's own limit, which only that
        # plan gives (never a day that has passed: the read of 24 Dec 2026)
        deadline, basis = ownstep["until"], ownstep["basis"]
    elif ownstep and rule not in FOLLOWED | {S.CORRECTED_AGAIN_RULE}:       # (that rule's step names the first denial's clock itself)
        deadline, basis = _one_day(ownstep, deadline, basis, t)
    if route == "nothing":
        if not mark:
            expected, expected_basis = 0, None
        state = st["work_state"]
        if state == "done":
            # an insurer's own money: whose it is and that nothing is sent, never the one payment the proof opens with
            why_done = st.get("state_basis") if rule == INSURER_ASKS else proof.get("text") or st.get("state_basis")
            action = "Nothing to do: " + str(why_done or "it is settled").rstrip(".") + "."
            if f.get("status") == "open" and rule not in ("stale", "auto_closed", "person_paid"):
                if rule in NOTHING_RECOVERED:
                    # decision 2's follow-up: the next payer's contract put it on the practice; nothing to bill or recover
                    steps.append("Nothing to bill: press Done to close it yourself (it counts as done, with nothing recovered).")
                    buttons.append("mark_done")
                elif rule == surgery_package.RULE:
                    # the claim's own word makes the visit the surgery's (surgery_package._closes)
                    steps.append(surgery_package.done_step(f))
                    buttons.append("mark_done")
                elif rule == "included_in_global":
                    # guard JLM (K9): a post-op visit is part of the surgery's payment; nothing was paid before and nothing is owed
                    steps.append("Nothing is owed: a post-op visit inside the global period is part of the surgery's payment. Keep the "
                                 "write-off as contractual and do not bill the patient. If the visit note shows a problem unrelated to "
                                 "that surgery, dispute the denial with the note and mark it Sent; otherwise press Done.")
                    buttons += ["mark_done", "mark_sent"]
                elif rule in EMA_DONE_STEPS:
                    # the owner's order of 8 Dec 2026: what EMA showed instead of a bill to the patient (states.patient_side_in_ema)
                    steps.append(EMA_DONE_STEPS[rule])
                    buttons.append("mark_done")
                elif proof.get("rule") in CLOSE_RECOVERED and (proof.get("cents") or 0) > 0:
                    steps.append(f"Close it as Paid with {usd(proof.get('cents'))} (the payment of {day(proof.get('date'))}): Log what "
                                 "happened > Paid.")
                else:
                    steps.append("Close it as Paid with $0.00 recovered: the money came before this item was listed (Log what happened > "
                                 "Paid, amount 0).")
                if rule not in NOTHING_RECOVERED and (rule not in EMA_DONE_STEPS or rule == "insurance_paid_after_denial"):
                    buttons.append("log_outcome")
            if proof.get("watch"):
                steps.append("Watch for a takeback: if the payer recoups the payment, dispute it with the remittance that paid it.")
            if proof.get("source") == "production" or proof.get("rule") in ("paid_later_ema", "rebilled_paid", "claim_paid_in_ema", "forwarded_paid"):
                era = _era_request(conn, fx, proof)
                if era:
                    steps.append(era)
                    buttons.append("request_era")
            if tot["n"] and tot["balance"] > 0 and rule == "next_payer_contractual":
                # the later payer's contract put it on the practice: the open balance comes off, never onto a statement
                steps.append(f"EMA still shows {usd(tot['balance'])} open on this line: take it off as the later payer's contractual "
                             "adjustment (its remittance is the proof), never onto the patient's statement.")
            elif tot["n"] and tot["balance"] > 0 and rule == "patient_billed_in_ema":
                # what EMA holds open is the patient's own account, which EMA's statements collect: never a statement from here
                steps.append(f"EMA still shows {usd(tot['balance'])} open on this line: the patient's own balance, which EMA's statements "
                             "collect. When the patient pays, it shows in EMA.")
            elif tot["n"] and tot["balance"] > 0 and rule != "stale":
                unj = [r for r in story.get("rows") or [] if "patient_unjoined" in r["tags"] and (r["amount_cents"] or 0) > 0]
                if unj:
                    steps.append(f"EMA still shows {usd(tot['balance'])} open on this line, but the patient paid {usd(sum(r['amount_cents'] for r in unj))} "
                                 f"for this date and code that EMA ties to no claim {_refs([r['n'] for r in unj])}: check those payments "
                                 "before billing the patient anything.")
                else:
                    steps.append(f"EMA still shows {usd(tot['balance'])} open on this line: if it is the patient's share (deductible, "
                                 "coinsurance or copay), put it on the patient's next statement; if it is the payer's, the line is not settled.")
                    buttons.append("mark_billed")
            if rule == "auto_closed" or f.get("auto_note"):
                buttons.append("reopen")
        elif state == "accepted":
            action = "Nothing to do: " + (st.get("state_basis") or "a loss someone accepted") + "."
            if rule in ACCEPT_REOPENS:
                buttons.append("reopen")
                if rule == "decided_no_appeal":
                    steps.append("If that decision changes, press Reopen: it goes back on the list as To do and is worked while a "
                                 "window is open.")
            elif rule == "policy":
                steps.append("To work these again, change the decision on the Write-off policy page.")
            elif rule == S.SKIN_RULE and st.get("closed_on"):
                # its last window closed while the policy held it (states._skin_policy): let go by the owner, for good
                steps.append(f"The owner decided on Nov 28, 2026 not to pursue skin substitutes. Its last window closed on "
                             f"{day(st['closed_on'])} while that decision held it, so it stays let go by the owner's policy even if "
                             "the policy is turned off.")
            elif rule == S.SKIN_RULE:
                # the owner's decision of 28 Nov 2026: where the switch is, and who may use it
                steps.append("The owner decided on Nov 28, 2026 not to pursue skin substitutes. Only the owner can turn this off, on the "
                             "Write-off policy page (under Owner); the items then go back to their ordinary rules at the next analysis.")
        else:
            closed = st.get("closed_on") or deadline
            cb = _short(st.get("closed_basis") or basis, 120)
            action = (f"Nothing can be recovered: the last window closed on {day(closed)}" + (f" ({cb})" if cb else "")
                      + ". It left the work list on its own and counts as lost to the deadline.")
            if mark:
                action, more, offered = _longer_work(mark, grp, f)
                steps += more
                buttons += offered
            ob = st.get("owed_back") or {}
            if ob.get("cents"):
                # a second payer's payment of the service still stands while the first payer took its own back (states.
                # reprocess_answered): money the practice may owe back, for the owner's refund decision
                steps.append(f"{ob.get('payer') or 'The second payer'} paid {usd(ob['cents'])} on {day(ob.get('date'))} as second payer on "
                             f"this service, and {_poss(grp)} own payment was taken back: that payment may be owed back. The owner "
                             "decides the refund.")
            buttons.append("log_outcome")
        deadline, basis = (mark["until"], mark["name"]) if mark else (None, None)
    elif route == "wait":
        action, steps, who = _wait_step(f, fx, st, t, conn)
        if rule == token_drug.WAITING:
            said = token_drug.step(f, t)
            action, steps, who = said["do"], list(said["steps"]), "Owner"
        buttons += ["log_outcome"]
        deadline, basis = st.get("follow_up_on"), "the payer's usual answer time after the work was seen" if st.get("follow_up_on") else None
        if rule == "ema_follow_up":
            basis = "the follow-up date a person set in EMA"
        if rule == "listed_under":
            basis = "the other item's follow-up day, or a month from the last analysis"
        if rule == "second_bill_wait":
            basis = (f"the practice bills the second payer within {S.SECOND_BILL_DAYS} days of the first payer's "
                     f"{'answer' if S._ev(f).get('wholly_on_patient') else 'payment'}, and the "
                     f"check falls {S.FOLLOW_UP_MARGIN} days before the second payer's filing limit at the latest")
            expected_basis = _medicaid_basis(S._ev(f), _second_name(fx)) or "the share the first payer left (its 835)"
        if rule == silence.BATCH_WAIT:
            basis = "the time this payer's claims usually sit in EMA's batch"
        if rule == "ready_for_posting":
            basis = "EMA's usual time to post a remittance it holds"
            expected_basis = (f"not confirmed: {_poss(grp)} answer reached EMA (Ready for Posting) but not RemitWatch, so this is the "
                              f"claim at {_poss(grp)} rate until EMA posts what it paid or denied")
        if rule == "billed_patient":
            buttons.append("mark_done")
            basis = "two monthly statements after the patient was billed"
            sh = st.get("patient_share") or {}
            expected, expected_basis = int(sh.get("left", sh.get("cents")) or 0), (
                "the patient's share the second payer took back, less what the patient paid" if S.second_share_back(f) else
                "what the payer put on the patient on its 835, less what the patient paid")
        expected, expected_basis = (expected, expected_basis)
    elif route == "refund":
        action, steps, who, deadline, basis = _refund_step(f, fx, st, bal, deadline, basis)
        buttons += ["copy_instructions", "log_outcome"]
        expected, expected_basis = 0, "nothing to collect: money owed back"
    elif route == "post":
        action, steps, who, deadline, basis = _post_step(f, fx, st)
        judged = S.unposted_as_of(f, today)
        if judged:
            steps = [f"EMA's Production report on file is of {day(judged)}: look in EMA first whether this was posted since."] + list(steps)
        buttons += ["mark_posted", "copy_instructions"]
        if rule == "credit_unposted_takeback":
            expected, expected_basis = 0, "nothing to collect: a takeback to post"
        elif rule == "credit_posting_gap":
            expected, expected_basis = 0, "nothing to collect: a posting to fix"
        elif rule == "ready_for_posting":
            expected, expected_basis = int(f.get("shortfall_cents") or 0), (
                f"not confirmed: {_poss(grp)} answer reached EMA (Ready for Posting) but not RemitWatch, so this is the claim at "
                f"{_poss(grp)} rate until EMA posts what it paid or denied")
        else:
            expected, expected_basis = int(f.get("paid_cents") or f.get("shortfall_cents") or 0), "the 835's payment"
    elif route == "bill_patient" and rule in ("bill_patient_denial", "patient_unpaid"):
        action, steps, who, owed, extra = _bill_patient_denial_step(f, fx, st, tot, deadline, t)
        buttons += extra
        if S.referral_member(fx) == "yes" and rule != "patient_unpaid":
            # a Medicaid member's missing referral is fixed with the plan by a corrected claim, inside its window: worth the
            # plan's rate where it is on file (states.MEDICAID_REFERRAL_SIZE), as the list stores it
            if st.get("size_by") == S.MEDICAID_REFERRAL_SIZE and int(st.get("size_cents") or 0) > 0:
                # (and which of them: the lines of its usual rate, or the middle of lines that agree on none)
                read = S._ev(f).get("payer_rate_basis")
                expected, expected_basis = int(st["size_cents"]), SIZE_BASIS[S.MEDICAID_REFERRAL_SIZE].replace(
                    "for the code:", f"for the code ({read}):" if read else "for the code:")
            else:
                expected, expected_basis = owed, ("what the plan put on the patient for the missing referral (no rate of the plan's own "
                                                  "for the code is on file)")
        else:
            expected, expected_basis = owed, ("what the payer put on the patient on its 835, at most the charge less what any payer paid, "
                                              "less what EMA shows the patient paid")
            # (a bill to the patient has no last day; what goes to the payer before it does: 29 Dec 2026, a visit whose appeal ended that
            # day and whose page named the next statement cycle)
            asked = (st.get("ask_first") or {}).get("ask")
            fixed = answer_steps.correction(f, fx, t) if asked == "diagnoses" else {}
            if fixed.get("until"):
                deadline, basis = fixed["until"], FIRST_BASIS.get(fixed["way"])
            elif asked in ("network", "authorization", "as_second"):
                pass                    # (the claim worked again as in network, as authorized or as the second insurer: the item's own window with its payer)
            else:
                deadline, basis = None, "the plan that covered the day sets it: send the claim as soon as it is found" if asked == "plan" else \
                    "the next statement cycle"
    elif route == "bill_patient":
        action, steps, who, owed, extra = _bill_patient_step(f, fx, st, tot)
        buttons += extra
        expected, expected_basis = owed, ("the share the payer's own first answer, since reversed, put on the patient, less what EMA "
                                          "shows the patient paid" if isinstance(st.get("reversed_share"), dict) else
                                          "the share the first payer left, less what the patient paid: the patient's to pay, since the "
                                          "second payer " + ("paid nothing and left it to the patient too" if (S._ev(f).get("second_answer") or {}).get(
                                              "to_patient_cents") else "pays nothing on this patient's claims") if rule == "second_pays_nothing" else
                                          "the deductible the first payer left, less what the patient paid: the second payer's plan does not "
                                          "cover it" if rule == "second_skips_deductible" else
                                          "the patient's share the second payer paid and took back" if S._ev(f).get("second_payer") else
                                          "the patient's share on the 835" if owed else
                                          "a Medicaid member is not billed beyond the plan's copay")
        if (st.get("ask_first") or {}).get("ask") != "takeback":        # (a takeback asked about first is disputed inside the item's own window)
            deadline, basis = None, "the next statement cycle"
    elif route == "bill_secondary":
        ev = S._ev(f)
        second = _second_name(fx)
        first_payer = S.first_words(f)
        owed = int(f.get("shortfall_cents") or 0)
        share = ev.get("share") or "the patient's share"
        price = S.medicaid_price_words(ev, second)      # (a Medicaid plan asked for a service the first payer paid nothing on)
        price = f" {price}." if price else ""
        na = (st.get("work") or {}).get("new_answer") if rule == "second_needs_new_answer" else None
        from . import second_payer
        ahead = f", before {day(deadline)}" if deadline and str(deadline)[:10] >= t else ""        # (a day that has passed is none to send it by)
        two = second_payer.deductible_split(fx)
        asked = f"{usd(two[1])}, {two[2]}" if two else f"{usd(owed)}, {share}"        # (a deductible in it that is the patient's has a step of its own)
        said = None if na else second_payer.bill_step(fx, st, S.second_payer_named(fx)[0], deadline, t)
        if said:
            action = said[0] + price
            steps += said[1]
        elif na:
            # the second payer holds the first payer's older answer (states: P4 of the sweep): it gets the new one
            action = (f"Send {_poss(first_payer)} new answer of {day(na.get('date'))} to {second}: the patient's share is now "
                      f"{usd(na.get('share_cents'))} (it was {usd(na.get('was_cents'))} when {second} was billed).")
            steps.append(f"Send {second} a corrected claim (or the new EOB, as {second} asks) with {_poss(first_payer)} answer of "
                         f"{day(na.get('date'))} attached{ahead}.")
        elif ev.get("crossover"):
            action = (f"Ask {second} for its answer: {first_payer} {S.first_payer_left(f, share=share)}, and forwarded the claim, and nothing "
                      f"from {second} is on file.{price}" if ev.get("wholly_on_patient") else
                      f"Ask {second} for its payment: {first_payer} paid on {day(f.get('payment_date'))} and forwarded the claim, and nothing from "
                      f"{second} is on file ({asked}).")
            steps.append(f"Check {_poss(second)} portal or call about the claim; if it has no record of it, bill it from EMA with {_poss(first_payer)} "
                         "remittance attached.")
        elif ev.get("first_remittance") == "not on file":
            # the first payer's payment is in EMA alone (detect.run_secondary_ema_alone): its EOB says what it left, and whether
            # it sent the claim on to the second payer itself
            action = _first_eob_says(f, second)
            what = "answer" if ev.get("wholly_on_patient") else "payment"
            steps.append(f"{_poss(first_payer)} remittance is not on file here: get the EOB from its portal, or the paper one the {what} was "
                         f"posted from, and check the share it left. If it says the claim was forwarded to {second}, ask {second} for its "
                         f"{what} instead of sending the claim again.")
            steps.append(f"Send the claim to {second} from EMA with that EOB attached{ahead}; keep the acceptance report as proof of timely filing.")
        else:
            # (a part of the share the first payer paid itself since is off it: the second payer needs that payment's EOB too)
            since = ev.get("first_paid_since") or {}
            also = f" and paid {usd(since.get('cents'))} since" if since else ""
            action = (f"Bill {second}: {first_payer} {S.first_payer_left(f, share=share)}, and {second} is on file and was never billed.{price}"
                      if price else
                      f"Bill {second} for {asked.replace(', ', ' (', 1)}): {first_payer} "
                      + (f"put the whole allowed amount on the patient on {day(f.get('payment_date'))}{also}" if ev.get("wholly_on_patient") else
                         f"paid on {day(f.get('payment_date'))}{', paid ' + usd(since.get('cents')) + ' more since' if since else ''} and left it")
                      + f", and {second} is on file and was never billed.")
            steps.append(f"Send the claim to {second} from EMA with {_poss(first_payer)} remittance (its EOB) attached{ahead}; keep the acceptance "
                         "report as proof of timely filing."
                         if not since else
                         f"Send the claim to {second} from EMA with both of {_poss(first_payer)} EOBs attached, the one of "
                         f"{day(f.get('payment_date'))} and the one of its payment of {day(since.get('on'))}"
                         f"{ahead}; keep the acceptance report as proof of timely filing. "
                         "(Where that payment's remittance is not on file here, take its EOB from the paper check or the payer's portal.)")
        if price:
            steps.append(f"If {second} pays, post it: its payment is payment in full. If it refuses, find out why and work its answer. What "
                         f"it does not pay is written off: a Medicaid member is never billed for it.")
            steps += _second_odds_step(ev, second)
        elif ev.get("wholly_on_patient"):
            # the second payer covers a deductible or it does not: what each answer calls for, and which one to expect
            steps.append(f"If {second} pays, post it. If it leaves the {share.removeprefix('the ')} to the patient too, move it to the patient "
                         "in EMA and send one statement.")
            steps += _second_odds_step(ev, second)
        steps[:0] = second_payer.deductible_part(fx, S.second_payer_named(fx)[0])
        one, runs = second_payer.one_claim_words(ev), second_payer.run_by_words(ev, S.second_payer_named(fx)[0])
        if one:
            steps.insert(0, one)
        if runs:
            steps.append(runs)
        if not price and f.get("payer_kind") != "medicaid" and ev.get("second_payer_kind") != "medicaid" and second_payer.never_the_patients(fx):
            steps.append(second_payer.never_patient_words(fx))
        if ev.get("ema_entered_again"):
            # the remittance and the item name the claim EMA voided; the item's EMA link is the new claim's
            steps.append("EMA voided the claim this remittance answered and entered it again: bill the new claim, never the voided one "
                         "(Open in EMA opens the new one).")
        if ev.get("ema_wrote_off_share"):
            steps.append(f"EMA wrote the share off: reverse that write-off so the line shows {usd(owed)} open until {second} answers.")
        if (f.get("payer_kind") == "medicaid" or ev.get("second_payer_kind") == "medicaid") and not price:
            steps.append("Medicaid pays last: never bill the patient for what Medicaid covers.")
        who = "Biller"
        buttons += ["copy_instructions", "mark_billed"]
        expected, expected_basis = owed, _medicaid_basis(ev, second) or _share_basis(ev)
    elif route == "contract" and answer_steps.kind(f, fx) == "unpriced":
        # an HMO's $0 on a code it changed: one claim's own question first, with its day to dispute (the read of 24 Dec 2026)
        said = answer_steps.own(f, fx, t)
        action, steps, needs, who = said["do"], list(said["steps"]), list(said["needs"]), said["who"]
        buttons += ["copy_instructions", "log_outcome", "let_go"]
    elif route == "contract" and sig == token_drug.SIGNAL:
        # whose drug it was is the owner's to say; each claim it lists has its own last day, the item the last of them: the panel names
        # the next one (28 Dec 2026: a dose had three days left, under "By" and a day ten months on)
        said = token_drug.step(f, t)
        action, steps, needs, who = said["do"], list(said["steps"]), list(said["needs"]), "Owner"
        buttons += ["copy_instructions"]
        nearest = token_drug.next_day(f, t)
        if nearest and nearest != str(deadline or "")[:10]:
            deadline, basis = nearest, token_drug.next_basis(f, deadline, t)
    elif route == "contract":
        action = ("A contract or billing-policy question for the owner, not a claim to appeal: bring it to the payer's contract review with the "
                  "rates and volumes shown." if sig != "G2211_DENIED" else
                  "Decide whether to keep billing G2211 to this payer (from 2027 it becomes modifier B1).")
        who = "Owner"
        buttons += ["copy_instructions"]
        deadline, basis = None, "the agreement's renewal or notice date"
        if sig == "SECOND_RATE":
            got = _with_review_words(conn, f) if S._ev(f).get("with_review") else _companion_words(conn, f)
            if got:
                steps.append(got)
        if sig in S.WINDOWED_CONTRACT:
            steps.append(_claim_windows_words(f, st, t))
    elif route == "repricing":
        ev = S._ev(f)
        year, prev = ev.get("year") or f.get("year") or "its new", ev.get("previous_year") or "its earlier"
        n_all = int(ev.get("lines") or 0)
        n = int(ev.get("lines_open") if ev.get("lines_open") is not None and not _under_longer(st) else n_all)
        # the item's amount is every claim's (as a routine-rate review's); what can still be asked for is the claims inside
        # their windows (gap_live_cents)
        live = int(ev.get("gap_live_cents") if ev.get("gap_live_cents") is not None and not _under_longer(st) else (f.get("shortfall_cents") or 0))
        action = (f"Ask {grp} to reprocess the {n} claim{'s' if n != 1 else ''} listed at its {year} rates: it paid them on its {prev} "
                  f"fee schedule after its {year} rates took effect ({usd(live)} in all). One repricing request lists them all.")
        steps.append("Send the list (claim, date of service, code, amount paid, the rate owed) through the payer's portal or provider "
                     "line, and ask for one reference number for the whole request.")
        steps.append(_longer_claims_words(_under_longer(st)["date"], grp) if _under_longer(st) else
                     "Each claim keeps its own filing window: send only the claims still inside it"
                     + (f" ({n} of the {n_all} listed)." if n_all > n else "."))
        who = "Biller"
        buttons += ["copy_instructions", "mark_sent"]
        expected, expected_basis = live, f"the {year} rate less what was paid, claim by claim, for the claims still inside their windows"
    elif route == "policy":
        action, steps, who, pattern = _policy_step(f)
        buttons += ["accept_pattern", "copy_instructions"]
        deadline, basis = None, "the owner's decision; the lines still inside their window can be worked once EMA posts them as denials"
        expected, expected_basis = int(S._ev(f).get("inside_window_cents") or 0), "the write-offs still inside their window (EMA's postings)"
    elif route == "fees":
        who = "Billing lead"
        part = S._ev(f) if sig == "TAKEBACK" and S._ev(f).get("taken_part") else None
        two, posted = S.takeback_routes(f, st.get("deadline")), None
        if sig == "FEE_SKIM":
            action = "Ask the payer or its payment vendor for standard EFT with no fee, and for the fees withheld back."
        else:
            # what the payer's own remittance says leads, else why is the first thing to find out; and a biller is never asked to post what EMA
            # already shows (the hand read of 29 Dec 2026)
            posted, where = answer_steps.takeback_posted(f, fx), f"as a takeback on {_claim_it_was_for(f)}, so EMA's balance is right."
            post = _post_the_takeback(f, fx, posted)
            said = None if part or two else answer_steps.takeback_step(f, fx, deadline, post, t)
            if S.kept_on_its_check(f) and not two:
                action, steps = _kept_on_its_check_step(f, fx, int(f.get("shortfall_cents") or 0))
                if deadline:
                    steps.insert(2, f"{grp} says it was right to keep it: if it was not, dispute it by {day(deadline)}, and press Mark sent.")
                posted = True           # (nothing to post: the payment itself is what EMA has to take off)
            elif said:
                action, who = said["do"], said["who"]
                steps += said["steps"]
            elif part:
                action = (f"Find out why {grp} took back {usd(part.get('taken_cents'))} of this {usd(part.get('paid_cents'))} payment: match it to the "
                          f"payer's overpayment letter. If the cut is wrong, dispute it: {usd(f.get('shortfall_cents'))} is missing. "
                          + (post if posted else f"Either way post it in EMA {where}"))
            else:
                action = ("Match the takeback to the payer's overpayment letter; if it was not owed, dispute it"
                          + (f". {post}" if posted else f"; either way post it in EMA {where}"))
        if two:
            action, more = _takeback_routes_step(f, fx, two, t, post)
            steps += more
            if two.get("dispute_last") and t > two["dispute_last"]:
                deadline, basis = two["claim"], two["basis"]        # the one request left, dated by its own limit
        if part:
            steps += _taken_part_sums(f, part, fx)
            expected, expected_basis = int(f.get("shortfall_cents") or 0), ("what the payer usually allows for the service less what the "
                                                                            "takeback left of it")
        claim = (S._ev(f).get("claim_until") or {}) if sig == "TAKEBACK" and not two else {}
        if claim.get("date") and t <= str(claim["date"])[:10]:
            # a claim's limit that closes before the dispute's (a takeback late in the claim's 12 months): named while it runs
            action += f" If the claim was wrong, send a corrected or new claim by {day(claim['date'])}."
            steps.append(f"The limit for the claim: {_short(claim.get('basis') or '', 200)}.")
        buttons += (["build_packet", "copy_instructions", "mark_sent"] if sig == "FEE_SKIM" else
                    ["copy_instructions", "mark_sent"] if posted else ["copy_instructions", "mark_posted", "mark_sent"])
    elif route == "call":
        action, steps, who = _call_step(conn, f, fx, st, t)
        buttons += ["copy_instructions", "log_outcome"]
        if rule == "person_billed_paid":
            buttons = ["log_outcome", "copy_instructions"]
        if rule == "cant_check_patient":
            # the share the payer put on the patient, which RemitWatch cannot see paid or not: its dollars are the can't-check
            # money, and the two ways out are a person's (Billed the patient after checking EMA, or Done)
            sh = st.get("patient_share") or S.patient_share(fx)
            buttons = _patient_denial_buttons(str(f.get("carc") or ""))
            expected, expected_basis = int(sh.get("cents") or 0), ("what the payer put on the patient on its 835; RemitWatch cannot see "
                                                                   "whether the patient paid it")
            deadline, basis = None, "the next statement cycle, once EMA shows the share still open"
            proof = st.get("proof") or {}
            if proof.get("sent_cents"):
                # (its payment went to the patient: a bill is one of the ways out only where the patient may be billed for it)
                never = S.never_billed_the_payers_part(f, proof)
                buttons = ["mark_done", "copy_instructions"] if never else ["billed_patient", "mark_done", "copy_instructions"]
                expected, expected_basis = int(proof.get("patient_cents") or 0), (
                    "what the payer sent to the patient" + (", and the patient's own share still open" if proof.get("share_cents") else "")
                    + "; RemitWatch cannot see whether the patient paid the practice")
                basis = "none on file: the patient's account in EMA decides" if never else basis
        if rule in ("follow_up_due", "work_stale", "person_reported_follow_up"):
            deadline, basis = (st.get("follow_up_on") if (st.get("follow_up_on") or "") >= t else t), "the follow-up is due"
        elif rule == "work_answered" and (st.get("answer_window") or {}).get("date"):
            aw = st["answer_window"]
            # (past a limit nobody confirmed, no day is known to act by: usual_limit)
            deadline, basis = (None, None) if (st.get("late_window") or {}).get("unconfirmed") else (aw["date"], aw["basis"])
            # the request its step asks for may end first (counted from an earlier answer, or a corrected claim's own limit): that day, then
            said = _answered_own(f, fx, st, t)
            upheld = bool(said and said["packet"] and (st.get("work") or {}).get("kind") == "appeal")      # (that step is the next level, _call_step)
            if said and not upheld and t <= str(said.get("until") or "")[:10] < str(deadline)[:10]:
                deadline, basis = _one_day(said, deadline, basis, t)
    elif route == "eob_first":
        # the reason EMA posted (or the weekly exports hold) says what the step is, as a remittance's would (ema_only)
        said = answer_steps.own(f, fx, t)
        # open only under a later window: that window's day, never the one that has passed (the comparison of 25 Dec 2026)
        late_day = (st.get("late_window") or {}).get("date")
        if late_day:
            deadline, basis = str(late_day)[:10], st["late_window"].get("basis")
        if said:
            action, own_steps, who = said["do"], list(said["steps"]), said["who"]
            if said["kind"] in answer_steps.OTHER_CLOCK:
                deadline, basis = said["until"], said["basis"]
            elif not late_day:
                deadline, basis = _one_day(said, deadline, basis, t)
        else:
            action, own_steps = _reasons_step(conn, ema_only.as_answered(f, fx) or f, fx, st, t)
        steps += own_steps
        if not said or said["kind"] != "no_reason":
            steps.append(ema_only.posted_words(f))
        zero = next((p for p in sorted(fx["ema"]["pays"], key=lambda p: p["posted"] or "") if not p.get("in_835") and p.get("check_tail")), None)
        era = _era_request(conn, fx, {"check_tail": zero["check_tail"], "payer": zero.get("payer"), "rule": "eob_first"}) if zero else None
        buttons += ["copy_instructions", "mark_sent"]
        if era:
            steps.append(era)
            buttons.append("request_era")
    elif route == "cob" and ownstep:
        # the coverage was not in effect that day (26, 27): find the plan that was, never "another plan pays first" (CO-22)
        action, steps, who = ownstep["do"], list(ownstep["steps"]), ownstep["who"]
        buttons += ["copy_instructions", "log_outcome", "mark_billed"]
    elif route == "cob":
        action, steps, who, expected = _cob_step(f, fx, story, expected)
        if not _cob_first(f, fx):      # (a second payer's share keeps the item's own amount and basis)
            expected_basis = "the 835's allowed amount for the visit"
        buttons += ["copy_instructions", "log_outcome", "mark_billed"]
    elif route == "corrected" and ownstep and (not late or as_open) and rule != "second_payer_share":
        # an answer with a step of its own (answer_steps): a claim Medicare returned, a diagnosis it did not accept, a document
        # it asked for. Its last day is that request's own (point 6 of the read of 24 Dec 2026)
        action, steps, needs, who = ownstep["do"], list(ownstep["steps"]), list(ownstep["needs"]), ownstep["who"]
        if rule == S.NOTHING_SENT_RULE:
            # a follow-up date that passed with no claim sent since the payer's answer (states.nothing_sent_since)
            steps.insert(0, _NOT_A_CALL.format(grp))
        buttons += ["copy_instructions", "mark_sent"] + (["build_packet", "upload_note"] if ownstep["packet"] else [])
    elif route == "corrected" and ownstep and late and late.get("process") == "corrected" and rule != "second_payer_share" \
            and (answer_steps.clerical(f, fx) or _corrected_change(f, fx, tail=False).startswith(AS_CODES_SAY)) \
            and answer_steps.corrected_limit(f, t)["state"] in ("open", "about"):
        # open only for a corrected claim: the reason's own fix still says what to put right (the comparison of 24 Dec 2026: five
        # refusals over an enrollment told to "correct the claim as the codes say"), and what has closed comes under it
        action, steps, needs, who = ownstep["do"], [_late_lead(st, f), *ownstep["steps"]], list(ownstep["needs"]), ownstep["who"]
        buttons += ["copy_instructions", "mark_sent"]
    elif route == "corrected":
        action = _corrected_change(f, fx) + "."
        unknown = answer_steps.corrected_limit(f, t)["state"] == "unknown" and sig not in ("REJECTED_PRE_PAYER", "NOT_SENT")
        if unknown:
            # only the participation agreement says until when: the likely request by the usual limit, and how to check
            # (never the dispute's day as the corrected claim's own)
            sending = answer_steps.correction(f, fx, t)
            if sending["way"] != "corrected":           # (else the action names the frequency and the payer's claim number)
                action = f"{_corrected_change(f, fx, tail=False)}; then {sending['clause']}."
                steps += sending["steps"]
        # sweep fix 3 (B): a second payer that asked for the first payer's payment information is sent the claim again with
        # that payer's EOB, worth only the share the first payer left (states._second_payer_share_state)
        sp = st.get("second_share") if rule == "second_payer_share" else None
        if isinstance(sp, dict):
            first_ = sp.get("first") or "the first payer"
            action = (f"Send {grp} the claim again with {_poss(first_)} EOB attached (it asked for the primary's payment information): "
                      f"{first_} paid first ({usd(sp.get('paid'))}, posted in EMA only), and {grp} can owe only the share {first_} left, "
                      f"{usd(sp.get('left'))}.")
            expected, expected_basis = int(sp.get("left") or 0), (f"the share the first payer left: EMA's charges less {_poss(first_)} "
                                                                  "payment and write-downs and what the patient paid")
        if S.no_appeal(f):
            steps.append("Kentucky Medicaid takes no appeal of an ordinary claim denial (907 KAR 1:671): send a corrected or new claim with "
                         "what the denial asks for within 12 months of the date of service (907 KAR 1:673), or within 6 months of "
                         "Medicare's answer where Medicare answered it first and that is later (907 KAR 3:005).")
        medicare_fix = f.get("payer_kind") == "medicare" and sig not in ("REJECTED_PRE_PAYER", "NOT_SENT") and not isinstance(sp, dict)
        g79 = S._ev(f).get("global_79") if medicare_fix else None
        if medicare_fix:
            from . import appeals
            nxt = appeals.next_step(dict(f, evidence=S._ev(f)))
            if isinstance(g79, dict) and g79.get("code") and not followup.sister(f) \
                    and appeals._medicare_route(dict(f, evidence=S._ev(f))) == "reopening":
                # the 79 left off one line (detect.global_79_twin): the reopening says what it changes and why
                code_ = f.get("procedure_code") or "the line"
                said = _carcs(fx) + (f" with {g79['remark']}" if g79.get("remark") else "")
                staged, ret = _staged_words(f)
                nxt = (f"Ask {grp} for a reopening to add modifier 79 to {code_}: a clerical error, within a year of the remittance. "
                       f"{grp} denied {code_} as inside another surgery's global period ({said}), and {g79['code']}-79 on the same "
                       f"claim, which it paid, says the procedures of this visit were unrelated to that surgery. If the note shows "
                       f"{code_} was {staged}, ask for 58 instead, or {ret}.")
            else:
                g79 = None
            if nxt:
                action = nxt
        if late and late.get("process") == "corrected":
            action = _late_lead(st, f) + action
        if "N382" in {x.strip() for x in str(f.get("rarc") or "").split(",")} and sig != "DENIED_MISSING_INFO":
            # the remark of a patient identifier the payer could not match (the judge's reads of 11 Dec 2026: a Medicare ID that
            # changed): the new claim carries the one the payer knows
            which = "Medicare ID" if f.get("payer_kind") == "medicare" else "member ID"
            steps.append(f"N382 says the patient's identifier on the claim was not valid: put the patient's current {which} on the claim "
                         f"(from an eligibility check, or the ID on a later claim {grp} paid for this patient).")
        # (a coder reads the note for what the corrected claim changes: a code, a modifier, a diagnosis)
        who = "Coder, then the biller" if sig in ("DENIED_MISSING_INFO", "DENIED_CODING", "DENIED_MISSING_MODIFIER", "EM_BUNDLED_MOD24",
                                                  "EM_BUNDLED_MOD25", "EM_BUNDLED_MOD57_MAJOR", "PROCEDURE_BUNDLED") else "Biller"
        buttons += ["copy_instructions", "mark_sent"]
        if medicare_fix:
            from . import appeals
            mroute = appeals._medicare_route(dict(f, evidence=S._ev(f)))
            if mroute == "new_claim":
                if rule == S.NOTHING_SENT_RULE:
                    # a follow-up date that passed with no claim sent since the payer's answer (states.nothing_sent_since)
                    steps.insert(0, f"Do not call {grp}: no claim went out after its answer, so nothing is at the payer to follow up. Send the new "
                                    "claim.")
                change = _corrected_change(f, fx, tail=False)
                if not change.startswith(("Supply what the remark asks for", "Correct the claim as the reason")):
                    steps.append(f"What the new claim fixes: {change[:1].lower() + change[1:] if change[1:2].islower() else change}.")
                steps.append("Send it from EMA through the clearinghouse as a new claim and keep the acceptance report (proof of timely filing).")
            elif mroute == "reopening":
                redet = next((c["date"] for c in clocks if c["process"] == "appeal" and c["date"] and c["date"] >= t), None)
                # (a reopening does not stop the appeal's clock, and Medicare's refusal to reopen cannot be appealed: both days are said, as
                # everywhere else a reopening is asked for. 31 Dec 2026: these steps gave neither)
                steps.append(f"Ask for the reopening on {_mac_portal(f)} or by phone; write its reference number in Mark sent."
                             + (answer_steps.correction(f, fx, t).get("hurry") or ""))
                if g79 and redet:
                    steps.append(f"If {grp} refuses the reopening, file a redetermination by {day(redet)} with the operative note showing "
                                 f"{f.get('procedure_code') or 'the line'} was unrelated to the earlier surgery; Medicare takes no faxed "
                                 "redeterminations.")
                if g79:
                    # once Medicare pays its 80 percent, the 20 percent coinsurance is the secondary payer's or the patient's (the
                    # judge read of 11 Dec 2026): the supplement Medicare crossed the claim over to, EMA's secondary payer, or a check
                    xo = next((x.get("crossover") for x in fx["r835"]["rows"] if x.get("crossover")), None)
                    sec = next((ln.get("secondary_payer") for ln in fx["ema"]["lines"] if ln.get("secondary_payer")
                                and str(ln.get("secondary_payer")).strip().lower() not in ("none", "-", "")), None)
                    # a Qualified Medicare Beneficiary (Medicare's own remark on the bill's lines or claims) owes no Medicare
                    # deductible, coinsurance or copayment: it is never billed to the patient (review 2 of 12 Dec 2026)
                    qmb = sorted({c for x in list(fx["r835"]["rows"]) + list(fx["r835"].get("day_rows") or [])
                                  for c in list(x.get("rmk") or []) + list(x.get("crmk") or []) if c in QMB_RARCS})
                    steps.append(f"Once {grp} pays it, its 20 percent coinsurance goes to {xo} on Medicare's crossover, as the claim's "
                                 "first answer did: check that it arrives." if xo else
                                 f"Once {grp} pays it, bill its 20 percent coinsurance to the secondary payer, {sec}." if sec else
                                 f"Once {grp} pays it, never bill its 20 percent coinsurance to the patient: Medicare's remittance marks "
                                 f"the patient as a Qualified Medicare Beneficiary ({', '.join(qmb)}), who owes no Medicare deductible, "
                                 "coinsurance or copayment. Bill it to the patient's Medicaid." if qmb else
                                 f"Once {grp} pays it, bill its 20 percent coinsurance to the patient's secondary payer, if the patient "
                                 "has one, or to the patient.")
            else:
                steps.append(f"File the redetermination on {_mac_portal(f)} or by mail, with the records the remark asks for; "
                             "Medicare takes no faxed redeterminations.")
        else:
            # (past a limit nobody confirmed the claim still goes as any other that never reached the payer, with no day to name)
            guess = bool((st.get("late_window") or {}).get("unconfirmed"))
            by = None if guess else deadline
            never = unanswered.says(f, by, t) if sig in ("REJECTED_PRE_PAYER", "NOT_SENT") and (guess or not late) else None
            if never:
                # (never "send the corrected claim": there is no claim at the payer to correct)
                action = never
                steps += unanswered.steps(f, by, t) or []
            else:
                steps.append("Keep the clearinghouse's acceptance report (proof of timely filing)." if unknown and sending["way"] != "corrected" else
                             "Send it from EMA through the clearinghouse and keep the acceptance report (proof of timely filing).")
                if unknown and sending["way"] == "corrected":
                    steps.append(sending["limit"])          # until when, and what comes past it (point 6 of the read of 24 Dec 2026)
    elif route == "rate":
        chk = _short_check(conn, fx)
        units, most, doctor, own_fee = S.units_short(f), S.units_most(f), S.physician_ask(f), S._ev(f).get("default_share")
        # the price asked for: the plan's own where it has one (plan_price), a later procedure's share where that was cut again
        price = ("this plan's own price" if S._ev(f).get("plan_price_cents") else
                 f"{S._ev(f)['policy_pct']:.0%} of its usual rate, a second procedure's share," if S.cut_twice(f) else "its usual rate")
        action = f"Ask {grp} to {S.units_ask(f) or doctor}." if units or doctor else (
                 f"Ask {grp} to reprocess {f.get('procedure_code')} at {price} ({usd(f.get('expected_cents'))}); one request can list "
                  "every claim for the code.")
        if _on_patient(f):
            steps.append(_on_patient_words(f, grp, fx))
        if units and units.get("limit"):
            steps.append(f"Check the note first: it should show at least the {units['limit']} units {grp} allows in a day. RemitWatch asks "
                         f"for no more than those: {grp} paid {units['limit']} units on every other claim that billed more.")
        elif units and units["held"]:
            steps.append(f"Check the note first: it should show the {units['billed']} units billed.")
            steps.append(f"Tell {grp} what went wrong: {plan_price.why_short(S._ev(f), usd, day)[len('That is '):]}")
            if most:
                steps.append(f"Ask whether the plan has a limit on units a day: {most}.")
        elif units:
            steps.append(f"Check the note first: it should show the {units['billed']} units billed. If it shows only the "
                         f"{units['allowed']} the payer allowed, let it go." if units["allowed"] is not None and not units["rest"] else
                         f"Check the note first: it should show the {units['billed']} units billed.")
            if most:
                steps.append(f"Ask whether the plan has a limit on units a day: {most}. If it has one, ask for it in writing, and "
                             "whether it pays more units with the note.")
        elif doctor:
            steps.append("Check in EMA that a physician gave the service, as the claim says.")
            steps.append(f"If {grp} has the clinician on file as a PA or NP, have that corrected first: until then it pays the next claims "
                         "the same way.")
        elif S._ev(f).get(part_cut.SAID_WHY):
            action, steps = part_cut.said_step(S._ev(f)[part_cut.SAID_WHY], f.get("procedure_code"), grp, usd)
        elif own_fee:
            steps.append(f"The argument: {grp} has a fee for this code and paid it on {own_fee['n']} other claim{'s' if own_fee['n'] != 1 else ''}, the last "
                         f"on {day(own_fee['paid_on'])}. It paid this one {own_fee['percent']}% of the charge instead.")
        elif S._ev(f).get("facility_price"):
            steps.append("Look at the place of service on the claim as sent. If it names a hospital or a surgery center (22 or 24) and the "
                         "service was in the office, send a corrected claim with 11 instead of this request. If it says 11, send this request.")
        elif chk and chk["kind"] in ("top_cut", "cut_twice"):
            steps.append(f"The argument: {chk['text']}.")
        elif not _takes_the_cut(f.get("procedure_code")):
            steps.append("Check first that no facility rate (a surgery-center day) explains it.")
        else:
            steps.append("Check first that no multiple-procedure reduction (a higher-valued procedure the same day) or facility rate (a "
                         "surgery-center day) explains it.")
        if len(steps) and steps[-1].startswith("Check first that no") and price == "its usual rate":
            # (nothing on file explains the price: the contract may; the read of 24 Dec 2026)
            if not units and not doctor:
                action = (f"Ask {grp} which fee schedule priced {f.get('procedure_code')}. If it was not the one in this practice's contract, ask it to reprocess "
                          f"{f.get('procedure_code')} at its usual rate ({usd(f.get('expected_cents'))}); one request can list every claim for the code.")
            steps.append(f"Then ask {grp}, once for the whole claim, which fee schedule priced it. The practice's contract for this plan: the price stands, let "
                         "it go. Another one: send the request.")
        steps.append("Once it is sent, mark every claim it lists as sent: tick them in the Worklist and press Mark sent. A claim left out stays "
                     "in Work now and gets asked for again.")
        who = "Biller"
        buttons += ["build_packet", "copy_instructions", "mark_sent"]
    elif route == "decide":
        if newest is not f and ownstep:
            action, steps, who, extra = _own_choice(ownstep, ["copy_instructions", "log_outcome", "let_go"])
        else:
            action, steps, who, extra = _decide_step(conn, f, fx, st, t)
        if "build_packet" in extra and not has_letter(f):
            steps = [*steps, NO_LETTER]
        if rule == S.NOTHING_SENT_RULE:
            steps = [_NOT_A_CALL.format(grp)] + steps
        buttons += extra
        if ownstep and action == ownstep["do"]:
            needs = list(ownstep["needs"])
    elif ownstep and (as_open or not late and not (st.get("late_window") or {}).get("process") == "appeal"):
        # an answer with a step of its own (answer_steps): the appeal, where it asks for one, comes after what it says to do first
        action, steps, needs, who = ownstep["do"], list(ownstep["steps"]), list(ownstep["needs"]), ownstep["who"]
        if rule == S.NOTHING_SENT_RULE:
            steps.insert(0, _NOT_A_CALL.format(grp))
        if ownstep["packet"]:
            steps.append(f"Build the appeal packet here: it writes the letter and holds the papers. {_appeal_how(f)}")
            buttons += ["build_packet"]
            buttons += ["attach_note"] if _note_on_file(conn, f) else (["find_note"] if _modmed_configured() else [])
            buttons += ["upload_note"]
            ok, why = _fax_number(conn, f)
            if ok:
                buttons.append("fax_payer")
                steps.append(why)
            else:
                steps.append(_appeal_channel(f) + (f" {why}" if why and "Faxes page" in why else ""))
        buttons += ["copy_instructions", "mark_sent"]
    else:
        needs, argument = _appeal_needs(conn, f, fx)
        cut = S.sentence_end(argument, semicolon=False)
        first_sentence = [argument[:cut], argument[cut + 2:]] if cut is not None else [argument]
        action = _note_first(f, first_sentence[0], f"appeal to {grp}") or f"Appeal to {grp}: {first_sentence[0].rstrip('.')}."
        lead = "" if late and not as_open else followup.lead(f)
        if lead:
            # refused as part of a surgery's follow-up period without the modifier that says it was not: that change first
            action = f"{lead}: {first_sentence[0].rstrip('.')}."
            steps.extend(followup.lead_steps(f, _mac_portal(f)))
        steps.extend(followup.appeal_lines(f))
        if (sig.startswith("DOWNCODE") or sig == "CODE_CHANGED") and not lead and first_sentence[0].startswith("The note supports "):
            # nobody has read the note yet: a coder does, before anything says that it supports the level (the read of 24 Dec 2026)
            said, _c, test = first_sentence[0].rstrip(".").partition(": ")
            action = f"Have a coder check the visit note. {said} ({test}): appeal to {grp}. It does not: let it go with that reason."
            done = [c for c in _beside_codes(f, fx) if c in GLOBAL_DAYS]
            if done:
                # the usual work around a procedure is in the procedure's price, never in the visit's level (the third comparison, 25 Dec 2026)
                steps.append(f"The claim also has {surgery_days._and(done)} for that day: count only the visit's own work toward {f.get('billed_code') or f.get('procedure_code')} "
                             "(a problem of its own, or the decision for the surgery), and mark those lines of the note.")
        if S.paid_as_billed(f):
            mods_ = ",".join(m.strip() for m in str(f.get("modifiers") or "").split(",") if m.strip())
            billed = f"{f.get('procedure_code')}-{mods_}" if mods_ else f.get("procedure_code")
            action = f"Ask {grp} to reprocess {billed} as billed, with the visit note: {first_sentence[0].rstrip('.')}."
        if f.get("payer_kind") == "medicare" and not lead:
            action += " Medicare contractors take no faxed redeterminations: file it on the contractor's portal or by mail."
        # a denial a corrected claim fixes, past the payer's corrected-claim limit and inside its window to dispute the answer
        # (states.legal_route, or states.dispute_after_correction for an item analysed before detection kept that route): the
        # dispute, whatever rule decided the state. A person's Started keeps the dispute, and its last day is still the one to
        # act by (route_of reads the same later window)
        lw = st.get("late_window") or {}
        dispute = f.get("actionable") == "correct_and_resubmit" and lw.get("process") == "appeal" and bool(lw.get("date"))
        if (late and late.get("process") == "appeal" and not as_open) or dispute:
            action = _late_lead(st, f) + (_note_first(f, first_sentence[0], f"dispute it with {grp}")
                                          or f"Dispute it with {grp}: {first_sentence[0].rstrip('.')}.")
            if dispute and not late:
                deadline, basis = lw["date"], lw.get("basis")
        if dispute and _agreement_limit(f):
            # the limit on file is a common one, not the agreement's (codes.CORRECTED_RULES 'agreement'): a corrected claim may
            # still be on time, and is the better fix where it is (the review of 11 Dec 2026, L2)
            change = _corrected_change(f, fx, tail=False)
            change = change[:1].lower() + change[1:] if change[1:2].islower() else change
            steps.append(f"First check the corrected-claim limit in {_poss(grp)} participation agreement. If it has not passed, send the "
                         f"corrected claim (frequency 7) instead, then press Mark sent: {change}. If it has, file the dispute.")
        steps += [f"Build the appeal packet; it needs {', '.join(needs)}."]
        if _on_patient(f):
            # a visit allowed at a lower level's rate with all of it on the patient (build 1): where its gap goes once reprocessed
            steps.append(_on_patient_words(f, grp, fx))
        if len(first_sentence) > 1:
            steps.append(IN_FULL + argument)
        steps += [_appeal_how(f), "Read the letter, fill anything in brackets, then send it."]
        who = "Coder reads the note, then the biller sends it" if any("note" in n for n in needs) else "Biller"
        buttons += ["build_packet"]
        buttons += ["attach_note"] if _note_on_file(conn, f) else (["find_note"] if _modmed_configured() else [])
        buttons += ["upload_note"]
        ok, why = _fax_number(conn, f)
        if ok:
            buttons.append("fax_payer")
            steps.append(why)
        else:
            steps.append(_appeal_channel(f) + (f" {why}" if why and "Faxes page" in why else ""))
        buttons += ["copy_instructions", "mark_sent"]
    working = route in ("appeal", "corrected", "rate", "decide", "call", "cob") and st["work_state"] == "work_now"
    if working:
        # what else the item's line needs, whatever the route
        un = _unposted(fx)
        if un:
            steps.insert(0, f"First post {_poss(grp)} remittance of {day(un['date'])} in EMA (check ending {un.get('check_tail') or '?'}; paid "
                            f"{usd(un['paid'])}; {', '.join(f'{g}-{c} {usd(a)}' for g, c, a in un['adj']) or 'no reasons'}): EMA has not posted "
                            "it, so EMA's A/R still shows the claim as pending.")
            buttons.append("mark_posted")
        early = S.early_late_filing(fx)
        if early and not early.get("limit") and (o.get("written_off") or 0) > 0:
            # the same, where the payer's window to answer its own refusal is what is still open
            steps.insert(0, f"EMA wrote this off as late filing on {day(o.get('outcome_on'))} ({', '.join(o.get('carcs') or []) or 'CO-29'}), "
                            f"but no remittance says it was late: work {_poss(grp)} own refusal, and no proof of timely filing is needed. "
                            f"When you send it, reverse EMA's write-off of {usd(o.get('written_off'))} so the line shows open until the "
                            "payer answers.")
        elif early and (o.get("written_off") or 0) > 0:
            # the practice's own late-filing write-off while the payer's filing limit is open (states.early_late_filing): the
            # money is still owed, so the write-off comes off when the claim goes
            steps.insert(0, f"EMA wrote this off as late filing on {day(o.get('outcome_on'))} ({', '.join(o.get('carcs') or []) or 'CO-29'}), "
                            f"but no remittance says it was late and {_poss(grp)} filing limit for the service is {day(early['limit'])}: "
                            f"the write-off was early. When you send it, reverse EMA's write-off of {usd(o.get('written_off'))} so the line "
                            "shows open until the payer answers.")
        mc = S._ev(f).get("medicaid_check_first") if sig == "NO_ANSWER" else None
        if isinstance(mc, dict):
            # a claim to a Medicaid plan as a later payer whose own rate less what was paid before it is below the share the
            # payer before it left ($0, or a part): release 1 keeps it at its size before the rule for a person's check of the
            # plan's answer (the lead's decision of 14 Dec 2026), and the step says so first
            plan = mc.get("plan") or grp
            owed, sh = int(mc.get("owed_cents") or 0), mc.get("share_cents")
            owe = usd(owed) if owed > 0 else "$0"
            per = "; ".join(f"{r[0]} {usd(r[2])} less {usd(r[3])} paid" for r in (mc.get("lines") or [])[:6] if len(r) >= 5)
            below = f", less than the {usd(sh)} share" if owed > 0 and sh is not None else ""
            action = f"Check first: by its own rate, {plan} owes {owe} on this claim{below}; read its answer before anyone is billed. " + action
            steps.insert(0, f"Look up {_poss(plan)} answer on its portal or call it before anyone is billed. By its own rate on its own "
                            f"remittances it owes {owe} here" + (f" ({per})" if per else "") + f". It paid {owe} as its rate less the "
                            "payment: let the " + ("rest of the " if owed > 0 else "") + "share go with that reason; a Medicaid member "
                            "is not billed for it. It paid more, or has no record of the claim: go on with the steps below.")
            size = mc.get("size_cents")
            if size is not None and expected == int(size):
                # (the item's amount is its size before the rule, never the rule's figure: said as what it is)
                head = {"share": "the share the payer before it left the patient", "charge": "the claim's charge"}.get(
                    str(mc.get("size_by")), f"the claim at {_poss(grp)} rates" + (
                        f", below the {usd(sh)} share the payer before it left the patient" if sh is not None else ""))
                expected_basis = f"{head}, as before the Medicaid rule; by its own rate {plan} owes {owe} on this claim, so its answer decides"
        if o.get("outcome") in WRITE_OFFS and route in ("appeal", "corrected", "call", "decide") and f.get("category") in ("denial", "bundling") \
                and (o.get("written_off") or o.get("contractual_routine")) and rule != S.SENT_TO_PATIENT_RULE:
            # a decision may end in a request to the payer (an authorization found, a reprocess): the same reversal, said as a condition
            steps.append(f"{'If' if route == 'decide' else 'When'} you send it, reverse EMA's write-off of "
                         f"{usd(o.get('written_off') or o.get('contractual_routine'))} ({', '.join(o.get('carcs') or []) or 'the denial'}) "
                         "so the line shows open until the payer answers.")
        reopen = _clerical_remark_step(f, clocks, st) if not late else None
        if reopen:
            steps.append(reopen)
        # (a share a second payer owes: the record read here is the first payer's, which has paid its part already. A claim that goes to
        # another plan: the refusing payer's record says nothing of that plan, 29 Dec 2026: "the odds are good, so file it now")
        by = st.get("send_by")
        if route in ("appeal", "corrected", "rate", "decide") and rule not in S.CHECK_RULES and f.get("signal") != "SECONDARY_NOT_BILLED" \
                and (not by or by.get("again")):
            # how such a refusal was paid once the claim went out again, by the practice's own claims and answers; else its record in general
            rs = what_worked.words(f, fx, grp) or _recovery_step(f, rec)
            if rs and not (rec.get("paid") == 0 and route == "appeal" and rs == _recovery_step(f, rec) and _payer_paid_like(conn, f)):
                steps.append(rs)
        if deadline and rule not in ("follow_up_due", "work_stale", "person_reported_follow_up") and not late:
            left = S._days(t, deadline)
            legal = st.get("legal_deadline")
            if left is not None and left < 0 and legal and legal >= t:
                lleft = S._days(t, legal) or 0
                go = "send it now" if route in ("appeal", "rate", "corrected") else "act now"
                when = "today is the last day" if lleft <= 0 else f"{lleft} day{'s' if lleft != 1 else ''} left"
                action = f"The safe date passed on {day(deadline)}, but {_later_day(grp, legal, f.get('deadline_basis'), f' ({when})')}: {go}. " + action
            elif left == 0:
                action = f"Today is the last day ({day(deadline)}): do it today. " + action
            elif left is not None and 0 < left <= 7:
                action = f"Only {left} day{'s' if left != 1 else ''} left (by {day(deadline)}): do it today. " + action
        if late:
            deadline, basis = late["date"], late["basis"]
            other = _open_answer(st, t)
            if other and other["date"] < deadline:
                deadline, basis = other["date"], other.get("basis")     # the other payer's window closes first
    for p in _plb_unbooked(fx):
        if rule == "credit_unposted_takeback":
            break
        if (p["cents"] or 0) <= 0:
            continue            # the payer gave money back: no takeback to post
        if S.kept_on_its_check(f) and str(p["date"] or "")[:10] == str(S._ev(f)["taken_back"].get("date"))[:10]:
            continue            # (the payment that check says it made never came: the steps say what to do with it in EMA)
        # (the takeback's own steps said so without its day and amount: said once)
        steps = [x for x in steps if not x.startswith("Either way post the takeback in EMA on ")]
        steps.append(f"{_kept_by(p)} took back {usd(abs(p['cents']))} on {day(p['date'])} (provider-level adjustment {p['reason']} naming this "
                     + ("claim). EMA had posted it under that check, and the posting was taken off again: post it again, so that EMA's balance is right."
                        if p.get("off") else
                        "claim) and EMA shows no takeback on this line: post the takeback in EMA on this claim so its balance is right."))
        buttons.append("mark_posted")
    if st["work_state"] == "work_now" and route in ("decide", "corrected", "appeal", "call", "eob_first") and rule not in S.CHECK_RULES:
        # (a refusal of the payer that got the claim second: the first payer's answer goes with whatever is sent)
        from . import second_payer
        own = (second_payer.own_deductible_step(fx) or second_payer.order_step(fx)) if route == "decide" else None
        elsewhere = "the plan that covered the day" if answer_steps.kind(f, fx) in answer_steps.ANOTHER_PLAN else None
        with_it = None if own else second_payer.behind_step(fx, " ".join([action] + [s for s in steps if s]), elsewhere)
        if own:
            action, steps, who = own            # (its plan's own deductible or copay, or the order of the payers it does not know)
        if with_it:
            steps.insert(0, with_it)
    na = st.get("note_answered") or {}
    if na and st["work_state"] == "work_now":
        # an undated A/R note of a resubmission the 837s place at the claim the payer already answered (states.
        # note_of_answered_send): a fix sent through the payer's portal leaves no 837, so the claim history is checked first
        steps.insert(0, f"First check the claim's history in EMA: the A/R's billing note about a resubmission has no date of its own, "
                        f"and the 837s show the claim of {day(na.get('sent'))} that {grp} answered on {day(na.get('answer'))} and none "
                        f"sent after it (they run to {day(na.get('feed_to'))}). If a claim went to {grp} after that answer (through its "
                        "portal), Log what happened > In process.")
    if (st["work_state"] == "work_now" and route in ("decide", "corrected", "appeal", "call") and rule not in S.CHECK_RULES
            and f.get("category") in ("denial", "bundling")):
        # the payer gives another reason for the refusal and says beside it that a modifier is missing: whatever goes out needs it
        too = answer_steps.modifier_too(f, fx, " ".join([action] + [s for s in steps if s]))
        if too:
            steps.insert(0, too)
    sib = _siblings(conn, f)
    if sib and st["work_state"] in ("work_now", "waiting"):
        both = not all(x.get("waits") for x in sib)
        steps.append(f"Also {'open' if both else 'listed'} on this visit: {_sibling_words(sib)}." + (" Work them together." if both else ""))
    if url:
        buttons.append("open_in_ema")
    # write-off decisions only through the owner's policy table or a person's Let go with a reason
    if (st["work_state"] == "work_now" and o.get("pattern") and o.get("outcome") in WRITE_OFFS and f.get("category") in ("denial", "bundling")
            and route in ("appeal", "corrected", "decide", "call") and rule != S.SENT_TO_PATIENT_RULE         # (paid, to the patient: nothing refused)
            and not cancelled.of(f)):           # (written off with the answer to the practice's own cancellation: that reason is no refusal to accept)
        buttons.append("accept_pattern")
        pattern = o["pattern"]
        steps.append(f"{POLICY_STEP}, Accept this pattern ({_pattern_words(o['pattern'])}); otherwise work it. "
                     "A single item is let go only by a person, with a reason.")
    if st["work_state"] == "work_now" and "let_go" not in buttons and rule not in S.CHECK_RULES and route not in ("post", "policy"):
        buttons.append("let_go")
    last_day = max(d for d in (deadline, st.get("legal_deadline"), (late or {}).get("date")) if d) if (
        deadline or st.get("legal_deadline") or late) else None
    appeal_ok = route in ("appeal", "rate") and st["work_state"] == "work_now" and not appeal_block and not (last_day and last_day < t)
    lw = st.get("late_window") or {}
    if (working and not late and lw.get("date") and deadline and str(deadline)[:10] < t
            and rule not in ("patient_paid_co", S.CORRECTED_AGAIN_RULE)):
        # under any other rule (a billing note nobody could read) the day to act by is still our own target, gone by with the
        # item's own last day: the step is dated by the window still open, as its row is (desk.js rowDay), never by a day that
        # passed. What may be sent (appeal_ok) is as it was: a person checks first
        deadline, basis = lw["date"], lw.get("basis")
    elif _under_longer(st) and deadline and str(deadline)[:10] < t:
        # the EOB to get first, a repricing request: the item's own day passed, and a person took it up under the payer's longer window
        deadline, basis = lw["date"], lw.get("basis")
    asks = st.get("longer_window") or {}
    asks = S.longer_open({"longer_until": asks.get("date"), "longer_kind": asks.get("key")}, t)
    if asks and rule == "person_started" and "build_packet" in buttons and str((st.get("last_window") or {}).get("date") or "~") < t:
        # Started with nobody asked about the plan, and every window of its own closed since (one taken up under the longer window ends
        # with it): its letter names that window (states.under_longer) and its fax waits for the answer, so the panel says what to
        # check before either goes
        steps.insert(0, f"{asks['words']} {asks['how']} The letter names the longer window.")
    if lw.get("unconfirmed") and st["work_state"] in ("work_now", "waiting", "cant_check"):
        # past a limit nobody confirmed (usual_limit): no day is known, so none is named, and the first step says what is known. A day of
        # another request than that limit's, still ahead, stays (a new claim's year, the right plan's own limit, a follow-up's)
        if st["work_state"] == "work_now" and (not deadline or str(deadline)[:10] < t or str(deadline)[:10] == lw["date"]):
            deadline = basis = None
        now = "now" if st["work_state"] == "work_now" else "at once"        # (a step for the day a wait ends)
        action, steps = usual_limit.now_words(action, lw["date"], now), [usual_limit.now_words(x, lw["date"], now) for x in steps]
    elif lw.get("had_it") and deadline and str(deadline)[:10] < t:
        deadline, basis = lw["date"], lw["basis"]
    if lw.get("ended") and st["work_state"] == "work_now" and deadline in (None, lw["date"]):
        said = _late_words(st, f)
        if asks and rule == usual_limit.RULE:
            # (the payer's own rules name a longer window for some plans or reasons: what to check says more than that nobody confirmed a limit)
            steps.insert(0, f"{asks['words']} {asks['how']}")
        elif (rule in LATE_RULES or rule in ("note_unread", "work_answered") or rule in S.CHECK_RULES) and not action.startswith(said):
            steps.insert(0, said)
    asked = answer_steps.asks_for(ownstep) if ownstep and ownstep["do"] in action else []
    look = silence.first_look(st)
    if look and not st.get("second_unseen"):        # (a second payer's own step names its posting already)
        steps = [look, *steps]
    instructions = _instructions(f, fx, action, steps, needs, deadline, basis)
    btn = []
    for b in buttons:
        if b in BUTTONS and b not in btn:
            btn.append(b)
    if rule in S.CHECK_RULES or not has_letter(f):
        btn = [b for b in btn if b not in ("build_packet", "fax_payer")]
    stored_ev = f.get("expected_value_cents")
    ranked = (min(int(stored_ev), expected) if stored_ev is not None and expected else
              (int(expected * rec["rate"]) if rec and rec.get("rate") is not None and expected else None))
    if mark:            # an expired item is ranked at nothing: beside the dollars at stake that reads as "not worth checking"
        ranked = None
    # an item that carries no amount (an owner's question on whose drug it was, a code this payer has no usual rate for) is worth "not known", as its row
    # says: never $0.00, which is said where a branch above worked it out (nothing to collect, no write-off left inside its window, nothing left to do)
    unknown = f.get("shortfall_cents") is None and not expected and (expected, expected_basis) == listed
    if unknown and expected_basis == LISTED_AMOUNT:
        expected_basis = None
    out = {"action": _clean(action), "who": who, "deadline": deadline, "basis": basis, "expected_cents": None if unknown else expected,
           "expected_basis": _whose_price(f, expected_basis), "buttons": btn, "instructions": instructions, "route": route,
           "steps": [_clean(s) for s in steps if s], "needs": needs, "clocks": clocks, "appeal_ok": appeal_ok,
           "appeal_block": appeal_block if not appeal_ok else None, "claim_url": url, "recovery": rec, "ranked_cents": ranked,
           "siblings": sib, "pattern": pattern}
    if route == "bill_patient" and st.get("ask_first") and "mark_sent" in btn:
        out["ask_first"] = st["ask_first"]["ask"]       # (something goes to a payer before any bill: Mark sent leads, features.js xpPrimary)
    if f.get("recovery_basis") and rec is not None:
        out["recovery"] = dict(rec, basis=f["recovery_basis"])
    if asked:
        out["asks"] = asked             # (what goes to the payer, for the card that says where: routes._request)
    return out


def _longer_work(mark: dict, grp: str, f: dict) -> tuple[str, list[str], list[str]]:
    """The step of an expired item a longer window of its payer's may still cover (states.longer_mark): what to check and how a
    biller finds it out, what to do either way, and the buttons that do it. Nothing goes before a person has checked."""
    # a rate question, a repricing request and a denial only EMA's postings show have no letter here (api.appeal), and the send takes none
    # for work a person settles first: another payer's claim, a claim filed late, an authorization to find, a payment taken back
    # (api.appeals_send, by the kind of work the item is once it is open under this window)
    from . import fax
    from .insights import work_type
    letter = mark["process"] == "appeal" and bool(f.get("claim_key")) and work_type(
        f.get("signal"), f.get("actionable"), f.get("carc"), "open_late", mark["process"]) in fax.APPEALABLE
    go = {"appeal": "build the letter, send it and mark it Sent. The letter names the longer window" if letter else
          "work it as its next step then says. Name the longer window in what you send",
          "corrected": "correct the claim in EMA, send it again and mark it Sent",
          "first_filing": f"send the claim to {grp} and mark it Sent"}[mark["process"]]
    # a Started the run handed on from a claim's chase is nobody's: the item is still to be checked, and its menu holds no Started
    press = "" if f.get("status") == "in_progress" else "press Started, then "
    if not press and mark["process"] == "appeal" and not letter:
        go = f"work it with {grp} and mark it Sent. Name the longer window in what you send"
    steps = [mark["how"], f"If the longer window covers this item, {press}{go}.",
             "If it does not, leave it: nothing more can go, and it counts as lost to the deadline."]
    return S.longer_step(mark), steps, (["build_packet", "fax_payer"] if letter else []) + ["copy_instructions", "mark_sent"]


def _under_longer(st: dict) -> dict:
    """The payer's longer window an item is worked under, once a person took it up (states.took_longer: the only later window with a
    key, codes.LONGER_WINDOWS); {} for any other item."""
    late = st.get("late_window") or {}
    return late if late.get("key") else {}


def _longer_filing(f: dict) -> dict:
    """A never-answered item worked under its payer's longer limit for a first claim: that limit is the day a claim must reach the
    payer by, so the shorter one its evidence names (_first_filing), and the proof asked for past it, are not said."""
    return dict(f, _longer=True, evidence={k: v for k, v in S._ev(f).items() if k not in ("file_by", "file_by_early")})


def _longer_claims_words(last: str, grp: str) -> str:
    """The claims of an item that stands for many, worked under its payer's longer window: their rows hold the shorter one's days,
    which have passed, so none is counted by them (\"0 of its 12 claims are still inside their filing window\")."""
    return (f"Every claim it lists is past the shorter window. The longer one runs for each claim from its own remittance, and the last "
            f"closes on {day(last)}: send them to {grp} soon, the oldest first.")


def _claim_windows_words(f: dict, st: dict, today: str) -> str:
    """Where the claims of a routine-rate review or a clinician's rate gap stand against their filing windows (each claim
    has its own; the item is dated by the last, states.WINDOWED_CONTRACT): how many can still be raised and until when, or
    that every window has closed and none can be raised any more (replay-fix-2a A1). A claim row is [claim, date, allowed,
    due] with the payer's own last day after it where that is later (detect._claim_last_day): a claim can be raised until
    the later of the two, as a one-off item of it stays in Work now until then (release check F1)."""
    ev = S._ev(f)
    grp = S.payer_words(f)
    last = (st.get("last_window") or {}).get("date") or S._later(f.get("appeal_deadline"), f.get("legal_deadline"))
    if last and today > last:
        return (f"Every claim it lists is past its filing window (the last closed on {day(last)}): none of them can be raised "
                f"with {grp} any more. What is left is the rate itself, for the claims to come.")
    if _under_longer(st):
        return _longer_claims_words(last, grp)
    claims = [c for c in ev.get("claims") or [] if isinstance(c, list) and len(c) >= 4]
    if not claims:
        return f"Each claim has its own filing window; the last closes on {day(last)}." if last else "Each claim has its own filing window."
    still = sum(1 for c in claims if not c[3] or max(str(c[3])[:10], str(c[4] or "")[:10] if len(c) > 4 else "") >= today)
    return (f"{still} of its {len(claims)} claims {'are' if still != 1 else 'is'} still inside {'their' if still != 1 else 'its'} "
            f"filing window" + (f"; the last closes on {day(last)}: raise them with {grp} before then." if last else "."))


def _with_review_words(conn: sqlite3.Connection, f: dict) -> str:
    """The step of a routine-rate review of lines the payer priced with their claims on the lower schedule of another
    review (detect._second_schedule_lines): it names that review, so the owner asks about both in one request."""
    ev = S._ev(f)
    title = None
    try:
        row = conn.execute("SELECT title FROM findings WHERE finding_id=?", (str(ev.get("with_review") or ""),)).fetchone()
        title = row[0] if row else None
    except sqlite3.Error as exc:
        from .runlog import caught
        caught(exc, "story.with_review")
    code = ev.get("with_code") or "other line"
    from .detect import Detector
    why = Detector.SCHEDULE_MARKS.get(str(ev.get("schedule_mark") or ""))
    return (f"Ask about it in the same request as the owner's review of the claim's {code}" + (f" ({title})" if title else "")
            + ": the payer priced the claim on that lower schedule" + (f" ({why})" if why else "")
            + ", so one request covers every line of it.")


def _companion_words(conn: sqlite3.Connection, f: dict) -> str | None:
    """The step of a routine-rate review whose claims' other lines the payer paid short on the same lower schedule, each
    such line a review of its own that names this one (detect._second_schedule_lines): those reviews, to ask about in the
    same request. None where there are none."""
    fid = str(f.get("finding_id") or "")
    try:
        rows = conn.execute("SELECT procedure_code, shortfall_cents, evidence FROM findings WHERE signal='SECOND_RATE' "
                            "AND COALESCE(stale, 0) = 0 AND finding_id <> ? AND evidence LIKE ?", (fid, f"%{fid}%")).fetchall()
    except sqlite3.Error as exc:
        from .runlog import caught
        caught(exc, "story.companions")
        return None
    got = []
    for code, cents, raw in rows:
        try:
            ev = json.loads(raw) if raw else {}
        except ValueError as exc:
            from .runlog import caught
            caught(exc, "story.companions")
            continue
        if isinstance(ev, dict) and fid in (ev.get("with_reviews") or [ev.get("with_review")]):
            got.append(f"{code} ({usd(cents)})")
    if not got:
        return None
    return (f"The same claims' other lines the payer paid short on this lower schedule are reviews of their own: "
            f"{', '.join(sorted(got))}. Ask about them in the same request.")


def _pattern_words(pattern: str) -> str:
    return ", ".join(p for p in str(pattern or "").split("|") if p) or "this pattern"


def _appeal_how(f: dict) -> str:
    from . import appeals
    kind = f.get("payer_kind")
    if kind == "medicare":
        return ("This is a Medicare redetermination, within 120 days of the remittance; Medicare contractors take no faxed "
                "redeterminations.")
    return appeals._process(dict(f, evidence=S._ev(f)))


def _facts_line(f: dict, fx: dict) -> str:
    ev = S._ev(f)
    codes = ", ".join(sorted({c for _s, c in S._service_keys(f)})) or (f.get("procedure_code") or "")
    billed = ev.get("billed_cents") or f.get("charge_cents")
    pccn = _payer_claim_number(fx)
    facts = [f"date of service {day(f.get('service_date'))}", f"codes {codes}", f"billed {usd(billed)}"]
    if pccn:
        whose = _poss(S.payer_words(f)) if f.get("signal") == "SECONDARY_NOT_BILLED" else "the payer's"        # (the first payer's, for a call to the second)
        facts.append(f"{whose} claim number {pccn}")
    if f.get("carc"):
        facts.append(f"the denial codes {_reason_words(fx)}")
    return "Have ready: " + ", ".join(facts) + ", the member ID and the rendering NPI."


def _answer_facts(f: dict, fx: dict, a: dict) -> str:
    """The facts line for another payer's answer (a rebill, Medicare's crossover): the service's date, codes and billed
    amount with that payer's own claim number and reasons, never the first payer's (review 2, beyond-4)."""
    ev = S._ev(f)
    codes = ", ".join(sorted({c for _s, c in S._service_keys(f)})) or (f.get("procedure_code") or "")
    billed = ev.get("billed_cents") or f.get("charge_cents")
    facts = [f"date of service {day(f.get('service_date'))}", f"codes {codes}", f"billed {usd(billed)}"]
    pccn = next((x.get("pccn") for x in fx["r835"]["rows"] if a.get("claim_key") and x.get("claim_key") == a["claim_key"]
                 and x.get("pccn")), None)
    if pccn:
        facts.append(f"the payer's claim number {pccn}")
    if a.get("codes"):
        facts.append(f"the denial codes {', '.join(a['codes'])}")
    return "Have ready: " + ", ".join(facts) + ", the member ID and the rendering NPI."


def _sent_elsewhere(f: dict, fx: dict, st: dict, today: str) -> tuple[str, list[str]] | None:
    """(the insurer, the steps) where a claim file went to another insurer after this refusal (states: "other_payer"): that one is waited for
    and asked. The page named the payer that had refused the claim as another plan's, and an appeal to it (four claims, 29 Dec 2026)."""
    work = st.get("work") or {}
    to = work.get("payer") if work.get("other_payer") and f.get("signal") != "SECONDARY_NOT_BILLED" else None
    if not to:
        return None
    ev, grp, returned_it = S._ev(f), S.payer_words(f), answer_steps.kind(f, fx) == "returned"
    codes = ", ".join(sorted({c for _s, c in S._service_keys(f)})) or (f.get("procedure_code") or "")
    by = answer_steps.plan_limit(f, to)[0] if returned_it else (st.get("send_by") or {}).get("date")
    again = (f"Not on file: send it there again{f' by {day(by)}' if by and by >= today else ''}"
             + ("." if returned_it else f", with {_poss(grp)} refusal as proof it was first sent on time."))
    # (a payer that asks for the other insurer's answer waits for it; one that returned the claim, or did not cover the patient, has nothing to say)
    from .detect import COB_RARCS
    waits = "22" in answer_steps._set(f.get("carc")) or bool(answer_steps._set(f.get("rarc")) & COB_RARCS)
    theirs = (f"Do not ask {grp}: it returned the claim without deciding it." if returned_it else
              f"{grp} pays nothing before that answer: once it is here, send {grp} the EOB." if waits else
              f"Do not ask {grp}: by its answer the claim belongs to another plan.")
    return to, [f"Paid: post it, and this item closes. Refused: work that answer. {again}", theirs,
                f"Have ready: date of service {day(f.get('service_date'))}, codes {codes}, billed {usd(ev.get('billed_cents') or f.get('charge_cents'))}, "
                f"the member ID in {to} and the rendering NPI."]


def _wait_step(f: dict, fx: dict, st: dict, today: str = "", conn: sqlite3.Connection | None = None) -> tuple[str, list[str], str]:
    """What waiting means, by what the item waits on (M10): a carrier's payment, a payer's new answer after a reversal, a
    person's follow-up date in EMA, the answer to work sent; never 'work already done' where none was."""
    grp = S.payer_words(f)
    rule = st.get("rule") or ""
    follow = st.get("follow_up_on")
    work = st.get("work") or {}
    wkind = S.WORK_WORDS.get(work.get("kind") or "", "the work")
    when = day(work.get("date")) if work.get("date") and work.get("dated_by") != "first_report" else "on a date nobody recorded"
    who = "A/R follow-up biller"
    if not follow:
        return (f"Check {_poss(grp)} portal now: nothing says when its answer is due.", [_facts_line(f, fx)], who)
    if rule == returned.NOT_YET:
        # approved again, the money still to come by an entry of its own (returned.approved_state): nobody sent anything, so nothing to chase
        return (f"Nothing to do until {day(follow)}: {grp} approved this claim again on {day((returned.approved_of(f) or {}).get('date'))} and "
                "sends the money by an entry on another check.",
                [f"The item closes by itself once that check's remittance is on file. If none is by {day(follow)}, it comes back to Work now "
                 "with the call to make."], who)
    if rule == S.SENT_AGAIN_RULE and S.sent_again(f):
        got = S.sent_again(f)
        return (f"Wait for {_poss(got['payer'])} answer: {got['row']}. If nothing comes by {day(follow)}, look that claim up on {_poss(got['payer'])} "
                "portal.", [f"On {day(follow)} this claim comes back by itself if no answer is on file.", _facts_line(f, fx)], who)
    if rule == "listed_under":
        # its money is another item's (once.listed_once): worked there, or decided there by a person. Nothing was sent from
        # this item, so there is no answer of the payer's to wait for on it
        said = str(st.get("state_basis") or "its money is on another item").rstrip(". ")
        return (f"Nothing to do on this item: {said[:1].lower()}{said[1:]}.", [], who)
    if rule == "forwarded":
        fwd = S._forwarded(fx) or {}
        carrier = fwd.get("carrier") or "the carrier"
        return (f"Wait for {_poss(carrier)} payment: {grp} forwarded the claim to it on {day(fwd.get('date'))}. If nothing comes by {day(follow)}, "
                f"ask {carrier} whether it received the claim and when it will pay.",
                [f"On {day(follow)}, check {_poss(carrier)} portal (or call it) for the claim, with {_poss(grp)} remittance at hand.",
                 f"Check that TriZetto is enrolled for {_poss(carrier)} ERAs, so its answer reaches RemitWatch."], who)
    if rule == "archive_waiting":
        rev = max((r.get("date") or "" for r in (S._archive_hint(f) or {}).get("proof") or [] if r.get("date")), default="") or f.get("payment_date")
        return (f"Wait for {_poss(grp)} new answer: it reversed its answer on {day(rev)} and has not answered again. If nothing comes by "
                f"{day(follow)}, ask it when the claim will be reprocessed.", [_facts_line(f, fx)], who)
    if rule == "ema_follow_up":
        return (f"Wait: a person set an EMA follow-up date of {day(follow)} on this claim. Read the claim's notes in EMA for what was done; on that "
                "day, follow up as they say.", [], who)
    if rule == "ready_for_posting":
        from . import stakes
        return stakes.ready_wait_step(f, fx, st)    # guard JLM (C25): the payer answered; EMA holds its remittance
    from . import second_payer
    if rule == second_payer.UNSEEN_WAIT:
        return second_payer.wait_step(fx, st, S.second_payer_named(fx)[0])
    if rule == second_payer.SENT_ON:
        return second_payer.sent_on_step(fx, st)
    if rule == "second_bill_wait":
        # the first payer paid less than SECOND_BILL_DAYS ago: the second payer is normally billed when EMA posts that payment
        # (the wait counts from its first answer that left the share, and ends two weeks before the filing limit at the latest)
        ev = S._ev(f)
        second = _second_name(fx)
        first = S.first_words(f)
        share = f"{ev.get('share') or 'share'} ({usd(ev.get('share_left_cents') or f.get('shortfall_cents'))})"
        by = f" (by {day(st['deadline'])}, its filing limit)" if st.get("deadline") else ""
        tot = S._ema_line_totals(fx)
        paid_on = S._first_share_day(fx) or f.get("payment_date")
        whole = bool(ev.get("wholly_on_patient"))       # it paid nothing: its $0 answer is what EMA posts
        steps = ([f"Post {_poss(first)} {'$0 answer' if whole else 'payment'} of {day(f.get('payment_date'))} in EMA: EMA has not posted it "
                  f"yet, and posting it normally sends {second} its claim."] if tot["n"] and not S.first_answer_in_ema(fx, tot) else [])
        steps.append(f"On {day(follow)}, open the claim in EMA: billed to {second} (its claim on the Secondary coverage), and this item "
                     f"follows that claim; not billed, send it to {second} with {_poss(first)} remittance{by}.")
        did = f"put the whole allowed amount on the patient on {day(paid_on)}" if whole else f"paid on {day(paid_on)}"
        return (f"Not work yet: {first} {did}, and the practice bills {second} when EMA posts that {'answer' if whole else 'payment'}. "
                f"On {day(follow)}, check that {second} was billed for the {share}; if not, bill it then.", steps, "Biller")
    if rule == "billed_patient":
        return (f"Wait for the patient's payment: {_lower(st.get('state_basis') or '')}.",
                [f"On {day(follow)}, look at the patient's balance in EMA: paid, and this item closes on its own; not paid, send another "
                 "statement or mark it Done."], "Patient accounts")
    if rule == "new_claim_pending_in_ema":
        # the denial said another payer is the one to bill, and EMA shows the new claim to it pending (#706 (a)): the wait is
        # on that payer, never on the payer that denied it
        to = work.get("payer_group") or "the other payer"
        # (no date when the newest data no longer shows the work a stored wait was on)
        seen = ("" if not work.get("date") else f" (already on the first A/R, {day(work['date'])})" if work.get("dated_by") == "first_report"
                else f" (first on the A/R of {day(work['date'])})")
        from . import settled as G
        later = G.answer_naming_other_payer(fx)
        # the answer that said another payer pays first: the denial's own, or the same payer's later one (another Medicare
        # contractor's answer of the claim sent again: settled.later_other_payer_answer)
        said = (f"; have {_poss(S.answer_words(later))} answer of {day(later['date'])} at hand ({', '.join(later['codes'])}), which said another "
                "payer pays first." if later else f". Do not ask {grp}: it returned the claim without deciding it." if G.only_returned(fx)
                else f"; have {_poss(grp)} denial at hand, which said another payer is the one to bill.")
        return (f"Wait for {_poss(to)} answer to the new claim{seen}; follow up with {to} on {day(follow)} if nothing comes.",
                [f"On {day(follow)}, ask {to} whether it received the claim and when it will pay{said}", _facts_line(f, fx)], who)
    if rule == "takeback_call_pending":
        # a call or portal check about the takeback after it, the line Payment Pending in EMA (#706 (b))
        noted = ("" if not work.get("date") else f" (dated {day(work['date'])})" if work.get("dated_by") == "note_date" else
                 f" (first on the A/R of {day(work['date'])})")
        return (f"Wait for {_poss(grp)} answer about the takeback: a billing note in EMA records a call or portal check{noted}; "
                f"follow up on {day(follow)} if nothing comes.",
                [f"On {day(follow)}, ask {grp} where the takeback stands, quoting the call and its reference number from the billing "
                 "note in EMA.", "Repaid: post it and the item closes. Upheld: decide with the owner whether to dispute it in writing."],
                who)
    nothing = S.second_pays_nothing(f) if f.get("signal") == "SECONDARY_NOT_BILLED" else None
    if nothing and work.get("kind") in ("billed", "sent", "secondary"):
        # the second payer paid $0 on every earlier bill of this patient (states.second_pays_nothing): its answer will be $0
        second = _second_name(fx)
        share = f"{S._ev(f).get('share') or 'share'} ({usd(f.get('shortfall_cents'))})"
        return (f"Expect a $0 answer from {second}: its answers to this patient's {nothing['n']} earlier bills since "
                f"{day(nothing.get('first'))} each paid $0 and left the share to the patient. When it posts, or on {day(follow)} if "
                f"nothing comes, move the {share} to the patient in EMA and send one statement; do not call {second}.",
                ["Put this visit's other shares on the same statement.",
                 f"If {second} pays after all, post its payment and refund the patient anything paid twice."], "Patient accounts")
    if f.get("signal") == "SECONDARY_NOT_BILLED" and work.get("kind") in ("billed", "sent", "secondary"):
        second, price = _second_name(fx), S.medicaid_price_words(S._ev(f))
        return (f"Wait for {_poss(second)} payment of the claim billed on {when}; follow up with {second} on {day(follow)} if nothing comes.",
                [f"On {day(follow)}, ask {second} whether it received the claim and when it will pay"
                 + (f": {price}." if price else f" the {S._ev(f).get('share') or 'share'} ({usd(f.get('shortfall_cents'))}).")], who)
    asked = returned.wait_step(f, st)
    if asked:
        return asked
    away = _sent_elsewhere(f, fx, st, today)
    if away:
        to, ways = away
        return (f"Wait for {_poss(to)} answer to the claim sent to it on {when}; follow up with {to} on {day(follow)} if nothing comes.",
                [f"On {day(follow)}, look it up on {_poss(to)} portal or call: is it on file, and what did it decide?", *ways], who)
    dated = _work_dated(work)
    still = _beside_a_call(conn, f, fx, st, today) if conn is not None else ""
    if f.get("signal") == "SECONDARY_NOT_BILLED":
        grp = _second_name(fx)          # (the share is that payer's: the one that has paid its part has nothing more to answer)
    if work.get("kind") == "call":
        # (nothing went to the payer that could be sent again: what counts is the item's own request)
        return (f"Wait for what {grp} does after {wkind} ({dated}); look again on {day(follow)} if nothing comes.",
                [f"On {day(follow)}, check {_poss(grp)} portal or call again, quoting the first call and its reference number from the claim's notes in EMA."]
                + ([f"A call holds no window open: not paid or reprocessed by then, {still}."] if still else []), who)
    steps = [f"On {day(follow)}, check {_poss(grp)} portal or call about {wkind} ({dated}), quoting what was done and when."]
    # (a payment taken back: the claim sent again since runs to the claim's own limit, never to the day to dispute the takeback)
    by = S.takeback_limit(f, work.get("kind"), str(follow)[:10], st.get("deadline"))
    if by and str(by)[:10] > str(follow)[:10]:              # (never a day gone by when the wait ends: 29 Dec 2026)
        steps.append(f"If the payer has no record of it then, send it again in writing before {day(by)}.")
    return (f"Wait for {_poss(grp)} answer to {wkind} ({dated}); follow up on {day(follow)} if nothing comes.", steps, who)


def _refund_step(f: dict, fx: dict, st: dict, bal: dict, deadline: str | None, basis: str | None):
    """A credit to refund or let the payer recoup (L24): who paid, by the line's own payments; the deadline only where
    detection dated the refund (Medicare's 60 days); a possible overpayment the archive found (H2)."""
    grp = S.payer_words(f)
    rule = st.get("rule") or ""
    pays = [p for p in fx["ema"]["pays"] if (p["cents"] or 0) > 0]
    payers = sorted({p["payer"] for p in pays if p["payer"]})
    allowed = max((x.get("allowed") or 0 for x in S.standing_rows(fx["r835"]["rows"]) if x.get("line_key")), default=0)
    listing = "; ".join(f"{usd(p['cents'])} from {p['payer'] or 'insurance'} posted {day(p['posted'])}" for p in pays[:6])
    who_paid = (f"Who paid: {listing}" + (f", against an allowed amount of {usd(allowed)}" if allowed else "") + "." if listing else
                "Who paid: open the claim's payments in EMA (none is tied to this line here).")
    asks_only = st.get("asks_only") or {}
    if asks_only.get("by"):
        # an insurer's own money somebody started to send back (states: person_started with whose money it is)
        by, many = asks_only["by"], len({n for n, _c in asks_only["by"]}) > 1
        who = refunds.names_of(by, amounts=many)
        action = (f"{who[:1].upper()}{who[1:]} paid {'' if many else usd(asks_only.get('cents')) + ' '}too much. Nothing to send: "
                  f"{'each' if many else 'it'} has to ask for it. If nothing went out yet, set this back to To do; if a refund did, post it in EMA.")
        steps = [who_paid, "Nothing went out yet: set this back to To do. It leaves this list and stays in the total of what insurers have to ask for.",
                 "A refund already went out: post it in EMA so the credit clears."]
        return action, steps, "Billing lead; owner decides", None, "No due date: the insurer has to ask for its money"
    if rule == "possible_overpayment":
        hint = S._archive_hint(f) or {}
        over = st.get("credit_cents") or int(hint.get("possible_overpayment_cents") or 0)
        said = S._hint_text(hint) or st.get('state_basis') or ""
        said = said.split(": ", 1)[1] if said.startswith("Paid more than the payer owes: ") else said
        action = (f"Paid twice: {said}." + ("" if "do not ask for more" in said.lower() else " Do not ask for more.") + f" Confirm with {grp} which payment stands, then "
                  f"refund the extra {usd(over)} or let it recoup it.")
        steps = [who_paid, f"Call {grp} (or use its portal) to confirm which payment stands and whether it will recoup the extra or wants a refund check.",
                 "Post the refund or the recoupment in EMA so the line shows what the payer finally paid."]
    else:
        credit = st.get("credit_cents") or (-bal.get("open_cents", 0) if bal.get("open_cents", 0) < 0 else 0)
        theirs, mine = S.credit_parts(f, dict(st, credit_cents=credit))
        back = [x for x in st.get("goes_back") or [] if x[0]]
        tb = st.get("takeback")
        off = S.taken_off(tb)
        posted = (f"First post {S._takeback_words(tb)} {'again in EMA: the posting was taken off' if off else 'in EMA: EMA never posted '}"
                  f"{'' if off else 'them' if S._takeback_many(tb) else 'it'}, so that part of EMA's credit is not money owed back.") if tb and tb.get("cents") else None
        # what insurers paid too much beside it: they have to ask (remitwatch.refunds)
        beside = _insurers_step(st)
        # and what of EMA's credit nobody paid: a posting to fix, never money to send back
        own_posting = _own_posting_steps(S._ev(f), st.get("gap_cents"))
        if mine and not theirs:
            # #676: all of it is the patient's (they alone paid above their share, or the payer's part was taken back): it
            # goes back to them; no payer is asked, named or recouping, and no payer's deadline runs
            action, steps = _patient_refund_step(S._ev(f), mine)
            return (action, ([posted] if posted else []) + _second_left_step(S._ev(f)) + steps + own_posting + beside, "Billing lead; owner decides", None,
                    "No payer deadline: the money is the patient's. Refund it (or apply it, with their agreement) without delay")
        # the payer whose money goes back, else the insurer the 835s show paid too much (remitwatch.once.credit_overpayer, M2),
        # never every payer that paid, and never an insurer that has to ask for its own
        named = (S._ev(f).get("overpayer") or {}).get("payer") if f.get("signal") == "CREDIT_BALANCE" else None
        asked = {str(n) for n, _c in (st.get("insurer_asks") or {}).get("by") or []}
        named = (refunds.names_of(back) if back and (asked or len(back) > 1 or f.get("signal") != "CREDIT_BALANCE") else named) \
            or (refunds.names_of(back) if back and len(payers) > 1 else ", ".join(p for p in payers if p not in asked)) or grp      # (whose part goes back, never all who paid)
        # its remittances do not say what kind of plan it is, or which of several insurers it was: that decides whether anything
        # is sent (an item saved before 24 Dec 2026 says neither, and keeps its words)
        unsure = [x for x in back if x[2] == refunds.UNKNOWN]
        holders = sorted(str(h) for h in (S._ev(f).get("overpayer") or {}).get("holders") or {}) if not back and st.get("goes_back") else []
        if unsure or holders:
            who_paid_it = refunds.names_of(unsure) if unsure else " or ".join(holders)
            action = (f"Overpaid by {usd(credit)}: " + (f"check what kind of plan {who_paid_it} is." if unsure else
                      f"check whether {who_paid_it} paid the {usd(theirs)} too much, and what kind of plan it is.") + f" {refunds.KIND_DECIDES}"
                      + (f" Refund the patient the {usd(mine)} they paid above their share." if mine else "")
                      + " Do not appeal or ask for more on this line.")
            steps = [who_paid, f"Look up {who_paid_it}: the patient's insurance card in EMA says what kind of plan it is, or call the number on it.",
                     "A Medicare Advantage or Medicaid plan: decide whether to refund it or let it recoup, and post what was done in EMA.",
                     "Any other insurer: nothing to send. Let this go with that reason, and check the amount if it asks for it later."]
        else:
            # #676: the part the patient paid above their share is refunded to them, never recouped by a payer
            action = (f"Overpaid by {usd(credit)}: decide whether to refund "
                      + (f"{usd(theirs)} or let {named} recoup it, and refund the patient the {usd(mine)} they "
                         "paid above their share." if mine else f"it or let {named} recoup it.")
                      + " Do not appeal or ask for more on this line.")
            steps = [who_paid, "Call the payer (or use its portal) to confirm which plan is primary and whether it will recoup or wants a refund check.",
                     "Sign the refund (or record the recoupment) and post it in EMA so the credit clears."]
        if mine:
            steps.insert(len(steps) if unsure or holders else 2, f"Refund the patient the {usd(mine)} they paid above their share (by check, "
                         "or back to the card they paid with), or, if they agree, apply it to another balance they owe.")
            steps[:0] = _second_left_step(S._ev(f))
        if rule == "overpaid_refund":
            # a payment EMA holds less of on purpose: why, first
            steps[:0] = [str(x) for x in (S._ev(f).get("steps") or [])[:1]]
        if posted:
            steps.insert(0, posted)
        steps += own_posting + beside
    due = f.get("appeal_deadline") if f.get("signal") == "CREDIT_BALANCE" else st.get("deadline") if rule == "overpaid_refund" else None
    if due:
        # only the refund date detection set (Medicare's or Medicaid's 60 days from finding it), never an appeal window
        deadline, basis = due, (f if f.get("signal") == "CREDIT_BALANCE" else st).get("deadline_basis") or basis
    else:
        deadline = None
        basis = "No due date on file for this plan's money: the owner decides when"
    return action, steps, "Billing lead; owner decides", deadline, basis


def _second_left_step(ev: dict) -> list[str]:
    """The first step of a patient's refund where the payer that answered second leaves them more than the share its own money left
    (evidence second_left_cents, once.really_overpaid): the two answers disagree on what the patient owes, so that is asked first."""
    says = int(ev.get("second_left_cents") or 0)
    return [f"Before you refund the patient: the insurer that answered second says they owe {usd(says)}. Ask it whether that is right. "
            "If they do owe it, do not refund them: write that down and let this go."] if says > 100 else []


def _insurers_step(st: dict) -> list[str]:
    """The step that names what insurers paid too much beside an item's own work: nothing to send (remitwatch.refunds)."""
    by = (st.get("insurer_asks") or {}).get("by") or []
    if not by:
        return []
    many = len({n for n, _c in by}) > 1
    return [f"Nothing to send for the {usd(sum(int(c or 0) for _n, c in by))} {refunds.names_of(by, amounts=many)} paid too much: "
            f"{'each' if many else 'it'} has to ask for it, or take it out of a later payment. Check that it takes the right amount, once."]


def _patient_refund_step(ev: dict, cents: int) -> tuple[str, list[str]]:
    """#676: (action, steps) for a credit the patient alone overpaid: what they paid against their share (the payer's 835,
    else EMA's figures, which the payer's answer must confirm before anything is refunded), then the refund or, with their
    agreement, the money applied to another balance they owe."""
    by = ev.get("by_835") if isinstance(ev.get("by_835"), dict) else {}
    share = by.get("patient_share_cents") if by else ev.get("patient_share_835_cents")
    paid = ev.get("patient_paid_cents")
    said = f"{usd(paid)} in EMA" if paid is not None else "see the patient's payments on this claim in EMA"
    if share is not None:
        action = (f"The patient paid more than their share: refund them {usd(cents)}, or, if they agree, apply it to another balance "
                  "they owe. Do not appeal or ask the payer for anything on this line.")
        first = f"What the patient paid: {said}, against a share of {usd(share)} on the payer's 835."
        left = None if by else ev.get("patient_share_left_cents")
        if left is not None and int(left) < int(share):
            # another insurer paid part of that share (once.patient_share)
            first = (f"What the patient paid: {said}. The payer's 835 left them a share of {usd(share)}, and another insurer paid "
                     f"{usd(int(share) - int(left))} of it: {usd(left)} was theirs to pay.")
    else:
        owes = max(0, int(ev.get("owed_after_write_downs_cents") or 0) - int(ev.get("insurance_paid_cents") or 0))
        action = (f"The patient paid more than EMA leaves them owing: check their share on the payer's answer, then refund them "
                  f"{usd(cents)}, or, if they agree, apply it to another balance they owe. Do not appeal or ask for more on this line.")
        first = (f"What the patient paid: {said}; EMA's charge less its write-downs and the payers' payments leaves them "
                 f"{usd(owes)} to pay. No 835 sets their share on this claim: check it on the payer's answer before refunding. If "
                 "the payer paid more than it owed, the money is the payer's, not the patient's.")
    return action, [first,
                    "If the patient owes on another visit, ask whether they want the credit applied there instead, and note their answer.",
                    "Refund the patient (by check, or back to the card they paid with) and post the refund in EMA so the credit clears."]


def _part_note(r: dict) -> str:
    """#675: why only part of a takeback is still to post (states._within_held): it is all EMA holds of the payer's money
    above what its 835s leave it, or, where its 835s take back more than they pay on the claim ('capped'), all EMA holds of
    its money, and the rest is for the payer's notice to explain."""
    if r.get("capped"):
        return ("that is all EMA holds of this payer's money. Its 835s take back more than they pay on this claim: check the "
                "payer's notice for the rest (interest, or another claim's recoupment).")
    return "that is all EMA holds of this payer's money above what its 835s leave it."


def _post_step(f: dict, fx: dict, st: dict):
    """A payment or a takeback the 835 carries that EMA never posted."""
    if st.get("rule") == "ready_for_posting":
        from . import stakes
        return stakes.ready_step(f, fx, st)     # guard JLM (C25): EMA holds the payer's remittance, not yet posted
    grp = S.payer_words(f)
    if st.get("rule") == "credit_unposted_takeback":
        tb = st.get("takeback") or S.unposted_takebacks(fx)
        # the claim's own credit, as the item's sentence names it (one line's was named here beside it, 25 Dec 2026)
        credit = int(S._ev(f).get("credit_cents") or 0) or -min(0, S._ema_line_totals(fx)["balance"])
        beside = _insurers_step(st)
        off, them = S.taken_off(tb), "them" if S._takeback_many(tb) else "it"
        action = (f"Posting problem in EMA: post {S._takeback_words(tb)} on this claim{' again' if off else ''}. EMA shows a credit of {usd(credit)} "
                  + ("because that posting was taken off. " if off else f"only because {'they were' if them == 'them' else 'it was'} never posted. ")
                  + "Nothing is owed back: do not refund it.")
        if beside:
            action = (f"Posting problem in EMA: post {S._takeback_words(tb)} on this claim{' again' if off else ''}. "
                      + ("That posting was taken off" if off else f"EMA never posted {them}")
                      + f", so {usd(tb.get('cents'))} of the {usd(credit)} credit it shows is money the practice no longer has. Nothing is sent for the rest.")
        own_posting = _own_posting_steps(S._ev(f), st.get("gap_cents"))
        if own_posting:
            action = (f"Posting problem in EMA: post {S._takeback_words(tb)} on this claim, and correct {usd(st['gap_cents'])} EMA posted "
                      f"wrong. Nothing is sent back: do not refund the {usd(credit)} credit EMA shows.")
        rows = tb.get("rows") or []
        # sweep fix 3 (A): a recoupment the 835 carries only as a provider-level adjustment naming the claim (no reversal of
        # the claim on any 835) is posted as a negative payment under the check that took it back
        steps = [f"Post {usd(r['cents'])} from {S.name_words(r.get('payer')) if r.get('payer') else grp} as a negative payment on this "
                 f"claim, under the check that took it back ({'ending ' + str(r['check_tail']) + ', ' if r.get('check_tail') else ''}"
                 f"{day(r.get('date'))}): its 835 shows a provider-level adjustment {r.get('reason') or 'WO'} naming this claim, not a "
                 "reversal." + (" EMA had it there, and the posting was taken off again." if r.get("off") else "")
                 + (f" Only {usd(r['cents'])} of its {usd(r['of_cents'])} is still to post: {_part_note(r)}"
                    if r.get("of_cents") else "") for r in rows if r.get("kind") == "plb"]
        # #675: a reversal counted in part (EMA holds less of the payer's money than the reversal took back) is never posted
        # whole: compare first
        steps += [f"Compare EMA's postings of {S.name_words(r.get('payer')) if r.get('payer') else grp} on this claim with its 835s: its "
                  f"reversal of {day(r.get('date'))} ({'check ending ' + str(r['check_tail']) + ', ' if r.get('check_tail') else ''}"
                  f"{usd(r['of_cents'])}) is still to post only in part, {usd(r['cents'])}: {_part_note(r)}"
                  for r in rows if r.get("kind") != "plb" and r.get("of_cents")]
        if not steps or any(r.get("kind") != "plb" and not r.get("of_cents") for r in rows):
            steps += ["Post the reversal as the 835 shows it: the payer's negative payment and the reversed adjustments, under that check.",
                      "Then post the payer's new answer on the same check if it has one, so the line shows what the payer finally paid."]
        steps += own_posting
        steps.append("Check the line afterwards: EMA's balance should match the 835 (the story's balance line).")
        return action, steps + beside, "Payment poster", None, "Post it now: EMA's credit is not money owed back"
    if st.get("rule") == "credit_posting_gap":
        # C03 (remitwatch.once): the payers' 835s and the patient's payments leave nothing owed back; EMA's postings made it
        b = S._ev(f).get("by_835") or {}
        credit = int(S._ev(f).get("credit_cents") or 0)
        p = S._ev(f).get("posted_off")
        if isinstance(p, dict) and p.get("rows"):
            # #700: EMA posted an answer's reason 23, 18 or B13 as an adjustment; that posting is the whole credit
            from .once import POSTED_NOT_OWED, posted_off_taken
            pos = [r for r in p["rows"] if int(r.get("cents") or 0) > 0] or p["rows"]
            top, many = pos[0], len(pos) > 1
            what = "-".join(x for x in (str(top.get("grp") or ""), str(top.get("code") or "")) if x)
            gross, back = posted_off_taken(p)
            why = (f"That reason reports {POSTED_NOT_OWED.get(str(top.get('code')), 'no money off the claim')}, never money off the "
                   f"claim, so EMA's credit of {usd(credit)} is nobody's money: do not refund it.")
            if back:
                # the independent check of 4 Dec 2026: part of it was taken back since; only what is still posted is reversed
                action = (f"Posting problem in EMA: reverse the {usd(p.get('cents'))} still posted of {top.get('payer') or 'the payer'}'s "
                          f"{what} adjustment{'s' if many else ''} on this claim ({usd(gross)} posted, {usd(back)} of it taken back "
                          f"since). {why}")
            else:
                action = (f"Posting problem in EMA: reverse {top.get('payer') or 'the payer'}'s {what} adjustment of {usd(top.get('cents'))}, "
                          f"posted {day(top.get('first'))} on this claim. {why}")
            steps = [(f"Find the adjustment{'s' if many else ''} and what was taken back of {'them' if many else 'it'} in EMA (the rows "
                      f"below), and reverse the {usd(p.get('cents'))} still posted." if back else
                      f"Find the adjustment{'s' if many else ''} in EMA (the rows below) and reverse {'them' if many else 'it'}."),
                     "If the first payer's own contractual adjustment on this claim was never posted, post it as its 835 shows it.",
                     "Check the claim's balance against the 835s: it should no longer show a credit.",
                     "Then mark it posted."]
            return action, steps, "Payment poster", None, "Fix it when convenient: nothing is owed back, the credit misstates the A/R"
        action = (f"Posting problem in EMA: fix the posting on this claim. EMA shows a credit of {usd(credit)}, but the payers' 835s show no "
                  "payer paid more than it owed and the patient paid no more than their share. Nobody is owed it: do not refund it.")
        steps = ["Compare EMA's postings of each line with the 835s (the rows below): a payment, an adjustment or a write-off posted "
                 "twice, or an old contractual left in place after the payer reprocessed the claim.",
                 f"Correct the posting so the claim's balance matches the 835s (the patient's share they left: {usd(b.get('patient_share_cents'))}).",
                 "Then mark it posted."]
        beside = _insurers_step(st)
        gap = int(st.get("gap_cents") or b.get("posting_gap_cents") or 0)
        if beside:
            # insurers paid too much beside EMA's own posting (24 Dec 2026): the posting alone is the work
            action = (f"Posting problem in EMA: {usd(gap)} of the {usd(credit)} credit EMA shows on this claim is EMA's own "
                      "posting, which differs from the payers' 835s: fix it. Nobody is owed that part, and nothing is sent for the rest.")
            steps[1:1] = beside
        if not b:
            # the first payer's own 835s and what EMA holds of the others say it (states._credit_no_insurer_paid)
            steps[1 + len(beside)] = "Correct the posting so the claim's allowed amount matches the first payer's 835 (its payment and the share it left)."
            # a payment of another claim posted here is named, and is the first thing to correct (once.really_overpaid)
            steps[:0] = _own_posting_steps(S._ev(f), sum(int(x[0] or 0) for x in (S._ev(f).get("real_over") or {}).get("elsewhere") or []))
        return action, steps, "Payment poster", None, "Fix it when convenient: nothing is owed back, the credit misstates the A/R"
    ev = S._ev(f)
    if f.get("signal") == "REMIT_NOT_POSTED" and ev.get("short") and ev.get("missing_claims"):
        return _posted_short_step(f, ev)
    paid = f.get("paid_cents") or f.get("shortfall_cents")
    trace = ev.get("trace_tail") or next((x.get("check_tail") for x in S.own_rows(fx) if x.get("check_tail")), None)
    action = (f"Post the payment in EMA: {grp} paid {usd(paid)} on {day(f.get('payment_date'))}"
              + (f" (trace ending {trace})" if trace else "") + ", and EMA has not posted it.")
    came = _deposit_words(ev, grp, paid) if f.get("signal") == "REMIT_NOT_POSTED" else None
    steps = [came or "Find the deposit on the bank statement (or the payer's portal) for that date and amount.",
             "Post each claim line of the remittance in EMA under that trace: payment, contractual adjustment and patient share as the 835 shows.",
             "If EMA posted it under another number, correct the number" + (
                 "." if came and not int(ev.get("deposit_cents") or 0) else "; if it never arrived, ask the payer to reissue it.")]
    if f.get("signal") == "REMIT_NOT_POSTED":
        # what the claims it pays need in EMA: a visit to find first, a write-off to take back with the money, the takeback
        # the payer kept part of it for
        ms = [m for m in ev.get("missing_claims") or [] if isinstance(m, dict)]
        steps[1:1] = [_named_claim_step(m, _payer_words(f)) for m in ms if m.get("how") == "no_ema_claim"][:3]
        steps[-1:-1] = _uncovered_words(ev) + _closed_words(ms) + _kept_back_step(ev)
    if ev.get("no_trace") and f.get("signal") == "REMIT_NOT_POSTED":
        # ema_checks (NP10): an 835 with no trace number is judged by its claims; there is no number to look for or post under.
        # An item for part of the payment names the whole deposit: its amount is what the bank shows
        dep = int(ev.get("deposit_cents") or 0)
        whole = dep > 0 and dep != int(f.get("shortfall_cents") or 0) and not ev.get("bonus_cents")
        steps = [(f"Find the deposit of {usd(dep)} on the bank statement (or the payer's portal) for that date" if whole else
                  "Find the deposit on the bank statement (or the payer's portal) for that date and amount") + f": {NO_TRACE_FIND}.",
                 f"Post each claim line of the remittance in EMA {NO_TRACE_UNDER}: payment, contractual adjustment and patient share as "
                 "the 835 shows.",
                 f"{NO_TRACE_HELD}; if it never arrived, ask the payer to reissue it."]
        unlinked = int(ev.get("no_trace_unlinked_cents") or 0)
        if unlinked:
            steps.insert(2, f"The 835 also paid {usd(unlinked)} on claims RemitWatch finds no EMA claim for. That part is not in this item: "
                            "check those claims in EMA while you post.")
    copied = _copied_words(ev) if f.get("signal") == "REMIT_NOT_POSTED" else None
    if copied:
        steps.insert(2, copied)
    if f.get("signal") == "REMIT_NOT_POSTED":
        steps[2:2] = _earlier_takeback_words(ev)
    outside = _outside_box_words(ev) if f.get("signal") == "REMIT_NOT_POSTED" else None
    if outside:
        steps.insert(2, outside)
    shared = _shared_check_words(ev, _payer_words(f), f.get("shortfall_cents")) if f.get("signal") == "REMIT_NOT_POSTED" else None
    if shared:
        steps.insert(0, shared)
    before = _number_before_words(ev) if f.get("signal") == "REMIT_NOT_POSTED" else None
    if before:
        steps.insert(0, before)
    bonus = int(ev.get("bonus_cents") or 0) if f.get("signal") == "REMIT_NOT_POSTED" else 0
    if bonus:
        # ema_checks: a payer's bonus beside the claims is never part of the money to post, but it moves the deposit
        dep = f" The deposit is {usd(ev.get('deposit_cents'))}." if ev.get("deposit_cents") is not None else ""
        steps[0] = (steps[0][:-1] + ": " + (f"it also carries the payer's bonus of {usd(bonus)}" if bonus > 0 else
                                             f"the payer took {usd(-bonus)} of an earlier bonus back from it")
                    + f", outside any claim, which EMA does not post to a claim.{dep}")
    return action, steps, "Payment poster", None, "Post it now: the deposit is in the bank and nobody else will find it"


# A payment EMA posted short, claim by claim (ema_checks._claims_unposted's 'missing_claims', the judge read of 11 Dec 2026):
# the claims it lacks are named, each with its own step, so the poster never reconciles a whole check to find one claim
NAMED_STEPS = 8


def _payer_words(f: dict) -> str:
    """The payer as a biller knows it (codes.payer_words)."""
    return S.payer_words(f)


def _kept_for(kept: dict) -> str:
    """The claims a payer kept money back for (ema_checks._kept_back): 'claim <id> (<codes>, service <date>)', three at most."""
    claims = [c for c in kept.get("claims") or [] if isinstance(c, dict)]
    if not claims:
        return "an earlier overpayment (its reference names no claim on file)"
    named = [_claim_words(c) for c in claims[:3]]
    more = len(claims) - len(named)
    return ", ".join(named[:-1] + ["and " + named[-1]] if len(named) > 1 and not more else named) + (
        f" and {more} more claim{'s' if more != 1 else ''}" if more else "")


def _deposit_words(ev: dict, payer: str, amount: Any) -> str | None:
    """Where a payment's money is in the bank, when its deposit is not the amount the page asks to post (the hand read of 29
    Dec 2026: the page sent the biller to look for $1,947, and the bank had $1,586): the deposit's own amount and why it is
    less, or that none came because the payer kept all of it for another claim. None where the two agree, or no deposit is
    known (a payer's bonus and a payment with no number have words of their own)."""
    dep = ev.get("deposit_cents")
    if dep is None or abs(int(dep) - int(amount or 0)) <= 100 or ev.get("bonus_cents") or ev.get("no_trace"):
        return None
    kept = ev.get("kept_back") if isinstance(ev.get("kept_back"), dict) else {}
    back, fee = int(kept.get("cents") or 0), int(ev.get("fee_kept_cents") or 0)
    if not int(dep):
        return f"No deposit came with it: {payer} kept all of it back for {_kept_for(kept)}." if back else None
    why = ([f"{payer} kept {usd(back)} of this payment back for {_kept_for(kept)}"] if back else []) + (
        [f"a fee took {usd(fee)}"] if fee else [])
    return (f"Find the deposit of {usd(dep)} on the bank statement (or the payer's portal) for that date"
            + (": " + ", and ".join(why) if why else "") + ".")


def _kept_back_step(ev: dict) -> list[str]:
    """The takeback a payer kept part of a payment for, to post on its own claim: without it the check never adds up."""
    kept = ev.get("kept_back") if isinstance(ev.get("kept_back"), dict) else {}
    cents = int(kept.get("cents") or 0)
    if cents <= 0:
        return []
    many = len(kept.get("claims") or []) > 1
    if not kept.get("claims"):
        return [f"Ask the payer which claim it kept the {usd(cents)} back for, and post that takeback there, so the check adds up to its deposit."]
    return [f"Post the {usd(cents)} it kept back as a takeback on {'those claims' if many else 'that claim'} too, if EMA does not show it "
            "yet: then the check adds up to its deposit."]


def _uncovered_words(ev: dict) -> list[str]:
    """What a remittance's claims say was paid beyond its check (ema_checks 'uncovered_cents', _beyond_the_check): never
    money to post, and the poster who opens the remittance reads the larger figure there."""
    cents = int(ev.get("uncovered_cents") or 0)
    if cents <= 0:
        return []
    return [f"The remittance says {usd(ev.get('claim_paid_cents'))} was paid on its claims, {usd(cents)} more than its check: that part never "
            "came to the practice (a plan can pay part of a fixed benefit to the patient). Post only what the check brought."]


def _closed_words(ms: Sequence[dict], do: str = "post") -> list[str]:
    """What has to come back with a payment on a claim EMA closed (ema_checks 'open_cents', 'off_cents' on its named claims):
    posted alone, the payment would leave the claim in credit. A line each, three claims at most; none where the claim is
    open for the whole payment. `do`: what the biller does there ('post', or 'reverse it' where an entry is undone)."""
    shut = [m for m in ms if m.get("open_cents") is not None]
    out = []
    for m in shut[:3]:
        where = "this claim" if len(ms) == 1 else _claim_words(m)
        has = f"only {usd(m['open_cents'])}" if int(m["open_cents"]) > 0 else "nothing"
        out.append(f"EMA shows {has} open on {where}: " + (
            f"take back {usd(m['off_cents'])} of the write-off there as you {do}, or the claim goes into credit." if m.get("off_cents") else
            f"see what closed it before you {do}, or the claim goes into credit."))
    if len(shut) > 3:
        out.append(f"{len(shut) - 3} more of its claims are closed in EMA the same way: look at each one's balance as you post.")
    return out


def _entries_words(m: dict) -> str:
    """The entries a person made under a payment's own check that took money out twice (ema_checks._out_twice): 'the entry of
    <day> (<code> <amount>)'."""
    by_day: dict[str, list] = {}
    for d, code, cents in m.get("undone") or []:
        by_day.setdefault(str(d), []).append(" ".join(x for x in (str(code or ""), usd(cents)) if x))
    n = sum(len(v) for v in by_day.values())
    return f"the entr{'y' if n == 1 else 'ies'} of " + " and of ".join(f"{day(d)} ({', '.join(v)})" for d, v in by_day.items())


def _out_twice_words(m: dict, payer: str) -> str:
    """One claim's step where the same money left EMA twice: what happened, and the entry to reverse."""
    whole = int(m.get("undone_cents") or 0) <= int(m.get("cents") or 0) + 100
    return (f"{_claim_words(m)[0].upper()}{_claim_words(m)[1:]}: EMA posted this payment in full, and {_poss(payer)} own takeback too "
            f"({day(m.get('own_back_on'))}). Under this payment's check {usd(m.get('undone_cents'))} was taken out once more, so the same money "
            f"is taken out twice. Reverse {'' if whole else usd(m.get('cents')) + ' of '}{_entries_words(m)}.")


def _claim_words(m: dict) -> str:
    """'claim <id> (<codes>, service <date>)' for a claim a payment's item names (ema_checks._missing_claim)."""
    bits = [", ".join(m.get("codes") or [])] if m.get("codes") else []
    if m.get("svc"):
        bits.append(f"service {day(m['svc'])}")
    return f"claim {m.get('claim') or '(no claim id on the 835)'}" + (f" ({', '.join(bits)})" if bits else "")


def _back_out_words(m: dict, payer: str) -> str:
    """What happened to a payment's money on a claim a person backed out of EMA (ema_checks._person_back_out)."""
    took = int(m.get("backed_out_cents") or m.get("cents") or 0)
    words = (f"On {_claim_words(m)}, EMA posted {usd(m.get('posted_cents') or m.get('cents'))} of {_poss(payer)} payment on "
             f"{day(m.get('posted_on'))}, and a person reversed {usd(took)} under the same check on {day(m.get('backed_out_on'))}. "
             f"No 835 from {payer} took it back")
    if took > int(m.get("cents") or 0) + 100:
        words += f", and {usd(m.get('cents'))} of it is posted under no other number"
    return words + "."


def _back_out_check(m: dict, payer: str, lacks: bool = False) -> str:
    """The check a person's back-out asks for before anything is posted: a refund to the payer, or a reversal by mistake.
    A later payer's request to reprocess goes with the first payer's newest answer (ema_checks._first_answer). With
    `lacks` (EMA holds part of the claims' money elsewhere, and a step after the claims says where: _held_elsewhere_step),
    it never says to post the claim's money again in full (the review of 11 Dec 2026: doing both would over-post the
    check)."""
    fp = m.get("first_payer") or {}
    with_ = ""
    if fp.get("date"):
        first = S.name_words(fp.get("payer")) if fp.get("payer") else "the first payer"
        share = f", {usd(fp.get('patient_cents'))} left on the patient" if fp.get("patient_cents") else ""
        with_ = f", and send it the first payer's newest answer ({first}, {day(fp['date'])}{share})"
    if lacks:
        return (f"Check that reversal in EMA. If no refund went to {payer}, the claim lacks its {usd(m.get('cents'))}, but EMA "
                f"already holds part of it elsewhere: the step below says where, and what is left to post. If {payer} was "
                f"refunded, ask {payer} to reprocess the claim{with_}.")
    return (f"Check that reversal in EMA: if no refund went to {payer}, post the {usd(m.get('cents'))} again; if {payer} was "
            f"refunded, ask {payer} to reprocess the claim{with_}.")


def _voided_words(m: dict, payer: str) -> str:
    """A claim whose EMA charge was voided (ema_checks._voided_charges): what happened, every payment of the service, and
    the decision it takes."""
    others = [o for o in m.get("others") or [] if isinstance(o, dict)]
    name = lambda o: S.name_words(o.get("payer"), "Another payer") if o.get("payer") else "Another payer"      # noqa: E731
    also = "".join(f" {name(o)} also paid {usd(o.get('cents'))} on it on {day(o.get('date'))}." for o in others)
    who = " and ".join([payer] + [name(o) for o in others])
    post = "both payments" if len(others) == 1 else "every payment" if others else "the payment"
    return (f"{_claim_words(m)[0].upper()}{_claim_words(m)[1:]}: {payer} paid {usd(m.get('cents'))}, but EMA voided its charge for "
            f"this service (EMA claim {m.get('ema_claim') or '?'}: charged {day(m.get('charged_on'))}, last posted "
            f"{day(m.get('last_posted'))}), so there is nothing in EMA to post it to.{also} Decide whether the service was the "
            f"practice's to bill: if it was, reinstate the charge in EMA and post {post}; if it was not, refund {who}, and ask "
            f"{payer} to void its claim.")


def _named_claim_step(m: dict, payer: str, lacks: bool = False) -> str:
    """One named claim's step on a payment EMA posted short. With `lacks` (EMA holds part of the claims' money elsewhere: a
    step after these says where), a claim EMA holds short says what it lacks, never to post all of it."""
    if m.get("how") == "backed_out":
        return _back_out_words(m, payer) + " " + _back_out_check(m, payer, lacks)
    if m.get("how") == "voided":
        return _voided_words(m, payer)
    if m.get("how") == "out_twice":
        return " ".join([_out_twice_words(m, payer)] + _closed_words([m], "reverse it"))
    if m.get("how") == "no_ema_claim":
        return (f"{_claim_words(m)[0].upper()}{_claim_words(m)[1:]}: {usd(m.get('cents'))} to post. RemitWatch finds no EMA claim for it: "
                "find the visit in EMA and post it there, line by line as the 835 shows.")
    if lacks:
        return f"{_claim_words(m)[0].upper()}{_claim_words(m)[1:]}: EMA lacks {usd(m.get('cents'))} of what the 835 paid on it."
    return " ".join([f"{_claim_words(m)[0].upper()}{_claim_words(m)[1:]}: post {usd(m.get('cents'))} under this payment's trace, line by line as "
                     "the 835 shows."] + _closed_words([m]))


def _held_elsewhere_step(f: dict, ev: dict, payer: str, named: int) -> str:
    """When the claims a payment EMA posted short names come to more than the item: where EMA holds the difference, by the
    item's evidence (the review of 11 Dec 2026: the step said another check of the payer held it when EMA had over-posted
    another claim of this same check). What an offset against another check of the payer took is under that check
    ('offset_cents'); the rest EMA holds under this same check beyond what the 835 paid, on the claims it names
    ('over_claims') or on claims the payment did not pay: a posting to move to the claims named."""
    short = int(f.get("shortfall_cents") or 0)
    extra = named - short
    off = min(extra, max(0, int(ev.get("offset_cents") or 0)))
    same = extra - off
    one = len([m for m in ev.get("missing_claims") or [] if isinstance(m, dict)]) == 1
    bits = []
    big = same > 100 or off > 100           # a part of a dollar or less is said only when no part is larger
    if same > (100 if big else 0):
        overs = [o for o in ev.get("over_claims") or [] if isinstance(o, dict)]
        places = [_claim_words(o) for o in overs[:3]]
        if not places or same - sum(int(o.get("cents") or 0) for o in overs) > 100:
            places.append("claims this payment did not pay")
        where = " and ".join(places) if len(places) <= 2 else ", ".join(places[:-1]) + ", and " + places[-1]
        bits.append(f"EMA holds {usd(same)} more than the 835 paid on {where}, under this same check: move it to the "
                    + ("claim above" if one else "claims above"))
    if off > (100 if big else 0):
        bits.append(f"EMA holds {usd(off)} of it under another check of {payer} near this one")
    return (("This claim comes" if one else "These claims come") + f" to {usd(named)}, but " + "; and ".join(bits)
            + f". Only {usd(short)} is left to post under this payment's trace.")


def _bonus_held_words(ev: dict, payer: str) -> str:
    """The payer's bonus EMA holds under a payment's check (ema_checks: 'bonus_held_cents', on the claims 'bonus_on'), part of
    what the check's sum asks of EMA (the review of 11 Dec 2026): where it sits, and that it is no claim's money. Empty when
    EMA holds no bonus there."""
    cents = int(ev.get("bonus_held_cents") or 0)
    if cents <= 0:
        return ""
    on = [o for o in ev.get("bonus_on") or [] if isinstance(o, dict)]
    where = (" and ".join(_claim_words(o) for o in on[:3]) if len(on) <= 2 else
             ", ".join(_claim_words(o) for o in on[:2]) + ", and other claims")
    return (f"EMA also holds {_poss(payer)} bonus of {usd(cents)} under this check" + (f", on {where}" if on else "")
            + ": the 835 pays a bonus outside any claim, so it is no claim's money.")


def _named_claims_steps(f: dict, ev: dict, payer: str) -> list[str]:
    """The steps of the claims a payment EMA posted short names, the ones not named in a line, where EMA holds the rest when
    the claims add up to more than the item (_held_elsewhere_step), and the payer's reversals of another payment set aside
    (ema_checks._unfiled_reversals)."""
    ms = [m for m in ev.get("missing_claims") or [] if isinstance(m, dict)]
    n = int(ev.get("missing_claims_n") or len(ms))
    named = sum(int(m.get("cents") or 0) for m in ms)
    # what the claims say was paid beyond the check is held nowhere in EMA (_uncovered_words); it is off a lone claim's figure already
    beyond = int(ev.get("uncovered_cents") or 0) if n > 1 else 0
    more = n == len(ms) and named - beyond > int(f.get("shortfall_cents") or 0) + 100
    steps = [_named_claim_step(m, payer, lacks=more) for m in ms[:NAMED_STEPS]]
    if n > len(steps):
        rest = n - len(steps)
        steps.append(f"And {rest} more claim{'s' if rest != 1 else ''}: compare the remittance with EMA's postings under this trace to "
                     "find them.")
    if more:
        steps.append(_held_elsewhere_step(f, ev, payer, named - beyond))
    steps += _uncovered_words(ev)
    if ev.get("kept_back"):
        kept = ev["kept_back"]
        steps.append(f"The deposit was {usd(ev.get('deposit_cents'))}: {payer} kept {usd(kept.get('cents'))} of this payment back for "
                     f"{_kept_for(kept)}. " + _kept_back_step(ev)[0])
    held = _bonus_held_words(ev, payer)
    if held:
        steps.append(held + " If it is in fact a claim's money posted on the wrong claim, move it to that claim and post only what "
                     "is still missing.")
    shared = _shared_check_words(ev, payer)
    if shared:
        steps.insert(0, shared)
    before = _number_before_words(ev)
    if before:
        steps.insert(0, before)
    steps += _earlier_takeback_words(ev)
    for words in (_copied_words(ev), _outside_box_words(ev)):
        if words:
            steps.append(words)
    for u in ev.get("unfiled_reversals") or []:
        if not isinstance(u, dict):
            continue
        codes = ", ".join(u.get("codes") or [])
        # where EMA never posted the reversal, it still holds the money the 835 took back: posting this payment's money again
        # as told would leave EMA holding both (the review of 11 Dec 2026)
        unposted = ("" if u.get("reversal_posted", True) else
                    f" EMA has not posted that reversal, so it still holds the {usd(u.get('cents'))} {payer} took back: post that "
                    f"reversal in EMA, from the 835 of {day(u.get('date'))}.")
        # the payment it reversed may be an 835 on file that EMA posted under another number (ema_checks: 'on_file')
        how = (f"that it had paid on its 835 of {day(u.get('on_file'))} and EMA had posted on {day(u.get('posted'))} under another "
               "number" if u.get("on_file") else f"that EMA had posted on {day(u.get('posted'))} with no 835")
        steps.append(f"Separately: {_poss(payer)} 835 of {day(u.get('date'))} reversed {usd(u.get('cents'))}" + (f" ({codes})" if codes else "")
                     + f" {how}. That was another payment, not this one, and the "
                     f"reversal leaves it unpaid by {payer}: check that the claim went to {payer} again and was answered." + unposted)
    return steps


def _outside_box_words(ev: dict) -> str | None:
    """What a payment paid on claims for services before EMA's Production report starts (ema_checks 'outside_box', NP6):
    the report cannot show EMA's postings of those, so the item leaves them out and the step says so. None for any other."""
    ob = ev.get("outside_box") if isinstance(ev.get("outside_box"), dict) else {}
    cents, n = int(ob.get("cents") or 0), int(ob.get("claims") or 0)
    if cents <= 0 or n <= 0:
        return None
    return (f"The 835 also paid {usd(cents)} on {n} claim{'s' if n != 1 else ''} for services before EMA's Production report starts. "
            "RemitWatch cannot check those in EMA, so they are not in this item: check them while you post.")


def _copied_words(ev: dict) -> str | None:
    """What an 835 with no trace number, or one of two versions of a remittance under one number (the release review of 22
    Dec 2026, G3), paid on claims another 835 of the payer processed the same within days (ema_checks 'copied',
    _no_trace_copies): one payment on two remittances, so the item leaves it out and the step says so. None for any other."""
    c = ev.get("copied") if isinstance(ev.get("copied"), dict) else {}
    cents, n, on = int(c.get("cents") or 0), int(c.get("claims") or 0), int(c.get("remittances") or 0)
    if not cents or n <= 0:
        return None
    which = (f"{on} other 835s of the payer, the first of {day(c.get('date'))}," if on > 1 else f"the payer's 835 of {day(c.get('date'))}"
             + (f" (trace ending {c['trace_tail']})" if c.get("trace_tail") else ", also with no trace number,"))
    did, one = ("paid", "one payment") if cents > 0 else ("took back", "one takeback")
    return (f"The 835 also {did} {usd(abs(cents))} on {n} claim{'s' if n != 1 else ''} that {which} {did} the same. That is {one} on two "
            "remittances, so it is not in this item: do not post it twice.")


def _earlier_takeback_words(ev: dict) -> list[str]:
    """The takebacks EMA has not posted of an earlier payment of the claims this payment pays again (ema_checks
    'earlier_takebacks', _takebacks_used_once): EMA still shows the first payment there, so the poster is told why this one
    is no second payment, and to post the takeback too. A line each, none for any other payment."""
    return [f"EMA still holds {usd(t.get('cents'))} of the payer's earlier payment of claim {t.get('claim')}. The payer took that back on "
            f"its 835 of {day(t.get('date'))}" + (f" (trace ending {t['trace_tail']})" if t.get("trace_tail") else "")
            + ", which EMA has not posted: post that takeback too, so the claim does not show as paid twice."
            for t in ev.get("earlier_takebacks") or [] if isinstance(t, dict) and int(t.get("cents") or 0) > 0]


def _shared_check_words(ev: dict, payer: str, left: Any = None) -> str | None:
    """One check of the payer that came on several remittances under one number (ema_checks._shared_numbers, the money-gaps
    catalog's NP2): what the check paid in all and what EMA holds under the number, so the poster posts this remittance's
    part under the same number. With `left` (a payment EMA never posted, whose step names no claim), what of it EMA holds
    on the other remittances' claims is said too, to move rather than post again (a payment posted short names it in its
    claims' steps). Remittances weeks or months apart ('first' and 'last') are not one check: the payer used one number for
    several payments (a placeholder, say), so the words say that, and that the deposit is found by its date and amount (the
    review of the unposted work, L4). None for any other payment."""
    sc = ev.get("shared_check")
    if not isinstance(sc, dict) or not sc.get("remittances"):
        return None
    if sc.get("first") and sc.get("last"):
        words = (f"The payer used this number on {sc['remittances']} remittances, from {day(sc['first'])} to {day(sc['last'])}, so the "
                 f"number alone does not say which payment this is. Together they paid {usd(sc.get('paid_cents'))}, and EMA holds "
                 f"{usd(sc.get('ema_posted_cents'))} under the number. What is listed here is what this remittance's claims lack: find "
                 "its deposit by its date and amount, and post it under the same number.")
    else:
        words = (f"This check number came on {sc['remittances']} remittances from {payer}: together they paid {usd(sc.get('paid_cents'))}, "
                 f"and EMA holds {usd(sc.get('ema_posted_cents'))} under the number. What is listed here is what this remittance's "
                 "claims lack: post it under the same number.")
    if left is not None and sc.get("on_other_claims_cents"):
        words += (f" EMA holds {usd(sc['on_other_claims_cents'])} of this remittance's money on the other remittances' claims, more "
                  f"than they were paid: move that to this remittance's claims, then post the {usd(left)} left.")
    # a takeback on another remittance of the check that EMA has not posted (the release review of 22 Dec 2026, G1): of the
    # same claim, it comes off what is listed; of another claim, it is a posting of its own that the check needs to add up
    this = "of this check" if not sc.get("first") else "under this number"
    if int(ev.get("check_takeback_cents") or 0) > 0:
        words += (f" The payer also took money back on another remittance {this} for the same claim, and EMA has not posted that either, "
                  f"so {usd(ev['check_takeback_cents'])} is off the amount listed here. Post both: this remittance's payment and that "
                  "takeback.")
    if int(sc.get("takeback_unposted_cents") or 0) > 0:
        # (less what it paid again there and EMA has not posted either: the figure is EMA's excess, not the takeback's own)
        words += (f" The payer also took money back on other claims on another remittance {this}, and EMA still shows "
                  f"{usd(sc['takeback_unposted_cents'])} more there than the payer left: post that takeback too. It is not part of the "
                  "amount listed here.")
    return words


def _number_before_words(ev: dict) -> str | None:
    """A check number the payer used on an earlier remittance too, one too old to be judged (ema_checks 'number_before', the
    review of the unposted work, L5): a biller who looks the number up in EMA finds the earlier payment there, so the step
    says whose that money is. None for any other payment."""
    nb = ev.get("number_before") if isinstance(ev.get("number_before"), dict) else {}
    n, cents = int(nb.get("remittances") or 0), int(nb.get("cents") or 0)
    if n <= 0 or cents <= 0:
        return None
    when = f"on its remittance of {day(nb.get('last'))}" if n == 1 else f"on {n} earlier remittances, the last of {day(nb.get('last'))}"
    return (f"The payer used this number before, {when}. EMA holds {usd(cents)} under the number for "
            + ("that payment" if n == 1 else "those payments") + ", not for this one.")


def _short_paid(ev: dict) -> tuple[int, str]:
    """What the 835 paid under a payment EMA posted short, as its remittance shows it: (cents, the parts in words). The
    claims' money (ema_checks 'claim_paid_cents'); when the rules left the payer's bonus beside them out of it
    ('bonus_cents': EMA does not post a bonus to a claim), the 835's total, with the claims' money and the bonus named
    apart (the release review of 14 Dec 2026: the claims' sum alone matched nothing the biller could open). Empty words
    with no bonus."""
    paid = int(ev.get("claim_paid_cents") or 0)
    bonus = int(ev.get("bonus_cents") or 0)
    if not bonus:
        return paid, ""
    part = f" and the payer's {usd(bonus)} bonus" if bonus > 0 else f", less {usd(-bonus)} of an earlier bonus the payer took back"
    return paid + bonus, f"{usd(paid)} on its claims{part}, which EMA does not post to a claim"


# what a payment's own claims explain of what EMA does not hold under its check (ema_checks: 'claims_explained_cents', each
# part under its own key): never money to post
_EXPLAINED = (("taken_back", "taken back by the payer since"), ("elsewhere", "posted in EMA under another number"),
              ("twice", "paid twice, with EMA holding the other payment"), ("fee", "the payment's own fee"),
              ("copy", "the same payment on another remittance, which EMA holds"),
              ("offset_self", "added and taken back on the same remittance"),
              ("given_back", "back with the payer before it reversed the claim, so EMA holds what its newest answer pays"),
              ("uncovered", "more than the remittance's own check, so it never came"),
              ("credited", "a takeback EMA posted twice that the payer's credit gave back"),
              ("check_takeback", "taken back on another remittance under this number, which EMA has not posted either"))


def _short_gap(f: dict, ev: dict, payer: str) -> str | None:
    """Why a payment EMA posted short is short by less than what its claims paid less what EMA holds under it: what its
    claims explain ('claims_explained_cents'), what EMA holds under another check of the payer ('offset_cents') and, on a
    check that came on several remittances, on the other ones' claims ('on_other_claims_cents') and what another version of
    the remittance carries too ('copied'), so the figures reconcile
    to the cent (the release review of 14 Dec 2026: 'paid $500.00, EMA holds $150.00: $150.00 short' left $200
    unexplained). The words after 'EMA holds $X under it', or None when nothing explains part of it (or the evidence does
    not add up, an older item: its words stay as they were)."""
    diff = int(ev.get("claim_paid_cents") or 0) - int(ev.get("ema_posted_cents") or 0)
    short = int(f.get("shortfall_cents") or 0)
    explained = max(0, int(ev.get("claims_explained_cents") or 0))
    off = max(0, int(ev.get("offset_cents") or 0))
    sc = ev.get("shared_check") if isinstance(ev.get("shared_check"), dict) else {}
    moved = max(0, int(sc.get("on_other_claims_cents") or 0))
    ob = ev.get("outside_box") if isinstance(ev.get("outside_box"), dict) else {}
    same = int((ev.get("copied") if isinstance(ev.get("copied"), dict) else {}).get("cents") or 0)
    outside = max(0, min(int(ob.get("cents") or 0), diff - explained - off - moved - same - short))    # NP6: claims the report cannot show
    if not (explained or off or outside or moved or same) or diff != explained + off + outside + moved + same + short:
        return None
    bits = []
    if same > 0:
        bits.append(f"{usd(same)} is on claims another remittance under this number paid the same")
    if moved:
        bits.append(f"EMA holds {usd(moved)} on the claims of "
                    + ("the payer's other remittances under this number" if sc.get("first") else "this check's other remittances")
                    + ", more than they were paid")
    if outside:
        bits.append(f"{usd(outside)} is on claims for services before EMA's Production report starts, which RemitWatch cannot check")
    if explained:
        parts = [(int(ev.get(k + "_cents") or 0), words) for k, words in _EXPLAINED if int(ev.get(k + "_cents") or 0) > 0]
        if len(parts) > 1 and sum(c for c, _w in parts) == explained:
            why = "; ".join(f"{usd(c)} {w}" for c, w in parts)
        else:
            why = "; ".join(w for _c, w in parts) or "what its claims show"
        bits.append(f"{usd(explained)} is not money to post ({why})")
    if off:
        bits.append(f"EMA holds {usd(off)} under another check of {payer} near this one")
    return f", {usd(diff)} less. Of that, " + ", and ".join(bits) + f": {usd(short)} short."


def _all_out_twice(f: dict, ev: dict) -> bool:
    """Whether all an item holds is money taken out of EMA twice (every claim it names, for the item's whole amount)."""
    ms = [m for m in ev.get("missing_claims") or [] if isinstance(m, dict)]
    return bool(ms) and int(ev.get("missing_claims_n") or 0) == len(ms) and all(m.get("how") == "out_twice" for m in ms) \
        and abs(sum(int(m.get("cents") or 0) for m in ms) - int(f.get("shortfall_cents") or 0)) <= 100


def _posted_short_step(f: dict, ev: dict):
    """A payment EMA posted short: the claims it lacks, each named with its own step (the judge read of 11 Dec 2026)."""
    payer = _payer_words(f)
    trace = ev.get("trace_tail")
    if _all_out_twice(f, ev):
        ms = ev["missing_claims"]
        action = (f"Fix a posting in EMA: {usd(f.get('shortfall_cents'))} of {_poss(payer)} payment of {day(f.get('payment_date'))}"
                  + (f" (trace ending {trace})" if trace else "") + " was taken out twice on "
                  + (f"claim {ms[0].get('claim')}" if len(ms) == 1 and ms[0].get("claim") else f"{len(ms)} claims")
                  + ". Reverse the second entry: nothing new is to post.")
        return action, [_named_claim_step(m, payer) for m in ms[:NAMED_STEPS]], "Payment poster", None, \
            "Fix it now: the money came, and EMA shows less than it"
    paid, parts = _short_paid(ev)
    action = (f"Post the rest of {_poss(payer)} payment in EMA: it paid {usd(paid)} on {day(f.get('payment_date'))}"
              + (f" (trace ending {trace})" if trace else "") + (f", {parts}. EMA holds " if parts else ", and EMA holds ")
              + f"{usd(ev.get('ema_posted_cents'))} under it"
              + (_short_gap(f, ev, payer) or f", {usd(f.get('shortfall_cents'))} short."))
    return action, _named_claims_steps(f, ev, payer), "Payment poster", None, "Post it now: the money came, and EMA does not hold it"


def _backed_out_choice(f: dict) -> tuple[str, list[str], str, list[str]]:
    """states.backed_out_state: every claim the item names a person reversed in EMA under the payment's own check, with no
    835 behind it: a check for a refund to the payer before anything is posted (Check first)."""
    ev = S._ev(f)
    payer = _payer_words(f)
    trace = ev.get("trace_tail")
    short = usd(f.get("shortfall_cents"))
    action = (f"Check first: a person reversed {short} of {_poss(payer)} payment of {day(f.get('payment_date'))}"
              + (f" (trace ending {trace})" if trace else "") + f" in EMA under its own check, and no 835 from {payer} took that money "
              f"back. Find out whether a refund went to {payer} before posting anything.")
    steps = _named_claims_steps(f, ev, payer)
    steps.append("Once it is posted again, press Mark posted; if a refund went to the payer, log what you found and the request to "
                 "reprocess.")
    return action, steps, "Payment poster", ["open_in_ema", "copy_instructions", "mark_posted", "log_outcome"]


def _voided_choice(f: dict) -> tuple[str, list[str], str, list[str]]:
    """states.voided_charge_state: every claim the item names has no EMA claim on file, and EMA voided its charge for the
    service the payment paid: a decision before anything is posted or refunded (Check first)."""
    ev = S._ev(f)
    payer = _payer_words(f)
    trace = ev.get("trace_tail")
    action = (f"Decide first: {payer} paid {usd(f.get('shortfall_cents'))} on {day(f.get('payment_date'))}"
              + (f" (trace ending {trace})" if trace else "") + " for a service whose charge EMA voided, so there is nothing in EMA to "
              "post it to. Decide whether the service was the practice's to bill before posting or refunding anything.")
    steps = _named_claims_steps(f, ev, payer)
    steps.append("Once the charge is back and the payment posted, press Mark posted; if the money goes back, log the refund.")
    return action, steps, "Billing lead", ["open_in_ema", "copy_instructions", "mark_posted", "log_outcome"]


def _posted_short_sentence(f: dict, ev: dict, ns: Sequence[int]) -> str:
    """The drawer's sentence for a payment EMA posted short whose missing claims the rules name; or for one EMA never posted
    (no 'short') whose claims the item names, as its state's check first reads them."""
    trace = ev.get("trace_tail")
    if not ev.get("short"):
        head = (f"The 835 paid {usd(f.get('paid_cents') or f.get('shortfall_cents'))}"
                + (f" under the trace ending {trace}" if trace else " with no trace number" if ev.get("no_trace") else "")
                + (f" {_refs(ns)}" if ns else "") + ", but EMA never posted it.")
        return " ".join([head] + _missing_claims_bits(f, ev))
    paid, parts = _short_paid(ev)
    head = (f"The 835 paid {usd(paid)}" + (f" under the trace ending {trace}" if trace else "")
            + (f" {_refs(ns)}" if ns else "") + (f": {parts}. EMA holds " if parts else ", and EMA holds ")
            + f"{usd(ev.get('ema_posted_cents'))} under it"
            + (_short_gap(f, ev, _payer_words(f)) or f": {usd(f.get('shortfall_cents'))} short."))
    return " ".join([head] + _missing_claims_bits(f, ev))


def _missing_claims_bits(f: dict, ev: dict) -> list[str]:
    """The drawer's words for the claims a payment's item names (ema_checks 'missing_claims'), what EMA holds more than the
    835 paid on its other claims, and the payer's bonus EMA holds under it."""
    ms = [m for m in ev.get("missing_claims") or [] if isinstance(m, dict)]
    bits = []
    for m in ms[:3]:
        if m.get("how") == "backed_out":
            bits.append(f"On {_claim_words(m)}, EMA posted {usd(m.get('posted_cents') or m.get('cents'))} on {day(m.get('posted_on'))} and "
                        f"a person reversed {usd(m.get('backed_out_cents') or m.get('cents'))} under the same check on "
                        f"{day(m.get('backed_out_on'))}, with no 835 behind it.")
        elif m.get("how") == "voided":
            bits.append(f"{_claim_words(m)[0].upper()}{_claim_words(m)[1:]}, {usd(m.get('cents'))}, has no EMA claim to post to: EMA "
                        f"voided its charge for this service (charged {day(m.get('charged_on'))}, last posted {day(m.get('last_posted'))}).")
        elif m.get("how") == "no_ema_claim":
            bits.append(f"{_claim_words(m)[0].upper()}{_claim_words(m)[1:]}, {usd(m.get('cents'))}, has no EMA claim RemitWatch can find.")
        elif m.get("how") == "out_twice":
            bits.append(f"On {_claim_words(m)}, EMA posted the payment in full and the payer's own takeback, and {usd(m.get('cents'))} of it was "
                        f"taken out twice, by {_entries_words(m)}.")
        else:
            bits.append(f"{_claim_words(m)[0].upper()}{_claim_words(m)[1:]} lacks {usd(m.get('cents'))} in EMA.")
    more = int(ev.get("missing_claims_n") or len(ms)) - len(bits)
    if more > 0:
        bits.append(f"And {more} more claim{'s' if more != 1 else ''}.")
    overs = [o for o in ev.get("over_claims") or [] if isinstance(o, dict)]
    if overs and more <= 0 and sum(int(m.get("cents") or 0) for m in ms) > int(f.get("shortfall_cents") or 0) + 100:
        # where the claims' money may sit on this same check (_held_elsewhere_step says to move it)
        bits.append(f"EMA holds {usd(sum(int(o.get('cents') or 0) for o in overs[:3]))} more than the 835 paid on "
                    + " and ".join(_claim_words(o) for o in overs[:3]) + ".")
    held = _bonus_held_words(ev, _payer_words(f))
    if held:
        bits.append(held)
    return bits


def _insurance_side_step(st: dict, owed: int) -> str | None:
    """What EMA's newest A/R showed of a bill to the patient it still holds on a payer's claim (states.patient_side_in_ema,
    the owner's order of 8 Dec 2026): the move to the patient's responsibility is the work. None when it showed no such row."""
    side = st.get("ar_side") or {}
    if side.get("side") != "insurance":
        return None
    status = f", claim status {side['status']}" if side.get("status") else ""
    return (f"EMA's A/R of {day(side.get('as_of'))} still holds {usd(side.get('cents'))} on the insurance side "
            f"({side.get('coverage') or 'coverage not named'}{status}): move {usd(owed)} to the patient's responsibility in EMA, then "
            "put it on the patient's next statement.")


def _bill_patient_step(f: dict, fx: dict, st: dict, tot: dict):
    """The patient's share after the payer reprocessed the line (H2): the share on the 835, never EMA's open balance when
    that still holds the contractual reduction (post the payer's answer first); a Medicaid member is never billed beyond
    the plan's copay. Where EMA's newest A/R still holds the money on a payer's claim, the step says so first."""
    action, steps, who, owed, extra = _bill_patient_step_of(f, fx, st, tot)
    side = _insurance_side_step(st, owed) if owed else None
    return action, ([side] if side else []) + steps, who, owed, extra


def _bill_patient_step_of(f: dict, fx: dict, st: dict, tot: dict):
    grp = S.payer_words(f)
    if st.get("rule") == "second_skips_deductible":
        # the patient's plan is seen not to cover the deductible (remitwatch.second_payer)
        from . import second_payer
        return second_payer.skips_step(fx, st, S.second_payer_named(fx)[0])
    if st.get("rule") == "second_pays_nothing":
        # the second payer was billed and paid $0 on every earlier bill of this patient (states.second_pays_nothing): the share
        # the first payer left is the patient's
        second = _second_name(fx)
        owed = int(st.get("size_cents") if st.get("size_cents") is not None else (f.get("shortfall_cents") or 0))
        share = S._ev(f).get("share") or "share"
        sa = S._ev(f).get("second_answer")
        if isinstance(sa, dict) and int(sa.get("to_patient_cents") or 0) > 100:
            # it answered the bill itself: paid nothing and put the share on the patient too (states._billed_second)
            second = sa.get("payer") or second
            whose = f" (its {sa['to_patient_share']})" if sa.get("to_patient_share") else ""
            return (f"Bill the patient {usd(owed)}: {second} answered on {day(sa.get('date'))}, paid nothing and left it to the patient{whose}.",
                    [f"Move the {usd(owed)} from {_poss(second)} claim to the patient's responsibility in EMA, with this visit's other shares, "
                     "and send one statement.",
                     f"If {second} pays after all, post its payment and refund the patient anything paid twice."],
                    "Patient accounts", owed, ["open_in_ema", "copy_instructions", "log_outcome"])
        h = S.second_pays_nothing(f) or {}
        return (f"Bill the patient {usd(owed)}: nothing came from {second}, and its answers to this patient's {h.get('n')} earlier bills "
                f"since {day(h.get('first'))} each paid $0 and left the share to the patient. Do not call {second}.",
                [f"Move the {share} ({usd(owed)}) from {_poss(second)} claim to the patient's responsibility in EMA, with this visit's "
                 "other shares, and send one statement.",
                 f"If {second} pays after all, post its payment and refund the patient anything paid twice."],
                "Patient accounts", owed, ["open_in_ema", "copy_instructions", "log_outcome"])
    tb = S._ev(f).get("taken_back") if f.get("signal") == "TAKEBACK" else None
    if isinstance(tb, dict) and S._ev(f).get("second_payer"):
        return _second_share_taken_back_step(f, fx, st, tb)
    if isinstance(st.get("reversed_share"), dict):
        return _reversed_share_step(f, st, tot, st["reversed_share"])
    proof = st.get("proof") or {}
    pr = int(proof.get("patient_cents") or 0)
    ema_open = tot["balance"] if tot["n"] else None
    row = next((x for x in fx["r835"]["rows"] if x["date"] == proof.get("date") and x["status"] != "22" and x.get("line_key")), None)
    co = sum(a for g, c, a in (row or {}).get("adj", []) if g == "CO")
    what = S._pr_words((row or {}).get("adj", [])) if row else "share"
    post = (f"Post {_poss(grp)} reprocessed answer of {day(proof.get('date'))} in EMA: contractual {usd(co)} and the patient's {what} {usd(pr)}, "
            f"so EMA shows {usd(pr)} open.")
    if f.get("payer_kind") == "medicaid":
        return (f"Do not bill the patient beyond the copay the state plan allows: post {_poss(grp)} answer of {day(proof.get('date'))} in EMA "
                "and write off the rest as Medicaid requires.", [post], "Patient accounts", 0, ["copy_instructions", "mark_posted"])
    owed = min(pr, ema_open) if ema_open is not None and 0 < ema_open < pr else pr
    steps, extra = [], ["mark_billed", "copy_instructions"]
    if ema_open is not None and ema_open > pr:
        steps.append(post)
        extra = ["mark_posted"] + extra
    steps.append(f"Put {usd(owed)} on the patient's next statement; the payer owes nothing more on this line.")
    return f"Bill the patient {usd(owed)}: {proof.get('text') or st.get('state_basis')}.", steps, "Patient accounts", owed, extra


def _reversed_share_step(f: dict, st: dict, tot: dict, rs: dict):
    """The bill to the patient when the payer's own first answer, since reversed, put all it allowed on the patient's share
    (sweep fix 3, P5; states._reversed_share_state): the payer owes nothing for the service, the patient owes that share
    less what EMA shows paid, and the rest of EMA's open balance is no one's to collect (the first answer's contractual
    reduction): it is taken off before the bill."""
    grp = S.payer_words(f)
    owed = int(rs.get("left") or 0)
    action = (f"Bill the patient {usd(owed)}: {_poss(grp)} own first answer allowed {usd(rs.get('allowed'))} and put all of it on the "
              f"patient's {rs.get('words') or 'share'}; it reversed that answer when the claim came again, and owes nothing for this "
              "service.")
    steps, extra = [], ["mark_billed", "copy_instructions"]
    open_ = tot["balance"] if tot["n"] else None
    if open_ is not None and open_ > owed:
        steps.append(f"EMA shows {usd(open_)} open, of which only the patient's {usd(owed)} is owed: take the other {usd(open_ - owed)} off "
                     f"({_poss(grp)} first answer named a contractual reduction of {usd(rs.get('co'))}), so EMA shows {usd(owed)} open.")
        extra = ["mark_posted"] + extra
    off = rs.get("posted_off") or {}
    if open_ is not None and open_ < owed and off.get("cents"):
        # EMA's posting rule took the patient's share off with the denial (nobody decided it): it goes back on the line first
        back = owed - max(open_, 0)
        steps.append(f"EMA shows {usd(max(open_, 0))} open: its posting rule wrote off {usd(off.get('cents'))} ({off.get('codes')}) on "
                     f"{day(off.get('date'))}, the day it posted the remittance, the patient's {usd(back)} with it, and nobody decided that: "
                     f"put {usd(back)} back on the line as the patient's {rs.get('words') or 'share'}, so EMA shows {usd(owed)} open.")
        extra = ["mark_posted"] + extra
    steps.append(f"Put {usd(owed)} on the patient's next statement; {grp} owes nothing for this service.")
    return action, steps, "Patient accounts", owed, extra


def _booked_by_service(fx: dict | None) -> str:
    """How EMA posted the check that took a part of a claim's money back, service by service, as a sentence; nothing where it is not posted, or
    on one service alone. The remittance names the claim and one amount, so this is the only record of the services (2 Jan 2027: a
    supplement had taken two surgery shares back and paid the visit's deductible in the same amount)."""
    by = ((fx or {}).get("ema") or {}).get("took") or {}
    off = [f"{usd(-c)} off {code}" for code, c in by.get("by") or () if c < 0]
    on = [f"{usd(c)} on {code}" for code, c in by.get("by") or () if c > 0]
    if len(off) + len(on) < 2:
        return ""
    return f" EMA posted it on {day(by['posted'])} as " + (f"{answer_steps._listed(off)}" if off else "") + (f"{', and ' if off else ''}{answer_steps._listed(on)}" if on else "") + "."


def _taken_part_sums(f: dict, ev: dict, fx: dict | None = None) -> list[str]:
    """The sums of a payment taken back in part (evidence taken_part: detect._emit_taken_in_part), so a person can check the amount
    by hand: what is left, what the payer usually allows and on what basis, and each dollar between the two that the item does not
    ask for, with where it is. With several paid services on the claim, how to find the one the payer meant. A second payer's is measured by
    the share the first payer leaves (detect._share_short)."""
    n = lambda k: int(ev.get(k) or 0)      # noqa: E731
    paid_on, took_on = day(((ev.get("taken_back") or {}).get("paid") or {}).get("date")), day(ev.get("taken_on"))
    first = "its claim paid" if ev.get("repeats_payment") else "allowed"
    share = bool(ev.get("second_payer"))
    out = [f"What is open: {S.group_words(ev.get('first_payer'), 'the first payer')} left {usd(n('share_cents'))} to the patient, and "
           f"{usd(n('left_cents'))} of that is paid." if share else
           f"What is left: {usd(n('allowed_cents'))} {first} on {paid_on}"
           + (" (its line lists the payer's earlier payment again)" if ev.get("repeats_payment") else "")
           + f", less the {usd(n('taken_cents'))} taken on {took_on}"
           + (f", and {usd(n('other_left_cents'))} left of its other payment of the service" if n("other_left_cents") else "")
           + f": {usd(n('left_cents'))}. It usually allows {usd(n('usual_cents'))} ({_short(ev.get('basis') or '', 160)})."]
    if share and n("patient_share_cents"):
        out.append(f"{usd(n('patient_share_cents'))} of it is the patient's by its own answer, so this item does not ask for that.")
    if n("short_before_cents"):
        out.append(f"{usd(n('short_before_cents'))} of the difference was missing before the takeback, so this item does not ask for it.")
    if n("over_elsewhere_cents"):
        out.append(f"{usd(n('over_elsewhere_cents'))} of the difference is not asked for: another service of the claim was paid that much above "
                   f"{'the share the first payer left of it' if share else 'its usual amount'}, or paid twice, and the takeback may have put that right.")
    if n("asked_elsewhere_cents"):
        out.append(f"{usd(n('asked_elsewhere_cents'))} of the difference is on the item of its other payment of the service.")
    if n("on_a_listing_cents"):
        out.append(f"The payer took {usd(n('on_a_listing_cents'))} more of this payment in a larger takeback, which is an item of its own. "
                   "That money is not in these sums.")
    if n("claim_services") > 1 and not (ev.get("taken_back") or {}).get("claim"):       # (_kept_on_its_check_step says it of the whole claim)
        kept = S.kept_on_its_check(f)
        booked = "" if kept else _booked_by_service(fx)         # (that check's postings are the payment's, no takeback's)
        out.append(f"The remittance names the claim, not the service, and the claim has {n('claim_services')} paid services. The amount is counted "
                   "on this service's payment" + (f".{booked}" if booked else ": ask which service it means." if kept else ": read in the letter which service the payer cut."))
    return out


def _post_the_takeback(f: dict, fx: dict | None, posted: str | None) -> str:
    """Whether a takeback is still to post in EMA, in a sentence of its own (`posted`: answer_steps.takeback_posted), and what closed EMA's line
    where it shows nothing open though nobody paid (answer_steps.takeback_closed)."""
    return (f"EMA already shows the takeback (posted {day(posted)}){answer_steps.takeback_closed(f, fx, posted)}." if posted else
            f"Either way post the takeback in EMA on {_claim_it_was_for(f)}, so EMA's balance is right.")


def _takeback_routes_step(f: dict, fx: dict, two: dict, today: str, post: str) -> tuple[str, list[str]]:
    """The next step of a takeback whose payer still takes a corrected or new claim past its window to dispute it (Kentucky
    Medicaid: states.takeback_routes; the owner's decision of 22 Dec 2026, question 1): (the action, its steps). While the
    dispute is open both are named, each by its day; past it only the claim, never the dispute. A payment taken back in part
    names the part, and no other payer: this one still pays the rest."""
    grp = S.payer_words(f)
    ev = S._ev(f)
    took = f"took back {usd(ev.get('taken_cents'))} of this payment" if ev.get("taken_part") else "took this payment back"
    member = " Do not bill the patient: a Medicaid member is not billed for it." if ev.get("second_payer") else ""
    claim = f"send a corrected or new claim by {day(two['claim'])}"
    last = two.get("dispute_last")
    why = answer_steps.takeback_why(f, fx) or (f"Read why {grp} took it back: its overpayment letter, its portal, or a call that gives the claim number and the "
                                               f"remittance of {day(f.get('payment_date'))}.")
    if last and today <= last:
        by = f"by {day(two['dispute'])}" if two.get("dispute") and today <= two["dispute"] else f"now (its last day is {day(last)})"
        action = f"Find out why {grp} {took}. If it was not owed, dispute it {by}; if the claim was wrong, {claim}.{member}"
    else:
        action = (f"Find out why {grp} {took}, fix what it names, and {claim}.{member} Do not dispute the takeback: "
                  f"{_poss(grp)} window for that closed on {day(last)}.")
    return action, [why, f"The limit for the claim: {_short(two.get('basis') or '', 200)}.",
                    *([] if ev.get("taken_part") else ["If another payer covered the day, bill that payer instead, inside its own filing limit."]), post]


def _claim_it_was_for(f: dict) -> str:
    """The claim money was taken back for, as the step says it: the item's own, or the one the entry's reference names. Where it names none
    on file, the page says where the number stands: it can be the patient's own, so the item does not keep it (returned.unnamed)."""
    if f.get("patient_control_number"):
        return "this claim"
    if S._ev(f).get("reference"):
        return "the claim its reference names"
    return f"the claim it was for (the remittance of {day(f.get('payment_date'))} gives a number for that claim beside the amount)"


def _other_units_step(f: dict, owed: int) -> tuple[str, list[str]] | None:
    """The step of a second payer's share of one unit of a service (a lesion) that it took back, or kept on the check that says it paid, while its payment for
    another unit of that day stands (evidence 'other_unit'): (the action, its steps). It counts the two as one; the first payer paid both, each with a share. None
    for any other takeback."""
    tb = S._ev(f).get("taken_back") or {}
    other, code = tb.get("other_unit"), f.get("procedure_code")
    if not other:
        return None
    grp, when = S.payer_words(f, "the second payer"), day(tb.get("date"))
    whole = tb.get("claim") or {}
    what = (f"its remittance of {when} says it paid {usd(owed)} for it, but it kept the money back on the same check" if S.kept_on_its_check(f) else
            f"it paid {usd(owed)} for it and took the money back on {when}")
    steps = [f"The first payer paid more than one {code} that day, and each left the patient a share. {S.whose(grp)} payment of {day(other['date'])} "
             f"({usd(other['cents'])}) is for another one. It seems to have read this one as a copy of it."]
    if whole:
        steps.append(f"That check shows {usd(whole['paid'])} for the whole claim and takes {usd(whole['kept'])} of it back: {grp} counts that as paid before.")
    return (f"Ask {grp} to pay the other {code} of this visit: {what}.",
            [*steps, f"Send {grp} the first payer's remittances for both, ask it to process this {code} as a service of its own, and press Mark sent."])


def _kept_on_its_check_step(f: dict, fx: dict | None, owed: int) -> tuple[str, list[str]]:
    """The step of a payment that its own check kept back (states.kept_on_its_check): (the action, its steps: why an insurer does that and what to
    ask, what to do where the first check never came, where it did, and EMA's line, which shows the money as paid)."""
    grp, ev = S.payer_words(f, "the payer"), S._ev(f)
    when, part = day((ev.get("taken_back") or {}).get("date")), ev.get("taken_part")
    role = " as second payer" if ev.get("second_payer") else ""
    shown = fx is not None and any((p["cents"] or 0) > 0 and str(p.get("trace_date") or "")[:10] == str(ev["taken_back"].get("date"))[:10] for p in fx["ema"]["pays"])
    whole = ev["taken_back"].get("claim") or {}         # (the entry names the claim: one question covers all of its services)
    said = (f"{usd(whole['paid'])} for this claim{role} and kept {usd(whole['kept']) if whole['kept'] != whole['paid'] else 'all'} of that back" if whole else
            f"{usd(ev.get('paid_cents'))}{role} and kept {usd(ev.get('taken_cents'))} of that back" if part else f"{usd(owed)}{role} and kept the same money back")
    steps = [f"An insurer does that when its books show the claim as paid before, by another check. No other payment of it is on file here"
             f"{', and EMA shows only this one' if shown else ''}. Ask for that check's number and date, and whether it was cashed.",
             f"It was never cashed, or there was none: ask {grp} to pay the {usd(owed)}, and press Mark sent.",
             "The practice cashed it: find it at the bank, post it in EMA on this claim, and press Done."]
    if whole:
        steps.insert(1, f"{usd(owed)} of it is counted on this service. The remittance names the claim, not the service, and it paid {whole['services']} services of it.")
    if shown:
        steps.append("EMA shows this payment as received: once you know, correct it there, so EMA's balance is right.")
    return f"Ask {grp} which check paid this claim first: its remittance of {when} says it paid {said} on that same check, so that money never came.", steps


def _second_share_taken_back_step(f: dict, fx: dict, st: dict, tb: dict):
    """A second payer's share taken back in full (F1's money-2, routed to F5; states._decide gives it the rule bill_patient,
    never for a Medicaid plan, whose share is not its member's): the coinsurance it had paid is the patient's again unless
    the takeback is disputed. Bill the patient, or dispute it while its window is open; either way the takeback is posted
    in EMA so its balance is right. What EMA shows the patient paid of the share is never billed again (states.share_to_bill)."""
    grp = S.payer_words(f, "the second payer")
    ev = S._ev(f)
    part = ev if ev.get("taken_part") else None
    owed = int((f.get("shortfall_cents") if part else tb.get("cents")) or f.get("shortfall_cents") or 0)
    when = day(tb.get("date"))
    open_ = "window to dispute the takeback closed" not in str(st.get("state_basis") or "")
    kept, posted, due = S.kept_on_its_check(f), answer_steps.takeback_posted(f, fx), S.share_to_bill(fx)
    left = due["left"]
    if due["paid"] and left <= S.SLACK_CENTS:
        went = f"never sent (its remittance of {when} says it paid, but it kept the money back on the same check)" if kept else f"took back on {when}"
        post = ("EMA shows that payment as received: take it off there, so EMA's balance is right." if kept else _post_the_takeback(f, fx, posted))
        return (f"Send the patient no bill: EMA shows that they have paid the {usd(owed)} {grp} {went}." + ("" if kept or posted else " Post the takeback in EMA."),
                [post, *([] if posted else ["Until that is done EMA can show a credit on this claim that is not there: refund none of it."]),
                 *([f"If {grp} was wrong to keep the money, dispute it (send the remittance that paid it, and the first payer's) and press Mark sent: once it pays, the "
                    "patient's money goes back to them."] if open_ else [])],
                "Patient accounts", owed, ["mark_done", *(["mark_sent"] if open_ else []), "copy_instructions"])
    rest = f" (EMA shows {usd(due['paid'])} of the {usd(owed)} paid by the patient)" if due["paid"] else ""
    bill = f"put {usd(left)} on the patient's next statement{rest} and press Billed the patient: the item then waits for the patient's payment in EMA."
    unit = _other_units_step(f, owed)
    if unit:
        post = [] if kept else [_post_the_takeback(f, fx, posted)]
        return (unit[0], [*unit[1], f"{grp} says it owes nothing: {bill}", *post], "Patient accounts", owed, ["mark_sent", "billed_patient", "copy_instructions"])
    if kept:
        action, steps = _kept_on_its_check_step(f, fx, owed)
        sums = _taken_part_sums(f, part, fx) if part else []
        return (action, [steps[0], *sums, *steps[1:3], f"{grp} says it owes nothing: {bill}", *steps[3:]], "Patient accounts", owed,
                ["mark_sent", "mark_done", "billed_patient", "copy_instructions"])
    post, says = _post_the_takeback(f, fx, posted), answer_steps.takeback_why(f, fx)
    if part:
        # (it still pays the rest, so its coverage had not ended: no other plan is looked for first)
        sums = _taken_part_sums(f, part, fx)
        took = f"took back {usd(part.get('taken_cents'))} of the {usd(part.get('paid_cents'))} it had paid as second payer (on {when})"
        if open_:
            return (f"Ask {grp} why it {took}, before the patient is billed: if the takeback is wrong, dispute it; if it is right, bill the patient {usd(left)}{rest}.",
                    [*([says] if says else []), *sums,
                     f"The takeback is wrong: dispute it with {grp} (send the remittance that paid it, and the first payer's) and press Mark sent.",
                     f"It is right: {bill}", post],
                    "Patient accounts", owed, ["mark_sent", "billed_patient", "copy_instructions"])
        return (f"Bill the patient {usd(left)}{rest}: {grp} {took}.",
                [says or f"Find out why first: {grp} says it on the phone or in its portal, by the claim number and its remittance of {when}.", *sums,
                 f"If it was right, {bill}", post],
                "Patient accounts", owed, ["billed_patient", "copy_instructions"])
    if open_:
        # (29 Dec 2026: the first line and the red box said to bill the patient; two plans had taken the share back without a word why)
        none = f"bill the patient the {usd(left)} left{rest}" if rest else "bill the patient"
        return (f"Ask {grp} why it took back the {usd(owed)} it had paid as second payer (on {when}), before the patient is billed: if another plan covers the "
                f"day, send it the claim; if none does, {none}; if the takeback is wrong, dispute it.",
                [says or f"Its remittance of {when} names the claim. The usual reasons: its coverage had ended, or another plan pays before it.",
                 "Another plan covers the day: put it on the patient's account in EMA, and send it the claim with the first payer's remittance.",
                 f"No plan covers the day: {bill}",
                 f"It was not owed: dispute it with {grp} (send the remittance that paid it) and press Mark sent.", post],
                "Patient accounts", owed, ["mark_sent", "billed_patient", "copy_instructions"])
    why = (f"Find out why {grp} took it back (its remittance of {when} names the claim): a coverage that had ended, or another plan "
           "that pays first, puts the share back on the patient.")
    action = f"Bill the patient {usd(left)}{rest}: {grp} paid the patient's share as second payer, then took it back on {when}."
    # Billed the patient (not Mark billed): the item then waits on the patient's payment in EMA (states._billed_patient),
    # never on a payer's answer to a claim marked sent
    return action, [why, f"If the takeback was owed, {bill}", post], "Patient accounts", owed, ["billed_patient", "copy_instructions"]


def _patient_why(carc: str, pr: list) -> str:
    """Why the money is on the patient, in a few words: which part of their cost share it is (a deductible, a coinsurance, a copay; the
    reasons a payer allows a service with), else the refusal's reason (on_patient), else that it is not the payer's to pay."""
    from .settled import SHARE_WORDS
    share = [SHARE_WORDS[c] for c in sorted({str(c) for _g, c, a in pr if a} or {carc}) if c in SHARE_WORDS]
    if share:
        return f"the patient's {' and '.join(share)}"
    return on_patient.of(carc).why if on_patient.kind(carc) == "refused" else "not the payer's to pay"


def _bill_patient_denial_step(f: dict, fx: dict, st: dict, tot: dict, deadline: str | None, today: str):
    """A patient-group denial (the owner's decision 2 of 2026-11-26): bill the patient what the payer put on them, never
    more than the charge less what any payer paid. A coverage-date answer also asks for the patient's current insurance
    (a plan that covered the day pays more than the patient does, within its own filing window); a missing referral also
    offers a retroactive one and a corrected claim. Billed the patient (it waits for the patient's payment in EMA) and
    Done close it; a person's choice is never undone by a run."""
    grp = S.payer_words(f)
    share = st.get("patient_share") or S.patient_share(fx)
    whole = int(share.get("cents") or 0)
    # what the patient already paid on EMA's line comes off what is billed
    owed = int(share.get("left", whole) or 0)
    so_far = (f" (the rest: EMA shows {usd(share.get('patient_paid'))} of {usd(whole)} paid by the patient)"
              if owed < whole and share.get("patient_paid") else "")
    carc, by = str(f.get("carc") or ""), share.get("by") or {}
    own = by.get("payer") or f.get("payer_group")                       # (whose answer the bill is from: its group, for the rules)
    if by:                  # (another answer than the item's own: settled.patient_answer)
        grp, carc = S.answer_words({"group": by.get("payer"), "payer": by.get("name")}, grp), by.get("carc") or carc
    pr = ", ".join(f"{g}-{c} {usd(a)}" for g, c, a in share.get("pr") or []) or f"PR-{carc}"
    why = _patient_why(carc, share.get("pr") or [])
    # what comes before any bill goes out: its steps (`before`), and the words that lead the bill's own step then (`only`), so no line of
    # the page tells a biller to bill the patient above, or below, a line that says to look first (29 Dec 2026)
    first_ = (S.ask_before_bill(fx, share) if st.get("rule") != "patient_unpaid" else None) or {}
    before: list[str] = []
    only = ""
    # decision 2's follow-ups (fx-people): a Medicaid member's missing referral is fixed with the plan, never billed; a
    # remittance that cannot tell the company's plans apart asks for the member's coverage before any bill goes out
    member = S.referral_member(fx)
    if member == "yes" and st.get("rule") != "patient_unpaid":
        return _medicaid_referral_step(f, fx, whole, deadline, today)
    if member == "unclear" and st.get("rule") != "patient_unpaid" and first_.get("ask") != "authorization":
        action = (f"Check the member's coverage before any bill goes out: {_poss(grp)} remittance does not say whether the member "
                  f"is on its Medicaid plan. A Medicaid member is never billed for a missing referral; any other member is billed "
                  f"{usd(owed)}{so_far} ({pr}: {why}).")
    elif st.get("rule") == "patient_unpaid" and not tot["n"]:
        action = (f"Check the patient's account in EMA, then send the patient another statement for {usd(owed)} or mark it Done: "
                  f"{_lower(st.get('state_basis') or '')}.")
    elif st.get("rule") == "patient_unpaid":
        action = f"Send the patient another statement for {usd(owed)}, or mark it Done: {_lower(st.get('state_basis') or '')}."
    elif first_.get("ask") == "as_second":
        # the payer came second and took the claim for one nobody had paid yet (second_payer.answered_as_first)
        paid, left = f"{first_['name']} paid {usd(first_['paid'])} first, by EMA", usd(first_["left"])
        action = (f"Ask {grp} to work the claim again as the second insurer, with {_poss(first_['name'])} remittance: its answer of {day(f.get('payment_date'))} took the "
                  f"claim for one nobody had paid yet ({pr}: {why}). {paid}, and left {left}. Bill the patient {usd(owed)}{so_far} only once it has answered and "
                  "left it to the patient.")
        before += [f"{_poss(first_['name'])} remittance is not among the files here: take it from EMA, or from that insurer's portal.",
                   f"Call {grp} or use its portal, with the claim number of its answer: say that {first_['name']} paid first. It wants the claim again: bill it in EMA "
                   f"as the second insurer with {_poss(first_['name'])} payment on the claim, then press Mark sent."]
        only = f"Only once {grp} has left it to the patient"
    elif first_.get("ask") == "diagnoses":
        # a problem visit taken as a routine exam: the order of its diagnoses first (the read of 24 Dec 2026)
        fixed = answer_steps.correction(f, fx, today)
        before += [x for x in [answer_steps.order_words(first_, grp), *fixed["steps"], what_worked.words(f, fx, grp)] if x]
        after = S.next_payer_answer(fx)
        if after and after["pr"] > 0:
            name = S.row_words(after["row"])
            name = name if name and name != "Unknown" else str(after["row"].get("payer") or "the next payer")
            before.append(f"{name} followed {_poss(grp)} answer and left the visit to the patient too. Once {grp} has changed its own, send {name} "
                          "the new remittance.")
        only = "Only if the note says the visit was routine"
        action = (f"Look at the order of the diagnoses on {f.get('procedure_code')} first: {grp} took the visit as a routine exam ({pr}). If the note shows "
                  f"a problem was treated, put that diagnosis first and {fixed['clause']}. ")
        if first_.get("settled"):
            # EMA's posting rule or a second insurer's contract took the share off: a visit that was routine leaves no bill
            off = sum((z.get("contr") or 0) + (z.get("nonc") or 0) for z in S.write_offs(fx))
            if off > 0:
                before.append(f"When you send it, reverse EMA's write-off of {usd(off)} so the line shows open until the payer answers.")
            return (f"{action}If the note says the visit was routine, let it go: {first_['settled']}.{_service_year(f)}",
                    [*before, "Once it has gone out again, press Mark sent: the item waits for the answer."], "Coder, then the biller", owed,
                    [b for b in _patient_denial_buttons(carc, first=True) if b != "billed_patient"] + ["let_go"])
        action += (f"Bill the patient {usd(owed)}{so_far} only if the note says the visit was routine"
                   + (f", and only once {st['bill_after']['to']}, to which {grp} forwarded the claim, has answered (usually by "
                      f"{day(st['bill_after']['by'])})." if st.get("bill_after") else "."))
    elif first_.get("ask") == "plan":
        # no cover with this payer that day: whoever did cover it pays first, and the patient only where nobody did (the comparison of 24 Dec
        # 2026: two claims billed to the patient at once, a year after the payer had taken its payment back)
        late = max((str(x["date"])[:10] for x in fx["r835"]["rows"] if x.get("status") == "22" and (x.get("paid") or 0) < 0 and x.get("date")), default=None)
        action = (f"Find the plan that covered the patient on {day(f.get('service_date'))} and send it the claim now"
                  + (f", with {_poss(grp)} takeback of {day(late)} as the reason it is late" if late else "")
                  + f": {grp} says {why} ({pr}). Bill the patient {usd(owed)}{so_far} only if no plan covered that day.")
        only = "Only if no plan covered that day"
        if carc == "31":
            # (it may still be the right plan, asked under a wrong number or name)
            before.append(f"Compare the member number, the name and the birth date on the claim with the patient's card first. One was wrong: put it right and "
                          f"send the claim to {grp} again.")
    elif first_.get("ask") == "network":
        # not given by a network provider: only the plan's own record says whether that is so (the read of 24 Dec 2026)
        action = (f"Check first whether the clinician and the practice were in the network of the patient's plan that day; bill the patient {usd(owed)}"
                  f"{so_far} only if they were not: {grp} put this service on the patient ({pr}: {why}).")
        only = "Only if they were not in the network"
    elif first_.get("ask") == "authorization":
        # (the read of 29 Dec 2026: a drug's authorization turned down, and a page that said only to bill the patient)
        said = {c for _g, c, _a in share.get("pr") or [] if c in S.NO_AUTHORIZATION | S.REFERRAL_CARCS} or {carc}
        doctor = carc in S.REFERRAL_CARCS               # (the plan's network or the primary care office gives it)
        codes = [str(x[0]) for x in S._ev(f).get("refused_lines") or [] if isinstance(x, (list, tuple)) and len(x) > 4 and str(x[4]) in said and x[0]]
        what = " and ".join(dict.fromkeys(codes)) or str(f.get("procedure_code") or "the service")
        action = (f"Look for the {'referral or ' if doctor else ''}authorization of {what} first: {grp} put {usd(owed)}{so_far} on the patient ({pr}: {why}). One covers the day: send {grp} its "
                  "number and ask it to work the claim again. " + (
                      f"Bill the patient {usd(owed)} only if there is none." if member != "unclear" else
                      f"None: check the member's coverage, since the remittance does not say whether the member is on its Medicaid plan. A Medicaid member is "
                      f"never billed for a missing referral; any other member is billed {usd(owed)}."))
        before += [f"Look in EMA and on {_poss(grp)} portal, under the patient and the drug or service."
                   + (" It was asked for once: read why it was turned down, and whether that decision can still be appealed." if "39" in said else ""),
                   ("None: ask the patient's primary care office for one that covers the day, and " if doctor else "None: ask ")
                   + f"{grp} whether it gives one after the service."]
        only = "Only if there is none" + (", and only if the member is not on a Medicaid plan" if member == "unclear" else "")
    elif first_.get("ask") == "second":
        # the second insurer on file has not answered: what the first one does not cover it may (states.ask_before_bill, second_payer.unasked)
        to = first_["name"]
        by_, words = answer_steps.second_by(f, fx, first_["group"], today)
        put_there, last = f"{grp} put this service on the patient ({pr}: {why})", f"Bill the patient {usd(owed)}{so_far} only once it has answered and left it to the patient."
        if first_.get("sent"):
            action = f"Ask {to} about the claim sent to it on {day(first_['sent'])}: no answer has come, and {put_there}. {last}"
            before.append(f"{to} has no record of it: bill it again as the second insurer, with {_poss(grp)} answer on the claim, and press Mark sent. {words}")
        else:
            action = (f"Send the claim to {to}, with {_poss(grp)} remittance of {day(f.get('payment_date'))}" + (f", by {day(by_)}" if by_ else "")
                      + f": {put_there}, and EMA holds {to} as the patient's second insurer, which has not answered. {last}")
            before.append(f"In EMA, bill {to} as the second insurer with {_poss(grp)} answer on the claim, then press Mark sent. {words}")
        only = f"Only once {to} has left it to the patient"
    else:
        action = f"Bill the patient {usd(owed)}{so_far}: {grp} put this service on the patient ({pr}: {why})."
        if carc in on_patient.NEEDS_NOTICE and f.get("payer_kind") == "medicare" and not by:
            before.append("Find the advance notice (ABN) the patient signed before the service, in their documents in EMA: for a service Medicare calls not "
                          "necessary, or too frequent, a patient may be billed only where they knew beforehand that it might not pay. No notice there: ask the "
                          "practice manager before a statement goes out.")
    action += _service_year(f)
    steps: list[str] = [f"Post {_poss(grp)} answer of {day(by['on'])} in EMA first, so the line shows what the patient owes."] if by.get("on") else []
    if carc == "242" and st.get("rule") != "patient_unpaid":
        steps.append(f"In the network that day: ask {grp} to work the claim again as in network, with the participation letter or its start date "
                     "(credentialing has it). Nothing goes to the patient but their own share.")
    if member == "yes":
        # a person billed a Medicaid member before (their choice stands): another statement is not the way, the plan is
        steps.append(f"Before another statement: the member is on a Medicaid plan ({grp}), whose payment is payment in full, and a "
                     "missing referral is the practice's to fix: get a retroactive referral and send a corrected claim instead, or "
                     "press Done.")
    # a payer that answered after it on the same service (the next payer) and put it on the practice (CO), paying nothing
    # and putting nothing on the patient: billing the patient may break that payer's terms, so the step says so first. The
    # owner's decision still bills the patient by default; a person who finds the terms forbid it presses Done
    # (never of the answer the bill itself is from: what it took off as contractual is not in the bill)
    nxt = S.next_payer_answer(fx)
    if nxt and nxt["co"] > 0 and not (by and S.row_group(nxt["row"])[0] == own and nxt["pr"] >= whole):
        name, kind = S.row_words(nxt["row"], "the next payer"), S.row_group(nxt["row"])[1]
        codes = ", ".join(nxt["co_codes"])
        medicaid = " (a Medicaid member is not billed for what Medicaid puts on the practice)" if kind == "medicaid" else ""
        if nxt["pr"] <= 0 and nxt["paid"] <= 0:
            steps.append(f"Before billing: {name} answered after it and put this service on the practice ({codes}), with nothing paid. If "
                         f"that plan's terms forbid billing the patient for it{medicaid}, do not bill: press Done.")
        elif nxt["pr"] > 0:
            # the next payer took part off as contractual and set the patient's part itself (states.patient_share bills no
            # more than that): the part on the practice is not the patient's to pay (review r1-5)
            steps.append(f"Before billing: {name} answered after it: it took {usd(nxt['co'])} off as contractual ({codes}), which is not "
                         f"the patient's to pay, and put {usd(nxt['pr'])} on the patient ({', '.join(nxt['pr_codes'])}): bill no more "
                         f"than that{medicaid}.")
        else:
            # the next payer paid part, took the rest off as contractual and put nothing on the patient: its answer may have
            # settled the service, which a person checks before billing (whether that closes it is not decided here)
            steps.append(f"Before billing: {name} answered after it: it paid {usd(nxt['paid'])}, took {usd(nxt['co'])} off as contractual "
                         f"({codes}), which is not the patient's to pay, and put nothing on the patient. If its answer settled the "
                         f"service{medicaid}, do not bill: press Done.")
    first = share.get("first") or []
    if first and st.get("rule") != "patient_unpaid":
        # the payer that pays first processed the claim before this answer: the bill is what it left on the patient
        # (states.patient_share), never this answer's whole charge
        groups = " and ".join(sorted({S.answer_words(x) for x in first}))
        each = ", ".join(f"{x['code']} {usd(x['pr'])}" + (f" ({', '.join(x['pr_codes'])})" if x["pr_codes"] else "") for x in first)
        steps.append(f"Before billing: {groups} processed the claim first and left {usd(whole)} on the patient ({each}); what it took off "
                     f"as contractual is not the patient's to pay: bill no more than that.")
    steps += before                     # (after what a later payer's answer may have settled: that is looked at before anything goes out)
    side = _insurance_side_step(st, owed) if st.get("rule") != "patient_unpaid" else None
    took = st.get("takeback")
    if took:
        # EMA closed the line on a payment the payer took back since: until that is posted nothing shows as the patient's
        post = (f"First post {_poss(grp)} takeback of {usd(took['cents'])}" + (f" of {day(took['on'])}" if took.get("on") else "")
                + " in EMA: the line still shows it as paid and closed.")
        bill = f"Then move {usd(owed)} to the patient's responsibility and put it on the patient's next statement."
        if only:
            steps.append(post)
        else:
            bill = f"{post} {bill}"
    elif side:
        # the owner's order of 8 Dec 2026: EMA's newest A/R still holds the money on a payer's claim, so moving it to the
        # patient is the work (states.patient_side_in_ema)
        bill = side
    elif tot["n"] and tot["balance"] >= owed:
        bill = f"EMA shows {usd(tot['balance'])} open on this line: put {usd(owed)} on the patient's next statement."
    elif tot["n"] and (tot["noncontractual"] or 0) > 0:
        bill = (f"EMA wrote {usd(tot['noncontractual'])} off on this line: reverse that write-off so the line shows {usd(owed)} owed by "
                "the patient, then put it on the patient's next statement.")
    elif tot["n"]:
        bill = (f"EMA shows {usd(tot['balance'])} open on this line: move {usd(owed)} to the patient's responsibility, then put it on the "
                "patient's next statement.")
    else:
        bill = f"Put {usd(owed)} on the patient's next statement in EMA (EMA shows no line for this service here)."
    alt = None if first_.get("ask") in ("as_second", "diagnoses", "second") else \
        _patient_denial_other_way(carc, deadline, today, None if by else answer_steps.correction(f, fx, today))
    if alt and only:
        steps.append(alt)               # (what comes before the bill stands above it)
    steps.append(f"{only}: {bill if bill.startswith('EMA') else bill[:1].lower() + bill[1:]}" if only else bill)
    if alt and not only:
        steps.append(alt)
    steps.append("Once the patient is billed, press Billed the patient: the item waits for the patient's payment in EMA and closes when "
                 "EMA shows it. Or press Done to close it yourself.")
    return (action, steps, "Coder, then the biller" if first_.get("ask") == "diagnoses" else "Patient accounts", owed,
            _patient_denial_buttons(carc, first=bool(only)))


def _service_year(f: dict) -> str:
    """The service's year at the end of a bill-the-patient step (the owner's decision 2, its follow-up: how old a bill
    would be is plain on the step, and the lists filter by it; what to do with the older ones is the owner's call)."""
    y = str(f.get("service_date") or "")[:4]
    return f" Service year: {y}." if y.isdigit() else ""


def _medicaid_referral_step(f: dict, fx: dict, owed: int, deadline: str | None, today: str):
    """A missing referral (PR-288, PR-243) for a member on a Medicaid plan (states.medicaid_member): never billed to the patient,
    since Medicaid's payment is payment in full and the referral is the practice's to fix. A retroactive referral and a
    corrected claim inside the plan's window (a dispute of its answer past that), or Done when the plan will not take one (the owner's decision 2, its
    follow-up). Returns what the plan put on the patient for it; _next shows the plan's rate instead where the state sized
    the item at it (states.MEDICAID_REFERRAL_SIZE): what the plan pays once the referral is on the claim."""
    grp = S.payer_words(f, "the plan")
    by = f" by {day(deadline)}" if deadline and str(deadline) >= today else ""
    fixed = answer_steps.correction(f, fx, today)
    late = fixed["way"] == "dispute" and bool(fixed["until"])       # (past the plan's limit for a corrected claim, its answer can still be disputed)
    action = (f"Get a retroactive referral and {fixed['clause'] if late else 'send a corrected claim'}; if the plan will not take one, mark it Done. The member "
              f"is on a Medicaid plan ({grp}): a missing referral is never billed to the patient." + _service_year(f))
    steps = ["Ask the member's primary care office for a retroactive referral for this visit, " + (
                 f"dispute {_poss(grp)} answer with the referral by {day(fixed['until'])}" if late else f"send {grp} a corrected claim with the referral number{by}")
             + ", then press Mark sent.",
             *(fixed["steps"] if late else []),
             f"If {grp} will not take a retroactive referral, press Done and say so: the member is not billed, since Medicaid's "
             "payment is payment in full."]
    sides = S.ar_sides(fx, str(f.get("payment_date") or "")[:10])
    held = sum(S._ar_cents(a) for a in sides["patient"])
    if held:
        # (the read of 29 Dec 2026: the whole visit stood on the member's own account, and EMA's statements bill what stands there)
        steps.append(f"EMA's A/R of {day(sides['as_of'])} holds {usd(held)} of this visit on the patient's own account: move it back to the plan's claim, "
                     "so that no statement goes out for it.")
    return action, steps, "Biller", int(owed or 0), ["mark_sent", "mark_done", "copy_instructions"]


def _patient_denial_other_way(carc: str, deadline: str | None, today: str, fixed: dict | None = None) -> str | None:
    """The other way out of a patient-group denial, by its reason: a plan that covered the day, a retroactive referral, a
    corrected diagnosis or code. `fixed`: how a correction goes to this payer (answer_steps.correction; Original Medicare takes no corrected
    claim), None where the answer is another payer's than the item's."""
    if carc in on_patient.NOT_ITS_MEMBER:
        return ("Ask the patient for their current insurance: a plan that covered that day pays more than the patient does. If they "
                "have one, update it in EMA and send the claim to that plan within its filing window, then mark it sent.")
    if carc == "288":
        open_window = bool(deadline) and str(deadline) >= today
        return ("Or get a retroactive referral from the patient's primary care office and send a corrected claim with the referral "
                "number" + (f" by {day(deadline)}" if open_window else "") + ", then mark it sent.")
    if carc in ("119", "35", "151"):
        return "If the count looks wrong, ask the payer for the services it counted before the bill goes out."
    if carc in ("49", "204", "96", "167", "50", "55"):
        if fixed and not fixed.get("until") and fixed["way"] == "dispute":
            return None                 # (every window has closed: nothing can go to the payer any more)
        if carc in ("50", "55"):
            by = str((fixed or {}).get("dispute") or "")
            return ("If the visit note shows why the service was needed, dispute the answer with it first" + (f", by {day(by)}" if by >= today else "") + ".")
        way = fixed["clause"] if fixed else "send a corrected claim"
        return (f"If the visit treated a problem rather than a routine check, correct the diagnosis and {way} instead." if carc == "49" else
                f"Or, if a covered code or diagnosis applies, {way}.")
    return None


def _patient_denial_buttons(carc: str, *, first: bool = False) -> list[str]:
    """The buttons of a patient-group denial. `first`: something goes to a payer before any bill (its diagnoses put right, the plan that covered
    the day): Mark sent leads, on the page too (next_step's ask_first)."""
    bill = ["billed_patient", "mark_done", "copy_instructions"]
    return ["mark_sent"] + bill if first else bill + (["mark_sent"] if carc == "288" or carc in on_patient.NOT_ITS_MEMBER else [])


def _sent_to_patient_step(f: dict, st: dict, proof: dict) -> tuple[str, list[str], str]:
    """The payer sent its payment to the patient (reason 100, states._paid_to_patient), and either nobody may bill the patient for it
    (Medicare on an assigned claim, Medicaid: states.never_billed_the_payers_part) or nobody can see here whether the patient paid the
    practice (cant_check_patient): the patient's payment is looked for in EMA first. Medicare pays the patient on an assigned claim only
    where the claim says the patient had already paid (the read of 29 Dec 2026: 28 of 28 claims), so its step asks what that was for."""
    grp, sent, own = S.payer_words(f), usd(proof.get("sent_cents")), int(proof.get("share_cents") or 0)
    code = f.get("procedure_code") or "this service"
    unseen = (f" RemitWatch cannot see the patient's account for this date of service.{_service_year(f)}" if st.get("work_state") == "cant_check"
              else "")
    paid = f"{grp} sent its {sent} to the patient on {day(proof.get('date'))}"
    if not S.never_billed_the_payers_part(f, proof):
        owed = usd(proof.get("patient_cents"))
        return (f"Look for the patient's payment of {code} in EMA before billing {owed}: {paid}.{unseen}",
                [f"No payment from the patient there: put {owed} on the patient's next statement and press Billed the patient. The item then waits "
                 "for the patient's payment.",
                 "The patient paid it: press Done and say what EMA shows."], "Patient accounts")
    if f.get("payer_kind") == "medicaid":
        return (f"Look for the patient's payment of {code} in EMA: {paid}. Never bill a Medicaid member beyond the copay.{unseen}",
                ["Press Done and say what EMA shows."], "Patient accounts")
    theirs = [f"Only {usd(own)}, their own share, may go on a statement, where EMA shows it unpaid."] if own > 0 else []
    seen = proof.get("pat_paid")
    if seen is not None and seen <= 0:
        # EMA's line answers it: what the claim said the patient had paid was for the visit's other services, or was never paid (six of six,
        # the read of 29 Dec 2026). What to ask of the patient is the practice's decision, so the page hands over the facts it needs
        return (f"Tell the practice manager: {paid.replace(' to the patient', f' for {code} to the patient', 1)}, and EMA shows no payment by the "
                f"patient for {code}.",
                ["Medicare pays the patient on such a claim when the claim says the patient had already paid. What it said was for the visit's "
                 f"other services, or was never paid: either way the patient holds {sent} that belongs to the practice.",
                 "The practice manager decides whether to ask the patient for it. Never put it on a statement as their share: on a claim the "
                 "practice took assignment for, the patient owes Medicare's deductible and coinsurance and nothing more."] + theirs +
                [f"If the patient has paid it since EMA's last report: post that payment to {code}, then press Done and say what EMA shows.",
                 "So that it does not happen again: a Medicare claim that is sent again shows only what the patient paid for the services "
                 "Medicare still has to pay."], "Practice manager")
    part = f" EMA shows {usd(seen)} of it on this service." if seen else ""
    return (f"Look for the patient's payment of {code} in EMA: {paid}, as Medicare does when the claim says the patient had already paid.{part}{unseen}",
            ["The patient paid for this service: post that payment to it, then press Done and say what EMA shows.",
             f"The patient paid for the visit's other services only: tell the practice manager. Never bill the patient the {sent}: on a claim "
             "the practice took assignment for, the patient owes Medicare's deductible and coinsurance and nothing more."] + theirs, "Patient accounts")


def _cant_check_patient_step(f: dict, fx: dict, st: dict, facts: str, today: str) -> tuple[str, list[str], str]:
    """A patient-group denial RemitWatch cannot see the patient's side of (states: cant_check_patient, no EMA line and no
    Production report covering its date of service): check the patient's account in EMA first, never a bill on a guess."""
    if (st.get("proof") or {}).get("sent_cents"):
        action, steps, who = _sent_to_patient_step(f, st, st["proof"])
        return action, steps + [facts], who
    grp = S.payer_words(f)
    tb = S._ev(f).get("taken_back")
    if S.second_share_back(f) and isinstance(tb, dict):
        owed = usd(int(tb.get("cents") or f.get("shortfall_cents") or 0))
        return (f"Check the patient's account in EMA before billing {owed}: {grp} had paid it as second payer and took it back on {day(tb.get('date'))}, but "
                "RemitWatch cannot see that account for this date of service." + _service_year(f),
                [f"If EMA shows the {owed} still open: ask {grp} why it took it back. Another plan covers the day: send it the claim. None does: put it on "
                 "the patient's next statement and press Billed the patient.",
                 "If the patient or another plan paid it, or it was written off, press Done and say what EMA shows.", facts], "Patient accounts")
    share = st.get("patient_share") or S.patient_share(fx)
    owed = usd(share.get("cents"))
    carc = str(f.get("carc") or "")
    pr = ", ".join(f"{g}-{c} {usd(a)}" for g, c, a in share.get("pr") or []) or f"PR-{carc}"
    why = _patient_why(carc, share.get("pr") or [])
    action = (f"Check the patient's account in EMA before billing {owed}: {grp} put this service on the patient ({pr}: {why}), but "
              "RemitWatch cannot see that account for this date of service." + _service_year(f))
    steps = [f"If EMA shows the {owed} still open on the patient, put it on the patient's next statement and press Billed the patient: "
             "the item then waits for the patient's payment.",
             "If the patient paid it, or the share was settled or written off, press Done and say what EMA shows."]
    if S.referral_member(fx) == "unclear":
        # decision 2's follow-up: the remittance cannot tell the company's plans apart, so the coverage comes first
        steps.insert(0, f"First check the member's coverage: {_poss(grp)} remittance does not say whether the member is on its "
                        "Medicaid plan, and a Medicaid member is never billed for a missing referral.")
    alt = _patient_denial_other_way(carc, st.get("deadline"), today, answer_steps.correction(f, fx, today))
    if alt:
        steps.append(alt)
    steps.append(facts)
    return action, steps, "Patient accounts"


def _policy_step(f: dict):
    """EMA books a payer's denials as contractual write-offs (C7), so they never reach a denial queue: the owner accepts the
    pattern as policy, or has EMA post the reason as non-contractual (M11). The pattern is the owner's policy key."""
    ev = S._ev(f)
    grp = S.payer_words(f)
    reason = str(ev.get("reason") or f.get("carc") or "")
    lines = ev.get("lines") if isinstance(ev.get("lines"), int) else None
    total = ev.get("written_off_cents")
    inside = ev.get("inside_window_cents")
    year = ev.get("year")
    bits = []
    if lines:
        bits.append(f"{lines} lines")
    if total:
        bits.append(f"{usd(total)}" + (f" in {year}" if year else ""))
    action = (f"EMA writes {_poss(grp)} {reason} denials off as contractual" + (f" ({', '.join(bits)})" if bits else "")
              + ", so they never reach a denial queue" + (f"; {usd(inside)} is still inside its window" if inside else "")
              + ". Owner: accept them as policy, or have EMA post this reason as non-contractual so those lines are worked.")
    steps = []
    if ev.get("next_step"):
        steps.append(str(ev["next_step"]))
    codes = [c for c, _v in ev.get("top_codes") or []]
    if codes:
        steps.append("The codes it touches most: " + ", ".join(codes[:6]) + ".")
    return action, steps, "Owner, with the billing lead", f"{grp}|||{reason}"


# What to do, in short, on an item whose evidence says more than its signal (the release review of 22 Dec 2026): a claim its
# payer answered in part, or that EMA last called Rejected or not sent; a denial the payer may have paid on another claim, or
# paid in part; a second payer's share whose first payer is known to EMA alone; a payment whose 835 carries no trace number.
# Each is worded here once. The drawer's step says it and adds its detail, and the Worklist export, Ask and the item's What to
# do box say it as it is (short_step, which appeals.next_step reads first). They said the signal's own step, which contradicted
# the drawer: "Send what the remark asks for ... and resubmit" for a denial the payer had since paid in part, "Send the claim
# ... with the first payer's remittance" where none is on file.
SHORT_STEP_SIGNALS = ("NO_ANSWER", "SECONDARY_NOT_BILLED", "REMIT_NOT_POSTED", "REJECTED_PRE_PAYER", "NOT_SENT")
NO_TRACE_FIND = "the 835 carries no trace number, so its date and amount are the way to find it"
NO_TRACE_UNDER = "under the deposit's own number (the EFT trace or check number the bank shows)"
NO_TRACE_HELD = "If EMA already holds the money under another number, there is nothing to post"


def _codes_said(f: dict) -> str:
    """The codes an item is about, as a step names them."""
    return ", ".join(sorted({c for _s, c in S._service_keys(f)})) or (f.get("procedure_code") or "")


def _unanswered_says(f: dict, filing: str | None, today: str) -> str | None:
    """_evidence_says, with the word that a filing limit it names is not confirmed (unanswered.usual_limit)."""
    return unanswered.usual_limit(f, _evidence_says(f, filing, today))


def _evidence_says(f: dict, filing: str | None, today: str) -> str | None:
    """What a never-answered item's own evidence says to do, with the day a claim sent now must reach the payer by (its
    first-filing limit, which can come before the item's own day `filing`: _send_by_words); None where the evidence says no
    more than that no answer came."""
    if f.get("signal") != "NO_ANSWER":
        return None
    f = unanswered.with_limit(f, filing)
    ev, grp, codes = S._ev(f), _payer_words(f), _codes_said(f)
    twin, ip = ev.get("payer_id_twin"), ev.get("answered_in_part")
    if isinstance(twin, dict) and twin.get("use") and twin.get("sent_to"):
        use, was = twin["use"], twin["sent_to"]
        return (f"Send it again now as a new claim to {grp} under payer ID {use}, not {was}: this patient's claim of "
                f"{day(twin.get('service_date'))} went under payer ID {was} with no answer, and {grp} paid it on {day(twin.get('paid_on'))} "
                f"after it went under {use} on {day(twin.get('resent'))}." + _send_by_words(ev, grp, filing, today))
    if ev.get("never_reached") and ev.get("ema_status"):
        # (EMA's print batch, Rejected or Invalid: the payer never got it, so nobody is asked whether it is on file)
        said = unanswered.says(f, filing, today)
        return said or (
            f"EMA last called this claim {ev['ema_status']} on {day(ev.get('status_as_of'))}, and no report since shows it sent again or "
            f"answered: check {_poss(grp)} portal for it, and if it is not on file, fix it and send it as a new claim."
            + _send_by_words(ev, grp, filing, today))
    if isinstance(ip, dict) and ip.get("source") == "835":
        from .ema_checks import left_out_send_words
        chk = f" (check ending {ip['check_tail']})" if ip.get("check_tail") else ""
        return (f"{_poss(grp)} remittance{_of_day(ip)}{chk} answers {', '.join(ip.get('codes') or [])} and does not name {codes}, and no other "
                f"remittance on file answers it: ask {grp} whether it has {codes} on this claim and to process it, or "
                f"{left_out_send_words(ip, codes)}." + _send_by_words(ev, grp, filing, today))
    if isinstance(ip, dict) and ip.get("codes"):
        return (f"{grp} answered {', '.join(ip['codes'])} on {day(ip.get('on'))}, and nothing is posted in EMA for {codes}: read that answer "
                f"(the EOB) first, then post what it says, or ask {grp} to process {codes}.")
    return unanswered.says(f, filing, today)


def _found_payment_says(f: dict) -> str:
    """What a denial says to do when a payment found may be its own, or paid part of it (its hint, states.CHECK_HINTS)."""
    grp, hint = S.payer_words(f), str(f.get("hint") or "")
    ps = S._ev(f).get("paid_short") if hint.startswith("Partly paid") else None
    if isinstance(ps, dict):
        claim = ps.get("claim") or "that claim"
        if ps.get("as_later"):
            # it paid the day's dearest procedure as a later one, and no other as the first (refused_day.paid_as_later): no
            # contract explains that
            return (f"Ask {grp} to reprocess claim {claim} for the {usd(ps.get('left_cents'))} left (a reconsideration of that answer). "
                    f"{ps['as_later']}.")
        return (f"Check first: {hint}. Open {_poss(grp)} answer on claim {claim}: if its contract pays this service no more than that, let it "
                f"go with that reason; if not, ask {grp} to reprocess claim {claim} at its rate for the {usd(ps.get('left_cents'))} left (a "
                "reconsideration of that answer).")
    return (f"Check first: {hint}. Open that claim and see whether it pays this service; if it does, mark this item Paid with that "
            "payment; if not, work the denial.")


def _first_eob_says(f: dict, second: str) -> str:
    """What a second payer's share says to do when the first payer's answer is in EMA alone (detect.run_secondary_ema_alone): its payment, or a price
    it put wholly on the patient. A Medicaid plan's price is said as the other second payer items say it."""
    ev = S._ev(f)
    first, share = S.first_words(f, "the payer"), ev.get("share") or "the patient's share"
    owed, price = usd(int(f.get("shortfall_cents") or 0)), S.medicaid_price_words(ev, "It")
    if price or ev.get("wholly_on_patient"):
        return (f"Get {_poss(first)} EOB, then bill {second}: by EMA's postings {first} {S.first_payer_left(f)}, and nothing from {second} is on file."
                + (f" {price}." if price else ""))
    # where EMA holds no allowed amount and no write-down from the first payer, only that EOB says the share
    what = f"the share it says, {owed} at most by EMA's postings" if ev.get("share_unknown") else f"{owed} (the {share.removeprefix('the ')})"
    return (f"Get {_poss(first)} EOB, then bill {second} for {what}: EMA shows {first} paid "
            f"(posted {day(f.get('payment_date'))}), and nothing from {second} is on file.")


def _no_trace_says(f: dict) -> str:
    """What a payment whose 835 carries no trace number says to do, with the day and the whole deposit the bank shows (the
    drawer's step gives them apart), and what of it another remittance already carries."""
    ev = S._ev(f)
    dep = int(ev.get("deposit_cents") or 0)
    copied = _copied_words(ev)
    return (f"Find the {usd(dep) + ' ' if dep > 0 else ''}deposit of {day(f.get('payment_date'))} on the bank statement (or the payer's "
            f"portal): {NO_TRACE_FIND}. Post the payment in EMA {NO_TRACE_UNDER}. {NO_TRACE_HELD}." + (f" {copied}" if copied else ""))


def _row_filing_day(f: dict, today: str) -> str | None:
    """_filing_day, from a stored row."""
    return None if usual_limit.taken(f) else S.last_day(f.get("appeal_deadline"), S.row_legal(f), today, f.get("closes_on"))


def short_step(f: dict, today: str | None = None) -> str | None:
    """The drawer's step, in its own words, for an item in Work now whose evidence says more than its signal, from its row
    (with its evidence, parsed or as the store keeps it) on the practice's day (`today`); None where the signal's own step
    fits, or another rule decides the drawer's step. Which work the drawer gives it is asked of states.route_of, as the
    drawer does: never the first problem's step under a follow-up or a check a person makes first (insights.due_now says
    those), on a claim waiting for EMA's posting, on a denial lost to late filing or on one only a reopening can still fix.
    Where the drawer's first step is to check what may be the answer already (ema_checks.left_out_check_first), that is said
    first."""
    sig, rule, hint = f.get("signal") or "", f.get("state_rule") or "", str(f.get("hint") or "")
    found = hint.startswith(S.CHECK_HINTS)
    if f.get("work_state") == "cant_check" and rule == silence.RULE:
        return silence.STEP
    if f.get("work_state") == "cant_check" and sig == "NO_ANSWER":
        t = S._today(today)
        said = unanswered.cant_check_says(f, _row_filing_day(f, t), t)
        return _clean(said) if said else None
    if (sig not in SHORT_STEP_SIGNALS and not found) or (f.get("work_state") or "work_now") != "work_now":
        return None
    late = f.get("late_kind") if rule in LATE_RULES else None
    route = S.route_of({"item": f, "outcome": {"outcome": f.get("ema_outcome")}},
                       {"work_state": "work_now", "rule": rule, "late_window": {"process": late} if late else None})
    ev, said = S._ev(f), None
    if sig == "NO_ANSWER":
        if route == "call" and rule not in S.CALL_RULES:
            t = S._today(today)
            own = _longer_filing(f) if (S.longer_worked(f) or {}).get("process") == "first_filing" else f
            said = _unanswered_says(own, _row_filing_day(f, t), t)
            if said and usual_limit.taken(f):
                said += usual_limit.first_claim_words(f, _payer_words(f))
            ip = ev.get("answered_in_part")
            if said and isinstance(ip, dict) and ip.get("source") == "835" and not ev.get("payer_id_twin") and not ev.get("never_reached"):
                from .ema_checks import left_out_check_first
                first = left_out_check_first(ip, _codes_said(f))
                said = f"{first}. {said}" if first else said
    elif sig in ("REJECTED_PRE_PAYER", "NOT_SENT"):
        if route == "corrected":
            t = S._today(today)
            # (past a limit nobody confirmed no day is known: the step says now, never the day the item itself closes)
            said = unanswered.says(f, _row_filing_day(f, t), t)
            if usual_limit.taken(f):
                said = (said or "") + usual_limit.first_claim_words(f, _payer_words(f))
    elif sig == "SECONDARY_NOT_BILLED":
        if route == "bill_secondary" and rule != "second_needs_new_answer" and not ev.get("crossover") \
                and ev.get("first_remittance") == "not on file":
            said = _first_eob_says(f, _second_name({"item": f, "ema": {"lines": []}}))
    elif sig == "REMIT_NOT_POSTED":
        if route == "post" and rule != "ready_for_posting" and ev.get("no_trace") and not (ev.get("short") and ev.get("missing_claims")):
            said = _no_trace_says(f)
    elif route == "decide" and rule not in S.DECIDE_RULES and late != "reopening" and f.get("ema_outcome") != "lost_to_timely_filing":
        said = _found_payment_says(f)
    return _clean(said) if said else None


def _answered_own(f: dict, fx: dict, st: dict, today: str) -> dict | None:
    """The step the payer's newest answer asks for (answer_steps.own) on an item worked by phone or answered again, else None: another
    payer's answer, or Medicare's crossover, is not this payer's reason."""
    a, work = st.get("answered") or {}, st.get("work") or {}
    if st.get("work_state") != "work_now" or work.get("crossover"):
        return None
    # (an answer under another product's name of the same company is still that payer's answer to this item)
    from .settled import same_company
    if st.get("rule") == "work_answered" and a.get("group") and not S._same_payer(a.get("group"), f.get("payer_group")) \
            and not same_company(a.get("group"), f.get("payer_group")):
        return None
    return answer_steps.own(_newest_reason(f, st, fx), fx, today)


def _others_request(f: dict, fx: dict, st: dict, today: str) -> dict | None:
    """The step for another payer's answer (the claim sent on to the plan that covered the day) that only asks for something (states.only_asks:
    a paper, another insurer's answer first, the patient's own): that answer read as its payer's own refusal (its claim number, its window,
    what it asks for), and where it asks for the other insurer's EOB, that EOB named: it is the answer this item is about, on file here. None
    for any other answer. (29 Dec 2026: the page said to bill the patient the whole charge; then "work that answer", with the first insurer's
    own case under it.)"""
    a, keys = st.get("answered") or {}, set(S._service_keys(f))
    row = next((x for x in fx["r835"]["rows"] if a.get("claim_key") and x.get("claim_key") == a["claim_key"] and x["status"] != "22"
                and (x.get("svc"), x.get("code")) in keys), None)
    if row is None or (a.get("paid") or 0) or (st.get("work") or {}).get("crossover"):
        return None
    rem = {*(row.get("rmk") or []), *(row.get("crmk") or [])}
    if not S.only_asks(a.get("codes"), rem):
        return None
    grp, kind = S.row_group(row)
    reason = str(a["codes"][0]).split("-", 1)
    window, mine = st.get("answer_window") or {}, ema_only.reading(f, fx)
    it = dict(mine, payer_group=a.get("group") or grp, payer_kind=kind, payer_name=row.get("payer"), payment_date=a.get("date"),
              claim_key=row.get("claim_key"), line_key=row.get("line_key"), carc=reason[-1], carc_group=reason[0], rarc=",".join(sorted(rem)),
              appeal_deadline=window.get("date"), legal_deadline=None, deadline_basis=window.get("basis"), closes_on=None, _item=None, _ema_only=False,
              evidence={"carc_group": reason[0], "same_day_codes": S._ev(f).get("same_day_codes")},
              _eob={"group": S.payer_words(f), "date": f.get("payment_date"), "codes": answer_steps._named(mine, fx).strip("()")})
    # (whatever its reason, all it says is that something is missing: never "not medically necessary", nor "another plan pays", unless that is
    # the whole of it)
    paper = S.asks_for_paper(a["codes"], rem)
    plan = reason[-1] == "22" and not paper
    it.update(signal="DENIED_OTHER" if plan else "DENIED_MISSING_INFO", category="denial", actionable="review" if plan else "correct_and_resubmit")
    if plan:
        do, steps, who, _cents = _cob_step(it, dict(fx, item=it), {}, 0)
        got = {"kind": "cob", "do": do, "steps": list(steps), "who": who, "packet": False}
    else:
        got = answer_steps.own(it, dict(fx, item=it), today)
    if got and reason[0] == "PR" and (paper or plan):
        # (where the patient has to answer the insurer, the step itself says when to bill them)
        why = "only until it has the paper" if paper else "only because it says another insurer pays first"
        got["steps"].append(f"Do not bill the patient for this answer: {S.payer_words(it)} put the amount on them (PR) {why}.")
    return got


def _sent_again(f: dict, st: dict) -> bool:
    """Original Medicare refused the claim, and what was done since is that it was sent again, to Medicare (states._follow)."""
    work = st.get("work") or {}
    return work.get("kind") in ("resubmitted", "corrected") and not work.get("other_payer") and S.medicare_itself(f)


def _work_dated(work: dict) -> str:
    """When the work on file was done, as far as its source knows: EMA's reports show a claim action or a note from a day on, never the
    day a person did it ("the appeal (sent Jan 11)" named the day of the report)."""
    verb = S.WORK_WHEN.get(work.get("kind") or "", "sent")
    if not work.get("date") or work.get("dated_by") == "first_report":
        return f"{verb} on a date nobody recorded"
    if work.get("dated_by") == "first_seen":
        return f"first on EMA's {'A/R' if work.get('source') == 'ar' else 'report'} of {day(work['date'])}"
    return f"{verb} {day(work['date'])}"


def _beside_a_call(conn: sqlite3.Connection, f: dict, fx: dict, st: dict, today: str) -> str:
    """What still has to go beside a call or portal check, which asks the payer for nothing that counts: the item's own request, while one
    can still go. "" for other work, and once nothing can."""
    if (st.get("work") or {}).get("kind") != "call" or _nothing_more_can_go(f, st, today):
        return ""
    return _own_work(conn, f, fx, dict(st, answered=None, work_state="work_now", late_window=None), today)[0]


def _holds_no_window(f: dict, st: dict, grp: str, today: str) -> str:
    """What still has to go by the refusal's own last day beside a claim sent again to original Medicare, which holds no window open: its
    appeal, or the reopening once the appeal's day has passed. "" for any other work, and where nothing can go any more."""
    if not _sent_again(f, st):
        return ""
    last = st.get("last_window") or {}
    for by, basis in ((st.get("deadline"), f.get("deadline_basis")), (last.get("date"), last.get("basis"))):
        if by and str(by)[:10] >= str(today)[:10]:
            ask = "ask for the reopening" if "reopening" in str(basis or "").lower() else "send the appeal"
            return f" A claim sent again holds no window open: if {grp} has not paid it, {ask} by {day(by)}."
    return ""


def _call_step(conn: sqlite3.Connection, f: dict, fx: dict, st: dict, today: str) -> tuple[str, list[str], str]:
    # (a claim no payer answered names the plan itself: a supplement's or an administrator's group is no payer to call)
    grp = S.payer_words(f)
    ev = S._ev(f)
    codes = _codes_said(f)
    billed = ev.get("billed_cents") or f.get("charge_cents")
    facts = _facts_line(f, fx)
    rule = st.get("rule") or ""
    out = S.sent_again(f) if rule == "follow_up_due" else None
    if out:
        by, to = day(st.get("deadline")), out["payer"]
        return (f"See that {to} has this claim: {out['row']}. After {by}, its first-filing limit, no new claim can go.",
                [f"Look it up on {_poss(to)} portal, or call. It is there: Log what happened > In process, and this item waits for the answer.",
                 f"Nothing there: send it again, so that it arrives by {by}, and keep the clearinghouse's acceptance report.", facts,
                 "Paid or denied: get the EOB and post or work it here."], "A/R follow-up biller")
    a = st.get("answered") or {}
    work = st.get("work") or {}
    from .settled import same_company
    switched = bool(rule == "work_answered" and a.get("group") and not S._same_payer(a.get("group"), f.get("payer_group")))
    # (another product's name of the same company is still this item's payer: its answer is read as the item's own)
    elsewhere = switched and not same_company(a.get("group"), f.get("payer_group"))
    if switched:
        # another payer answered (a rebill, Medicare's crossover): that payer is the one to work, with its own claim number
        # and reasons, never the first payer's (review 2, beyond-4)
        grp, facts = S.answer_words(a), _answer_facts(f, fx, a)
    xover = bool(work.get("crossover"))
    # Medicare's crossover reached the other payer only: Medicare's own later answer answers its own claim (review 2, mw2-4)
    wkind = (("the claim Medicare sent on (a crossover)" if switched else "its own claim") if xover else
             S.WORK_WORDS.get(work.get("kind") or "", "the work"))
    when = day(work.get("date")) if work.get("dated_by") not in ("first_report",) and work.get("date") else "on a date nobody recorded"
    fallback = _work_fallback(conn, f, fx, st)
    own = _others_request(f, fx, st, today) if elsewhere else _answered_own(f, fx, st, today)
    away = _sent_elsewhere(f, fx, st, today) if rule in ("work_stale", "follow_up_due") else None
    if own and not away and work.get("kind") != "new_claim" and own["kind"] in answer_steps.NOT_BY_PHONE and rule in ("work_stale", "follow_up_due", "person_reported_follow_up", "stored_person",
                                                                                 "work_answered") and (
            own["kind"] == "returned" or work.get("kind") in ("call", "note", "follow_up")) and not (a.get("paid") or 0):
        # a call or a note on file, and the answer still asks for something nobody can give by phone: that stays the step, after
        # the note is read (rows 95, 96, 123 and 126 of the read of 24 Dec 2026: "follow up with the payer" hid the record it
        # asked for; row 49: Medicare holds no claim it returned)
        read = (f"Read the claim's notes in EMA first ({wkind}, {_work_dated(work)}): if they say this was already done, Log what happened > In "
                "process, with the day.")
        if _sent_again(f, st):
            # (that claim may have been paid: a third one goes only where it came back too, or never arrived)
            return (f"Look up the claim sent again on {when} first: {grp} may have paid it, or still be working on it. If it came back again, or is "
                    f"not on file: {answer_steps._low(own['do'])}"), [f"Paid or pending: post it, or wait for it. {grp} has no question to answer by phone "
                                                           "on a claim it returned."] + list(own["steps"]), own["who"]
        return own["do"], [read] + list(own["steps"]), own["who"]
    if st.get("work_state") == "cant_check":
        if rule == "cant_check_patient":
            return _cant_check_patient_step(f, fx, st, facts, today)
        return _cant_check_step(f, fx, st, facts, today)
    if rule == "payment_never_arrived":
        paid = f.get("paid_cents") or f.get("shortfall_cents")
        return (f"Ask {grp} for the {usd(paid)} its informational remittance of {day(f.get('payment_date'))} reported paid: was the payment "
                "issued, on what date, for how much, under what EFT trace or check number?",
                [facts, "Issued: find it on the bank statement and post it in EMA under that trace. Not issued: ask them to send it.",
                 "Post nothing until the money arrives."], "A/R follow-up biller")
    call = returned.step(f, st, facts, fx)
    if call:
        # approved again, and the money it held back never came (returned.approved_state): nothing to appeal, one question to ask
        return call
    if rule == S.CORRECTED_SHORT_RULE:
        # the corrected claim paid short of the payer's rate (states._corrected_short): the rest is asked of the payer on that
        # claim's own answer, never a first appeal of the denial the corrected claim answered
        cc = _corrected(conn, fx)
        if not cc:
            # the dashboard's copy keeps no keyed name to tie the corrected claim's answer to the patient: the analysis's own
            # words, which name that answer and what it left
            return ((st.get("state_basis") or f"Ask {grp} for what the corrected claim left") + ".", [facts], "A/R follow-up biller")
        pcn = cc.get("pcn") or "the corrected claim"
        # an answer after another payer's: its allowed amount holds that payer's share, so what it covered is its own payment
        # and the patient's share (states.paid_on_corrected_claim)
        got = (f"it allowed {usd(cc.get('covered'))} and paid {usd(cc.get('cents'))}" if cc.get("by_allowed", True) else
               f"it answered after another payer and paid {usd(cc.get('cents'))}, {usd(cc.get('covered'))} with the patient's share")
        steps = [f"Open {_poss(grp)} answer to the corrected claim {pcn} of {day(cc.get('date'))} (check ending {cc.get('check_tail') or '?'}): "
                 f"{got}; EMA posted that check to this service.",
                 f"Its rate for this service is {usd(cc.get('rate'))}: ask {grp} to reprocess claim {pcn} at that rate (a reconsideration "
                 f"of that answer) for the {usd(cc.get('rest'))} left.",
                 "If its contract pays less for this service, let it go with that reason.", facts]
        return (f"Ask {grp} for the rest of the corrected claim {pcn}: it " + ("allowed" if cc.get("by_allowed", True) else "covered")
                + f" {usd(cc.get('covered'))} of its {usd(cc.get('rate'))} rate, {usd(cc.get('rest'))} left.", steps, "A/R follow-up biller")
    if rule == "second_role_short":
        # the owner's decision 3: what the payer that denied it as primary still owes as secondary (states._second_role_short)
        sr = ev.get("second_role") or {}
        steps = [f"Open {_poss(grp)} answer as secondary of {day(sr.get('date'))}: it paid {usd(sr.get('paid_cents'))} and owes "
                 f"{usd(sr.get('owed_cents'))} for the service in that role.",
                 f"Ask {grp} to pay the {usd(sr.get('left_cents'))} left (a reconsideration of that answer), with the primary payer's "
                 "remittance (its EOB) attached.", facts]
        if sr.get("primary_remittance") == "not on file":
            steps.insert(1, "The primary payer's remittance is not on file: get it from that payer's portal first.")
        return (f"Ask {grp} for the rest: {_lower(str(sr.get('text') or st.get('state_basis') or ''))}", steps, "A/R follow-up biller")
    if rule == "person_billed_paid":
        p = st.get("proof") or {}
        return (f"Mark it Paid: {p.get('text') or 'the second payer paid'}. Log what happened > Paid, with that amount.", [facts],
                "Biller")
    second = _second_name(fx) if f.get("signal") == "SECONDARY_NOT_BILLED" else None
    if second and rule in ("second_answered_zero", "second_left_this_line"):
        from . import second_payer
        return second_payer.answer_step(fx, st, S.second_payer_named(fx)[0], facts)
    if second and rule == "second_rejected_in_ema":
        # EMA showed the second payer's claim pending, then rejected (states: settled.second_pending_in_ema, P3 of the sweep)
        first = S.first_words(f)
        return (f"Correct {_poss(second)} claim and send it again: {_lower(st.get('state_basis') or '')}.",
                [f"Open the claim in EMA and read why {second} rejected it (the claim's history, or the clearinghouse's report).",
                 f"Correct it and send it to {second} again with {_poss(first)} remittance attached; keep the acceptance report.", facts],
                "Biller")
    if work.get("kind") == "new_claim" and rule in ("new_claim_denied_in_ema", "follow_up_due"):
        # the new claim to the payer the denial pointed to (#706 (a)): the work is with that payer, never an appeal to the
        # payer that denied it
        to = work.get("payer_group") or "the other payer"
        if rule == "new_claim_denied_in_ema":
            return (f"Find out why {to} turned down the new claim, then work its answer with {to}.",
                    [f"Open the claim in EMA and read {_poss(to)} answer (its remittance, its portal, or the clearinghouse's report).",
                     f"Send {to} what it asks for, or correct the claim and send it again; if {to} did not cover the patient that day "
                     "either, find the payer that did.", facts], "Biller")
        seen = (f"already on the first A/R, {day(work.get('date'))}" if work.get("dated_by") == "first_report" else
                f"first on the A/R of {day(work.get('date'))}")
        from .settled import only_returned
        by = answer_steps.plan_limit(f, to)[0] if only_returned(fx) else None
        again = (f" by {day(by)}." if by and by >= today else " now.") if only_returned(fx) else f" now, with {_poss(grp)} denial attached."
        return (f"Ask {to} whether it received the new claim ({seen}) and when it will pay.",
                [facts, f"Not on file: send it to {to} again{again}",
                 "Paid: post it and the item closes. Denied: work its answer."], "A/R follow-up biller")
    if f.get("signal") == "TAKEBACK" and rule == "follow_up_due" and work.get("kind") == "call":
        # the call or portal check about the takeback had no answer by its day (#706 (b)): ask where the takeback stands,
        # never whether the payer "received" a call
        tb = ev.get("taken_back") if isinstance(ev.get("taken_back"), dict) else {}
        noted = (f"dated {day(work.get('date'))}" if work.get("dated_by") == "note_date" else
                 f"first on the A/R of {day(work.get('date'))}")
        return (f"Ask {grp} where its takeback of {day(tb.get('date'))} stands: the call or portal check about it ({noted}) had no answer "
                f"by {day(st.get('follow_up_on'))}.",
                ["Quote the call and its reference number from the billing note in EMA.", facts,
                 "Repaid: post it and the item closes. Upheld: decide with the owner whether to dispute it in writing."],
                "A/R follow-up biller")
    if second and rule in ("follow_up_due", "work_answered") and work.get("kind") in ("billed", "sent", "secondary"):
        share = S._ev(f).get("share") or "share"
        if rule == "work_answered" and a and a.get("whole_claim"):
            return (f"{second} paid {usd(a.get('paid'))} for the whole claim on {day(a.get('date'))} and sent no service lines. Post it in EMA.",
                    ["This item closes once EMA shows that payment on this service.",
                     f"If it pays less than the {share} ({usd(f.get('shortfall_cents'))}), ask {second} for the rest.", facts], "Biller")
        if rule == "work_answered" and a:
            return (f"{second} answered on {day(a.get('date'))} ({', '.join(a.get('codes') or []) or 'no payment'}): open its answer and work it.",
                    [f"Ask {second} why, if the answer is a denial; send what it asks for.", facts], "A/R follow-up biller")
        price = S.medicaid_price_words(S._ev(f))
        what = f": {price}." if price else f" the {share} ({usd(f.get('shortfall_cents'))})."
        billed_on = when if when.startswith("on ") else f"on {when}"        # (an unknown day brings its own "on")
        from . import second_payer
        to, listed = second_payer.went_elsewhere(fx), S.second_payer_named(fx)[0]
        if to:
            return (f"Ask {to} whether it received the claim billed {billed_on} and when it will pay{what} EMA lists another insurer as the second payer, {listed}.",
                    [f"Check which of the two covered the patient on {day(f.get('service_date'))} (the insurance card, or an eligibility check), and correct it in EMA.",
                     f"It was {listed}: send it the claim now, with the first payer's remittance attached.",
                     f"It was {to}, and the claim is not on file there: send it again with the first payer's remittance attached.", facts], "A/R follow-up biller")
        limit, papers = str(st.get("deadline") or "9999")[:10], "the first payer's remittance attached."
        if limit < today:       # (still listed, by the later day counted from the first payer's remittance: as a new claim it is late, as this one it is not)
            papers = (f"the first payer's remittance and proof that it was first sent {billed_on} ({PROOF_SENT}): the filing limit passed on {day(limit)}.")
        again = f"Not on file: send it again to {second} now, with {papers}"
        return (f"Ask {second} whether it received the claim billed {billed_on} and when it will pay{what}", [facts, again], "A/R follow-up biller")
    if second and not switched and rule in FOLLOWED:
        # the share is the second payer's to pay: whoever set an action or a date on the claim in EMA, the payer that has paid its part is not
        # the one to ask (1 Jan 2027: "ask Medicare what came of the call" over a coinsurance a supplement owes)
        grp = second
        still = _beside_a_call(conn, f, fx, st, today)
        if still:
            return (f"{answer_steps._cap(still)}. EMA shows a call or portal check on the claim ({_work_dated(work)}): read the claim's notes for what came of it.",
                    [facts, f"{grp} has the claim: Log what happened > In process, and this item waits for its answer.", "Paid: post it and close the item."],
                    "A/R follow-up biller")
    if rule == "work_answered" and st.get("second_dup"):
        from . import second_payer
        return second_payer.duplicate_step(fx, st, facts)
    if rule == "work_answered" and a:
        if (a.get("paid") or 0) > 0 and not elsewhere and isinstance(ev.get("paid_short"), dict) and str(f.get("hint") or "").startswith("Partly paid"):
            # (the item's amount is what that payment left: "close the item if that settles it" gave the rest away)
            return _found_payment_says(f), [f"Open the payer's answer of {day(a.get('date'))}: it paid {usd(a['paid'])}.", facts], "A/R follow-up biller"
        if (a.get("paid") or 0) > 0:
            steps = [f"Open the payer's answer of {day(a.get('date'))}: it paid {usd(a['paid'])}.",
                     f"If that covers what this item lists ({usd(f.get('shortfall_cents'))}), mark it Paid with that amount; if not, ask the "
                     "payer for the rest (a reconsideration of the new answer).", facts]
            return (f"Read {_poss(grp)} answer of {day(a.get('date'))} to {wkind}: it paid {usd(a['paid'])}. Close the item if that settles it.",
                    steps, "Biller")
        codes_ = ", ".join(a.get("codes") or []) or "no payment"
        if S.second_level(st):
            # (said first, where the payer gives its second level fewer days than its first)
            facts = (f"{answer_steps._cap(grp)} takes the appeal of its answer to a reconsideration within {S._days(a.get('date'), S.second_level(st))} days of that answer: by "
                     f"{day(S.second_level(st))}. The first level's longer window no longer counts. ") + facts
        if own and own["kind"] == "taken_back" and a.get("kept"):
            # (a later check kept the payment back: no answer came with it, so nothing was upheld, and the step says it all)
            return own["do"], list(own["steps"]) + [facts], own["who"]
        if own and not (own["packet"] and work.get("kind") == "appeal"):
            # what the newest answer asks for is the step, not "work that answer" (the read of 24 Dec 2026: it named none). An
            # appeal the payer upheld on a claim that had everything on it goes to the next level instead
            return (f"{grp} answered {wkind} on {day(a.get('date'))} without paying ({codes_}). {own['do']}", list(own["steps"]) + [facts], own["who"])
        if a.get("inferred"):
            steps = [f"Check {_poss(grp)} portal for the decision on {wkind} (the claim was answered again on {day(a.get('date'))} with the same "
                     f"reason, {codes_}).", facts]
            if fallback:
                steps.append("If the payer upheld its denial: " + fallback)
            return (f"{grp} most likely upheld its denial: it answered the same claim again on {day(a.get('date'))} with the same reason "
                    f"({codes_}) after {wkind}. Confirm it, then take it to the next level.", steps, "A/R follow-up biller")
        if xover and not switched and a.get("status") == "22":
            return (f"{grp} reversed its own answer on {day(a.get('date'))}: it is processing the claim again. Check its portal for the new "
                    "answer, and work that one.", [f"Open the payer's reversal of {day(a.get('date'))}.", facts], "A/R follow-up biller")
        corrected = "corrected claim" in str((st.get("answer_window") or {}).get("what") or "")
        if xover:
            # nobody appealed or sent anything: Medicare's crossover is nobody's work, so the answer is never "upheld after an
            # appeal" (review 2, mw2-4)
            if switched:
                mid = (f"Nobody appealed or sent this claim: Medicare sent it on to {grp} itself, so this is {_poss(grp)} first answer. "
                       + (f"Send {grp} a corrected claim with what the answer asks for." if corrected else
                          f"Ask {grp} to reconsider it, or send {grp} what the answer asks for."))
            else:
                mid = (f"Nobody appealed: {grp} answered its own claim again. Work it as a new answer: its redetermination counts "
                       "from this answer.")
            steps = [f"Open the payer's answer of {day(a.get('date'))} ({codes_}).", mid, facts]
        elif elsewhere:
            steps = [f"Open the payer's answer of {day(a.get('date'))} ({codes_}).", facts]
        else:
            ask, more = _request_again(conn, f, fx, st, today)
            over = st.get("second_passed")
            if over:
                return (f"{grp} answered {wkind} on {day(a.get('date'))} without paying ({codes_}), and its {S._days(a.get('date'), over)} days to appeal that answer "
                        f"ended on {day(over)}. Read the claim's notes in EMA for an appeal sent by then. None: ask {grp} whether it still takes one before anybody "
                        "writes it; if it does not, let it go.", [f"It still takes one: {answer_steps._low(ask)}", *more, facts], "A/R follow-up biller")
            return (f"{grp} answered {wkind} on {day(a.get('date'))} without paying ({codes_}). {ask}",
                    [f"Open the payer's answer of {day(a.get('date'))} ({codes_}): where it names something the claim still lacks, fix that and send it again "
                     "instead.", *more, facts], "A/R follow-up biller")
        if fallback:
            steps.append("The case for it: " + fallback)
        ask = (f"send {grp} a corrected claim with what the answer asks for" if switched and corrected else
               f"ask {grp} to reconsider it, or send {grp} what the answer asks for" if switched else "file a redetermination of that answer")
        return (f"{grp} answered {wkind} on {day(a.get('date'))} without paying ({codes_}): {ask}.", steps, "A/R follow-up biller")
    if away:
        to, ways = away
        return (f"Ask {to} for its answer to the claim sent to it on {when}: is it on file, and what did it decide? None had come by "
                f"{day(st.get('follow_up_on'))}.", [f"Look it up on {_poss(to)} portal, or call.", *ways], "A/R follow-up biller")
    if rule in ("work_stale", "follow_up_due", "person_reported_follow_up"):
        guessed = work.get("source") == "ar" and work.get("note_by") == "keywords" and work.get("kind") in S._NOTE_WORK
        if work.get("kind") in ("follow_up", "note") or guessed:
            # a date or a note is on file, never that anything was sent: the refusal's own step stands for when nothing was (the
            # read of 24 Dec 2026: "follow up with the payer" on claims nobody had appealed or sent again)
            refused = f.get("category") in ("denial", "bundling")
            what, own_steps = _own_work(conn, f, fx, dict(st, answered=None, work_state="work_now", late_window=None), today) if refused else ("", [])
            # (a step that hangs on the note opens with an "if" of its own: the two conditions are one sentence, with one "if")
            then = re.sub(r"^if (?=the )", "and ", what)
            nothing = f" If the notes show that nothing was sent, or {grp} has nothing on file, {then}." if what else ""
            # the state's basis ends with the same instruction: said once
            said = re.sub(r"[:;] read the claim's notes in EMA, then follow up\.?$", "", (st.get("state_basis") or "").strip())
            lead = (f"Read EMA's billing note first: it mentions {wkind}, and only that word was read, not whether one went out. If one did, ask {grp} "
                    "what it decided." if guessed else f"Read the claim's notes in EMA, then follow up with {grp}: {_lower(said)}.")
            # (a refused service sent again with nothing changed is refused again: "send it again now" is for a claim nobody answered)
            return (lead + nothing, [facts, "Paid or reprocessed: post it and close the item." + ("" if what else " Not on file: send it again now.")]
                    + own_steps, "A/R follow-up biller")
        follow, dated = st.get("follow_up_on"), _work_dated(work)
        by = str(S.takeback_limit(f, work.get("kind"), today, st.get("deadline")) or "")[:10]
        again = bool(by) and by >= S._today(today) and S._filed(work.get("kind") or "", f)
        usual = S._add(work.get("date"), S._wait_of(dict(fx, _conn=conn), work.get("kind"), work)) if again else None
        if usual and follow and str(follow)[:10] < usual:
            # back before the answer is late, because nothing new can go after its last day: one look tells whether the payer has it
            ends = f"the usual limit for a new one ends on {day(by)}" if usual_limit.guessed(f, fx, by) else f"nothing new can go after {day(by)}"
            return (f"Check that {grp} has {wkind} ({dated}): no answer is on file, and {ends}.",
                    [f"Look it up on {_poss(grp)} portal, or call. It is there: Log what happened > In process, and this item waits for the "
                     "answer.", f"Nothing there: send it again by {day(by)}, and keep the confirmation.", facts,
                     "Paid or reprocessed: post it and close the item." + (f" Refused again: {fallback}" if fallback else "")], "A/R follow-up biller")
        steps = [f"Ask {grp} whether it received {wkind} ({dated}) and what it decided.", facts]
        over = _nothing_more_can_go(f, st, today)
        still = _beside_a_call(conn, f, fx, st, today)
        # (work that holds no window open is due the day it was seen when its last day is near: no answer was late by then)
        none = f"no answer by {day(follow)}" if follow and str(follow)[:10] > str(work.get("date") or "")[:10] else ""
        if still:
            return (f"Ask {grp} what came of {wkind} ({dated}){f': {none}' if none else ''}. A call holds no window open: not paid or reprocessed, {still}.",
                    ["Quote the call and its reference number from the claim's notes in EMA.", facts, "Paid or reprocessed: post it and close the item."],
                    "A/R follow-up biller")
        if over:
            # (the read of 29 Dec 2026: "nothing on file: ask for a reopening", weeks after the last day for one)
            steps += ["Paid or reprocessed: post it and close the item.",
                      f"Denied: ask {grp} whether its next level of appeal is still open, and until when.",
                      usual_limit.closed_words(f"Nothing on file: every window for a new request has closed (the last on {day(over)}).", st.get("last_window"))
                      + f" Let it go with that reason, unless a confirmation shows that {wkind} went in time."]
        else:
            steps.append("Paid or reprocessed: post it and close the item." + ("" if fallback else " Not on file: send it again now."))
            if fallback:
                steps.append("Denied again, or nothing on file: " + fallback)
        ends = ("" if not again else f" The usual limit for a new one ends on {day(by)}." if usual_limit.guessed(f, fx, by) else
                f" Nothing new can go after {day(by)}.")
        return (f"Follow up with {grp} on {wkind} ({dated})" + (f": {none}." if none else ".") + ends
                + _holds_no_window(f, st, grp, today), steps, "A/R follow-up biller")
    if rule == "forwarded_late":
        fwd = S._forwarded(fx) or {}
        carrier = fwd.get("carrier") or "the carrier"
        steps = [f"Ask {carrier} whether it received the claim and when it will pay.", facts,
                 f"Check that TriZetto is enrolled for {_poss(carrier)} ERAs, so its answer reaches RemitWatch."]
        return (f"Ask {carrier} for its payment: {grp} forwarded the claim to it on {day(fwd.get('date'))}, and nothing has come by "
                f"{day(st.get('follow_up_on'))}.", steps, "A/R follow-up biller")
    if rule in ("stored_person",):
        return (f"Follow up with {grp} on the work a person marked: {_lower(st.get('state_basis') or '')}.",
                [facts, "Paid or reprocessed: post it and close the item. Denied again: work the new answer."], "A/R follow-up biller")
    if st.get("second_dup"):
        from . import second_payer
        return second_payer.duplicate_step(fx, st, facts)
    if f.get("signal") == "DENIED_DUPLICATE_UNPAID":
        from . import second_payer
        taken = answer_steps.copy_of_taken(f, fx)
        if taken:
            own = answer_steps.pay_it_again(f, fx, taken, answer_steps.dispute_day(f, fx, today), facts)
            return own["do"], own["steps"], own["who"]
        steps = [*filter(None, [second_payer.forwarded_copy(fx)]), f"Ask {grp}: which claim and check paid this service the first time?", facts,
                 "If none was ever paid, ask the payer to reprocess this line."]
        return f"Call {grp} (or use its portal) to find the first payment this denial points to.", steps, "A/R follow-up biller"
    filing = _filing_day(st, today)
    if _under_longer(st).get("process") == "first_filing":
        filing, f = _under_longer(st)["date"], _longer_filing(f)
    f = unanswered.with_limit(f, filing)
    ev = S._ev(f)
    # (what a never-answered item's own evidence says to do, in the words the export, Ask and the item's What to do box say)
    said = _unanswered_says(f, filing, today)
    twin = ev.get("payer_id_twin") if f.get("signal") == "NO_ANSWER" else None
    if isinstance(twin, dict) and twin.get("use") and twin.get("sent_to"):
        # the patient's other claim to this payer went under the same payer id with no answer, and the payer paid it after it
        # went under another of its ids (detect._payer_id_twins): send this one there
        return (said,
                [f"Change the payer on the patient's insurance in EMA to payer ID {twin['use']}, so this patient's other claims go there too.",
                 "Keep the clearinghouse acceptance report as proof of timely filing.", facts,
                 "Paid or denied: get the EOB and post or work it here."], "A/R follow-up biller")
    if said and not ev.get("answered_in_part"):
        more = unanswered.steps(f, filing, today, facts)
        if more:
            return said, [*_bare_posting(f, fx), *more], unanswered.who(f)
    if f.get("signal") == "NO_ANSWER" and ev.get("never_reached") and ev.get("ema_status"):
        # NA7: EMA last called the claim Rejected, or never sent, longer ago than the rejected and not-sent checks read a status
        # (ema_checks.unanswered_claims): what EMA said is the place to start, then whether a send since reached the payer
        steps = [f"Open the claim in EMA and read why it is {ev['ema_status']} (the claim's history, or the clearinghouse report).",
                 f"Look it up on {_poss(grp)} portal (or call): a claim sent again since may be on file there, and then it is only "
                 "waiting for its answer.", facts,
                 "Not on file: fix what held it and send it as a new claim (frequency 1); keep the clearinghouse acceptance report.",
                 "Pending: ask what is missing and send it. Denied or paid: get the EOB and post or work it here."]
        return said, steps, "A/R follow-up biller"
    ip = ev.get("answered_in_part") if f.get("signal") == "NO_ANSWER" else None
    if isinstance(ip, dict) and ip.get("source") == "835":
        # NA1: the payer's own remittance is on file and names the claim's other lines, not these (ema_checks.left_out_by_835):
        # there is no answer to read, so the payer is asked for one, or sent the lines again
        from .ema_checks import left_out_check_first, left_out_send_words
        send, first = left_out_send_words(ip, codes), left_out_check_first(ip, codes)
        steps = ([first + "."] if first else []) + [
            f"Ask {grp} (portal or call): \"Do you have {codes} on this claim, billed {usd(billed)}, date of service "
            f"{day(f.get('service_date'))}? Your remittance{_of_day(ip)} does not name it.\"", facts,
            f"On file there: ask {grp} to process {codes}, and when its answer will come.",
            f"Not on file: {send}, and keep the clearinghouse acceptance report.",
            "Already paid or denied there: get that remittance or EOB and post it (a denial is then worked as a denial)."]
        return said, steps, "A/R follow-up biller"
    if isinstance(ip, dict) and ip.get("codes"):
        # NA9: the payer answered the claim's other lines (ema_checks.answered_in_part): its answer is where to start, since
        # it may pay or deny these lines too and EMA only lacks the posting
        on = day(ip.get("on"))
        chk = f", check ending {ip['check_tail']}" if ip.get("check_tail") else ""
        from .ema_checks import whole_check_words
        whole = whole_check_words(ip, codes)
        steps = [f"Open {_poss(grp)} answer of {on} (the EOB, or the remittance on its portal{chk}) and find {codes} on it."
                 + (f" {whole}." if whole else ""),
                 "Paid or denied there: post it in EMA as the answer says (a denial is then worked as a denial).", facts,
                 f"Left off: ask {grp} to process {codes} (call or portal), or send a corrected claim with every line.",
                 "Pending: ask what is missing and send it."]
        return said, steps, "A/R follow-up biller"
    to = unanswered.went_to(f)
    steps = [*_bare_posting(f, fx), "First check the clearinghouse (TriZetto) for the claim: was it accepted (999) and acknowledged by the payer (277CA), or "
             "rejected? A rejection there means it never reached the payer.",
             f"Ask {to or grp}: \"Do you have a claim for {codes}, billed {usd(billed)}, date of service {day(f.get('service_date'))}? "
             "When was it received, and what is its status?\"", facts,
             "Not on file: send it again now as a new claim and keep the clearinghouse acceptance report as proof of timely filing.",
             "Pending: ask what is missing and send it. Denied or paid: get the EOB and post or work it here."]
    where = f"with {to}, where it was sent, and if they do not know it with {grp}:" if to else f"on {_poss(grp)} portal or call:"
    return (f"Look the claim up {where} is it on file?" + _not_on_file_words(f, ev, to or grp, filing, today),
            steps, "A/R follow-up biller")


def _bare_posting(f: dict, fx: dict) -> list[str]:
    """The first step of a claim nobody answered that EMA posted something on after its charge, with no amount, no check number and no
    reason (29 Dec 2026: four claims, $531): the insurer's answer may stand on that posting. None where EMA holds money or a reason on the
    claim, or nothing but its charge."""
    lines = (fx.get("ema") or {}).get("lines") or []
    money = ("ins_paid", "contractual", "noncontractual", "pat_paid_joined", "pat_adj_joined", "first_ins_posting")
    if f.get("signal") != "NO_ANSWER" or not lines or any(ln.get(k) for ln in lines for k in money) or unanswered.answered_in_ema(f):
        return []
    on, charged = (max(str(ln.get(k) or "")[:10] for ln in lines) for k in ("last_posted", "first_charge_posted"))
    if not charged or on <= charged:
        return []
    return [f"Open the posting of {day(on)} on this claim in EMA first: it has no amount, no check number and no reason, so the insurer's answer may "
            "stand on it."]


PROOF_SENT = "the clearinghouse acceptance report or EMA's submission date"


def _filing_day(st: dict, today: str) -> str | None:
    """The day a claim's step is dated by, as its row, the export and Ask read it (states.last_day, short_step): its own date,
    and once that has passed the last day one of its windows is open (a claim sent on time that nobody answered:
    codes.unanswered_until), never a day gone by. None for a claim open only past a limit nobody confirmed: no day is known (usual_limit)."""
    if (st.get("late_window") or {}).get("unconfirmed"):
        return None
    return S.last_day(st.get("deadline"), st.get("legal_deadline"), today, (st.get("last_window") or {}).get("date"))


def _first_filing(ev: dict, filing: str | None, today: str) -> tuple[str, str] | None:
    """A never-answered claim sent on time is dated past its first-filing limit (detect._open_claim_dates: the payer's window
    to dispute a timely-filing denial runs past it), so the day a claim the payer has no record of must reach it by is that
    limit (evidence 'file_by'), never the later date (the judge read of 11 Dec 2026): ('ahead', the words of the day or days
    to send it by) while the limit is ahead, ('passed', the limit's day) once it has passed (then only with proof it was
    first sent on time, until the item's own date); None for a claim dated by the limit itself."""
    by, early = str(ev.get("file_by") or "")[:10], str(ev.get("file_by_early") or "")[:10]
    if not by or not filing or by > str(filing)[:10]:
        return None
    if by >= today:
        return "ahead", (f"by {day(early)} where you can, and by {day(by)} at the latest" if early and today <= early < by else f"by {day(by)}")
    return "passed", day(by)


def _not_on_file_words(f: dict, ev: dict, grp: str, filing: str | None, today: str, lead: str = "If not") -> str:
    """What a claim the payer has no record of must do, by when (_first_filing)."""
    ff = _first_filing(ev, filing, today) if f.get("signal") == "NO_ANSWER" else None
    if ff is None and f.get("signal") == "NO_ANSWER" and filing:       # (dated by the limit itself: it was sent past the usual 90 days)
        said = f" {lead}, send it again now as a new claim: it must reach {grp} by {day(filing)}, its first-filing limit."
    elif ff is None:
        said = f" {lead}, it must reach the payer by {day(filing)}." if filing else ""
    elif ff[0] == "ahead":
        said = (f" {lead}, send it again now as a new claim: it must reach {grp} {ff[1]}, its first-filing limit. After that, it goes "
                "only with proof it was first sent on time.")
    else:
        said = (f" {lead}, its first-filing limit passed on {ff[1]}: send it again now as a new claim with proof it was first sent on "
                f"time ({PROOF_SENT}), by {day(filing)}.")
    return unanswered.usual_limit(f, said) or ""


def _send_by_words(ev: dict, grp: str, filing: str | None, today: str) -> str:
    """The day a claim sent again must reach the payer by (_first_filing)."""
    ff = _first_filing(ev, filing, today)
    if ff is None:
        return f" It must reach the payer by {day(filing)}." if filing else ""
    if ff[0] == "ahead":
        return f" It must reach {grp} {ff[1]}, its first-filing limit."
    return f" Its first-filing limit passed on {ff[1]}: send it with proof it was first sent on time ({PROOF_SENT}), by {day(filing)}."


def _cant_check_step(f: dict, fx: dict, st: dict, facts: str, today: str | None = None) -> tuple[str, list[str], str]:
    """What to do when no source RemitWatch reads can show the money: by why (M22: a surgery-center claim is never resent)."""
    grp = S.payer_words(f)
    rule = st.get("rule") or ""
    if rule == silence.RULE:
        return silence.STEP, silence.steps(st, facts), "A/R follow-up biller"
    if rule == "cant_check_facility":
        return (f"Get the facility claim's EOB: the payer pays the surgery center's claims to the surgery center's own payee, so its remittances do "
                f"not reach RemitWatch. Look the claim up on {_poss(grp)} portal under the surgery center's account (or ask the surgery center's "
                "billing office), then post it in EMA and work the denial from it.", [facts], "A/R follow-up biller")
    if rule == "cant_check_carrier":
        fwd = S._forwarded(fx) or {}
        carrier = fwd.get("carrier") or "the carrier"
        return (f"Check whether {carrier} paid: {grp} forwarded the claim to it, and no source RemitWatch reads shows its money. Look it up on "
                f"{_poss(carrier)} portal (or in EMA's payments for the claim); if it never received the claim, send it there with {_poss(grp)} "
                "remittance.", [facts, f"Ask that TriZetto enroll for {_poss(carrier)} ERAs, so its answers reach RemitWatch."], "A/R follow-up biller")
    filing = _filing_day(st, S._today(today))
    known = _answer_known_step(f, rule, grp, facts, filing)
    if known:
        return known
    f = unanswered.with_limit(f, filing)
    said = unanswered.cant_check_says(f, filing, S._today(today))
    if said:
        return said, unanswered.cant_check_steps(f, filing, S._today(today), facts) or [facts], "A/R follow-up biller"
    return (f"Look the claim up on {_poss(grp)} portal or call: no source RemitWatch reads shows its answer."
            + _not_on_file_words(f, S._ev(f), grp, filing, S._today(today), lead="If it is not on file"),
            ["First check the clearinghouse (TriZetto): was it accepted (999) and acknowledged by the payer (277CA)?", facts,
             "Not on file: send it again now as a new claim and keep the acceptance report. Paid or denied: get the EOB and post or work it."],
            "A/R follow-up biller")


def _answer_known_step(f: dict, rule: str, grp: str, facts: str, filing: str | None) -> tuple[str, list[str], str] | None:
    """The step where the payer's answer is known and what is missing is something else (stakes.cant_check's four rules): the
    authorization, the EOB and the visit note, the notes of both visits, or whose service it is. Each read "Look the claim up on the
    payer's portal: no source RemitWatch reads shows its answer" (29 Dec 2026: 25 items), which finds the denial EMA already shows."""
    what, by = f.get("procedure_code") or "the service", f" by {day(filing)}" if filing else ""
    if rule == "authorization_not_on_file":
        return (f"Find the authorization for {what} (or confirm that none was needed) and get {_poss(grp)} EOB: EMA shows {grp} denied it for "
                "authorization, and RemitWatch holds neither.",
                [facts, f"The authorization covers the service and its day, or none was needed: send that proof to {grp} and ask it to reprocess{by}.",
                 "There is none and one was needed: ask the payer whether it gives one after the service; if not, let it go with that reason."],
                "A/R follow-up biller")
    if rule == "level_needs_record":
        return (f"Get {_poss(grp)} EOB and read the visit note against {what}: EMA shows {grp} denied it as not supported by the record.",
                [facts, f"The note supports what was billed: appeal with the note{by}.",
                 "It does not: send a corrected claim at the level the note supports, or let it go with that reason."], "Coder, then biller")
    if rule == "twin_visit_needs_notes":
        return (f"Read the visit notes of both days before any work on {what}: the same codes at the same charges were billed a few days earlier "
                "for this patient and paid.",
                [facts, "One visit entered twice: nothing more is owed. Let it go with that reason, and void the second entry in EMA.",
                 f"Two visits: dispute the denial with the note of this one{by}."], "Coder, then biller")
    if rule == "no_own_bill":
        return (f"Find out whose service {what} is before any work: no bill of the practice carries this line for this patient.",
                [facts, "It is another patient's or another practice's: let it go with that reason, and tell the payer if it paid the practice for it.",
                 "It is the practice's: find its bill in EMA, then work the denial from it."], "A/R follow-up biller")
    return None


def _newest_reason(f: dict, st: dict, fx: dict | None = None) -> dict:
    """The item under the payer's newest answer: its reason and remarks where that answer gave another reason, under the signal
    and the window that reason has, else the item as it is. The newest answer's reason leads the step: a late-filing refusal
    answered since with the whole charge as a contract reduction is priced, never proved filed in time (the read of 24 Dec 2026)."""
    a = st.get("answered") or {}
    new = [c.split("-", 1) for c in a.get("codes") or [] if "-" in c]
    if not new or any(c == str(f.get("carc") or "") for _g, c in new):
        second = S.second_level(st)
        # (the payer's second level ends before the item's own window: the step names that day)
        return dict(f, appeal_deadline=second, legal_deadline=None) if second and second < str(f.get("appeal_deadline") or "9999")[:10] else f
    from .detect import IGNORE_CARCS
    grp, carc = next(((g, c) for g, c in new if c not in IGNORE_CARCS), new[0])
    rem = sorted({m for x in (fx or {"r835": {"rows": []}})["r835"]["rows"] if x.get("date") == a.get("date") and x["status"] != "22"
                  and any(c == carc for _g, c, _a in x.get("adj") or []) for m in x.get("rmk") or []})
    out = dict(f, carc=carc, rarc=",".join(rem) or None, carc_group=grp)
    if f.get("category") not in ("denial", "bundling"):
        return out
    out = ema_only.under_its_reason(dict(ema_only.reading(f, fx), carc=carc, rarc=out["rarc"], carc_group=grp, _item=None))
    window = st.get("answer_window") or {}
    if window.get("date") and "corrected" not in str(window.get("what") or ""):
        out.update(payment_date=a.get("date"), appeal_deadline=window["date"], legal_deadline=None, deadline_basis=window.get("basis"))
    return out


def _newest_answer(f: dict, fx: dict, st: dict, route: str) -> tuple[dict | None, dict]:
    """(the refusing payer's newer answer, the item under it), where the page works that answer: (None, the item) where it works the item's own."""
    if cancelled.of(f):
        return None, f                  # (what came after is the payer's answer to the cancellation: no answer to work)
    since = (_answered_since(f, fx) if route in ("decide", "corrected", "appeal") and st.get("rule") in NEWEST_LEADS and st["work_state"] == "work_now" else None)
    return since, _newest_reason(f, dict(st, answered=since), fx) if since else f


def worked_answer(conn: sqlite3.Connection, fx: dict, today: str | None = None) -> dict:
    """The item as its page works it, for its letter (answer_letters): under the payer's newest answer where the page's step is that answer's
    (_next), else as it is. So a refusal as filed late, answered since with the whole charge written down, is asked to be priced in both."""
    f, t = fx["item"], S._today(today)
    st = _state_of(conn, fx, today)
    _since, newest = _newest_answer(f, fx, st, _route_for(conn, f, fx, st))
    if newest is f or answer_steps.kind(f, fx) == "taken_back" or not answer_steps.own(newest, fx, t):
        return f
    return newest


def _answered_since(f: dict, fx: dict) -> dict | None:
    """The refusing payer's newest answer of the item's own service, where it came after the item's and refused it for another
    reason: {'date', 'codes'} in the shape of a state's `answered`, else None."""
    from .settled import same_company
    answer, keys = str(f.get("payment_date") or "")[:10], set(S._service_keys(f))
    rows = [x for x in fx["r835"]["rows"] if answer and x.get("line_key") and (x.get("svc"), x.get("code")) in keys and str(x.get("date") or "")[:10] > answer
            and same_company(S.row_group(x)[0], f.get("payer_group"))]
    x = max(rows, key=lambda x: (str(x["date"]), x["status"] != "22"), default=None)
    if x is None or x["status"] == "22" or (x.get("paid") or 0) or (x.get("allowed") or 0):
        return None                 # reversed, paid or allowed since: other rules read those
    codes = [f"{g}-{c}" for g, c, _a in x.get("adj") or [] if g != "PR" or c not in S.PATIENT_SHARE]
    return {"date": str(x["date"])[:10], "codes": codes} if codes else None


def _nothing_more_can_go(f: dict, st: dict, today: str) -> str | None:
    """The day the item's last window closed, where nothing new can go to the payer any more; None while one is open."""
    last = str((st.get("last_window") or {}).get("date") or "")[:10]
    limits = [str(x)[:10] for x in (last, st.get("legal_deadline") or f.get("legal_deadline"), st.get("longer_until")) if x]
    return last if last and max(limits) < S._today(today) else None


def _work_fallback(conn: sqlite3.Connection, f: dict, fx: dict, st: dict) -> str | None:
    """What to do about the item itself when the work already done failed: its own route's action, as if nobody had worked it.
    When the payer's newest answer gives another reason (a referral now missing, say), that reason's step."""
    new = _newest_reason(f, st, fx)
    if new is not f:
        f = new
        if f["carc"] in AUTH_CARCS:
            act, steps, _who, _b = _decide_step(conn, f, fx, dict(st, rule="open"))
            return act + " " + " ".join(steps)
    base = dict(st, work_state="work_now", rule="open", answered=None, route=None, late_window=None)
    route = S.route_of(dict(fx, item=f), base, conn)
    if route == "decide":
        return _decide_step(conn, f, fx, base)[0]
    own = answer_steps.own(f, fx, S._today(None)) if route in ("corrected", "appeal") else None
    if own:
        return own["do"]            # a claim Medicare returned takes a new claim, a request for records the records, ...
    if route == "corrected":
        return _corrected_change(f, fx) + "."
    if route == "appeal":
        needs, argument = _appeal_needs(conn, f, fx)
        return f"appeal: {argument} It needs {', '.join(needs)}."
    if route == "rate":
        on, ask = _on_patient(f), S.units_ask(f) or S.physician_ask(f) or (f"reprocess {f.get('procedure_code')} at {S.whose_price(f)} rate "
                                                                           f"({usd(f.get('expected_cents'))})")
        return (f"ask {S.payer_words(f)} to {ask}."
                + (f" It allowed {usd(f.get('allowed_cents'))}, all of it on the patient's {_share_kinds(on)}." if on else ""))
    return None


def _request_again(conn: sqlite3.Connection, f: dict, fx: dict, st: dict, today: str) -> tuple[str, list[str]]:
    """(the request, its steps) that answer a payer's second refusal which asks for nothing new: the item's own request, under the reason of
    that answer. An appeal the payer turned down goes to its next level with the same case. (29 Dec 2026: the first line, all that a list and
    its export show, said "work that answer", and the request stood last among the steps.)"""
    new = _newest_reason(f, st, fx)
    fx = dict(fx, item=new)
    base = dict(st, work_state="work_now", rule="open", answered=None, route=None, late_window=None)
    route = S.route_of(fx, base, conn)
    if route != "appeal":
        what, steps = _own_work(conn, new, fx, base, today)
        if what in OWN_WORK.values():
            what = _work_fallback(conn, f, fx, st) or what          # (words that say no more than the kind of work)
        return f"{answer_steps._cap(what.strip().rstrip('.'))}.", steps
    needs, argument = _appeal_needs(conn, new, fx)
    cut, kind, ask = S.sentence_end(argument, semicolon=False), (st.get("work") or {}).get("kind"), answer_steps.dispute_words(new)
    said = ("Take the appeal to its next level (a second-level appeal or reconsideration)" if kind in ("appeal", "fax") else
            f"If that was an appeal, take it to the next level; if it was the claim sent again, {ask}" if kind == "sent" else answer_steps._cap(ask))
    steps = [f"It needs {', '.join(needs)}."] + ([IN_FULL + argument] if cut is not None and argument[cut + 1:].strip() else [])
    first = (argument[:cut] if cut is not None else argument).rstrip(".")
    shows = _note_shows(first)
    if shows:
        paper, does = shows["read"].split(" the ", 1)[1], shows["shows"].split(" ", 1)[1]        # ("the visit note", "shows a problem of its own ...")
        return (f"{said}, only if the {paper} {does}" + (f", for {followup._mods(shows['mods'].split(' and '))}" if shows["mods"] else "")
                + f". {shows['other']}: let it go with that reason."), steps
    return f"{said}: {first}.", steps


def _cob_first(f: dict, fx: dict) -> dict | None:
    """What the plan that pays first answered, under a second payer's "another plan pays first" (22; detect._second_share_denied's second_share,
    else second_payer.behind): it has paid, or left its price on the patient, so the plan is known and the work is the claim sent as second, not a
    search. {'first', 'paid', 'share', 'of', 'on', 'by'}, or None for any other item. (30 Dec 2026: three claims refused so after the first one's
    answer had gone to the second payer as to the first one, and each was paid once it was sent as second.)"""
    share = S._ev(f).get("second_share")
    if isinstance(share, dict) and share.get("first_payer") and (share.get("first_paid_cents") or share.get("share_cents")):
        return {"first": S.group_words(share["first_payer"]), "paid": share.get("first_paid_cents") or 0, "share": share.get("share_cents") or 0,
                "of": share.get("share"), "on": share.get("first_paid_on"), "by": "835"}
    from . import second_payer
    got = second_payer.behind(dict(fx, item=f))
    return got if got and (got["paid"] or got["share"]) else None


def _cob_file(f: dict, fx: dict, first: str) -> tuple[str, bool]:
    """The claim file a second payer refused with "another plan pays first": how it went, in words where it lacked the first payer's answer, and whether
    it carried that answer. Then the same claim would come back the same way (30 Dec 2026: one of about $1,050), unless the refusal's own remark says
    that the answer did not arrive (MA04 and the like)."""
    from .settled import same_company
    file = S.answered_file(dict(fx, item=f))
    if not file:
        return "", False
    second, named = file["resp"] in S.LATER_PLACES, S._grp_kind(str(file.get("other_payer") or ""))[0]
    if second and file.get("other_payer") and file.get("other_paid") is not None and same_company(named, S._grp_kind(first)[0]):
        return "", not answer_steps.remarks(f) & answer_steps.EOB_RARCS
    return (f"The claim of {day(file['date'])} went to {S.payer_words(f)} as {'second payer' if second else 'the first payer'}, without "
            f"{_poss(first)} answer.", False)


def _work_status(f: dict, grp: str) -> list[str]:
    """What to ask of a payer that also misses a work status report (N503, N504). No source says what it wants there, so the biller asks; the
    order of two plans can depend on whether the patient still works."""
    got = sorted({"N503", "N504"} & {r.strip().upper() for r in str(f.get("rarc") or "").split(",")})
    return [f"It also says that a work status report is missing ({', '.join(got)}): ask {grp} what it needs there and from whom. It may be waiting for "
            "the patient to tell it whether they still work, which can decide which plan pays first."] if got else []


def _cob_step(f: dict, fx: dict, story: dict, expected: int) -> tuple[str, list[str], str, int]:
    """A coordination-of-benefits task: find the plan that pays first, bill it, then send this payer the second claim."""
    grp = S.payer_words(f)
    got = _cob_first(f, fx)
    if got:
        first, cents = got["first"], got["paid"]
        went, told = _cob_file(f, fx, first)
        left = f"paid {usd(cents)}" if cents else f"paid nothing and left {usd(got['share'])} on the patient" + (f" ({got['of']})" if got.get("of") else "")
        if told:
            return (f"Ask {grp} which plan it holds as the one that pays first: the claim it refused already carried {_poss(first)} answer.",
                    [f"That claim said that {first} {left}, so the same claim again will most likely come back the same way.",
                     *_work_status(f, grp),
                     f"{grp} holds another plan: ask the patient whether they had it on {day(f.get('service_date'))}. They had it: bill that plan, then send "
                     f"{grp} its EOB. They had not: they have to tell {grp} so (its other-insurance form, or a call to the number on their card).",
                     f"{grp} holds {first}, or its record is put right: ask it to work the claim again, with {_poss(first)} remittance."],
                    "Biller; front desk for the patient's update", expected)
        if got["by"] == "837":
            said = (f"The claim sent to {grp} on {day(got['on'])} says that {first} answered first and left {usd(got['share'])}. Send it again with "
                    f"{_poss(first)} remittance attached.")
        elif cents:
            said = f"{first} paid {usd(cents)} on {day(got['on'])}. Send the claim with that payment on it and the remittance attached."
        else:
            said = f"On {day(got['on'])} {first} {left}. Send the claim with that answer on it and the remittance attached."
        return (f"Send {grp} the claim again as second payer, with {_poss(first)} remittance: {first} {'paid' if cents else 'has answered'} first.",
                [*([went] if went else []), said, *_work_status(f, grp),
                 f"If {grp} still says that another plan pays first, ask it which one it has on file. The front desk then asks the patient "
                 f"to update their coordination of benefits with {grp}."],
                "Biller; front desk for the patient's update", expected)
    names = [S.row_words(x, "") for x in fx["r835"]["rows"]]
    for ln in fx["ema"]["lines"]:
        for k in ("primary_payer", "secondary_payer"):
            if ln.get(k):
                names.append(S.name_words(str(ln[k]), ""))
    others = sorted({n for n in names if n and n != grp and not S._same_payer(n, f.get("payer_group"))})
    earlier = [x for x in S.own_rows(fx) if x.get("allowed")] or [x for x in fx["r835"]["rows"] if x.get("allowed") and x["status"] != "22"]
    allowed = max((x["allowed"] or 0 for x in earlier), default=0)
    steps = [f"Check the patient's other coverage for the date of service (Availity or the payers' portals), and what other coverage {grp} "
             "has on file and from when." + (f" Payers seen for this patient on this bill: {', '.join(others)}." if others else ""),
             *_work_status(f, grp),
             "Another plan was active: bill it as primary with this remittance attached; if its filing limit has passed, ask for a "
             "timely-filing exception (the claim was filed on time with this payer). When it pays, send this payer the second claim with "
             "its EOB, and refund the patient anything above the first plan's patient share.",
             f"No other coverage: the front desk asks the patient to update their coordination of benefits with {grp}; then ask {grp} to "
             "reprocess the claim.",
             "In EMA, post this remittance (the reversal and the denial) so the line shows open until the plan that pays first is billed."]
    if allowed:
        expected = allowed      # what the plans allowed for the visit, not the usual rate (C13)
    return (f"Coordination of benefits: find the plan that pays first and bill it; {grp} says it is not the primary payer.", steps,
            "Biller; front desk for the patient's update", expected)


def _check_first_step(f: dict, fx: dict, st: dict) -> tuple[str, list[str], str]:
    """'Check first': the one thing to verify and where, then Close as paid or Appeal (orchestrator decision 4)."""
    grp = S.payer_words(f)
    hint = S._archive_hint(f) or {}
    if hint.get("reclass") == "secondary_paid":
        prior = hint.get("prior_payer_cents")
        return ("Check first: look up the primary payer's payment of this service" + (f" ({usd(prior)} settled, per the secondary's remittance)"
                if prior else "") + " on its portal or in EMA before appealing; the secondary's share is not an underpayment.",
                [S._hint_text(hint) + "."] if S._hint_text(hint) else [], "Biller")
    pay = next((r for r in hint.get("proof") or [] if r.get("kind") in ("payment", "restatement")), None) or {}
    who = _grp_of(pay.get("payer")) or grp
    what = (f"{_poss(who)} payment of {day(pay.get('date'))}" + (f" ({usd(pay.get('amount_cents'))})" if pay.get("amount_cents") else "")
            if pay else f"{_poss(grp)} earlier payment")
    return (f"Check first: look up {what} in EMA (the claim's payments) or on {_poss(who)} portal. If it pays this service, close it as Paid "
            "with $0.00 recovered (the money came before this denial); if not, appeal it.",
            [S._hint_text(hint) + "." if S._hint_text(hint) else st.get("state_basis") or "",
             "RemitWatch did not close it because the payment is not on file to prove it."], "Biller")


def _grp_of(payer: Any) -> str | None:
    return S.name_words(payer) if payer else None


# Where a decision step would say "appeal", the words for a payer that takes no appeal of an ordinary claim denial
# (Kentucky Medicaid, 907 KAR 1:671): its denials are worked by a corrected or new claim (deadlines review r2-2)
NO_APPEAL_WORDS = (
    ("fix and resubmit if it names an error, appeal if the payer is wrong, let it go",
     "fix it and send a corrected or new claim if it names an error, let it go"),
    ("if not, appeal it.", "if not, send a corrected or new claim."),
    ("before appealing", "before sending a corrected or new claim"),
    (": appeal it and refund the patient if the payer pays", ": send a corrected or new claim and refund the patient if the payer pays"),
    ("if not, appeal", "if not, send a corrected or new claim"),
    ("appeal only with proof", "send it again only with proof"),
    ("Appeal with the clearinghouse acceptance report", "Send it again with the clearinghouse acceptance report"),
    ("Appeal only with a diagnosis unrelated to that procedure", "Send a corrected claim only with a diagnosis unrelated to that procedure"),
    ("unrelated problem, appeal with modifier 24", "unrelated problem, a corrected claim with modifier 24"),
    ("or appeal with the coverage rule", "or a corrected or new claim with what the coverage rule asks for"),
    ("dispute with the note", "send a corrected claim with the note"),
    ("if the code billed was right, appeal;", "if the code billed was right, send a corrected or new claim with it;"),
    ("File a reconsideration (or call) quoting", "Call, or send a corrected claim, quoting"),
)


def _no_appeal_words(text: str) -> str:
    for old, new in NO_APPEAL_WORDS:
        text = text.replace(old, new)
    return text


# The item's own work once a person's check found nothing settled it (a billing note RemitWatch cannot read, the trace's
# put-back item): its route as if nobody had worked it, in words that end the step's sentence. Every route states.route_of
# gives a work-now item has its words (the review of 13 Dec 2026: the table knew five, and the rest read "work it"); a second
# payer's bill names the payer and a decision is said in its own words (_own_work)
OWN_WORK = {"appeal": "appeal it", "corrected": "send the corrected claim", "rate": "ask the payer to reprocess it",
            "call": "ask the payer where it stands", "cob": "find the plan that pays first",
            "post": "post the payer's payment in EMA", "eob_first": "get the EOB from the payer's portal and work the denial",
            "repricing": "ask the payer to reprocess it at its new rates", "contract": "bring it to the owner's contract review",
            "policy": "bring the pattern to the owner", "fees": "take the fee or the takeback up with the payer",
            "refund": "settle the credit (the owner signs any refund)", "bill_patient": "bill the patient for the share on them"}


def _payer_said(f: dict, fx: dict) -> str:
    """'Humana refused it as sent for more units than it allows (CO-151).': the reason in plain words, with its code."""
    return f"{S.payer_words(f, 'The payer')}'s reason: {_lower(S._code_meaning(f.get('carc')) or 'see its EOB')} {answer_steps._named(f, fx, *sorted(answer_steps.remarks(f))[:3])}."


def _reasons_step(conn: sqlite3.Connection, g: dict, fx: dict, st: dict, today: str | None) -> tuple[str, list[str]]:
    """The step of a refusal known from EMA's posting, or of a whole claim, read as a line's (`g`, ema_only.as_answered): the words
    that line's own item has, with the code named, for the reason stands on no line here."""
    at = dict(fx, item=g)
    if S.route_of(at, dict(st, rule="open", route=None), conn) == "appeal" and not answer_steps.own(g, at, S._today(today)):
        needs, argument = _appeal_needs(conn, g, at)
        cut = S.sentence_end(argument, semicolon=False)
        first = [argument[:cut], argument[cut + 2:]] if cut is not None else [argument]
        return (f"Appeal to {S.payer_words(g)} for {g.get('procedure_code') or 'the service'}: {first[0].rstrip('.')}. {_payer_said(g, fx)}",
                first[1:] + [f"The appeal needs {', '.join(needs)}."])
    what, steps = _own_work(conn, g, at, st, today)
    return f"{answer_steps._cap(what)}. {_payer_said(g, fx)}", steps


def _own_work(conn: sqlite3.Connection, f: dict, fx: dict, st: dict, today: str | None) -> tuple[str, list[str]]:
    """(words that end a check's step with the item's own work, the steps of that work). The route is the item's as if nobody
    had worked it (states.route_of on the open item), and the words are that work's own instruction, written out: "otherwise
    ask Medicare KY for a reopening to add modifier 25 to 99213", never "work it as below" (the read of 24 Dec 2026: nothing
    stood below on the list's row, and Original Medicare takes no corrected claim)."""
    never = unanswered.own_work(f, st.get("deadline"), S._today(today))
    if never:
        return never, []
    base = dict(st, rule="open", route=None)
    route = S.route_of(fx, base, conn)
    if route == "bill_secondary":
        # (the open share's own step: a claim the first payer sent on is asked about before anybody bills it again, and both insurers are
        # named where the remittance and EMA name two)
        from . import second_payer
        said = second_payer.own_step(fx, base, S.second_payer_named(fx)[0], st.get("deadline"), S._today(today))
        return (_otherwise(said[0], f), said[1]) if said else (f"bill {_second_name(fx)} for the share the first payer left", [])
    if route == "call" and f.get("signal") == "NO_ANSWER":
        # the whole step the claim has without the note, with the day a claim sent again must reach the payer by (the comparison of
        # 24 Dec 2026: "otherwise ask the payer where it stands" left out sending it again before its first-filing limit)
        action, steps, _who = _call_step(conn, f, fx, base, S._today(today))
        return _otherwise(action, f), steps
    own = answer_steps.own(f, fx, S._today(today)) if route in ("decide", "corrected", "appeal") else None
    if own:
        return _otherwise(own["do"], f), list(own["steps"])
    if route == "decide":
        action, steps, _who, _b = _decide_step(conn, f, fx, base, today)
        return _otherwise(action, f), steps
    if route == "corrected":
        sending = answer_steps.correction(f, fx, S._today(today))
        return _otherwise(f"{_corrected_change(f, fx, tail=False)}; then {sending['clause']}", f), list(sending["steps"])
    if route == "appeal":
        needs, argument = _appeal_needs(conn, f, fx)
        until = answer_steps.dispute_day(f, fx, S._today(today))
        return (f"{answer_steps.dispute_words(f)} by {day(until)}" if until else OWN_WORK["appeal"],
                [f"The appeal: {argument} It needs {', '.join(needs)}."])
    return OWN_WORK.get(route, "work it"), []


def _otherwise(action: str, f: dict) -> str:
    """A step's action as the end of "...; otherwise": its first letter small and its last period off. One that opens with
    the payer's own name ("Anthem / BCBS denied it because ...: find ...") says what to work first."""
    text = S.unstopped(action)
    grp = str(f.get("payer_group") or "")
    return f"work the denial: {text}" if grp and text.startswith(grp) else answer_steps._low(text)


def _decide_step(conn: sqlite3.Connection, f: dict, fx: dict, st: dict, today: str | None = None) -> tuple[str, list[str], str, list[str]]:
    """A decision before any work: what to check, and the choices it leads to. Returns (action, steps, who, buttons). A
    payer that takes no appeal of an ordinary claim denial is never offered one: its choices are a corrected or new claim or
    letting it go, and the step says why (states.no_appeal_step)."""
    action, steps, who, buttons = _decide_choices(conn, f, fx, st, today)
    na = S.no_appeal_step(f)
    if na:
        action = _no_appeal_words(action)
        steps = [_no_appeal_words(x) for x in steps] + [na[:1].upper() + na[1:] + "."]
    return action, steps, who, buttons


# (the app writes its letters from the payer's remittance: fifteen rows known to EMA alone offered one that ended in an error, 2 Jan 2027)
NO_LETTER = ("No letter can be built here: the payer's remittance of this answer is not on file. Send the request on the payer's portal or its dispute form, with "
             "the claim number, the day and the code.")


_LAST_REQUEST = "The window to appeal closed on {}. A reopening is the last request {} takes for this line, until {}, and its answer to one cannot be appealed."


def _own_choice(own: dict, std: list[str]) -> tuple[str, list[str], str, list[str]]:
    """An answer's own step (answer_steps.own) as a decision's: its instruction, its steps, who does it, and the buttons."""
    return own["do"], list(own["steps"]), own["who"], (["build_packet"] if own["packet"] else []) + ["mark_sent"] + std


def _decide_choices(conn: sqlite3.Connection, f: dict, fx: dict, st: dict, today: str | None = None) -> tuple[str, list[str], str, list[str]]:
    """_decide_step's choices in the words for a payer that takes appeals."""
    sig = f.get("signal") or ""
    carc = str(f.get("carc") or "")
    rarcs = {x.strip() for x in str(f.get("rarc") or "").split(",") if x.strip()}
    grp = S.payer_words(f)
    o = fx.get("outcome") or {}
    rule = st.get("rule") or ""
    hint = str(f.get("hint") or "")
    std = ["copy_instructions", "log_outcome", "let_go"]
    check = ["open_in_ema", "copy_instructions", "log_outcome"]
    deadline = st.get("deadline")
    if rule == "check_first":
        a, s_, w = _check_first_step(f, fx, st)
        return a, s_, w, check
    if rule == S.SENT_TO_PATIENT_RULE:
        a, s_, w = _sent_to_patient_step(f, st, st.get("proof") or {})
        return a, s_, w, ["open_in_ema", "copy_instructions", "log_outcome", "mark_done"]
    if rule == "post_backed_out":
        return _backed_out_choice(f)
    if rule == "post_charge_voided":
        return _voided_choice(f)
    if rule == S.PATIENT_SIDE_CREDIT_RULE:
        # no payer answered the claim and EMA's patient side holds more than its charge in the patient's payments and what was
        # taken off their balance (the review of 11 Dec 2026, F6): the patient's credit is the work, never the payer
        ps = S.paid_on_patient_side(fx)
        credit = usd(ps["credit"]) if ps else ""
        # (the dashboard's copy keeps no patient keys, COPY_BLIND_RULES: there the words the run stored say what it found)
        said = ((f"the patient paid {usd(ps['paid'])} against the {usd(ps['charge'])} charge"
                 + (f" and {usd(ps['adjusted'])} was taken off their balance" if ps["adjusted"] else "")
                 + ", on EMA's patient side with no claim; no payer owes this claim") if ps else _lower(st.get("state_basis") or ""))
        return (f"Refund or apply the patient's credit{' of ' + credit if ps else ''}: {said}.",
                [f"Open the patient's account in EMA and find the {credit + ' credit' if ps else 'credit'} on this visit.",
                 "Refund it to the patient, or apply it to another balance of theirs as the practice's policy says.",
                 "Then mark this item Done. Do not ask the payer for this claim: a payment from it now would be owed back to the "
                 "patient too."],
                "Patient accounts", ["open_in_ema", "copy_instructions", "log_outcome", "mark_done"])
    if rule == "settled_in_ema" and (st.get("settled") or {}).get("kind") == "reversed_share":
        se = st.get("settled") or {}
        return (f"Check first: EMA shows {usd(se.get('ins'))} from an insurer on this line, {usd(se.get('pat'))} from the patient and "
                f"{usd(se.get('open'))} open. {_poss(S.payer_words(f))} own first answer, since reversed, put this "
                "service on the patient, so it owes nothing: find which payer paid in the claim's payments in EMA and what its answer "
                "left on the patient, then bill the patient that, or close it if nothing is left.",
                [], "Biller", check)
    if rule == "settled_in_ema" and (st.get("settled") or {}).get("who"):
        return (f"Check first: {S.settled_question(st['settled'])}.", [], "Biller", check)
    if rule == "settled_in_ema":
        se = st.get("settled") or {}
        return (f"Check first: EMA shows this line settled (insurance paid {usd(se.get('ins'))}, the patient paid {usd(se.get('pat'))}, "
                f"{usd(se.get('open'))} open). Find which payer paid in the claim's payments in EMA and whether it settles this service; if it "
                "does, close it as Paid with $0.00 recovered; if not, work the denial.", [], "Biller", check)
    if rule == "patient_paid_co":
        se = st.get("settled") or {}
        more = f" beyond the {usd(se.get('share'))} {grp} left to them," if se.get("share") else ""
        return (f"The patient paid {usd(se.get('pat'))}{more} for a service {grp} put on the practice ({_carcs(fx)}). {refunds.PATIENT_AGREED}.",
                ["The agreement is a form the patient signed before the visit (an ABN for Medicare, a waiver for another plan): look in the "
                 "patient's documents in EMA.",
                 "If it is there, let this item go and name the form in the reason.",
                 "If it is not, the owner signs the refund to the patient. Post it in EMA so the line shows it, then mark this item Done."],
                "Whoever handles refunds; the owner signs a refund", ["open_in_ema", "copy_instructions", "log_outcome", "mark_done", "let_go"])
    if rule == "decided_no_appeal":
        # the export, Ask and the item's What to do box say the same sentence (insights.decided_no_appeal_step), read here
        # from the windows as they stand today. Past the window to appeal only a corrected claim can go, and only with what
        # it can change: that change is a step of its own
        from .insights import decided_no_appeal_step
        lw = st.get("late_window") or {}
        own = dict(f, state_basis=st.get("state_basis"), appeal_deadline=deadline, legal_deadline=st.get("legal_deadline"),
                   closes_on=(st.get("last_window") or {}).get("date"), late_kind=lw.get("process"), late_until=None if lw.get("unconfirmed") else lw.get("date"))
        fix = [f"If it does not stand: {_corrected_change(f, fx)}."] if lw.get("process") == "corrected" else []
        return decided_no_appeal_step(own, S._today(today)), fix, "Biller", std
    if rule == "note_says_paid":
        return (f"{S.NOTE_PAID_WORDS}. If the payer's payment is there, post it and the item closes on it; if it is not, ask the "
                "payer when and how it paid (check or EFT number, date, amount), or work the denial.", [], "Biller", check)
    if rule == "note_unread":
        what, own = _own_work(conn, f, fx, st, today)
        return (f"Read EMA's billing note on this claim first ({_lower(st.get('state_basis') or '')}): if it records an appeal, a call or a "
                "resubmission, Log what happened > In process, with what the note says; if it records a decision not to appeal, "
                f"Let go with that reason; otherwise {what}.", own, "Biller", ["open_in_ema", "log_outcome", "let_go", "copy_instructions"])
    if rule in ("touched_unsettled", "touched_answered"):
        # remitwatch.hindsight's two Work now rules: something happened on the claim since it was listed, and its words say
        # what and what came of it ("Check it before working it"). A person checks that first (states.route_of: decide,
        # never a bulk appeal); the work after it is the item's own, as if nobody had worked it, or the payer's new answer
        own: list[str] = []
        if rule == "touched_answered":
            then = "work the payer's new answer as the step says"
        else:
            then, own = _own_work(conn, f, fx, st, today)
        return ((st.get("state_basis") or "Something happened on this claim since it was listed. Check it before working it.").strip(),
                ["Open the claim in EMA (and the payer's portal): read what was done on it since it was listed, and any answer since.",
                 f"If that settled it, close it with what settled it (Log what happened); if not, {then}."] + own,
                "Biller", ["open_in_ema", "copy_instructions", "log_outcome", "let_go"])
    if rule == S.CORRECTED_AGAIN_RULE:
        # the corrected claim (or the claim sent again) was denied again the same way (states.corrected_denied_again): worked,
        # the denial upheld; never the same fix again, a dispute only where the payer is wrong
        ag = st.get("again") or {}
        what = ag.get("what") or "corrected claim"
        codes = ", ".join(ag.get("codes") or []) or _reason_words(fx)
        # the day _next shows: the first denial's clock when it closes first (a payer counting from the original answer)
        first_clock = next((c["date"] for c in _clocks(f, fx, st, today) if c["what"] == "first denial of this service"), None)
        act = min((d for d in (deadline, first_clock) if d), default=None)
        by = f" by {day(act)}" if act and str(act) >= S._today(today) else ""
        lead = f"Do not send it again: the {what} of {day(ag.get('sent'))} was denied again the same way on {day(ag.get('answer'))} ({codes})."
        globally = bool({"M144", "N525", "M86"} & rarcs) or carc == "B20" or (carc in ("97", "236", "234") and "24" in str(f.get("modifiers") or ""))
        if globally:
            action = (f"{lead} Read the visit note of {day(f.get('service_date'))}: if the visit treated a problem unrelated to the procedure "
                      f"whose global period {grp} counted it in, dispute the denial with the note{by}; if it was the post-op visit (a wound "
                      "check, stitches out), Let go with that reason.")
        else:
            action = (f"{lead} If {grp} is wrong, dispute the denial with the record{by}; if it is right, Let go with that reason.")
        proof = answer_steps.again_proof(f, fx, by) if not globally and not S.no_appeal(f) else None
        if proof:
            action = f"{lead} {proof[0]}"
        return (action, (proof[1] if proof else []) + [
                    f"A dispute quotes the {what} and both of {_poss(grp)} answers ({day(ag.get('first'))} and {day(ag.get('answer'))})."],
                "Coder reads the note, then the biller", std + ["mark_sent"])
    late = st.get("late_window") if rule in LATE_RULES else None
    if sig == part_cut.SIGNAL:
        over = next((x["date"] for x in S.windows(f, st.get("deadline"), st.get("deadline_basis"), fx)
                     if x["process"] == "corrected" and x["date"] < S._today(today)), None)
        shut = (f"{_poss(grp)} limit for a corrected claim passed on {day(over)}"
                + (" (a common one; the participation agreement can give more time)" if _agreement_limit(f) else "")) if over else ""
        a, s_, w, b = part_cut.step(f, usd, day, _mac_portal(f), (late or {}).get("process"), shut)
        lead = _late_lead(st, f) if late else ""
        return lead + a, s_ + ([_on_patient_words(f, grp, fx)] if _on_patient(f) else []), w, b
    if late and late.get("process") == "reopening":
        other = _open_answer(st, today)
        lacked = answer_steps.own(f, fx, S._today(today)) if not other and answer_steps.clerical(f, fx) else None
        if lacked:
            # what the claim went out without is known (2 Jan 2027): the answer's own step says what to add, and why the day is not the appeal's
            a, s_, w, b = _own_choice(lacked, std)
            return a, [_LAST_REQUEST.format(day(S._later(st.get("deadline"), st.get("legal_deadline"))), grp, day(late["date"]))] + s_, w, b
        if other:
            # traditional Medicare's own denial another payer answered (states._medicare_open): that payer's answer can still
            # be disputed, so nothing is closed and it is the other choice
            a = st.get("answered") or {}
            open_, _shut = S.answer_window_words(S.answer_words(a, "the other payer"), st.get("answer_window"))
            then = f"if not, work {_poss(S.answer_words(a, 'the other payer'))} answer of {day(a.get('date'))}: {open_} {day(other['date'])}."
        else:
            then = "if not, Let go with the reason \"window closed\"."
        return (f"{_late_lead(st)}A reopening fixes a clerical error only (a wrong code, modifier or diagnosis): if that is what went wrong, "
                f"ask the Medicare contractor for it on {_mac_portal(f)} or by phone, with the correction; {then}",
                ["Write the reopening's reference number in Mark sent."], "Coder, then the biller",
                ["copy_instructions", "mark_sent", "log_outcome", "let_go"])
    if o.get("outcome") == "lost_to_timely_filing" and not S.early_late_filing(fx):
        filed = answer_steps.own(f, fx, S._today(today))
        if filed and filed["kind"] == "late" and filed["packet"]:
            return _own_choice(filed, std)          # the proof is on file: the payer's own earlier answer, or the first send
        return ("Written off for late filing: appeal only with proof the claim reached the payer in time (the clearinghouse acceptance report or "
                "277CA). Without it, Let go with the reason \"lost to timely filing\" (provider liability: do not bill the patient).",
                [], "Biller", std)
    ps = S._ev(f).get("paid_short") if hint.startswith("Partly paid") else None
    if isinstance(ps, dict):
        # a denial the payer paid in part on a later answer, under half of what the service brings (detect._paid_short, DN2):
        # that payment settles nothing, so marking the item Paid with it would drop the rest. The rest is asked of the payer on
        # that answer, unless its contract pays this service no more
        return (_found_payment_says(f),
                ["RemitWatch found a later payment at the price of a later procedure of the day: it does not settle the denial of the first one."
                 if ps.get("as_later") else
                 "RemitWatch found a later payment under half of what this service brings: it does not settle the denial."], "Biller",
                check + ["let_go"])
    if hint.startswith(S.CHECK_HINTS):
        what = ("a payment on another claim" if hint.startswith("Possibly") else "an answer on another claim" if hint.startswith("Processed")
                else "fewer units paid than billed")
        return _found_payment_says(f), [f"RemitWatch found {what} that does not meet every test for closing it."], "Biller", check
    own = answer_steps.own(f, fx, S._today(today))
    if own and own["kind"] == "taken_back":
        return _own_choice(own, std)
    if twin_lines.of(f):
        # refused as a copy of another line of its own claim (twin_lines): whatever EMA shows paid is that other line's
        by, until = f" by {day(deadline)}" if deadline else "", None
        if f.get("payer_kind") == "medicare":
            # (the reopening can be asked for a year, the redetermination behind it for 120 days: each by its own day)
            redet = answer_steps.dispute_day(f, fx, S._today(today))
            by, until = f" by {day(redet)}" if redet else "", day(S._add(f.get("payment_date"), S.REOPENING_DAYS))
        a, s_, w, b = twin_lines.step(f, _mac_portal(f), by, (late or {}).get("process"), until)
        lead = _late_lead(st, f) if late else ""
        return lead + a, s_, w, b
    if S.paid_before_open(fx):
        pb = o.get("paid_before_first") or {}
        return (f"Check first: EMA shows this line paid {usd(o.get('paid_before'))} by {pb.get('payer') or 'insurance'} on {day(pb.get('date'))}, "
                "before this denial. Find out whether this denial is a duplicate or a second payer's answer before doing anything else.",
                ["Compare the payer that paid with the one that denied, and the claim numbers.",
                 "Same payer, same service: a duplicate; nothing owed. Another payer: check which is primary."], "Biller", check)
    if f.get("category") in S.SHORT:
        chk = _short_check(conn, fx)
        if chk and chk["kind"] == "reduced":
            again = S.units_ask(f) or S.physician_ask(f) or (f"reprocess {f.get('procedure_code')} at {S.whose_price(f)} rate "
                                                             f"({usd(f.get('expected_cents'))})")
            return (f"Check first: {chk['text']}. If that explains the amount, let it go with that reason; if not, ask {grp} to {again}.",
                    # a line on the patient says where its gap goes once reprocessed, as the rate route's steps do
                    ([_on_patient_words(f, grp, fx)] if _on_patient(f) else [])
                    + ["Compare the payer's allowed amounts for the day's procedures on the remittance: the highest-valued one is paid in "
                       "full, the others at the reduced rate.",
                       "A surgery-center day: compare with what the payer allows for this code at the facility."],
                    "Biller", std)
    if sig == "DENIED_MISSING_PRIMARY" and not (own and own["kind"] == "main"):
        return _main_procedure_step(conn, f, fx, std, check)
    if own:
        if own["kind"] == "course" and rule == S.RESEND_UNCHANGED_RULE:
            own["steps"].insert(0, f"Do not call {grp} about the claim sent again on {day((st.get('work') or {}).get('date'))}: it went as an original again "
                                   f"with the same lines and {S.resend_lacks(f)}, so {grp} will deny it again unless the authorization was put on file with it.")
        return _own_choice(own, std)
    if (carc == "B20" or "M86" in rarcs) and not surgery_package.leads(f):
        return ("Not a benefit exclusion: B20 with M86 means the payer counts the visit as already paid inside a time frame, usually the global "
                "package of a recent procedure by the same clinician. Appeal only with a diagnosis unrelated to that procedure; otherwise let it go. "
                "Do not bill the patient (group PI or CO).", followup.visit_lines(f) + ["Check the patient's procedures in the 10 or 90 days before.",
                                                             "Read the note: unrelated problem, appeal with modifier 24; same wound, let it go."],
                "Coder", std)
    if carc == "B9":
        return ("The patient was in hospice: the plan is not liable while the member is enrolled; Original Medicare pays non-hospice care. "
                "Bill Original Medicare (with GW where it applies), or let it go if it already answered.", [], "Biller", std)
    if sig in ("DENIED_PROVIDER", "DENIED_ENROLLMENT"):
        return ("Fix the clinician's enrollment with the payer (effective date back to the start date), then ask the payer to reprocess every "
                "claim it denied for it.", ["Credentialing: confirm participation and the effective date.",
                                            "Then one reprocessing request listing every affected claim."], "Credentialing coordinator", std)
    if carc in ("129",) and "N770" in rarcs:
        return ("Nothing to work: CO-129 with N770 says the payer processed the adjustment request on the original claim. Let it go with that "
                "note.", [], "Biller", std)
    if carc in AUTH_CARCS or sig == "DENIED_AUTH":
        what = {"243": "not authorized by the network or the primary care provider", "288": "a referral was absent",
                "197": "no authorization", "198": "the authorization was exceeded", "15": "the authorization number was missing or invalid",
                "62": "the authorization was missing or exceeded", "39": "authorization was denied"}.get(carc, "no authorization")
        steps = ["Look in EMA and the payer's portal for an authorization or referral covering the date of service.",
                 "Found: ask the payer to reprocess with its number (a corrected claim with the number, frequency 7, where the payer wants it).",
                 "Not found: ask for a retro-authorization (or a retro referral from the primary care provider's office, which submits it).",
                 "Neither: Let go with the reason, and tell the front desk which service needs it." +
                 (" A Medicaid member cannot be billed." if f.get("payer_kind") == "medicaid" else
                  " Do not bill the patient unless the payer's answer is final and the patient agreed in writing beforehand.")]
        words = f"{f['carc_group']}-{carc}" if f.get("carc_group") else _reason_words(fx)
        lead = "find the authorization or referral"
        if f.get("payer_kind") == "va":
            # the VA's community care: the referral is the VA's own, in its referral portal, and a missing one comes from the VA
            # medical center's community care office; the veteran is not billed (the judge's reads of 11 Dec 2026)
            codes = sorted({str(x[0]) for x in S._ev(f).get("lines") or [] if isinstance(x, list) and x and x[0]})
            every = f"every line it denied ({', '.join(codes)})" if len(codes) > 1 else "the line"
            lead = "find the veteran's VA referral"
            steps = ["Look up the veteran's referral for the date of service in the VA's referral portal (HealthShare Referral "
                     "Manager) and in EMA.",
                     f"Found: send {grp} a reconsideration, or a corrected claim (frequency 7), for {every} with the referral number.",
                     "Not found: ask the VA medical center's community care office for a referral that covers the date of service.",
                     "No referral comes, or the window has closed: Let go with that reason, and tell the front desk which service "
                     "needs it. Do not bill the veteran."]
        if f.get("signal") == "EMA_DENIED":
            # no remittance reached RemitWatch, but EMA's posting names the reason: the EOB adds nothing to this fix
            thing = "referral" if carc in ("288", "243") else "authorization"
            steps.insert(0, f"No EOB is needed first: EMA's posting of {_poss(grp)} answer gives the reason, and a missing {thing} is "
                            "fixed by finding one, not by an appeal of the record.")
        if rule == S.RESEND_UNCHANGED_RULE:
            # the claim was sent again unchanged and not answered by its day (states.resend_unchanged): no call fixes it
            sent = day((st.get("work") or {}).get("date"))
            steps.insert(0, f"Do not call {grp} about the claim sent again on {sent}: it went as an original again with the same lines and "
                            f"{S.resend_lacks(f)}, so {grp} will deny it again unless the referral or authorization was put on file "
                            f"with it before it went (check {_poss(grp)} portal). Send the corrected claim (frequency 7) with the number.")
        visit = ema_only.visit_beside(f, fx, S._today(today))
        if visit:
            steps.insert(0, visit)
        return (f"{grp} denied it because {what} ({words}): {lead} for {day(f.get('service_date'))}, or get one after the fact.", steps,
                "Referral coordinator, then the biller", std + ["mark_sent"])
    if sig == "DENIED_NONCOVERED":
        steps = ["Check the member's benefits for the service on the date (portal or call).",
                 "Covered after all, or another plan is primary: send it to the right payer, or appeal with the coverage rule.",
                 "Not covered: bill the patient only where allowed (group PR, or a signed advance notice); a CO denial and a Medicare Advantage "
                 "member without a pre-service determination cannot be billed; otherwise Let go with the reason."]
        if BENIGN_CODES.match(str(f.get("procedure_code") or "")):
            steps.insert(0, "Read the note against the coverage rule for removing benign lesions: it needs a documented reason (bleeding, "
                            "pain, itching, inflammation, rapid change, a suspicion of cancer, or a lesion that blocks vision or function) and a "
                            "diagnosis code that matches. If the note has it, dispute with the note; if not, let it go.")
        return ("Check benefits: send it to the right payer, bill the patient only where allowed, or let it go with the reason.", steps, "Biller", std)
    if sig == ema_only.WHOLE:
        # a whole claim refused for a reason whose signal's own words stand: those of a line refused so (ema_only.as_answered)
        g = ema_only.as_answered(f, fx)
        if g:
            action, own_steps = _reasons_step(conn, g, fx, dict(st, rule="open"), today)
            out = {"steps": own_steps}
            ema_only.whole_claim(f, fx, out, S._today(today))
            return action, out["steps"], "Biller", ["build_packet", "mark_sent"] + std
    if new_patient.of(f):
        from .appeals import late_dispute
        action, steps = new_patient.step(f, late_dispute(f))
        return action, steps, "Coder", std
    if sig == "CODE_CHANGED":
        from . import second_payer
        ours, theirs = f.get("original_procedure_code"), f.get("procedure_code")
        before = second_payer.behind(fx) if ours and theirs else None
        if before and before["by"] == "835":
            # the payer that pays first paid the code as billed, so the coding is no question: this payer owes the share it left (the read of
            # 29 Dec 2026: a biller was told to compare a note with a code nobody else had doubted)
            grp, first = S.payer_words(f), before["first"]
            did = " and ".join(p for p in (f"paid it as billed on {S.day(before['on'])}", f"left {S.usd(before['share'])}" if before["share"] else "") if p)
            return (f"Ask {grp} to process {ours} as the second payer: {first} {did}. {grp} answered it as {theirs} and paid nothing ({S._carcs_text(fx)}).",
                    [f"Send {whose(first)} remittance of {S.day(before['on'])} with the request: it shows {ours} paid as a service of its own.",
                     f"{grp} says that it paid {ours} already, or that its plan does not cover the share: ask for that answer in writing, then let it "
                     "go with that reason."], "Biller", ["copy_instructions", "mark_sent"] + std)
        return ("Compare the note with both codes: if the code billed was right, appeal; if the payer's code was, let it go and change how it is "
                "billed.", [], "Coder", std)
    return (f"Read the reason ({_reason_words(fx)}): fix and resubmit if it names an error, appeal if the payer is wrong, let it go with the "
            "reason if the payer is right.", [], "Biller", std)


def _codes_words(codes_: Iterable[str]) -> str:
    """Codes in order, a run of consecutive numbers as one span: '11102, 11104 or 11106'; '17311 to 17315, 88302 to 88309,
    88331 or 88332'."""
    nums = sorted(c for c in codes_ if c.isdigit())
    parts: list[str] = []
    i = 0
    while i < len(nums):
        j = i
        while j + 1 < len(nums) and int(nums[j + 1]) == int(nums[j]) + 1:
            j += 1
        parts.append(nums[i] if j - i < 2 else f"{nums[i]} to {nums[j]}")
        if 0 < j - i < 2:
            parts.extend(nums[i + 1:j + 1])
        i = j + 1
    parts += sorted(c for c in codes_ if not c.isdigit())
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " or " + parts[-1]


def _denial_reasons(x: dict) -> list[str]:
    """A $0 answer's own denial reasons ('CO-236'), leaving out the contract's write-down, sequestration and the patient's
    share (states.CONTRACTUAL_CARCS, PATIENT_SHARE): none means the payer covered the service and put it on the patient."""
    out = []
    for g, c, a in x.get("adj") or ():
        if (a or 0) <= 0 or (g == "CO" and c in S.CONTRACTUAL_CARCS) or (g == "PR" and c in S.PATIENT_SHARE):
            continue
        k = f"{g}-{c}" if g else str(c)
        if k not in out:
            out.append(k)
    return out


def _main_procedure_item(conn: sqlite3.Connection, line_key: Any) -> dict | None:
    """The item of a main procedure's line (its own denial) with its status and stored state, the one still on the lists
    first; None when the line has none."""
    if not line_key or not S._table(conn, "findings"):
        return None
    ws = "work_state" if "work_state" in S._cols(conn, "findings") else "NULL"
    found = [{"status": r[0], "work_state": r[1]} for r in conn.execute(
        f"SELECT status, {ws} FROM findings WHERE line_key = ? AND COALESCE(stale, 0) = 0 ORDER BY finding_id", (line_key,))]
    listed = [x for x in found if x["status"] in ("open", "in_progress", "appealed") and (x["work_state"] or "work_now") in ("work_now", "waiting")]
    return (listed or found or [None])[0]


def _main_procedure_step(conn: sqlite3.Connection, f: dict, fx: dict, std: list[str], check: list[str]) -> tuple[str, list[str], str, list[str]]:
    """An add-on denied because its main procedure was not paid (CO-B15, CO-107): worked with its own main procedure
    (codes.ADD_ON_PRIMARIES), as the payer answered it on the add-on's bill and date. Paid (a payment still standing), or
    covered and put on the patient: ask for the add-on again now. Denied: that denial first, the two as one request
    (check first when that denial is off the lists). Not on the claim, or no main procedure on record: check first. Never
    another paid line of the visit (the judge read of 11 Dec 2026)."""
    from .codes import ADD_ON_PRIMARIES
    grp = S.payer_words(f)
    code = str(f.get("procedure_code") or "the add-on")
    carcs = _carcs(fx) or "the denial"
    mains = ADD_ON_PRIMARIES.get(code)
    if not mains:
        return (f"Check first: {grp} denied {code} because it found no qualifying service paid with it ({carcs}). Find the service it "
                f"depends on (for an add-on, its main procedure) on this claim: paid, ask {grp} to reprocess {code}, quoting that line; "
                "denied, work that denial first and ask for the two together; not billed, send a corrected claim with it, or let it go.",
                [], "Biller", check)
    answers = [x for x in fx["r835"].get("day_rows") or []
               if (x.get("code") in mains or x.get("ocode") in mains) and S._same_payer(S.row_group(x)[0], f.get("payer_group"))]
    rows = S.standing_rows(answers)
    mine = f.get("claim_key")

    def where(x: dict) -> str:
        return "on the same claim" if x.get("claim_key") == mine else "on another claim of this bill"

    def pick(xs: list[dict]) -> dict:
        # the add-on's own claim's answer first, else the payer's newest word on it
        own = [x for x in xs if x.get("claim_key") == mine]
        return max(own or xs, key=lambda x: (str(x.get("date") or ""), str(x.get("line_key") or "")))
    paid = [x for x in rows if (x.get("paid") or 0) - (x.get("taken") or 0) > 0]
    covered = [x for x in rows if (x.get("paid") or 0) <= 0 and (x.get("allowed") or 0) > 0 and not _denial_reasons(x)]
    if paid or covered:
        p = pick(paid or covered)
        how = (f"paid {where(p)} ({usd(p['paid'])} on {day(p.get('date'))})" if paid else
               f"allowed {where(p)} ({usd(p['allowed'])} on {day(p.get('date'))}, all of it the patient's share)")
        return (f"Ask {grp} to reprocess the add-on {code} now: its main procedure {p['code']} was {how}, so {carcs} does not apply.",
                ["File a reconsideration (or call) quoting the main procedure's line, with the procedure note.",
                 "Going forward, list main procedures before their add-ons."], "A/R follow-up biller", std)
    denied = [x for x in rows if (x.get("paid") or 0) <= 0 and _denial_reasons(x)]
    if denied:
        d = pick(denied)
        pc = d["code"]
        head = f"{grp} denied {pc}, this add-on's main procedure, {where(d)} ({', '.join(_denial_reasons(d))}), and so denied {code} ({carcs})"
        it = _main_procedure_item(conn, d.get("line_key"))
        listed = bool(it) and it["status"] in ("open", "in_progress", "appealed")
        if listed and (it["work_state"] or "work_now") == "work_now":
            return (f"Work {pc}'s denial first, together with this add-on: {head}.",
                    [f"Work them as one request: fix or dispute {_poss(pc)} denial as its own item says, and ask {grp} to reprocess {pc} and "
                     f"{code} together. A request for {code} alone is denied again while {pc} stays denied.",
                     f"If {_poss(pc)} denial stands, so does this one: let both go with the same reason."], "Biller", std)
        if listed and it["work_state"] == "waiting":
            return (f"Check first: {head}. {_poss(pc)} denial is already being worked (its item waits for {_poss(grp)} answer): check that "
                    f"the request asked for {code} too; if it did not, ask {grp} to reprocess {code} with {pc}.", [], "Biller", check)
        return (f"Check first: {head}, and {pc} is not on the Work now list. If that denial stands, let {code} go with the same reason; "
                f"if not, work {_poss(pc)} denial and ask {grp} to reprocess the two together.", [], "Biller", check)
    zeroed = [x for x in rows if (x.get("paid") or 0) <= 0 and (x.get("allowed") or 0) <= 0 and not _denial_reasons(x)]
    if zeroed:
        # on the claim, answered $0 with only the contract's write-down (CO-45 of the whole charge) and no denial reason: not
        # "none of them is on this claim", and never a corrected claim adding a second line of it (review of 11 Dec 2026)
        z = pick(zeroed)
        pc = z["code"]
        said = ", ".join(dict.fromkeys(f"{g}-{c}" for g, c, a in z.get("adj") or () if (a or 0) > 0)) or "no reason code"
        whole = sum(a or 0 for _g, _c, a in z.get("adj") or ()) >= (z.get("charge") or 0) > 0
        return (f"Check first: {grp} answered {pc}, this add-on's main procedure, {where(z)} with nothing paid and no denial reason "
                f"({said}{' for the whole charge' if whole else ''}), and denied {code} ({carcs}) with it. Ask {grp} (call or portal) "
                f"why it paid nothing for {pc}: if it reprocesses {pc}, ask it to reprocess {code} with it; if its $0 stands, let {code} "
                f"go too. Do not send a corrected claim adding {pc}: it is on the claim already.", [], "Biller", check)
    gone = [x for x in answers if (x.get("paid") or 0) > 0 and x.get("status") != "22" and x not in paid]
    if gone:
        g = pick(gone)
        return (f"Check first: {grp} paid {g['code']}, this add-on's main procedure, {where(g)} on {day(g.get('date'))}, then took that "
                f"payment back, and no new answer to it stands. Once {g['code']} is paid again, ask {grp} to reprocess {code} with it; if "
                f"the takeback stands, let {code} go too.", [], "Biller", check)
    return (f"Check first: {code} is an add-on to {_codes_words(mains)}, and none of them is on this claim for "
            f"{day(f.get('service_date'))}. If the main procedure was done that day, send a corrected claim with it, or, if another "
            f"claim carries it, ask {grp} to reprocess {code} with that claim; if not, let it go.", [], "Biller", check)


def _era_request(conn: sqlite3.Connection, fx: dict, proof: dict) -> str | None:
    """The text of a request for a missing ERA (payer, check date, amount): one request covers every claim on the check. EMA has
    posted the payment, so TriZetto is asked for a copy ModMed does not get (missing_remits.OLD_FILES)."""
    if not proof.get("check_tail"):
        return None
    pay = next((p for p in fx["ema"]["pays"] if p["check_tail"] == proof.get("check_tail") and not p["in_835"]), None)
    if pay is None:
        return None
    if pay.get("check") and (_check_in_835(conn, [(pay["check"], pay.get("payer") or "")]).get((pay["check"], pay.get("payer") or "")) or (False,))[0]:
        return None             # a number no 835 carries that stands for an 835 on file: there is no ERA to ask for
    total, claims = None, None
    if S._table(conn, "ema_checks") and pay.get("check"):
        r = conn.execute("SELECT ins_paid, links FROM ema_checks WHERE check_no=? AND (payer=? OR ?='')",
                         (pay["check"], pay.get("payer") or "", pay.get("payer") or "")).fetchone()
        if r:
            total, claims = r[0], r[1]
    who = proof.get("payer") or pay.get("payer") or "the payer"
    fwd = S._forwarded(fx) if proof.get("rule") == "forwarded_paid" else None
    text = (f"Get the ERA of the check ending {proof['check_tail']}, posted {day(pay.get('posted'))}"
            + (f", {usd(total)} in all for {claims} claim{'s' if claims != 1 else ''}" if total is not None and claims else
               (f", {usd(total)} in all" if total is not None else ""))
            + f", from {_poss(who)} portal, or ask TriZetto in writing for a copy that does not go to ModMed. One request covers every claim on that check.")
    if fwd:
        text += (f" The claim was forwarded to {fwd['carrier']}: check that TriZetto is enrolled for that carrier's ERAs, so its next payments "
                 "reach RemitWatch.")
    return text


LISTED_AMOUNT = "the amount the item lists"


def _less_what(f: dict, exp: int) -> str:
    """What an item's own figure is. A payment short of its price is short of what the payer allowed, the patient's part with it
    (what it paid is less by that part), and a contract question's is the gap to what Medicare allows over every payment the rate was
    read on, told with both amounts (without them the usual one was taken for what the payer itself paid): both read "the payer's
    usual rate less what it paid"."""
    rate, allowed, ev = f.get("expected_cents") or 0, f.get("allowed_cents") or 0, S._ev(f)
    code = f.get("procedure_code") or "the code"
    billed = f.get("original_procedure_code") or f.get("billed_code")
    # a lowered visit is held to the price of the code billed (116 pages named the lower one's, 29 Dec 2026)
    code, answered = (billed, f" for {code}") if f.get("category") == "downcoding" and billed and billed != code else (code, "")
    if f.get("signal") == token_drug.SIGNAL and ev.get("basis"):
        return str(ev["basis"])
    if not rate:
        return LISTED_AMOUNT
    if f.get("signal") in ("CONTRACT_RATE_GAP", "MA_BELOW_MEDICARE") and isinstance(ev.get("lines"), int):
        fee, usual = (f" ({usd(ev[k])}{w})" if isinstance(ev.get(k), int) else ""
                      for k, w in (("medicare_cents", ""), ("payer_rate_cents", ", the patient's part included")))
        return (f"what Medicare allows for {code}{fee} less what the payer usually allows{usual}, times the {ev['lines']:,} payments that "
                "rate was read on")
    u, by = S.units_short(f), S.whose_price(f).replace("its plan's", "the plan's").replace("its usual", "the payer's usual")
    whose = (f"RemitWatch's estimate: {by} {usd(u['price'])} a unit for the {u.get('limit') or u['billed']} units of {code}"
             + (" it allows in a day" if u.get("limit") else "") + (", up to the line's charge," if u["capped"] else "") if u else
             f"RemitWatch's estimate: the payer's price for a physician for {code}" if S.physician_ask(f) else
             f"RemitWatch's estimate: {by} rate for {code}")
    back = _takes_back(f)
    if f.get("category") in S.SHORT and 0 < allowed and (exp == rate - allowed or back and abs(exp - back["left"]) <= 2):
        less = f"{whose} less what it allowed{answered}" + (" (the patient's part included)" if allowed > (f.get("paid_cents") or 0) else "")
        if exp == rate - allowed:
            return less
        at = f"the day's {refused_day._and(back['codes'])}" if back["codes"] else "the claim's cheaper procedure"
        return f"{less}, and less the {usd(back['cents'])} it can take back from {at}"
    from .detect import ALLOWED_THERE, OWN_PRICE
    own = str(ev.get("basis") or "")
    if own.startswith(OWN_PRICE) and f.get("category") in ("denial", "bundling"):      # (detect._priced_size: no estimate, the payer's own word)
        return "the price the payer put on it on its own answer" + (f" ({ALLOWED_THERE})" if ALLOWED_THERE in own else "") \
            + ("" if exp == rate else ", less what it paid since")
    said = refused_day.estimate(code, ev.get(refused_day.KEY))
    if said:        # a refused procedure counted at its place in the patient's day: half as the second one, not the whole price
        return f"RemitWatch's estimate: {said}" + ("" if exp == rate else ", less what it paid since")
    return f"{whose} less what it paid"


def _whose_price(f: dict, basis: str | None) -> str | None:
    """The words of a price read from a payer group of many companies: payers of its kind allowed it, never this one's own price."""
    grp = f.get("payer_group") or ""
    if not basis or not shared_group(grp) or not basis.startswith(f"{grp}'s own "):
        return basis
    return "For payers of its kind, the " + basis[len(f"{grp}'s own "):].replace(" of its ", " of their ")


def _expected(f: dict, fx: dict, story: dict | None = None) -> tuple[int, str | None]:
    """What working the item is worth, with the basis of the figure (orchestrator decision 5): its shortfall (a $0 shortfall
    is worth $0), else its expected amount; never more than the charge, never more than the payer's own allowed amount when
    its remittance shows one (the charge less its contractual reduction), and for a denial only EMA saw, never more than
    the denial took there (its write-off, on whatever day each of its lines was refused, and what is still open). A second
    payer's denial of the share the first payer left (detect DN7) is worth that share, said in detection's words."""
    sc = f.get("shortfall_cents")
    exp = sc if sc is not None else (f.get("expected_cents") or 0)
    basis = _less_what(f, exp)
    if isinstance(S._ev(f).get("second_share"), dict):
        # a second payer's denial of the share the first payer left (detect._second_share_denied, DN7): worth that share,
        # never the payer's rate for the service
        basis = str(S._ev(f).get("basis") or "the patient's share the first payer left")
    if isinstance(S._ev(f).get("asked_share"), dict):
        basis = str(S._ev(f).get("basis") or "the share the payer before it left")      # (second_payer.sent_share)
    refused = S._ev(f).get("share_refused")
    if isinstance(refused, dict):
        # a second payer's refusal of the whole claim, naming no service (detect._snb_on_refusals): the shares it was billed for
        basis = (f"the patient's share {S.group_words(refused.get('first_payer'), 'the first payer')} left"
                 + (f" ({refused['share']})" if refused.get("share") else "")
                 + ", less what the patient paid, at most EMA's balance: what this payer can owe as second payer")
    charge = f.get("charge_cents") or (S._ev(f).get("billed_cents") if f.get("signal") in S.CLAIM_SIGNALS else None)
    if charge and exp > charge:
        exp, basis = charge, "the charge"
    if f.get("category") in ("denial", "bundling") and f.get("line_key"):
        # the price the payer put on the item's own line on its answer, as detection sizes the line's denial (detect.answer_price):
        # the list and the drawer read one rule. Only a line's item: a whole claim's lines are each a price of their own
        from .detect import answer_price, answer_price_words
        for x in S.own_rows(fx):
            price = answer_price(x.get("charge"), x.get("adj"))
            if price and price <= exp:
                exp, basis = price, f"the 835's allowed amount ({answer_price_words(x.get('charge'), x.get('adj'))})"
    if f.get("signal") == "EMA_DENIED" and fx["ema"]["lines"]:
        # the reasons the check itself counts, on every day: a claim refused in two answers asks for both, as the list does
        from .ema_checks import C5_SKIP_CODES, ROUTINE_CLASSES
        took = sum((z["contr"] or 0) + (z["nonc"] or 0) for z in fx["ema"]["reasons"]
                   if z["grp"] not in ("", "PR") and z.get("cls") not in ROUTINE_CLASSES and z["code"] not in C5_SKIP_CODES)
        open_ = max(0, S._ema_line_totals(fx)["balance"])
        if (took + open_ > 0 and took + open_ < exp) or (sc or 0) < (f.get("expected_cents") or 0):
            # (the check sizes it so already where the denial took only a part of the line: ema_checks.ema_denials)
            exp = min(exp, took + open_) if took + open_ > 0 else exp
            basis = ("what the denial took in EMA (its write-off and what is still open)" if exp > took or not open_ else
                     "what the denial took in EMA (its write-off); what is still open there is the patient's or another payer's")
            got = _ema_parts(f) if exp == sc and exp not in (took, took + open_) else None
            if got:         # (the denial's code carries the contractual part there too: the amount is the usual price less what came)
                basis = f"RemitWatch's estimate: the payer's usual rate for {f.get('procedure_code')} less what EMA shows ({_parts_words(got)})"
    return max(0, int(exp or 0)), basis


def _clerical_remark_step(f: dict, clocks: list[dict], st: dict) -> str | None:
    """A Medicare denial whose remark names a missing or invalid code (M51, M76 and the like, states.CLERICAL_RARCS) on a
    signal whose own step does not speak of a reopening: the step that compares the line with a paid one and names the
    reopening's date beside the redetermination's (C59)."""
    from .codes import MEDICARE_CLERICAL_SIGNALS, rarc_text
    if f.get("payer_kind") != "medicare" or f.get("signal") in MEDICARE_CLERICAL_SIGNALS or f.get("signal") == "DENIED_MEDICAL_NECESSITY":
        return None
    rarcs = [x.strip() for x in str(f.get("rarc") or "").split(",") if x.strip() in S.CLERICAL_RARCS]
    reopen = next((c for c in clocks if c["process"] == "reopening"), None)
    if not rarcs or not reopen:
        return None
    said = "; ".join(f"{r} ({rarc_text(r)})" if rarc_text(r) else r for r in rarcs)
    redet = st.get("legal_deadline") or st.get("deadline")
    return (f"The remark {said} points to a coding error: compare this line with a paid one of the same code (the code, NDC, units and "
            f"modifiers). A clerical error is fixed by a Medicare reopening until {day(reopen['date'])}, which takes no documents"
            + (f"; anything that needs records goes in a redetermination by {day(redet)}." if redet and redet < reopen["date"] else "."))


def _clocks(f: dict, fx: dict, st: dict, today: str | None = None) -> list[dict]:
    """Every clock the item runs on (states.windows, the same windows its state expires by), and the window counted from
    the first denial of the same service where the payer counts from the original determination (a safe, earlier date)."""
    from .codes import appeal_rule, filing_rule, rule_at, rule_facts
    out = []
    for w in S.windows(f, st.get("deadline"), st.get("deadline_basis"), fx):
        what = {"the item's deadline": "the item's deadline", "the payer's own limit": "the payer's own limit",
                "the payer's dispute window": "appeal", "the corrected-claim limit": "corrected claim", "a Medicare reopening": "reopening",
                "the first-filing limit": "first filing"}.get(w["what"], w["what"])
        out.append({"what": what, "date": w["date"], "basis": w["basis"], "process": w["process"]})
    grp, kind = f.get("payer_group"), f.get("payer_kind")
    if f.get("payment_date") and f.get("signal") not in S.CLAIM_SIGNALS and f.get("category") in S.MONEY:
        a = appeal_rule(grp, kind, **rule_facts(f))
        start = S.first_denial(fx, a) if not S.no_appeal(f) else None
        if start:
            a = rule_at(start, a)           # the window before an effective date, for an earlier first denial
            out.append({"what": "first denial of this service", "date": S._add(start, a["days"]), "process": "appeal",
                        "basis": f"{_short(a['label'])}, counted from the first denial of this service ({day(start)}) to be safe"})
        else:
            # ... and where the payer took that answer back to give the same one again: the step names that day too (answer_steps.own)
            end = answer_steps.first_answer_window(f, fx, S._today(today))
            if end and end >= S._today(today):
                out.append({"what": "first denial of this service", "date": end, "process": "appeal", "basis":
                            f"{_short(a['label'])}, counted from the first denial of this service ({day(answer_steps.first_answer(f, fx))}) to be safe"})
    if f.get("signal") in S.CLAIM_SIGNALS and f.get("service_date"):
        r = filing_rule(grp, kind, **rule_facts(f))
        if r.get("earliest"):
            out.append({"what": "first filing (shortest common limit)", "date": S._add(f["service_date"], r["earliest"]), "process": "first_filing",
                        "basis": "the shortest common first-filing limit for this kind of payer; send it by then where possible"})
    seen, uniq = set(), []
    for c in sorted(out, key=lambda c: c["date"] or ""):
        k = (c["what"], c["date"])
        if c["date"] and k not in seen:
            seen.add(k)
            uniq.append(c)
    return uniq


def _instructions(f: dict, fx: dict, action: str, steps: list[str], needs: list[str], deadline: str | None, basis: str | None) -> str:
    lines = [action]
    for i, s in enumerate([s for s in steps if s], 1):
        lines.append(f"{i}. {s}")
    if needs:
        lines.append("It needs: " + "; ".join(needs) + ".")
    if deadline:
        lines.append(f"By {day(deadline)}" + (f" ({_short(basis)})" if basis else "") + ".")
    return "\n".join(_clean(x) for x in lines)


def next_step(conn: sqlite3.Connection, finding_id: str, *, ledger: Any = None, today: str | None = None) -> dict:
    """What to do next, who, by when and why, what it is worth and on what basis, the buttons and the instructions:
    {'action', 'who', 'deadline', 'basis', 'expected_cents', 'expected_basis', 'buttons', 'instructions', 'route', 'steps',
    'needs', 'clocks', 'appeal_ok', 'appeal_block', 'claim_url', 'recovery', 'ranked_cents', 'siblings', 'pattern'}."""
    return explain(conn, finding_id, ledger=ledger, today=today)["next_step"]


def explain(conn: sqlite3.Connection, finding_id: str, *, ledger: Any = None, today: str | None = None) -> dict:
    """The story, the verdict and the next step of one item from one gathering of its facts:
    {'story', 'verdict', 'next_step', 'state'}."""
    f = _load(conn, finding_id)
    if f is None:
        return {"story": {"rows": [], "balance": {}, "reconciles": False, "gap_cents": 0, "notes": ["No such item."]},
                "verdict": {"state": None, "sentence": "No such item.", "rows": [], "strength": "inferred", "rule": None},
                "next_step": {"action": "", "who": "", "deadline": None, "basis": None, "expected_cents": 0, "buttons": [], "instructions": ""},
                "state": None}
    return _explained(conn, f, _gather(conn, f, today), ledger, today)


PAGE_PART = 500         # the items whose facts page_steps holds at once
# "let it go", "let the line go", "let 17003 go", "Let go" (the button's name)
_LET_GO = re.compile(r"\blet (?:(?:it|them|both|this|that|these|the|\d{4,5}[A-Z]?|[A-Z]\d{4})\b[^.;:]{0,40}? )?go\b", re.I)


# a step's condition, which answers the step above it on the page ("There is none: let it go"): alone in a list it would read as a fact
_ANSWERS = (("Neither: ", "If neither can be had: "), ("No start date that far back: ", "If there is no start date that far back: "),
            ("Nothing on file: ", "If nothing is on file: "), ("Denied again, or nothing on file: ", "If it is denied again, or nothing is on file: "),
            ("A service the plan leaves out: ", "If the plan leaves the service out: "))
_ANSWER = re.compile(r"(?:There is none|It (?:has none|gives another reason|was only)|No (?:authorization lists|report shows|referral comes)|The (?:note (?:does not|shows|supports)|"
                     r"record (?:does not|shows)|plan does want|reason is right|service was not|visit was|product is not))\b[^.]*?: ")


def _as_condition(said: str) -> str:
    """"There is none: let it go." as a list says it: "If there is none: let it go."."""
    for was, now in _ANSWERS:
        if said.startswith(was):
            return now + said[len(was):]
    return f"If {said[0].lower()}{said[1:]}" if _ANSWER.match(said) else said


def when_not(action: str, steps: list) -> str:
    """The page's own words for when an item is not to be worked, where its first line leaves them to the steps ('' where it says them itself,
    or no step does): "If the note shows none of it (only the surgery's own work): let it go.". A biller who works from a list or its export
    has no steps to read, and an appeal the note does not support costs the practice more than the claim (29 Dec 2026: 477 of 2,687 open
    items). An argument cut at its first sentence gives the rest of it, which is where its conditions stand."""
    if _LET_GO.search(action):
        return ""
    steps = [str(x) for x in steps or []]
    # the conditions of the very request the first line makes come before those of any other step (a corrected claim to send instead)
    whole = next((s[len(IN_FULL):] for s in steps if s.startswith(IN_FULL)), "")
    cut = S.sentence_end(whole, semicolon=False)
    rest = whole[cut + 1:].strip() if cut is not None else ""
    if _LET_GO.search(rest):
        return _as_condition(rest)
    for s in steps:
        if s.startswith((POLICY_STEP, IN_FULL)) or not _LET_GO.search(s):
            continue
        # the step from its start: its last sentence alone can say the wrong thing ("Do not ask for one after the fact: let the line go" is
        # only for where no authorization lists the code, as the sentence before it says)
        said: list[str] = []
        while s:
            cut = S.sentence_end(s, semicolon=False)
            one, s = (s[:cut + 1], s[cut + 1:].strip()) if cut is not None else (s, "")
            said.append(one)
            if _LET_GO.search(one):
                return _as_condition(" ".join(said))
    return ""


def list_line(f: dict, nxt: dict, today: str | None = None) -> str:
    """What the lists say to do on an item: the first line of its own page's next step (`nxt`), what has to change on the claim before that
    (answer_steps.BEFORE_SENDING), and when not to do it (when_not); before it all, the look in EMA of an item listed near its last day though no
    report reaches the day its answer was due (silence.LOOK). Where the page leaves to its steps what else a list cannot do without, its
    own short form of it all: a payment whose 835 carries no trace number says how it is found (the export has no column for a payment's
    day), and the question about a drug's charge says what to do on either answer and by when."""
    if f.get("signal") == "REMIT_NOT_POSTED" and nxt.get("route") == "post" and S._ev(f).get("no_trace"):
        return _no_trace_says(f)
    if f.get("signal") == token_drug.SIGNAL and nxt.get("route") == "contract":
        return token_drug.step(f, S._today(today))["line"]
    action, steps = str(nxt.get("action") or "").strip(), [str(x) for x in nxt.get("steps") or []]
    if not action:
        return ""
    # what the payer says is missing beside its reason goes on the claim before anything is sent, a dispute too
    first = next((s for s in steps if answer_steps.BEFORE_SENDING in s and s not in action), "")
    # near its last day, where EMA's reports end before the answer was due: the answer may be in EMA already (silence.first_look)
    look = "" if "EMA first" in action else next((s for s in steps if s.startswith(silence.LOOK)), "")
    return " ".join(x for x in (look, action, first, when_not(f"{action} {first}", steps)) if x)


def page_steps(conn: sqlite3.Connection, items: list[dict], *, ledger: Any = None, today: str | None = None, trouble: Any = None):
    """(finding_id, what the lists say to do: list_line of its own page's next step) of many items, a part of them at a time: what
    explain() says of each, but their facts are gathered together, so an item costs hundredths of a second where its page alone takes half a second. The
    run keeps it (findings.page_step), so the export, Ask and the What to do box say what the page says, never a second wording of it.
    trouble(exc): told of an item whose page cannot be put together, which is passed by (the lists then say its kind of work, as before)."""
    t = S._today(today)
    ctx = S._context(conn, t)
    ctx["response"] = S.response_table(conn)
    for i in range(0, len(items), PAGE_PART):
        part = items[i:i + PAGE_PART]
        odd = S.Odd(len(part)) if trouble is not None else None
        facts = S.facts_apart(conn, part, odd=odd, today=t, context=ctx)
        for f in part:
            if odd and f["finding_id"] in odd:
                trouble(odd[f["finding_id"]])
                continue
            try:
                fx = facts[f["finding_id"]]
                action = list_line(fx["item"], _explained(conn, fx["item"], _more(conn, fx["item"], fx), ledger, today)["next_step"], today)
            except Exception as exc:        # noqa: BLE001  (the caller logs it: one item's page never costs the others theirs)
                if trouble is None:
                    raise
                trouble(exc)
                continue
            if action:
                yield f["finding_id"], action


def _explained(conn: sqlite3.Connection, f: dict, fx: dict, ledger: Any, today: str | None) -> dict:
    """explain()'s answer from the item's facts (_gather)."""
    st = _state_of(conn, fx, today)
    story = _story(conn, fx, ledger)
    verdict = _verdict(conn, fx, story, st, today)
    nxt = _next(conn, fx, story, st, verdict, today)
    if st.get("rule") == S.RESEND_UNCHANGED_RULE and not S.authorization_denial(f) and nxt.get("steps") is not None:
        # a copy of the refused claim that fixes nothing (states.resend_unchanged): the refusal's own step, and what not to do
        lead = (f"EMA's A/R of {day(st['resend_rejected'])} shows the claim sent again on {day((st.get('work') or {}).get('date'))} as Rejected. Open that "
                "rejection in EMA first, and fix what it names too before the claim goes out again." if st.get("resend_rejected") else
                f"The same claim went to {S.payer_words(f)} again and fixed nothing: do not call about it, and "
                "do not send it once more unchanged.")
        nxt["steps"] = [lead] + list(nxt["steps"] or [])
    why = _why_unpaid(conn, f)
    if why:
        from . import second_payer
        nxt = _with_payer_rule(nxt, [b for b in why if not second_payer.medicare_first(fx)], f, st)
    # the line a biller reads first and what goes behind Why (DESIGN P14): the whole sentence stays in `sentence` and
    # `action`, split at its first sentence end only, so nothing is said that the rules did not decide
    verdict["headline"], verdict["why"] = _headline(verdict.get("sentence"))
    nxt["headline"], nxt["why"] = _headline(nxt.get("action"))
    if f.get("signal") == token_drug.SIGNAL:
        st = dict(st, legal_deadline=S.row_legal(f))            # (dated by the next of its claims, never beside the last one's limit)
    return {"story": story, "verdict": verdict, "next_step": nxt, "state": {k: v for k, v in st.items() if k not in ("evidence", "trace")},
            "trace": _trace(f, st),
            "why_unpaid": why}


def _trace(f: dict, st: dict) -> dict | None:
    """What the trace checked and found on an open item (remitwatch.hindsight.summary), for the drawer's one short block:
    the run's own (findings.trace: the same on the dashboard's copy, whose EMA facts are summaries), else the live one."""
    raw = f.get("trace")
    if raw:
        try:
            got = json.loads(raw)
            if isinstance(got, dict) and got.get("text"):
                return got
        except (TypeError, ValueError) as exc:
            from . import runlog
            runlog.caught(exc, "story:trace", level="warning")      # the live trace below stands in
    return st.get("trace")


HEADLINE_WORDS = 20        # the most words of the line a biller reads first (DESIGN rule 7)


def _headline(text: Any) -> tuple[str, str]:
    """A verdict or a step as its first sentence and the rest: ("Unpaid and nobody has worked it: Humana answered CO-50
    (row 1).", "You can still appeal until Dec 31, 2027."). One sentence is all headline; nothing is cut inside one."""
    t = str(text or "").strip()
    cut = S.sentence_end(t, semicolon=False)
    head, rest = (t, "") if cut is None else (t[:cut + 1].strip(), t[cut + 1:].strip())
    if len(head.split()) > HEADLINE_WORDS:
        # DESIGN rule 7 (review d-7): a first sentence longer than the line a biller reads first is cut at its first
        # clause, a colon or a semicolon, and the rest of it leads the why; nothing is dropped and no word is changed
        # a state's own label first ("Work now:", "Overpaid:") stays with the clause after it
        m0 = re.match(r"([^:;]{1,24}):\s+", head)
        label = head[:m0.end()] if (m0 and len(m0.group(1).split()) < 3) else ""
        body = head[len(label):]
        m = re.search(r"[:;]\s+", body)
        # a clause that ends inside a bracket ("closed on Sep 6, 2026 (Aetna: 'File your ...')") is cut before the bracket, which
        # leads the rest whole: the first line read "closed on Sep 6, 2026 (Aetna."
        at = body.rfind("(", 0, m.start()) if m and body.count("(", 0, m.start()) > body.count(")", 0, m.start()) else -1
        if at > 0 and len(body[:at].split()) >= 3:
            head, rest = label + body[:at].rstrip(" ,") + ".", (body[at:] + (" " + rest if rest else "")).strip()
        elif m and len(body[:m.start()].split()) >= 3:
            after = body[m.end():]
            head, rest = label + body[:m.start()].rstrip(" ,") + ".", (after[:1].upper() + after[1:] + (" " + rest if rest else "")).strip()
    return head, rest


def _why_unpaid(conn: sqlite3.Connection, f: dict) -> list[dict]:
    """"Why <payer> does not pay <code>" (remitwatch.rarely_paid, the owner's decision 4): the store's evidence from the
    newest run and the researched rule with its source, for an item of a code its payer almost never pays. A failure
    leaves the rest of the panel as it is, and the log says so."""
    try:
        from . import rarely_paid
        return rarely_paid.why(conn, f)
    except Exception as exc:        # noqa: BLE001  (logged; the item's story, verdict and next step still show)
        from .runlog import caught
        caught(exc, "story.why_unpaid")
        return []


# the routes whose work a never-payable rule changes: an appeal, a correction, a call, a decision, a rate request, and a
# denial only EMA saw whose EOB comes first (remitwatch.rarely_paid.LEAD_ROUTES, the one list)
from .rarely_paid import LEAD_ROUTES as PAYER_RULE_ROUTES  # noqa: E402


def _not_pursued(item: dict) -> str | None:
    """What the owner's rule for a code from every payer left out of a claim's item that holds other lines too (evidence
    'not_pursued', remitwatch.detect): one sentence for the story's notes, so the item's amount reconciles with its claim."""
    raw = item.get("evidence")
    try:
        ev = raw if isinstance(raw, dict) else json.loads(raw or "{}")
    except (TypeError, ValueError):
        return None
    left = ev.get("not_pursued") if isinstance(ev, dict) else None
    if not isinstance(left, dict) or not left.get("codes"):
        return None
    codes = ", ".join(str(c) for c in left["codes"])
    return (f"Code {codes} ({usd(left.get('cents'))}) is left out of this item's amount: it is not pursued from any payer, the "
            "owner's rule. The item stays listed for its other lines.")


def _with_payer_rule(nxt: dict, blocks: list[dict], f: dict, st: dict) -> dict:
    """The next step with the payer's researched rule in it. A rule no note can change (never payable) is said first and
    plainly on an item still to work: check what the rule allows, else the owner accepts the pattern on the write-off
    policy page (Accept this pattern; the item stays on Work now until then) or a person lets it go with the reason. Its
    appeal is not offered: appeal_ok is false (so no bulk send takes it) and the panel has no packet or fax button; the
    step keeps the old action in words, for what the rule still allows. Otherwise what the note or the claim must show is
    a step. The state and the deadline are not changed here."""
    from .rarely_paid import never_payable_lead
    out = dict(nxt)
    steps = list(out.get("steps") or [])
    buttons = list(out.get("buttons") or [])
    working = st.get("work_state") == "work_now" and out.get("route") in PAYER_RULE_ROUTES
    lead = never_payable_lead(None, f, blocks)
    if lead and working:
        src = (lead.get("sources") or [{}])[0]
        cite = f" ({src.get('title')})" if src.get("title") else ""
        was = out.get("action") or ""
        # the owner can accept only a pattern the owner's table lists (an analysis with EMA's reports on file makes it):
        # otherwise the step names no button and no page that does not offer it
        listed = bool(lead.get("in_table"))
        out["action"] = _clean(f"Not payable under {_poss(lead['payer'])} published rule{cite}: it does not pay {lead['code']} "
                               "here, and no note changes that. Check what the rule still allows; if nothing, "
                               + ("the owner accepts the pattern on the write-off policy page or a person lets it go with the reason."
                                  if listed else "a person lets it go with the reason."))
        wait = ("Until the owner accepts the pattern it stays on Work now: Accept this pattern takes every such item off at the "
                "next run, and they stay counted on the write-off policy page." if listed else
                "It stays on Work now. The write-off policy page lists such patterns once an analysis runs with EMA's reports on "
                "file; until then only a person can let it go, with the reason.")
        add = [s for s in [lead.get("what_to_show"), wait,
                           ("Only if the check finds what the rule allows: " + was) if was else None] if s]
        steps = add + steps
        if lead.get("in_table") and "accept_pattern" not in buttons:
            buttons.append("accept_pattern")            # the owner's table lists the pattern (the run made it)
        # no appeal for what no note changes (the research calls appealing a "do not report" pair a recoupment risk): no
        # packet or fax button, and appeal_ok false with the reason, so neither the panel nor a bulk send offers one
        buttons = [b for b in buttons if b not in ("build_packet", "fax_payer")]
        out["appeal_ok"], out["appeal_block"] = False, "never_payable"
        out["pattern"] = lead["pattern"] if lead.get("in_table") else out.get("pattern")
        out["payer_rule"] = "never_payable"
    else:
        from .rarely_paid import same_rule
        for b in same_rule([b for b in blocks if b.get("researched_verdict") and b.get("what_to_show")]):
            src = (b.get("sources") or [{}])[0]
            cite = f" ({src.get('title')}, {src.get('date')})" if src.get("title") else ""
            if out.get("route") == "bill_patient" and (b.get("verdict") == "never_payable" or not out.get("ask_first")):
                continue        # nothing goes to this payer: what it needs to pay, or never pays, is no step of a bill to the patient
            if b.get("verdict") == "never_payable":
                steps.insert(0, f"{_poss(b['payer'])} published rule{cite} does not pay {b['code']} here: {b['what_to_show']}")
            elif b.get("verdict") == "unclear" and b.get("condition"):
                steps.insert(0, f"{_poss(b['payer'])} rule for {b['code']}{cite}: {b['condition']}")
            else:
                steps.insert(0, f"What {b['payer']} needs to pay {b['code']}{cite}: {b['what_to_show']}")
        out["payer_rule"] = next((b.get("verdict") for b in blocks if b.get("researched_verdict")), None)
    out["steps"] = [_clean(s) for s in steps if s]
    out["buttons"] = [b for b in buttons if b in BUTTONS]
    out["instructions"] = _instructions(f, {}, out.get("action") or "", out["steps"], out.get("needs") or [], out.get("deadline"),
                                        out.get("basis"))
    return out
