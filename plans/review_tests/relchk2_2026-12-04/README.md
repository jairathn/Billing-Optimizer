# The release check's round-2 tests (4 Dec 2026)

Five failing tests the independent check wrote against `wip/rv-fix` at 054c869, kept here so they are not lost. They are
named `rt_*.py` so a plain `pytest` run does not collect them. Each uses invented data only and runs on both store kinds
(tests/test_sweep_fix3.py's `world` fixture). Run one from the repository's root by naming it:

    python3 -m pytest -q plans/review_tests/relchk2_2026-12-04/rt_r2_f7_medicaid_plan_named_by_brand.py

- `rt_r2_f7_medicaid_plan_named_by_brand.py` fails on main as released: `states._names_medicaid` knows a Medicaid plan
  only by the word MEDICAID. This one is the next fix; move it into tests/ as `test_*.py` with the fix.
- The other four (`named_plan_kind_by_name`, `shared_payer_id`, `other_blue_plan_named`, `named_medicare_other_name`)
  switch the named-payer hold on with an autouse fixture, because the owner switched it off on 4 Dec 2026
  (`states.NAMED_PAYER_HOLDS`). Each fails with the hold on. Fix them before the hold is switched on; until then they
  describe nothing a person sees.

plans/HANDOFF.md ("For the next release", item 6) says what each one finds.
