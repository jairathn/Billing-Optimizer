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
never share a label. A class with no schedule of its own (its other lines too few to read apart) is read in the
schedule that took its label, at the plan's rate (`Detector._split_of`, used for every product's rate group and for the
schedule's name).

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
