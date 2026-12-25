"""
The Results tab: what RemitWatch brings back (remitwatch.results does the work; this is the part a browser talks to).

    GET  /api/results                     every figure of the tab: money returned and its split, lift, ROI, work done,
                                          outcomes, hours saved, denials, credits, the week by week figures, today's spot
                                          checks with the agreement rates, the owner's minutes and costs
    GET  /api/results/scoreboard          Today's money row: recovered, lost to deadlines, at risk in 14 days, given up
                                          without a decision, week by week (unit C2 shows it)
    GET  /api/results/mistakes            "Listed by mistake": people's reports that an item was already worked or paid,
                                          by reason, week by week and by pattern, with the items like each still on Work now
    GET  /api/results/every-dollar        "Every dollar on your remittances": where every charge and payment went, what
                                          nobody is working by payer and reason, week by week (remitwatch.every_dollar_report)
    GET  /api/results/every-dollar/lines?part=&deadline=&payer=&reason=&facility=&page=&per=   the services behind one row
    GET  /api/results/every-dollar/lines.csv?part=&deadline=&payer=&reason=&facility=          ... all of them, as a list to work from
    GET  /api/results/list?key=&page=&per=    the exact items behind one figure (its count is the list's length)
    GET  /api/results/list.csv?key=       the same list as CSV (no patient details; the claim id only with names on)
    GET  /api/results/settings            the owner's minutes and costs, with every earlier version
    PUT  /api/results/settings            {values, base_version, name}: save them (the owner's password when one is set)
    GET  /api/results/spot?day=           the day's five spot checks with their answers
    POST /api/results/spot                {day, finding_id, answer, reason, note, name}: one person's check of one item
    GET  /api/results/denials/clinicians  denial rates by clinician (the owner's password when one is set)
    GET  /api/collections?from=&to=       the Collections panel (remitwatch.practice_collections): the practice's money by
                                          posted month and payer from EMA's Production report, and EMA's A/R by age, by
                                          party and by payer group, with the reports' as-of dates (months YYYY-MM)

Every route needs the sign-in (api.require_auth); the ones that change something also need api.require_xhr. On a server
the page works the figures out itself before the first run that does (once, in the request) and, after a newer analysis,
in the background while it shows the stored figures with "updating"; on a serverless host it only reads what the run
stored (the dashboard copy holds part of the store), and says so until the first run has. The spot checks are keyed by
the practice's day (results._today, REMITWATCH_TZ); a page's day= is read only to show an earlier day's picks.
"""
from __future__ import annotations

import threading
from typing import Any, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from . import practice_collections, results, runtime

router = APIRouter()
_security = HTTPBasic(auto_error=False)
_COMPUTE = threading.Lock()


def _api():
    from . import api
    return api


def _mistakes():
    from . import mistakes
    return mistakes


def _user(request: Request, credentials: Optional[HTTPBasicCredentials] = Depends(_security)) -> str:
    """The same sign-in as every other route."""
    return _api().require_auth(request, credentials)


def _owner(request: Request, credentials: Optional[HTTPBasicCredentials] = Depends(_security)) -> str:
    """The sign-in and, when the owner has a password, that password (the Providers tab's rule)."""
    return _api().require_owner(request, credentials)


def _xhr(request: Request) -> None:
    _api().require_xhr(request)


def _state():
    """The state folder on a serverless host (the page's own records live there), else None."""
    if not runtime.serverless():
        return None
    from . import cloud
    st = cloud.SERVING_COPY.state()
    if st is None:
        raise HTTPException(503, "This site's storage is not set up yet: open /setup.")
    return st


def _refused(exc: results.ResultsError) -> JSONResponse:
    return JSONResponse({"detail": exc.message}, status_code=exc.status, headers={"Cache-Control": "no-store"})


_BG: dict = {"thread": None, "error": None}


def _refresh_in_background() -> None:
    """A server's figures worked out again after a newer analysis, in a thread of its own (one at a time, under the same
    lock as a request's first working out), so no page waits for them; the page shows the stored ones meanwhile."""
    t = _BG.get("thread")
    if t is not None and t.is_alive():
        return

    def work() -> None:
        conn = _api().db()
        try:
            with _COMPUTE:
                if results.needs_compute(conn):
                    results.refresh(conn, host="server", force=True)
            _BG["error"] = None
        except Exception as exc:        # the stored figures stay up; the page says they could not be brought up to date
            from . import runlog
            runlog.caught(exc, "results.refresh")
            _BG["error"] = f"{type(exc).__name__}"
        finally:
            conn.close()
    t = threading.Thread(target=work, name="results-refresh", daemon=True)
    _BG["thread"] = t
    t.start()


