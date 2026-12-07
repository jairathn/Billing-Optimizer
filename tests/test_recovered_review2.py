"""
The second independent review of the Recovered change (073ebbc on wip/recovered-worked; the owner, 29 Nov 2026:
"RemitWatch hasn't saved us any money because nothing has been worked on the platform yet"). Recovered through
RemitWatch is results' bucket (a) and nothing else: money paid after a person's work in RemitWatch inside the payer's
answer time. Each test failed on 073ebbc for the reason its docstring gives; most are the reviewer's own (two lenses:
money, and hosts, pages and words), three are changed where the fix took another road (said where), and the last ones
of each part are added to hold the fix's own rules.

The rules these tests hold (both store kinds wherever a store is used):
- a reversal takes back the payment it names (never the newest money), and money taken back and paid again counts in the
  weaker of the two payments' groups, so money paid again after the payer's answer time, or first paid before anyone
  worked the item, is never Recovered; the proof names the day the money was first paid, and the lift reads that day;
- work after RemitWatch read the payment's remittance never brought it (an 835 often comes days before its payment date);
- a check EMA posted that an 835 reversal took back is no answer won; money taken back that was paid before the flag
  never takes money paid after it;
- an archived item an older build saved still adds up in every figure split by day, work or person;
- the serverless run that analyses leaves the Results figures to the chain's next run, and its weekly email waits for
  them; a fault in the figures' check never costs a run its analysis; an email of figures worked out on an earlier day
  says that day; a week frozen under earlier counting rules says so; every list, card, chart and panel uses the words
  the figures use.

Every patient, claim, check, payer, person and amount is invented (the builders of tests/test_results.py,
tests/test_states.py and tests/test_cycle_converges.py's world). The fax answer time is the payer's default (45 days with
few answers on file), as in tests/test_results.py.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import os
import re
import shutil
import subprocess

import pytest

from remitwatch import results, runtime
from tests import ema_fixtures as F
from tests.test_results import TODAY, _env, dash, denial, ema_line, ema_pay, fax, money_of, paid, run  # noqa: F401  (_env: the practice's zone)
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import event, item, ln, remit  # noqa: F401


def reverse(s, n, sub, on, amount, charge=150):
    """An 835 reversal (status 22) of submission `sub` of claim n's bill: the payer takes back `amount` dollars it paid."""
    adj = [("CO", "45", -(charge - amount))] if amount < charge else []
    return remit(s, trace=F.check_no(n * 1000 + sub * 10 + 7), paid_on=on,
                 claims=[{"pcn": F.claim_id(n, sub=sub), "status": "22", "received": "2026-04-02",
                          "lines": [ln("99213", -charge, -amount, adj)]}])


def _ids(s, key):
    return {f for f, _c in results.list_entries(s.conn, key, TODAY)}


# ============================================================ Recovered: money paid inside the payer's answer time only
def test_money_taken_back_and_paid_again_long_after_the_answer_time_is_not_recovered(store):
    """A fax on Apr 5; the payer pays $90 on Apr 20 (15 days later: after work in RemitWatch). On May 1 it takes the $90
    back (an 835 reversal). On Jun 25, 81 days after the fax and past the payer's 45-day answer time, with no more work in
    RemitWatch, it pays $90 again. The money that stands came after the answer time: bucket (c), as the Jun 25 payment's
    own row says. settle() pays the owed $90 back 'counted as that money was' whatever the day, so Recovered says $90,
    credited to the April fax (on db81d94: $0)."""
    fid, _ = denial(store, 1)
    fax(store, fid, "2026-04-05")
    paid(store, 1, on="2026-04-20", amount=90, sub=2)
    reverse(store, 1, 2, "2026-05-01", 90)
    paid(store, 1, on="2026-06-25", amount=90, sub=3)
    run(store)
    m = dash(store)["money"]
    assert m["returned_cents"] == 9000                      # every dollar after the flag, once
    assert (m["a_cents"], m["c_cents"]) == (0, 9000), money_of(store, fid)["events"]
    assert results.scoreboard(store.conn, TODAY)["recovered_cents"] == 0


def test_a_reprocessing_long_after_the_answer_time_never_keeps_the_reversed_payment_in_recovered(store):
    """The same on one remittance: on Jun 25 (81 days after the fax) the payer reverses the $90 it paid on Apr 20 and pays
    $90 again. The same-day netting takes the reversal out of the Jun 25 payment and leaves the reversed Apr 20 payment
    counted in Recovered ($90; its own row says 'reversed on 2026-06-25'). On db81d94: Recovered $0, $90 after the flag."""
    fid, _ = denial(store, 1)
    fax(store, fid, "2026-04-05")
    paid(store, 1, on="2026-04-20", amount=90, sub=2)
    reverse(store, 1, 2, "2026-06-25", 90)
    paid(store, 1, on="2026-06-25", amount=90, sub=3)
    run(store)
    m = dash(store)["money"]
    assert m["returned_cents"] == 9000
    assert (m["a_cents"], m["c_cents"]) == (0, 9000), money_of(store, fid)["events"]


