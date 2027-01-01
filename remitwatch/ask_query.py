"""Ask's open door: read-only queries over the store, as Claude reads a copy of it in development (the owner's decision of
7 Dec 2026: "anything you can do, Ask should really be able to do; any data you have access to, Ask should have access to").

Two tools: schema (the tables and columns Ask may read, with what each table holds) and query (one SQLite SELECT, run on a
connection that cannot write, under SQLite's own authorizer). What a query may read is what the person asking may see on
the pages:
- the analytic tables only (the 835s, EMA's reports and ledger, the 837s, the items and their history, rates, the insurer
  map, Results, the self-audit, the Providers tab's tables); never meta, file names, uploads, fax or packet documents, or
  internal tables;
- patients' names and ids only where the site shows them (REMITWATCH_SHOW_PHI, as the Worklist does);
- the clinicians' columns and the Providers tab's tables for everyone signed in: Ask is not locked to the owner (the
  owner's decision of 7 Dec 2026), though the Providers tab itself still opens with the owner's password.
Joins are written with ON: SQLite builds the columns of a join with USING or NATURAL without a word to the authorizer, so a
query that holds either word, alone or as part of another, is refused before it runs (_UNSEEN_JOIN). And it names no database
for a table no column is read from (SELECT count(*) FROM meta), as for a WITH table of the query's own: those two are told apart by name (_hidden_tables).
A query runs at most QUERY_SECONDS; at most QUERY_ROWS rows go back to the model (a document's query block writes up to
api_chat.MAX_ROWS into the file, and the model sees only the count). Nothing a query returns is logged: the event log keeps
counts and time. A figure worked out here is the model's own arithmetic, not a dashboard figure: the instructions have it
say so, and use the page tools where a page has the figure."""
from __future__ import annotations

import re
import sqlite3
import threading
import time
from typing import Any

from .api_chat import ToolError, _api

QUERY_SECONDS = 20
QUERY_ROWS = 200
CELL_CHARS = 300
# the largest text or blob one value of a query may hold (SQLite's own limit is about a billion bytes, and one expression
# holds its input and its output at once): past it SQLite says "string or blob too big", which the query is told
VALUE_BYTES = 5_000_000

