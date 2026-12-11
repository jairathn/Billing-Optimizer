export const meta = {
  name: 'verify-unread-review',
  description: 'Verify the review findings of the short-payment and denial/write-off commits with invented-data tests, then a completeness critic',
  phases: [
    { title: 'Verify', detail: 'one skeptic per high or medium finding: a test that proves or refutes it, and the smallest fix' },
    { title: 'Critic', detail: 'what the review did not cover' },
  ],
}

// The finders of branch_review.js read the areas short_payments and denials_writeoffs at 0a348cbd on 10 Dec 2026; their
// findings are in plans/progress/money-gaps/review/review_findings_{short_payments,denials_writeoffs}.json and are copied
// below (a workflow script cannot read files). This runs the verifiers and the critic the usage limit stopped.
const MAIN = '92ec0681e6297207ffc751ef5fba700ac3395486'
const HEAD = '0a348cbde803af6ba5895dfbc38ae27afd7ca387'
// FOR A NEW SESSION: OUT is a folder in your scratchpad for the verifiers' tests (never the repository)
const OUT = '/tmp/claude-0/s/930212557688/scratchpad/review2'
const TESTCMD = "UNSET=$(env | cut -d= -f1 | grep -E '^(ANTHROPIC_BASE_URL|SRFAX_|DROPBOX_|TRIZETTO_|SMTP_|MODMED_|REMITWATCH_)' | sed 's/^/-u /' | tr '\\n' ' '); env $UNSET python3 -m pytest -q -p no:cacheprovider -o tmp_path_retention_policy=failed <files>"

const CTX = `
You review code for RemitWatch as an independent, skeptical reader. You are in your own fresh git worktree. FIRST run:
  git checkout -q --detach ${HEAD}
The commits under review are on the development branch, between main ${MAIN} and ${HEAD}. Never push, never change any
other checkout, never call the network. Do NOT read plans/progress/money-gaps.md, plans/progress/money-gaps/ or the newest
block of plans/HANDOFF.md: they are the authors' own notes, and this review must not be anchored on them. Read the code,
the diffs (git show <commit>), the tests and the docs.

WHAT THE CODE IS. remitwatch/selfcheck.py's weekly self-audit (self_audit, _cov_all, the _cov_* rules over class _Facts)
counts "money on the table": every 2025+ line with money still recoverable inside its payer's window, by kind (taken back,
denied, short paid, written off by EMA, never answered, never posted...), and whether the practice's lists hold it (an item
in Work now or Waiting, found by _item_index, _line_entries, _covered, _held_as, _line_held), a person decided it, or no item
holds it: a gap. It is the product's own measure of "95% of the recoverable money is on the lists", so it must be right in
both directions: a line wrongly taken out of the gap hides real money from the owner (a silent mistake, the worst kind); a
line wrongly counted sends people after money that is not there. Its rules are meant to be its own reading of the 835s and
EMA's reports, never a copy of detection's code, yet each must agree with what detection (remitwatch/detect.py) and the item
states (remitwatch/states.py) do for the same money. One commit (ce156973) changes states.py, which decides what the billers
see on both hosts.

THE RULES that matter most here (CLAUDE.md has them all): every dollar is accounted for; rules, not a model; a person's
decision is never overwritten by an automatic one; nothing is closed by EMA's claim status alone; patient data never in code,
tests, logs or messages; every caught exception logged (_caught in selfcheck.py); SQL runs on SQLite 3.40 (no unhex, concat,
string_agg, ORDER BY inside an aggregate, IF() and the like) and never names an outer table inside a subquery's ORDER BY; the
serverless compact store keeps only two indexes (ix_lines_claim, ix_claims_pcn), so a per-line lookup on any other column is a
full scan; tests use invented data and run on each store kind the code runs on (the "kind" fixture: file, compact, image).
The test command (run from your worktree): ${TESTCMD}
`