def test_a_reversal_takes_back_the_payment_it_reverses_before_newer_money_paid_late(store):
    """A fax on Apr 5; $40 paid on Apr 20 (after work, inside the answer time); $50 paid on Jun 10 (66 days after the fax:
    no work in time); on Jun 15 the payer reverses the Apr 20 payment. The reversal takes back the newest money (the Jun 10
    payment's) instead of the payment it names, so Recovered keeps the reversed $40, and the item's rows do not reconcile:
    the Apr 20 row says 'reversed on 2026-06-15' and counts $40, the Jun 10 row counts $10 of $50 with no word of what
    took the rest. On db81d94: Recovered $0, $50 after the flag."""
    fid, _ = denial(store, 1)
    fax(store, fid, "2026-04-05")
    paid(store, 1, on="2026-04-20", amount=40, sub=2)
    paid(store, 1, on="2026-06-10", amount=50, sub=3)
    reverse(store, 1, 2, "2026-06-15", 40)
    run(store)
    m = dash(store)["money"]
    assert m["returned_cents"] == 5000
    assert (m["a_cents"], m["c_cents"]) == (0, 5000), money_of(store, fid)["events"]
    for e in money_of(store, fid)["events"]:
        if e["cents"] > 0 and "reversed on" in (e.get("rule") or ""):
            assert not e["counted_cents"], e                  # a payment the payer reversed is no longer counted


# ======================================================================================= the lift and the outcomes
def test_money_first_paid_before_the_work_is_never_money_the_work_brought_in_the_lift(store):
    """Nobody works the item; the payer pays $50 on Apr 10 and takes it back on Apr 15; a fax on Apr 20; $50 again on May 1.
    The attribution says the May 1 money 'pays back money the payer had paid on 2026-04-10' and counts it in (c): Recovered
    $0 for the item. The lift reads first_money from the restored part's day (May 1), so it calls the item worked before
    its money came and lists it with the worked items that brought money ($50): the lift credits the work with money the
    attribution says was paid before it, and the Results page shows the same item as worked and paid by the work and as
    $0 recovered through RemitWatch (on db81d94 the item was $50 after work and worked in the lift: the two agreed)."""
    fid, _ = denial(store, 1)
    paid(store, 1, on="2026-04-10", amount=50, sub=2)
    reverse(store, 1, 2, "2026-04-15", 50)
    fax(store, fid, "2026-04-20")
    paid(store, 1, on="2026-05-01", amount=50, sub=3)
    run(store)
    m = dash(store)["money"]
    assert (m["a_cents"], m["c_cents"]) == (0, 5000)          # the attribution: none of it is RemitWatch's
    assert fid not in _ids(store, "lift:worked:paid"), money_of(store, fid)["events"]
    assert fid in _ids(store, "lift:unworked:paid")


def test_a_check_ema_posted_after_the_work_that_an_835_reversal_took_back_is_no_answer_won(store):
    """This round's rule: 'a payment its reversal took back is no answer won' (paid_after skips e['reversed']). Only the 835
    pairs carry the mark: a check EMA posted after the fax (no 835 carries it) that an 835 reversal took back on May 1
    (results pairs them: rev_of) still makes the item an answer won, while nothing is counted on it and the outcomes list
    it at the same time as worked and still waiting with no money."""
    fid, _ = denial(store, 1, ema_link=F.link_no(1))
    ema_line(store, F.link_no(1), bill=F.bill_id(1))
    fax(store, fid, "2026-04-05")
    ema_pay(store, F.link_no(1), posted="2026-04-20", cents=9000, check="PAPER1")
    reverse(store, 1, 2, "2026-05-01", 90)
    run(store)
    assert dash(store)["money"]["returned_cents"] == 0
    att = results.attribute(store.conn, TODAY)
    assert att["answered"].get(fid) != "win", att["answered"]


# =========================================================================== Recovered never holds money paid before the work
def test_a_payment_whose_835_was_on_file_before_the_work_is_never_recovered_by_it(store):
    """The payer's 835 is read by RemitWatch on Apr 14 (its file's ingested_at); it pays $90 with an EFT dated Apr 20. A
    biller logs a call on Apr 16, after the payer's answer was already on file. _bucket compares the work with the EFT
    date only, so the $90 is Recovered through RemitWatch, credited to a call made after the payer had answered.
    states.py keeps the 835's read moment ('read') for exactly this ('an 835 often comes days before the payment date it
    carries'); results never reads it. (This predates the round: db81d94 counts it too.)"""
    fid, _ = denial(store, 1)
    tk = paid(store, 1, on="2026-04-20", amount=90, sub=2)
    store.conn.execute("INSERT INTO files (sha256, source_name, ingested_at, status) VALUES (?,?,?,?)",
                       ("filehash-rv3-1", "invented.835", "2026-04-14T15:00:00+00:00", "ok"))
    store.conn.execute("UPDATE transactions SET file_sha256=? WHERE transaction_key=?", ("filehash-rv3-1", tk))
    store.conn.commit()
    event(store, fid, "call", at="2026-04-16T14:00:00+00:00", actor="Biller Two")
    run(store)
    m = dash(store)["money"]
    assert m["returned_cents"] == 9000
    assert m["a_cents"] == 0, money_of(store, fid)["events"]


# ======================================================================================================== the proof
def test_the_proof_of_money_paid_back_twice_names_the_day_it_was_first_paid(store):
    """$50 paid Apr 10 (nobody worked the item) and taken back Apr 11; a fax Apr 12; $50 paid Apr 20 and taken back Apr 25;
    $50 paid May 1. The money counted is the Apr 10 money paid back twice ((c), Recovered $0, as rv2-5 wants). The May 1
    row's proof says it 'pays back money the payer had paid on 2026-04-20 ... (Flagged, not worked in time)': the Apr 20
    payment came 8 days after the fax, so a person checking by hand reads money paid inside the answer time after the fax
    called not worked in time. A restored part copies its source's date, so a second payback names the first payback's
    day, never the day the money was first paid."""
    fid, _ = denial(store, 1)
    paid(store, 1, on="2026-04-10", amount=50, sub=2)
    reverse(store, 1, 2, "2026-04-11", 50)
    fax(store, fid, "2026-04-12")
    paid(store, 1, on="2026-04-20", amount=50, sub=3)
    reverse(store, 1, 3, "2026-04-25", 50)
    paid(store, 1, on="2026-05-01", amount=50, sub=4)
    run(store)
    assert (dash(store)["money"]["a_cents"], dash(store)["money"]["c_cents"]) == (0, 5000)
    counted = [e for e in money_of(store, fid)["events"] if (e.get("counted_cents") or 0) > 0]
    assert len(counted) == 1 and counted[0]["date"] == "2026-05-01", counted
    assert "2026-04-10" in counted[0]["rule"], counted[0]["rule"]


