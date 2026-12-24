"""
The contracts of the Insurers page (remitwatch.contracts works them out; this is the part a browser talks to).

    GET  /api/insurers/contracts          every contract on file, and whom one can be for
    GET  /api/insurers/contract           one contract, code by code: contract
    POST /api/insurers/contracts/read     what a file or pasted text holds; nothing is saved: a form with about, and file or text
    POST /api/insurers/contracts/save     the same form: saves a draft
    POST /api/insurers/contracts/confirm  use this contract: {contract, state, ends}
    POST /api/insurers/contracts/end      its last day: {contract, state, ends, day}
    POST /api/insurers/contracts/remove   takes it away: {contract, state, ends}

`about` is JSON: {target: {insurer_id, lob, list_id or plan_id where it is for one}, kind, name, starts, ends, pa_np_pct, note; for a
percent pct, medicare_year, except; for a file sheet and columns: {what a column is: its number}}. `state` and `ends` are the contract's
contract_state and ends as the page showed them: where a person has changed either since, the answer is a 409 that says so, and nothing is done.

Every route needs the sign-in and the owner's password; every change the header of the pages (api.require_xhr). No refusal repeats what
was sent.
"""
from __future__ import annotations

import threading
from typing import Callable, Optional

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse

from . import contracts, insurer_map as im, insurer_map_read as read, runtime
from .api_insurers import _answer, _api, _owner, _xhr, changed
from .insurer_names import CannotSave

router = APIRouter()
# One file is read at a time: a workbook of 50,000 rows takes a few seconds of the one piece of work Python does at once
_READING = threading.Lock()
# A text pasted in may be as long as a file: the framework refuses one over 1 MB in words of its own. (Twice that, so that ours are said)
_FORM = {"max_files": 1, "max_fields": 4, "max_part_size": 2 * contracts.MAX_BYTES}


def _found(do: Callable) -> Callable:
    """The same, saying that the contract is gone where it is (the map's own sentence is about a plan), or that another person changed it since."""
    def run(*given, **asked):
        try:
            return do(*given, **asked)
        except read.NotOnFile:
            raise HTTPException(404, contracts.GONE) from None
        except contracts.Changed as exc:
            raise HTTPException(409, str(exc)) from None
    return run


def _seen(body: dict) -> dict:
    """How the contract stood on the page that was pressed."""
    return {k: body.get(k) for k in ("state", "ends")}


def _reading(about: str, text: str, file: Optional[UploadFile], then: Callable, percent: bool = False) -> JSONResponse:
    """What a form holds, read before any transaction begins (the store waits for no file), then `then` (what was asked, the fees read).
    `percent`: a contract at a percent of Medicare's fee has no file."""
    if runtime.serverless():
        raise HTTPException(409, read.head(None)["message"])
    try:
        asked = contracts.asked(about)
        if percent and asked.get("kind") == "percent":
            return then(asked, None)
        with _READING:          # (a file nobody chose, which a browser sends as one of no name, comes as None)
            got = contracts.read_fees(file.file.read(contracts.MAX_BYTES + 1) if file else None, text, file.filename if file else None, asked)
        return then(asked, got)
    except CannotSave as exc:
        raise HTTPException(400, str(exc)) from None


@router.get("/api/insurers/contracts")
def contracts_on_file(request: Request, _: str = Depends(_owner)):
    return _answer(request, contracts.contracts_answer, "")


@router.get("/api/insurers/contract")
def contract_on_file(request: Request, _: str = Depends(_owner)):
    return _answer(request, _found(contracts.contract_answer), "contract")


@router.post("/api/insurers/contracts/read", dependencies=[Depends(_xhr)], form_limits=_FORM)
def contract_read(about: str = Form("{}"), text: str = Form(""), file: Optional[UploadFile] = File(None), _: str = Depends(_owner)):
    def answer(asked: dict, got) -> JSONResponse:
        conn = _api().db()
        try:
            conn.execute("BEGIN")
            return JSONResponse(contracts.read_answer(conn, asked, got))
        except LookupError:
            raise HTTPException(404, im.UNKNOWN_PLAN) from None
        finally:
            conn.close()
    return _reading(about, text, file, answer)


@router.post("/api/insurers/contracts/save", dependencies=[Depends(_xhr)], form_limits=_FORM)
def contract_save(about: str = Form("{}"), text: str = Form(""), file: Optional[UploadFile] = File(None), user: str = Depends(_owner)):
    return _reading(about, text, file, lambda asked, got: changed(lambda conn: contracts.save(conn, asked, got, user)), percent=True)


@router.post("/api/insurers/contracts/confirm", dependencies=[Depends(_xhr)])
def contract_confirm(body: dict = Body(...), user: str = Depends(_owner)):
    return changed(_found(lambda conn: contracts.confirm(conn, body.get("contract"), user, _seen(body))))


@router.post("/api/insurers/contracts/end", dependencies=[Depends(_xhr)])
def contract_end(body: dict = Body(...), _: str = Depends(_owner)):
    return changed(_found(lambda conn: contracts.end(conn, body.get("contract"), body.get("day"), _seen(body))))


@router.post("/api/insurers/contracts/remove", dependencies=[Depends(_xhr)])
def contract_remove(body: dict = Body(...), user: str = Depends(_owner)):
    return changed(_found(lambda conn: contracts.remove(conn, body.get("contract"), user, _seen(body))))
