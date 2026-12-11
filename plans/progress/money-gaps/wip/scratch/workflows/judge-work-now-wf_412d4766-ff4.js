export const meta = {
  name: 'judge-work-now',
  description: 'Judge read: each sampled Work now item read against its full evidence pack, then a skeptic re-reads every item judged wrong',
  phases: [
    { title: 'Judge', detail: 'one agent per batch of 12 packs: a verdict per item, as an experienced biller would give it' },
    { title: 'Verify', detail: 'a skeptic re-reads every item judged not real and tries to refute the verdict' },
  ],
}

const PACKS = '/root/rw-priv/judge/packs'
const BATCHES = args.batches

const CONTEXT = `You judge items from RemitWatch's billers' Work now list for a dermatology practice, the way its most experienced
biller would after looking each claim up in EMA (ModMed, the practice's billing system) and on the payer's remittance. The
owner says the billers keep finding items on the list that are wrong: already worked, paid by the patient (cash at the desk
included), paid by the payer, or not findable. Your verdicts are the gold standard the app's rules will be measured and fixed
against, so be exact and honest in both directions: an item that is real work must be called real.

Each item has an evidence pack: a private, de-identified text file, ${PACKS}/<finding_id>.txt. Read the WHOLE pack with the Read
tool (use offset/limit for a long one; never skip a section). Judge from the pack. Only when it lacks a fact you need, you may
query the private copy it was built from, read only (python3 -I with sqlite3 on 'file:/root/rw-priv/judge/world.sqlite?mode=ro',
EMA's postings in 'file:/root/rw-priv/judge/ema_ledger.sqlite?mode=ro'), a few short queries at most, printing no name, member
id or claim id. Aim for about five minutes an item: a verdict a biller would give, with its evidence, not an essay. Dates are days from the item's service day (D, D+12); "today=D+N"
in ITEM is the day the list was built. Claim ids are aliases (B1C017 is bill B1's claim C017). Names are left out.
Sections:
- ITEM: the item as the list shows it: its signal (the problem), category, payer, codes, amounts in cents (charge, allowed,
  paid, expected, shortfall: the money the item says is owed), state_rule and state_basis (what the app says is due now and
  why), next step words, deadlines.
- DECISIONS: the app's own log of automatic changes to the item. PEOPLE: what people recorded in RemitWatch (often nothing).
- BILL Bn: one bill (the item's is B1; B2... are the same person's other bills within 7 days of the visit). claim_ids, the 835
  answers (remits: claim status 1 processed as primary, 2 as secondary, 4 denied, 19/20 primary or secondary forwarded, 22
  reversal; each line with its adjustments: group CO contractual, PR the patient's share (1 deductible, 2 coinsurance, 3
  copay), OA other, PI payer initiated; reason codes with their text), findings (the other items on the bill), story rows
  (dated evidence: 835 answers, EMA's postings, EMA's A/R rows, billing notes' facts, claim actions), balance (EMA's
  postings reconciled: charge = insurer paid + patient paid + contractual + written off + open).
- 837s SENT FOR Bn: the claims the practice sent (date, payer, frequency 1 original or 7 corrected, lines).
- A/R ROWS AND NOTE FACTS: EMA's A/R rows (who holds the balance: Insurance or Patient, status, denial category, follow-up
  date) and the fixed facts read from billing notes (the note's own words are not kept).

For each item decide, as the biller would:
1. Is there money the practice can still collect, or must act on, as the item says? A denial that an appeal or a corrected
   claim can still win inside its window; a payment below the payer's own usual or contracted rate for that code, after the
   patient's share (the owner: even 5% short is an underpayment, but only after the patient's share and the cuts a payer
   rightly takes: Medicare's 2% sequestration CO-253, a multiple-procedure reduction, a PA or NP paid at 85%); a claim no
   payer answered; a second payer never billed; a payment EMA never posted; a credit to refund.
2. Is it already done: paid later (by this payer, another payer, or the patient in EMA's postings, cash included), worked (an
   appeal, a corrected or new claim, records, a call, a billing note, an EMA claim action dated after the payer's answer,
   which the item does not already account for in its state_basis), settled (a person's write-off with a reason; moved to
   the patient and collected), or not owed (a correct denial: the patient's responsibility, coverage ended, a service the
   plan excludes and the patient was billed)?
3. Is the amount right? 4. Is the next step right for what is due now? If the item's state_basis already says the work was
   done and a follow-up is due, and that is true, the item is real follow-up work.
5. Note other items on the bill that are the same single piece of work (one action fixes them all: a whole claim's denial
   listed line by line, one corrected claim) in same_work_as.

Verdicts (exactly one): real; already_worked; paid_payer; paid_patient; settled_other; not_owed; amount_wrong (real, but
the amount is wrong: give right_amount_cents); step_wrong (real, but the next step is wrong: give right_step); cant_tell (the
pack lacks what you need: say exactly what). For every verdict but real, give the evidence (section and fact, D+N dates and
amounts) and rule_hypothesis: which fact the app's rule missed or misread. Confidence: high, medium or low.
PRIVACY: the packs are private patient data even de-identified. Never copy any of their content into a file, a command, the
repository or anywhere but your final answer, and in your answer use only finding ids, codes, amounts, payer group names,
D+N dates and section names. Commit nothing, change nothing, run no network call.`