# ============================================================================ an archived bill an older build saved
def test_an_archived_bill_an_older_build_saved_reconciles_in_the_return_and_its_months(store):
    """An item with 13 payments after a fax ($10 each) whose bill the archive took while the build before this round ran:
    its results_money row holds the 12 events kept for display and no money_events. Recovered counts the item's saved
    split ($130); _money_events falls back to the 12 kept events, so the return on cost, the months, the weeks and the
    people hold $120 and the scoreboard's paid days miss the 13th day: one dollar in thirteen silently dropped from every
    figure split by day or person (owner's rule 1: a dollar that does not reconcile is a visible gap, never a silent drop)."""
    import json

    from remitwatch import archive
    fid, _ = denial(store, 1)
    fax(store, fid, "2026-04-05")
    for i in range(13):
        paid(store, 1, on=f"2026-04-{6 + i:02d}", amount=10, sub=2 + i)
    run(store)
    saved = json.loads(store.conn.execute("SELECT data FROM results_money WHERE finding_id=?", (fid,)).fetchone()[0])
    saved["money"].pop("money_events", None)            # as the build before this round saved it
    store.conn.execute("UPDATE results_money SET data=? WHERE finding_id=?", (json.dumps(saved), fid))
    archive.ensure_schema(store.conn)
    store.conn.execute("INSERT INTO archive_bills (bill, file) VALUES (?, ?)", (F.bill_id(1), "invented-archive-file"))
    store.conn.commit()
    run(store)
    m = dash(store)["money"]
    assert results.scoreboard(store.conn, TODAY)["recovered_cents"] == m["a_cents"] == 13000
    r = results.roi(dash(store), {"values": {"costs": {"hosting_month": 40}}}, TODAY)
    assert r["returned_cents"] == 13000, r["returned_cents"]
    for rows in ("by_month", "by_week", "by_person", "by_action"):
        assert sum(x["a"] for x in m[rows]) == 13000, rows


# ======================================================================== the fix's own rules (added with the fix)
def test_an_early_unworked_payment_reversed_leaves_a_later_worked_payment_standing(store):
    """$50 paid Apr 10 with nobody working the item, a fax Apr 12, $30 paid Apr 20 (after the fax, inside the answer time).
    On May 1 the payer reverses the Apr 10 payment. The reversal takes back the payment it names: the $30 the fax brought
    stands, Recovered $30 (taking back the newest money first would have left the reversed $50 counted and the $30 not)."""
    fid, _ = denial(store, 1)
    paid(store, 1, on="2026-04-10", amount=50, sub=2)
    fax(store, fid, "2026-04-12")
    paid(store, 1, on="2026-04-20", amount=30, sub=3)
    reverse(store, 1, 2, "2026-05-01", 50)
    run(store)
    m = dash(store)["money"]
    assert (m["returned_cents"], m["a_cents"], m["c_cents"]) == (3000, 3000, 0), money_of(store, fid)["events"]


def test_money_paid_before_the_flag_taken_back_never_takes_money_paid_after_it(store):
    """Flagged Apr 10. $50 paid Apr 1 (before the flag), $30 paid Apr 20 (after it, nobody worked the item), and on May 1
    the payer reverses the Apr 1 payment. The $30 stands (after the flag, not RemitWatch's) and the $50 taken back is money
    paid before the flag, taken back after it."""
    fid, _ = denial(store, 1, flagged="2026-04-10")
    paid(store, 1, on="2026-04-01", amount=50, sub=2)
    paid(store, 1, on="2026-04-20", amount=30, sub=3)
    reverse(store, 1, 2, "2026-05-01", 50)
    run(store)
    m = dash(store)["money"]
    assert (m["returned_cents"], m["a_cents"], m["c_cents"], m["taken_back_cents"]) == (3000, 0, 3000, 5000), money_of(store, fid)["events"]


def test_money_taken_back_is_paid_back_weakest_group_first(store):
    """$50 paid Apr 10 (nobody worked the item), a fax Apr 12, $40 paid Apr 20 (after the fax). The payer reverses both (May
    1 and May 5) and pays $40 on May 20, inside the fax's answer time. Which money the $40 pays back nothing says: it pays
    back the money nobody worked first, so it is never counted as RemitWatch's on a guess."""
    fid, _ = denial(store, 1)
    paid(store, 1, on="2026-04-10", amount=50, sub=2)
    fax(store, fid, "2026-04-12")
    paid(store, 1, on="2026-04-20", amount=40, sub=3)
    reverse(store, 1, 2, "2026-05-01", 50)
    reverse(store, 1, 3, "2026-05-05", 40)
    paid(store, 1, on="2026-05-20", amount=40, sub=4)
    run(store)
    m = dash(store)["money"]
    assert (m["returned_cents"], m["a_cents"], m["c_cents"]) == (4000, 0, 4000), money_of(store, fid)["events"]
    counted = [e for e in money_of(store, fid)["events"] if (e.get("counted_cents") or 0) > 0]
    assert len(counted) == 1 and "first paid on 2026-04-10" in counted[0]["rule"], counted