def wait_background(timeout: float = 60) -> None:
    """Wait for a background working out to finish (tests, and a clean shutdown)."""
    t = _BG.get("thread")
    if t is not None:
        t.join(timeout)


def _ensure(conn) -> tuple[dict, bool]:
    """(the run's figures, whether newer ones are being worked out). A server works them out in the request only when
    none exist yet; after a newer analysis it starts them in the background and answers with the stored ones. A serverless
    host never works them out (its dashboard copy holds only part of the store)."""
    if runtime.serverless():
        return results.dashboard(conn) or {}, False
    d = results.dashboard(conn)
    if d is None:
        with _COMPUTE:
            if results.dashboard(conn) is None:
                results.refresh(conn, host="server", force=True)
        return results.dashboard(conn) or {}, False
    if results.needs_compute(conn):
        _refresh_in_background()
        return d, True
    return d, False


def _today() -> str:
    return results._today()


def _day(day: Optional[str]) -> str:
    """The day the spot checks are for: the practice's (results._today, REMITWATCH_TZ), the day every page counts from.
    The page's own date (day=) no longer decides it: a browser in another zone, or a page left open since yesterday, would
    pick a second set for a day that is not the practice's."""
    return _today()


def _spot(conn, st, day: str, files=None) -> list[dict]:
    if st is not None:
        return results.spot_day_state(conn, st, day, files=files)
    return results.spot_day(conn, day)


def _spot_due(rows: list[dict]) -> dict:
    """The day's spot checks for Today and the top of the Results tab: how many wait for an answer."""
    answered = sum(1 for r in rows if r.get("answer"))
    return {"picked": len(rows), "answered": answered, "due": len(rows) - answered}


TABLE_UNREAD = "The money on the table could not be read just now."


def _money_table(conn, day: str) -> dict:
    """Money on the table for the panel (selfcheck.money_table: the weekly self-audit's figures, from meta on both hosts,
    never worked out on the page). A failure is logged and the panel says it could not be read; the rest of the page stands."""
    from . import selfcheck
    try:
        return selfcheck.money_table(conn, day)
    except Exception as exc:       # noqa: BLE001
        from . import runlog
        runlog.caught(exc, "results:money_table")
        return {"error": TABLE_UNREAD}


@router.get("/api/results")
def results_page(request: Request, day: Optional[str] = Query(None, max_length=10), _: str = Depends(_user)):
    api = _api()
    st = _state()
    conn = api.db()
    try:
        t = _today()
        sd = _day(day)
        files = results.StateFiles(st, sd) if st is not None else None
        d, updating = _ensure(conn)
        settings = results.read_settings(conn, st, files=files)
        live = results.live_figures(conn, t)
        try:
            spot_today = _spot(conn, st, sd, files)
        except results.ResultsError as exc:
            spot_today, spot_error = [], exc.message
        else:
            spot_error = None
        spot_all = results.spot_rows_all(conn if st is None else None, st, sd, files=files)
        denials = dict(d.get("denials") or {})
        out: dict[str, Any] = {
            "ready": bool(d), "today": t, "day": sd, "host": "serverless" if runtime.serverless() else "server", "as_of": d.get("at"),
            "detect_run": d.get("detect_run"), "first_run": d.get("first_run"), "version": results.VERSION, "updating": updating,
            "update_error": _BG.get("error") if updating else None,
            "money": d.get("money"), "lift": d.get("lift"), "work": d.get("work"), "outcomes": d.get("outcomes"),
            "lost": d.get("lost"), "credits": d.get("credits"), "denials": denials, "counts": d.get("counts") or {},
            "hours": results.hours_saved(d.get("hours_counts") if d else None, settings),
            "roi": results.roi(d, settings, t) if d else None,
            "live": live, "settings": settings, "minute_labels": results.MINUTE_LABELS, "cost_labels": results.COST_LABELS,
            "snapshots": results.snapshots(conn, d),
            "baseline": results._meta(conn, results.BASELINE_KEY, None),
            "spot": {"today": spot_today, "error": spot_error, "summary": results.spot_summary(spot_all), "due": _spot_due(spot_today),
                     "reasons": results.SPOT_REASONS, "strata": results.STRATUM_LABELS},
            "labels": {"buckets": results.BUCKET_LABELS, "work": results.WORK_KINDS, "states": results.STATE_LABELS,
                       "closures": results.CLOSURE_LABELS, "signals": results._labels(), "minutes": results.MINUTE_SHORT},
            "owner_open": api.owner_state(request) == "open", "owner_locked": bool(api.OWNER_PASSWORD), "show_phi": bool(api.SHOW_PHI),
            "errors": d.get("errors") or [],
            "table": _money_table(conn, t),
        }
        if runtime.serverless() and not d:
            out["note"] = ("These figures are worked out by each analysis on the whole store (on this site, when someone "
                           "presses Run the analysis now). The first one after this update fills them; the counts below are live.")
        return JSONResponse(out, headers={"Cache-Control": "no-store"})
    finally:
        conn.close()


