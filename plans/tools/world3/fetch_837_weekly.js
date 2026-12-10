export const meta = {
  name: 'fetch-837-weekly',
  description: 'List Dropbox folders (FOLDERS, or args.paths) and fetch their claim files (837s) into the private copy',
  phases: [{ title: 'Fetch', detail: 'one agent: list, build the work list (claim files only), fetch with the private helper' }],
}
// FOR A NEW SESSION, pass the settings in the Workflow call's args; never edit them into this file (the namespace id is
// private, and an edited tracked file can be committed by mistake):
//   priv  a mode-700 private folder outside the checkout ($RW_PRIV; the downloads go to priv/f837/dl)
//   trn   this session's transcripts folder, /root/.claude/projects/-home-user-Billing-Optimizer/$CLAUDE_CODE_SESSION_ID
//         (`echo` it; dlx.py finds each agent's Dropbox results there by the marker the agent echoes)
//   ns the shared folder's namespace id, digits only (list_folder's ns_path for any file in /Trizetto Data shows it as
//         ns:<id>//...): the build step maps it to the folder's name
//   checkout  your checkout of the branch, if it is not /home/user/Billing-Optimizer
// the weekly folders under /Trizetto Data to list (on 10 Dec, the eight of Sept 28 to Nov 20 2026 that the main listing missed)
const FOLDERS = ['9_28-10_2', '10-5-26 - 10-9-26', '10-12-26 - 10-16-26', '10-19-26 to 10-23-26', '10-26-26 to 10-30-26', '11-2-226 to 11-6-26', '11-9-26 to 11-13-26', '11-16-26 to 11-20-26']
// and, optional: paths, the Dropbox folders to list (default: FOLDERS under /Trizetto Data); k, the state folder's name
// (default 99; 'master' for the one listing of all /Trizetto Data, README); fetch, false to stop after the work list
// (the listing for the slices of fetch_837_files.js); run, a new number for each new run in one session (default 1), so
// that each run's marker is found in one transcript only.
const ARGS = (typeof args === 'object' && args) || {}
const setting = (key, shape, what) => {
  const v = String(ARGS[key] === undefined ? '' : ARGS[key])
  if (!shape.test(v)) throw new Error(`args.${key} must be ${what}: see the note at the top of the script`)
  return v
}
const PATH_SHAPE = /^\/[A-Za-z0-9_.\/-]+$/
const PRIV = setting('priv', PATH_SHAPE, 'an absolute path')
const TRN = setting('trn', PATH_SHAPE, 'an absolute path')
const NS_ID = setting('ns', /^[0-9]+$/, "the shared folder's namespace id (digits)")
const CHECKOUT = ARGS.checkout === undefined ? '/home/user/Billing-Optimizer'
  : setting('checkout', PATH_SHAPE, 'an absolute path')
const W = `RW_PRIV=${PRIV} RW_TRANSCRIPTS=${TRN} bash ${CHECKOUT}/plans/tools/world3/f837.sh`
const NS = JSON.stringify({ [`ns:${NS_ID}//`]: 'Trizetto Data/' })
const PATHS = ARGS.paths || FOLDERS.map(f => '/Trizetto Data/' + f)
const K = ARGS.k === undefined ? 99 : ARGS.k
const FETCH = ARGS.fetch !== false
const RUN = ARGS.run || 1
if (!/^[0-9A-Za-z_]+$/.test(String(K)) || !/^[0-9]+$/.test(String(RUN))) throw new Error('k must be a word of letters, digits and _, run a number')
const SCHEMA = {
  type: 'object',
  properties: {
    folders_listed: { type: 'integer' }, list_calls: { type: 'integer' }, claim_files: { type: 'integer' },
    done: { type: 'integer' }, pending: { type: 'integer' }, failed_link_calls: { type: 'integer' }, notes: { type: 'string' },
  },
  required: ['folders_listed', 'list_calls', 'claim_files', 'done', 'pending', 'failed_link_calls', 'notes'],
}
phase('Fetch')
const r = await agent(`You fetch Dropbox files into a private local folder. Mechanical work: follow the steps exactly.

Privacy: never print, repeat, summarize or write anywhere a download URL, a file name or any file content. Never open, cat,
head or list the downloaded files. The helper prints only counts and opaque ids; your final answer holds counts only. Folder
names below are fine to use.

Step 1. Load the tools: ToolSearch with query "select:mcp__Dropbox__list_folder,mcp__Dropbox__download_link".
Step 2. Run: echo "RWW${K}R${RUN}X$((7*11+${RUN}))"   (it prints your marker word)
Step 3. Run: ${W} init ${K} <the marker exactly as printed>   (it must print "transcript found")
Step 4. List each of these folders, one at a time, with mcp__Dropbox__list_folder: the path as given, recursive true,
object_types ["file"], max_results 600. While has_more is true, call it again with only the cursor (copy the cursor from the
response; when a response was saved to a file, take only the cursor and has_more out of the file with a short python command
that prints nothing else). Folders: ${PATHS.map(f => JSON.stringify(f)).join(', ')}.
Step 5. Run: RW_DROPBOX_NS='${NS}' ${W} build ${K}   (it prints the work list's counts and "claim files kept: N")
${FETCH ? `Step 6 (the loop). Run: ${W} cycle ${K}
  It prints, after the first round, "batch ok A failed B curl rc C"; then "done X of Y pending Z"; then up to 4 lines, each a
  JSON array of up to 25 ids.
  - If pending is 0, go to step 7.
  - Otherwise call mcp__Dropbox__download_link once for each printed array, all in one message, with entries set to that
    array exactly as printed and expiration_in_sec 900. Do not look at or repeat the links. Then run the cycle command again.
  - If a download_link call fails, call it again with the array split into two halves; an id that still fails is left.
  - If two cycles in a row print the same pending count and "batch ok 0", stop and report it in notes.` : 'Step 6. Nothing to fetch in this run: done is 0 and pending is the claim files kept.'}
Step 7. Return the counts: folders listed, list_folder calls made, claim files kept, done, pending, failed link calls, and a
one-line note (no names, paths or links).`, { label: FETCH ? `fetch:${K}` : `list:${K}`, phase: 'Fetch', schema: SCHEMA, effort: 'low' })
return r
