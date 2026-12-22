"""Write release 3's block into q-owner's plans/HANDOFF.md. Figures come from the command line: NAME=value."""
import sys, re
P = '/home/user/Billing-Optimizer/.claude/worktrees/q-owner/plans/HANDOFF.md'
v = dict(a.split('=', 1) for a in sys.argv[1:])
s = open(P, encoding='utf-8').read()
def once(a, b):
    global s
    assert s.count(a) == 1, (s.count(a), a[:80]); s = s.replace(a, b)
once('''Last updated: 22 Dec 2026, 09:20 UTC (the "Now" block: release 2 is live on both sites; a faster analysis for the Vercel site
follows it; what is left waits on the owner's answers).''',
f'''Last updated: {v['WHEN']} (the "Now" block: release 3, the owner's eight answers, goes live; the Vercel site is being retired).''')
new = f'''### Now ({v['WHEN']}, session on `claude/epic-davinci-imb6tj`): release 3, the owner's eight answers

**Start here.** The owner answered every question of the block below on 22 Dec, and release 3 builds the answers. It goes to main as one
commit once every check passed (the owner's rule: "Release when all checks pass"); /api/health says whether the server runs it. The next
session reads this block, then `plans/progress/money-gaps.md` on the work branch (its newest "Resume here").

**The owner's answers, in their words, and what the software does now:**
1. Kentucky Medicaid takebacks stay on the list 12 months: "yes". The item says both windows: dispute it within 30 days, or send a
   corrected or new claim within 12 months of the service. Past the first, only the second.
2. List payments 3 to 5 percent short: "Yes but make sure 100% they haven't been paid elsewhere like patient portion secondary insurance
   etc". Listed from 3 percent and $1. Everybody's money on the service counts (the payer's later answers, the next insurers, the patient,
   the claim's other lines of the code): the item closes where it reaches what the service is worth, else it asks only for the rest.
3. "Bundled" cuts on lines paid in part: "Yes and explain the cuts clearly for a biller to read it and not think it was just "fine"".
   A new item (BUNDLED_IN_PART, remitwatch/part_cut.py): what was cut, for which service of that day, why it looks like an ordinary
   write-down, when it is right, and which modifier the claim lacked. A person reads the visit note before anything is sent.
4. A Medicaid missing-referral denial whose plan has few payments that disagree: "Whatever you think is best". Sized at their middle.
5. Small amounts: "I think we should include it all in case we get to a future where AI can send the appeals, then chasing even $1 is
   worth it". One floor of $1 everywhere. A denial asks for what was refused there, never for the whole visit.
6. A copy refused as a duplicate (CO-18) opens no new window: "Yes". It was so already; tests hold it now.
7. A bill the first payer put wholly on the patient (a deductible) with a second payer on file that never answered: "Yes". Listed, ranked
   by what that second payer did with this patient's last such bill, else by its own record.
8. The Vercel site: "We're retiring the Vercel site". docs/SERVER_RUNBOOK.md, "Turning the Vercel site off", has the steps. Its owner turns
   it off, nobody else. Nothing is left on it to move: its journal is empty and the last work recorded there is of 13 Nov, before the move.
   Until it is off, main still deploys it, so its code and tests stay. When it is off, they can go: `vercel.json`, `api/`, cloud.py's cycle
   and the compact image, and the Python 3.11 test environment.

**What it measured** (the private world of 11 Dec; what was live, then release 3):
{v['MEASURE']}
- An earlier note said 24 of the lines missed waited on question 2. They did not: 20 were mistakes of the weekly check itself (fixed), 3
  were payments 3 to 4.4 percent short ($66) and one a bundled cut ($130).

**The review:** four readers who tried to refute the answers found 48 problems, and one more read the fixes together and found nine. All that
can meet a real claim were fixed, each with a test. The worst was older than this release: when a payer refused a claim whole, naming no
service, and paid it later, the item closed on a bare date, the self-check found no proof (`closure_proof`) and held the whole list from
that run on. A closing now names its payment. If the server's list had stopped changing before this release, look for that check in its
runs first; the release's first run lets it go. Known and left, each named here so that nobody finds it as a surprise:
{v['LIMITS']}

**The checks:** {v['CHECKS']}

**GitHub's test run no longer starts by itself.** tests.yml runs only when a person starts it (Actions, "tests", Run workflow), with a time
limit. The suite runs in the session's own container before each release (CLAUDE.md, "Tests"). The server's deploy waits for no check of
GitHub's: what is on main is what runs, so nothing goes to main before every check passed.

**Next, in this order:**
- The insurer map's own pages (the owner, 22 Dec: "We have to move on to the insurer map soon"). They are designed: on the work branch,
  `plans/progress/insurer-map-pages.md` (what each page shows, the tables, the units to build and their tests), and their building has begun
  there. The map's first part, the rates by product and plan, has been live since 8 Dec (plans/progress/insurer-map.md). The fee schedules
  of the practice's payer contracts come from the owner later; until then the pages show what each plan really pays.
- Payments a payer took back in part (a repricing, by an entry at the end of a remittance): counted on the Data tab, on no list. On the
  private copy 54 payments, $3,242; 16 of them are now below the payer's usual amount, by $1,340. The owner's fifth answer covers them.
- The lines the weekly check still counts as missed ({v['MISSED']} on the private copy): scattered, most for a reason of their own. The
  largest group is 15 G6001 lines of one Medicare Advantage plan that wanted a prior authorization (it paid that code almost never, so
  the check puts no dollars on them).
- Payments of several units on one line, never compared with the usual amount (the known limits above).
- When the owner says the Vercel site is off: take its parts out of the code, the tests and the documents.
- The list "Left, and known" of the block below still stands, but for what the answers above changed.

### Earlier on 22 Dec (09:20 UTC, same session): release 2 is live; what is left waits on the owner's answers
'''
once('''### Now (22 Dec 2026, 09:20 UTC, session on `claude/epic-davinci-imb6tj`): release 2 is live; what is left waits on the owner's answers
''', new)
once('''  dollars, where a line has a size, 61.4% then 95.6%). For 95% by lines about 51 more must be named or settled; 24 of the
  lines missed wait on question 2 below.''', '''  dollars, where a line has a size, 61.4% then 95.6%). For 95% by lines about 51 more must be named or settled.''')
once('''**The owner's questions** (each keeps today's behaviour until answered):''', '''**The owner's questions** (1 to 7 were answered on 22 Dec: the block above; 8 still stands):''')
# the Vercel paragraph: history now
a = s.index('**The Vercel site** (as in release 1, found while timing release 2).'); b = s.index('**Private files** (never in git): the private download (the judge', a)
s = s[:a] + '''**The Vercel site** is being retired (the block above). Its analysis was last run on 24 Nov, and a run of release 2 no longer finished
within its 300 seconds; nothing more is built for it.

''' + s[b:]
open(P, 'w', encoding='utf-8').write(s)
print('written', len(new.split('\\n')), 'lines')