@router.get("/api/results/scoreboard")
def results_scoreboard(day: Optional[str] = Query(None, max_length=10), _: str = Depends(_user)):
    """{recovered_cents, lost_cents, at_risk_cents, given_up_cents, as_of, weeks: [...], counts, basis, spot}; a figure the
    run has not worked out yet is null (Today shows a dash). spot: today's spot checks waiting for an answer."""
    st = _state()
    conn = _api().db()
    try:
        _ensure(conn)
        out = results.scoreboard(conn, _today())
        try:
            out["spot"] = _spot_due(_spot(conn, st, _day(day)))
        except results.ResultsError as exc:      # the figures stand; the spot checks say why they are missing
            out["spot"] = {"picked": 0, "answered": 0, "due": 0, "error": exc.message}
        return JSONResponse(out, headers={"Cache-Control": "no-store"})
    finally:
        conn.close()


GONE = ("That list is not in the figures any more: the figures were worked out again since this page was drawn (money "
        "that came or was taken back since moves items between lists). Reload the page to see the figures as they are now.")


def _spots_for(key: str) -> list[dict] | None:
    """The spot checks "Listed by mistake"'s lists read on a serverless page (the state folder keeps them; a server's and a
    run's are the store's own, read by remitwatch.mistakes itself): None for any other list."""
    st = _state() if key.startswith("mistake:") else None
    return results.spot_rows_all(None, st, _today()) if st is not None else None


@router.get("/api/results/mistakes")
def results_mistakes(_: str = Depends(_user)):
    """"Listed by mistake" (remitwatch.mistakes.figures): the items people reported as already worked or paid, and the spot
    checks that said so, by reason, week by week and by pattern (signal, payer group, code, CARC group, reason), each
    number with the key of the list behind it (/api/results/list); each pattern with the items like it still on Work now
    ('similar': counted through the Worklist's own filter, api.similar_listed, the list its link opens). Counted on the
    reports at the moment of asking, on both hosts: no patient, claim or note in it."""
    from . import mistakes
    st = _state()
    api = _api()
    conn = api.db()
    try:
        t = _today()
        fig = mistakes.figures(conn, t, results.spot_rows_all(None, st, t) if st is not None else None)
    finally:
        conn.close()
    for p in fig["patterns"]:
        p["similar"] = api.similar_listed(p["pattern"])
    return JSONResponse(fig, headers={"Cache-Control": "no-store"})


@router.get("/api/results/every-dollar")
def results_every_dollar(_: str = Depends(_user)):
    """"Every dollar on your remittances" (every_dollar_report.page): what the last run of the check kept, never worked out
    in the request. Counts and dollars by payer and reason: no patient, claim or note in it."""
    from . import every_dollar_report
    conn = _api().db()
    try:
        out = every_dollar_report.page(conn, _today())
    finally:
        conn.close()
    return JSONResponse(out, headers={"Cache-Control": "no-store"})


@router.get("/api/results/every-dollar/lines")
def results_every_dollar_lines(part: str = Query(..., pattern=r"^[a-z_]{2,30}$"), deadline: str = Query(..., pattern=r"^[a-z]{2,10}$"),
                               payer: Optional[str] = Query(None, max_length=200), reason: Optional[str] = Query(None, max_length=200),
                               facility: bool = Query(False), page: int = Query(0, ge=0, le=100000), per: int = Query(50, ge=1, le=500),
                               _: str = Depends(_user)):
    """The services behind one row of what nobody is working; the claim's number and its day only where the site shows names."""
    from . import every_dollar_report
    conn = _api().db()
    try:
        out = every_dollar_report.lines(conn, part=part, payer=payer, reason=reason, deadline=deadline, facility=facility, page=page, per=per,
                                        show_phi=bool(_api().SHOW_PHI))
    finally:
        conn.close()
    return JSONResponse(out, headers={"Cache-Control": "no-store"})