# what each readable table holds (main: the store; ledger: EMA's Production ledger, on the server only). A table not here
# cannot be read, whatever a query names.
TABLES = {
    "claims": "One row per claim answer in an 835 (a payer's answer to one claim): claim_key, transaction_key, payer_name, "
              "claim_status_code (1, 2, 3: answered as the first, second or third insurer; 19, 20, 21: the same, and sent on to "
              "the next one; 4: denied; 22: a reversal), charge_cents, paid_cents, patient_responsibility_cents, payment_date, "
              "the patient (name columns only where the site shows names) and the rendering clinician "
              "(rendering_provider_name). Copies are among them: in a total, join transactions and keep superseded = 0.",
    "lines": "One row per service line a payer answered in an 835: line_key, claim_key, transaction_key, procedure_code, "
             "modifiers, paid_units, charge_cents, allowed_cents (empty where the payer gives none), paid_cents, service_date, "
             "payment_date, payer_name. Copies are among them: in a total, join transactions and keep superseded = 0.",
    "adjustments": "The payer's adjustments (CAS) per claim or line: group_code (CO, PR, OA, PI), reason_code (the CARC), "
                   "amount_cents; line_key for a line's, claim_key for a claim's.",
    "remarks": "Remark codes (RARC) per claim or line.",
    "transactions": "One row per 835 payment (check or EFT): transaction_key, payer_name, payment_date, payment_amount_cents. "
                    "superseded 1: a copy or an older version of a payment that is also on file. Keep superseded = 0 in every "
                    "total over transactions, claims, lines, adjustments, remarks or plb, or that money counts twice.",
    "plb": "Provider-level adjustments per payment: takebacks, fees withheld, interest (reason code and amount).",
    "findings": "One row per worklist item: finding_id, signal (the finding type), category, payer_group, "
                "procedure_code, shortfall_cents (dollars at stake), expected_value_cents (likely money back), work_state "
                "(work_now, waiting, done, accepted, expired, cant_check), status, state_rule, appeal_deadline (act by), "
                "legal_deadline (the payer's last day; on some items another request's: a corrected claim's limit, later than "
                "the window to appeal), closes_on (the last day of any window), late_kind and late_until (past the item's own "
                "last day: what can still go, corrected, appeal or reopening, and until when; late_kind with no late_until: past the usual limit, "
                "which nobody has confirmed for this payer, so it goes now and no day is known), longer_kind and longer_until (with "
                "work_state expired: a longer window of the payer's that may still cover it once a person checks, and until when; an "
                "item is one of these only while that day is not past), service_date, payment_date, "
                "service_family, stale (1: no longer listed), actionable (the kind of answer it takes; ask_second: the second payer has the "
                "claim already, so it is asked for its answer, never sent the claim). What to do on one item is the item tool's to say. "
                "The owner's line is the signals in detect.OWNER_WORK_SIGNALS.",
    "finding_events": "Each item's history: finding_id, at, kind, from_status, to_status, actor (the staff member), note.",
    "finding_heirs": "Item ids carried to new ids by a later analysis (old_id, new_id).",
    "item_decisions": "Every automatic change to an item: rule, rule version, before and after.",
    "item_reports": "What people reported on items (already worked, paid...).",
    "hide_rules": "Reasons hidden for a payer by a person.",
    "alerts": "Payer pattern alerts and self-check alerts: kind, severity, payer_group, rates, lines, dollars, status.",
    "ema_ar": "EMA's A/R report: open balances by claim and party, payer group, aging date, claim status, what the billing "
              "note was read as (note_kind, note_date, note_said).",
    "ema_ar_items": "A/R rows matched to items.",
    "ema_rows": "EMA's weekly exports' rows (charges, payments, adjustments by claim and line).",
    "ema_lines": "EMA's charge lines from the Production report, with their balances.",
    "ema_line_payments": "Payments posted to EMA's charge lines.",
    "ema_line_reasons": "Adjustment reasons posted to EMA's charge lines.",
    "ema_patient_side": "The patient's own postings in the Production report (no claim link) of a day and code that no single "
                        "charge line takes: claim_lines 0 (EMA holds the service on the patient's side only) or 2 and more "
                        "(several claims share it); charges, pat_paid, pat_adj in cents; person is a keyed id, not a name.",
    "ema_checks": "Insurance checks EMA posted, matched to 835 payments.",
    "ema_claim_links": "835 claims matched to EMA claims.",
    "ema_link_map": "835 lines matched to EMA lines.",
    "ema_months": "The Production ledger's monthly summaries: charges, insurance paid, patient paid, contractual, "
                  "write-offs (server only; empty where the Production report is not read).",
    "ema_note_readings": "What each A/R billing note was read as (fixed facts; the note's text is not kept).",
    "claims_837": "Claims the practice sent (837): send date, payer, billing and rendering clinician, place of service, "
                  "service facility (the office), diagnoses (the claim's ICD-10 codes in its order, no dots: 'C44311,L570').",
    "lines_837": "The lines of the claims sent: code, modifiers, units, charge, date of service, diagnosis_pointers (which of "
                 "the claim's diagnoses the line was billed for: '2,1' is its second, then its first).",
    "exposure": "Lines billed by payer, clinician, code and period (the denominators of the per-100 rates).",
    "exposure_daily": "Lines billed per day.",
    "fee_table": "The practice's own fee (charge) per code.",
    "payer_rates": "Each payer group's usual allowed amount per code, as the rules read it.",
    "rate_points": "The rate observations behind payer_rates.",
    # the insurer map (insurer_map.py), which the server's analysis makes: no column of it names or points at a patient
    "imap_plans": "The insurer map, one row per plan as the Insurers page names it: plan_id, insurer, lob, ptype, name, negotiable, "
                  "payer_names (JSON: the names on its remittances), list_id (its price list), patients. fold is not '' where the row "
                  "is several small plans together (folded: how many): no plan with fewer than 11 patients has a row or a name of "
                  "its own. plan_key joins plan_names, the practice's own names, which the pages show first.",
    "imap_uses": "Every line on file once, by plan_id ('': plans too small to name) and use: full (paid at its full price, the only "
                 "ones a price is read on), special (a reduced share), patient, nothing (denied or nothing paid), second (as second "
                 "insurer), reversal, replaced and others. lines and paid_cents are of all time; the year_ columns are of the "
                 "months the Insurers page shows.",
    "imap_lists": "The price lists plans share: list_id, name, plans (how many are on it).",
    "imap_list_prices": "A price list's own price: list_id, year (of service), code, part, place, price_cents, on share of its lines.",
    "imap_cells": "What each plan pays for each code: plan_id, code, part ('' the whole service, 26, TC), place (office, facility, "
                  "center), clinician (physician, pa_np, any, unnamed; a payment that names nobody but was allowed the physicians' or "
                  "the PA's price stands with them: its lines.rendering_provider_npi is empty). price_cents is the price for one unit in "
                  "price_year, read on price_lines payments with price_share of them at it. price_from: plan (its own 20 payments or more), "
                  "list (those of every plan on its price list: the plan's own are its imap_lines with priced = 1, and can be few or "
                  "none), few (5 to 19: no one price where price_share is under 0.6), differ (several amounts) and none (fewer than 5 "
                  "payments at full price for one unit; year_lines can still be higher). last_cents: the year before, read the same way. "
                  "medicare_cents: Medicare's fee, or what Medicare paid where medicare_from is 'paid'. few_patients 1: fewer than 11 "
                  "patients. The year_ columns are of the months the page shows; year_older_cents is the part of "
                  "year_allowed_cents allowed for services of a year before price_year. moved_month: the price moved inside price_year, and "
                  "price_cents, price_lines and price_share are of the payments since that month (before it moved_from_cents; "
                  "year_moved_cents: what the services of year_allowed_cents before it come to at the price since, less what they were "
                  "allowed). medicare_years: Medicare's fee by "
                  "year (JSON).",
    "imap_lines": "The payments behind imap_cells: cell_id, line_key (join lines for the day, charge, allowed and paid), year (of "
                  "service), day (of service), units, charge_cents (the line's), per_cents (allowed for one unit), priced (1: a price is read "
                  "on it), beside (1: a procedure done beside another one that day), npi, office_id. Only lines of the "
                  "last 24 months that a price is read on or that make the page's months: count every payment in lines.",
    "imap_offices": "The offices of imap_lines: office_id, name, state.",
    "imap_items": "The underpaid items by plan: finding_id, plan_id (empty for a contract question, which is its price list's), "
                  "list_id, code, signal.",
    "imap_moves": "Prices that moved, by cell_id (imap_cells), in the price's year of service or the one before: month (the first of service at the price "
                  "since), before_cents, now_cents, lines_before and lines_now (the plan's own payments at full price on each side, without second "
                  "procedures of the day at about half), year_cents (what a year of these services comes to at the price since, less what it does at the "
                  "one before), inside (1: inside a year of service; 0: from one year to the next), list_month (the month its price list's own price moved "
                  "so, where the plan went with it; empty where only its own payments tell the change). The page of price changes and the alerts tell only "
                  "those of the map's own 12 months, and two of one price in one month as one. Why a price moved is not on file.",
    "imap_new_plans": "Plans whose first payment is of the last three months: plan_id, first_month, insurer_new, and was_plan_id with was_patients: the "
                      "plan of the same insurer that so many of its patients were on before.",
    "imap_signs": "Clinicians a plan may not have set up, by plan_id and who (a provider number, provider_roster.provider_id, or unattributed): kind "
                  "(refused, or share: patients pay 40% or more), state (now, some, untold, settled, old), lines, charge_cents, answered (put "
                  "right later), elsewhere (another insurer paid them since), unpaid_cents (what the rest were charged), worth_cents (what they would be allowed), first_month, last_month, "
                  "before_n, between_n and since_n (visits paid in full), few_patients. Only the plan can say whether a clinician is on its list.",
    "imap_sign_lines": "The services behind imap_signs: sign_id, line_key (claims.claim_key where the claim was refused whole), newest (count the rows "
                       "where it is line_key: the others are older refusals of the same service), code, reason, said, charge_cents, worth_cents, answered, "
                       "elsewhere.",
    "imap_signs_left": "Refusals that speak of a clinician and are no sign, by why, with lines and charge_cents.",
    "imap_center": "The surgery center's own bills from EMA's Production report, by year (of service), payer_id and code: lines, units, operations, "
                   "charge_cents, allowed_cents, price_cents (for one unit), price_from, price_lines, fee_cents (Medicare's fee for a surgery "
                   "center), against_cents (the fee, or the center's own charge where that is lower: at_charge 1), gain_cents. Its "
                   "remittances do not come to RemitWatch: its lines are not in lines or claims.",
    "imap_center_payers": "The insurers of imap_center, by year and payer_id: name, kind, patients, operations. fold is not '' where a row is several "
                          "small insurers together (folded: how many).",
    "imap_center_open": "What EMA shows open on the surgery center's bills, by year, payer_id ('': insurers too small to name) and EMA's status: lines, "
                        "cents, and of it new_cents (up to 90 days old), year_cents (up to a year) and old_cents. Why it is open is not on file.",
    "imap_center_uses": "Every line of the surgery center's bills once, by year and use: lines, paid_cents, open_cents, credit_cents and patient_cents "
                        "(of open_cents, at most this much may be paid by patients already).",
    "plan_names": "The practice's own names for plans, by plan_key (imap_plans): name, named_by, named_at. The pages show them first.",
    "contract_schedules": "The practice's contracts with insurers: contract_id, name, insurer, lob, scope (plan, list or insurer: whom it is for), scope_name, "
                          "kind (fees, or percent of Medicare's fee), starts, ends ('': no last day), terms (JSON), saved_by, saved_at. used_at null: a "
                          "draft no page compares with; removed_at not null: taken away. How payments compare with one is worked out by the "
                          "insurers tool (view contracts, or against contract), not kept here.",
    "contract_fees": "The fees of a contract, for one unit: contract_id, code, part ('' the whole service, 26, TC), place ('': the same everywhere), cents.",
    "progress_snapshots": "Items and dollars by category and status after each analysis run.",
    "results_items": "The Results tab's per-item figures (money back, how, when).",
    "results_money": "The Results tab's money records.",
    "results_snapshots": "The Results tab's figures as of each run.",
    "selfcheck_audits": "Each weekly self-audit: at, today, why, summary (JSON; two whose json_extract(summary, '$.audit_version') "
                       "differ are not counted by the same rules).",
    "selfcheck_audit_items": "The self-audit's lines by list (key, category, payer_group, month, cents): gap (no item), listed, held (decided), "
                             "unseen (cannot be judged until newer files come), past_window, wasted.",
    "selfcheck_money": "The money checks' results.",
    "every_dollar_lines": "Results' panel 'Every dollar on your remittances': each service nobody is working, as of the last check (server "
                          "only). part (what happened to it: refused, short, no_answer and so on), payer_group, reason (the payer's code, or "
                          "how the claim was sent), deadline (inside, past, unknown; none: paid already, it has to be posted), facility (1: the "
                          "surgery center's own claim, counted apart on the page), last_day, bill (the claim's id), svc (date of service), code, "
                          "cents (billed), value_cents (at the payer's usual price; empty: none on file), ema (its state in EMA). The page's "
                          "headline counts deadline inside, unknown and none, with facility 0.",
    "every_dollar_weeks": "The same check week by week: week, today (the day checked), figures (JSON: nobody, listed and others, each a list: "
                          "services, cents billed, cents at the usual price, services with no usual price, their charges).",
    "claim_verdicts": "What the last analysis decided on every claim no payer answered: claim, bill, verdict (listed, waiting, unseen, "
                      "answered, cancelled and so on), why (in words), payer_group, sent, due (the day an answer is due by), billed_cents, "
                      "paid_cents, services (JSON, when it is about some of the claim's alone), finding_id.",
    "selfcheck_track": "The track record of the self-checks.",
    "spot_checks": "The Results tab's daily spot checks and their answers.",
    "detection_runs": "Each analysis run: when, rules version, counts.",
    "line_handling": "How each 835 line was handled by the rules.",
    "line_links": "835 lines linked to each other (reversals, corrected claims).",
    "ledger_taken": "Takebacks the ledger matched.",
    "ledger_reversed": "Reversals the ledger matched to the payments they took back (cents and day, by 835 line; back_cents and back_on: "
                       "what the payer sent again of it, and by which day).",
    "ledger_returned": "Entries of plb read on a claim (plb_id, claim_id, returned_cents, returned_on, reason_code). settled = 1: the entry "
                       "names no claim, and its amount is to the cent this claim's: money given back, or (returned_cents below zero) a "
                       "balance withheld. came_cents: what of an entry reached the practice where that is less than it says (0: it moved no "
                       "money); refund_cents: what of it is a refund the practice sent.",
    "swing_moves": "Items moved by a release's re-check (the big-change banner).",
    "payer_fax": "Payers' confirmed fax numbers and who confirmed them.",
    "note_lessons": "What visit-note reviews found missing, by code.",
    "hindsight_listed": "Items the self-audit's hindsight check listed.",
    "hindsight_misses": "Money the hindsight check found with no item.",
    "archive_findings": "Old items moved to the cold archive.",
    "providers": "The rendering clinicians on the remittances.",
    "provider_roster": "The Providers tab's clinicians: name, role, tier.",
    "provider_days": "Each clinician's clinic days: patients, visits, new visits, biopsies, allowed (Providers tab).",
    "provider_services": "Each clinician's services by month and code: items, units, charges, allowed, paid.",
    "provider_payers": "Each clinician's encounters and money by month and payer kind.",
    "provider_panels": "Each clinician's patient panel by month.",
    "provider_recall": "Skin cancer patients not seen since, by clinician.",
    "provider_cohorts": "New patients by clinician and month, and their return visits.",
    "provider_tiers": "Clinicians' rate tiers (physician, PA or NP).",
    "provider_ema_days": "Clinic days from EMA's charge exports (the newest weeks).",
    "provider_ema_lag": "How long EMA's charge exports take to show a day.",
}
LEDGER_TABLES = {
    "postings": "EMA's Production report, every posting (server only): posted (date), svc (date of service), cpt, units, "
                "link (EMA's claim), charges, ins_charges, ins_paid, pat_paid, contractual, noncontractual, pat_adj, "
                "allowed (all in cents), payer, plan, primary_payer, secondary_payer, kind, status, action (ids into "
                "ledger.names), person (a keyed id, not a name).",
    "names": "The ledger's names by id: payers, plans, kinds, statuses and actions.",
}
# patients' names and ids: readable only where the site shows names (REMITWATCH_SHOW_PHI), as the pages show them: names,
# member and record numbers, authorization and referral numbers, a takeback's reference (a Medicare one can carry the
# patient's Medicare number); free text people typed too, which can hold a name
PHI_COLUMNS = {
    "claims": {"patient_last", "patient_first", "patient_middle", "patient_id", "insured_last", "insured_first",
               "insured_id", "corrected_patient_last", "corrected_patient_first", "member_id_ref", "medical_record_number",
               "authorization_number", "prior_authorization", "group_number"},
    "ema_rows": {"patient_id", "policy_number", "auth_number", "group_number", "batch_name"},
    # the patient's name the 837s and EMA's A/R report keep since 7 Dec 2026, the member ID a claim was billed under, the
    # claim's authorization number (REF*G1) and its referral number (REF*9F, kept since the 837 reader's version 7), its
    # group's number and name (SBR03, SBR04), and the A/R's initials
    "claims_837": {"patient_last", "patient_first", "patient_middle", "subscriber_id", "prior_auth", "referral", "sbr_group_number",
                   "sbr_group_name"},
    "ema_ar": {"patient_name", "initials"},
    "plb": {"reference"},
    # an item's evidence: a vendor fee's (FEE_SKIM) copies the provider-level adjustment's reference whole, and a Medicare one can
    # carry the patient's Medicare number and name (plb.reference above). A takeback's keeps only the words that name a claim
    # (and what a person typed is kept more than once: an item let go, done or sent says it again in its state's sentence,
    # the decision log, a report's record and a spot check keep that sentence, and a change's Undo the note before it; the first line of
    # an item's page, kept beside it, can say that sentence too)
    "findings": {"notes", "evidence", "state_basis", "page_step"},
    "item_decisions": {"evidence"},
    "finding_events": {"note", "undo"},
    "item_reports": {"note", "state_before"},
    "spot_checks": {"note", "basis"},
    "hide_rules": {"note"},
    # what a person typed beside a contract of the practice's (contracts.py): the page of the contract shows it, to the owner alone
    "contract_schedules": {"note"},
}
# never readable, whatever the site shows: what no page ever shows. A remittance's free-form references (other_refs) can
# hold another subscriber's id or a Social Security number (api.CLAIM_PUBLIC_COLS keeps them on the server); the
# practice's and the payers' bank accounts and tax id on a payment (payee_id is the tax id when a payer sends it so), and
# the practice's receiver numbers (isa_receiver and gs_receiver hold its tax id when the payer addresses it so, ISA07 30;
# receiver_id is its number with the payer or clearinghouse); the practice's tax id where payers also write it: a
# provider-level adjustment's provider identifier (PLB01, plb.provider_id) and a rendering provider named by its tax id
# (NM1*82 with qualifier FI, claims.rendering_provider_id; the NPI stays readable in rendering_provider_npi); and the names
# of the files read, which people choose
NEVER_COLUMNS = {
    "claims": {"other_refs", "rendering_provider_id"},
    "plb": {"provider_id"},
    "lines": {"other_refs"},
    "transactions": {"payer_bank_routing", "payer_account", "payee_bank_routing", "payee_account", "payee_tin", "payee_other_ids",
                     "payer_other_ids", "payee_id", "source_name", "isa_receiver", "gs_receiver", "receiver_id"},
    "ema_rows": {"source_name"},
    "claims_837": {"source_name"},
    "line_links": {"ema_source"},
    "line_handling": {"ema_source"},
    "contract_schedules": {"source"},       # the name of the file its fees were read from
}
# the tables a remittance's own rows are in: a payment that came twice is in each of them twice (transactions.superseded)
REMITTED = frozenset(("claims", "lines", "adjustments", "remarks", "plb", "transactions"))
# of them, those the dashboard's copy holds of the items' claims alone (cloud.SERVING_TABLES)
ITEMS_ONLY = frozenset(("claims", "lines", "adjustments", "remarks"))
DENIED_FUNCTIONS = {"load_extension", "readfile", "writefile", "edit", "fts3_tokenizer", "sqlite_offset"}


