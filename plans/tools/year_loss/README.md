# The closed-money analysis of 5 Dec 2026

Development tools, not part of the product. They produced the figures in plans/HANDOFF.md's block of 5 Dec 2026
(night). They run on a private copy of the store, print aggregates only, and never run against the live store or the
state folder. Under the owner's AI-light rule (same block), a practice gets these figures from rules inside the cycle;
the reports to build are listed there.

- fam.py: sorts items into skin substitutes, radiation and the rest (codes.skin_substitute_kind, codes.RADIATION_CODES
  and any code starting with 77). An item with no code takes its bill's lines.
- rr.py: `python3 -I -B rr.py STORE OUT.json`, each item's outcome class (worked or not, back or not, lost, given up).
- bands.py: `python3 -I -B bands.py DIR`, the size bands (worked, back when worked, back with no work) and the
  closed-unworked cutoffs. DIR holds acc10/ (a checkout of the release), an/rr_items.json (from rr.py) and
  an/pw/world.sqlite (the private copy).
- mkbatches.py: groups the private evidence packs (plans/tools/world3/packs.py) into batches for a judge read.
- tally.py: merges a judge read's verdicts by stratum and size cutoff. It reads AN/full/ (read_set.json,
  scope_2025.json, lost.json, fam.json), AN/verify/sample.json and AN/workflows/<run>/journal.jsonl.

The judges' brief, the packs, the batches and the verdicts held claim details, so they stayed private and were not kept.
Do not run a judge read again without the owner's yes (the handoff says why).
