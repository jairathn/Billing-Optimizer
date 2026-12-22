"""Write a fresh skeptic's script: python mk_skeptic.py audit|pages|money <head sha> [commits...]"""
import json, subprocess, sys
SP = "/tmp/claude-0/s/878973820359/scratchpad"
TREE = "/home/user/Billing-Optimizer/.claude/worktrees/sim-r2"
which, HEAD = sys.argv[1], sys.argv[2]
OLD, LIVE = "054e1f76", "5a4e0ae9"
FILES = {"audit": "remitwatch/selfcheck.py remitwatch/ask_status.py remitwatch/static/results.js remitwatch/static/rw.css"}.get(which)
COMMITS = sys.argv[3:]
if FILES:
    log = subprocess.run(f"git -C {TREE} log --no-merges --reverse --format='%h %s' {OLD}..{HEAD} -- {FILES}", shell=True, capture_output=True, text=True).stdout
    READ = f"git diff {OLD}..{HEAD} -- {FILES}"
else:
    log = "".join(subprocess.run(["git", "-C", TREE, "log", "-1", "--format=%h %s", c], capture_output=True, text=True).stdout for c in COMMITS)
    READ = "git show <each commit above> -- remitwatch"
PART = {"audit": """YOUR HALF: the weekly self-audit (remitwatch/selfcheck.py), which counts the recoverable money by rules of its own and says for every line whether a
list holds it, a person decided it, or it is a gap; and the strip of weeks on Results and in Ask. The audit is the owner's check on the lists: it must never
be more lenient than the lists. Its rules here: _cov_denials, _second_denials and _second_denial (a second payer's denial of the share), _cov_secondary with
_share_left, _put_on_patient and the row's notes, _cov_unanswered, _cov_unposted and _by_whole_check (money to post, bill by bill), _item_index with
_line_entries, _next_payers_entries, _first_payers_entries (what an item holds), and _Answers (what of a payer's answers stands).
Look hardest where two builders' changes meet: the paid status (_ema_settled), a next payer's $0 answer named in the row and also a line of the denials row (one
share named twice, or in no figure), a claim entered again after a void, a share known to EMA alone, and detection's own item for the same records.""",
        "pages": """YOUR PART: the amounts, days and words of an item, and the pages: what a denial is worth from the payer's own few lines
(detect.py: _few_own, _few_own_other_year, _own_median, _yardstick, own_amounts, with PA/NP lines apart), an older answer's last day handed to a newer item (archive_rules.apply_actions),
the step, its day and the Why line (story.py: short_step and the sentences it reads, _next, _verdict_window), the export, Ask and the What to do box that now say the drawer's step (api.py, appeals.py,
insights.py, ask_items.py), the Write-off policy page and its Accept prompt (api_ema.policy_table, policy.js, data.js, ask_money.py), a line a remittance left out that EMA's weekly exports show
answered (ema_checks.py, detect.py), and a share followed to a claim entered again (states.py, story.py, ema_ledger.py).
Look hardest where an amount or a last day could now move for records no commit meant (compare amounts and days between the two trees over crossed cases: payer kinds, years, PA/NP and physician lines, one to
six own lines, split records); where the list row, the drawer, the export and Ask could now disagree; where a line leaves the lists on the exports' word though the payer still owes an answer; and where the
policy page could let the owner accept a write-off without seeing money that can still be recovered.""",
        "money": """YOUR PART: money EMA never posted and a second payer's denial. Payments EMA never posted (remitwatch/ema_checks.py: one check on several remittances, _whole_check, _part_of_check, _posted_of,
_offset_touches, _excess_places, two versions of one remittance under one trace; story.py's words for them), and a second payer's denial of the share the first payer left (remitwatch/detect.py:
_second_share_denied, _share_by_line, _share_said, later_payment's share_first, resolve_elsewhere; states.paid_proof; archive_rules.other_payer_paid_first and Ans.beside; ema_checks._outcome_of;
selfcheck.later_payments).
Look hardest where an item could close, leave a list or lose money without a person's decision; where one payment closes two items or a payment is listed twice; where the sum of what the lists ask for one
service or one check could go over what is owed or under it; where a page's numbers no longer add up to the check; and where the self-audit (selfcheck.py: _second_denial, _whole_checks) now disagrees with
the list on the same records.""",
}[which]
prompt = f"""RemitWatch reads a dermatology practice's payer remittances (835s) and the reports of its practice-management system (EMA) and lists the claims that still need
work, each with its amount, its step and its last day; a weekly self-audit counts the recoverable money and whether the lists hold it. Release 2 is about to go to main and both live
sites. Five reviewers read the whole release at {OLD}. The commits since then answer what they found, and only their authors have read them. You are the fresh skeptic on one part of them.

{PART}

The commits of your part, oldest first (each message says what it claims):
{log}
You are in your own fresh worktree. FIRST run: git checkout -q --detach {HEAD}
Read: {READ}
and the tests and docs/OPERATIONS.md paragraphs those commits touch.

FIND, and only this: a mistake these commits ADD.
- Money that falls out of every figure or list (a line dropped without a word, an item closed or hidden that still needs work): the worst kind.
- An item, a gap or an amount that is not owed; one share or one payment counted twice; a wrong step or a wrong last day.
- A crash, or a read that grows with the square of the data, or one question per line on the compact in-memory store (it keeps few indexes), on empty, malformed or large data.
- Words on a page that say something untrue of the records.
Do not report style, wishes, design questions or faults that {OLD} already had (one line each in older_faults, at most eight).

HOW: go commit by commit. For each new condition ask which records it now reads differently than before, and whether any of those were right before. Then prove it with INVENTED data on
the file and the compact store: build the case with the tests' own builders (tests/test_audit_*.py, tests/test_detect_*.py, tests/test_selfcheck.py, tests/ema_fixtures.py, tests/test_guard_unposted_claims.py,
tests/test_detect_second_payer_more.py), run it on {HEAD}, on {OLD} and on {LIVE} (live now): make those two trees once with git archive into your scratch folder.
{SP}/am/h.py is a small harness that prints every place the audit names money for an invented world: python3 {SP}/am/h.py <tree> <your module> [--detect] [--kind file|compact]
(read it, copy it into your folder if you change it). A finding needs a probe that shows it; anything else goes to suspected, one line each. Where a random or a crossed set of cases is quick to write
(every order of three answers, say), compare {HEAD} with {OLD} over it and look at each difference: that finds more than reading.
Severity: high = money hidden, or a wrong action that many claims would get; medium = wrong for a shape a practice sees now and then; low = rare or only words.
For each: the smallest fix you would make, or "leave the commit out".

Your scratch folder: {SP}/sk_{which}/ (make it). After each finding append it to NOTES.md there with the probe's path: a usage limit can stop you at any moment.
Be done in about 60 minutes; an empty list is a fine answer. This machine has 4 CPUs and others use it: at most two processes of yours at a time, a time limit on every command, never the whole suite.
Tests and probes: PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -q -p no:cacheprovider ... with the environment free of ANTHROPIC_BASE_URL, REMITWATCH_*, DROPBOX_*, TRIZETTO_*, SMTP_*, SRFAX_*, CRON_*.
Never: change, commit or push anything, touch another worktree or the main checkout, use git stash, read /root/rw-priv or any folder named priv, call the network, or put real patient data anywhere.
Return through StructuredOutput once, at the end."""
SCHEMA = {"type": "object", "properties": {
    "verdict": {"type": "string", "enum": ["accept", "fix"]},
    "findings": {"type": "array", "items": {"type": "object", "properties": {
        "id": {"type": "string"}, "severity": {"type": "string", "enum": ["high", "medium", "low"]}, "commit": {"type": "string"},
        "summary": {"type": "string"}, "scenario": {"type": "string"}, "probe": {"type": "string"},
        "live_now_has_it": {"type": "boolean"}, "fix": {"type": "string"}},
        "required": ["id", "severity", "commit", "summary", "scenario", "probe", "live_now_has_it", "fix"]}},
    "suspected": {"type": "array", "items": {"type": "string"}}, "older_faults": {"type": "array", "items": {"type": "string"}},
    "read": {"type": "string"}, "tests_run": {"type": "string"}}, "required": ["verdict", "findings", "suspected", "read", "tests_run"]}
js = ("export const meta = {\n  name: 'r2-skeptic-%s',\n  description: 'Release 2: one fresh reader looks for a mistake the last fixes add (%s)',\n  phases: [{ title: 'Read' }],\n}\n"
      "const PROMPT = %s\nconst SCHEMA = %s\nreturn await agent(PROMPT, { label: 'skeptic-%s', phase: 'Read', schema: SCHEMA, isolation: 'worktree' })\n") % (
      which, {"audit": "the self-audit", "pages": "amounts, days and pages", "money": "payments and second payers"}[which], json.dumps(prompt, ensure_ascii=True), json.dumps(SCHEMA), which)
p = f"{SP}/sk_{which}.js"
open(p, "w").write(js)
print(p, len(prompt)); print(log)
