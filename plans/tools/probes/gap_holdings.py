"""Private: the newest self-audit's gap lines (selfcheck_audit_items, list 'gap'), kind by kind, by how RemitWatch holds each
line: no item at all, or the item it set aside by itself (its signal, state, state rule, status, whether it was closed
automatically), and by the code's family (radiation, skin substitute, other). This is the first check of a kind's gap against
the money: a line an item already holds under a rule (done, expired, can't check) is a disagreement between the audit and
that rule, one of which is wrong; a line with no item is a rule detection lacks or money the audit overcounts.

Run audit_probe.py on the copy first (it writes the audit's own tables there). Aggregates only: counts, dollars, signals,
state rules, codes and payer groups. Never a key, a bill, a date or a finding id.
usage: python3 -I -B gap_holdings.py TREE WORLD [CATEGORY ...] > out.json"""
import collections, json, sqlite3, sys

TREE, DB = sys.argv[1:3]
CATS = set(sys.argv[3:])
sys.path.insert(0, TREE)
from remitwatch import codes  # noqa: E402

W = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
row = W.execute("SELECT audit_id FROM selfcheck_audits ORDER BY today DESC, at DESC LIMIT 1").fetchone()
if not row:
    raise SystemExit("no self-audit in this copy: run audit_probe.py first")
cols = {r[1] for r in W.execute("PRAGMA table_info(findings)")}
rule = "f.state_rule" if "state_rule" in cols else "NULL"
auto = "f.auto_note IS NOT NULL" if "auto_note" in cols else "0"


def family(code: str) -> str:
    if codes.is_radiation_code(code):
        return "radiation"
    if codes.skin_substitute_kind(code):
        return "skin_substitute"
    return "other"


def dollars(c: int) -> float:
    return round((c or 0) / 100, 2)


by_hold: dict = collections.defaultdict(lambda: collections.defaultdict(lambda: [0, 0, 0, 0]))
by_family: dict = collections.defaultdict(lambda: collections.defaultdict(lambda: [0, 0]))
by_code: dict = collections.defaultdict(lambda: collections.defaultdict(lambda: [0, 0]))
by_group: dict = collections.defaultdict(lambda: collections.defaultdict(lambda: [0, 0]))
# the shape of the line's key: a bill, or an EMA claim no bill is known for ('link:<n>': selfcheck._Facts), or a credit's or
# a month's fees' own key
by_shape: dict = collections.defaultdict(lambda: collections.defaultdict(lambda: [0, 0]))
for cat, key, cents, sized, charge, grp, sig, ws, srule, status, is_auto in W.execute(
        f"""SELECT i.category, i.key, COALESCE(i.cents, 0), COALESCE(i.sized, 1), COALESCE(i.charge_cents, 0), i.payer_group,
                   f.signal, f.work_state, {rule}, f.status, {auto}
            FROM selfcheck_audit_items i LEFT JOIN findings f ON f.finding_id = i.finding_id
            WHERE i.audit_id = ? AND i.list = 'gap'""", (row[0],)):
    if CATS and cat not in CATS:
        continue
    code = (str(key).split("|") + ["", "", ""])[2]
    hold = "no item" if sig is None else f"{sig} | {ws} | {srule} | {status}{' | closed automatically' if is_auto else ''}"
    h = by_hold[cat][hold]
    h[0] += 1
    h[1] += int(cents) if sized else 0
    h[2] += 0 if sized else 1
    h[3] += 0 if sized else int(charge or 0)
    shape = "ema_claim_no_bill" if str(key).startswith("link:") else str(key).split("|", 1)[0] if str(key).startswith(("credit|", "fee|")) else "bill"
    for table, k in ((by_family, family(code)), (by_code, code or "(none)"), (by_group, grp or "(none)"), (by_shape, shape)):
        t = table[cat][k]
        t[0] += 1
        t[1] += int(cents) if sized else 0


def top(d: dict, n: int = 25) -> list:
    return sorted(d.items(), key=lambda kv: (-kv[1][1], -kv[1][0]))[:n]


out = {"audit_id": str(row[0]), "kinds": {}}
for cat in sorted(by_hold):
    out["kinds"][cat] = {
        "lines": sum(v[0] for v in by_hold[cat].values()),
        "dollars": dollars(sum(v[1] for v in by_hold[cat].values())),
        "by_holding": [{"holding": k, "lines": v[0], "dollars": dollars(v[1]), "unsized_lines": v[2],
                        "unsized_charge_dollars": dollars(v[3])} for k, v in top(by_hold[cat], 40)],
        "by_family": [{"family": k, "lines": v[0], "dollars": dollars(v[1])} for k, v in top(by_family[cat])],
        "by_code": [{"code": k, "lines": v[0], "dollars": dollars(v[1])} for k, v in top(by_code[cat], 15)],
        "by_payer_group": [{"group": k, "lines": v[0], "dollars": dollars(v[1])} for k, v in top(by_group[cat], 12)],
        "by_key_shape": [{"shape": k, "lines": v[0], "dollars": dollars(v[1])} for k, v in top(by_shape[cat])],
    }
print(json.dumps(out, indent=1))
