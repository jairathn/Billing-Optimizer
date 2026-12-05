"""The dashboard's own money figures on a private copy of the store, read with the app's own code, as of a chosen day.

Development tool, not part of the product. CLAUDE.md ("The dashboard is the answer"): when Claude answers a money
question, its own count is checked against what the dashboard shows, and the two must agree to the cent. This prints the
dashboard's side. It never writes: the store is opened read-only, and the app's lifespan and scheduler are never started.
Counts and dollars only (no ids, names, dates or claim numbers).

    python3 -I -B plans/tools/dashboard/figures.py TREE STORE [DAY]

TREE is a checkout of the code whose dashboard you are checking (a worktree of the release, say). STORE is a private
copy's world.sqlite (plans/tools/world/README.md; run that code over it first with plans/tools/world/cycle_run.py). DAY is
the practice day to count as of, YYYY-MM-DD (default: the store's own today). It prints:

1. Work now (Today's tile and the Worklist's default list: api_ema.TODO_GO, the billers' items) and the owner's line
   (api.OWNER_GO), as api_ema.count gives them to the pages.
2. Each of the two split into skin substitutes, radiation and the rest. When the code has the Worklist's Service filter
   (findings.service_family), the parts are the dashboard's own; before it, the app's own code readers decide
   (states._skin_label_codes, codes.skin_substitute_kind, codes.code_category), items only.
3. Every item in the work-now state and what neither figure counts: Work now counts the claim categories only
   (api_ema.MONEY_CATS), so credit balances to refund, payments EMA never posted and takebacks are on their own pages.
"""
import collections
import datetime
import inspect
import os
import sqlite3
import sys

TREE, STORE = sys.argv[1], sys.argv[2]
DAY = sys.argv[3] if len(sys.argv) > 3 else None
sys.path.insert(0, TREE)
os.environ.pop("VERCEL", None)          # the server's reading of the store; the dashboard's copy holds the same rows
from remitwatch import api, api_ema, codes, runtime, states  # noqa: E402

api._ARCHIVED_DB.set("file:%s?mode=ro" % STORE)
if DAY:
    _base = datetime.date.fromisoformat(DAY)
    runtime.practice_today = lambda offset=0: (_base + datetime.timedelta(days=int(offset or 0))).isoformat()

FAMILIES = (("other", "the rest (no skin substitute, no radiation)"), ("radiation", "radiation"),
            ("skin_substitute", "skin substitutes"), ("unlabeled", "not labeled yet"))
HAS_FILTER = "family" in inspect.signature(api._filters).parameters


def money(cents):
    return f"${cents / 100:,.2f}"


def family_of_code(code):
    code = (code or "").strip()
    if not code:
        return None
    if codes.skin_substitute_kind(code):
        return "skin_substitute"
    return "radiation" if codes.code_category(code.upper()) == "radiation" else "other"


def family_of_item(item):
    """Skin substitute first, then radiation, then the rest: the precedence the Skin substitute label reads codes with."""
    found = {family_of_code(c) for c in states._skin_label_codes(item)} - {None}
    return next((f for f in ("skin_substitute", "radiation") if f in found), "other")


def split(conn, go, whole):
    if HAS_FILTER:
        parts = [(f, api_ema.count(dict(go, family=f))) for f, _label in FAMILIES]
        return [(f, p["n"], p["cents"]) for f, p in parts if p["n"]], "the dashboard's own parts"
    w, params = api_ema._where(conn, dict(go))
    tot = collections.defaultdict(lambda: [0, 0])
    for row in conn.execute(f"SELECT * FROM findings{w}", params):
        item = dict(row)
        f = family_of_item(item)
        tot[f][0] += 1
        tot[f][1] += item.get("shortfall_cents") or 0
    out = [(f, n, c) for f, (n, c) in tot.items()]
    rest = whole["cents"] - sum(c for _f, _n, c in out)
    if rest:
        out.append(("pattern claims in range (not split)", 0, rest))
    return out, "the app's code readers, items only: this code has no Service filter"


print(f"as of {api_ema._today()}")
with api_ema._conn() as conn:
    conn.row_factory = sqlite3.Row
    for name, go in (("Work now (Today's tile)", dict(api_ema.TODO_GO)), ("The owner's line", dict(api.OWNER_GO))):
        whole = api_ema.count(dict(go))
        print(f"\n{name}: {whole['n']:,} items {money(whole['cents'])}")
        parts, basis = split(conn, go, whole)
        labels = dict(FAMILIES)
        order = {f: i for i, (f, _l) in enumerate(FAMILIES)}
        for f, n, c in sorted(parts, key=lambda p: order.get(p[0], 99)):
            print(f"  {labels.get(f, f)}: {n:,} items {money(c)}")
        same = (sum(n for _f, n, _c in parts) == whole["n"] and sum(c for _f, _n, c in parts) == whole["cents"])
        print(f"  parts add up to the whole: {'yes' if same else 'NO'} ({basis})")

    def ids(go):
        w, params = api_ema._where(conn, dict(go))
        return {r[0] for r in conn.execute(f"SELECT finding_id FROM findings{w}", params)}

    tile, own = ids(api_ema.TODO_GO), ids(api.OWNER_GO)
    rows = {r[0]: (r[1], r[2] or 0, r[3]) for r in conn.execute(
        "SELECT finding_id, signal, shortfall_cents, work_state FROM findings")}
    now = {f for f, r in rows.items() if r[2] == "work_now"}
    outside, waiting = now - tile - own, tile - now

    def total(ids_):
        return f"{len(ids_):,} items {money(sum(rows[f][1] for f in ids_))}"

    print(f"\nEvery item in the work-now state: {total(now)}")
    print(f"  counted by neither figure: {total(outside)}")
    by, dollars = collections.Counter(), collections.Counter()
    for f in outside:
        by[rows[f][0]] += 1
        dollars[rows[f][0]] += rows[f][1]
    for signal, n in by.most_common():
        print(f"    {signal}: {n:,} items {money(dollars[signal])}")
    print(f"  counted by Work now while waiting (their follow-up day has come): {total(waiting)}")
