"""Private: hits in the NEW tree's scan that the OLD tree's scan does not have, by (file, list, list line) counts.
Prints path:line and the list name and line number only. usage: words_compare.py OLD.json NEW.json"""
import collections, json, sys
old = json.load(open(sys.argv[1])); new = json.load(open(sys.argv[2]))
co = collections.Counter((p, b, i) for p, _, b, i in old)
seen = collections.Counter(); out = []
for p, n, b, i in new:
    k = (p, b, i); seen[k] += 1
    if seen[k] > co[k]: out.append((b, p, n, i))
by = collections.Counter(b for b, *_ in out)
print("new hits:", dict(by) or 0)
for b, p, n, i in sorted(out): print(f"  {b}: {p}:{n} (list line {i})")
