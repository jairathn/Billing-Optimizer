# Insurer map: build progress (branch `wip/insurer-map`)

The partner's ask: classify each insurer into its products, plans and networks, and pin down the fee each pays, down to
one clinician at one office. It is built from a design written on a measured profile of the practice's data. The design
and the profile are private (the session's scratchpad, `imap/design.md` and `imap/ground.md`): nothing practice-specific
goes into the repository, tests use invented payers, plans, groups, NPIs and offices only, and the private numbers stay
in the private folder. Phase 1 only, rules only, the same on both hosts. One section per build unit, in build order;
each says what it built, its tests, its break checks, the suites run and what is left.

Worktree: `<scratchpad>/fx/imap` on `wip/insurer-map`, from 52cf5eb. Never pushed from a unit; the integrator merges.

## Unit 1: the insurer product key (`remitwatch/insurer_key.py`), done

Commits: 7674aff (module, tests, rules hash), f77f9a9 (one plan, one rate base), cd1ab06 (docs), 0b78bd8 (two more
tests), 3bb1cbd (a dead guard removed), d563bb2 (comments stand alone; a supplement group's stem), 85ff946 (the order of
rules 6 and 7 pinned; why MA reads as Medicare Advantage), 83c3fae (the docs name corrected bases by their form, not by
payer), and this note. The unit's first builder was stopped by a machine restart while its last suite runs were going;
a second builder reviewed the branch, added 85ff946 and 83c3fae, ran the break checks again and all four environments,
and wrote this note.

### What it is

A pure module (no database, no settings, nothing learned from the data) that says which insurer product a remittance
line belongs to and which rate base its fees are read in. Nothing reads it yet: detection does from unit 3.

- `InsurerProduct` (namedtuple): `family, lob, ptype, named, named_kind, cc_label, employer_label, filed_as, rate_base,
  rate_kind, employer_pooled`. The product itself is `product_key(p)` = (family, lob, type, contract class label,
  employer label); how a line was filed and the base it is read in are not part of it (`product_id`: 16 hex of it).
- `product_of(payer_name, cfi, contract_class, group_number, payer_id, *, source="835", sbr03=None, patients=None,
  group_kind=None)`. Sources: "835"; "837" (a claim no payer answered: SBR09 as cfi, SBR03 as the group); "ema" (an
  EMA-only claim: `group_kind` is `ema_reports.payer_group_of`'s answer, else the name rules; no CLP06, contract class or
  type). `patients`: distinct patients carrying the contract class (`patients_per_cc` over (contract class, patient key)
  pairs, one per claim; the caller uses `detect.patient_keys`).
- Line of business, the first rule that applies: 1 a VA network payer id; 2 `codes.FIXED_KIND_GROUPS` (Ambetter): the
  name's kind; 3 a Medicare carrier by name; 4 a supplement word (SUPPLEMENT, MEDSUPP, MEDIGAP); 5 a Medicaid word
  (MEDICAID, CAPITATED), fee for service for a state's own program (`STATE_MEDICAID`), else managed care; 6 a Medicare
  word (MEDICARE, MCARE, ADVANTAGE as parts of words, MA whole), unless the payer is a supplement carrier, TRICARE, the
  VA or a state's own Medicaid; 7 the Federal Employee Program (`codes.FEP_PLAN`), and in the Anthem family a BlueCard
  plan (`codes.ANTHEM_HOME_PLAN`); 8 CLP06 16, MC, CH, TV, VA; 9 the name's kind.
- Rate base: `codes.payer_group_kind`'s group and kind for every line whose contract class names no line of business
  (rules 4 to 7 did not fire). Where it names one, the payer's base for that kind, named from the group's stem
  (`_corrected_base`: "Humana" and a Medicare word give "Humana Medicare Advantage"; Anthem filed MC with a Medicare word
  gives "Anthem / BCBS Medicare Advantage"; a supplement goes to "<group> Medicare Supplement" unless the group is a
  supplement group already; the Federal Employee Program and BlueCard stay in the commercial group).
- `filed_as`: CLP06's label (`ratebook.PLAN`) where the contract class names another kind than CLP06 and the name give,
  and CLP06 states a kind (`CFI_STATES`).
- Type: the first of PPO, HMO, POS, EPO, INDEMNITY as a whole word; else CLP06 (`CFI_TYPE`: 12, 13, 14, 15, HM, MB, MA).
- Named or coded: shown as text only with no run of 4 digits, at most 50 characters, and a product word
  (`PRODUCT_WORDS`) or `NAME_MIN_PATIENTS` = 10 patients. The contract class is normalized first (`normalize_cc`: NFKC,
  upper case, each run of spaces and punctuation one space, trimmed).
- Employer group: REF*1L, else SBR03; none for the Medicare family or a state's own Medicaid. `employer_pooled` when it
  has `EMPLOYER_POOL_MIN` = 5 characters or more.
- Labels: `split_label(dim, value)` = fix7c's form (letter and 8 hex of SHA-256 of "dim|value"), the same on both hosts;
  `keyed_label(salt, dim, value)` = "#" and 6 hex of HMAC-SHA256 with the store's salt; `label_display(salt, label)` keys
  the internal label. `display_label(p, salt=None, *, short=False)`, `split_display(base, dim, p, salt=None)`,
  `schedule_label(rate_group, splits)`.
- Splits, for unit 4: `split_keys(p)` gives the keys in reading order: ("g", family, lob, employer label) when pooled,
  else ("g", rate base, employer label); ("t", rate base, type); ("c", rate base, contract class label). Detection fills
  `{key: Split(rate_group, dim, display)}`; `rate_group_of(p, splits)` takes the first key found, else the rate base;
  `rate_group(base, label)` and `rate_group_parts(rg)` keep the `<base>#plan:<label>` form (`PLAN_SEP` = detect's).
- Families: `FAMILY_OF` maps every group the name rules give except the two groups of many payers (each payer its own
  family: its name, title case, spaces collapsed) and "Medicaid (other)" (its own family, read as managed care);
  "VA Community Care" is "VA", the same family the VA payer ids give.
- Network signals (map only; detect's item sets unchanged): `SIGNALS`, `SIGNAL_CARCS`, `SIGNAL_RARCS`,
  `OON_COINSURANCE_SHARE` = 0.40, `signals_of(carcs, rarcs)`, `oon_level(coinsurance, allowed)`.
- `detect.RULE_FILES` gains "insurer_key.py" (DETECT_RULES stays "2.12": unit 3 makes it "2.13" when detection reads
  the key). ARCHITECTURE.md: the section "Insurer products" and the rules-version sentence; README.md's layout.

### Where the build departs from the design's letter (each pinned by a test)

1. One plan, one rate base. The design keeps `payer_group_kind`'s group whenever the line of business agrees with the
   name's kind refined by CLP06. That group names a payer group for two kinds when the name and CLP06 disagree ("Humana
   Medicare Advantage Medicaid": the Medicare Advantage payer name filed MC), so a Medicaid plan would sit in two bases
   by the payer name on its remittance. Built: where the contract class decides the line of business, the base is named
   from the group's stem (a group named for another kind loses those words: " Medicare Advantage", " Medicaid",
   " Medicare Supplement"), which equals today's group except for such doubled names. On the private copy only a small
   number of lines move (one family's Medicaid plan under its Medicare Advantage payer name joins the plan's other lines).
   `test_one_plan_reaches_one_rate_base_under_each_of_its_payers_names`, the Cigna case of
   `test_the_rate_base_for_every_corrected_kind`. A group whose stem is no group of its own (a Medicare Advantage group
   named apart from its family's commercial group) would get a new base name from the stem; no line of the private copy
   is such a case (checked over every live line).
2. Rule 6's exceptions add the VA and a state's own Medicaid to supplement and TRICARE carriers (a Medicare word in a
   crossover's contract class). On the private copy no line of a state's own Medicaid carries a contract class and no
   line reaches the VA family, so no line moves by it there.
   `test_the_va_and_a_states_own_medicaid_never_sell_a_medicare_advantage_plan`.
3. "Filed as" compares kinds: the Federal Employee Program and BlueCard are commercial, so FEP filed 12 is not "filed as
   PPO"; a supplement carrier's supplement filed 15 is not "filed as Indemnity" (its name already says supplement); an
   indicator that states no kind (ZZ, OF, 17, WC, none) never makes a line "filed as" anything.
   `test_a_filing_indicator_that_states_no_line_of_business_is_not_filed_as_anything`, the supplement and FEP tests.
4. The page's "#" label is keyed on the internal split label, not on the raw value: a page needs no raw value to name a
   group or a coded plan (the dashboard's copy holds none), and two values detection reads as one get one label.
   Unreadable without the store's salt, as designed. `keyed_label(salt, dim, value)` keeps the design's signature.
5. A contract class longer than 50 characters (X12's REF maximum) is coded, never shown.
6. `InsurerProduct` gains `employer_pooled`: the 5-character rule needs the group's length, which the product never
   holds (it holds labels only).
7. The c split label is taken on the normalized contract class. A value already in normal form keeps fix7c's label; a
   punctuated one gets a new label when unit 4 reads splits through the key (the relisted route of unit 5 covers it).

One reading of the design's order is worth knowing: MA is also Massachusetts' code, so a BlueCard plan named "MA ..."
is read as Medicare Advantage (rule 6 before rule 7). The module's comment says why and what to do if one shows up;
`test_a_medicare_word_comes_before_the_bluecard_words` pins the order.

### Owner questions left open (code comments where an answer changes a default)

- Question 5 (should windows follow the contract class's line of business): the key corrects the rate base only; windows
  and routes keep `codes.payer_group_kind` (comment in `product_of`).
- Question 11 (the name of the employer plan paid through two administrators): a pooled group is named "<family> <line
  of business>, group #xxxxxx" (comment in `split_display`).

### Measured on the private copy (aggregates only; the copy is deleted)

Run by the first builder on a private copy of the 24 Nov world (`imap/key_measure.py`; its output, with every count, is
`imap/key_measure.out` in the private folder: unit 3's measurement should start from those figures).

- Cost: the key once per distinct (payer name, CLP06, contract class, group number, payer id) tuple over every live 835
  line, a few thousand tuples. The whole script, reading every line included, took about 8 s and peaked under 50 MB: the
  key itself is well inside unit 3's budget (40 MB and 10 s added).
- Named or coded: most contract-class lines are named by a product word; a smaller share by patients alone (values each
  carried by 10 patients or more, none with a digit: plan and employer-plan names). Most coded values are carried by one
  patient each: the member-level numbers the rule keeps as labels.
- Corrections: the contract class moves a few thousand primary lines to another rate base, and many more secondary lines
  (mostly one family's Medicare supplement payments). Two of the design's expected corrections do not occur as such (a
  family's Medicare plans filed as PPO or indemnity; a Medicaid plan filed as PPO): the counts the design gives for them
  belong to other rows of its profile. So the contract class corrects fewer primary lines than the design estimates.
- The word rules on real values: the whole word MA alone decides no line; ADVANTAGE without MEDICARE or MCARE decides
  only lines already filed 16; no contract class of the BlueCard rule's family starts with MA.
- Employer groups: the pooled groups that span two rate bases all lie within one family's commercial plans, across its
  two plan administrators (the case the design pools for).
- Families: one supplement carrier that sends two spellings of its name shows as two families (the design's choice: a
  payer of a group of many payers is its own family by its own name; a name rule per carrier would join them).
- Checked again by the second builder over every live line (`imap/key_measure4.py`, a fresh private copy, about 2 s, the
  copy deleted): no line of a state's own Medicaid carries a contract class and no line reaches the VA family; no
  corrected rate base is a stem that is no group (the few corrected bases that are no name rule's group are unknown
  payers' own names with the kind's words, as `payer_group_kind` names them); no contract class holds both a Medicare
  word and the Federal Employee Program or BlueCard words, nor both of those, so the order of rules 6 and 7 decides no
  line today.

### Tests

`tests/test_insurer_key.py`, invented data only. 36 test functions, 76 cases:
- line of business, each rule in its order: `test_a_medicare_word_in_the_contract_class_is_medicare_advantage_whatever_clp06_says`
  (12, 13, HM, 15, MC), `test_each_medicare_word_and_ma_only_as_a_whole_word`, `test_a_supplement_word_comes_before_a_medicare_word`,
  `test_a_medicaid_word_comes_before_clp06_12_and_before_a_medicare_word`,
  `test_the_federal_employee_program_is_its_own_line_of_business_in_the_commercial_rate_base` (read before the BlueCard
  words too), `test_bluecard_only_in_the_anthem_family`, `test_a_medicare_word_comes_before_the_bluecard_words`,
  `test_a_va_payer_id_comes_before_everything`, `test_ambetter_is_commercial_whatever_clp06_or_the_plan_says`,
  `test_a_medicare_carriers_mb_stays_medicare_and_a_supplement_carriers_mb_stays_supplement`,
  `test_the_va_and_a_states_own_medicaid_never_sell_a_medicare_advantage_plan`,
  `test_with_no_contract_class_clp06_then_the_names_kind_decide` (15 cases);
- "filed as": `test_a_filing_indicator_that_states_no_line_of_business_is_not_filed_as_anything` (ZZ, OF, 17, WC, none,
  empty, malformed);
- rate base: `test_with_no_contract_class_the_rate_base_is_todays_group_for_every_name_and_clp06` (35 invented names
  reaching every name rule, an unknown payer and none, times every CLP06 code, none, empty and two malformed ones, times
  four contract classes that name no line of business), `test_the_rate_base_for_every_corrected_kind` (17 cases),
  `test_one_plan_reaches_one_rate_base_under_each_of_its_payers_names`;
- families: `test_umr_and_wausau_are_one_family_and_two_supplement_carriers_are_two`,
  `test_every_group_the_name_rules_give_has_a_family_decided` (a new name rule without a family fails it);
- type, named or coded, normalization, employer group: `test_the_product_type_words_before_clp06_then_clp06_then_none`,
  `test_named_against_coded` (a 4-digit run, a product word, 9, 10 and 11 patients, 50+ characters, empty, punctuation
  only), `test_the_contract_class_is_normalized_before_any_rule` (full-width letters, no-break and zero-width spaces,
  accents), `test_the_employer_group_the_835s_before_sbr03_and_none_for_medicare_or_a_states_medicaid` (and the 4 and 5
  character rule);
- labels and splits: `test_split_labels_keep_fix7cs_form_and_the_rate_group_its_separator`,
  `test_the_rate_group_reads_the_splits_group_then_type_then_named_product`,
  `test_the_schedule_names_its_split_and_never_its_internal_label`, `test_the_labels_people_read`,
  `test_no_raw_value_in_any_label_or_text_of_a_coded_value_or_a_group`;
- determinism: `test_the_same_fields_give_the_same_key_in_any_order` (336 inputs, shuffled and reversed),
  `test_the_same_fields_give_the_same_key_in_any_python_process` (three hash seeds in child processes);
- identity and other sources: `test_one_product_filed_two_ways_is_one_product`,
  `test_an_ema_only_claim_takes_its_family_and_line_of_business_from_emas_payer_group_and_no_type`,
  `test_a_claim_no_payer_answered_reads_its_837`, `test_the_patients_behind_a_contract_class_are_counted_on_its_normalized_value`;
- signals and tables: `test_the_network_signal_sets_are_pinned`, `test_the_filing_indicator_tables_hold_only_real_indicators`;
- rules version: `test_the_key_is_part_of_the_rules_version` (a copy of the package with insurer_key.py changed gives
  another DETECT_VERSION).

Not applicable to a pure key with no dates, amounts or people's actions: leap days, year ends, reversals, negative
amounts, two people at once. Both hosts and both store kinds: the key reads no store, so it is the same on both by
construction; the hash-seed test and the labels' independence of the salt pin that.

### Break checks (each restored with `git checkout`, `git diff` empty after every one)

The harness is private (the session's scratchpad, `imap/breaks.py`): one mutation at a time, the unit's tests run, the
file restored, the tree checked clean. On 85ff946: 43 mutations, 43 caught. First round (first builder): 40 mutations,
39 caught; the one missed was a guard no input reaches (an EMA-only claim's CLP06 and contract class are cleared before
any rule reads them), removed in 3bb1cbd, and breaking the clearing itself fails
`test_an_ema_only_claim_takes_its_family_and_line_of_business_from_emas_payer_group_and_no_type`. The second builder
added two order breaks that passed every test before 85ff946 (BlueCard words read before a Medicare word; BlueCard words
read before the Federal Employee Program); each fails now, and the first one fails
`test_a_medicare_word_comes_before_the_bluecard_words` on its own as well.

The 43, each caught: rule files miss the key; Medicare word read before the supplement word; MA as part of a word;
BlueCard in every family; no VA payer id rule; no fixed-kind rule; no Medicare carrier rule; supplement carriers made
Medicare Advantage by a word; a state's Medicaid made Medicare Advantage by a word; rate base never corrected; rate base
corrected only when the kind differs (the design's literal rule); no stem; "filed as" without the plain-kind check;
"filed as" without the stated-kind check; type words in reverse order; type words as parts of words; type words in set
order; named without the digit-run check; named at 11 patients; named at any length; no NFKC folding; SBR03 before the
835's group; a group kept for Medicare and a state's Medicaid; 4-character groups pooled; a pooled group keyed by rate
base; type read before the group; split label not fix7c's form; page label unsalted; line of business repeated in a
label; a coded value kept as text; a gone split named by its label; one family for a many-payer group; a credentialing
code dropped; the out-of-network share strictly above; how a line was filed in the product key; patients counted on the
raw value; a state's Medicaid read as managed care; an EMA-only claim's CLP06 and contract class read; EMA's group
accepted for an 835; FEP kept out of the commercial base; a supplement group's words kept in the stem; BlueCard words
read before a Medicare word; BlueCard words read before the Federal Employee Program.

### Suites run

The unit's test file and every existing file covering what it changed (the rules version: `grep -l
"RULE_FILES\|_rules_hash\|DETECT_VERSION" tests/`; the docs), 10 files and 598 tests: tests/test_insurer_key.py,
test_ema_wiring.py, test_payer_code_rules.py, review6/test_r6_appeal_rules_and_version.py, test_hotfix2c.py,
test_swing.py, test_skin_subs.py, test_runlog.py, test_ema_intake.py and test_docs.py, with every REMITWATCH_ and service
setting unset. On 85ff946, the unit's final code:
- python3 (3.13.18, SQLite 3.53.1): 597 passed, 1 skipped (the private-word test, which needs REMITWATCH_PRIVATE_WORDS).
- The newest libraries (a fresh virtual environment, `pip install --upgrade -r requirements-dev.txt`: FastAPI 0.165.0,
  Starlette 1.10.0, httpx 0.29.0): 597 passed, 1 skipped.
- Python 3.12.3 with SQLite 3.45.1: 597 passed, 1 skipped.
- Python 3.11.1 with SQLite 3.40.0: 497 passed, 1 skipped, 40 failed and 60 errors. Every one of the 100 stops on a store
  image's serialize (that build's `sqlite3.Connection` has none; Vercel's has it): the failures CLAUDE.md allows there.
  None is in tests/test_insurer_key.py.

On 83c3fae and this note (docs only since 85ff946): tests/test_insurer_key.py and tests/test_docs.py, 116 passed and 1
skipped (the private-word test) in each of the four environments. The private-word test with the session's private
list (`REMITWATCH_PRIVATE_WORDS`, tests/test_docs.py and tests/test_style.py, the note staged so the scan reads it): 53
passed, and the private-word test alone again on the commit that adds this note: passed.

The unit holds no SQL (nothing for SQLite 3.40 or 3.45 to refuse) and changes no page (static/ untouched), so the node
checks do not apply.

### What is left for later units

- Unit 3: `Detector.load` computes the product once per distinct (payer name, CLP06, contract class, group number,
  payer id) tuple, with `patients` from `patients_per_cc` over the claims (`detect.patient_keys`); LINE_DERIVED gains
  `iprod` and `rate_base`; DETECT_RULES "2.13". ARCHITECTURE.md's "Detection does not read the key yet" changes then.
- Unit 4: splits through `split_keys`, `Split` and `rate_group_of` (`_split_group` can call `rate_group_parts`).
- Unit 5: titles with `display_label(p, short=True)`; the "#" labels need the store's salt
  (`ema_reports.stored_salt`, or `key_salt` where a run may make it).
- CLAUDE.md's map of the code does not name `insurer_key.py` yet (CLAUDE.md is not edited by a unit).

## Fix round 3: check 2's three defects (on 7f80409, branch `wip/imap-integ`)

Check 2 found three highs on 7f80409. None is live: the map is not released.
1. An HMO type schedule holding a named product's lines and any other HMO line kept the type's label, so the routine-rate
   review the release before keyed by the product's contract class got a new id on upgrade and was listed twice ($219.36
   listed for one $109.68 question in the check's case).
2. A group only the 837s name (SBR03), holding most but not all of a product's lines (3 of 44 claims with no 837), kept
   the group's label: the same doubled review.
3. The product's lines the group did not take (claims with no 837 on file) fell back to the payer group's base and were
   measured at the network's rate: a denied 99213 sized $76.15 instead of the plan's $60.92, a 99213 paid $50.00 listed
   $26.15 short instead of $10.92.

The rule now (`Detector._plan_schedules`): the labels are chosen once every dimension is read. A contract class's label
(the release before's: the class as most of its lines spell it) goes to the schedule holding the most of the class's
clean lines in its base: the class's own schedule, a type, or a group number no remittance names, where the class is
more than half of that schedule's clean lines there. A tie goes to the class's own schedule. A group a remittance names
keeps its own label, as the release before read it apart by that number first. A class schedule that does not take the
label is read under a label of its own (made from the class's digest, so a new spelling never moves it): two schedules
never share a label. A class with no schedule of its own is read in the schedule that took its label, at the plan's rate
(`Detector._split_of`, used for every product's rate group and for the schedule's name). This note first said "its other
lines too few to read apart": the code made the alias for every class with no schedule of its own, also where the
named-product pass had found its other lines paying the network's fees (check 3's D1; round 4 makes the code what this
sentence meant).

Round 2's guard test changed (tests/test_imap_r2_group_label.py): the group holding 44 of the plan's 56 lines now takes
the plan's label, so the review keeps the id the release before gave it (round 2 gave the group its own label, and the
review a new id); the plan's other 12 lines are read apart under a label of their own.

Known edges, not measured yet: two large named products in one type schedule (only the larger keeps its label; the
other's review takes a new id once); and ownership moving between runs when lines move (a group that comes to hold more
of a class than the class's own schedule): both reviews then take new ids once.

Tests (the checker's, invented data, both store kinds): tests/test_imap_r3_type_with_other_lines.py,
test_imap_r3_sbr03_on_most_claims.py, test_imap_r3_no_837_plan_rate.py. 8 failed on 7f80409; all pass now.

Break checks, each restored by copying the saved file back (`cmp` equal after each): no alias for a class with no
schedule of its own (test_imap_r3_no_837_plan_rate fails, 2); owners keep their own dimension's label (the type and SBR03
tests fail, 4 and 2); the class's other schedule shares the owner's label (test_imap_r2_group_label fails, 2); no
majority test for a type (test_imap_r2_type_label fails, 2); a group a remittance names takes the class's label
(test_imap_r2_group_label fails, 2).

Suites: every insurer map, plan rate and product test (tests/test_imap_*.py, test_insurer_key.py, test_product_rates.py,
test_plan_rates.py, test_office_state_837.py, test_sizes_and_rates.py, test_rvC_*.py, test_rv_check_*.py, and the
checker's round 1 and 2 tests): 574 passed, 1 skipped, on python3. The four environments, the node checks and a private
measurement come with the round's other items (#694, and wip/rv-fix's two commits), before check 3.

## Fix round 4: check 3's defects (on 43dea2f, branch `wip/imap-r4`)

Check 3 (on 43dea2f) found these, none live (the map is not released). New in round 3: the plan-rate alias read every
product of a class with no schedule of its own at the rate of the schedule that took the class's label, also lines the
named-product pass had found paying the network's fees (D1: three false reviews of an 837 group's own lines, $677.00; a
denial sized $60.92 instead of $76.15; a false review of 30 HMO visits, $456.90); a pooled 837 group took a plan's label
in one administrator's base while the plan had a schedule under that label in the other's, and the two schedules' lines
became one review at one rate (D2: $265.08 instead of $242.22); a late 837 file moved a plan's label to its group, both
reviews took new ids and the self-check kept the old ones (edge 2: four reviews, Work now $470.40 for $235.20). Older:
reviews listed twice on upgrade (a class exactly half of a type or of an 837 group; a group a few remittances name; the
time split; the corrected rate base; two named products in one type), a false review of a product held to another
product's rate in its type ($91.44), and a plan split in two by its group (a denial sized at the network's $110.00 instead
of the plan's $88.00; the plan's routine-rate review, $109.68, not made). Low: ARCHITECTURE.md, this note's account of
the alias, tests/test_imap_r2_type_label.py's docstrings.

A first attempt at this round stopped part way (usage limit). Its changes were read against the owner's decisions and kept
where they hold up, each checked as below (its tests fail without it); what this round changed in them is said where it
applies.

### What changed (the owner's decisions; `Detector._plan_schedules`, `_yardstick`, `_backed`, `_review_heirs`, `save`)

1. The alias (decision 1). A class's lines no schedule holds are read in the schedule that took its label only where the
   named-product pass could not judge them: fewer than 10 clean lines, or no rate of their own. Never where it could:
   whatever it found, they stay where it put them (in the base when they pay its fees, or in a schedule of their own).
   The checker's draft (fixtry) dropped the alias only where at least one code agreed with the base and as many agreed as
   differed; that still made it for a product name a payer puts on nearly every claim, whose lines are the base and have
   nothing else to be compared with (generic_class_group_alone: the three false reviews, $677.00, stayed; break check 2).
2. One review per line set (decision 2, the store's heir route; `Detector._review_heirs`, `save`). A routine-rate review on
   the list (open, not stale) that this run no longer makes, whose claims still short this run's reviews all list (by line
   key, or by claim row for a remittance delivered again; a claim a review names as taken back or paid more since is short
   no more), has as its heir the review that lists the most of them.
   - A review nobody worked leaves as replaced. A new heir takes its place as a line's heir does in `save` (`prev` is the
     old row: status, its date, first listed, work days; `moved` carries its history, faxes, packets and reports through
     `carry_to_heirs`; `finding_heirs` keeps the pair), and its history says "Carried over from an earlier item: the same
     claims were listed under another review number before; that review's work carries on here". The heir names it in its
     evidence (`folded`, rule `review_replaced`): the vanished check's route out, so the self-check keeps nothing beside it.
     An old review whose heir is on file already (43dea2f's upgrade left the release's review kept beside the map's) or
     took another's place is folded into it the same way, and never kept as a stale row.
   - A review a person worked passes their work on: their status and its date, their decision on an automatic closure
     (`override_carried`: no automatic step sets the heir's status after it), the fax going out, the history. Into a review
     on file too, whose own status and notes stay. This round adds one condition to the first attempt's route: the heir
     must list exactly the old review's claims still short. An heir that also lists other claims would carry a fax and a
     decision onto claims nobody worked (they would wait as sent), and one heir of several would leave the others' claims
     looking unworked; then the old review stays, as detection keeps any item a person worked, and the self-check lists it
     with its note until a person decides. The first attempt passed the work to the largest heir whatever else it listed,
     and kept a worked review beside an heir on file (listed twice); both fixed here (break checks 4 to 7).
   - A review a person gave a status other than To do, a note or an appeal never vanishes: fix7c's worked-review rule
     (`emit_second_rates`) keeps its own id and lines whatever the rules now say, and takes them out of every other review,
     so its claims are listed once and its work stays where the person put it. A status or a note a person records for a
     replaced review afterwards (a page drawn before the run; on Vercel a journal entry folded in after it) lands on its
     heir through `finding_heirs` (`actions.heir_of`), and the next run keeps it there.
   - A review whose claims no review of this run lists is not closed by this route: the self-check keeps it, as before
     (decision 8).
3. Two schedules never make one review (decision 3). A group read across its family's administrators never takes a label
   another schedule carries; it keeps its own. A schedule within one base never meets another base's review keys, so where
   no other schedule carries the plan's label (the common case) the pooled group takes it and the review keeps its id.
4. A group counts as named by the remittances (it keeps its own label) only when 10 or more of its clean lines carry REF*1L
   in its home base (decision 4). Three claims' REF*1L no longer move a review's id.
5. The plan split in two (decision 5). A group only the 837s name whose own plan (the contract class of more than half its
   clean lines at home) has 10 clean lines or more outside any group large enough to read, paying what the group pays
   (fix7c's comparison: at least one code compared, at least as many agreeing as differing), is not read apart from its
   plan: the plan is one schedule, as fix7c read it. Where they are read apart, the plan's schedules back each other
   (`_siblings`, keyed by the schedule and the plan, so a type holding several plans lends nothing to another's lines): a
   code one shows no rate for is sized at the other's rate before the base's (sized, never called short against it), and
   a rate both pay (to the cent) counts both's lines toward the 20 a routine-rate review needs.
6. A named product with 10 clean lines and a rate of its own is measured on its own schedule, never held to another
   product's rate in its type (decision 6, `_own_products_out`): a type holding two such products, or one whose rates differ
   from the rest of the type (fix7c's test), leaves them to the named-product pass. A product alone in its type with the
   rest paying alike stays (the type's rates are its own; it takes the product's label where the product is more than half
   of it). Each product's rate group comes from the schedule that holds its lines (`_rg_by_prod`), and a page names that
   schedule (`_plan_label`), never a type the product was left out of.
7. The low items: ARCHITECTURE.md's "Inside a rate base" paragraph states round 4's rule (it still said round 2's
   "exactly that product's" lines); round 3's section above says what its alias did; tests/test_imap_r2_type_label.py's
   docstrings name the current rules.
8. No release acceptance (decision 8: accepting the map's removals is the owner's decision). The release's reviews the map
   no longer makes are kept by the self-check on the upgrade run, with its note; the harness counts them below.

### Tests (invented data, both store kinds; tests/imap_r4_helpers.py builds them as round 2's and 3's do)

72 tests in six files. The checker's 32 scratch tests are kept with their data and both store kinds:
tests/test_imap_r4_alias_network_lines.py (D1), test_imap_r4_two_schedules_one_review.py (D2),
test_imap_r4_review_listed_once.py (the release-id file, with its 4 threshold controls), test_imap_r4_plan_split_in_two.py
and test_imap_r4_known_edges.py. 26 of them pass unchanged on round 4. The other 6 asserted that type_half, group_half and
corrected_base keep the release's id; under decision 2 those reviews take a new id and are listed once through the heir
route, so the committed test builds the upgrade (the release's review saved under the id its key gave it, then the map's
run with no new 835) and asserts one review, Work now $109.68 once, the old one in finding_heirs and folded into its heir.

Added for the decisions: the alias kept for a class whose other lines show no rate of their own, and none for a product
name on every line of its payer (1); tests/test_imap_r4_review_heirs.py: an unworked review replaced with its proof and its
history line; a review worked by a fax and a person's decision passing them, with the person's status and its date, to its
heir; a status and a note recorded for the replaced review landing on its heir and kept there; a review with a person's
status and note keeping them under its own id, listed once; a review kept beside the map's review of its claims (43dea2f's
upgrade) folding into it, unworked and worked; a person's work never going to a review that lists other claims too; a
review whose claims no review lists kept by the self-check (2); a pooled group with no other schedule of its label keeping
the plan's label (3); 9 against 10 named lines, and named lines in another base not counting (4); a group paying what its
plan pays read with it, a denial sized at the other schedule's rate, a routine-rate review backed by both, a rate they do not
share backing nothing (5); a large product whose rates differ from the rest of its type measured on its own schedule, under
the release's id and named for it on the pages (6); edge 2 with a group paying a schedule of its own, whose two reviews leave
as replaced (2).

On 43dea2f (an export of the commit, the same test files): 56 of the 72 fail. The 16 that pass are guards of what stays:
the 4 threshold controls, 10 named lines, the alias for a class with no rate of its own, a rate the two schedules do not
share, the pooled group's label in the common case, the worked review's own id, and a person's work never going to a review
that lists other claims (the first attempt's route failed it). All 72 pass now.

### Break checks (each restored by copying the saved file back: `cmp` equal, `git diff` the same hash)

Each broke one fix in remitwatch/detect.py and ran the tests that guard it:

1. The alias made whatever the named-product pass judged: the four D1 tests fail (8).
2. The checker's draft rule instead (no alias only where a code agrees and as many agree as differ): the payer-wide product
   with no other claims fails (2).
3. No review heirs: the heir tests, the three upgrades whose id moves and edge 2's moving label fail (20).
4. A person's work passes to an heir that lists other claims too (the first attempt's route): that test fails (2).
5. A worked review never folded into an heir on file: the worked fold fails (2).
6. A folded worked review kept as a stale row: the worked fold fails (2).
7. A folded review's decision not carried: the worked fold fails (2).
8. A pooled group takes a label another schedule carries: D2 fails (2).
9. Any REF*1L line makes a group named: named_by_few's upgrade, 9 named lines and the other base's fail (6).
10. A group never read with its plan: the group read with its plan, the checker's edge 2 and time_split's upgrade fail (6).
11. No other schedule's rate for a code: the checker's $88.00 denial and the denial at the other's rate fail (4).
12. No backing by the other schedule: the routine-rate review backed by both fails (2).
13. A type keeps two large products: edge 1's ids and the two rates fail (4).
14. A large product whose rates differ stays in its type: the large product's test fails (2).
15. Products' rate groups read by `insurer_key.rate_group_of` (the type before the product): the large product's test
    fails (2).
16. The page names the first schedule of the product's keys: the large product's test fails (2).

### Upgrade harness

Check 3's harness (the release's detector, then the branch's, on one file store, no new 835 between; invented data), copied
to the session's scratchpad with full ids and each review's claims, and two scenarios added: D2's two administrators
(two_bases), and edge 2 with a group paying a schedule of its own whose late 837 file comes before the branch's run
(label_moves). Every scenario ran with 43dea2f as the branch, then with round 4. Routine-rate reviews listed, Work now's
dollars, reviews the self-check kept (the release's, put back on the list), and claims listed in two reviews:

| scenario | release | 43dea2f | round 4 | round 4: release ids made again / replaced by heir / no longer made, kept | other new |
|---|---|---|---|---|---|
| alias_flood | 2, $657.96 | 4, $1,315.92, 2 kept, 36 claims twice | 2, $566.58, 1 kept | 0 / 1 / 1 ($456.90) | 0 |
| alias_network | 2, $741.72 | 3, $836.17, 2 kept, 6 claims twice | 2, $650.34, 1 kept | 0 / 1 / 1 ($456.90) | 0 |
| corrected_base | 1, $109.68 | 2, $219.36, 1 kept, 6 claims twice | 1, $109.68 | 0 / 1 / 0 | 0 |
| generic_class_group | 3, $677.00 | 6, $1,354.00, 3 kept, 40 claims twice | 3, $677.00, 3 kept | 0 / 0 / 3 ($677.00) | 0 |
| generic_class_group2 | 4, $713.90 | 8, $1,427.80, 4 kept, 46 claims twice | 4, $713.90, 3 kept | 1 / 0 / 3 ($677.00) | 0 |
| generic_class_group_alone | 3, $677.00 | 6, $1,354.00, 3 kept, 40 claims twice | 3, $677.00, 3 kept | 0 / 0 / 3 ($677.00) | 0 |
| group_43 | 3, $631.04 | 3, $631.04, 2 kept | 3, $631.04, 2 kept | 1 / 0 / 2 ($521.36) | 0 |
| group_half | 3, $631.04 | 4, $740.72, 3 kept, 6 claims twice | 3, $631.04, 2 kept | 0 / 1 / 2 ($521.36) | 0 |
| half_type_43 | 3, $631.04 | 3, $631.04, 2 kept | 3, $631.04, 2 kept | 1 / 0 / 2 ($521.36) | 0 |
| half_type_44 | 3, $631.04 | 4, $740.72, 3 kept, 6 claims twice | 3, $631.04, 2 kept | 0 / 1 / 2 ($521.36) | 0 |
| label_moves | 4, $1,117.00 | 6, $1,397.92, 4 kept | 6, $1,397.92, 4 kept | 0 / 0 / 4 ($1,117.00) | 2 ($280.92) |
| minority_group | 1, $109.68 | 1, $109.68, 1 kept | 1, $109.68 | 1 / 0 / 0 | 0 |
| minority_group_routine_out | 1, $109.68 | 1, $109.68, 1 kept | 1, $109.68 | 1 / 0 / 0 | 0 |
| named_by_few | 1, $109.68 | 2, $219.36, 1 kept, 6 claims twice | 1, $109.68 | 1 / 0 / 0 | 0 |
| r3_type_other | 1, $109.68 | 1, $109.68 | 1, $109.68 | 1 / 0 / 0 | 0 |
| rest_no_code | 1, $197.68 | 1, $219.68 | 1, $197.68 | 1 / 0 / 0 | 0 |
| thin | 1, $109.68 | 1, $109.68, 1 kept | 1, $109.68 | 1 / 0 / 0 | 0 |
| time_split | 1, $109.68 | 2, $219.36, 1 kept, 6 claims twice | 1, $109.68 | 1 / 0 / 0 | 0 |
| two_bases | 1, $109.68 | 2, $374.76 | 3, $351.90 | 0 / 1 / 0 | 2 ($242.22) |
| two_named_in_type | 2, $235.20 | 3, $360.72, 1 kept, 6 claims twice | 2, $235.20 | 2 / 0 / 0 | 0 |
| two_named_two_rates | 0 | 0 | 0 | 0 / 0 / 0 | 0 |
| two_named_two_rates_big_a | 0 | 1, $91.44 | 0 | 0 / 0 / 0 | 0 |
| two_spellings | 1, $109.68 | 2, $235.20 | 2, $235.20 | 1 / 0 / 0 | 1 ($125.52) |
| type_and_group | 1, $109.68 | 1, $109.68, 1 kept | 1, $109.68 | 1 / 0 / 0 | 0 |

What a person sees after round 4: no claim is listed in two reviews in any scenario (43dea2f listed claims twice in 11 of
them). Where a review's id moves (alias_*, corrected_base, group_half, half_type_44, two_bases' UHC review) the old one is
gone from the list and its heir names it; the dollars move only where the map measures the same claims against the plan's
own rate (alias_*: the 6 visits at $42.64 against the HMO schedule's $60.92, $109.68, where the release measured them
against the network's $76.15, $201.06). minority_group, minority_group_routine_out, thin and type_and_group are made again
under the release's id (43dea2f no longer made them: the plan read in two parts, and only the self-check kept the
release's on the list). rest_no_code's denial is $88.00 again ($197.68 Work now, as the release). two_bases lists the
plan's UMR claims as two reviews at their own schedules' rates ($109.68 and $132.54) where 43dea2f merged them ($265.08);
label_moves' and two_spellings' new reviews are 43dea2f's too (the map reads the group's schedule apart, and one product
spelt two ways as one).

The release's reviews the map no longer makes (decision 8, for the owner to decide): 1 in alias_flood and in alias_network
(30 HMO visits paid the HMO schedule's own $60.92, $456.90 each), 3 in each generic_class_group scenario (the 837 group's 40
lines paid its own schedule, $677.00 each), 2 in group_43, group_half, half_type_43 and half_type_44 (the 44 or 43 other
lines of the type or the group, paid its 80 percent, $521.36 each), 4 in label_moves (the plan's lines at its own two
schedules, $1,117.00); none in the other 14. On the upgrade run the self-check keeps each on the list with its note ("Kept
by RemitWatch's self-check: the newest analysis no longer lists this item and nothing explains why"): 23 reviews and
$6,147.24 over the 24 scenarios, until a person checks them or the owner accepts the map's removals (a
`selfcheck.RELEASE_ACCEPTANCES` entry, which this round does not add).

### Suites run

On python3 (3.13, SQLite 3.53): every insurer map, plan rate and product test (tests/test_imap_*.py,
test_insurer_key.py, test_product_rates.py, test_plan_rates.py, test_office_state_837.py, test_sizes_and_rates.py,
test_rvC_*.py, test_rv_check_*.py) 628 passed, 1 skipped (test_rv_check_pattern_dates.py's Worklist check on the compact
store, as before); the self-check and every test of the heir route (test_selfcheck.py, test_hotfix2d.py,
test_fx_people.py, test_handoff_started_is_judged_by_the_rules.py, test_listed_by_mistake.py,
test_reads_log_their_errors.py, test_rv_f_hosts.py, test_status_and_sends.py) 468 passed; test_swing.py, test_docs.py
and test_style.py 108 passed, 1 skipped. The new and changed files (tests/test_imap_r4_*.py,
test_imap_r2_type_label.py): 76 passed on Python 3.12 with SQLite 3.45 and on Python 3.11 with SQLite 3.40. The insurer
map set as well: 628 passed, 1 skipped on 3.12 (and the heir and self-check set there: 468 passed); on 3.11 622 passed,
1 skipped and 6 errors, all test_rvC_ratebook.py's compact store asking for `Connection.serialize`, which that build
lacks (allowed). No SQL changed, and no page (the node checks do not apply).

### Left

- A review a person worked whose claims the heir lists with others (or several reviews list) stays, listed again by the
  self-check with its note, so its claims are in two reviews until a person decides; once its fax goes out it is Sent, and
  the worked-review rule keeps its lines out of the other review from the next run. No harness scenario makes one.
- A review a person worked keeps its old key (fix7c's rule); lines paid at that amount later in the map's schedule go to a
  review of the new key, which does not say it continues the worked one.
- "Pays what the group pays" uses fix7c's comparison, which needs 5 lines of a code on the plan's side: a plan whose other
  claims have fewer of each code is read apart from its group, and the two schedules back each other instead (the
  checker's $88.00 denial is sized that way).
- Decision 1's letter: a class whose other claims (10 clean lines or more, a rate of their own) differ from the base on one
  code only, too few for a schedule of their own, is read in the base, not at the plan's rate. No harness scenario has one.
- Results' "Repeat listings folded into one item" counts each review the heir route replaced, once.
- The owner's decision on the release's reviews the map no longer makes (above), and on a release acceptance for them.
- The four environments in full, the node checks (no page changed) and a measurement on a private copy come with the
  integration, as for round 3.

## Fix round 5: check 4's claims (on 94dc2f8, branch `wip/imap-r4`)

Check 4's hosts and identity lenses left eight scratch tests (tests/test_zz_chk4_hosts_determinism.py and
test_zz_chk4_identity_*.py). Each was judged against the map's decisions and CLAUDE.md on invented data a practice could
produce. All eight are real; their cases are in tests/test_imap_r5_check4.py (invented data, both store kinds, both hosts
where the step differs), and those scratch files are deleted. Check 4's rates lens left seven more
(tests/test_zz_chk4_rates_*.py: bluecard_type, group_merge, judged_sets_base, pooled_label_flip, siblings_reach,
type_out_two_indicators, type_two_large; 26 of their 30 cases fail on this round). They were not part of this round and
stay in the worktree, untracked, for their own round (round 6, below).

1. The decision log. "Why did this change?" wrote the heir as a new item raised from nothing (To do) and the old review as
   folded by archive_rules' fold, a rule that did not decide it. `runlog.record_decisions` now pairs a raised item with the
   review its evidence names as replaced (rule review_replaced) as a line's heir is paired (`signal_changed`, rule
   `detect:review_replaced`, the change the two ids), and a review folded into a review on file, or kept off the lists
   beside one, is logged under that rule. Tests: `test_the_decision_log_says_the_heir_replaced_the_review`,
   `test_the_decision_log_names_the_rule_of_a_review_folded_into_one_on_file`.
2. A held run's folds. The save moves a folded review's fax, history, packets and reports to the review on file before the
   self-check; a held run (safe mode) put the old review back on the list without them (its appeal not chased, the guard
   against a second appeal blind), and `_unmove_heirs` could not tell its rows from the review on file's own.
   `detect.note_fold_moves` now notes which rows move (temp tables, the run's own connection), and
   `selfcheck._unmove_folds` puts exactly those back, with the payer's letters that named it. Test:
   `test_a_held_run_puts_a_folded_review_back_with_its_fax_and_its_history` (server with the file store, serverless with
   the compact store).
3. Decision 3 across unrelated payers. The labels another schedule carries were compared across every rate base, so a
   product of an unrelated payer spelt as the plan is spelt took the plan's label from its pooled 837 group and moved the
   plan's review to a new id. A label is now carried within a base: the base of a schedule of one base, and every base a
   pooled group's lines lie in (`spans` in `_plan_schedules`). Test:
   `test_a_pooled_groups_label_does_not_depend_on_an_unrelated_payers_product`.
4. Decision 8 and the day's remittances. The self-check fingerprinted a review (no bill of its own) by the remittance feed
   as a whole, so any new 835 on the upgrade run excused every review that vanished: the release's reviews the map no
   longer makes left the list with no note, and a worked one was left as a stale row on no list. A routine-rate review or
   a repricing request is now fingerprinted by the 835 answers on the bills of the claims it lists
   (`selfcheck._pattern_bills`), with a version of its own (`FACTS_PATTERN_VERSION`, as the payment part has), so the
   release's stored fingerprints are not compared on the map's first run. Tests:
   `test_the_releases_review_the_map_no_longer_makes_is_kept_on_the_upgrade_run`,
   `test_the_releases_own_fingerprints_keep_its_reviews_on_the_upgrade_run`,
   `test_a_worked_review_the_map_no_longer_makes_stays_on_a_list_on_the_upgrade_run`, and the other side,
   `test_a_payment_on_a_reviews_own_claim_is_new_facts_on_it`.
5. A repricing request moved to the corrected rate base was listed twice on the upgrade (the release's kept beside the
   map's). The heir route covers both pattern signals now (`_review_heirs`: a request's claim rows, and its repriced and
   taken-back claims as short no more). Test:
   `test_a_repricing_request_the_map_moves_to_the_medicare_advantage_base_is_listed_once`.
6. A worked review whose review grows by a claim in the run that moves its label (edge 2 with a new visit): the same root
   as 4, fixed by it. Decision 2 says the review stays and the self-check lists it with its note until a person decides;
   the scratch test's second assertion (no claim in two listed reviews) asked for more than decision 2 and is not kept: the
   committed test checks the fax is on the listed review of its 6 visits, with the self-check's note. Tests:
   `test_a_worked_review_is_never_left_on_no_list_when_its_review_grows_by_a_claim`, and its control
   `test_control_the_fax_passes_when_the_label_moves_back_with_the_same_claims`.
7. Work recorded after the run. A status, a note or a fax recorded for a replaced review after the run (a page drawn before
   it, a journal entry folded in after it) followed `finding_heirs` to its heir even where the heir lists other claims too,
   so Sent or Let go for 6 visits took 4 visits nobody worked off Work now; and an appeal letter built before the run moved
   with the review to a review of 10 visits, where the send route would reuse it. Decision 2's own condition now holds for
   this route too: an old review nobody worked whose claims the heir lists with others (or several reviews list) is folded
   into it (named in its evidence, so the self-check keeps nothing beside it) but never paired, and it stays on file as a
   stale row, off the lists, while an item names it as replaced. Work recorded for it later lands on it, and the
   worked-review rule lists it again with its own claims, taking them out of the other review. Tests:
   `test_a_status_recorded_for_the_replaced_review_never_reaches_claims_it_did_not_list` (Sent and Let go),
   `test_a_fax_queued_for_the_replaced_review_is_not_filed_under_a_review_of_other_claims`,
   `test_an_appeal_packet_built_before_the_run_is_not_moved_to_a_review_of_other_claims`.
8. Hosts. The same store gives the same answer on the file store, the compact store and the serverless image round trip,
   in other processes and hash seeds (check 4 found no difference there); but a second run with nothing new dropped the
   heir's proof of the review it replaced (its 'folded' entry), so the evidence and Results' repeat listings folded into one
   item changed with nothing new. An item now keeps the heir route's entries on the runs after (`_keep_replaced`), and
   drops one whose item is made again. Tests: `test_the_same_store_gives_the_same_answer_on_every_host_and_hash_seed`,
   `test_a_second_run_with_nothing_new_changes_nothing`.

On 94dc2f8 the new file's tests: 31 of 39 fail, each for the reason above (the release's-fingerprints test cannot run
there: the pattern part's version is new); the 8 that pass are the controls (no other payer, no new 835, the fax passing
to the same claims) and the hosts' own answer. All 39 pass now.

Break checks (`r5work/breaks.py` in the session's scratchpad: one change at a time, the guarding tests run, the file copied
back; `git diff` of the code the same hash after every one), each caught: the review pairing off (the log test fails, 2);
the fold's rule named archive_rules' (2); `_unmove_folds` off (the held test, 2); `note_fold_moves` off (the held test, 2);
labels compared across bases (the pooled test, 2); the pattern fingerprint the feed again (the upgrade, worked, growth and
own-claim tests, 8); the pattern version not read (the release's fingerprints test, 2); the heir route for reviews only
(the repricing test, 4); round 4's partial heirs (the three work-after-the-run tests, 8); no review kept off the lists (the
status tests, 4); no folded entry kept on later runs (the second-run test, 1).

Suites (round 5's code): on python3 (3.13, SQLite 3.53), every insurer map, plan rate and product test with the self-check,
the heir route's tests and the decision log (tests/test_imap_*.py, test_insurer_key.py, test_product_rates.py,
test_plan_rates.py, test_office_state_837.py, test_sizes_and_rates.py, test_rvC_*.py, test_rv_check_*.py, test_837_v5.py,
test_plan_names.py, test_expected_amounts.py, test_selfcheck.py, test_hotfix2d.py, test_fx_people.py,
test_handoff_started_is_judged_by_the_rules.py, test_listed_by_mistake.py, test_reads_log_their_errors.py,
test_rv_f_hosts.py, test_status_and_sends.py, test_runlog.py): 1,377 passed, 1 skipped; test_docs.py and test_style.py: 52
passed, 1 skipped. The new file on Python 3.11 with SQLite 3.40: 38 passed, 1 failed (the serverless image round trip asks
for `Connection.serialize`, which that build lacks: allowed). No page changed.

## The merge of main (e98b798, released 8 Dec) into `wip/imap-r4`

Conflicts in detect.py, stakes.py and x12_837.py; ARCHITECTURE.md, README.md, docs/OPERATIONS.md, archive.py, cloud.py,
runlog.py and selfcheck.py merged by themselves. Both sides' intent is kept; main's behaviour wins where they clash.

- detect.py: RULE_FILES holds flags.py and insurer_key.py; the findings keep main's service_family and item_flags and the
  map's plan_name; a fee below the payer's rate keeps main's floor (none for a line the payer put on the patient) and its
  words for the patient's share, and names the plan read apart, as the map does.
- stakes.py: the routine half rate of a visit with 25 (settle_em25) keeps main's thin-rate lines and the visits the payer
  put wholly on the patient (build 1), pooled by the map's rate base; a thin rate's line joins the question of its own base.
- x12_837.py: READ_VERSION is 6. Main's 5 keeps the patient's name; the map's columns (the plan's group, the office and the
  rendering taxonomy), built as a version 5 of its own, are version 6, so a store read under either 5 is read again once on
  each host and then holds both (tests/test_837_v5.py: the server and Vercel, a store left by either 5). The map's
  comments, docs and tests that said version 5 say 6.
- cloud.SERVING_BUILD is 20, one above main's 19: the map adds findings.plan_name and provider_tiers.source to what the
  dashboard's copy holds (tests/test_plan_names.py pins it; tests/test_flags.py now asks for 19 or later).
- tests/test_ema_wiring.py pinned DETECT_RULES "2.12"; the map's rules are "2.13" (test_product_rates.py), so the pin moves.

Suites on the merged tree (python3, 3.13 with SQLite 3.53): the map's tests, the heir route's, the self-check's and the
decision log's, with every file the conflicts touched (test_em25_thin.py, test_build1_chk703.py, test_flags.py,
test_fx_837.py, test_837_sends.py, test_cloud.py, test_fx_hosts.py, test_rvneed_serving_copy_ledger_taken.py,
test_service_split.py, test_docs.py, test_style.py): 1,988 passed, 2 skipped, 1 failed (test_flags.py's pin of the serving
build, fixed above); every other test file main changed since the map's base, with the three test files fixed here (64
files): 2,733 passed.

## #694 folded in: a denial only EMA shows, priced as its 837 bills it

HANDOFF's account (5 Dec): a denial only EMA shows was priced at the physician's office rate even for an NP or PA line or
another setting (on the private copy, 5 NP/PA items, $444.41, and 3 facility items, $212.20, in Work now; 47 Work-now
EMA_DENIED items have no 837), and the VA payer group was read from EMA's posting name instead of the 837's VACCN id.

- `ema_checks.ema_denials` reads each claim's 837 sends (`_sends_837`: payer group by the send's payer name, whether the
  payer id is the VA's network, place of service, the claim's and each line's rendering NPI, the office's state from the
  map's version 6 columns) and takes the send to the denying payer (`_send_for`: the sends whose payer's name gives the
  group EMA's posting gives, else the claim's only payer's; a correction first, then the newest file; a void never).
- A send to a VA network payer id (VACCN, TWVACCN) makes the item the VA's: its rate, its window and the payer policy
  (codes the payer almost never pays) are the VA's. EMA's own postings of the claim (paid since, another payer first, a
  second payer's share) are still read under the name EMA gave them, as before.
- `Detector._rate_as_sent(group, code, year, npi, place of service, state)` prices the line through `usual_rate`, the one
  path every line's rate takes: a PA's or an NP's (the NPI typed as every clinician is) by the payer's PA and NP rule
  (its own amount for the code, or 85 percent where its own lines or Medicare say so; the full rate where the payer pays
  PAs and NPs in full or shows no rule, as for any line), a facility's place of service by the payer's facility rate, else
  the office figure at the fee schedule's facility share in the office's state. It gives the basis's words ("for a PA or
  NP", "at a facility"). A physician at an office, an NPI nobody typed, or a claim with no 837 is priced as before, so no
  dollar moves for them.

Tests (tests/test_imap_694_ema_denials.py, invented data): the PA's, the facility's, the physician's and the no-837 lines;
the line's own clinician before the claim's, a correction before the claim first sent, a void ignored; a second payer's
send not pricing the first payer's line; VACCN, TWVACCN and the administrator's own id; the whole run (the VA's group and
window, and the run's rate as sent asked in the VA's group); the detector's rate as sent on both store kinds. The EMA
reports' world is the server's file store (Production is read on the server; Vercel reads the A/R, whose Denied rows the
same check reads). Before the fix the run test fails for the reason given (the VA's claim in Optum's group). Break checks,
each caught and restored byte for byte (`git diff` the same hash): the rate as sent ignored (2 tests), no VA group (3),
the claim's clinician before the line's (1), the newest file before a correction (1), voids read (1), any payer's send
(1), the run's rate as sent not wired (1), the clinician's type ignored (2), the place of service ignored (2).

Suites (python3): every test file that reads denials only EMA shows or the VA's payer ids (44 files): 2,516 passed, 1
skipped, 2 failed: tests/test_code_policy.py's multiple-procedure question, which builds its lines by hand as plain rows,
read by the map as `l.rate_base` (an attribute only a loaded line has). `_mppr_policy_gap` now reads the base through
`_base` as every other rule does (a line's own, its payer group where it has none); test_code_policy.py: 46 passed. On
Python 3.11 with SQLite 3.40: the new file and test_code_policy.py, 54 passed, 1 failed (`Connection.serialize`, allowed).
test_docs.py and test_style.py: 53 passed, 1 skipped.

## Fix round 6: check 4's rates lens (on a47e0c1, branch `wip/imap-r4`)

Check 4's rates lens left seven scratch tests (30 cases, 26 failing). Each claim was judged against the map's decisions and
CLAUDE.md on invented data a practice could produce. All seven are real; their cases are in tests/test_imap_r6_rates.py
(invented data, both store kinds: the rules are the same code on both hosts), and the scratch files are deleted.

1. BlueCard (bluecard_type). The type key was the rate base and the type word only, so a BlueCard member's HMO plan (the
   home plan's, another state's) was read in the local plan's HMO type and its denial sized at the local HMO's $90.19, not
   the network's $112.74. The host plan prices a BlueCard claim by its own local contract, whatever the home plan's type:
   `insurer_key.local_type` gives a BlueCard plan no type, so it has no type key, counts toward no base's types and is
   never too new to judge (`_too_new`). Test: `test_a_bluecard_hmo_claim_is_not_held_to_the_local_hmo_products_rate`.
2. Decision 1 (judged_sets_base). A class with 10 clean lines and a rate of its own counted as judged though the pass
   compared it with the base on no code (the base bills its codes too rarely): its lines stayed in the base, and where
   they were most of a code's lines they set the network's rate for it (a network denial sized at the plan's $88.00, not the
   network's own $110.00). The pass judged a class only where it compared it on a code or more, or where its lines are most
   of the base (a product name on nearly every claim, round 4's guard); a class it did not judge is read at the plan's rate
   (the alias). Test: `test_a_plans_lines_compared_on_no_code_never_set_the_networks_rate_for_it`.
3. Decision 3 in one family (pooled_label_flip). Round 4 dropped a pooled 837 group's plan label where the plan had a
   schedule under that label at another administrator, though the group had no line there: its review took a new id for no
   reason of its own. Round 5's labels carried within a base (`spans`) fixed it; the test is kept as its guard:
   `test_a_pooled_group_with_no_line_in_another_base_keeps_the_plans_label`.
4. Decision 5's merge (group_merge). A group read with its plan stopped being a schedule, and only its lines of the plan
   went with the plan: its lines of no contract class, or of a second plan of the employer, fell to the base or to the
   other plan's schedule and were measured against rates the group does not pay (a denial $112.74 for $90.19, a visit
   $26.15 short for $10.92, false routine-rate reviews of $132.00 and $68.58). The merged group's lines at home are now all
   the plan's (the named-product pass reads them under the plan's key, `with_plan`); its lines in another administrator's
   base stay there. Tests: `test_a_merged_groups_other_lines_keep_the_groups_rate` (no class, a small second plan),
   `test_a_merged_groups_visits_of_no_contract_class_are_no_routine_rate_review`,
   `test_a_merged_groups_lines_of_a_second_plan_are_not_held_to_that_plans_other_rate`, and the other side,
   `test_a_merged_groups_lines_at_another_administrator_stay_in_that_base`.
5. Decision 5's siblings (siblings_reach). The siblings were every schedule holding a product of the plan's class, so a
   plan's line was sized at the rate of a product type (other products' 70 percent, for a plan paying 105 percent) or of a
   group the remittances name (an employer's 120 percent, for a plan paying 80). The siblings are now decision 5's own: an
   837-only group read apart from its own plan, and that plan's schedule (`plan_parts`). Tests:
   `test_a_plans_line_is_not_sized_at_the_hmo_types_rate_of_other_products`,
   `test_a_plans_line_is_not_sized_at_a_named_employer_groups_rate`.
6. Decision 6 (type_two_large, type_out_two_indicators). A type holding two large products took both out even when both
   paid the type's one rate. A second product the named-product pass could not read apart fell to the base (its denial
   $112.74 for $90.19, its visit listed against the network's rate), the type's small products were too few to read (a
   denial $76.15 for $60.92), a thin code lost the type's rate, a routine-rate review lost the lines behind its rate, and
   a product filed HM and 12 met its 12-filed lines in the named-product pass and was read in the base (its 6 visits listed
   against $76.15, $201.06, for $109.68 against the type's $60.92). Decision 6's aim is that a product is never held to
   another product's rate in its type; `_own_products_out` now takes a large product out only where its rates differ from
   the rest of the type, another large product's among them, so products paying alike stay. Tests: the five decision 6
   tests in the new file. **For the owner:** this narrows decision 6's letter ("a type holding two such products leaves
   them to the named-product pass"). Check 3's edge 1 (two products paying alike) is now one type schedule under the larger
   product's label, so the other product's review takes an id made with that label; the upgrade lists each review once
   (decision 2's heir route). tests/test_imap_r4_known_edges.py's edge 1 test now builds that upgrade, as round 4's tests
   of moving ids do: `test_two_named_products_in_one_hmo_type_are_each_listed_once_on_the_upgrade`.

On a47e0c1 the new file's 28 cases (30 with claim 4's other side, added with the fix): 26 fail, each for the reason above;
the 2 that pass are claim 3's (round 5 fixed it). All pass now.

Break checks (`r6work/breaks.py` in the session's scratchpad: one change at a time, the guarding tests run, the file
copied back byte for byte; `git diff` the same hash after all of them), each caught: BlueCard read in its type (2); judged
without a comparison (2); judged only by a comparison (round 4's product name on every line, 2); labels compared across
bases (claim 3, 2); a merged group's other lines not read with its plan (8); a merged group's lines read with it in every
base (2); siblings from every schedule of the class (4; decision 5's own tests pass); a type holding two large products
leaves both (12, edge 1's upgrade among them).

Suites (python3, 3.13 with SQLite 3.53): the map's files (tests/test_imap_*.py, test_plan_names.py, test_837_v5.py) and the
files the fixes touch (test_insurer_key.py, test_product_rates.py, test_plan_rates.py, test_sizes_and_rates.py,
test_office_state_837.py, test_rvC_rates.py, test_review_rates.py, test_expected_amounts.py,
test_rate_reviews_expire_past_every_window.py, test_selfcheck.py, test_docs.py, test_style.py; 30 files): 1,052 passed, 1
skipped. The same on Python 3.11 with SQLite 3.40: 1,015 passed, 32 skipped, 6 failed, each for the missing
`Connection.serialize` (the serverless image: test_837_v5.py's five Vercel runs and round 5's image round trip; allowed).
No page changed.

Left:
- A product whose lines in one type are taken out (their rates differ from the rest of the type) meets its lines filed
  under another type in the named-product pass (its key is the contract class in the rate base, whatever the filing
  indicator); where the two filings pay differently, the pass can read them in the base. No harness scenario has one.
- Round 4's left items stand (decision 1's letter for a class differing on one code only, and the others above).

## The owner's open questions (units 6 to 9 and phase 2 not started; they wait on these)

The design numbers them; Q5, Q11 and Q13 are named in the code. The other choices below are the ones the code holds for
the owner; the design's numbers for them (Q3 and Q7 among them) are in the private design, not in this repository.

- Q5. Should a claim's filing windows, routes and list filters follow the plan the remittance names (a Medicare Advantage
  plan filed as a commercial PPO), not the payer's name and filing indicator? Some windows would get shorter. Until then:
  only the rates follow the plan; windows, routes and filters stay on the payer group.
- Q11. What should an employer plan paid through two administrators (the same group number at UHC and at UMR) be called?
  Until then: "<company> <line of business>, group #xxxxxx", the number shown only as a keyed label.
- Q13. May the store keep each employer group's name and each office's state and ZIP code from the 837s? Until then: kept,
  never in the dashboard's copy, a log or a page; a "no" drops the group name and the two ZIP columns.
- Small HMO or EPO plans: should a plan with fewer than 10 clean lines, at a payer whose usual plan type is another, be kept
  off the lists until enough lines show whether it pays fees of its own? Until then: no (detect.TOO_NEW_HELD is off), and
  such lines are listed as before, at the payer's usual rate.
- A surgery center's line whose office nothing places: should its denial be sized at Kentucky's facility share (as before
  the map), at the lower of the two states' shares, or not at all? Until then: Kentucky's share, its basis naming Indiana's;
  a line paid either state's share is never called short.
- The release's reviews the map no longer makes (decision 8): accept them in the code (selfcheck.RELEASE_ACCEPTANCES) or
  have a person check each one? Until then: on each site's first run the self-check keeps each on the list with its note
  (23 reviews, $6,147.24 over the round 4 harness's scenarios); a person can accept them on the Data tab.
