"""Private: wait until both live sites run a commit, after a push to main. Prints a time, the site kind and the commit,
never an address.

usage: timeout 1900 python3 plans/tools/poll_health.py <private folder>/sites.txt <full commit sha>

The server answers /api/health (no login) with the commit it runs; this cloud environment's network allows its host. The
serverless site's host is not allowed here: its deployment is read from GitHub's commit status (context "Vercel")
with `gh api`, which this environment's git proxy serves."""
import json, re, ssl, subprocess, sys, time, urllib.request
SITES, WANT = sys.argv[1], sys.argv[2]
text = open(SITES).read()
bases = []
for u in re.findall(r"https?://[^\s\"'<>]+", text):
    b = re.match(r"https?://[^/]+", u).group(0)
    if b not in bases and "vercel" not in b:
        bases.append(b)
ctx = ssl.create_default_context(cafile="/root/.ccr/ca-bundle.crt")
deadline = time.time() + 1800
server_ok = vercel_ok = False
while time.time() < deadline and not (server_ok and vercel_ok):
    if not server_ok:
        for b in bases:
            try:
                with urllib.request.urlopen(b + "/api/health", context=ctx, timeout=30) as r:
                    j = json.loads(r.read(20000))
                if str(j.get("commit", "")).startswith(WANT[:7]):
                    server_ok = True
                    print(time.strftime("%H:%M:%S"), "server runs", j.get("commit"), "ok:", j.get("ok"), flush=True)
            except Exception as e:
                pass
    if not vercel_ok:
        try:
            out = subprocess.run(["gh", "api", f"repos/jairathn/Billing-Optimizer/commits/{WANT}/status", "--jq",
                                  "[.state, ([.statuses[] | select(.context==\"Vercel\") | .state] | first)] | @tsv"],
                                 capture_output=True, text=True, timeout=60).stdout.strip()
            if out.split("\t")[-1] in ("success", "failure", "error"):
                vercel_ok = True
                print(time.strftime("%H:%M:%S"), "vercel deployment:", out.split("\t")[-1], flush=True)
        except Exception:
            pass
    if not (server_ok and vercel_ok):
        time.sleep(30)
print("server_ok", server_ok, "vercel_done", vercel_ok)
