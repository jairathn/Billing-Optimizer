"""usage: python3 make_handoff.py <filled block> <out file>: main's HANDOFF.md with the new Now block in front of release 1's."""
import re, sys
block = open(sys.argv[1]).read().rstrip("\n") + "\n\n"
t = open("/root/rw-main/plans/HANDOFF.md").read()
old = "### Now (14 Dec 2026, 22:05 UTC, session on `claude/serene-rubin-kr4sui`): release 1 is checked and goes to main; release 2 is next\n"
assert t.count(old) == 1
new = "### Earlier on 14 Dec (22:05 UTC, session on `claude/serene-rubin-kr4sui`): release 1 is checked and goes to main; release 2 is next\n"
t = t.replace(old, block + new)
last = '''Last updated: 2026-12-11, 16:30 UTC (the "Now" block: paused on the owner's word at a stopping point, two releases planned,
nothing released; the 9 Dec 02:00 block below is the handoff of what is live and what waits on the owner).
'''
assert t.count(last) == 1
when = re.search(r"### Now \((22 Dec 2026, [^,]+)", block).group(1)
t = t.replace(last, f'''Last updated: {when} (the "Now" block: release 2 is checked and goes to main; what is left waits on the owner's
answers).
''')
was = '''Since 9 Dec one session at a time works on `claude/serene-rubin-kr4sui` (the Now block): fetch it, and push to it with
`git push origin <your branch>:claude/serene-rubin-kr4sui` once the checks of the progress file's step 2a pass
(`plans/progress/money-gaps.md`).'''
assert t.count(was) == 1
t = t.replace(was, '''Since 15 Dec one session at a time works on `claude/epic-davinci-imb6tj` (the Now block), which holds everything
`claude/serene-rubin-kr4sui` held: fetch it, and push to it once the checks of the progress file's step 2a pass
(`plans/progress/money-gaps.md`).''')
open(sys.argv[2], "w").write(t)
print(len(t.splitlines()), "lines; markers left:", sorted(set(re.findall(r"@@\w+@@", t))), "; long dashes:", t.count("\u2014"))
