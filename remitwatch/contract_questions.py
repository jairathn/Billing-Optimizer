"""The owner's contract questions, put together on the lists that hold them (the Worklist and Contracts: api.findings).

Detection makes one item for each code, year and type of clinician that a price list pays under Medicare's fee (insurer_map.CONTRACT_SIGNALS):
hundreds of rows for what the owner settles in a few talks. Here they are one group for each price list and kind of question. It is only
how a list shows them: no item, state, amount, count or total changes, and each is found, opened, worked and exported as before."""
from __future__ import annotations

import hashlib
import sqlite3

from . import insurer_key, insurer_map

SQL = "COALESCE(signal,'') IN ('" + "','".join(insurer_map.CONTRACT_SIGNALS) + "')"     # whether a finding is a contract question
ALL = "all"             # asks for every group with its items. Else the keys of the groups to open, or any other word for none


def _price_lists(conn: sqlite3.Connection) -> tuple[dict, dict, dict]:
    """From the insurer map: the price list of each contract question, the main price list of each payer, and each list's name with the plan
    on it that has the most money in the year. All empty without a map (the serverless site, or before the first analysis that makes one)."""
    if not insurer_map.info(conn):
        return {}, {}, {}
    of_item = {r[0]: r[1] for r in conn.execute("SELECT finding_id, list_id FROM imap_items WHERE plan_id IS NULL")}
    main, lists = {}, {}
    for i, base, name, apart in conn.execute("SELECT list_id, base, name, apart FROM imap_lists"):
        lists[i] = (name, None)
        if not apart:
            main[base] = i
    for i, plan in conn.execute("""SELECT p.list_id, p.plan_id FROM imap_plans p LEFT JOIN imap_uses u ON u.plan_id = p.plan_id
                                   WHERE p.fold = '' GROUP BY p.plan_id ORDER BY COALESCE(SUM(u.year_allowed_cents), 0), p.plan_id"""):
        if i in lists:          # (the last one read of a list is its largest)
            lists[i] = (lists[i][0], plan)
    return of_item, main, lists


def together(conn: sqlite3.Connection, found: list[dict]) -> list[dict]:
    """The groups of some contract questions, the most money first. found: finding_id, signal, payer_group, procedure_code, year and
    shortfall_cents of each, in the list's order, which the ids of a group keep. A plan is given only where there is a page to open."""
    of_item, main, lists = _price_lists(conn)
    groups: dict[str, dict] = {}
    for r in found:
        payer = r["payer_group"] or ""
        on = of_item.get(r["finding_id"]) or main.get(payer)
        name, plan = lists.get(on) or (insurer_key.schedule_label(payer) or "Payer not known", None)
        # (a payer's name can hold a comma, which parts the keys in an address: a label made of it stands for it)
        key = f"{on or hashlib.sha256(payer.encode()).hexdigest()[:12]}-{insurer_map.CONTRACT_SIGNALS.index(r['signal'])}"
        g = groups.setdefault(key, {"key": key, "signal": r["signal"], "name": name, "plan_id": plan, "n": 0, "codes": set(), "years": set(),
                                    "cents": 0, "ids": []})
        g["n"] += 1
        g["cents"] += r["shortfall_cents"] or 0
        g["codes"].add(r["procedure_code"])
        g["years"].add(r["year"])
        g["ids"].append(r["finding_id"])
    for g in groups.values():
        years = sorted(y for y in g["years"] if y)
        g.update(codes=len(g["codes"]), years=[years[0], years[-1]] if years else [])
    return sorted(groups.values(), key=lambda g: (-g["cents"], g["name"], g["key"]))


def of_list(conn: sqlite3.Connection, where: str, params: tuple, order: str, asked: str, cols: str) -> tuple[list[dict], list[dict], str]:
    """(the groups of a list, the rows of the items in those it asks to open, the list's filter without its contract questions). where: the
    list's filter as SQL, params: its values and the order's; cols: the columns of a row."""
    more = " AND " if where else " WHERE "
    find = lambda what: [dict(r) for r in conn.execute(f"SELECT {what} FROM findings{where}{more}{SQL} ORDER BY {order} NULLS LAST", params)]   # noqa: E731
    groups = together(conn, find("finding_id, signal, payer_group, procedure_code, year, shortfall_cents"))
    keys = set(asked.split(","))
    opened = {i for g in groups if asked == ALL or g["key"] in keys for i in g["ids"]}
    return groups, [r for r in find(cols) if r["finding_id"] in opened] if opened else [], f"{where}{more}NOT {SQL}"


def answer(groups: list[dict], opened: list[dict], total: int) -> dict:
    """What a list's answer gains: its groups, those that were asked for with their items, and `listed`, how many of its items are not in
    one. Its totals stay those of every item."""
    item = {r["finding_id"]: r for r in opened}
    return {"questions": [{**{k: v for k, v in g.items() if k != "ids"}, "items": [item[i] for i in g["ids"] if i in item]} for g in groups],
            "listed": total - sum(g["n"] for g in groups)}
