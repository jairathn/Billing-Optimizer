"""The patients' names Ask masks in what is typed and in the rules' sentences, where the site hides names (api_chat).

What is learned from a store: the patients' and subscribers' name words the log scrubber learns (runlog.Scrubber.
_learn_patients: the 835s', the 837s' and EMA's A/R report's), and the pairs of words it keeps for a name made only of
words the code uses too (YOUNG, MARK: "mark young", "young mark"). Each is folded the way people type a name: lower case,
accents dropped (QUINTERRO for Quiñterro), a typographic apostrophe as a plain one (O’ZORBAN for O'ZORBAN). A word with
a hyphen or an apostrophe is held whole, as its parts and as its letters run together (VORTANZA-QUILLBY: vortanza-quillby,
vortanza, quillby, vortanzaquillby; the parts side by side as a pair too), as api._spelling reads one person's spellings.
The clinicians' and the staff's names, which the pages show and Ask may say, are taken out (kept).

What is held is never the words themselves: each is kept as a keyed hash (BLAKE2b with a random key), so the set can
travel in the dashboard's copy (cloud.build_serving writes it there as the table ask_mask, which the query tool cannot
read) without a list of every patient's name in plain words. A serverless host serves only part of the store, so it
learns the whole store's names from that table, written at each run; a server learns them from its own store.
No FastAPI here: the serverless cycle builds the copy with it."""
from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import unicodedata
from typing import Any, Iterable

TABLE = "ask_mask"
# the apostrophes a phone or a Mac types (’ ‘ ʼ), and the look-alikes, as the plain one the store's names hold
APOSTROPHES = str.maketrans({"\u2019": "'", "\u2018": "'", "\u02bc": "'", "\u2032": "'", "`": "'"})
# the letters NFKD leaves whole (Đ, Ł, Ø have no decomposition): a Vietnamese, Polish, Danish, Icelandic or German name
# typed with its own letters is the 835's plain spelling (DUVRANH for Đuvranh, LUKOVRANSKA for Łukovranska)
_UNFOLDED = str.maketrans({"đ": "d", "ð": "d", "ł": "l", "ø": "o", "æ": "ae", "œ": "oe", "ß": "ss", "þ": "th", "ı": "i",
                           "ħ": "h", "ŧ": "t", "ŀ": "l", "ŋ": "n", "ĸ": "k"})
# how fold() folds: a copy's table written by another fold is read as none (read), and the copy is made again by the next
# run (cloud.SERVING_BUILD changes with it), so a name is never compared under two folds
MASK_VERSION = "2"
_POSSESSIVE = re.compile(r"'s$")
_JOINS = re.compile(r"['\-]")
_NAME_WORD = re.compile(r"[^\W\d_]+(?:['\-][^\W\d_]+)*")


def fold(word: Any, possessive: bool = False) -> str:
    """A word of a name as the masker compares it: lower case, accents dropped, a typographic apostrophe as a plain one,
    and (for a typed word) a possessive taken off ("Pellandrix's" is the name)."""
    t = unicodedata.normalize("NFKD", str(word or "").translate(APOSTROPHES))
    t = "".join(ch for ch in t if not unicodedata.combining(ch)).lower().translate(_UNFOLDED)
    if possessive:
        t = _POSSESSIVE.sub("", t)
    return t.strip("'-")


def parts(word: str) -> list[str]:
    """A folded word's parts at its hyphens and apostrophes (vortanza-quillby: vortanza, quillby)."""
    return [p for p in _JOINS.split(word) if p]


def _pairs_of(words: list[str]) -> set[str]:
    """Each two words side by side, in both orders ("Last First" as the 835 writes it, "First Last" as people do)."""
    out = set()
    for x, y in zip(words, words[1:]):
        if x and y:
            out.update((f"{x} {y}", f"{y} {x}"))
    return out


def learn(conn: sqlite3.Connection) -> tuple[set[str], set[str]]:
    """(the patients' name words, the pairs of words) a store holds, folded, less the clinicians' and the staff's."""
    from . import runlog
    sc = runlog.Scrubber()
    sc._code_words = runlog.SCRUB.code_words()      # the code's own words, read once a process (not again for each learning)
    sc._learn_patients(conn, strict=True)          # a read that fails is raised: no names is never taken for none held
    stop = sc.code_words() | runlog._NAME_STOP
    words: set[str] = set()
    pairs: set[str] = set()
    for n in sc.names:
        if " " in n:                            # a name made only of words the code uses too: its pairs
            x, _, y = n.partition(" ")
            fx, fy = fold(x), fold(y)
            if fx and fy:
                pairs.add(f"{fx} {fy}")
            continue
        w = fold(n)
        if not w:
            continue
        words.add(w)
        bits = parts(w)
        if len(bits) > 1:                       # O'ZORBAN, VORTANZA-QUILLBY: the parts and the letters run together
            words.add("".join(bits))
            for p in bits:
                if (len(p) >= 3 and p not in stop) or (len(p) == 2 and p.isalpha() and p not in runlog._TWO_LETTER_KEEP):
                    words.add(p)
            pairs |= {f"{x} {y}" for x, y in zip(bits, bits[1:]) if len(x) >= 2 and len(y) >= 2}
    keep, keep_pairs = _kept(conn)
    words -= keep
    pairs -= keep_pairs
    return words, pairs


