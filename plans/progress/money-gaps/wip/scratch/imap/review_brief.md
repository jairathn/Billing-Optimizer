# Reviewing the insurer map before its release: rules for every reviewer

What is reviewed: the Insurers page and everything under it, in the tree named in your task (a snapshot; nobody changes it while you
read). Against what: `git -C /home/user/Billing-Optimizer/.claude/worktrees/im-6 diff 1e66c1d4 d36f60aa` shows exactly what is new (the rest
is a release that has passed its own review: a fault you find there counts only if the map meets it). Read first: CLAUDE.md, the design
/tmp/claude-0/s/878973820359/scratchpad/imap/design.md, docs/OPERATIONS.md "The Insurers tab", ARCHITECTURE.md "The insurer map".

Five rules differ from the design on purpose. They are decided; check that they are carried out right everywhere, not whether to have them:
1. A price on 5 to 19 payments counts in a plan's percent, its gain, the middle of the other insurers and who pays the least, where at
   least 60 percent of those payments are one amount (`insurer_map_read._told`). A price that is printed, exported or given to Ask still
   needs 20 payments and 11 patients.
2. The comparison price is held to the practice's own average charge for the code, and never under what the plan already pays:
   min(Q, max(average charge, P)).
3. The first box names an insurer's commercial plans together, or its Medicare Advantage plans together, not one plan (`_lead`), with
   the same percent and dollars as "Raise the rates" (`levers`).
4. Who billed a line. A line whose remittance names no person (no number, or the practice's own number: `activity.identify_people` says
   who is a person) takes the clinician of the claim's latest 837, a physician too (`_Build._clinicians`, `Detector.clinicians_sent`:
   a replacement before the original, never a void; the line's own clinician, else the claim's). Detection itself still reads those lines
   as before: the map alone uses this.
5. A price list's record with such lines behind it (or with lines of a surgery center's own claim) is read again "the same way" detection
   read it, with those clinicians and without the center's lines, except in a year whose bills the archive took.

## Your job
Try to break it. A finding is a wrong figure shown, money that vanishes or is counted twice, a name or figure somebody may not see, a page
or an analysis that stops, a sentence that is not true, or a test that would not notice the rule it is about being broken. Reproduce every
finding with invented data (a small script or test in your scratch folder), and report what you ran and what it printed. No finding from
reading alone, unless you say that it is unproven. No style remarks, no wishes, no "could be nicer". At most 8 findings, the worst first.
If a part holds, say in one line how you tried to break it: that is worth as much.

## Limits
- You review; you fix nothing. Never edit the tree, never commit, push, stash, or touch another worktree or branch.
- Scratch files only in the folder named in your task. Delete them when done, by their literal path. Disk is short.
- Invented data only, amounts included. Never open /root/rw-priv or any other private folder.
- Start each shell command with `cd <the tree> &&`. Commands under two minutes; one pytest process at a time, only the files you need:
  TMPDIR=<your scratch folder> PYTHONDONTWRITEBYTECODE=1 nice -n 15 timeout 110 python3 -m pytest -q -p no:cacheprovider -o addopts="" <file>
- No live site, no network, no mail, no fax, no AI call.
- Plain words in what you return.
