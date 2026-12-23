"""
The Insurers page: what each insurer and plan pays (remitwatch.insurer_map_read works the figures out; this is the part a browser talks to).

    GET  /api/insurers         every insurer with its plans, where to start, and what became of every line: against, pct, with, show
    GET  /api/insurers/plan    one plan, code by code, with its short payments: plan, against, pct, with
    GET  /api/insurers/code    one code at every insurer: code, part, place, clinician
    GET  /api/insurers/who     what each clinician is paid for a code at each office: plan, code, part, place, year
    GET  /api/insurers/lines   the lines behind a price: plan, code, part, place, clinician, year, amount, who, office, page
    GET  /api/insurers/sheet   the sheet to take to a meeting: plan or insurer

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

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from . import insurer_map as im, insurer_map_read as read, runtime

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