@pytest.mark.parametrize("at, bucket", [("2026-04-14T13:00:00+00:00", "a"), ("2026-04-14T16:00:00+00:00", "c")])
def test_work_counts_only_before_the_moment_the_remittance_was_read(store, at, bucket):
    """The 835 is read at 3 PM UTC on Apr 14 and pays with an EFT dated Apr 20. A call logged two hours before it was read
    brought it (bucket a); the same call an hour after it was read did not, and the proof says the day the remittance was
    on file and the call that came after it."""
    fid, _ = denial(store, 1)
    tk = paid(store, 1, on="2026-04-20", amount=90, sub=2)
    store.conn.execute("INSERT INTO files (sha256, source_name, ingested_at, status) VALUES (?,?,?,?)",
                       ("filehash-rv3-2", "invented.835", "2026-04-14T15:00:00+00:00", "ok"))
    store.conn.execute("UPDATE transactions SET file_sha256=? WHERE transaction_key=?", ("filehash-rv3-2", tk))
    store.conn.commit()
    event(store, fid, "call", at=at, actor="Biller Two")
    run(store)
    m = dash(store)["money"]
    assert m[f"{bucket}_cents"] == 9000, money_of(store, fid)["events"]
    if bucket == "c":
        rule = money_of(store, fid)["events"][0]["rule"]
        assert "before its remittance was on file on 2026-04-14" in rule and "of 2026-04-14 came after it" in rule, rule


def test_a_same_day_reprocessing_leaves_nothing_owed_for_a_later_worked_payment(store):
    """EMA's postings of checks no 835 carries: $50 posted Apr 10 and, on Apr 25, a takeback of $50 and $90 posted (nobody
    worked the item: money after the flag, not RemitWatch's). A takeback that names no payment nets with the same day's
    payment and leaves nothing owed, so the $30 posted May 10 after a fax on May 1 is RemitWatch's: owed money would have
    taken it into the weaker group of the money it paid back."""
    fid, _ = denial(store, 1, ema_link=F.link_no(1))
    ema_line(store, F.link_no(1), bill=F.bill_id(1))
    ema_pay(store, F.link_no(1), posted="2026-04-10", cents=5000, check="PAPER1")
    ema_pay(store, F.link_no(1), posted="2026-04-25", cents=-5000, check="PAPER2")
    ema_pay(store, F.link_no(1), posted="2026-04-25", cents=9000, check="PAPER3")
    fax(store, fid, "2026-05-01")
    ema_pay(store, F.link_no(1), posted="2026-05-10", cents=3000, check="PAPER4")
    run(store)
    m = dash(store)["money"]
    assert (m["returned_cents"], m["a_cents"], m["c_cents"]) == (12000, 3000, 9000), money_of(store, fid)["events"]


def test_a_check_ema_posted_that_an_835_reversal_took_back_says_so_in_its_proof(store):
    """The check EMA posted after the fax that an 835 reversal took back on May 1: its row says it was reversed and counts
    nothing, as an 835 payment reversed does."""
    fid, _ = denial(store, 1, ema_link=F.link_no(1))
    ema_line(store, F.link_no(1), bill=F.bill_id(1))
    fax(store, fid, "2026-04-05")
    ema_pay(store, F.link_no(1), posted="2026-04-20", cents=9000, check="PAPER1")
    reverse(store, 1, 2, "2026-05-01", 90)
    run(store)
    rows = [e for e in money_of(store, fid)["events"] if e["cents"] > 0]
    assert len(rows) == 1 and "reversed on 2026-05-01" in rows[0]["rule"] and not rows[0]["counted_cents"], rows


# ============================================================================================================== the hosts, pages and words
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))) if os.path.isdir(
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "remitwatch")) else os.getcwd()
STATIC = os.path.join(ROOT, "remitwatch", "static")


def _read(*parts: str) -> str:
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


def _text(fragment: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())


# The list behind a Results figure (results.js rsOpenList) with index.html's helpers, in node: the rows exactly as the
# window a click on a figure opens draws them, from GET /api/results/list's answer (results.list_rows)
LIST_JS = r"""
const fs = require('fs'), path = require('path'), vm = require('vm');
const read = f => fs.readFileSync(path.join(process.argv[2], f), 'utf8');
const html = read('index.html');
const grab = (src, re) => { const m = src.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/, /function qs\([^\n]*\n/].map(re => grab(html, re)).join('\n');
const p = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const node = () => ({dataset: {}, innerHTML: '', onclick: null, classList: {add(){}, remove(){}, contains(){ return false; }},
  querySelector(){ return node(); }, querySelectorAll(){ return []; }, focus(){}, addEventListener(){}});
const modal = node(), box = node();
const ctx = { console, state: {rsWatching: true, rsData: p.d}, CSS: {escape: s => s},
  $: s => s === '#modal' ? modal : s === '#modalBox' ? box : node(),
  api: async () => p.list,
  document: {activeElement: null, querySelector: () => null, querySelectorAll: () => [], getElementById: () => null} };
vm.createContext(ctx);
vm.runInContext(helpers + read('results.js'), ctx);
ctx.rsOpenList(p.key, p.title).then(() => console.log(JSON.stringify({html: box.innerHTML})), e => { console.error(String(e && e.stack || e)); process.exit(1); });
"""


