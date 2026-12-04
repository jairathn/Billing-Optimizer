# The put-back fix's check (4 Dec 2026)

The independent check of the put-back fix (f626556: a put-back keeps a day of real work) wrote these tests. Named
`rt_*.py` so a plain `pytest` run does not collect them; invented data only, both store kinds. Run them from the
repository's root by naming them. On the release (ef1e517) all 8 fail (4 tests, 2 store kinds):

- `rt_pbchk_note_gone.py` (medium, older than the fix): a put-back takes away the day of a note a run read after the
  report once the next A/R holds only the line's newer note. The scoreboard's Worked loses that day for good.
- `rt_pbchk_chain_record.py` (low): a put-back of a report that stood on an earlier report keeps only the first report's
  record, so a day in its own report's record can go.
- `rt_pbchk_older_evidence.py` (low): a put-back of a report an older release made does not read the evidence on file.
- `rt_pbchk_safe_mode.py` (low, older than the fix): safe mode brings back a day a put-back took away while the held run
  ran.

The check's fix for the first three: while a report stands, have each run record the days its evidence gives without the
report's own lines, and keep those days at the put-back; read the evidence whatever the record holds. For safe mode:
write the days a put-back took into its undo line and take them away again after a hold. Two questions without a test:
a server run that read an item's days before a put-back may save them back after it (older, since E-4), and the
put-back's evidence read took about 0.4 s inside the server's write lock on an invented store of 300,000 payments.