const FIND_SCHEMA = {
  type: 'object',
  properties: {
    area: { type: 'string' },
    findings: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          id: { type: 'string' },
          commit: { type: 'string' },
          file: { type: 'string' },
          line: { type: 'integer' },
          severity: { type: 'string', enum: ['high', 'medium', 'low'] },
          category: { type: 'string', enum: ['hides_money', 'counts_money_not_there', 'owner_rule', 'privacy', 'sql_compat', 'performance', 'test_quality', 'docs_mismatch', 'other'] },
          claim: { type: 'string' },
          failure_scenario: { type: 'string' },
          evidence: { type: 'string' },
          suggested_fix: { type: 'string' },
        },
        required: ['id', 'commit', 'file', 'line', 'severity', 'category', 'claim', 'failure_scenario', 'evidence', 'suggested_fix'],
      },
    },
    checks_run: { type: 'string' },
    notes: { type: 'string' },
  },
  required: ['area', 'findings', 'checks_run', 'notes'],
}

const VERIFY_SCHEMA = {
  type: 'object',
  properties: {
    id: { type: 'string' },
    verdict: { type: 'string', enum: ['confirmed', 'refuted', 'uncertain'] },
    severity: { type: 'string', enum: ['high', 'medium', 'low'] },
    reasons: { type: 'string' },
    test_file: { type: 'string' },
    test_output: { type: 'string' },
    fix: { type: 'string' },
  },
  required: ['id', 'verdict', 'severity', 'reasons', 'test_file', 'test_output', 'fix'],
}