class _Policy:
    def __init__(self, show_phi: bool, ledger: bool):
        self.show_phi, self.ledger = show_phi, ledger
        self.hidden: frozenset[str] = frozenset()       # the real tables that may not be read, in lower case (_connect)
        self.refused: list[str] = []
        self.read: set[tuple[str, str]] = set()         # each table the query reads, with each column of it it reads

    def table_ok(self, db: str | None, table: str) -> bool:
        if db == "ledger":
            return self.ledger and table in LEDGER_TABLES
        return table in TABLES

    def column_ok(self, table: str, col: str) -> bool:
        if col in NEVER_COLUMNS.get(table, ()):
            return False
        return self.show_phi or col not in PHI_COLUMNS.get(table, ())

    def authorizer(self, action: int, a1: Any, a2: Any, db: Any, _src: Any) -> int:
        if action == sqlite3.SQLITE_SELECT or action == getattr(sqlite3, "SQLITE_RECURSIVE", -1):
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_READ:
            table, col = str(a1 or ""), str(a2 or "")
            self.read.add((table.lower(), col.lower()))
            if db in (None, "", "temp"):
                # a WITH table of the query's own, or a real table no column is read from, by the name the query writes: SQLite
                # names the database (main, ledger) with every column it reads
                if table.lower() in self.hidden or table.lower().startswith(("sqlite_", "pragma_")):
                    self.refused.append(f"table {table}")
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK
            if not self.table_ok(db, table):
                self.refused.append(f"table {table}")
                return sqlite3.SQLITE_DENY
            if col and db != "ledger" and not self.column_ok(table, col):
                self.refused.append(f"column {table}.{col}")
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_FUNCTION:
            if str(a2 or "").lower() in DENIED_FUNCTIONS:
                self.refused.append(f"function {a2}")
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        self.refused.append("a statement that is not a SELECT")
        return sqlite3.SQLITE_DENY


