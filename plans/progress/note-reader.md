# The A/R note reader (wip/note-reader, from wip/integ)

The owner's decision of 2 Dec 2026: EMA's A/R billing notes are free text, and the keyword reader
(states.classify_note) leaves 79% of noted A/R lines with no kind, so work a person did is missed. "Put a lightweight
AI, like Haiku, to analyze the free text in the A/R reports." The owner's rules still hold: the rules decide states and
closures; the AI only reads a note into fixed facts.

## Plan

1. remitwatch/note_reader.py: the reading (Anthropic SDK, structured output, notes.schema_problems, refusal and
   max_tokens handled, effort low, max_tokens 1024), the cleaning of the text before it is sent (the row's own
   identifiers through notes.scrub, ids by shape, every date as a token the answer names), the store of readings by
   note hash (ema_note_readings), the per-run cap, the notes line for the Data tab.
2. ema_reports: the A/R reader keeps the text of the notes not read yet (up to the run's room), reads them after the
   duplicate check, fills note_kind, note_date, note_wait (and note_said, note_by) on the staged rows from the readings.
3. states: the reading reaches the rules only through note_kind, note_date and note_wait. One new kind the rules act on:
   'paid' (a note says the payer paid): never a closure, a check of EMA first (note_says_paid).
4. story: the A/R row in the drawer's story says "Note of <date> read as: <sentence> (read by the AI | read by
   keywords only)".
5. Data tab: how many notes were read by the AI and how many by keywords only, and why.
6. Docs, CLAUDE.md's sentence on where AI is used.

## Progress

(filled in as the work goes)