const FINDINGS = [
 {
  "area": "short_payments",
  "id": "short_payments-1",
  "commit": "6088df3a",
  "file": "remitwatch/selfcheck.py",
  "line": 7434,
  "severity": "high",
  "category": "hides_money",
  "claim": "The plan-rate rule (SP1) holds each short line to a 'plan rate' built from as few as 3 lines with 2 in 3 at one amount. It reads that rate under keys detection never uses this way: the claim's group number, the product type and the contract class (split_keys), then base + CLP06 + office state. The count includes the very lines being judged, the PA/NP 85% lines and facility claims, and the first key with any rate wins. So underpaid lines can make their own 'plan rate' and drop out. Lines detection lists also leave the audit's money: Work now underpayments and the owner's SECOND_RATE question. Which lines drop depends on the filing indicator. OPERATIONS.md and the commit's test docstring say this is 'as detection reads it' with 'no item and no money'. Detection lists these lines.",
  "failure_scenario": "(1) A payer allows 99213 $120 on 40 visits. One employer group (REF*1L) has three 99213 visits that year: two allowed $105, one $120. _plan_rate gives the group $105 (2 of 3), so rate = min(120, 105), both $105 visits have no gap, and both are dropped. Detection lists both as UNDERPAID_VS_OWN_RATE $15 in Work now. The audit counts 0 lines and $0; at 0605648b it counted 2 lines and $30. (2) A group has three visits at $102 (which the audit itself reads as the NP 85% cut) and one at $110. The group's rate becomes $102, so the $110 visit's $10 is dropped, though detection lists it. (3) The commit's own test world: 80 visits at $120 in KY offices; six at $108 in group BIG001, contract class 'TEST HMO PLAN' or IN offices; one at $95; one at $91.80. Detection lists SECOND_RATE $72 (the owner's question, Work now) plus UNDERPAID $25 and $28.20, $125.20 in all. At 0605648b the audit counted the same 8 lines and $125.20. At HEAD it counts 1 line, $13, and $0 on the owner's line. (4) The same world filed CLP06 12 instead of CI: the product-type key (PPO, which is the whole payer, rate $120) answers first, so the state and contract-class keys are never read. The audit then counts 7 lines, $97, with $72 on the owner's line. Same payer, same money, a different audit result only because of the filing indicator.",
  "evidence": "Reproduced with invented data on the file, compact and image stores (a scratch test, now removed). Detection (Detector) was run on the file and compact stores for each case. The committed PLAN_CASES test run against 0605648b's selfcheck.py lists the 8 lines totalling $125.20. Code references: selfcheck.py 7286-7289 (_Plans.keys: split_keys(p), then ('s', base, cfi, state)); 7292-7299 (_plan_rate: 3 lines, 2 in 3); 7424-7430 (the third pass counts every no-modifier line of the key, including the short lines being judged, 85% lines and F- claims); 7434-7442 (the first key with a rate breaks the loop; rate = min(base, plan); a line within max($2, 3%) of it, or at a cut of it, is dropped). detect.py 3095-3135 (K12): a line is held only when its OWN amount is on 2 in 3 of 3+ lines of (rate base, CLP06, office state, clinician tier, setting, year, code, part), and on another line. Its only plan is the contract class, it has no key without a state, and it never keys on the group number. SECOND_RATE (a routine amount on 5+ lines) is listed for the owner before K12 is tried. insurer_key.rate_group_of uses a split key only where detection read the plan apart (_plan_schedules: 10+ clean lines, differing on 2+ codes). tests/test_audit_money_rules.py 1773-1789: the docstring says 'as detection reads it ... No item and no money'. Every plan test uses CLP06 CI."
 },
 {
  "area": "short_payments",
  "id": "short_payments-2",
  "commit": "03b9ee4b",
  "file": "remitwatch/selfcheck.py",
  "line": 7331,
  "severity": "medium",
  "category": "hides_money",
  "claim": "_made_up_since counts every later answer to the same bill, date of service and code from the same payer group, not only answers to the short line itself. So a later payment for another lesion or specimen of that code makes up the first line's shortfall, and the line is dropped. Its docstring says it follows states.paid_later_835, but that rule counts only the item's own line (same line control number, or a code billed once) and keeps the item open.",
  "failure_scenario": "Two 11402 excisions on one date of service. Lesion A is allowed $100 against the payer's $150 rate ($50 short). Lesion B (modifier 59) is denied on the same remittance, then paid $75 alone on a later remittance: an appeal or corrected claim for B only, or B rebilled as C002 of the same bill. Detection lists A as UNDERPAID_VS_OWN_RATE $50 in Work now, and the states keep it open. The audit sums the later answers of (bill, date, 11402): $75 is at least 95% of $50, so it calls the shortfall made up and drops it. Result: 0 lines and $0, where e3380684 counted 1 line and $50. The same happens to 88305 billed per specimen, or any code billed as separate lines, whenever another line of the code is paid later. The rule's second test (the newest later payment allowed 99% of the rate) also reads the other line's allowed amount.",
  "evidence": "Reproduced with invented data on the file, compact and image stores. Detection, run on the file and compact stores, lists the $50 item open. If the whole claim is reversed and answered again, A's new line is still counted (correct), so the loss is specific to later answers that cover another line only. selfcheck.py 7331-7343: later = [a for a in facts.answers(key) if a[0] > paid_on and a[2] not in LATER_ANSWER and same group], where key = (bill_of(pcn), date, code). facts.answers reads temp.sc_svc by bill, svc and code, with no line control number or line key test. states.py 3250-3256 same_line: the same REF*6R on the same claim id, or the code billed once or filed paid on another claim, covering the units."
 },
 {
  "area": "denials_writeoffs",
  "id": "denials_writeoffs-1",
  "commit": "e731bc59",
  "file": "remitwatch/selfcheck.py",
  "line": 6336,
  "severity": "high",
  "category": "hides_money",
  "claim": "In _cov_auto_writeoffs, EMA's allowed amount less the insurance money is treated as the patient's share: `moved = max(facts.patient_share(key, grp), max(0, int(e[\"allowed\"]) - int(e[\"ins_paid\"])))`. Nothing checks that any of the charge is actually left for the patient. On a priced denial (the payer priced the line, AMT*B6 > 0, paid $0, and EMA's posting rule wrote the denied money off), allowed minus ins_paid is the denied money itself. got + moved then reaches 80% of the usual amount, and the line is dropped as settled.",
  "failure_scenario": "A Cigna 99214, charged $200, usual $110. The answer priced it at $110, paid $0, and denied it CO-97 (the visit bundled into a biopsy paid on the same claim). Nothing went on the patient. EMA's posting rule wrote the denial off: nonroutine $200, or $110 beside a $90 CO-45 contractual. EMA shows allowed $110, ins_paid $0, balance $0. (a) No 835 on file: the audit counts $0 for the service. Before e731bc59 it counted a $110 auto_written_off_appealable gap. (b) 835 on file, EMA claim Resolved/Paid because the biopsy was paid (EMA's status is claim-level): _cov_denials skips the service on that status, and the write-off rule now drops it too. The audit counts $0 (before: $110). Detection lists this service as EM_BUNDLED_NO_MODIFIER, open, Work now, $110 (D2 _denied_as_priced). So the audit cannot measure this money, and would never show a gap if that item closed wrongly. Bundled visits beside a paid procedure are among the most common dermatology denials.",
  "evidence": "Scratch tests (invented data) on the file, compact and image stores at 0a348cbd. Three shapes return no line at HEAD: EMA-only full-charge write-off; EMA-only CO-45 $90 plus CO-97 $110 of the allowed amount; 835 on file with EMA status paid. With only e731bc59's selfcheck.py change reversed, each returns auto_written_off_appealable 11000. The control with EMA allowed 0 returns the 11000 gap at HEAD. Detection run on the same invented 835 returns EM_BUNDLED_NO_MODIFIER 99214, work_now, 11000. The commit's own test case ema_only_on_the_deductible (EMA allowed $110, CO-97 $90, balance $0, no PR row) expects $0, so its tests lock in this reading. Detection's own EMA rule (stakes.pricing_remainder, C17) settles a line only when ins_paid + pat_paid_joined reaches the allowed amount, meaning the patient actually paid. It reads the allowed amount from ema_line_payments because, in its own words, \"EMA's line total adds it once a row\". ema_lines.allowed (ema_ledger pa_alw) is that per-payer SUM over posting rows, and ema_checks.zero_answer_sql's docstring says EMA repeats the allowed amount on each row. If so, allowed - ins_paid is inflated further, and partly paid write-offs are dropped too."
 },
 {
  "area": "denials_writeoffs",
  "id": "denials_writeoffs-2",
  "commit": "e731bc59",
  "file": "remitwatch/selfcheck.py",
  "line": 6320,
  "severity": "medium",
  "category": "hides_money",
  "claim": "The write-off rule now filters EMA's reasons through the audit's ROUTINE_CARCS, which includes 42 and B6: `codes = {c for c, _cls in rs if c not in ROUTINE_CARCS}; if rs and (not codes or ...): continue`. So a write-off whose only reasons are CO-42 or B6 is dropped. Detection reads these codes differently. detect.IGNORE_CARCS has neither, and EMA's own reason classes (ema_ledger.reason_class, built from IGNORE_CARCS) file both as 'other', a denial reason. The routine-code threshold is therefore not the one detection uses for the same money. A full-charge CO-42 or B6 with $0 paid is a denial that detection lists.",
  "failure_scenario": "Cigna answers a 99214 (charged $200, usual $110) with $0 paid and the whole $200 under CO-B6 (or CO-42), nothing on the patient. B6 can be a plan refusing the service from this type of provider, which billing under the right clinician fixes. EMA's posting rule writes it off. Detection lists it as DENIED_OTHER, open, Work now. The audit counts $0; before e731bc59 the write-off rule counted $110. The 835 denial rule already skipped these reasons (ROUTINE_CARCS has carried 42 and B6 on main), so after this commit no audit rule measures this money. A wrongly closed item of this kind can never show as a gap.",
  "evidence": "Scratch tests (invented data, file/compact/image) at 0a348cbd: EMA-only full-charge CO-42 and CO-B6 write-offs on a 99214 return no line. With e731bc59's code reversed each returns auto_written_off_appealable 11000. Detection on invented 835s returns DENIED_OTHER work_now 11000 (99214, CO-42 $200) and 9000 (11102, CO-B6 $150). selfcheck.ROUTINE_CARCS (line 105) includes \"42\" and \"B6\"; detect.IGNORE_CARCS does not. The case that motivated the commit, co42_alone_beside_a_payment ($40 paid beside a $160 CO-42), is a short payment, not a full-charge denial."
 },
 {
  "area": "denials_writeoffs",
  "id": "denials_writeoffs-3",
  "commit": "37795dc0",
  "file": "remitwatch/selfcheck.py",
  "line": 6361,
  "severity": "low",
  "category": "counts_money_not_there",
  "claim": "The automatic write-off rule decides which G2211 question holds a line by EMA's primary payer name, with no payer id: `who = g2211_who({\"payer_group\": grp, \"payer_name\": e.get(\"payer\")})`. The owner's G2211_DENIED question is keyed by the 835 payer name (detection uses the most common raw 835 name, and _item_index normalizes it). This matters only in the many-payer groups (self-funded plan administrators, Medicare supplement carriers), where the name is part of the key. When EMA's name and the 835's name differ, the open question does not hold the line, and the line is a gap. The write-off rule comes before the denial rule in CATEGORY_ORDER. So when the 835 is on file, this unheld line replaces the denial rule's correctly held line.",
  "failure_scenario": "The 835s name the administrator ZORBLE BENEFIT ADMINISTRATORS (group Self-funded plan TPAs), and EMA's payer list calls it Zorble Benefit Admin. The owner's G2211 question for that administrator and 2026 is open on Work now. A G2211 ($30 charge, usual $16) denied CO-16 and written off by EMA's posting rule shows as a $16 gap held by nothing, with or without the 835 on file. It should be listed on the owner's line. Every such G2211 of that administrator that year is a false gap, which lowers the measured share of recoverable money on the lists.",
  "evidence": "Scratch test at 0a348cbd on the file, compact and image stores. With EMA name ZORBLE BENEFIT ADMINISTRATORS there is no gap. With EMA name Zorble Benefit Admin, the gap list holds ('ZZ00T0501|2026-09-20|G2211', 'auto_written_off_appealable', 1600, no holder), with and without the 835 on file: 6 of 12 cases fail. stakes.g2211_who compares only the letters and digits of the name, so ADMIN and ADMINISTRATORS differ."
 }
]

