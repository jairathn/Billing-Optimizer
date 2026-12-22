- *Refused parts.* A part refused beside a same-day payment of half the usual rate or more, with no 835 on file, is neither listed nor
  counted. A line paid in part under half the usual rate still asks for the whole rate. EMA keeps one row a reason code, so two payers
  that refuse one line under the same code read as one refusal.
- *A share beside a denial or a bundled cut of the same service* is left to that denial, also where the denial has no open item: no item
  for the share, counted (snb_denied_beside), and the weekly check shows it as missed.
- *Second payers.* A CO-22 answer with service lines ("another payer pays first") reads as done, and the weekly check shows it. No item
  where the first payer answered on paper only, where EMA holds the claim under another company's name, or where the claim was entered
  again (the last two are counted). Medicaid as the second payer of a bill left wholly to the patient is counted, never listed: a
  question for the owner (snb_medicaid_second_whole: 11 lines, $688, on the private copy).
- *A share the first payer pays itself, on an 835, after a biller billed it:* the item leaves the lists by a named route and does not
  close as done. A share let go, then refused with its whole claim, comes back as a new item.
- *Procedures of one day.* A second procedure 3 to 5 percent under its half is not listed (HALF_BAND; the same before this release). A first
  answer left wholly on the deductible, then a second answer that pays with a part cut, reads as two procedures: no item, and the weekly
  check shows it. The weekly check ranks the day by the amounts after a cut, so it can size a cut on the day's first procedure too low;
  the list has the right amount.
- *Several units on one line* are not compared with the usual amount. On the private copy about 219 payments since January 2025 look short
  that way ($5,921, not yet sorted from plans that simply pay less): the next small step.
- *Two copies of one item, or none,* in a few old and rare shapes: a new claim refused PR-243 after a takeback (no item, shown by the
  weekly check); a lump withheld after a reversal that carried nothing forward (two items for the first 35 days); a second lesion $10
  under its half beside a first one paid in full (closed).
