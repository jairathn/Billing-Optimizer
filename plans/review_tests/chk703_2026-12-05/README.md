# The check of build 1 and build 2 (5 Dec 2026)

Build 1 is the owner's rule of 5 Dec: a line the payer allowed below its own rate, with all of the allowed amount on the
patient's deductible, coinsurance or copay (paid $0), is listed at the gap. Build 2 is the owner's E/M-25 item for every
E/M code the payer halves with modifier 25, priced at the clinician tier's rate.

Build 2 passed the check and ships. Build 1 ships held: `detect.ON_PATIENT_RATE = False`, so `_on_patient` gives None and
no line is rated on the patient, as before 5 Dec. Its own tests (tests/test_rate_to_patient.py,
tests/test_rate_to_patient_plan.py) turn the rule on; one test there checks the release holds it.

Why it is held. On the Nov 24 copy, judges read the 55 items build 1 added: 47 were at the patient's own plan's amount (a
narrow network or marketplace plan of the payer with a schedule of its own), not short. The plan rule now in the code
(`_plan_amount_repeats`: another bill of the line's plan, by contract class or group number, was allowed the same amount,
or double it for a later procedure, and that amount is more common in the plan than the payer's rate) removes those 47 and
keeps 6 of the 8 the judges confirmed, about $259. The independent check then found the problems below. Fixing all of them
is worth more than the $259 the rule finds on the Nov 24 data, so the rule waits.

`rt_chk703.py` holds the check's tests (named `rt_*` so a plain `pytest` run does not collect them; invented data only;
both store kinds). With the rule on, 12 of the 13 still fail (24 cases); the plan rule fixes number 3. Turn the rule on
only when all 13 pass, then measure on a private copy and have the items read again.

High (wrong money or a wrong item):
1. A later answer paying the same allowed amount counts as a recovery of the gap (archive_rules.units_split's zero-paid
   path; `_on_patient_superseded` does not treat a later paying answer as replacing the first).
2. A second payer's answer (claim status 1 with OA-23) on the first payer's leftover deductible is rated as that payer
   allowing below its rate (the rule never calls `_after_other_payer`).
3. A plan whose lines all go to the deductible becomes one item per line (fixed by the plan rule).
4. A capitated visit (CO-24, the copay as its allowed amount) is listed (`_on_patient` ignores every other reason on the
   line; `detect._to_patient` already rejects such lines).
5. The same allowed amount split another way between deductible and coinsurance makes two items
   (`_on_patient_superseded` needs the exact same split).
6. A copy of the payer's answer after a person's appeal becomes a second, unworked item.
7. A person's appealed multiple-procedure item drops off the list when the payer answers again (`worked_underpaid` holds
   only UNDERPAID_VS_OWN_RATE lines).

Medium (wrong words or a wrong step):
8. stakes.settle_em25's share of halved visits leaves out visits on the deductible (this moves items).
9. The letter's body still asks the payer to pay the difference; the MPPR letter says "paid at" for a line paid $0.
10. An add-on cut by CO-59 on the patient carries no cost share (the third MPPR_EXCESS path).
11. Rebuilt titles (`_rank_day`, `_every_procedure_cut`, the same-claim highest-valued title, the facility rebuild in
    `_settle_mppr_candidates`) lose "all of it on the patient's ...".
12. The drawer's verdict says "Paid short" for a line paid $0 (story._short_sentence).
13. A visit on the deductible allowed exactly a lower level's rate gets a rate request, not a downcode appeal (the
    DOWNCODE_RATE check is gated on a payment).

Low (no test): the $2 floor still applies on the cross-claim MPPR paths (`_rank_day`'s `enough`, `_every_procedure_cut`,
the facility fallback, which also says "paid its facility rate"); one reversal retires both of two identical lines of a
code, bill and day in `_on_patient_superseded`; the `_svc_by_payer` index is held for the whole run (memory on the 2 GB
serverless function).

## Mended (7 Dec 2026, branch wip/build1-chk703)

All 13 pass with the rule on, and the rule is switched on (`detect.ON_PATIENT_RATE = True`). tests/test_build1_chk703.py
holds each test, numbered as above, with guards of its own: a person's appealed item answered again at the same amount and
paid (no recovery, no second item, and its state no longer says to mark it Paid), a later answer at another amount still
short of the rate (one item, at its gap), a later payment at the rate (the item closes with the gap recovered, never read as
a possible overpayment), no fresh item beside an appealed multiple-procedure item, the same claim's, a facility rate's and
the cut day's titles (11), a paid add-on's letter, and a downcode's cost share, letter and plan amount (13). What changed, by number:

1, 5. A later answer of the service at the same allowed amount replaces the first (`_on_patient_superseded`): one that pays,
   or one on the patient however it splits the cost share; so does one at another amount still short of the rate (one at the
   rate leaves the item to rule 4, which closes it with what came in). archive_rules.units_split leaves a line on the
   patient to rule 4, rule 4 reads the patient's share from the payer's newer answer, and states.paid_proof counts only what
   the payer allowed above the item's own allowed amount.
2, 4. `_pt_share` rates no answer processed after another payer's (`_after_other_payer`); `_on_patient` rates no line with
   a reason beside the payer's pricing and the cost share, as `_to_patient` reads one (archive_rules._on_patient the same).
6, 7. A person's rate item of any of the three signals (worked_rate_lines) keeps its line, and carries the payer's later
   answers of the service (`_carried_by_worked`): they make no item of their own.
8. stakes.settle_em25 counts the visits on the patient the rate rules read (`pt_lines`) among the payer's visits.
9, 10. The letter of a line on the patient asks for a reprocess in its body too and says "allowed at"; the add-on cut by
   CO-59 carries the cost share, and an add-on's letter reads as an add-on's.
11. The four rebuilt titles keep the words; the top procedure's item of a cut day carries that line's own cost share.
12. The drawer's verdict of a line on the patient says it was allowed below the rate and paid $0.
13. DOWNCODE_RATE reads a visit on the patient too (never at its plan's own amount: the plan rule reads it first),
   carries its cost share, and its letter asks for a reprocess.

Low: the service index is now built only for services with a line paid $0 with an allowed amount or a worked rate item,
and let go when the line rules end. The $2 floor on the cross-claim paths and one reversal retiring two identical lines
are left as they were. Before a release: measure on a private copy, and have the items read again (the owner's yes first).
