# Unit code-policy: a code not pursued from any payer (the owner's rule) (progress)

Branch `wip/code-policy` (base 52cf5eb), worktree `$S/fx/policy`. Private measure folder `$S/fx/policy_measure` (mode 700,
deleted after the measurement). Invented data only in the tests. Not pushed.

## The owner's decision (1 Dec 2026)

"Just ignore all the 77600s. We are not supposed to chase any of those. That's a new rule." Code 77600 is never pursued,
from any payer. (No partner, vendor or practice name is in the repository.)

## Decisions

- **The hide machinery gains "every payer" for a rule that names a code.** A hide rule whose payer is `*` and that names its
  codes (one or a comma list) and nothing else (`archive_rules.code_rule_ok`). Never a reason, a modifier, a payer's reason
  code or a code family alone for every payer: that would let go far more than the owner looked at. The API refuses one
  (400, `api.EVERY_PAYER_WORDS`); a journal entry that is not one is never stored (`actions.apply_hide_rule`).
- **Owner only**: adding it and taking it back (Show again, "Pursue it again") need the owner's password where one is set
  (`api._owner_or_refuse`, the same test as `require_owner`: 403, never 401, wrong tries counted). Without an owner's
  password anyone signed in can (as `require_owner`). The owner's words are required (the rule's note, kept in
  `hide_rules` with the rule, also once taken back, and shown in the Hidden list) and go on each item's history line: `Not
  pursued, the owner's rule for code 77600 from every payer: <words>` (`actions.rule_event_note`, `actions.OWNER_RULE_NOTE`).
  The decision log names it `hide_rule:every payer|the owner's code rule`.
