export const meta = {
  name: 'fetch-837-files',
  description: 'Fetch the claim files (837s) from Dropbox into the private copy, N slices whose work lists are built first (README)',
  phases: [{ title: 'Fetch', detail: 'one agent per slice: links from the Dropbox connector, curl through the private helper' }],
}
// FOR A NEW SESSION, pass the settings in the Workflow call's args; never edit them into this file:
//   priv  a mode-700 private folder outside the checkout ($RW_PRIV; the downloads go to priv/f837/dl)
//   trn   this session's transcripts folder, /root/.claude/projects/-home-user-Billing-Optimizer/$CLAUDE_CODE_SESSION_ID
//         (`echo` it; dlx.py finds each agent's Dropbox results there by the marker the agent echoes)
//   checkout  your checkout of the branch, if it is not /home/user/Billing-Optimizer
// and, optional: n, the number of slices the README's split made (default 18); run, a new number for each new run in one
// session (default 1), so that each slice's marker is found in one transcript only.
const ARGS = (typeof args === 'object' && args) || {}
const N = ARGS.n || 18
const RUN = ARGS.run || 1
if (!/^[0-9]+$/.test(String(N)) || !/^[0-9]+$/.test(String(RUN))) throw new Error('n and run must be numbers')
const setting = (key, shape, what) => {
  const v = String(ARGS[key] === undefined ? '' : ARGS[key])
  if (!shape.test(v)) throw new Error(`args.${key} must be ${what}: see the note at the top of the script`)
  return v
}
const PATH_SHAPE = /^\/[A-Za-z0-9_.\/-]+$/
const PRIV = setting('priv', PATH_SHAPE, 'an absolute path')
const TRN = setting('trn', PATH_SHAPE, 'an absolute path')
const CHECKOUT = ARGS.checkout === undefined ? '/home/user/Billing-Optimizer'
  : setting('checkout', PATH_SHAPE, 'an absolute path')
const W = `RW_PRIV=${PRIV} RW_TRANSCRIPTS=${TRN} bash ${CHECKOUT}/plans/tools/world3/f837.sh`
const SCHEMA = {
  type: 'object',
  properties: {
    slice: { type: 'integer' },
    done: { type: 'integer' },
    total: { type: 'integer' },
    pending: { type: 'integer' },
    cycles: { type: 'integer' },
    failed_link_calls: { type: 'integer' },
    notes: { type: 'string' },
  },
  required: ['slice', 'done', 'total', 'pending', 'cycles', 'failed_link_calls', 'notes'],
}
const prompt = k => `You fetch one slice (number ${k}) of Dropbox files into a private local folder. This is mechanical work: follow the steps exactly.

Privacy: never print, repeat, summarize or write anywhere a download URL, a file name, a path or any file content. Never open, cat, head or list the downloaded files. The helper prints only counts and opaque ids; your final answer holds counts only.

Step 1. Load the Dropbox link tool: ToolSearch with query "select:mcp__Dropbox__download_link".
Step 2. Run this exact command; it prints your marker (a short word):
  echo "RWF$((60000+${k}))R${RUN}X$((${k}*7+13))"
Step 3. Run: ${W} init ${k} <the marker exactly as step 2 printed it>
  It must print "transcript found". If it prints anything else, run step 3 once more; if it still fails, stop and report it in notes.
Step 4 (the loop). Run: ${W} cycle ${k}
  It prints, after the first round, "batch ok A failed B curl rc C"; then "done X of Y pending Z"; then up to 4 lines, each a JSON array of up to 25 ids like "id:...".
  - If pending is 0, go to step 5.
  - Otherwise call mcp__Dropbox__download_link once for each printed array, all in one message (parallel), with entries set to that array exactly as printed and expiration_in_sec 900. Do not look at or repeat the links. Then run the cycle command again.
  - If a download_link call fails with a tool error, call it again with the array split into two halves; an id that still fails is left (count the failed calls).
  - If two cycles in a row print the same pending count and "batch ok 0", stop and report that in notes.
Step 5. Return the counts: slice ${k}, done X, total Y, pending Z (from the last cycle line), how many cycle commands you ran, how many download_link calls failed, and a one-line note (no names, paths or links).`
phase('Fetch')
const results = await parallel(Array.from({ length: N }, (_, k) => () =>
  agent(prompt(k), { label: `fetch:${k}`, phase: 'Fetch', schema: SCHEMA, effort: 'low' })))
const ok = results.filter(Boolean)
const sum = f => ok.reduce((a, r) => a + (r[f] || 0), 0)
log(`slices returned ${ok.length}/${N}; done ${sum('done')} of ${sum('total')}; pending ${sum('pending')}`)
return { slices: results, done: sum('done'), total: sum('total'), pending: sum('pending'), failed_link_calls: sum('failed_link_calls') }