def _policy(ctx: dict) -> _Policy:
    # everyone signed in reads the same (the owner's decision of 7 Dec 2026: Ask is not locked to the owner); patients'
    # names and ids only where the site shows them
    return _Policy(show_phi=bool(getattr(_api(), "SHOW_PHI", False)), ledger=False)


def _hidden_tables(conn: sqlite3.Connection, policy: _Policy) -> frozenset[str]:
    """The names of the store's and the ledger's own tables that may not be read, in lower case. A name that both have is the
    store's, as SQLite takes it where a query names no database."""
    ok = {}
    for db in ("ledger", "main") if policy.ledger else ("main",):
        ok |= {t.lower(): policy.table_ok(db, t) for (t,) in conn.execute(f"SELECT name FROM {db}.sqlite_master WHERE type IN ('table', 'view')")}
    return frozenset(t for t, readable in ok.items() if not readable)


def _connect(policy: _Policy) -> sqlite3.Connection:
    """The store, read-only, with the ledger attached where this host keeps one, and the policy installed."""
    a = _api()
    conn = a.db()
    conn.row_factory = None
    conn.execute("PRAGMA query_only = ON")
    try:
        import os

        from . import ema_ledger, runtime
        if not runtime.serverless():
            path = ema_ledger.ledger_path(getattr(a, "DB_PATH", "") or "")
            if path and os.path.exists(path):
                conn.execute("ATTACH DATABASE ? AS ledger", (path,))
                policy.ledger = True
    except sqlite3.Error as exc:
        from . import runlog
        runlog.caught(exc, "ask.attach_ledger", level="warning")
    try:
        conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, VALUE_BYTES)
    except (AttributeError, sqlite3.Error) as exc:       # a Python without setlimit (before 3.11): the clock still holds
        from . import runlog
        runlog.caught(exc, "ask.value_limit", level="warning")
    policy.hidden = _hidden_tables(conn, policy)
    conn.set_authorizer(policy.authorizer)
    return conn