phase('Verify')
const serious = FINDINGS.filter(f => f.severity !== 'low')
const verdicts = await parallel(serious.map(f => () => { const a = { name: f.area }; return agent(`${CTX}
Another reviewer claims a problem in commit ${f.commit} (area ${a.name}). Your job: PROVE or REFUTE it, as a skeptic.
Default to "refuted" if you cannot make it happen.

The claim (${f.id}, ${f.severity}, ${f.category}): ${f.claim}
Where: ${f.file}:${f.line}
Failure scenario: ${f.failure_scenario}
Their evidence: ${f.evidence}

Write a pytest test with invented data only (no real-looking names, ids, NPIs; use the fixtures' invented values: ZZ00T...
bills, TESTCARE HEALTH, OTHERPLAN HEALTH and the payers existing tests use; build on the helpers in tests/test_audit_money_rules.py,
tests/test_selfcheck.py and tests/test_audit_holdings.py, and the "kind" fixture where the store kind matters) that shows the
wrong figure at ${HEAD}. Save it as ${OUT}/${f.id}/test_${f.id.replace(/-/g, '_')}.py (create the folder; it imports from the
repository's tests package, so run it from your worktree with its path). Run it. Confirmed means the test fails at ${HEAD}
for the reason claimed AND the claimed behaviour is truly wrong by the money and the owner's rules (not just different from
what the reviewer expected). If confirmed, say the smallest fix and check it: apply it in your worktree, see your test pass
and the audit tests still pass, then put the fix's diff in "fix" (do not commit). Set severity to your own judgement.`,
  { label: `verify:${f.id}`, phase: 'Verify', isolation: 'worktree', schema: VERIFY_SCHEMA }) }))

