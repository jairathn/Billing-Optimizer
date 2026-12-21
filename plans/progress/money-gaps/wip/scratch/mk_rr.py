"""Write release 2's review run: mk_rr.py <head sha> <out folder> [critic|nocritic]"""
import json, sys, pathlib
HEAD, OUT = sys.argv[1], sys.argv[2]
SP = pathlib.Path('/tmp/claude-0/s/878973820359/scratchpad')
W = pathlib.Path('/home/user/Billing-Optimizer/plans/progress/money-gaps/wip/scratch/workflows')
MAIN = '5a4e0ae9d89814f2c7e0f776f2405add15153654'
areas = [
 dict(name='audit-money',
      refs="Files: remitwatch/selfcheck.py, the rules that say what a payer still owes on a line; tests/test_audit_*.py.",
      focus="""The weekly audit's rules for denied, written off, taken back and short paid lines: _cov_denials, _second_denials,
_cov_auto_writeoffs, _cov_timely, _cov_takebacks, _cov_short_pay, and what they stand on: _Facts (denied_by, by_patient,
answers, dated, withdrawn, unvoided), _Answers and _answers_of (which of a payer's answers stand, what another payer's answer
says of a denial), _paid_elsewhere, _what_stands, _standing, _window_start and _appeal_end. Every line these rules now leave out
or count apart in a note was a gap in release 1: for each such reason ask what invented set of remittances and EMA rows would
make the rule leave out money a payer still owes, and what set would still count money nobody owes. Try the orders of answers
that real practices get: denied, corrected, reversed (claim status 22) and answered again; two plans of one company; a second
payer that answers with claim status 1; Medicaid as the second payer; one service billed in two units, in parts (26 and TC), or
on two bills; a patient's payment; EMA's own write-off of the same money. Check each reason counted apart is counted once, inside
its window only, and named in the row's note with its dollars. Compare each rule with how detection reads the same shape
(remitwatch/detect.py, archive_rules.py, codes.py's windows)."""),
 dict(name='audit-holdings',
      refs="Files: remitwatch/selfcheck.py (how an item holds a line, and the other rows), remitwatch/results.py, the Results page's reading of the audit; tests/test_audit_*.py, tests/test_money_table.py.",
      focus="""How the audit decides that an item holds a line, and the rows about claims never answered, payments EMA never posted
and second payers never billed: _item_index, _line_entries, _next_payers_entries, _g2211_em_items, _more_entries, _alt_entries,
_whole_entries, _live, _covered, _held_as, _one_per_kind, _past_window, _cov_unanswered, _cov_secondary, _zero_answered,
_paid_on_claims_other_line, _paid_for_person, _entered_again, _second_rule_blind, the rows about the payments' account, the money
table and its words (_table_row, _row_notes, _table_words, NOTE_FIGURES, NEW_RULES_WORDS), and AUDIT_VERSION. Look above all for a
line that an item about OTHER money hides (a first payer's item holding a next payer's share, a closed or stale item, an item
RemitWatch set aside by itself, a decision about another denial), for a line counted twice in two rows or two categories, for a
line dropped with no figure anywhere, and for a listed, held, gap or past window total that does not add up. The audit's
coverage figure is the owner's proof of the second 95: a rule that flatters it is as bad as one that cries wolf. Check what the
first audit after the upgrade says beside the last one of release 1 (the step from AUDIT_VERSION "4" to "5"): the page must not
compare the two as if one rule counted both."""),
 dict(name='detection',
      refs="Files: remitwatch/detect.py, archive_rules.py, ema_checks.py, once.py, hindsight.py, settled.py, codes.py, fees.py; tests/test_detect_*.py, tests/test_list_*.py, tests/test_archive_rules.py and the tests each merge added.",
      focus="""Every item release 2 newly makes, and every item it no longer makes or now closes: a denial no item listed, a second
payer's denial of its share (the share, not the visit), a denial of a claim billed again, a payment EMA never posted (one item
per payment, a check number on several remittances, remittances with no trace number), a second payer never billed, a claim never
answered, a takeback answered again with nothing. For each: is the amount what the payer still owes, once? Can the same money be
on two items (the first payer's and the second's, a bill's and its copy's, an 835 rule's and an EMA rule's: once.py)? Is the next
step the right one for that payer and that reason, and the deadline the right payer's window from the right day? What closes the
item, with what proof, and can it close while the money is still owed? What happens to an item a person already worked, let go or
sent when its rule changes its key, its size or its category? Try each rule on the serverless compact store too (no index on most
columns) and think of a practice with ten times the rows."""),
 dict(name='states-story',
      refs="Files: remitwatch/states.py, story.py, stakes.py, notes and exports of an item (remitwatch/api.py and api_*.py, ask_query.py), remitwatch/static/ where the release changed it; tests/test_story.py, tests/test_guard_*.py, tests/test_list_*.py, tests/test_money_review_*.py, the node checks named *_check.js.",
      focus="""What a biller reads. For one item of each kind the release touches, the list row, the drawer (verdict, Why, next step, dates,
amount), the export and Ask must say the same amount, step, reason and date. States: which rule decides (work now, waiting, done,
accepted, expired, cannot check), whether a late window kept open by a person's work, a corrected claim's own limit and an appeal's
limit are told apart everywhere, whether a denial's size follows the payer's own record of paying the code (a majority, the middle
of a year, a clinician's own lines, Medicaid's rate, the full charge only when nothing better is known), whether 'check first' is
used where the rules are not sure, and whether a person's decision survives every automatic change. Read the words as a biller
would: plain English, no jargon, true for that item. Run node tests/calc_model_check.js and node tests/lab_review_check.js and the
other node checks the release added."""),
 dict(name='hosts-upgrade',
      refs="Files: everything the release changed, read for how it runs: remitwatch/cloud.py, pipeline.py, store.py, selfcheck.py (invariants, safe mode, run time), detect.py's order and time, runlog.py, repair.py, docs/, README.md, ARCHITECTURE.md; tests/test_cloud.py, tests/test_runlog.py, tests/test_efficiency.py, tests/test_docs.py.",
      focus="""The first run after the upgrade, on both hosts, on a store release 1 wrote: new columns or meta keys missing, items keyed or
closed under release 1's rules, a person's decisions on them, how many items the first run adds, closes or moves and whether safe
mode's limits (selfcheck's invariants) hold or trip, decisions logged with the rule that made them. Going back to release 1 after
release 2 has run once. Time and memory: any query with no index on the compact store, any loop that reads one row at a time over
all lines, any temp table left behind or read before it is made, against the 300 seconds and 2 GB of the serverless host. SQL that
SQLite 3.40 or 3.45 refuses. Errors caught and not logged, and log lines, exception messages, item texts or test data that carry a
value read from a file. Tests: invented data only, each new test run on every store kind its code runs on, none skipped or marked to
fail to make the suite pass. Docs: what docs/OPERATIONS.md, docs/TROUBLESHOOTING.md, ARCHITECTURE.md and README.md say about the
audit's rows, the new items and the version, against the code. Docstrings must not hold details that identify the practice."""),
]
critic = "" if len(sys.argv) > 3 and sys.argv[3] == 'nocritic' else """Branches that met late and share code: the audit's
denial rules, the never-answered rules, the second payer's rules (audit and detection), the payments EMA never posted, release 1's
leftovers (states, story, sizes) and the audit's rules for lines no item works."""
args = dict(main=MAIN, head=HEAD, out=OUT, critic=critic, areas=areas)
src = (W / 'release_review_r2.js').read_text()
i = src.index('// args:')
src = src[:i] + 'const ARGS_ = ' + json.dumps(args) + '\n' + src[i:].replace('args.', 'ARGS_.')
name = f'release_review_{HEAD[:8]}.js'
(W / name).write_text(src); (SP / name).write_text(src)
print(SP / name, len(src))
