"""The practice's own names for plans, given on a plan's page of the insurer map.

Many plans have no name on a remittance, only a group's number or a code, and the app shows them by a '#' label. The practice can know
whose plan it is. Such a name is a person's word: it is kept on the server's store under the plan's key that no analysis moves
(insurer_map.plan_key), stands first wherever the map or Ask names the plan, and is never on the sheet for an insurer.
"""
from __future__ import annotations

import sqlite3
import unicodedata
from datetime import datetime, timezone

NAME_MAX = 60
DDL = "CREATE TABLE IF NOT EXISTS plan_names (plan_key TEXT PRIMARY KEY, name TEXT, named_by TEXT, named_at TEXT)"
TOO_LONG = f"A name can have {NAME_MAX} characters at most."
ODD = "A name can hold letters, digits and ordinary signs only."
NOT_ONE_PLAN = "This row is several small plans together, so it cannot have a name of its own."


class CannotSave(ValueError):
    """A change that is not saved, with the sentence the page shows. A sentence of this file's own: never what was sent."""


class NamedMeanwhile(Exception):
    """Another name stands than the one a form was opened with, so nothing is saved. `stands` is that name, '' where there is none now. It is
    kept out of the message, which can end in a log."""

    def __init__(self, stands: str) -> None:
        super().__init__()
        self.stands = stands

    def says(self) -> str:
        """The sentence the page shows: the name that stands is what the plan's page shows by now."""
        return f"Somebody else {f'named it {self.stands}' if self.stands else 'took its name away'} meanwhile. Look at it before you change it."


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.execute(DDL)


def given(conn: sqlite3.Connection) -> dict[str, str]:
    """{plan_key: the practice's own name for it}."""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'plan_names'").fetchone() is None:
        return {}
    return {key: name for key, name in conn.execute("SELECT plan_key, name FROM plan_names")}


def shown(own: str, short: str) -> str:
    """A plan with a name of the practice's own, as the pages show it: that name first, then what kind of plan it is."""
    return f"{own} ({short})"


def clean(name) -> str:
    """A typed name as it is kept: spaces at the ends and doubled ones gone. '' takes a name away. Raises CannotSave."""
    if not isinstance(name, str):
        raise CannotSave(ODD)
    name = " ".join(unicodedata.normalize("NFC", name).split())
    if len(name) > NAME_MAX:
        raise CannotSave(TOO_LONG)
    # ('#' is the app's own mark of a plan without a name: the sheet for an insurer leaves out whatever holds one)
    if any(unicodedata.category(ch)[0] == "C" for ch in name) or "#" in name:
        raise CannotSave(ODD)
    return name


def save(conn: sqlite3.Connection, plan_id: str, name, who: str, was=None) -> dict:
    """Keeps a plan's own name, or takes it away where `name` is empty. was: the name the person saw when they began, '' for none (None: it is
    not compared). Two people can be at one plan, and the second must not replace the first's name unseen: NamedMeanwhile. The caller holds
    the transaction. Raises LookupError where the plan is not in the newest figures."""
    row = conn.execute("SELECT plan_key, short_name FROM imap_plans WHERE plan_id = ?", (plan_id,)).fetchone()
    if row is None:
        raise LookupError
    if not row[0]:
        raise CannotSave(NOT_ONE_PLAN)
    name = clean(name)
    ensure_schema(conn)
    stands = (conn.execute("SELECT name FROM plan_names WHERE plan_key = ?", (row[0],)).fetchone() or ("",))[0]
    if name == stands:          # (nothing to change, whoever gave it)
        return {"plan_id": plan_id, "own_name": name or None}
    if was is not None and was != stands:
        raise NamedMeanwhile(stands)
    if name:
        conn.execute("INSERT OR REPLACE INTO plan_names (plan_key, name, named_by, named_at) VALUES (?, ?, ?, ?)",
                     (row[0], name, who, datetime.now(timezone.utc).isoformat(timespec="seconds")))
    else:
        conn.execute("DELETE FROM plan_names WHERE plan_key = ?", (row[0],))
    return {"plan_id": plan_id, "own_name": name or None}
