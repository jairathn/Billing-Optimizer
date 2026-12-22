"""Break checks of the four audit changes, in the copy bk1 only: each rule taken out alone, the new tests run on the compact store, the file put back."""
import subprocess, sys, pathlib, os
T = pathlib.Path("/tmp/claude-0/s/878973820359/scratchpad/bk3")
F = T / "remitwatch/selfcheck.py"
src = F.read_text(encoding="utf-8")
B = {
 "answers added up": ("""        if sum(charge.get(a[6], 0) for a in own) > room:""", """        if False:"""),
 "newest day alone": ("""                if not share or took + cost <= room:""", """                if not share:"""),
 "every day": ("""                if not share or took + cost <= room:""", """                if True:"""),
 "the other payer's share too": ("""    own = [a for a in ans if _own_payer(*_group_kind(a[3], a[4]), e["group"], e["kind"])] or ans""", """    own = ans"""),
 "oldest first": ("""            for day in sorted((d for d, x in left.items() if x > 0), reverse=True):""", """            for day in sorted((d for d, x in left.items() if x > 0)):"""),
 "always the newest": ("""        if sum(charge.get(a[6], 0) for a in own) > room:""", """        if True:"""),
 "no patient's payment": ("""    share -= max(0, int(e["pat_paid"] or 0))
    return share if share > 100 else 0""", """    return share if share > 100 else 0"""),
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
        r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_audit_release_review.py", "-k", "compact and (share_the_first_payer_left_twice or own_deductible_is_no)"], cwd=T, env=env, capture_output=True, text=True, timeout=280)
        last = r.stdout.strip().splitlines()
        print(("caught    " if r.returncode == 1 else "NOT CAUGHT" if r.returncode == 0 else f"exit {r.returncode}"), name, "|", last[-1][:80])
        for l in last:
            if l.startswith("FAILED"): print("      ", l.split("::")[1][:140])
    finally:
        F.write_text(src, encoding="utf-8")
    sys.stdout.flush()
print("restored", F.read_text(encoding="utf-8") == src)
