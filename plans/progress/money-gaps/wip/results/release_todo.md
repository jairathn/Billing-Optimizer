# Release 2: to do at the release (kept as the merges land)

- AUDIT_VERSION: version "4" is live on main since release 1, so release 2 raises it to "5" and moves every release 2 rule's
  words from NEW_RULES_WORDS["4"] to a "5" entry (takebacks, g2-unposted's NP7, NP12, NP-L, and each later merge's), with
  test_money_table, the comment above AUDIT_VERSION and TROUBLESHOOTING's AUDIT_GAPS entry updated. Named by the review of
  the takebacks merge (L2) and of the second merge (L1, r2m3_merge.json).
- The takebacks merger's note: docstrings name a real administrator pair; the release review confirms it is allowed.
- Detection's private counts (r2b_round.json, stream detection, notes): M1, the CO-16 twin, L2's raised cents.
- Denials' and unanswered's counts on real data (their answers' notes).
- Denials (ACCEPT at dedf25a5, r2c_round.json): lows left open WB, PL (over-lists), LT (test gap), DN9 follow-up (1) and L1
  (a claim with no lines is not sized: a design of its own, with AUDIT_VERSION), void_takebacks. Owner question to add:
  does a copy denial (CO-18) of a resend open a new window? Counts on real data: W, LDUP, N1, GD2-A, L1, the prev-and-later shape.
- Unanswered (ACCEPT at e200996c, r2c_round.json): lows NEW-4, NEW-5 and round 2's residuals. Counts on real data: the
  answers' notes (837-pass lines moved, exports' status moves, gave_up lines now counted).
- critic5 (ACCEPT at 33f08d9d in wf_d760eb14-afe).
