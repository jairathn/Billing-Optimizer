# The insurer map, worked out a second time

`check_insurer_map.py` reads the remittances of a store with its own code, works out what the insurer map should say, and
compares that with the map in the store. It uses none of the code that makes the map, so a mistake in that code shows here.
Run it after every change to how the map is made, and once on a new practice's data.

It opens patient data, so run it only on a private copy, in a private folder (mode 700):

    python3 -I -B plans/tools/insurer_map/check_insurer_map.py COPY.sqlite

1. Take a copy of the server's store, never the store itself, and run one cycle on it with the code you want to check. The
   command is step 2 of "Reproduce on a copy" in docs/TROUBLESHOOTING.md: it forces the analysis, which builds the map, and
   keeps the feeds, the fax line and mail switched off.
2. Run the check on that copy. It opens the copy read only and changes nothing.
3. Read the last line. "The map is what the store says": every difference has a reason, and each reason is named with how
   many times it was met. Anything under "DIFFERS, AND NOTHING HERE SAYS WHY" is a mistake in the map or in the check. Find
   out which before anyone reads a price from the map. The exit code is 0 when nothing is under it, else 1.

Useful on the way:

- `--prices 100 --seed 7`: draws 100 random prices for a check by hand, and prints ten to find on the page.
- `--against OTHER.sqlite`: compares two copies row for row: detection's tables, then the map's. Use it for the same store
  analysed twice, or with and without the map's step. Make both on the same day.

It prints counts, dollars, codes, the map's own ids and the store's own keys. It never prints a name, a day of service, a
group number, a claim, a check or a clinician's number. All the same, keep what it prints out of the repository.

What it cannot see: whether a payer's name was read as the right insurer. Look at the names under each insurer on the page.

Some payers write the number of each payment where the contract class goes. The function `numbers_of_payments` tells such numbers
from a plan's own code by how often they come, and the check then reads those lines as if they gave no class.

A price can move inside a year of service. The function `changes` finds that from the payments alone: it cuts a year by its days
into stretches of one price, passes over a short stretch that does not agree, and takes two prices paid side by side all year for
no change. A new clinician's own price is none either: of the payments since, half have to be of clinicians who were paid the price
before, or 3, most of them at the new price (`moved_for_them`; for a price list, of plans that were). What any clinician can bill (a
drug, a test, radiation) is not held to that, but no price moved, whatever the service, where 60 percent of 3 of theirs or more are at
another one (`paid_another`). The price of a row is then what the plan's own payments since say, or what its price list has paid since, where
the plan went with its list. A plan did not go with it where most of its own payments since are at the old price, nor one that was
never paid before that day: no change is told of it. The check compares the month, the price before, what the services before it
come to at the price since, and, row by row, the map's own list of the prices that moved in the price's year and the year before
(`imap_moves`). It does not check the map's list of new plans (`imap_new_plans`).

Medicare pays half for some procedures when they are the second of the day. The function `whole` leaves such payments out wherever
one price is held against another, and `one_that_moved` tells no change between a price and about half of it.

When the map changes: raise `MAP_VERSION` and write the new rule here from its words, not from its code. The check refuses a
map of another version. The tests are in `tests/test_check_insurer_map.py`: they plant one mistake at a time in the map of an
invented practice, and each has to be noticed.