- **What it covers** (`archive_rules.code_rule_covers`, one Python definition; `actions.code_rule_rows` reads the rows that
  name a code anywhere and asks it row by row; `hide_sql` refuses such a rule so no SQL path can over-match):
  - a line item (line_key) when the code it was billed under, answered under or billed as is the rule's (as a payer's
    rule reads a line's codes);
  - an item that lists its services in its evidence (a whole claim's `codes`/`unpaid`, a claim's `lines`, a pattern's
    per-code table, C7's `codes`, a payer's multiple-procedure codes) when every code it lists is the rule's;
  - an item that lists none (a contract question on one code: MA_BELOW_MEDICARE, CONTRACT_RATE_GAP, SECOND_RATE,
    CHARGE_BELOW_RATE) by its own code; G2211_DENIED by G2211;
  - never money owed back: CREDIT_BALANCE, REMIT_NOT_POSTED, or an item whose next step is a refund or a posting
    (`OWED_BACK_RULES`, the skin policy's `SKIN_OWE_RULES`). TAKEBACK is chased (a dispute), so it is covered; a PLB
    recoupment names no code and is never covered;
  - never an item that is done (paid, or settled by the patient or a second payer) or that another owner's policy accepted;
  - unlike a payer's hide, the kinds a payer's hide never takes (`NEVER_HIDDEN`: a claim no payer answered, rejected,
    never sent, a second payer never billed) are covered when wholly on the code: chasing them is pursuing the code.
- **A claim with the code among other lines** keeps the other lines' money: the analysis leaves the rule's lines out of
  its amount and it stays listed (`Detector.owner_codes`, `_owner_split`), evidence `not_pursued` = {codes, cents, lines
  [code, date, cents]}; the story says it in a note. Every claim-level signal, found in detect.py and ema_checks.py:
  CLAIM_DENIED_UNPAID (`run_claim_rules`), NO_ANSWER and REJECTED_PRE_PAYER of the weekly exports and the 837s
  (`_emit_open_claim`, priced as the claim would be), EMA's report checks NOT_SENT, REJECTED_PRE_PAYER, NO_ANSWER and the
  denials only EMA saw, EMA_DENIED (`_owner_split_proto`; C5 now keeps each line's expected amount, `line_expected`),
  OLD_FEE_SCHEDULE (`_emit_old_schedule`), EMA_DENIAL_AS_CONTRACTUAL (`ema_checks.denial_as_contractual(skip_codes=)`;
  C7's totals leave them out and say them apart, `not_pursued_cents`), PROVIDER_RATE_GAP (`emit_provider_gaps`) and
  MPPR_POLICY (`_mppr_policy_gap`). SECONDARY_NOT_BILLED and a TAKEBACK of a payment are per line in this code (no
  claim-level variant exists), so they are covered whole by their line's code; CREDIT_BALANCE and REMIT_NOT_POSTED are
  owed back; FEE_SKIM, a PLB recoupment, MIPS_ADJUSTMENT and SEQUESTRATION name no code.
- **A claim wholly on the code** goes to Let go whole. Its other lines may be nothing to chase (billed at $0 or under $1,
  a post-op visit, G2211: run_claim_rules' trivial lines): such a claim lists the rule's lines alone (nothing left out of
  its amount), because the rule covers an item only when every code it lists is the rule's. (This session's fix: kept
  whole, it listed 99024 or G2211 beside 77600 and stayed in Work now with 77600's money; a whole claim with a G2211 was
  even listed as "never paid: G2211" with no money.)
- **The owner's work (contract questions)** leaves the rule's codes out of its per-code tables and dollars: a contract
  question about the code itself is let go whole (above); a clinician's rate gap (PROVIDER_RATE_GAP), a repricing request
  (OLD_FEE_SCHEDULE), a payer's multiple-procedure terms (MPPR_POLICY: its evidence now lists the codes its dollars are on)
  and C7's reasons lose its claims and dollars, evidence `not_pursued`; Bigger wins' and Contracts' comparison of each
  payer's office rates with Medicare (`insights.contract_levers`) leaves its lines and dollars out.
- **Now and every run after**: the add lets go what it covers at once (the dashboard's copy on Vercel, the store on the
  server); `actions.apply_hide_rules` after every analysis lets go new items; the claims' amounts change at the next
  analysis (a hide rule's change asks for one: `pipeline.people_changed_since_detection`, the cloud cycle's `people`).
- **A person's newer decision is never overwritten** (as for hides): an item with a person's status is never a candidate,
  an entry applied again changes nothing after a newer decision. A claim a person is working keeps their status; its
  amount leaves the code out at the next analysis (the code is not pursued).
- **Counts**: `results.owner_rule_figure` = the items whose last decision is the owner's rule's line
  (`actions.owner_rule_ids`, read in one pass over the history: `last_decisions`), their dollars, the part inside a window,
  by payer and code, and the parts left out of items kept for their other codes. Words: "Not pursued by the owner's rule: N
  items, $X[, and $Y left out of M items kept for their other codes] (code 77600 from every payer)." On Today (`/api/brief
  owner_rule`), Results' scoreboard (`owner_rule`), the weekly summary (`report.owner_rule_section`), the email lines, the
  Write-off policy page. Never given up (a let-go item is never in given up already), never at risk (not Work now), and
  never lost: `year_figures` leaves the rule's items out of Lost, the registry's losses too, even where the window closed
  before the rule (the owner says it was never the practice's money to chase). Nothing is read where no such rule was ever
  made (`actions.owner_rule_ever`: Today reads the figure on every visit).
- **Pages**: the Write-off policy page's panel "Codes not pursued from any payer" (code, why, "See what it lets go", the
  count typed back, "Stop pursuing code ...", the owner's password; each rule with "Pursue it again"); the Hidden list's row
  "Every payer: code 77600 (not pursued, the owner's rule)" with Show again (the owner's password); Today's quiet line and
  Results' note.
- **Known edge, not changed**: an item a payer's own hide rule let go, whose payer rule is later removed while the owner's
  rule covers it, stays let go under the payer rule's line (Show again of the owner's rule brings it back), and is not on
  the owner's line. The private copy has no payer hide rule at all.
- **The self-check after a run** (this session's fix, found on the private copy): every run's hide pass lets go the new items a
  rule covers after the save took the Progress page's snapshot for the run, so "Counts equal the lists they open"
  (`counts_lists`) failed on the run right after the rule (two items, $0); new 77600 items arrive most weeks, so it would have
  failed nearly every run. The snapshot stays as the save took it (the swing alarm counts the hide pass's let-go as a change
  after the run, as a person's); the check counts what the pass moved where the snapshot saw it
  (`selfcheck._hidden_after_save`: a hide rule's line in the item's history from the moment the save finished). A count that
  really differs still fails. The same was true of a payer's hide rule; it was rarely seen because such rules let go few new
  items.
- **An item's history line** reads "Let go: Not pursued, the owner's rule for code 77600 from every payer: <the owner's
  words>." with one full stop (this session's fix: it ended "..").
- **Not changed, said here**: an item a run raises and its hide pass lets go in the same run has one decision-log row,
  "raised", whose change shows status Let go (as for a payer's hide); its history names the owner's rule. An item that
  existed before the run and that the run's hide pass lets go has its own row, `hide_rule:every payer|the owner's code rule`.

## Tests (tests/test_code_policy.py, invented data)

Each runs on both store kinds (the server's file store and the compact image the serverless cycle holds) or on both hosts
(the server's store and the serverless journal folded by the next run), as marked.
- the rule's shape: a rule for every payer names its codes and matches by them; a line by its billed, answered or
  submitted code; a claim by every code its evidence lists; a contract question by its own code; money owed back never;
  a rule with no code never (unit).
- the rule lets go every whole-77600 item of three payers (Anthem, Aetna, Humana) at once, with the owner's words in each
  item's history, and a new one of a fourth payer (Cigna) at the next run; their state is accepted, "Hidden by the rule
  for every payer"; the 17311 items stay in Work now (both kinds).
- a whole-claim denial with 77600 and 17311 keeps 17311's money ($650 -> $500, its codes and unpaid lines 17311 alone,
  evidence not_pursued {77600, $150}); the 17311 lines are untouched; Show again gives the claim its 77600 back at the next
  run (both kinds).
- a claim no payer answered (EMA's weekly exports) with 77600 and 17311 is chased for 17311 alone, re-priced; one of
  77600 alone, and one of 77600 beside a $0 post-op visit, are let go (both kinds).
- new: a whole claim denied with 77600 and a G2211 lists its 77600 alone and is let go by the rule, never a "never paid:
  G2211" item with no money (both kinds; failed before this session's fix).
- EMA's report checks (a denial only EMA saw, a claim never sent) leave 77600 out with its own amounts; new: a claim whose
  other line is a token charge lists 77600 alone, and the rule then covers it (both kinds; failed before the fix).
- new, the owner's work: a clinician's rate gap on a biopsy and on 77600 loses 77600's claims, per-code row and dollars
  (and gets them back after Show again); a payer's multiple-procedure terms leave a rule's code out of their dollars and
  codes (a payer whose short procedures are all on it lists them alone); the comparison with Medicare leaves 77600's lines
  and dollars out (both kinds each; each failed before the fix).
- money owed back stays listed: a credit balance on a 77600 line, an 835 payment EMA never posted, an item whose next step
  is a refund (both kinds).
- an item already done or held by another owner's policy is left as it is and never counted (both kinds).
- a person's newer decision is kept: Started before the rule stays; Started or To do after the rule stays at the next run
  and when the journal is folded again (both kinds).
- a rule for every payer naming no code hides nothing and is never stored (both kinds).
- the counts: what the rule lets go leaves at risk, given up and Lost, and is counted on its own line with the parts left
  out of claims; Show again puts it back where it was counted (both kinds).
- the pages, both hosts: the rule needs the owner's password where one is set (403, never 401, for a missing or a wrong
  one), for Show again too; the Hidden list shows "Every payer: code 77600 (not pursued, the owner's rule)" with its count
  and dollars; on the serverless host the journal carries the rule; with no owner's password set, a signed-in person makes
  it; a rule naming no code, a reason, a modifier or a family, or without the owner's words, is refused (400); Today and
  the scoreboard say "Not pursued by the owner's rule: 6 items, $900.00".
- the serverless cycle folds the journal: the rule is stored, the six items let go, the three mixed claims re-sized, and a
  fresh instance's dashboard copy shows it; new: a biller's Started on one of the let-go items, journaled after the rule, is
  kept by the run that folds both.
- new, where people read it: the preview counts the claims kept for their other codes (3); the Write-off policy page
  (`GET /api/ema/policy`, both hosts) lists the rule with the owner's words, who made it and what it lets go; each let-go
  item's history says the owner's rule let it go, with the owner's words, and its state says "Hidden by the rule for every
  payer: ..." (never the item's payer); a claim kept for its 17311 says in its story what was left out; the decision log
  names the rule for an item a run let go; the weekly summary and the email count it on its own line (both kinds).
- new, the wiring: a report check's claim goes through the split on its way to an item (`_emit_proto`), and C7 is asked
  without the rule's codes (`run_ema_contractual`).
- new: a run whose hide pass lets an item go passes its own self-check (`counts_lists`), and a count that really differs
  still fails (both kinds; failed before the fix).

Break the fix (`$S/fx/policy_tools/breaks3.py`): 36 parts, each broken on purpose in turn, the tests that guard it run, the
file put back and its hash checked; every break made its tests fail, and `git diff` was empty after. One break first left its
test green (the state's own words for the owner's rule: the payer's branch also carried "every payer" and the code, from the
history line); the test now reads the whole basis, and the break fails it.

## Measured on the private copy

Main's run of 24 Nov (`$S/eit/run/world.sqlite`, untouched) copied into `$S/fx/policy_measure` (mode 700, deleted after),
Python with `-I -B`, the tools apart in `$S/fx/policy_tools` (`measure2.sh`, `measure2_resume.sh`, `apply_api.py`, `snap2.py`,
`figures2.py`, `compare2.py`). Steps: a control run of this tree with no rule (`plans/tools/world/cycle_run.py`, `F5_SRC` =
this tree, today 2026-11-24); the owner's action through the app itself (FastAPI's test client over the copy, no lifespan:
the preview, then POST /api/hide with the owner's words, the count and the owner's password); one run of this tree. Measured
at 6b1f9c0; the self-check fix (ff54bbb) was checked on the same copy after. Aggregates only.

- **Control**: this tree with no rule lists exactly what main's run stored (no item differs). Work now: 4,133 items,
  $1,773,772.19.
- **The action**: the preview said 526 open items, $226,979.33, 270 of them still inside a filing window ($94,819.14), and 40
  items with other codes too. Without the owner's password: 403; with a count that is not the preview's: 409; with the
  owner's password: 200, 526 let go. The Hidden list: "Every payer: code 77600 (not pursued, the owner's rule)", 526 items,
  $226,979.33.
- **Work now** (the pages' count): 4,133 items, $1,773,772.19 before; 3,723, $1,590,934.59 at once; 3,721, $1,581,538.52
  after the run (412 items and $192,233.67 fewer).
- **Before, Work now items naming 77600**: 436, $199,791.44, in 11 payer groups (the live list on Dec 1: 438, $199,976, 11
  groups). 410 wholly on 77600 ($182,837.60, 9 payer groups: 274 line items, 136 claim and EMA items); 26 list other codes
  too ($16,953.84, 6 payer groups): 12 claims no payer answered, 8 denials only EMA saw, 2 whole-claim denials, 3 reasons EMA
  posts as contractual (no amount) and 1 repricing request. On every line item 77600 was the billed code (116 answered as
  77600, 158 answered under another code).

Work now by signal, the rows that changed (items and dollars, before the rule and after the run):

| signal | before | after |
|---|---|---|
| DENIED_MEDICAL_NECESSITY | 103, $312,582.20 | 98, $310,121.55 |
| MA_BELOW_MEDICARE | 138, $274,287.90 | 134, $247,723.64 |
| EMA_DENIED | 248, $82,095.14 | 116, $17,943.35 |
| CODE_CHANGED | 190, $57,158.30 | 31, $676.46 |
| NO_ANSWER | 253, $46,656.23 | 253, $40,851.65 |
| PROCEDURE_BUNDLED | 101, $28,920.64 | 54, $9,762.68 |
| CLAIM_DENIED_UNPAID | 154, $22,678.69 | 154, $21,963.73 |
| DENIED_AUTH | 222, $21,234.29 | 220, $20,935.53 |
| SECONDARY_NOT_BILLED | 468, $16,427.67 | 441, $13,318.03 |
| DENIED_MISSING_INFO | 141, $15,144.08 | 129, $9,805.40 |
| DENIED_OTHER | 43, $9,289.07 | 23, $2,139.47 |
| DENIED_FREQUENCY | 45, $3,324.75 | 43, $2,340.49 |
| OLD_FEE_SCHEDULE | 1, $138.07 | 1, $121.38 |
| EMA_DENIAL_AS_CONTRACTUAL | 25, no amount | 23, no amount |

(32 other signals unchanged.) Work now by payer group, the rows that changed:

| payer group | before | after |
|---|---|---|
| Anthem / BCBS | 945, $791,417.45 | 740, $717,419.09 |
| Humana Medicare Advantage | 1,014, $262,043.66 | 997, $246,113.22 |
| Medicare KY (CGS J15) | 568, $260,156.00 | 545, $257,171.49 |
| UnitedHealthcare Medicare Advantage | 225, $122,546.72 | 224, $109,493.53 |
| VA Community Care | 200, $74,423.94 | 72, $12,564.49 |
| Anthem / BCBS Medicare Advantage | 119, $34,254.64 | 117, $30,921.45 |
| UnitedHealthcare | 118, $27,999.86 | 90, $13,680.50 |
| UMWA Health & Retirement Funds | 41, $14,892.07 | 36, $12,431.42 |
| Southeastern Indiana Health Organization (Siho) | 24, $6,207.28 | 24, $3,254.50 |
| Medicaid (other) | 13, $1,704.39 | 12, $1,346.91 |
| Optimed Health Plans | 2, $984.26 | 0 |

(64 other payer groups unchanged.)

- **Where before's Work now items went**: 412 let go ($182,837.60); 23 still in Work now for their other codes at a smaller
  amount; 1 reason EMA posts as contractual unchanged in dollars (none: its 77600 lines left out of its table); the 3,697
  without 77600 unchanged; no new item.
- **Claim-level items whose amounts changed** (77600 left out, evidence `not_pursued`): 38 items, $27,605.05 to $13,204.26
  ($14,400.79 left out), 24 of them in Work now ($7,557.77 after), in 6 payer groups:

| kind | items in Work now / expired | before | after | left out |
|---|---|---|---|---|
| CLAIM_DENIED_UNPAID | 2 / 9 | $1,407.95 / $6,770.31 | $692.99 / $3,552.99 | $714.96 / $3,217.32 |
| NO_ANSWER | 12 / 0 | $8,044.08 | $2,239.50 | $5,804.58 |
| EMA_DENIED | 8 / 5 | $7,363.74 / $3,880.90 | $4,503.90 / $2,093.50 | $2,859.84 / $1,787.40 |
| OLD_FEE_SCHEDULE | 1 / 0 | $138.07 | $121.38 | $16.69 |
| EMA_DENIAL_AS_CONTRACTUAL | 1 / 0 | no amount | no amount | $142,001.24 of 77600's write-offs out of its table |

  Two reasons EMA posts as contractual listed 77600 beside lines out by policy only (G2211, 99024): the run lists them on
  77600 alone and its hide pass lets them go.
- **Let go by the rule**: 528 items, $226,979.33 (412 from Work now, $182,837.60; 114 expired, $43,500.22; 2 waiting,
  $641.51), 10 payer groups. By signal: EMA_DENIED 215, CODE_CHANGED 159, PROCEDURE_BUNDLED 47, DENIED_MISSING_INFO 41,
  SECONDARY_NOT_BILLED 27, DENIED_OTHER 20, DENIED_MEDICAL_NECESSITY 6, MA_BELOW_MEDICARE 4, DENIED_FREQUENCY 3, DENIED_AUTH 2,
  EMA_DENIAL_AS_CONTRACTUAL 2, DENIED_TIMELY_FILING 1, DENIED_DUPLICATE_UNPAID 1.
- **Still listed**: the 5 credit balances on 77600 lines (money owed back); no other open item names 77600 on its own.
- **The counts line** after the run (Today, Results' scoreboard, the weekly summary, the email): "Not pursued by the owner's
  rule: 528 items, $226,979.33, and $14,400.79 left out of 37 items kept for their other codes (code 77600 from every
  payer)." 414 of the 528 ($183,479.11) were still inside a window. By payer group: VA Community Care 211 ($89,027.93),
  Anthem / BCBS 205 ($73,283.40), Humana Medicare Advantage 44 ($27,977.92), UnitedHealthcare Medicare Advantage 2
  ($13,036.50), UnitedHealthcare 28 ($11,467.56), Medicare KY (CGS J15) 27 ($4,915.79), Anthem / BCBS Medicare Advantage 2
  ($3,333.19), UMWA Health & Retirement Funds 6 ($2,952.78), Optimed Health Plans 2 ($984.26), Medicaid (other) 1 ($0).
- **The other figures**: given up without a decision 2,555 items, $348,321.64 to 2,259, $220,144.03 (since Jan 1: 1,311,
  $192,852.90 to 1,122, $104,506.87); lost to deadlines since Jan 1: 1,678, $250,202.37 to 1,650, $234,045.45 (the rule's 28
  items whose window had closed, $16,156.92, are never lost); at risk in 14 days: 149, $13,671.73 to 137, $10,167.95; the
  comparison with Medicare (Bigger wins, Contracts): 47,119 lines, $361,596.17 to 46,711, $352,044.89 (77600's 408 office
  lines, $9,551.28, left out); C7's totals: $458,517.25 to $295,846.49, with $162,670.76 said apart as not pursued.
- **The run**: no EMA step failed, no safe mode, no held run; detect 225 s (the control 235 s), peak 1,184 MB. The self-check
  "Counts equal the lists they open" failed on this run before the fix (the two reasons the hide pass let go after the save,
  $0); with the fix it passes on the same copy.

## How the owner sets it, after the release

On the server's site, where the billers work:
1. Click "Write-off policy" under Owner in the menu on the left (on a phone: More, then Write-off policy).
2. In the box "Codes not pursued from any payer", type 77600 in "Code", and type the reason in "Why (your words, kept with
   the rule)", for example "We are not supposed to chase any of these."
3. Click "See what it lets go". The page says how many open items it lets go and their dollars (526 items and $226,979.33 on
   the Nov 24 copy), how many are still inside a filing window, and how many claims stay listed for their other codes.
4. Type that number of items in "Type the number of items it lets go (N) to confirm", then click "Stop pursuing code 77600".
5. When the page asks, type the owner's password (the one that opens the Providers tab).

The items go to Let go at once with those words in each one's history. The next analysis takes 77600 out of the claims that
also hold other codes (the server runs one on its own at its next cycle; "Sync and analyse now" on the Data tab starts it at
once). "Not pursued by the owner's rule: N items, $X" then shows on Today, on Results and in the weekly email. To undo it:
"Pursue it again" in the same box, or "Show again" in the Hidden list beside the Worklist's count (the owner's password
again). The Vercel site keeps its own store: if it is used, make the rule there too; there "Run the analysis now" on the Data
tab applies the claims' part.

## Environments

At 2ba8608 (the code as committed; the progress notes after it), the 63 test files that reach the changed modules
(`$S/fx/policy_tools/env_tests.txt`: the hide machinery, detection, EMA's checks, states, story, results, the scoreboard,
the self-check, the run log, the cloud cycle, the pages, the docs):
- Python 3.13.18 with SQLite 3.53.1: 3,187 passed, 1 skipped (the private-word check, run apart below).
- The newest libraries (a fresh virtual environment, FastAPI 0.165.0, Starlette 1.10.0, httpx 0.29.0): 3,187 passed, 1 skipped.
- Python 3.12.3 with SQLite 3.45.1: 3,187 passed, 1 skipped, 1 warning (test_feeds' fake SFTP listener thread outliving its
  test; not this unit's).
- Python 3.11.1 with SQLite 3.40.0: 2,920 passed, 43 skipped; 110 failed and 96 errors, every one of them the build's missing
  `Connection.serialize` (a store image; rerun one line each to check), this unit's serverless journal test among them.
- `node tests/calc_model_check.js` (79 checks) and `node tests/lab_review_check.js` (143 checks): all pass.
- tests/test_docs.py with `REMITWATCH_PRIVATE_WORDS` set to the private list: 41 passed.
