# amounts-3, unfinished (left out of release 1)

amounts-3 (the release review's amounts area): a rate record of 5 or more lines that agree on no amount sized a denial
by the full charge. Its first answer (521ddced on fix/r1-amounts) read such a record as no rate; review 1 found two
mediums it caused (N1: that also drops DOWNCODE_RATE and CODE_CHANGED items; N2: a year then borrows another year's
rate and calls lines short that the audit does not). The commit was reverted (4ef5c25c) and the answer to N1 and N2 was
stopped part way: `answer2_uncommitted.diff` is its uncommitted change against fix/r1-amounts at the revert's parent (4f2c08b1, where 521ddced is still in),
`test_no_majority_paid_lines.py` its test file (invented data). Both are a starting point for release 2, not reviewed.
The same behaviour is on main, so release 1 ships without making it worse.