phase('Critic')
const critic = await agent(`${CTX}
Two earlier finders of this review (areas holdings and takebacks) left their findings in plans/progress/money-gaps/review/review_findings_holdings.json and review_findings_takebacks.json (in your worktree at ${HEAD}: read those two files of that folder, and no other); fixes for them are being made on the branch. Read them as part of the review.
A review of the commits between ${MAIN} and ${HEAD} found and verified these (by area):
${JSON.stringify(FINDINGS.map(f => ({ area: f.area, id: f.id, commit: f.commit, severity: f.severity, claim: f.claim, verdict: (verdicts.find(v => v && v.id === f.id) || {}).verdict || 'not verified (low)' })), null, 1)}
You are the completeness critic. What did the review NOT check that could still be wrong in these commits? For example:
interactions between commits (a line held by one rule and counted by another; one line in two kinds), _one_per_kind and the
payer's turn, the audit's totals reconciling across kinds, AUDIT_VERSION and NEW_RULES_WORDS, the docs against the code,
both store kinds and the image, SQLite 3.40, run time on a large store. Check the most likely gaps yourself (read the code,
run what you need), and report each real problem as a finding with a concrete failure scenario; give ids "critic-1"...`,
  { label: 'critic', phase: 'Critic', isolation: 'worktree', schema: FIND_SCHEMA })
return { verdicts: verdicts.filter(Boolean), critic }