def _list_window(tmp_path, s, key: str) -> str:
    """The list window a click on a figure opens, as drawn for the run's own list `key` (its visible words)."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    lst = results.list_rows(s.conn, key, today=TODAY, per=50)
    js, data = tmp_path / "list.js", tmp_path / "list.json"
    js.write_text(LIST_JS, encoding="utf-8")
    data.write_text(json.dumps({"key": key, "title": "Items", "list": lst,
                                "d": {"labels": {"states": results.STATE_LABELS}}}, default=str), encoding="utf-8")
    res = subprocess.run([node, str(js), STATIC, str(data)], capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr[-2000:]
    return json.loads(res.stdout)["html"]


# ================================================================================================ the hosts' runs
def _serverless_world(tmp_path, monkeypatch):
    """tests/test_cycle_converges.py's practice on the serverless host (a fake Dropbox, the compact image), with the
    settings a test of the cloud cycle clears (tests/test_recovered_review.py's serverless test)."""
    from remitwatch import ema_reports as er
    from tests import ema_fixtures as EF
    from tests.test_cycle_converges import DATA, _serverless
    for k in ("VERCEL", "VERCEL_ENV", "REMITWATCH_EMA_CLAIM_URL", "REMITWATCH_EMA_PAYER_ALIASES", "REMITWATCH_EMA_LEDGER",
              "REMITWATCH_EMA_REPORT_KEEP", "REMITWATCH_EMA_RETAIN_DAYS", "REMITWATCH_STATE_DIR", "DROPBOX_APP_KEY",
              "DROPBOX_APP_SECRET", "DROPBOX_REFRESH_TOKEN", "SMTP_HOST", "REPORT_TO", "ALERT_WEBHOOK_URL",
              "TRIZETTO_SFTP_USER", "SRFAX_ACCESS_ID", "ANTHROPIC_API_KEY", "REMITWATCH_TODAY", "REMITWATCH_REPORT_EVERY_DAYS"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("REMITWATCH_TMP", str(tmp_path / "scratch"))
    monkeypatch.setenv("DROPBOX_ROOT_PATH", f"/{DATA}")
    monkeypatch.setattr(er, "CLAIM_HOST_SUFFIX", EF.HOST_SUFFIX)
    return _serverless(tmp_path, monkeypatch)


def _newest_report(state) -> str:
    names = sorted(m["name"] for m in state.list("reports/"))
    return state.get(names[-1]).decode() if names else ""


def _press_after_an_appeal(tmp_path, monkeypatch, room: int | None) -> tuple:
    """tests/test_cycle_converges.py's practice on the serverless host: a first press's chain, then Biller One marks an item's
    appeal Sent on its third day and the payer pays $90 eight days later; the second press comes when the weekly email is
    due, its run that analyses having `room` seconds of RESULTS_MIN_LEFT_S (None: as the code has it). The store's clock
    follows the test's, so the 835 is read on the run's day, after the appeal (one read before it would rightly not count for
    it). Returns (the second press's runs, the newest weekly report, the figures' Recovered line)."""
    from remitwatch import cloud
    from remitwatch import store as store_mod
    from tests import ema_fixtures as EF
    from tests.test_cycle_converges import DATA, DOS, _clp
    from tests.test_features import svc
    from tests.test_remitwatch import remit as remit_file
    client, state = _serverless_world(tmp_path, monkeypatch)
    hop, trigger, force = 0, "press", True
    while True:                                             # the first press's chain: everything read and analysed
        out = cloud.run_cloud_cycle(state, client, budget_s=600, trigger=trigger, force_detect=force, email=False, log=lambda *a: None)
        nxt = cloud.next_run(out, hop)
        if not nxt.get("trigger"):
            break
        hop, trigger, force = hop + 1, nxt["trigger"], False
    store, _ = cloud.load_raw(state)
    try:
        fid, first = store.conn.execute("SELECT finding_id, first_seen FROM findings WHERE signal='DENIED_AUTH' AND patient_control_number=?",
                                        (EF.claim_id(3),)).fetchone()
        assert results.dashboard(store.conn)["money"]["a_cents"] == 0
    finally:
        store.close()
    flagged = dt.date.fromisoformat(str(first)[:10])
    sent, paid_on, later = (flagged + dt.timedelta(days=n) for n in (2, 10, 20))
    # Biller One marks the appeal Sent (the journal, as the serverless page records it); the payer pays $90 eight days later
    cloud.record_action(state, {"kind": "status", "finding_id": fid, "status": "appealed", "notes": "Appeal sent", "actor": "Biller One",
                                "at": f"{sent.isoformat()}T15:00:00+00:00"})
    claim = _clp(3, "1", "150.00", "90.00", "0.00", ("FIXTURE", "DELTA"), svc("99213", "150.00", "90.00", "90.00", "CAS*CO*45*60.00~", dos=DOS))
    (tmp_path / "dbx" / DATA / "r103.RMT").write_bytes(remit_file(claim, "90.00", payer="BLUE CROSS TEST", payer_id="BCBSTEST", seg_count=99,
                                                                  isa_ctrl="000000103", pay_date=paid_on.strftime("%Y%m%d")))
    moment = dt.datetime(later.year, later.month, later.day, 16, 0, tzinfo=dt.timezone.utc)
    monkeypatch.setattr(runtime, "_utc_now", lambda: moment)
    monkeypatch.setattr(store_mod, "utcnow", lambda: moment.isoformat(timespec="seconds"))
    marks = cloud._read_json(state, cloud.MARKS)            # the last weekly email went out eight days ago: it is due
    cloud._write_json(state, cloud.MARKS, dict(marks, last_report=(dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=8)).isoformat()))
    if room is not None:
        monkeypatch.setattr(cloud, "RESULTS_MIN_LEFT_S", room)
    hop, trigger, force, outs = 0, "press", True, []
    while True:
        out = cloud.run_cloud_cycle(state, client, budget_s=600, trigger=trigger, force_detect=force, email=False, log=lambda *a: None)
        outs.append(out)
        if "detect" in out:
            monkeypatch.setattr(cloud, "RESULTS_MIN_LEFT_S", 45)    # the chain's next run has its time
        nxt = cloud.next_run(out, hop)
        if not nxt.get("trigger"):
            break
        hop, trigger, force = hop + 1, nxt["trigger"], False
    store, _ = cloud.load_raw(state)
    try:
        assert results.dashboard(store.conn)["money"]["a_cents"] == 9000
        recovered = results.recovered_lines(store.conn)[0]
    finally:
        store.close()
    return outs, _newest_report(state), recovered


def test_the_weekly_email_never_gives_figures_the_run_had_no_time_to_work_out(tmp_path, monkeypatch):
    """The serverless run that analyses works the Results figures out only with RESULTS_MIN_LEFT_S (45 s) left; with less,
    it leaves them to the chain's next run ('tidy', cloud.tidy_due). But the same run sent the weekly email when it was
    due, after its saves, from whatever figures the store held: the ones of the press before. Biller One marked the appeal
    Sent on the item's third day and the payer paid $90 eight days later: the email said "Recovered through work in
    RemitWatch: $0.00 on 0 items." while the tidy run, a moment later, stored "$90.00 on 1 item" (and sent nothing). The
    email is the owner's weekly word on what RemitWatch recovered; it carries no date and nothing said it was old.

    Changed with the fix (the reviewer read the report of the run that analysed): that run's email now waits for the chain's
    next run, which works the figures out and sends it."""
    outs, mailed, recovered = _press_after_an_appeal(tmp_path, monkeypatch, room=10 ** 6)
    analysed = [o for o in outs if "detect" in o]
    assert analysed, outs
    assert "results" not in analysed[-1] and "results" in (analysed[-1].get("tidy") or []), analysed[-1]
    assert analysed[-1].get("report_waits") == "results" and "report_emailed" not in analysed[-1], analysed[-1]
    mailed_by = [o for o in outs if "report_emailed" in o]
    assert len(mailed_by) == 1 and "detect" not in mailed_by[0] and (mailed_by[0].get("results") or {}).get("items") == 1, mailed_by
    assert recovered == "Recovered through work in RemitWatch: $90.00 on 1 item."
    said = [x for x in mailed.splitlines() if "Recovered through work in RemitWatch" in x]
    assert said and recovered in said[0], (said, recovered)


def test_a_run_with_time_left_works_the_figures_out_and_its_email_carries_them(tmp_path, monkeypatch):
    """Added with the fix. The common case (a press's analysis leaves the run time to spare): the run that analyses works
    the Results figures out itself and leaves nothing for a further run to do for the figures (a press stays one run unless
    something else is due). Here the weekly self-audit is due too (the last one ran with the first press, 20 days before):
    since money on the table (plan step 3a) the email waits for the chain's tidy run, which audits and sends it, so it
    carries this week's money on the table; it carries the figures the run that analysed worked out."""
    outs, mailed, recovered = _press_after_an_appeal(tmp_path, monkeypatch, room=None)
    analysed = [o for o in outs if "detect" in o]
    assert analysed and (analysed[-1].get("results") or {}).get("items") == 1, analysed
    assert analysed[-1].get("report_waits") == "audit" and "report_emailed" not in analysed[-1], analysed[-1]
    assert "results" not in (analysed[-1].get("tidy") or []) and "audit" in (analysed[-1].get("tidy") or []), analysed[-1]
    mailed_by = [o for o in outs if "report_emailed" in o]
    assert len(mailed_by) == 1 and "detect" not in mailed_by[0] and "self_audit" in mailed_by[0], mailed_by
    assert "results" not in mailed_by[0], mailed_by[0]          # the figures were already worked out: nothing left for it
    said = [x for x in mailed.splitlines() if "Recovered through work in RemitWatch" in x]
    assert said and recovered in said[0] and "$90.00 on 1 item" in recovered, (said, recovered)
    assert "## Money on the table" in mailed and "Not measured" not in mailed


def test_a_fault_in_the_results_steps_own_check_never_costs_the_run_its_analysis(tmp_path, monkeypatch):
    """The serverless run's results step is optional: its try/except keeps a failure of results.refresh to the step ("the
    figures stay as they were; the next run works them out"), and the run still saves the analysis it made. Commit 073ebbc
    put a gate in front of it, `results_mod.stale(conn, today)` (data_rev: queries on six tables), outside that try. A
    fault there (here an sqlite error in data_rev) now ends the run after its analysis and before its saves: the run's
    analysis is lost, its status says the cycle failed, and every press dies at the same point. Before 073ebbc the same
    data_rev ran inside refresh, inside the try: the step failed alone and the run saved its analysis.

    Added with the fix: one more run with nothing new to read (it analyses nothing) keeps the fault in the step too."""
    import sqlite3

    from remitwatch import cloud
    client, state = _serverless_world(tmp_path, monkeypatch)

    def press() -> list[dict]:
        hop, trigger, force, outs = 0, "press", True, []
        while True:
            try:
                out = cloud.run_cloud_cycle(state, client, budget_s=600, trigger=trigger, force_detect=force, email=False,
                                            log=lambda *a: None)
            except sqlite3.Error as exc:            # the run ended with the fault: what its status says
                out = dict(cloud._read_json(state, cloud.STATUS), raised=type(exc).__name__)
            outs.append(out)
            nxt = cloud.next_run(out, hop)
            if not nxt.get("trigger") or out.get("raised"):
                return outs
            hop, trigger, force = hop + 1, nxt["trigger"], False

    def analyses() -> int:
        store, _ = cloud.load_raw(state)
        try:
            return store.conn.execute("SELECT COUNT(*) FROM detection_runs").fetchone()[0]
        finally:
            store.close()
    press()                                          # the first press: the figures are worked out and stored
    before = analyses()
    assert before >= 1

    def broken(*_a, **_k):
        raise sqlite3.OperationalError("an invented fault in the figures' own check")
    monkeypatch.setattr(results, "data_rev", broken)
    outs = press()                                   # the next press analyses again; the figures' check fails
    assert not [o for o in outs if o.get("raised") or o.get("error")], [{k: o.get(k) for k in ("raised", "error", "detect")} for o in outs]
    assert analyses() == before + 1, "the press's analysis was saved"
    try:                                             # a run with nothing new to read: it does not analyse, it checks the figures
        idle = cloud.run_cloud_cycle(state, client, budget_s=600, email=False, log=lambda *a: None)
    except sqlite3.Error as exc:
        raise AssertionError(f"the run ended with the figures' fault: {type(exc).__name__}") from exc
    assert "detect" not in idle and not idle.get("error") and (idle.get("results") or {}).get("error") == "OperationalError", idle


# ============================================================================== figures an older build stored (VERSION 2)
def test_a_week_frozen_by_the_build_before_is_never_said_to_have_moved_when_only_the_rules_did(store, tmp_path):
    """Flagged Apr 1, the payer pays $50 on Apr 10 (nobody worked the item), a fax goes out on Apr 12, and on Apr 25 the
    payer reverses the $50 and pays $90. A build under earlier counting rules froze the week of Apr 20 at $40 after the flag
    (its row, as such a build writes it, is below); the rules in use now read $90 in it (the $50 paid back that day and the
    $40 beyond it). Week by week showed the frozen week "after flag $40.00 (now $90.00)" with a hover saying the $90 is
    "money dated in it that came or was taken back after it was frozen": nothing came or was taken back after the freeze,
    the rules changed. The frozen row keeps its rules_version ("1"), and neither results.scoreboard nor the page compared
    it with VERSION.

    Changed with the fix (the reviewer's scenario, a week of Apr 20 frozen at $90 against $40 now, reads $90 under the
    fix's rules too: nothing moved there): the week is frozen at $40 here; a week frozen under the rules in use now keeps
    the old words."""
    from tests.test_recovered_review import _page
    fid, _ = denial(store, 1)
    paid(store, 1, on="2026-04-10", amount=50)
    fax(store, fid, "2026-04-12")
    remit(store, trace=F.check_no(150), paid_on="2026-04-25",
          claims=[{"pcn": F.claim_id(1, sub=2), "status": "22", "received": "2026-04-02", "lines": [ln("99213", -150, -50, [("CO", "45", -100)])]},
                  {"pcn": F.claim_id(1, sub=3), "status": "1", "received": "2026-04-02", "lines": [ln("99213", 150, 90, [("CO", "45", 60)])]}])
    run(store)
    old = {"point": None, "money": {"returned_cents": 4000, "a_cents": 4000, "b_cents": 0, "c_cents": 0, "items": 1},
           "lost": {"n": 0, "cents": 0}, "lists": {"returned": [["F1", 4000]], "lost": []}, "hours": {},
           "settings": None, "frozen_at": "2026-05-20T16:00:00+00:00", "rules_version": "1"}
    store.conn.execute("UPDATE results_snapshots SET version='1', data=? WHERE week='2026-04-20'", (json.dumps(old),))
    store.conn.commit()

    def hover_of() -> tuple[dict, str]:
        sb = results.scoreboard(store.conn, TODAY)
        wk = next(w for w in sb["weeks"] if w["week"] == "2026-04-20")
        score = _page(tmp_path, sb, {"money": dash(store)["money"]})["score"]
        m = re.search(r'data-key="returned:week_now:2026-04-20" title="([^"]*)"', score)
        assert m, score[:2000]
        return wk, html.unescape(m.group(1))
    wk, hover = hover_of()
    assert (wk.get("frozen"), wk["after_flag_cents"], wk.get("now_cents"), wk.get("older_rules")) == (True, 4000, 9000, True), wk
    assert "came or was taken back after it was frozen" not in hover, hover
    assert "frozen under earlier rules" in hover, hover
    store.conn.execute("UPDATE results_snapshots SET data=? WHERE week='2026-04-20'", (json.dumps(dict(old, rules_version=results.VERSION)),))
    store.conn.commit()
    wk, hover = hover_of()
    assert not wk.get("older_rules") and "came or was taken back after it was frozen" in hover, (wk, hover)


# ============================================================================================ the list behind a figure
def test_a_list_row_never_says_an_item_worked_in_remitwatch_had_no_recorded_work(store, tmp_path):
    """Biller One faxed the appeal through RemitWatch on Apr 5; the payer paid $90 on Jun 10, past its 45-day answer time,
    so the money is in group (c), "Flagged, not worked in time". The panel and the tile say "not worked in time", but every
    row of the list they open (results.js rsOpenList) names the item's part of the money with the old short names:
    "no recorded work $90.00" for an item whose own history holds the fax (and "found" for group b). The fix round renamed
    the groups everywhere else (BUCKET_LABELS, the tiles, "How this is counted", the CSV) and left this one."""
    late, _ = denial(store, 1)
    fax(store, late, "2026-04-05")
    paid(store, 1, on="2026-06-10")             # 66 days after the fax: past the payer's answer time, group (c)
    run(store)
    m = dash(store)["money"]
    assert (m["a_cents"], m["c_cents"], m["c_items"]) == (0, 9000, 1)
    assert results.work_of(store.conn, [late])[late], "the item was worked in RemitWatch"
    for key in ("returned:c", "returned"):
        words = _text(_list_window(tmp_path, store, key))
        assert "$90.00" in words, words
        unworked = re.compile(r"(no recorded work|no work in RemitWatch|not worked|on its own)(?![^.;·]*(answer time|in time))")
        assert not [x.group(0) for x in unworked.finditer(words)], (key, words)


def test_a_list_row_never_calls_money_nobody_worked_found(store, tmp_path):
    """A second payer nobody had billed pays $20 after the flag, with no work in RemitWatch: group (b), "Missed by your
    systems, not worked in time". The list's row names that part of the money "found $20.00", the old "Found by
    RemitWatch" the review asked to remove from every page (the money nobody worked is never RemitWatch's find)."""
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 80, [("PR", "2", 20), ("CO", "45", 50)])]}])
    item(store, finding_id="S1", signal="SECONDARY_NOT_BILLED", category="denial", line_key=f"{tk}-0-0", claim_key=f"{tk}-0",
         transaction_key=tk, first_seen="2026-04-01T08:00:00+00:00", work_state="work_now", shortfall_cents=2000)
    remit(store, trace=F.check_no(2), paid_on="2026-05-02", payer="MEDICARE SUPPLEMENT TEST",
          claims=[{"pcn": F.claim_id(1, sub=2), "status": "2", "lines": [ln("99213", 150, 20, [("CO", "45", 130)])]}])
    run(store)
    m = dash(store)["money"]
    assert (m["a_cents"], m["b_cents"]) == (0, 2000)
    words = _text(_list_window(tmp_path, store, "returned:b"))
    assert "$20.00" in words, words
    assert not re.search(r"\bfound\b", words, re.I), words