def _cell(v: Any) -> Any:
    if isinstance(v, (bytes, bytearray, memoryview)):
        return "<binary>"
    if isinstance(v, str) and len(v) > CELL_CHARS:
        return v[:CELL_CHARS] + "..."
    return v


_ONE_SELECT = re.compile(r"^\s*(WITH|SELECT)\b", re.I)
# what is no SQL word in a query: strings, quoted names and comments, as SQLite reads them (a doubled quote closes one and opens the next, which
# comes to the same; a comment that is never closed runs to the end)
_QUOTED = re.compile(r"""'[^']*'|"[^"]*"|`[^`]*`|\[[^\]]*\]|--[^\n]*|/\*.*?(?:\*/|\Z)""", re.S)
# (the letters, whatever stands beside them: the servers' SQLite reads 0x1NATURAL as a number and the word)
_UNSEEN_JOIN = re.compile(r"USING|NATURAL", re.I)


def _interrupt(conn: sqlite3.Connection) -> None:
    """Stop a query at its time (a timer's thread): a query that finished just then has closed its connection."""
    try:
        conn.interrupt()
    except sqlite3.ProgrammingError as exc:
        from . import runlog
        runlog.caught(exc, "ask.query_timer", level="warning")


def _beside(conn: sqlite3.Connection, read: set[tuple[str, str]]) -> dict:
    """What stands beside a query's rows, by the tables it reads: the copies of remittances it leaves in, and on the serverless site that
    its copy of the store holds only the items' claims. (What a query makes of its rows is not read: a list of one claim's answers is right
    with the copies in it, and a total is not.)"""
    out, tables = {}, {table for table, _col in read}
    if tables & REMITTED and ("transactions", "superseded") not in read:
        n, cents = conn.execute("SELECT COUNT(*), COALESCE(SUM(payment_amount_cents), 0) FROM transactions WHERE superseded = 1").fetchone()
        if n:
            out["copies"] = (f"Copies or older versions of a payment also on file: {n:,}, of ${cents / 100:,.2f} in all. This query does not leave "
                             "them out, so a total of it can count money twice. For a total, join transactions ON transaction_key and keep "
                             "transactions.superseded = 0. (Lines reached through imap_lines are never copies.)")
    if ("imap_cells", "price_lines") in read:
        out["price_lines"] = ("Where price_from is 'list', price_lines are the payments of every plan on the price list over that whole year of "
                              "visits, never this plan's own nor these months': do not give them as the plan's. The insurers tool and its "
                              "blocks say what each price rests on.")
    from . import runtime
    if tables & ITEMS_ONLY and runtime.serverless():
        out["part_of_the_store"] = ("This site holds only the claims behind the items, so a total over claims, lines, adjustments or remarks is not "
                                    "the practice's. transactions holds every payment. The practice's server site has every line.")
    return out


