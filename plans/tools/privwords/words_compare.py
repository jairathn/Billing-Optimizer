"""Private: hits in the NEW tree's scan that the OLD tree's scan does not have, by (file, list, list line) counts:
every occurrence counts, so a second one in a file is new. Prints path:line, the list's name and the list's line
number only; a path that holds a private word (a path_ hit in either scan) shows as "path withheld" with the digest
words_scan.py prints for it. usage: words_compare.py OLD.json NEW.json"""
import collections, hashlib, json, sys
old = json.load(open(sys.argv[1])); new = json.load(open(sys.argv[2]))
hidden = {p for p, _, b, _ in old + new if b.startswith("path_")}


def shown(p):
    if p not in hidden:
        return p
    return "path withheld (%s)" % hashlib.sha256(p.encode("utf-8", "surrogateescape")).hexdigest()[:12]


co = collections.Counter((p, b, i) for p, _, b, i in old)
seen = collections.Counter(); out = []
for p, n, b, i in new:
    k = (p, b, i); seen[k] += 1
    if seen[k] > co[k]: out.append((b, p, n, i))
by = collections.Counter(b for b, *_ in out)
print("new hits:", dict(by) or 0)
for b, p, n, i in sorted(out): print(f"  {b}: {shown(p)}:{n} (list line {i})")