# ================================================================================================ the other pages
def test_the_overview_never_says_lines_closed_by_the_rules_were_paid_after_rework():
    """The Overview tab's KPI "Paid on a later remittance" (index.html) counts lines the rules closed when a later
    remittance paid them, worked or not, and says "N lines paid after rework, closed by the rules (Results counts what came
    back on flagged items)": a claim of rework nobody did, the very words the fix round removed from the Progress tab
    (rv2-8: "paid after rework"), and a pointer to Results that does not say Results counts as RemitWatch's only the money
    paid after work in RemitWatch."""
    page = " ".join(_read("remitwatch", "static", "index.html").split())
    kpi = re.search(r"kpi\('Paid on a later remittance'.*?'denials'\)", page)
    assert kpi, "the Overview's KPI is not where it was"
    words = kpi.group(0)
    assert "after rework" not in words, words


def test_the_analysis_pages_card_for_progress_says_what_the_progress_tab_now_says():
    """The fix round changed the Progress tab's own line from "What came back after a fix or appeal" (a claim of work for
    money the rules closed with nobody working it, rv2-8) to "What came back on listed items, worked or not". The card that
    leads to the tab on the Analysis page (today.js MORE_PAGES) still says "What came back after a fix or appeal"."""
    js = _read("remitwatch", "static", "today.js")
    card = re.search(r"\['progress',\s*'Progress',\s*'([^']*)'", js)
    assert card, "the Progress card is not where it was"
    assert "after a fix or appeal" not in card.group(1), card.group(1)


