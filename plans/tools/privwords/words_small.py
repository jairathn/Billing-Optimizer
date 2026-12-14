"""Private: the list for tests/test_docs.py's private-word test (REMITWATCH_PRIVATE_WORDS): the core words that are not
people's names (by core_origin.json: the practice's payee names, ids, address and bank numbers, the NPIs, EMA's host), plus
core_extra.txt (the live sites' addresses, added by hand), less other_meanings.txt (one word a line, a tab, then why: a word
main's own code already uses with another meaning). Writes $RW_PRIV/words/core_small_ok.txt (mode 600); prints counts only.
usage: RW_PRIV=<private folder> python3 -I -B words_small.py"""
import json, os
W = os.environ["RW_PRIV"] + "/words"
os.umask(0o077)
NOT_NAMES = {"payee_name", "payee_npi", "payee_tin", "payee_id", "payee_bank_routing", "payee_account", "isa_receiver",
             "gs_receiver", "receiver_id", "payee_other_ids", "payee_address", "npi", "ema_host"}
def lines(name):
    try: return [l.rstrip("\n") for l in open(f"{W}/{name}", encoding="utf-8") if l.strip()]
    except FileNotFoundError: return []
core = lines("core.txt")
origin = json.load(open(f"{W}/core_origin.json"))
small = {w for i, w in enumerate(core) if set(origin.get(str(i + 1), [])) & NOT_NAMES} | set(lines("core_extra.txt"))
other = {l.split("\t")[0] for l in lines("other_meanings.txt") if not l.startswith("#")}
ok = sorted(small - other)
with open(f"{W}/core_small_ok.txt", "w", encoding="utf-8") as f:
    for w in ok: f.write(w + "\n")
print("not names", len(small), "| set aside", len(small & other), "| written", len(ok))