@router.get("/api/results/every-dollar/lines.csv")
def results_every_dollar_csv(part: str = Query(..., pattern=r"^[a-z_]{2,30}$"), deadline: str = Query(..., pattern=r"^[a-z]{2,10}$"),
                             payer: Optional[str] = Query(None, max_length=200), reason: Optional[str] = Query(None, max_length=200),
                             facility: bool = Query(False), _: str = Depends(_user)):
    """Every service behind one row, as a list a biller works from; the claims only where the site shows names."""
    from . import every_dollar_report
    conn = _api().db()
    try:
        text = every_dollar_report.lines_csv(conn, part=part, payer=payer, reason=reason, deadline=deadline, facility=facility, show_phi=bool(_api().SHOW_PHI))
    finally:
        conn.close()
    return Response(text, media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="nobody-is-working-{part}.csv"',
                                                          "Cache-Control": "no-store"})


@router.get("/api/results/list")
def results_list(key: str = Query(..., max_length=200), page: int = Query(0, ge=0, le=100000), per: int = Query(50, ge=1, le=500),
                 _: str = Depends(_user)):
    spots = _spots_for(key)
    conn = _api().db()
    try:
        try:
            out = results.list_rows(conn, key, today=_today(), page=page, per=per, show_phi=bool(_api().SHOW_PHI), spot_rows=spots)
        except KeyError:
            raise HTTPException(404, GONE)
        _api()._label_skin(out.get("items") or [])      # the Skin substitute label on each item, as on every list (review r-5)
        return JSONResponse(out, headers={"Cache-Control": "no-store"})
    finally:
        conn.close()


@router.get("/api/results/list.csv")
def results_list_csv(key: str = Query(..., max_length=200), _: str = Depends(_user)):
    spots = _spots_for(key)
    conn = _api().db()
    try:
        try:
            text = results.list_csv(conn, key, today=_today(), show_phi=bool(_api().SHOW_PHI), spot_rows=spots)
        except KeyError:
            raise HTTPException(404, GONE)
    finally:
        conn.close()
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in key)[:60] or "list"
    return Response(text, media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="results-{safe}.csv"',
                                                          "Cache-Control": "no-store"})


@router.get("/api/results/settings")
def results_settings(_: str = Depends(_user)):
    st = _state()
    conn = _api().db()
    try:
        rec = results.read_settings(conn, st)
    finally:
        conn.close()
    return JSONResponse(dict(rec, minute_labels=results.MINUTE_LABELS, cost_labels=results.COST_LABELS), headers={"Cache-Control": "no-store"})


@router.put("/api/results/settings", dependencies=[Depends(_xhr)])
def results_settings_save(body: dict = Body(default={}), user: str = Depends(_owner), request: Request = None):
    if not isinstance(body, dict):
        raise HTTPException(400, "Send an object.")
    values = body.get("values")
    who = str(body.get("name") or "").strip()[:80] or _api().acting(request, user)
    st = _state()
    try:
        if st is not None:
            rec = results.save_settings(values, who=who, base_version=body.get("base_version"), state=st)
        else:
            conn = _api().db()
            try:
                rec = results.save_settings(values, who=who, base_version=body.get("base_version"), conn=conn)
            finally:
                conn.close()
    except results.ResultsError as exc:
        return _refused(exc)
    return JSONResponse(dict(rec, ok=True), headers={"Cache-Control": "no-store"})


@router.get("/api/results/spot")
def results_spot(day: Optional[str] = Query(None, max_length=10), summary: int = Query(0, ge=0, le=1), _: str = Depends(_user)):
    """The day's picks with their answers (the practice's day picks them on its first ask; an earlier day is read, never
    picked); summary=1 adds the agreement rates, so the page can redraw them after an answer without loading everything."""
    st = _state()
    d = str(day or _today())[:10]
    if not results._d(d):
        raise HTTPException(400, "The day must be written YYYY-MM-DD.")
    conn = _api().db()
    try:
        files = results.StateFiles(st, d) if st is not None else None
        try:
            if d == _day(d):
                picks = _spot(conn, st, d, files)
            else:
                picks = [r for r in results.spot_rows_all(conn if st is None else None, st, d, files=files) if r.get("day") == d]
            out = {"day": d, "items": picks, "reasons": results.SPOT_REASONS, "due": _spot_due(picks)}
            if summary:
                out["summary"] = results.spot_summary(results.spot_rows_all(conn if st is None else None, st, d, files=files))
        except results.ResultsError as exc:
            return _refused(exc)
        return JSONResponse(out, headers={"Cache-Control": "no-store"})
    finally:
        conn.close()


