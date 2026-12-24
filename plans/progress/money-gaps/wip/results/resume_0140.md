# Resume here: 24 Dec, 1:40 am Eastern (06:40 UTC). Written 03:50 UTC, at the user's word, before a usage limit

Live: release B (main f138ef93). Nothing of release C is live. The user was told "around midnight Eastern"; it was stopped at 10:50 pm by
the limit, and the last review proved figures that have to be mended first. Tell the user the new time once GitHub's run is started.

## Where the code is
- Worktree .claude/worktrees/rel-c, branch rel-c. Last sound commit: 49e44105 (its two test files passed). On top of it, UNFINISHED:
  94e87080 (my two credit mends and three tests), then the joins of c-fix-x (the independent check only) and of c-fix-k (Ask: the page's
  rule for a price that moved again; it mends the KeyError of the second reviewer's first finding).
- c-fix-m 99ed7b91 ("A price list that moved passes on no old price to a nurse practitioner") is NOT joined: a conflict in
  insurer_map.py. Join it by hand first.
- GitHub's run for this tree has not been started. Privacy scan of 3fe69af6: clean but for two invented test amounts, mended since.

## Still to mend, each with a failing test first (nothing else; no additions)
1. Credits (states.py, once.py, detect.py, selfcheck.py, story.py; tests/test_unposted_offsets.py). In rc/r3_findings.txt, agent a012602e:
   a. another payer's double payment stays owed where the first payer's takeback explains the credit: only where the same payer paid the
      service the same amount twice (test_money_kept_and_released_later_was_not_kept, claim 8). Weekly check alike.
   b. EMA lines whose charge nets to $0 and no payer answered are left out of a credit's sizing; the patient's part stays where EMA names it.
   c. a later $0 refusal that leaves the patient nothing does not set their share (_newest_share, selfcheck._patient_over).
   d. a payer's overpayment counts only as far as something is left after its own takebacks (reason 72, another name of the company).
   e. a share sent at claim level (PR after CLP) is a share.
   f. another payer's earlier $0 refusal is no first payer's answer (_paid_over and the weekly check).
   g. a takeback given back on the same remittance makes no "post the takeback" steps (story.py about 3631).
   After them: run detection on the private copy (SP/once_c.sh, start folder m_b16) and compare: the $197.58, $43.51 and $25.60 credits must
   say what live says; the $36.15 one is the patient's own money; $13.86 is only a posting.
2. Prices (insurer_map.py, alerts.py), agent a2efc058: a. a cut hidden where most payments since are of clinicians with none before
   (_same_clinicians); b. the alert reads second procedures of the day as a cut or a rise (rate_rule: skip is_surgical and about_half);
   c. a plan with 5 to 19 own payments at another price is told last year's list price (newest).
   d. the independent check's case: a price list whose price since stands on 3 or 4 full payments keeps the old price for its other plans.
3. Signs, center, names (agent a283ee6b, in rc/r3_findings.txt): one to mend: the signs' page counts services and calls them visits.
4. Contracts (agent adc2d021): stopped before it reported, about 20 minutes in. Read the end of its transcript, or start the run again with
   resumeFromRunId wf_0402e8cd-c25 (the three finished ones come from the cache).
The six older fixers and the two agents of the center and of the independent check were stopped as well; what they had committed is in rel-c,
but for c-fix-m 99ed7b91. c-fix-g (4 files) and c-fix-r (2 files) hold changes never committed: read them, they may be a rule broken on purpose.
The agent of the center had just reproduced a finding of its own in the app (a contract's form saved over a newer one): see c-fix-c.
The findings marked "next" go into the hand-over's list of what is left.

## Then
Tests of the parts touched, on a snapshot; SP/ci_run.sh (GitHub, four environments, 18 minutes, not across 05:00 UTC); release_scan.sh;
the pages not looked at yet; hand-over, one signed commit on f138ef93, push to main, both sites healthy, the report.

## Open with the user
Asked at 10:43 pm: take commercial, supplement and other plans' credits off the to-do list, into "insurer has to ask", after this release?
Do it only with their yes. Medicare, Medicaid, Medicare Advantage, TRICARE and patients' credits stay as they are.