def _kept(conn: sqlite3.Connection) -> tuple[set[str], set[str]]:
    """The clinicians' and the staff's name words and pairs, which the pages show and Ask may say: the staff names the
    store keeps beside what each person did (runlog.Scrubber.learn_people), the rendering clinicians the 835s name, and
    the Providers tab's roster."""
    from . import runlog
    keep: set[str] = set()
    keep_pairs: set[str] = set()

    def add(*names: Any) -> None:
        ws = [fold(w) for v in names for w in _NAME_WORD.findall(str(v or ""))]
        ws = [w for w in ws if w]
        keep.update(ws)
        for w in ws:
            keep.update(parts(w))
        keep_pairs.update(_pairs_of(ws))
    staff = runlog.Scrubber()
    staff._code_words = runlog.SCRUB.code_words()
    staff.learn_people(conn)
    for v in staff.names:
        add(v)
    for v in staff.people_exact:
        add(v)
    cur = conn.cursor()
    cur.row_factory = None
    try:
        cols = {r[1] for r in cur.execute("PRAGMA table_info(claims)")}
        if {"rendering_provider_last", "rendering_provider_first"} <= cols:
            for last, first in cur.execute("SELECT DISTINCT rendering_provider_last, rendering_provider_first FROM claims "
                                           "WHERE rendering_provider_last IS NOT NULL OR rendering_provider_first IS NOT NULL LIMIT 5000"):
                add(first, last)
        if cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='provider_roster'").fetchone():
            for (name,) in cur.execute("SELECT name FROM provider_roster LIMIT 5000"):
                add(name)
    except sqlite3.Error as exc:            # a store before its tables: the staff's names stand
        runlog.caught(exc, "name_mask.kept", level="warning")
    return keep, keep_pairs


class Masks:
    """The words and pairs to mask, each held as a keyed hash: word() and pair() ask whether a folded word, or two side
    by side, are held. Empty when nothing was learned (a store with no names)."""

    def __init__(self, key: bytes = b"", words: Iterable[str] = (), pairs: Iterable[str] = ()):
        self.key = key
        self.words = frozenset(words)
        self.pairs = frozenset(pairs)

    def h(self, text: str) -> str:
        return hashlib.blake2b(text.encode("utf-8"), key=self.key, digest_size=8).hexdigest()

    @classmethod
    def of(cls, words: Iterable[str], pairs: Iterable[str]) -> "Masks":
        m = cls(os.urandom(16))
        return cls(m.key, (m.h(w) for w in words), (m.h(p) for p in pairs))

    def __bool__(self) -> bool:
        return bool(self.words or self.pairs)

    def word(self, w: str) -> bool:
        return bool(w) and bool(self.words) and self.h(w) in self.words

    def pair(self, x: str, y: str) -> bool:
        return bool(x and y) and bool(self.pairs) and self.h(f"{x} {y}") in self.pairs


DDL = f"CREATE TABLE IF NOT EXISTS {{schema}}{TABLE} (kind TEXT NOT NULL, h TEXT NOT NULL, PRIMARY KEY (kind, h)) WITHOUT ROWID"


def write_table(conn: sqlite3.Connection, schema: str = "", learned: tuple[set[str], set[str]] | None = None) -> int:
    """The store's names (learned: what learn() gave, read before the copy was attached), hashed with a fresh key, into the
    table ask_mask of the database `schema` names (the dashboard's copy, attached): one row per word (w) and per pair (p),
    and the key (key). Returns how many words and pairs."""
    words, pairs = learned if learned is not None else learn(conn)
    m = Masks.of(words, pairs)
    pre = f"{schema}." if schema else ""
    conn.execute(DDL.format(schema=pre))
    conn.execute(f"DELETE FROM {pre}{TABLE}")
    conn.executemany(f"INSERT OR IGNORE INTO {pre}{TABLE} (kind, h) VALUES (?, ?)",
                     [("key", m.key.hex()), ("v", MASK_VERSION)] + [("w", h) for h in m.words] + [("p", h) for h in m.pairs])
    return len(m.words) + len(m.pairs)


def read(conn: sqlite3.Connection) -> Masks | None:
    """The masks a copy carries (ask_mask), or None when it carries none: a store, a copy built before the table, or one
    whose names were folded another way (MASK_VERSION)."""
    cur = conn.cursor()
    cur.row_factory = None
    if not cur.execute(f"SELECT 1 FROM sqlite_master WHERE type='table' AND name='{TABLE}'").fetchone():
        return None
    rows = cur.execute(f"SELECT kind, h FROM {TABLE}").fetchall()
    key = next((h for k, h in rows if k == "key"), None)
    if key is None or next((h for k, h in rows if k == "v"), None) != MASK_VERSION:
        return None
    return Masks(bytes.fromhex(key), (h for k, h in rows if k == "w"), (h for k, h in rows if k == "p"))


class NoTable(Exception):
    """The dashboard's copy carries no names to mask with (built before the table, or by another fold): learned from the
    copy alone, a patient whose claims have no item would not be masked, so the names cannot be checked until a run
    makes the copy again."""


def masks_of(conn: sqlite3.Connection, copy: bool = False) -> Masks:
    """The masks for a store or a copy: the table a copy carries, else (a store) learned from the names it holds. A copy
    (copy=True, a serverless host's) a run built without the table raises NoTable: it holds only the items' claims. The
    empty copy a site starts with, before its first run, holds no names at all, as an empty store."""
    got = read(conn)
    if got is not None:
        return got
    if copy:
        cur = conn.cursor()
        cur.row_factory = None
        built = cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'").fetchone() and \
            cur.execute("SELECT 1 FROM meta WHERE key='cache:built'").fetchone()
        if built:
            raise NoTable("the dashboard's copy carries no names to mask with")
    return Masks.of(*learn(conn))