@router.post("/api/results/spot", dependencies=[Depends(_xhr)])
def results_spot_answer(body: dict = Body(default={}), user: str = Depends(_user), request: Request = None):
    if not isinstance(body, dict):
        raise HTTPException(400, "Send an object.")
    day = str(body.get("day") or "")[:10]
    fid = str(body.get("finding_id") or "")[:64]
    if not results._d(day) or not fid:
        raise HTTPException(400, "Name the day and the item.")
    who = str(body.get("name") or "").strip()[:80] or _api().acting(request, user)
    st = _state()
    try:
        conn = _api().db()
        try:
            if st is not None:
                out = results.record_spot_check_state(st, day, fid, body.get("answer"), body.get("reason"), body.get("note"), who)
            else:
                out = results.record_spot_check(conn, day, fid, body.get("answer"), body.get("reason"), body.get("note"), who)
            # a "disagree" that says the item was already worked or paid (remitwatch.mistakes.SPOT_REASONS) reports it as
            # listed by mistake while it is still on a list, as the button does, under the checker's name: it leaves the
            # lists at once as their decision. The answer is kept whatever comes of that, and counted either way
            if out.get("ok") and body.get("answer") == "disagree" and body.get("reason") in _mistakes().SPOT_REASONS:
                from .actions import person_name
                why = _api()._report_from_spot(fid, body.get("reason"), body.get("note"), person_name(who) or _api().acting(request, user), day)
                out["reported"] = why is None
                if why:
                    out["report_note"] = why
                # the hint on the items like it reads the answers again at once on this instance (api._spot_rows_here)
                _api().forget_spot_hints()
            # the agreement rates as they are now, so the page redraws them in place (it never reloads for an answer)
            files = results.StateFiles(st, day) if st is not None else None
            out["summary"] = results.spot_summary(results.spot_rows_all(conn if st is None else None, st, day, files=files))
            out["who"] = who
        finally:
            conn.close()
    except results.ResultsError as exc:
        return _refused(exc)
    return JSONResponse(out, headers={"Cache-Control": "no-store"})


@router.get("/api/collections")
def collections_page(month_from: Optional[str] = Query(None, alias="from", pattern=practice_collections.MONTH_PATTERN),
                     month_to: Optional[str] = Query(None, alias="to", pattern=practice_collections.MONTH_PATTERN),
                     _: str = Depends(_user)):
    """The Results tab's Collections panel: the practice's money by the month EMA posted it and by payer, and EMA's A/R
    by age (practice_collections.figures), read from the store on a server and from the dashboard's copy on a serverless
    host (both hold the summaries whole). Everyone signed in, as the rest of the tab; nothing is worked out here."""
    conn = _api().db()
    try:
        out = practice_collections.figures(conn, month_from, month_to)
    finally:
        conn.close()
    return JSONResponse(out, headers={"Cache-Control": "no-store"})


@router.get("/api/results/denials/clinicians")
def results_denials_clinicians(_: str = Depends(_owner)):
    """Denial rates by clinician, month by month: what each clinician bills is the owner's to see (the Providers tab's
    rule), so this needs the owner's password when one is set."""
    conn = _api().db()
    try:
        rows = results._meta(conn, results.CLINICIAN_KEY, None)
        cache = results._meta(conn, results.DENIALS_KEY, {}) or {}
    finally:
        conn.close()
    clin = rows if isinstance(rows, list) else (cache.get("clinicians") or [])
    agg: dict = {}
    for m, npi, name, *v in clin:
        a = agg.setdefault(npi, {"npi": npi, "name": name, "answered": 0, "denied": 0, "billed_cents": 0, "denied_cents": 0, "months": []})
        a["answered"] += v[0]
        a["denied"] += v[1]
        a["billed_cents"] += v[2]
        a["denied_cents"] += v[3]
        a["months"].append({"month": m, "answered": v[0], "denied": v[1], "line_rate": results._pct(v[1], v[0])})
    out = sorted(agg.values(), key=lambda a: -a["answered"])[:40]
    for a in out:
        a["line_rate"] = results._pct(a["denied"], a["answered"])
        a["dollar_rate"] = results._pct(a["denied_cents"], a["billed_cents"])
        a["months"] = a["months"][-24:]
    return JSONResponse({"clinicians": out}, headers={"Cache-Control": "no-store"})
