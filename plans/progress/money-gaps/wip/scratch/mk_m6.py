"""Build the last merge's args and script. usage: mk_m6.py <results file name> <second_audit head> <unanswered_detect head> <unposted_detect head> <r1left head> <merge/r2 head> [order,...] [g5-gaps head]
order names the groups to merge now, in order (default the four, then g5_gaps when its head is given)"""
import json, subprocess, sys, re
R='/home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/'
res, sa, ua, up, r1, base = sys.argv[1:7]
g5 = sys.argv[8] if len(sys.argv) > 8 else ''
order = (sys.argv[7] if len(sys.argv) > 7 and sys.argv[7] else 'second_audit,unanswered_detect,unposted_detect,r1_leftovers' + (',g5_gaps' if g5 else '')).split(',')
B = {
 'second_audit': {"branch":"g3-second_audit","group":"second_audit, parts A and B (the weekly audit's second payer: whole-claim postings, a person's other EMA lines, what holds a next payer's line, a second payer's own answers and write-offs, lines the last analysis could not check counted as not checked; and N1's detection half: a voided EMA claim makes no SECONDARY_NOT_BILLED item)","base":"0a348cbd","results":R+res,"key":f"stream 'second_audit_b' (ACCEPT at {sa}; earlier rounds: r2rest_round.json, r2a_round.json in the same folder)","detection":True},
 'unanswered_detect': {"branch":"g2-unanswered_detect","group":"unanswered_detect (detection's claims never answered: NA1 by claim and by line, a person's decision respected by the NO_ANSWER item, Rejected and unsent claims, claims only Production shows)","base":"5a4e0ae9","results":R+res,"key":f"stream 'unanswered_detect' (ACCEPT at {ua}; earlier rounds: r2rest_round.json in the same folder)","detection":True},
 'unposted_detect': {"branch":"g2-unposted_detect","group":"unposted_detect (detection's payments EMA never posted: NP1, NP2, NP4 (a), NP5, NP6, NP10, NP11, NP12, worked payment items that leave once nothing is left to post, two payer families on one check number, re-dated copies of an 835 with no trace number)","base":"5a4e0ae9","results":R+res,"key":f"stream 'unposted_detect' (ACCEPT at {up}; earlier rounds: r2rest_round.json in the same folder)","detection":True},
 'r1_leftovers': {"branch":"g4-r1left","group":"r1_leftovers (release 1's review leftovers: the appeal's own last day in the row, the export, the fax and Ask; a denial with no majority rate never sized at the highest tie; states, story and audit lows)","base":"5a4e0ae9","results":R+res,"key":f"stream 'r1_leftovers' (ACCEPT at {r1}; its builder's record: r2rest_round.json in the same folder)","detection":True},
 'g5_gaps': {"branch":"g5-gaps2","group":"g5_gaps (the weekly audit's lines with no item that are no money: token charges; the payer's own note on a corrected claim, CO-129 with N770; a takeback its payer answered again at another price; the write-off's window by the plan its remittance names; what the patient paid; which of a payer's answers stands, _Answers; second payers' denials, with Medicaid's own rate; a service billed in parts, _paid_elsewhere)","base":"merge/r2 at " + base[:8],"results":R+'g5_review.json',"key":f"the whole file (two skeptics' reviews of g5-gaps, answered at {g5})","detection":False},
}
holds = ("merge/r2 is release 1 (5a4e0ae9) with seven release 2 groups merged on top: takebacks (92e8a68a), g2-unposted (1aff1737), "
 "g3-second_detect (e0596bd1), g-detection (c19f317d), then g-denials, g2-unanswered and g4-critic5 (git log --first-parent --oneline 5a4e0ae9..merge/r2 "
 "names every merge, docs and fix commit). Read their resolutions with git show --remerge-diff <merge>, and the records in "
 f"{R}r2a_merge.json, r2m3_merge.json and r2m5_merge.json. Every behaviour of release 1 and of each branch merged here must hold after your merges.")