def test_the_progress_tabs_share_chart_does_not_call_the_paid_share_recovered():
    """The Progress tab's panel is now "Share paid back, by month of the first payment" (paid back, worked or not), but its
    chart's legend still names the series "recovered" (features.js, the cCoh chart): the one word Results keeps for money
    after work in RemitWatch, under a panel that counts every Paid, the rules' own closures included. The review's own test
    reads the tab's HTML only, up to the line before the charts."""
    js = _read("remitwatch", "static", "features.js")
    tab = js[js.index("async function progressTab("):js.index("function ", js.index("async function progressTab(") + 30)]
    coh = re.search(r"chart\('cCoh'.*?\]\}", tab, re.S)
    assert coh, "the chart is not where it was"
    labels = re.findall(r"label:'([^']*)'", coh.group(0))
    assert "recovered" not in [x.lower() for x in labels], labels


def test_the_items_own_panel_never_calls_its_paid_status_recovered():
    """The fix round renamed the item's own field (Recovered to Paid) and the status filter (Recovered to Paid), so the
    status is called Paid on every page. The item's panel still tells a person, for money EMA shows paid or a later
    remittance the run found with nobody working the item in RemitWatch, to "mark this recovered" / "mark it recovered"
    (features.js drawerExtras), and a $0 Paid on such a line is refused with "It counts as recovered" (api.PAID_LATER):
    money that came with no work in RemitWatch is called recovered in the very panel where Results never counts it."""
    js = _read("remitwatch", "static", "features.js")
    said = re.findall(r"mark (?:it|this|the finding) recovered", js)
    assert not said, said
    from remitwatch import api
    assert "recovered" not in api.PAID_LATER.lower(), api.PAID_LATER
    # the item's own next step for such a payment (story.next_step) and the operations guide's step 5 say it the same way
    story_src = _read("remitwatch", "story.py")
    assert "Close it as Paid, recovered " not in story_src
    ops = " ".join(_read("docs", "OPERATIONS.md").split())
    assert not re.findall(r"(?:marked|mark the finding) recovered", ops), re.findall(r"[^.]*(?:marked|mark the finding) recovered[^.]*", ops)


# ======================================================================== the fix's own rules (added with the fix)
def test_an_email_of_figures_worked_out_on_an_earlier_day_says_that_day(store):
    """The weekly email's Recovered line says the day its figures were worked out when that is not today, so an email never
    gives old figures as today's (a run whose figures could not be worked out sends the ones it has, dated)."""
    fid, _ = denial(store, 1)
    fax(store, fid, "2026-04-05")
    paid(store, 1, on="2026-04-20")
    run(store)                                      # the figures of TODAY (Jun 30)
    assert results.recovered_lines(store.conn, TODAY)[0] == "Recovered through work in RemitWatch: $90.00 on 1 item."
    later = results.recovered_lines(store.conn, "2026-07-02")[0]
    assert later == "Recovered through work in RemitWatch: $90.00 on 1 item (as worked out on Jun 30, 2026).", later
    assert results.email_lines(store.conn, "2026-07-02")[0] == later