def run_sql(sql: Any, ctx: dict, limit: int = QUERY_ROWS) -> dict:
    """One read-only query under the policy: {columns, rows, more, beside (_beside)}. A refusal or an error is a ToolError in words."""
    text = str(sql or "").strip().rstrip(";").strip()
    if not text or len(text) > 8000:
        raise ToolError("Send one SELECT query, under 8,000 characters.")
    if not _ONE_SELECT.match(text):
        raise ToolError("Only a SELECT (or WITH ... SELECT) query can run: Ask reads, it never changes anything.")
    if _UNSEEN_JOIN.search(_QUOTED.sub(" ", text)):
        raise ToolError("USING and NATURAL are not taken here, nor a name that holds either word. Write the join with ON: "
                        "JOIN lines ON lines.claim_key = claims.claim_key.")
    policy = _policy(ctx)
    conn = _connect(policy)
    # the query's time: QUERY_SECONDS, or what the question has left (api_chat.answer's deadline). A timer interrupts SQLite
    # however long one step takes; the progress handler checks the clock too, every 1,000 steps
    seconds = QUERY_SECONDS
    if isinstance(ctx, dict) and isinstance(ctx.get("deadline"), (int, float)):
        seconds = max(1.0, min(seconds, ctx["deadline"] - time.monotonic()))
    deadline = time.monotonic() + seconds
    conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 1000)
    timer = threading.Timer(seconds, _interrupt, (conn,))
    timer.daemon = True
    timer.start()
    try:
        cur = conn.execute(text)
        cols = [d[0] for d in cur.description or []]
        rows = cur.fetchmany(limit + 1)
        beside = _beside(conn, set(policy.read))
    except (ValueError, UnicodeError):          # text SQLite cannot be handed (a lone surrogate): said, never a failed question
        raise ToolError("The query holds a character that is not text SQLite can read: write it again in plain letters.") from None
    except sqlite3.DatabaseError as exc:
        if policy.refused:
            what = "; ".join(dict.fromkeys(policy.refused))
            hint = (" Patients' names and ids are shown on this site only where it shows names on its pages." if not policy.show_phi
                    and any(w.split()[-1].split(".")[-1] in {c for s in PHI_COLUMNS.values() for c in s} for w in policy.refused)
                    else " Use the schema tool for what can be read.")
            raise ToolError(f"Not readable here: {what}.{hint}") from None
        msg = str(exc)
        if "interrupted" in msg.lower():
            n = f"{seconds:.1f}".rstrip("0").rstrip(".")
            raise ToolError(f"The query ran past its {n} second{'' if n == '1' else 's'}: narrow it (a date range, a payer, "
                            "a GROUP BY).") from None
        # SQLite's own message names a table, a column or the syntax: it holds no value from the store
        raise ToolError(f"The query did not run: {msg[:300]}") from None
    finally:
        timer.cancel()
        conn.close()
    more = len(rows) > limit
    return {"columns": cols, "rows": [[_cell(v) for v in r] for r in rows[:limit]], "more": more, "beside": beside}


