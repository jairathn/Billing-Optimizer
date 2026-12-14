# probes: aggregate questions asked of a private world copy

Private data never enters git. Each probe reads a world copy measured with `plans/tools/world3/measure.sh` (`KEEP_COPY=1`)
and prints aggregates only: counts, dollars, finding ids, signals, rules and payer groups. Never names, claim ids, member
ids or dates of one claim. Run each with `python3 -I -B`, never from inside the private folder.

- `compare_items.py BASE NEW [IGNORE_COLS]`: column by column, how many items differ between two measured copies.
- `trace_moves.py BASE NEW`: items whose state, rule, amount or presence moved, grouped by signal, state and rule.
- `first_screen.py TREE WORLD LEDGER TMP N [likely|value]`: the default Worklist's first N items, as the page orders them,
  each classed against EMA's own reports, with flags and chances. This is the "what does the biller see first" check.
- `audit_probe.py TREE WORLD LEDGER 2026-11-24 TMP > out.json`: runs the weekly self-audit on the copy (it writes the
  audit's own tables there) and prints its figures: coverage, precision, money on the table by kind, gaps.
- `gap_holdings.py TREE WORLD [CATEGORY ...]`: after audit_probe, the newest audit's gap lines kind by kind, by how
  RemitWatch holds each line (no item, or the item it set aside by itself: its signal, state, state rule and status), by
  the code's family, code and payer group. The first check of a kind's gap against the money: a line an item holds under
  a rule is a disagreement between the audit and that rule; a line with no item is a missing rule or an audit overcount.
- `unposted_by_check.py TREE WORLD LEDGER`: after audit_probe, judges the audit's never-posted lines by whole checks
  (EMA's postings under the check's number against the 835's claims under it). This found the $74,853 the audit
  overcounted on 8 Dec (fixed in 956a2ed).
- `paid_elsewhere_stages.py TREE WORLD`: how many Work now denials pass each step of states._paid_elsewhere (the rule
  paid_on_corrected_claim reads), to see where candidates drop out.
- `list_check.py TREE WORLD LEDGER [TODAY]`: an independent check of the billers' Work now (the owner's line left out),
  without the app's own state rules: for each item, the signs a biller finds in EMA before working it (the patient paid
  it, on the line or that day on a line the ledger could not tie to a claim; the gap is the patient's share on the 835; a
  billing note, an EMA claim action, a claim sent again or a later remittance after the payer's answer; EMA's line closed
  or moved to the patient) and whether the claim can be found in EMA (a claim id in EMA's shape, a name on the
  remittance, EMA's own link). Counts and dollars by sign and by signal. A sign is a lead to read, not a verdict: each
  one that is common gets read on a few items, then a rule and its tests.
