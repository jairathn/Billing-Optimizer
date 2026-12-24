"""
The Insurers page: what each insurer and plan pays (remitwatch.insurer_map_read works the figures out; this is the part a browser talks to).

    GET  /api/insurers         every insurer with its plans, where to start, and what became of every line: against, pct, with, show
    GET  /api/insurers/plan    one plan, code by code, with its short payments: plan, against, pct, with
    GET  /api/insurers/code    one code at every insurer: code, part, place, clinician
    GET  /api/insurers/who     what each clinician is paid for a code at each office: plan, code, part, place, year
    GET  /api/insurers/lines   the lines behind a price: plan, code, part, place, clinician, year, amount, who, office, page
    GET  /api/insurers/sheet   the sheet to take to a meeting: plan or insurer
    GET  /api/insurers/moves   the prices that moved in the last 12 months, and the plans that are new
    GET  /api/insurers/signs   the clinicians a plan may not have set up: plan; and /signs/lines, the services behind one: sign, page
    GET  /api/insurers/center  the surgery center's own fees against Medicare's, and what is open there: year
    POST /api/insurers/name    the practice's own name for a plan: {plan, name, was}, an empty name to take it away; was: the name it had when
                               the form was opened. Where another stands by then nothing is saved: 409, with that name

What a request may hold, and every field of an answer, is written above insurer_map.SHAPES. Every route needs the sign-in and the
owner's password (api.require_owner, the Providers tab's rule). On the serverless site, and until a map is made, the answer is a 200
with ready false and the reason.

Each value of an address is taken as text and checked here: FastAPI's own refusal would repeat what was sent. No refusal and no
exception raised here holds a value of the request.
"""
from __future__ import annotations

import re
import threading
from typing import Callable, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from . import insurer_center, insurer_map as im, insurer_map_read as read, insurer_names, insurer_signs, runtime

router = APIRouter()
_security = HTTPBasic(auto_error=False)
# What a value must look like. Any other (a plan, an insurer, a clinician, an office) is looked up, and refused where it is not on file
LIKE = {**{k: "|".join(im.CHOICES[k]) for k in ("against", "show", "part", "place", "clinician")},
        "pct": "[0-9]{2,3}", "year": "[0-9]{4}", "amount": "[0-9]{1,9}", "page": "[1-9][0-9]{0,5}", "code": ".{1,20}"}
MAY_BE_EMPTY = ("part", "office")       # the whole service, and the office not known
# One answer is worked out at a time. Python does one piece of work at a time anyway, and reads that run side by side give each
# other their turn at every row: four lists asked in the same second took 11 seconds, one alone 0.15
_TURN = threading.Lock()


def _api():
    from . import api
    return api


def _owner(request: Request, credentials: Optional[HTTPBasicCredentials] = Depends(_security)) -> str:
    """The sign-in and, when the owner has a password, that password (the Providers tab's rule)."""
    return _api().require_owner(request, credentials)


def _xhr(request: Request) -> None:
    """Every change carries the header a form on another site cannot set."""
    _api().require_xhr(request)


def changed(save: Callable) -> JSONResponse:
    """What a person changes on these pages, in one transaction of the store: `save` is given the connection and answers the body. It says why
    it does not save with insurer_names.CannotSave, whose sentence the page shows, and with LookupError where the plan is not on file."""
    if runtime.serverless():
        raise HTTPException(409, read.head(None)["message"])
    conn = _api().db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        body = save(conn)
        conn.commit()
        return JSONResponse(body)
    except insurer_names.CannotSave as exc:
        raise HTTPException(400, str(exc)) from None
    except insurer_names.NamedMeanwhile as exc:
        return JSONResponse({"detail": exc.says(), "code": "changed", "own_name": exc.stands}, 409)
    except LookupError:
        raise HTTPException(404, im.UNKNOWN_PLAN) from None
    finally:
        if conn.in_transaction:
            conn.rollback()
        conn.close()


