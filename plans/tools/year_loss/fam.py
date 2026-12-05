"""The analysis family of an item: 'skin' (skin substitute product or application), 'radiation' (77xxx, G60xx), or
'other'. Uses the app's own code lists; an item with no code of its own takes its bill's lines (any skin or radiation
line makes the bill that family). For the owner's pricing analysis only (5 Dec): skin and radiation counted unrecoverable."""
import sqlite3


def families(con: sqlite3.Connection, ids, codes_mod) -> dict:
    out = {}
    ids = list(ids)

    def fam_of(code):
        c = (code or "").strip().upper()
        if not c:
            return None
        if codes_mod.skin_substitute_kind(c):
            return "skin"
        if c in codes_mod.RADIATION_CODES or c.startswith("77"):
            return "radiation"
        return "other"

    for i in range(0, len(ids), 500):
        ch = ids[i:i + 500]
        rows = con.execute(f"SELECT finding_id, procedure_code, billed_code, claim_key FROM findings WHERE finding_id IN ({','.join('?' * len(ch))})", ch).fetchall()
        for fid, code, billed, ck in rows:
            f = fam_of(code) or fam_of(billed)
            if f is None and ck:
                fams = {fam_of(c) for (c,) in con.execute("SELECT procedure_code FROM lines WHERE claim_key = ?", (ck,))}
                f = "skin" if "skin" in fams else "radiation" if "radiation" in fams else "other"
            out[fid] = f or "other"
    return out