notes = ("This is release 2's last merge into merge/r2. Conflicts to expect: g3-second_audit in docs/OPERATIONS.md, detect.py and selfcheck.py (its base is older, "
 "0a348cbd; the merge branch's _cov_* functions, _Facts and _stands have moved since); g2-unanswered_detect in docs/OPERATIONS.md; g4-r1left in detect.py (sizing: _sibling_size, _priced_size, "
 "_zero_paid_worth). Silent clashes to look for: the audit's never-answered rule (g2-unanswered, merged) and detection's new NO_ANSWER rules read one shape one way; the audit's money to post "
 "(g2-unposted, merged) and detection's payment items (g2-unposted_detect) the same; the second payer's rules in detection (g3-second_detect, merged) and in the audit (g3-second_audit); an item signal that is new "
 "in detection must be known to every list of signals (states, story, insights, Ask, settled, the audit's holding rules, selfcheck.HOLDS_FOR and the like).\n"
 "g5-gaps2 (when it is in the list, last) was built on merge/r2 itself, so its conflicts are with the four groups merged just before it, all in selfcheck.py and docs/OPERATIONS.md. NOTE_FIGURES: keep every name of every side "
 "(withdrawn_*, g2211_policy_*, waiting_*, copy_*, second_zero_*, rule_blind_*, repriced_*, answered_*), and the comment above it. _row_notes: keep every side's block. _second_denials: g4-r1left's Medicaid rule (Medicaid as second payer owes no more than its own usual payment; no rate on file, counted "
 "apart as medicaid_second) is in g5-gaps2 word for word, so keep g5-gaps2's version of the function, with whatever g3-second_audit changed in it carried over by intent, and one sentence on the rule in the docstring. g3-second_audit counts a second payer's own $0 answers apart (second_zero_*) and reads who answered at any status: "
 "check that a share is counted apart once, never by both. All of g5-gaps2's tests (tests/test_audit_gaps_with_no_item.py) and g3-second_audit's must pass on the three store kinds.\n"
 "THE VERSION, after the merges and before or in the docs commit, as a commit of its own: release 1 is live with AUDIT_VERSION \"4\", so every release 2 rule gets version \"5\". Set selfcheck.AUDIT_VERSION = \"5\"; "
 "NEW_RULES_WORDS[\"4\"] goes back to exactly what 5a4e0ae9 has (git show 5a4e0ae9:remitwatch/selfcheck.py); everything release 2 added to it since, with this merge's own words, becomes the \"5\" entry (plain English, short; drop a clause that only takes lines out or holds them: "
 "the comment above AUDIT_VERSION says which rules need a version). Split the comment above AUDIT_VERSION the same way (\"4:\" as release 1 has it, then \"5:\"). Update tests/test_money_table.py's pinned version, tests/test_docs.py's check if it names one, docs/TROUBLESHOOTING.md's AUDIT_GAPS entry, "
 "ARCHITECTURE.md and docs/OPERATIONS.md where they say versions or what is new. Check what a stored version 4 audit shows on Results and in the alert after the upgrade (the new_rules path, _version_num, CATEGORY_ROWS' since): add a test if none covers the step from 4 to 5.\n"
 "Two small leftovers for the docs commit if a merged branch did not do them: archive_rules.OWED_BACK_RULES lacks patient_side_credit, overpaid_wait and overpaid_refund (r2rest_round.json, stream 'r1_leftovers', its note 2: read it and do what it says where it is right).")
args = {"tag":"m6","maxReviews":3,"branches":[B[k] for k in order],"holds":holds,"notes":notes}
W='/home/user/Billing-Optimizer/plans/progress/money-gaps/wip/scratch/workflows/'
json.dump(args,open(W+'r2m6_args.json','w'),indent=1)
s=open(W+'merge_r2_1221.js').read()
s=re.sub(r'\bargs\.','ARGS_.',s)
i=s.index('// args:')
s=s[:i]+'const ARGS_ = '+json.dumps(args)+'\n'+s[i:]
for p in (W+'merge_r2_m6.js','/tmp/claude-0/s/878973820359/scratchpad/merge_r2_m6.js'): open(p,'w').write(s)
t=re.sub(r'^export const meta',"const meta",s,flags=re.M)
c='/tmp/claude-0/s/878973820359/scratchpad/chk_m6.mjs'; open(c,'w').write("async function f(args,agent,pipeline,parallel,phase,log){"+t+"\n}\n")
print('syntax', subprocess.run(['node','--check',c],capture_output=True,text=True).returncode, 'args left', len(re.findall(r'(?<![A-Z_a-z])args\.',s)))