const VERDICT = {
  type: 'object',
  properties: {
    items: { type: 'array', items: { type: 'object', properties: {
      finding_id: { type: 'string' },
      verdict: { type: 'string', enum: ['real', 'already_worked', 'paid_payer', 'paid_patient', 'settled_other', 'not_owed', 'amount_wrong', 'step_wrong', 'cant_tell'] },
      right_amount_cents: { type: ['integer', 'null'] },
      right_step: { type: 'string' },
      evidence: { type: 'string' },
      rule_hypothesis: { type: 'string' },
      same_work_as: { type: 'array', items: { type: 'string' } },
      confidence: { type: 'string', enum: ['high', 'medium', 'low'] },
    }, required: ['finding_id', 'verdict', 'right_amount_cents', 'right_step', 'evidence', 'rule_hypothesis', 'same_work_as', 'confidence'] } },
  },
  required: ['items'],
}

const CHECK = {
  type: 'object',
  properties: {
    items: { type: 'array', items: { type: 'object', properties: {
      finding_id: { type: 'string' },
      agree: { type: 'boolean' },
      own_verdict: { type: 'string', enum: ['real', 'already_worked', 'paid_payer', 'paid_patient', 'settled_other', 'not_owed', 'amount_wrong', 'step_wrong', 'cant_tell'] },
      reason: { type: 'string' },
    }, required: ['finding_id', 'agree', 'own_verdict', 'reason'] } },
  },
  required: ['items'],
}

phase('Judge')
const out = await pipeline(BATCHES.map((b, i) => ({ i, ids: b })),
  async (b) => agent(`${CONTEXT}

YOUR BATCH (${b.ids.length} items): read and judge each of these packs:
${b.ids.map(f => `${PACKS}/${f}.txt`).join('\n')}
Return one entry per item, in this order.`, { label: `judge:${b.i + 1}`, phase: 'Judge', schema: VERDICT }),
  async (judged, b) => {
    if (!judged) return { batch: b.i, judged: null, checked: null }
    const wrong = judged.items.filter(x => x.verdict !== 'real')
    if (!wrong.length) return { batch: b.i, judged, checked: null }
    const checked = await agent(`${CONTEXT}

YOU ARE THE SKEPTIC. Another judge read these packs and called each item below NOT real work as listed. Try to REFUTE each
verdict: read the item's whole pack yourself, then say whether you agree, and give your own verdict. Agree only when the pack
proves the judge right; where the judge read a fact wrong, missed a later answer, a takeback, a reversal, a second unit of the
service, or the item's own state_basis already accounts for what the judge calls done, disagree and say why.
The judge's verdicts:
${JSON.stringify(wrong.map(x => ({ finding_id: x.finding_id, verdict: x.verdict, right_amount_cents: x.right_amount_cents, right_step: x.right_step, evidence: x.evidence, rule_hypothesis: x.rule_hypothesis })), null, 1)}
Packs: ${wrong.map(x => `${PACKS}/${x.finding_id}.txt`).join(', ')}`, { label: `verify:${b.i + 1}`, phase: 'Verify', schema: CHECK })
    return { batch: b.i, judged, checked }
  })
return out