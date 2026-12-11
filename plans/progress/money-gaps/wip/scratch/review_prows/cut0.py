import re, sys
S='/tmp/claude-0/s/930212557688/scratchpad/review_prows'
s = open(f'{S}/run0.log').read()
body = re.sub(r'\s*\[\s*\d+%\]', '', s)
chars = [c for c in body if c in '.FsExX']
print(len(chars), ''.join(c for c in chars if c in 'FE') or 'no-fail', [i for i,c in enumerate(chars) if c in 'FE'])
