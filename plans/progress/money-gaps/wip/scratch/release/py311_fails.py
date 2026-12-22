"""every failure of a py311 run: does its own section end in the one error that build always gives (no Connection.serialize)?"""
import glob, re, sys
from collections import Counter
folder = sys.argv[1]
kinds, odd, files = Counter(), [], Counter()
for f in sorted(glob.glob(folder + "/g_*.log")):
    text = open(f, encoding="utf-8", errors="replace").read()
    failed = re.findall(r"^(?:FAILED|ERROR) (\S+)", text, re.M)
    if not failed: continue
    # a section per failure: a line of underscores with the test's name in it
    parts = re.split(r"^_+ (?:ERROR at \w+ of )?(\S.*?) _+$", text, flags=re.M)
    sections = dict(zip(parts[1::2], parts[2::2]))
    for name in failed:
        short = name.split("::", 1)[1].replace("::", ".")
        body = sections.get(short) or next((b for n, b in sections.items() if n == short.split("[")[0] or n.startswith(short)), "")
        errors = re.findall(r"^E   +(\S.*)$", body, re.M)
        ok = any(re.search(r"'sqlite3\.Connection' object has no attribute '(?:de)?serialize'", e) for e in errors)
        kinds["serialize" if ok else "OTHER"] += 1
        files[name.split("::")[0]] += 1
        if not ok: odd.append((f.split("/")[-1], name, errors[:3]))
print(dict(kinds), "in", len(files), "test files")
for o in odd: print(o[0], o[1][:150], "|", " / ".join(e[:120] for e in o[2]))