def tool_schema(args: dict, ctx: dict) -> dict:
    policy = _policy(ctx)
    conn = _connect(policy)
    conn.set_authorizer(None)
    try:
        out = []
        want = str(args.get("table") or "").strip().lower()
        have = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        ledger_have = set()
        if policy.ledger:
            ledger_have = {r[0] for r in conn.execute("SELECT name FROM ledger.sqlite_master WHERE type='table'")}
        for db, names, words in (("main", have, TABLES), ("ledger", ledger_have, LEDGER_TABLES)):
            for t in sorted(names):
                if not policy.table_ok(db, t) or (want and want != t):
                    continue
                cols = [r[1] for r in conn.execute(f"PRAGMA {db}.table_info({t})")]
                cols = [c for c in cols if db == "ledger" or policy.column_ok(t, c)]
                out.append({"table": t if db == "main" else f"ledger.{t}", "holds": words[t], "columns": cols})
    finally:
        conn.close()
    if want and not out:
        raise ToolError("No readable table by that name; call schema with no table for the list.")
    note = []
    if not policy.ledger:
        note.append("EMA's Production ledger (ledger.postings) is not read on this site.")
    if not policy.show_phi:
        note.append("Patients' names and ids are not shown on this site.")
    return {"tables": out, "money": "Every *_cents column is in cents: divide by 100 for dollars.",
            "dates": "Dates are text, YYYY-MM-DD; group by substr(date, 1, 7) for months.", "notes": note}