def _asked(request: Request, needs: str, takes: str) -> dict:
    """The values of the address that this request must hold and may hold, by the readers' names for them. Any other is left aside."""
    out: dict = {}
    for name in (*needs.split(), *takes.split()):
        value = request.query_params.get(name)
        if value is None and name not in needs.split():
            continue
        if name == "code":          # (upper case on every remittance, however a person types it)
            value = (value or "").strip().upper()
        if not value and name not in MAY_BE_EMPTY or not re.fullmatch(LIKE.get(name, ".*"), value):
            raise read.NoChoice
        out["other" if name == "with" else name] = int(value) if name in ("pct", "amount", "page") else value
    low, high = im.PCT_RANGE
    if not low <= out.get("pct", 100) <= high or out.get("against") == "plan" and "other" not in out:
        raise read.NoChoice
    return out


def _answer(request: Request, reader: Callable, needs: str, takes: str = "") -> JSONResponse:
    if runtime.serverless():            # (asked before the connection: the dashboard's copy holds no map, and may have to be fetched)
        return JSONResponse(read.head(None))
    conn = _api().db()
    try:
        conn.execute("BEGIN")           # one state of the store for every read of the answer, whatever a build commits meanwhile
        body = read.head(conn)
        if body["ready"]:               # (with no map there is nothing to choose from: the reason is said, and no value is refused)
            asked = _asked(request, needs, takes)
            with _TURN:
                body = reader(conn, **asked)
        return JSONResponse(body)
    except read.NoChoice:
        raise HTTPException(400, im.NO_CHOICE) from None
    except read.NotOnFile:
        raise HTTPException(404, im.UNKNOWN_PLAN) from None
    finally:
        conn.close()


@router.get("/api/insurers")
def insurers(request: Request, _: str = Depends(_owner)):
    return _answer(request, read.list_answer, "", "against pct with show")


@router.get("/api/insurers/plan")
def insurer_plan(request: Request, _: str = Depends(_owner)):
    return _answer(request, read.plan_answer, "plan", "against pct with")


@router.get("/api/insurers/code")
def insurer_code(request: Request, _: str = Depends(_owner)):
    return _answer(request, read.code_answer, "code", "part place clinician")


@router.get("/api/insurers/who")
def insurer_who(request: Request, _: str = Depends(_owner)):
    return _answer(request, read.who_answer, "plan code", "part place year")


@router.get("/api/insurers/lines")
def insurer_lines(request: Request, _: str = Depends(_owner)):
    return _answer(request, read.lines_answer, "plan code", "part place clinician year amount who office page")


@router.get("/api/insurers/sheet")
def insurer_sheet(request: Request, _: str = Depends(_owner)):
    return _answer(request, read.sheet_answer, "insurer" if "insurer" in request.query_params else "plan")


# ----------------------------------------------------------------- the map's other pages (insurer_map.BESIDE; api_contracts.py has the contracts)
@router.get("/api/insurers/moves")
def insurer_moves(request: Request, _: str = Depends(_owner)):
    """The prices that moved in the last 12 months, and the plans that are new."""
    return _answer(request, read.moves_answer, "")


@router.get("/api/insurers/signs")
def signs(request: Request, _: str = Depends(_owner)):
    """The clinicians a plan may not have set up, or those of one plan: plan."""
    return _answer(request, insurer_signs.signs_answer, "", "plan")


@router.get("/api/insurers/signs/lines")
def sign_lines(request: Request, _: str = Depends(_owner)):
    """The services behind one of them: sign, page."""
    return _answer(request, insurer_signs.lines_answer, "sign", "page")


@router.get("/api/insurers/center")
def surgery_center(request: Request, _: str = Depends(_owner)):
    """The surgery center's own fees beside Medicare's, from EMA's books: year."""
    return _answer(request, insurer_center.center_answer, "", "year")


# ------------------------------------------------------------------------------------------------------------------ what a person changes
@router.post("/api/insurers/name", dependencies=[Depends(_xhr)])
def insurer_name(body: dict = Body(...), user: str = Depends(_owner)):
    return changed(lambda conn: insurer_names.save(conn, str(body.get("plan") or ""), body.get("name"), user, body.get("was") or ""))
