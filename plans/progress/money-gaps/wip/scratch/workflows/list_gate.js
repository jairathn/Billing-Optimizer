export const meta = {
  name: 'list-gate',
  description: 'The release-1 gate for each list fix: an independent reviewer checks the answer to the second review and names every commit that must stay out of release 1',
  phases: [
    { title: 'Gate', detail: 'one reviewer per list branch' },
  ],
}
// args: { groups: [{ name, wt, findings: '<json file: the second review\'s findings>', since: '<the last reviewed commit>' }] }
const S = '/tmp/claude-0/s/930212557688/scratchpad'
const REPO = '/home/user/Billing-Optimizer'
const BASE = '074e68c'
const TESTCMD = "UNSET=$(env | cut -d= -f1 | grep -E '^(ANTHROPIC_BASE_URL|SRFAX_|DROPBOX_|TRIZETTO_|SMTP_|MODMED_|REMITWATCH_)' | sed 's/^/-u /' | tr '\\n' ' '); env $UNSET python3 -m pytest -q -p no:cacheprovider -o tmp_path_retention_policy=failed <files>"
const SCHEMA = {
  type: 'object',
  properties: {
    head: { type: 'string' },
    answered: { type: 'array', items: { type: 'object', properties: { id: { type: 'string' }, severity: { type: 'string' }, status: { type: 'string', enum: ['fixed', 'not_fixed', 'refuted'] }, why: { type: 'string' } }, required: ['id', 'status', 'why'] } },
    leave_out: { type: 'array', items: { type: 'object', properties: { commit: { type: 'string' }, why: { type: 'string' }, reverts_cleanly: { type: 'boolean' } }, required: ['commit', 'why'] } },
    new_findings: { type: 'array', items: { type: 'object', properties: { severity: { type: 'string', enum: ['high', 'medium', 'low'] }, commit: { type: 'string' }, summary: { type: 'string' } }, required: ['severity', 'summary'] } },
    tests_run: { type: 'string' },
  },
  required: ['head', 'answered', 'leave_out', 'tests_run'],
}
const prompt = g => `You are the last gate before RemitWatch's release 1 for one list fix (CLAUDE.md is the project's rules). You are in
a fresh git worktree of your own: FIRST run git checkout -q --detach list/${g.name} (the branch's head; its worktree is ${g.wt}; the
fix's commits: git log --oneline ${BASE}..list/${g.name}). Never push, never change another checkout; commit nothing.
WHY: the practice manager kept finding Work now items that needed no work (already worked, paid by the patient, not owed, a wrong
step or amount). A judge read of 162 items found 56 wrong; this branch fixes some of them in the rules. It has had a review, an
answer, a second review (its findings: ${g.findings}) and an answer to that (the commits after ${g.since}). Nobody has reviewed that
last answer yet. Release 1 ships what is right; anything still wrong waits for release 2.
DO THIS:
1. For each high and medium finding of the second review: is it fixed now, with a test that fails without the fix? (undo, run,
   restore exactly). Say fixed, not_fixed or refuted (the finding was wrong: show why).
2. Read the commits after ${g.since} as a skeptic: right by the money in both directions (an item that needs work now dropped,
   hidden or closed; an item listed that is not owed; a wrong amount, step or date), both hosts (the file store and the compact
   image), a person's decision never overwritten, nothing closed by EMA's status alone. Report any new high or medium finding with
   a concrete case.
3. Name the commits that must stay out of release 1: any commit that a not_fixed high or medium finding, or a new one, is about.
   For each, say whether git revert of it applies cleanly on the branch's head (try it in your own worktree, then reset).
   Keep this list as short as the evidence allows: a commit that is right stays in.
4. Run the test files that cover the branch's changes (git diff --name-only ${BASE}..list/${g.name} -- tests, and the tests of the
   code it changes): ${TESTCMD}. Other agents share this 4-CPU machine: run files in groups, never the whole suite.
Return head, answered, leave_out, new_findings and the tests run.`
const out = await parallel(args.groups.map(g => () => agent(prompt(g), { label: `gate:${g.name}`, phase: 'Gate', isolation: 'worktree', schema: SCHEMA }).then(r => ({ name: g.name, gate: r }))))
return out