def tool_query(args: dict, ctx: dict) -> dict:
    res = run_sql(args.get("sql"), ctx)
    res |= res.pop("beside")
    res["shown"] = len(res["rows"])
    if res["more"]:
        res["note"] = (f"Only the first {QUERY_ROWS} rows came back: aggregate (GROUP BY) or narrow the query, or put the "
                       "query in a document's query block for every row.")
    return res


TOOLS = [
    {"name": "schema", "description": "The tables and columns you may read with the query tool, with what each table holds. "
                                      "Call it before writing a query on a table you have not read yet. Give a table name "
                                      "for one table, or none for all.",
     "input_schema": {"type": "object", "properties": {"table": {"type": "string"}}, "additionalProperties": False}},
    {"name": "query", "description": "Run one read-only SQLite SELECT over the store, for any question the page tools do "
                                     "not answer (production by clinician, office or code; collections over time; payer "
                                     "behaviour; anything the data holds). What insurers pay, and on which payments, is in "
                                     "the imap_ tables: imap_lines joins lines by line_key, imap_cells by cell_id (imap_moves too), and "
                                     "imap_cells joins imap_plans by plan_id. Money is in cents. At most 200 rows come back, "
                                     "so aggregate with GROUP BY. Write every join with ON: USING and NATURAL are refused. A payer can "
                                     "send the same remittance again: in a total over claims, lines, adjustments or plb, join "
                                     "transactions and keep superseded = 0. A figure from a query is your own arithmetic: say it was "
                                     "worked out from the data, and check it against a page tool's figure where one exists.",
     "input_schema": {"type": "object", "properties": {"sql": {"type": "string"},
                                                       "why": {"type": "string", "description": "One line: what the query works out."}},
                      "required": ["sql"], "additionalProperties": False}},
]
RUN = {"schema": tool_schema, "query": tool_query}
