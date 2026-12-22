"""Break checks of the four audit changes, in the copy bk1 only: each rule taken out alone, the new tests run on the compact store, the file put back."""
import subprocess, sys, pathlib, os
T = pathlib.Path("/tmp/claude-0/s/878973820359/scratchpad/bk1")
F = T / "remitwatch/selfcheck.py"
src = F.read_text(encoding="utf-8")
B = {
 "paid status, first payer": ('''        if _ema_settled(e):
            continue                            # EMA calls the claim paid and holds nothing open on the line: settled
''', '''        if "paid" in (e.get("status") or set()):
            continue
'''),
 "paid status, next payer": ('''        if _ema_settled(e) or int(e.get("balance") or 0) < 0:''', '''        if "paid" in (e.get("status") or set()) or int(e.get("balance") or 0) < 0:'''),
 "a dollar is nothing": ('''int(e.get("balance") or 0) <= TOKEN_CHARGE_CENTS''', '''int(e.get("balance") or 0) <= 0'''),
 "never settled": ('''    return "paid" in (e.get("status") or set()) and int(e.get("balance") or 0) <= TOKEN_CHARGE_CENTS''', '''    return False'''),
 "copy hides the share": ('''    day = max((d for d, st, sh in own if st in ("1", "19") and sh > 0), default=None)''', '''    day = max((d for d, st, sh in own if st in ("1", "19")), default=None)'''),
 "denied since stays in the note": ('''and not any(d[1] > r[1] and not of._another_claim(d, r) for d in denied):''', '''and True:'''),
 "any denial takes the share": ('''and not any(d[1] > r[1] and not of._another_claim(d, r) for d in denied):''', '''and not any(d[1] > r[1] for d in denied):'''),
 "a copy is a denial": ('''        return r[2] <= 0 and r[5] <= 0 and not copy and self._reasons(r)[1]''', '''        return r[2] <= 0 and r[5] <= 0'''),
 "two claims one share": ('''                if not taken or (all(of._another_claim(rows[0], x) for x in taken) and sum(r[15] for r in (*taken, *rows)) <= e["charges"]):''', '''                if not taken:'''),
 "every claim a share": ('''                if not taken or (all(of._another_claim(rows[0], x) for x in taken) and sum(r[15] for r in (*taken, *rows)) <= e["charges"]):''', '''                if True:'''),
 "second payer asked before": ('''            if any(r[14] in of.next and r[7] != "22" and not own(r) for of in ofs for r in of.rows):
                continue
''', ''''''),
 "placed by what stands today": ('''                stood[r[1]] = [x for x in self._stood(r[1]) if x[7] in ("1", "19") and allows(x)]''', '''                stood[r[1]] = [x for x in self.stand if x[7] in ("1", "19") and allows(x)]'''),
 "reversals forgotten": ('''        return _standing(rows, self.why, {t[14]: p[14] for t, p in _what_stands(rows)[3]})
''', '''        return [r for r in rows if r[7] != "22"]
'''),
 "one question a service": ('''    shares = _others_shares(ans, grp, after.__contains__)''', '''    shares = _others_shares(ans, grp, lambda lk: bool(CONN.execute("SELECT 1 FROM adjustments a WHERE a.reason_code IN ('22', '23') AND a.group_code <> 'PR' AND a.line_key = ? LIMIT 1", (lk,)).fetchone()))'''),
}
only = sys.argv[1:]
env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
for name, (a, b) in B.items():
    if only and not any(o in name for o in only): continue
    n = src.count(a)
    if n != 1: print("NOT APPLIED", name, n); continue
    new = src.replace(a, b)
    if name == "one question a service":
        new = new.replace('''    # the money lines of the denied services that were processed after another payer's (a share: _shares_beside)\n''', '''    global CONN\n    CONN = conn\n''')
    F.write_text(new, encoding="utf-8")
    try:
        r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_audit_release_review.py", "-k", "compact"], cwd=T, env=env, capture_output=True, text=True, timeout=280)
        last = r.stdout.strip().splitlines()
        print(("caught    " if r.returncode == 1 else "NOT CAUGHT" if r.returncode == 0 else f"exit {r.returncode}"), name, "|", last[-1][:80])
        for l in last:
            if l.startswith("FAILED"): print("      ", l.split("::")[1][:140])
    finally:
        F.write_text(src, encoding="utf-8")
    sys.stdout.flush()
print("restored", F.read_text(encoding="utf-8") == src)
