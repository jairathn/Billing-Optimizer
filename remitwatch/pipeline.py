"""
The hands-off pipeline and the scheduler that keeps the site current.

One cycle:  pull new files from Dropbox (and TriZetto, and what was uploaded by hand) -> ingest -> detect -> alerts
            -> notify (-> weekly report)

A cycle can be started three ways and they all go through the same lock, so
two never overlap:
  * the background scheduler in the web process (REMITWATCH_SYNC_INTERVAL_MINUTES)
  * a Dropbox webhook, which fires within seconds of a new file landing
  * `python -m remitwatch.cli cycle` from cron or by hand

The scheduler runs each cycle in a child process. Detection holds every
service line in memory, and a child process gives that memory back when it
finishes and keeps a failure away from the dashboard.

A run that ends without releasing its lock (its container stopped, the memory
limit killed it) leaves the lock behind, and every cycle would be refused for
up to LOCK_STALE_MINUTES. So the scheduler removes the locks of a child that
ended, and ends its running child when the server stops; and the server's
start removes the locks of runs that ended with its last container
(clear_locks_left_behind), as the deploy script does after its own swaps.
"""
from __future__ import annotations

import json
import os
import secrets
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone

from . import silence
from .store import Store

LOCK_KEY = "pipeline:lock"
LAST_KEY = "pipeline:last_cycle"
REPORT_KEY = "pipeline:last_report"
REPORT_DAY_KEY = "pipeline:last_report_day"     # the practice's day of the cycle that sent it (report.report_due)
SERVERS_KEY = "pipeline:servers"        # the containers (host names) the web server started in on this store, newest last
SERVERS_KEPT = 10
CHILD_TIMEOUT_SECONDS = 170 * 60        # a cycle the scheduler started is stopped after this long
LOCK_STALE_MINUTES = 180                # a lock with no heartbeat for this long was left behind by a crash; longer than the child timeout
STOP_WAIT_SECONDS = 3                   # when the server stops, the time its running cycle gets to end before it is killed
BOOT_MARGIN_SECONDS = 120               # a lock last refreshed this long before the machine started was left by the restart
# An analysis is owed: input may have been read that no saved analysis has seen. The serverless cycle keeps the same mark
# (remitwatch.cloud) and the archive waits while it is set (archive.META_DETECT_PENDING); one key, one meaning, on both
# hosts, so a store moved from the Vercel site with its analysis still owed is analysed by the server's first cycle.
DETECT_PENDING = "cloud:detect_pending"


def analysis_owed(conn) -> bool:
    """Whether the store says an analysis is owed (DETECT_PENDING): a cycle read, or may have read, input and stopped
    before an analysis saved after it."""
    try:
        return conn.execute("SELECT 1 FROM meta WHERE key=?", (DETECT_PENDING,)).fetchone() is not None
    except sqlite3.Error:       # no meta table yet: a new store, which the first cycle analyses anyway
        return False


def owe_analysis(conn) -> None:
    """Say an analysis is owed, committed at once: written before a reader may commit anything, so no input can be in the
    store without it (hosts-1: a cycle whose analysis stopped left its remittances unanalysed until another file came)."""
    conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
    conn.execute("INSERT OR IGNORE INTO meta (key, value) VALUES (?, '1')", (DETECT_PENDING,))
    conn.commit()


def analysis_paid(conn) -> None:
    """The owed analysis is done (one saved after everything read), or this cycle read nothing that needs one."""
    conn.execute("DELETE FROM meta WHERE key=?", (DETECT_PENDING,))
    conn.commit()


# What the store has read: the facts each reader adds (remittances, claim files, EMA's export rows, EMA's reports applied),
# never the bookkeeping of a file tried again and not read. A reader whose counts are lost (one that read files and then
# failed before it returned them, as a TriZetto pull can) still moves this, so the cycle still owes the analysis.
_INPUT_SQL = ("SELECT COUNT(*), COALESCE(MAX(rowid), 0) FROM transactions",
              "SELECT COUNT(*), COALESCE(MAX(rowid), 0) FROM claims_837",
              "SELECT COUNT(*), COALESCE(MAX(rowid), 0) FROM ema_rows",
              "SELECT COUNT(*), MAX(applied_at) FROM ema_report_files WHERE applied_at IS NOT NULL")


def input_position(conn) -> list:
    """Where each reader has got to (_INPUT_SQL); None for a table the store does not have yet."""
    out = []
    for sql in _INPUT_SQL:
        try:
            out.append(list(conn.execute(sql).fetchone()))
        except sqlite3.Error:       # a store without the table: nothing of that kind read
            out.append(None)
    return out


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def dropbox_configured() -> bool:
    return all(os.environ.get(k) for k in ("DROPBOX_APP_KEY", "DROPBOX_APP_SECRET", "DROPBOX_REFRESH_TOKEN"))


def _meta_get(conn, key: str):
    r = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return r[0] if r else None


def _meta_set(conn, key: str, value) -> None:
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, value if isinstance(value, str) else json.dumps(value, default=str)))


def _host() -> str:
    """The name of the machine or container this process runs in. Docker names each container after its own ID, so a
    lock says which container its run was in: a process in another container cannot be seen from this one."""
    try:
        return socket.gethostname()
    except OSError:
        return ""


def acquire_lock(conn) -> str | None:
    """Take the pipeline lock and return its token, or None when another cycle holds it. The holder refreshes a heartbeat;
    a lock whose heartbeat is three hours old was left behind by a crash and is taken over. The lock keeps the shape the
    deploy script reads (pid, started, heartbeat) and says which container took it (host)."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        raw = _meta_get(conn, LOCK_KEY)
        if raw:
            try:
                held = json.loads(raw)
                beat = datetime.fromisoformat(held.get("heartbeat") or held["started"])
                if datetime.now(timezone.utc) - beat < timedelta(minutes=LOCK_STALE_MINUTES):
                    conn.execute("ROLLBACK")
                    return None
            except Exception as exc:        # a lock that cannot be read is taken over: said in the run's log
                from . import runlog
                runlog.caught(exc, "lock", level="warning")
        token = secrets.token_hex(8)
        _meta_set(conn, LOCK_KEY, {"started": _now(), "heartbeat": _now(), "pid": os.getpid(), "token": token, "host": _host()})
        conn.execute("COMMIT")
        return token
    except Exception:
        conn.execute("ROLLBACK")
        raise


def _lock_owner(conn) -> dict:
    raw = _meta_get(conn, LOCK_KEY)
    try:
        return json.loads(raw) if raw else {}
    except Exception:
        return {}


def heartbeat(conn, token: str) -> None:
    held = _lock_owner(conn)
    if held.get("token") == token:
        held["heartbeat"] = _now()
        _meta_set(conn, LOCK_KEY, held)
        conn.commit()


def release_lock(conn, token: str | None = None) -> bool:
    """Release the lock. With a token, only the cycle that took the lock can release it."""
    if token is not None and _lock_owner(conn).get("token") != token:
        return False
    conn.execute("DELETE FROM meta WHERE key=?", (LOCK_KEY,))
    conn.commit()
    return True


def _held(value) -> dict:
    try:
        held = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return held if isinstance(held, dict) else {}


def _when(held: dict, *keys: str) -> float | None:
    """The first of these times the lock gives, in seconds since 1970."""
    for k in keys:
        try:
            return datetime.fromisoformat(held[k]).timestamp()
        except (KeyError, TypeError, ValueError):
            pass
    return None


def _run_locks(conn) -> list[tuple[str, str]]:
    """Every run's lock in the store: the cycle's, the fax run's, the backup's (meta rows whose key ends in ':lock')."""
    try:
        return conn.execute("SELECT key, value FROM meta WHERE key LIKE '%:lock'").fetchall()
    except sqlite3.Error:
        return []


def clear_lock_of_pid(db_path: str, pid: int, since: float | None = None) -> bool:
    """After a child process ended (killed, or it died), remove the locks it could not release itself: the cycle's, and
    the fax run's or the backup's when it was in one. `since`: when the child was started; a lock taken before that is
    another process's that had the same number. Returns whether a lock was removed."""
    if not pid or not os.path.exists(db_path) or os.path.getsize(db_path) == 0:
        return False
    conn = sqlite3.connect(db_path, timeout=30)
    try:
        gone = False
        for key, value in _run_locks(conn):
            held = _held(value)
            if held.get("pid") != pid:
                continue
            if since is not None:
                took = _when(held, "started", "heartbeat")
                if took is None or took < since - 5:
                    continue
            conn.execute("DELETE FROM meta WHERE key=? AND value=?", (key, value))
            gone = True
        conn.commit()
        return gone
    finally:
        conn.close()


def _boot_time() -> float:
    """When this machine started, in seconds since 1970 (Linux)."""
    with open("/proc/stat") as f:
        return float(next(int(ln.split()[1]) for ln in f if ln.startswith("btime")))


def _began(pid) -> float | None:
    """When the process with this number started, if one runs here and it is RemitWatch's; None otherwise."""
    try:
        with open(f"/proc/{int(pid)}/cmdline", "rb") as f:
            if b"remitwatch" not in f.read():
                return None
        with open(f"/proc/{int(pid)}/stat") as f:
            ticks = int(f.read().rsplit(")", 1)[1].split()[19])
        return _boot_time() + ticks / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, TypeError, IndexError, StopIteration):
        return None


def holder_running(held: dict) -> bool:
    """Whether the run holding a lock still goes, judged as the deploy script judges it (deploy/auto-deploy.sh, LOCKS_PY):
    its process runs here, is RemitWatch's, and started no later than the lock was taken (a process that started after it
    only got the same number). A lock with no process number counts while its heartbeat is under 15 minutes old."""
    if held.get("pid"):
        start, took = _began(held["pid"]), _when(held, "started", "heartbeat")
        return start is not None and (took is None or start <= took + 5)
    beat = _when(held, "heartbeat", "started")
    return beat is not None and time.time() - beat < 900


def clear_locks_left_behind(db_path: str) -> list[str]:
    """At the server's start: remove the locks of runs that ended with the server's last container (a restart, `up -d`
    after a change to .env, a reboot, AWS's own recovery). Without this the next cycle is refused for hours
    (LOCK_STALE_MINUTES), and the fax run and the backup wait too. A lock with a process number is left behind when:
      - it was taken in this container (or names none), and its process is gone (holder_running, the deploy's rule);
      - it was taken in an earlier container of the server (each start records its own, SERVERS_KEY): that container
        ended before this one started;
      - it was taken in another container (`docker compose run`), which cannot be seen from here, only when the machine
        has started since it was last refreshed.
    A lock with no process number goes stale by its own rule. Records this container. Nothing is done where processes
    cannot be looked at (no /proc), or when there is no store yet (none is made). Returns the keys removed."""
    if not os.path.exists("/proc/self/stat") or not os.path.exists(db_path) or os.path.getsize(db_path) == 0:
        return []
    here = _host()
    try:
        boot = _boot_time()
    except (OSError, ValueError, StopIteration):
        boot = None
    out: list[str] = []
    conn = sqlite3.connect(db_path, timeout=30)
    try:
        try:
            servers = [str(h) for h in json.loads(_meta_get(conn, SERVERS_KEY) or "[]") if h]
        except (sqlite3.Error, TypeError, ValueError):
            servers = []
        for key, value in _run_locks(conn):
            held = _held(value)
            if not held.get("pid"):
                continue
            host = str(held.get("host") or "")
            if not host or host == here:
                gone = not holder_running(held)
            elif host in servers:
                gone = True
            else:
                beat = _when(held, "heartbeat", "started")
                gone = boot is not None and beat is not None and beat < boot - BOOT_MARGIN_SECONDS
            if gone:
                conn.execute("DELETE FROM meta WHERE key=? AND value=?", (key, value))
                out.append(key)
        if here:
            try:
                _meta_set(conn, SERVERS_KEY, [h for h in servers if h != here][-(SERVERS_KEPT - 1):] + [here])
            except sqlite3.Error:
                pass            # a store with no meta table yet holds no lock either
        conn.commit()
    finally:
        conn.close()
    return out


def _ema_step(out: dict, key: str, fn, *a, **kw):
    """One EMA step of the cycle: its failure is noted under `key` and the cycle goes on (the reports must never stop the
    remittances, the analysis or the faxes). Never an exception's message: a converter's message can hold a cell."""
    try:
        return fn(*a, **kw)
    except Exception as exc:       # noqa: BLE001
        from . import runlog
        runlog.caught(exc, key)
        out[key] = {"error": type(exc).__name__}
        return None


def _meta_json_or_none(conn, key: str):
    """A meta value written as JSON (the last cycle's summary), or None."""
    try:
        return json.loads(_meta_get(conn, key) or "null")
    except (sqlite3.Error, TypeError, ValueError) as exc:
        from . import runlog
        runlog.caught(exc, "meta:" + key, level="warning")
        return None


# (F3a's need) The 837 files whose claims were read before the 837 reader's current version (x12_837.READ_VERSION) are
# read again once on each host, so those claims get what the reader takes in now: the patient, the payer's place on the
# claim, the other payer and what it answered. A file whose bytes this host cannot find is listed here (with the reader's
# version and the host), counted in the cycle's summary and not looked for again until a release changes the reader.
REREAD_837_META = "x837:reread"


def reread_memory(conn, host: str) -> set[str]:
    """The 837 files (by sha256) this host looked for to read again and could not find, for the reader's version."""
    from . import x12_837
    raw = _meta_json_or_none(conn, REREAD_837_META)
    if not isinstance(raw, dict) or raw.get("version") != x12_837.READ_VERSION or raw.get("host") != host:
        return set()
    return {str(s) for s in raw.get("missing") or []}


def remember_reread(conn, host: str, missing: set[str]) -> None:
    """Keep (or clear) the list of the 837 files this host could not find to read again; committed."""
    from . import x12_837
    if missing:
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (REREAD_837_META, json.dumps(
            {"version": x12_837.READ_VERSION, "host": host, "missing": sorted(missing)})))
    else:
        conn.execute("DELETE FROM meta WHERE key=?", (REREAD_837_META,))
    conn.commit()


def reread_stuck(conn, read: set[str]) -> set[str]:
    """Of the 837 files just read again, those whose claims still show an older reading: they are not the claims the file
    makes now (their keys changed), so reading it again changes nothing. One look at the table for all of them."""
    from . import x12_837
    return set(read) & set(x12_837.files_to_reread(conn)) if read else set()


def _same_bytes(path: str | None, sha: str) -> bool:
    from .dropbox_sync import file_sha256
    try:
        return bool(path) and os.path.isfile(path) and file_sha256(path) == sha
    except OSError:
        return False


def reread_837_zip(conn, zf, want: dict[str, set[str]], read: set[str]) -> int:
    """(insurer map unit 2) Read again the 837 files kept inside a zip a host holds (an archive of the folder, the
    serverless site's first-load archive, a zip a person uploaded): each member whose own name (the last part of its path)
    is the name a file to read again was read under is read, and read again only when its bytes' SHA-256 is that file's.
    `want` ({lower-case name: {sha256}}) loses each file found, and `read` gains it. Returns the claims updated. A member
    larger than any claim file, or damaged in the zip, is passed over (logged)."""
    import hashlib
    import zipfile
    import zlib

    from . import runlog, x12_837
    from .dropbox_sync import MAX_X12_BYTES
    updated = 0
    for info in zf.infolist():
        name = os.path.basename(info.filename.replace("\\", "/")).lower()
        shas = want.get(name)
        if not shas or info.is_dir() or info.file_size > MAX_X12_BYTES:
            continue
        try:
            data = zf.read(info)
        except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError, OSError) as exc:
            runlog.caught(exc, "reread_837_zip")       # an encrypted or damaged member: the others are still read
            continue
        sha = hashlib.sha256(data).hexdigest()
        if sha not in shas:
            continue                                    # the same name, other bytes: never read as that file
        updated += int(x12_837.reread_837_bytes(conn, data).get("updated") or 0)
        read.add(sha)
        shas.discard(sha)
        if not shas:
            del want[name]
        if not want:
            break
    return updated


def reread_837(store, *, data_dir: str | None = None, deadline: float | None = None, log=print) -> dict:
    """(F3a's need) Read again, once, each 837 file whose claims were read before x12_837.READ_VERSION, from the copy this
    server read it from (the path its files row names) or, when that copy has moved, from a file of the same name and the
    same bytes under the Dropbox mirror (REMITWATCH_DATA_DIR) or the kept uploads (uploads.upload_dir), or (the insurer
    map's version 6: every 837 the server holds) from a member of that name and those bytes of a zip there. Only bytes
    whose SHA-256 is the file's are read; a file not found is counted ('missing') and kept as it was read, never guessed
    at. Returns {'listed', 'read', 'claims' (claims updated), 'missing', 'remaining' (left for the next cycle by the
    deadline)}; {} with nothing to do."""
    from . import x12_837
    conn = store.conn
    todo = x12_837.files_to_reread(conn)
    if not todo:
        if _meta_get(conn, REREAD_837_META) is not None:
            remember_reread(conn, "server", set())
        return {}
    known = reread_memory(conn, "server")
    listed = set(todo)
    missing = {s for s in known if s in listed}
    todo = [s for s in todo if s not in missing]
    out = {"listed": len(listed), "read": 0, "claims": 0, "missing": len(missing), "remaining": 0}
    if not todo:
        return out
    roots = [data_dir or os.environ.get("REMITWATCH_DATA_DIR", "data/dropbox")]
    if getattr(store, "db_path", None) and store.db_path != ":memory:":
        from .uploads import upload_dir
        roots.append(upload_dir(store.db_path))
    rows: dict[str, tuple] = {}
    for i in range(0, len(todo), 500):
        part = todo[i:i + 500]
        for sha, path, name, size in conn.execute(f"SELECT sha256, source_path, source_name, size FROM files WHERE sha256 IN "
                                                  f"({','.join('?' * len(part))})", part):
            rows[sha] = (path, name or (os.path.basename(path) if path else None), size)
    by_name: dict[str, list[str]] | None = None      # the data folder's files by name, listed once, when a copy moved
    read: set[str] = set()
    not_found: list[str] = []                         # no loose copy: looked for in the zips the server holds

    def listing() -> dict[str, list[str]]:
        nonlocal by_name
        if by_name is None:
            by_name = {}
            for root in roots:
                for dp, _dirs, files in os.walk(root):
                    for f in files:
                        by_name.setdefault(f.lower(), []).append(os.path.join(dp, f))
        return by_name
    for n, sha in enumerate(todo):
        if deadline is not None and time.time() > deadline:
            out["remaining"] = len(todo) - n
            break
        path, name, size = rows.get(sha, (None, None, None))
        found = path if _same_bytes(path, sha) else None
        if found is None and name:
            for p in listing().get(name.lower(), []):
                try:
                    if size is not None and os.path.getsize(p) != size:
                        continue
                except OSError:
                    continue
                if _same_bytes(p, sha):
                    found = p
                    break
        if found is None:
            if name:
                not_found.append(sha)
            else:
                missing.add(sha)
            continue
        with open(found, "rb") as fh:
            data = fh.read()
        r = x12_837.reread_837_bytes(conn, data)
        read.add(sha)
        out["read"] += 1
        out["claims"] += int(r.get("updated") or 0)
        if out["read"] % 250 == 0:
            log(f"  837 files read again: {out['read']} of {len(todo)}")     # (the cycle's log also proves it is alive)
    if not_found:
        # (insurer map unit 2) a file with no loose copy left may be inside a zip the server holds: every zip of the data
        # folder and the kept uploads is opened (its directory only) and its members of a wanted name are read
        import zipfile

        from . import runlog
        want: dict[str, set[str]] = {}
        for sha in not_found:
            want.setdefault(str(rows[sha][1]).lower(), set()).add(sha)
        for zp in sorted({p for f, ps in listing().items() if f.endswith(".zip") for p in ps}):
            if not want:
                break
            if deadline is not None and time.time() > deadline:
                out["remaining"] += sum(len(v) for v in want.values())
                not_found = [s for s in not_found if s in read]     # left for the next cycle, not missing
                break
            try:
                with zipfile.ZipFile(zp) as zf:
                    out["claims"] += reread_837_zip(conn, zf, want, read)
            except (OSError, zipfile.BadZipFile) as exc:
                runlog.caught(exc, "reread_837_zip")    # a zip that does not open: the next one is looked in
        out["read"] += sum(1 for s in not_found if s in read)
        missing |= {s for s in not_found if s not in read}
    missing |= reread_stuck(conn, read)
    out["missing"] = len(missing)
    remember_reread(conn, "server", missing)
    if out["read"] or missing - known:
        log(f"  837 files read again with the current reader: {out['read']} ({out['claims']} claims updated)"
            + (f"; {len(missing)} not found on this server, kept as they were read" if missing else "")
            + (f"; {out['remaining']} left for the next cycle" if out["remaining"] else ""))
    return out


def reread_waiting(store, *, ledger=None, data_dir: str | None = None, log=print) -> dict:
    """Read again what the report catalog keeps waiting (the switch did not read it, Production waited for the ledger, a
    misread export was queued by the clean-up) and the held files a person chose to apply, from their kept copy on this
    server: an upload's copy, a file of the Dropbox mirror, or (for an entry brought from the serverless site) the
    mirror's copy of its Dropbox path. A copy that is gone closes the entry; an entry whose Dropbox file is not in the
    mirror yet waits for the sync that brings it."""
    from . import ema_reports as er
    from .dropbox_sync import local_path
    conn = store.conn
    data_dir = data_dir or os.environ.get("REMITWATCH_DATA_DIR", "data/dropbox")
    out = {"read": 0, "applied": 0, "gone": 0, "left": 0}
    held = []
    try:
        cur = conn.execute("SELECT file_id FROM ema_report_files WHERE status='held' AND decision='apply'")
        held_ids = [r[0] for r in cur.fetchall()]
    except Exception:       # noqa: BLE001
        held_ids = []
    for fid in held_ids:
        row = conn.execute("SELECT * FROM ema_report_files WHERE file_id=?", (fid,))
        names = [d[0] for d in row.description]
        r = row.fetchone()
        if r:
            d = dict(zip(names, r))
            try:
                d["origin"] = json.loads(d.get("origin") or "{}")
            except ValueError:
                d["origin"] = {}
            held.append(d)
    seen = set()
    for w in er.waiting(conn) + held:
        if w["file_id"] in seen or not er.reads(w.get("report") or ""):
            continue
        seen.add(w["file_id"])
        o = w.get("origin") or {}
        path = None
        if o.get("dropbox_id"):         # kept by the serverless site (import-cloud): its path is a Dropbox path
            mirror = local_path(data_dir, {"path_display": o.get("path") or "", "name": w.get("source_name") or "file"}) if o.get("path") else None
            if mirror and os.path.isfile(mirror):
                path = mirror
            else:
                out["left"] += 1            # brought from the serverless site: the sync brings its file into the mirror
                continue
        elif o.get("path"):
            path = o["path"]
            if not os.path.isfile(path):
                er.supersede_waiting(conn, w["file_id"], reason="The file is no longer in the folder.")
                out["gone"] += 1
                continue
        else:
            out["left"] += 1
            continue
        res = er.ingest_file(store, path, via=w.get("via") or "mirror", origin=o, ledger=ledger, log=log)
        out["read"] += 1
        members = res.get("members") if res.get("status") == "zip" else [res]
        if any(m.get("status") in ("current", "superseded") for m in members or []):
            out["applied"] += 1
            if str(w["file_id"]).startswith("dropbox:"):        # a raw CSV the serverless site recognised from its first bytes
                er.supersede_waiting(conn, w["file_id"], reason="Read on the server.", replaced_by=(members[0] or {}).get("file_id"))
        if res.get("status") == "not_report":
            er.confirm_misread(store, w["file_id"], None)       # a genuine export after all: its queued entry goes
    return out


def turnaround_is_current(conn) -> bool:
    """Whether meta ema:turnaround already holds the answer times read from the posting ledger as it is now."""
    from . import ema_checks as ec
    try:
        stored = json.loads(_meta_get(conn, getattr(ec, "TURNAROUND_KEY", "ema:turnaround")) or "{}")
    except (TypeError, ValueError):
        return False
    rev = ec._ledger_rev(conn) if hasattr(ec, "_ledger_rev") else None
    return isinstance(stored, dict) and stored.get("charge_basis") == "ledger" and rev is not None and stored.get("ledger_rev") == rev


def ledger_turnaround(store, lg) -> dict | None:
    """ema_checks.turnaround with the posting ledger (every claim's first charge to its first insurance posting), once
    per change of the ledger; None when what is stored is already that. Detection reads meta ema:turnaround."""
    from . import ema_checks as ec
    if lg is None or turnaround_is_current(store.conn):
        return None
    t = time.time()
    groups = ec.turnaround(store.conn, ledger=lg)
    return {"groups": len(groups or {}), "seconds": round(time.time() - t, 1)}


def people_changed_since_detection(conn) -> bool:
    """Whether a person set a status (Sent, Paid, Let go, Lost, a hide), or the owner a write-off policy or the skin
    substitute policy's switch, after the last detection run started (one set while it ran counts too: it may not have
    seen it): the work states stored by that run are behind it until detection runs again (the review of unit C1: a person's status must take the item off Work
    now). Detection's own status changes are stamped with its start, so they never ask for another run."""
    try:
        row = conn.execute("SELECT started_at FROM detection_runs ORDER BY finished_at DESC, rowid DESC LIMIT 1").fetchone()
    except sqlite3.Error:       # no runs table yet: detection runs for that reason anyway
        return False
    last = row[0] if row else None
    if not last:
        return False
    # a person's own status changes (kind 'manual'), and hide rules a person added or removed; never the hide pass that
    # runs after each analysis (it stamps the items it hides with its own time). The events by id where the run recorded
    # the newest one it could see (exact: a timestamp to the second cannot tell a change made in the run's first second
    # from one it saw); by time on a store from before that record
    from .detect import EVENTS_SEEN_META
    try:
        raw_seen = conn.execute("SELECT value FROM meta WHERE key=?", (EVENTS_SEEN_META,)).fetchone()
        seen = int(json.loads(raw_seen[0])) if raw_seen and raw_seen[0] is not None else None
    except (sqlite3.Error, ValueError, TypeError):
        seen = None
    # An Undo of a person's change (actions.UNDO) counts as one: the run may have read the item with the change, and the
    # item is back to what it was before it (the change's own line, undone, is no longer 'manual')
    manual = ("SELECT 1 FROM finding_events WHERE kind IN ('manual', 'undo') AND id > ? LIMIT 1", (seen,)) if seen is not None else \
        ("SELECT 1 FROM finding_events WHERE kind IN ('manual', 'undo') AND at > ? LIMIT 1", (last,))
    for sql, args in (manual, ("SELECT 1 FROM hide_rules WHERE at > ? OR removed_at > ? LIMIT 1", (last, last))):
        try:
            if conn.execute(sql, args).fetchone():
                return True
        except sqlite3.Error:   # a store from before the table: nothing of that kind was set
            continue
    # the owner's switch of the skin substitute policy (actions.apply_skin_policy keeps every change with its time)
    from .states import SKIN_KEY
    try:
        raw = conn.execute("SELECT value FROM meta WHERE key=?", (SKIN_KEY,)).fetchone()
        skin = json.loads(raw[0]) if raw and raw[0] else {}
    except (sqlite3.Error, ValueError, TypeError) as exc:  # none saved, or one that does not read: the policy as decided
        from . import runlog
        runlog.caught(exc, "pipeline:skin_policy", level="warning")
        skin = {}
    if isinstance(skin, dict) and any(isinstance(h, dict) and str(h.get("at") or "") > last for h in skin.get("history") or []):
        return True
    from .ema_checks import POLICY_KEY
    try:
        raw = conn.execute("SELECT value FROM meta WHERE key=?", (POLICY_KEY,)).fetchone()
        pol = json.loads(raw[0]) if raw and raw[0] else {}
    except (sqlite3.Error, ValueError, TypeError):      # no policy kept, or one that does not read: nothing to catch up on
        return False
    return isinstance(pol, dict) and any(str((v or {}).get("at") or "") > last for v in pol.values() if isinstance(v, dict))


def sweep_uploads(db_path: str) -> dict:
    """The Upload page's leftovers on a server (remitwatch.uploads.ServerUploads.sweep): uploads unfinished for a day,
    records kept past their time, half pairs. Counts by kind; {} when there was nothing (or no Upload page here)."""
    try:
        from .uploads import ServerUploads
    except ImportError:         # a build without the Upload page's pieces
        return {}
    return {k: v for k, v in (ServerUploads(db_path).sweep() or {}).items() if v}


def drop_kept_copies(store, ledger, db_path: str, log=print) -> int:
    """The kept upload copies of Production files whose rows newer files have replaced (REMITWATCH_EMA_REPORT_KEEP newer
    files cover each whole) are deleted; the catalog row stays. Only copies the Upload page made (the intake folder or
    the uploads folder), never a file of the Dropbox mirror."""
    data_dir = os.path.dirname(os.path.abspath(db_path))
    roots = [os.path.join(data_dir, "incoming") + os.sep]
    try:
        from .uploads import upload_dir
        roots.append(os.path.abspath(upload_dir(db_path)) + os.sep)
    except Exception as exc:       # noqa: BLE001  (the intake folder's copies only)
        from . import runlog
        runlog.caught(exc, "upload_dir", level="warning")
    n = 0
    for fid in ledger.copies_to_drop():
        r = store.conn.execute("SELECT origin FROM ema_report_files WHERE file_id=?", (fid,)).fetchone()
        try:
            path = (json.loads(r[0]) if r and r[0] else {}).get("path")
        except ValueError:
            path = None
        if path and os.path.isfile(path) and any(os.path.abspath(path).startswith(root) for root in roots):
            try:
                os.remove(path)
                n += 1
            except OSError:
                pass
    if n:
        log(f"  {n} kept upload cop{'y' if n == 1 else 'ies'} of replaced Production files removed")
    return n


def _killed_since(rl, last: dict | None, held: dict) -> list[dict]:
    """The cycles killed since the last one that finished (`last`), for the self-regulation: the ones on record, whoever
    found them (runlog.killed_since), and the one whose lock this cycle took over (`held`) when no record of it is among
    them. A lock the last finished cycle could not remove is no killed cycle."""
    from . import runlog
    killed = runlog.killed_since(rl.sink, last, rl.manifest["sections"].get("killed_runs"))
    took = _when(held, "started")
    if took is not None:
        at = datetime.fromtimestamp(took, timezone.utc)
        if not any(runlog.started_near(k.get("started") or k.get("started_at"), at) for k in [last or {}, *killed]):
            killed.append({"started_at": held["started"], "last_step": None})
    return killed


def run_cycle(db_path: str, *, sync: bool = True, full: bool = False, local: str | None = None, force_detect: bool = False,
              report: bool | None = None, email: bool = True, report_dir: str = "data/reports", log=print) -> dict:
    """Run one cycle. `report=None` sends the summary report when it is due (report.report_due: the first cycle of each ISO
    week of the practice's day, after that week's self-audit; REMITWATCH_REPORT_EVERY_DAYS set to another number spaces it
    that many days instead).

    EMA's reports (remitwatch.ema_reports, ema_ledger) take part on the way: the once-per-host clean-up of report rows an
    older build read as exports, the uploads handed to the intake folder (remitwatch.intake), the report files the
    Dropbox position passed before this build (once), every Production file of the cycle applied to the posting ledger
    (opened once, only when one comes), the reports waiting to be read again, and the ledger's summaries refreshed
    before detection (and once more after it when a bill came back from the cold archive meanwhile)."""
    from . import ema_ledger, ema_reports, intake
    from .alerts import notify, run_alerts
    from .detect import run_detection
    from .dropbox_sync import ingest_new_files, refind_reports, settle_pending, take_pending
    from .dropbox_sync import sync as dropbox_sync
    from .store import mark_store, store_problem

    # a store that was made here and is missing now (a volume not mounted, a file moved) stops the run before anything
    # opens the path: opening it would make a new empty store and this run would save it as the practice's
    why = store_problem(db_path)
    if why:
        log(f"RemitWatch: {why}")
        _store_alert(db_path, why, log)
        return {"started": _now(), "trigger": os.environ.get("REMITWATCH_TRIGGER", "manual"), "skipped": why, "error": why, "finished": _now()}
    from . import repair, runlog
    from . import selfcheck as sc
    trigger = os.environ.get("REMITWATCH_TRIGGER", "manual")
    try:
        store = Store(db_path)
        mark_store(db_path)
        out: dict = {"started": _now(), "trigger": trigger}
        held = _lock_owner(store.conn)          # a lock left by a cycle that was killed is taken over below: its evidence
        token = acquire_lock(store.conn)
    except Exception as exc:        # a store that cannot be opened or brought up to date: no run log yet, so say so
        runlog.record_early_failure(exc, "open_store", trigger=trigger, db_path=db_path)
        raise
    if not token:
        store.close()
        return {"skipped": "another cycle is running"}
    # (H) the run's manifest and event log, the self-repair registry; each progress line is an event (scrubbed), and the
    # console still sees it
    rl = runlog.start_run("cycle", trigger=out["trigger"], db_path=db_path, conn=store.conn, host="server")
    out["run_id"] = rl.run_id           # the self-regulation knows each cycle by it (selfcheck.plan_next)
    reg = repair.registry_for(rl, conn=store.conn)
    log = rl.echo_to(log).log
    # the cycle's own day where the practice is, taken once: the weekly self-audit's check, its week, the Results figures and
    # the weekly summary all read it, so a cycle that crosses midnight never checks one week and says another
    day = sc.today_of()
    # (G) self-regulation: the last cycle's figures (and every cycle killed since) decide what this one spreads or sheds
    t_cycle = time.time()
    last = _meta_json_or_none(store.conn, LAST_KEY)
    plan = sc.plan_next(store.conn, last, mode="server", killed=_killed_since(rl, last, held))
    if plan.get("killed"):              # (H) the ones no cycle had counted yet: runs that keep stopping at one step raise an alert
        repair.note_killed_runs(reg, plan["killed"])
    out["plan"] = {k: plan[k] for k in ("level", "name", "skip", "overdue")}
    rl.set("self_regulation", plan)
    if plan["actions"]:
        out["self_regulation"] = plan["actions"]
        repair.note_pressure(reg, [{"action": a} for a in plan["actions"]], reading=plan["pressure"])

    def beat_log(*a) -> None:           # long downloads report progress; each report also proves the cycle is alive
        log(*a)
        try:
            heartbeat(store.conn, token)
        except Exception as exc:
            runlog.caught(exc, "heartbeat", level="warning")

    lg_box: list = []

    def ledger():                       # the posting ledger, opened once per cycle and only when a Production file comes
        if not lg_box:
            lg_box.append(ema_ledger.open_for_store(db_path))
        return lg_box[0]
    try:
        # (hosts-1) an analysis is owed from before this cycle may read anything until one is saved after it, or until the
        # cycle has seen that nothing it read needs one: a cycle stopped in between (a code bug, the memory limit, the
        # container stopped by a deploy) leaves the mark, and the next cycle analyses what was read, new files or not
        owed = analysis_owed(store.conn)
        if owed:
            out["analysis_owed"] = True
        else:
            owe_analysis(store.conn)
        read_from = input_position(store.conn)
        # uploads cut off part-way (their pieces and records, after a day) go at every cycle, not only when someone opens
        # the Upload page: a cut-off report can hold patient data and up to the upload cap
        swept = _ema_step(out, "uploads_sweep", sweep_uploads, db_path)
        if swept:
            out["uploads_swept"] = swept
        mig = _ema_step(out, "ema_migrate", ema_reports.migrate_misread, store, serverless=False, log=beat_log)
        if mig and not mig.get("skipped") and mig.get("candidates"):
            out["ema_migrate"] = {k: v for k, v in mig.items() if isinstance(v, int)}
        # uploads the Upload page handed to the intake folder: read first, in the order they arrived
        up_in = _ema_step(out, "intake", intake.process_ready, store, ledger=ledger, log=beat_log) or {}
        if up_in.get("pairs"):
            out["intake"] = {k: v for k, v in up_in.items() if k != "results"}
        # read uploads kept past their time go (never a held, waiting or live report's copy, nor each report's newest)
        kept = _ema_step(out, "intake_retain", intake.retain_done_server, store, log=beat_log) or {}
        if kept.get("removed"):
            out["intake_retain"] = kept
        new_files: list[str] = []
        refound: list[str] = []
        if sync:
            if dropbox_configured():
                # a Dropbox failure (a revoked token, an outage) must not stop TriZetto, the uploads, the analysis, the
                # backup or the faxes: it is noted, and shown as the cycle's error once the rest is done
                try:
                    from .dropbox_sync import DropboxClient
                    with rl.step("dropbox_sync"):
                        # (H) a network error on a read is tried again (remitwatch.repair); a refused token is not
                        client = repair.resilient(DropboxClient(), "dropbox", registry=reg, until=time.time() + 1800)
                        st = dropbox_sync(store, client=client, full=full, log=beat_log)
                    new_files = st.pop("new_files", [])
                    out["sync"] = st
                except Exception as exc:
                    runlog.caught(exc, "dropbox_sync")
                    new_files = list(getattr(exc, "new_files", None) or [])     # what it fetched before it failed
                    out["sync"] = {"error": f"{type(exc).__name__}: {str(exc)[:300]}"}
                    try:
                        store.conn.rollback()
                    except Exception as exc2:
                        runlog.caught(exc2, "dropbox_sync:rollback", level="warning")
                if "error" not in out["sync"]:
                    refound = _ema_step(out, "ema_refind", refind_reports, store, log=beat_log) or []
            else:
                out["sync"] = {"skipped": "Dropbox credentials are not configured"}
        if local:
            new_files += [os.path.join(dp, f) for dp, _d, fs in os.walk(local) for f in fs]
        new_files += [p for p in refound if p not in set(new_files)]
        # files fetched by an earlier cycle that the readers did not finish (that cycle stopped, or the read raised): the
        # position has moved past them, so they are offered from here, each counted first (dropbox_sync.take_pending)
        pend = _ema_step(out, "sync_pending", take_pending, store, log=beat_log) or {}
        have = set(new_files)
        new_files += [p for p in pend.get("paths") or [] if p not in have]
        ingested = {"remits": 0, "ema": 0, "claims_837": 0}
        heartbeat(store.conn, token)
        if new_files:
            ingested = ingest_new_files(store, new_files, log=log, ledger=ledger, via="mirror",
                                        origins={p: {"path": p} for p in new_files})
            ingested.pop("remit_stats", None)
            heartbeat(store.conn, token)
        retry = ingested.pop("retry", None) or []
        waiting_files = _ema_step(out, "sync_settle", settle_pending, store, new_files, retry)
        if waiting_files or pend.get("failing") or pend.get("gone"):
            out["sync_pending"] = {"waiting": waiting_files or 0, "failing": pend.get("failing", 0),
                                   "gone": pend.get("gone", 0)}
        from . import trizetto
        if trizetto.configured():         # the remittances straight from TriZetto's SFTP (remitwatch.trizetto)
            from .cloud import _ingest_batch
            dl = time.time() + 3000
            try:
                # (H) a whole pull is safe to repeat (files read are skipped); a refused sign-in, and anything the ingest
                # raises (repair.not_retried: a code bug), are raised at once
                with rl.step("trizetto"):
                    tz = repair.retry_call(trizetto.pull, store.conn,
                                           repair.not_retried(lambda items: _ingest_batch(store, items, beat_log)),
                                           deadline=dl, log=beat_log, target="trizetto", registry=reg, until=dl - 900)
            except Exception as exc:
                runlog.caught(exc, "trizetto")
                tz = {"error": str(exc)[:300]}
            out["trizetto"] = {k: v for k, v in tz.items() if k != "seen_changed"}
            for k in ("remits", "ema", "claims_837"):
                ingested[k] = ingested.get(k, 0) + (tz.get(k) or 0)
            heartbeat(store.conn, token)
        # files uploaded by hand (the Upload page, remitwatch.uploads): the same loader, in the same cycle
        from . import uploads
        try:
            import inspect
            takes_ledger = "ledger" in inspect.signature(uploads.ingest_queued).parameters
            with rl.step("uploads"):
                up = uploads.ingest_queued(store, log=beat_log, **({"ledger": ledger} if takes_ledger else {}))
        except Exception as exc:
            runlog.caught(exc, "uploads")
            up = {"error": f"{type(exc).__name__}: {str(exc)[:300]}"}
        if up.get("uploads") or up.get("error"):
            out["uploads"] = up
            for k in ("remits", "ema", "claims_837"):
                ingested[k] = ingested.get(k, 0) + (up.get(k) or 0)
            heartbeat(store.conn, token)
        # reports waiting to be read again (the switch, the ledger, the clean-up, a held file a person applied)
        rr = _ema_step(out, "ema_waiting", reread_waiting, store, ledger=ledger, log=beat_log) or {}
        if rr.get("read") or rr.get("gone"):
            out["ema_waiting"] = rr
        # (F3a's need) the 837 files read before the reader's current version, read again once (after the new files,
        # which the current reader reads): a claim that changed is analysed in this cycle
        heartbeat(store.conn, token)
        r837 = _ema_step(out, "reread_837", reread_837, store, deadline=time.time() + 1200, log=beat_log) or {}
        if r837:
            out["reread_837"] = r837
        out["ingest"] = ingested
        sc.mark(out, "ingest", t_cycle)
        changed = (ingested.get("remits", 0) + ingested.get("ema", 0) + ingested.get("claims_837", 0)) > 0
        changed = changed or bool(up_in.get("changed")) or bool(rr.get("applied")) or bool(r837.get("claims"))
        if not changed and input_position(store.conn) != read_from:
            # a reader stored input and its counts were lost (it failed after reading): the store says it read something
            changed = True
            out["read_unreported"] = True
        # a release that changed which copies of a remittance stand decides them again once, new files or not, and the
        # analysis follows
        if store.recheck_supersession():
            changed = True
        # the posting ledger's summaries, before detection reads them (cheap when nothing changed: retention, a catalog
        # check and a number compared)
        if lg_box or os.path.exists(ema_ledger.ledger_path(db_path)):
            r = _ema_step(out, "ema_refresh", ema_ledger.refresh, store, ledger(), log=beat_log)
            if r and (r.get("part_a") or r.get("part_b")):
                changed = True              # new EMA summaries: detection runs
                out["ema_refresh"] = {"part_a": bool(r.get("part_a")), "part_b": bool(r.get("part_b")), "seconds": r.get("seconds")}
            # the payers' answer times from every claim in the ledger (not only the kept lines, which leave out most claims
            # paid cleanly and run long), when the ledger changed since they were last read from it: detection reads them
            tat = _ema_step(out, "ema_turnaround", ledger_turnaround, store, ledger())
            if tat:
                out["ema_turnaround"] = tat
            if lg_box:
                _ema_step(out, "ema_copies", drop_kept_copies, store, lg_box[0], db_path, log=beat_log)
            # (G) the money checks every cycle: the ledger against the store's summaries, money conservation, EMA's A/R
            # against the postings, and money posted in a closed month that a newer export dropped. (H) Summaries that
            # no longer match the ledger are rebuilt from it once and checked again (repair.rebuild_if_failing)
            def ledger_check() -> dict:
                got = sc.check_ledger(store.conn, ledger())
                st = {c["id"]: c["status"] for c in got.get("checks") or []}
                return {"ok": st.get("ledger_store") != "fail", "checks": st, "gaps": got.get("gaps")}
            money = _ema_step(out, "selfcheck_money", repair.rebuild_if_failing, "ledger_summaries", ledger_check,
                              lambda: ema_ledger.refresh(store, ledger(), parts="AB", log=beat_log), registry=reg)
            if money:
                got = money.get("after") or money.get("before") or {}
                out["money_checks"] = got.get("checks")
                out["money_gaps"] = got.get("gaps")
                if money.get("rebuilt"):
                    out["ledger_rebuilt"] = {"ok": bool(money.get("ok"))}
                    changed = True          # the rebuilt summaries are analysed in this cycle
            heartbeat(store.conn, token)
        # (E) reopenings asked in the app, and archived bills new data arrived for, come back before detection
        from . import archive
        arc_sink = archive.sink_for(db_path=db_path)
        back = [_ema_step(out, "archive_requests", archive.process_requests, store.conn, sink=arc_sink, log=beat_log) or {},
                _ema_step(out, "archive_touched", archive.restore_touched, store.conn, sink=arc_sink, log=beat_log) or {}]
        if any(b.get("changed") for b in back):
            changed = True
            out["archive_back"] = {"asked": back[0].get("restored", 0), "new_data": back[1].get("restored", 0)}
        has_run = bool(store.conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='detection_runs'").fetchone()) and \
            bool(store.conn.execute("SELECT 1 FROM detection_runs LIMIT 1").fetchone())
        rules_changed = False
        people = False
        due = 0
        if has_run:
            from .detect import DETECT_VERSION
            # the newest run; of two that finished within the same second, the one written last
            last = store.conn.execute("SELECT version FROM detection_runs ORDER BY finished_at DESC, rowid DESC LIMIT 1").fetchone()
            rules_changed = bool(last) and last[0] != DETECT_VERSION     # a release that changed the rules re-analyses once
            # a status, hide or write-off policy a person set since the last run: the stored states catch up with it
            people = people_changed_since_detection(store.conn)
            if people:
                out["people_changed"] = True
            # items whose own day came since the last analysis's day, with no new file: a wait that ended is judged again (is its answer
            # late, or did the reports end before it?), and a held item near its last day is listed (remitwatch.silence)
            due = silence.came_due(store.conn, day)
            if due:
                out["days_came"] = due
        from . import insurer_map
        # (the last: a release that changed only how the insurer map is made. It is made from a finished analysis, so it asks for one)
        analyse = changed or force_detect or not has_run or rules_changed or people or due or owed \
            or insurer_map.stale(store.conn, plan["skip"], pressed=trigger == "button")
        if not analyse:
            analysis_paid(store.conn)   # nothing this cycle read needs an analysis, and no earlier one was owed
        store.close()
        if analyse:
            t_det = time.time()
            with rl.step("detect"):     # the detection run and the run log share one id
                # the analysis saved after everything this cycle and the stopped ones read: paid before the tables made from it,
                # or a cycle killed while it makes those would do the whole analysis again, and so would every cycle after it
                summary = run_detection(db_path, run_id=rl.run_id, skip_activity="activity" in plan["skip"], saved=analysis_paid)
            out["detect"] = {"findings": sum(summary.values())}
            sc.mark(out, "detect", t_det)
        store = Store(db_path)
        reg.conn = store.conn           # the registry writes to the store as it is now (the first connection is closed)
        heartbeat(store.conn, token)
        if "detect" in out and store.conn.execute("SELECT 1 FROM meta WHERE key=?", (ema_ledger.META_KEEP_DIRTY,)).fetchone() \
                and (lg_box or os.path.exists(ema_ledger.ledger_path(db_path))):
            # a bill came back from the cold archive (archive.restore): its EMA lines are read from the ledger again now
            # (detection never asks for this: the summaries keep every line, whatever it lists)
            r = _ema_step(out, "ema_refresh_after", ema_ledger.refresh, store, ledger(), log=beat_log)
            if r and r.get("part_a"):
                out["ema_refresh_after"] = {"seconds": r.get("seconds")}
            heartbeat(store.conn, token)
        # (E) retention after detection (the items' states are fresh), then this run's size and memory
        from . import runtime
        arc = _ema_step(out, "archive", archive.run, store.conn, sink=arc_sink, budget_state=sc.archive_budget_state(plan),
                        run_id=rl.run_id, mode="server", log=beat_log)
        if arc and (arc.get("bills") or (arc.get("ar") or {}).get("files") or arc.get("errors")):
            out["archive"] = {k: arc.get(k) for k in ("bills", "lines", "findings", "cutoff", "errors")}
        if arc:
            rl.set("archive", {k: arc.get(k) for k in ("bills", "claims", "lines", "findings", "files", "cutoff", "seconds")})
        _ema_step(out, "archive_measure", lambda: archive.record_run(
            store.conn, run_id=rl.run_id, result=arc,
            measured=archive.measure(store.conn, peak=archive.peak_mb(), mode="server", limit_mb=runtime.memory_mb())))
        heartbeat(store.conn, token)
        ran = []                        # the optional steps this cycle ran (an optional step's deferral ends once it has)
        if "detect" not in out and "activity" not in plan["skip"]:
            # detection rebuilds the provider tables itself; this covers an upgrade with no new files
            from . import activity
            if activity.stale(store.conn):
                with rl.step("activity"):
                    out["activity"] = activity.refresh(store, log=log)
                heartbeat(store.conn, token)
        if "activity" not in plan["skip"] and not insurer_map.put_off(store.conn):
            ran.append("activity")
        if "detect" in out:             # new items can be the visits of uploaded notes not matched yet
            try:
                matched = uploads.rematch(store.conn)
                if matched:
                    out["notes_matched"] = matched
            except Exception as exc:
                runlog.caught(exc, "notes_matched")
                out["notes_matched"] = {"error": f"{type(exc).__name__}: {str(exc)[:200]}"}
        # (G) the track record, money given up without a decision, what the app cannot see (in dollars), the weekly
        # self-audit, housekeeping; then what this cycle shed and ran
        today = day
        for step, fn in (("selfcheck_track", lambda: sc.track_record(store.conn, today=today)),
                         ("selfcheck_given_up", lambda: sc.given_up(store.conn, today=today)),
                         ("selfcheck_blind", lambda: sc.blindness(store.conn, today=today))):
            _ema_step(out, step, fn)
        if sc.audit_due(store.conn, today) and "audit" not in plan["skip"]:
            audit = _ema_step(out, "selfcheck_audit", sc.self_audit, store.conn, today=today)
            if audit and not audit.get("skipped"):
                out["self_audit"] = sc.audit_figures(audit)
                ran.append("audit")
        # every dollar on the remittances in one place (every_dollar): what no item holds and nothing explains, kept with the
        # week's figures; and the remittances that never came. Each is a step of its own that can never stop the cycle. The
        # pass takes under a minute on 300,000 services: put off with the self-audit under pressure
        from . import every_dollar_report, missing_remits
        if "audit" not in plan["skip"] and every_dollar_report.due(store.conn, today, "detect" in out):
            heartbeat(store.conn, token)
            with rl.step("every_dollar"):
                every = _ema_step(out, "every_dollar", every_dollar_report.refresh, store.conn, today=today, run_id=rl.run_id)
            if every:
                out["every_dollar"] = every_dollar_report.for_log(every)
                rl.set("every_dollar", out["every_dollar"])
            heartbeat(store.conn, token)
        never = _ema_step(out, "missing_remits", missing_remits.refresh, store.conn, today)
        if never and any(never.get(k) for k in ("payers", "empty", "weekends", "claim_files", "claim_times")):
            out["missing_remits"] = {"payers": len(never["payers"]), "claims": sum(p["claims"] for p in never["payers"]), "days": len(never["empty"]),
                                     "weekends": len(never["weekends"]), "claim_file_days": len(never["claim_files"]),
                                     "claims_in_no_file": sum(x["claims"] for x in (*never["claim_files"], *never["claim_times"]))}
        out["housekeeping"] = _ema_step(out, "housekeeping_error", sc.housekeeping, mode="server", db_path=db_path,
                                        conn=store.conn, archive_result=out.get("archive_compact"), uploads=False)
        store.conn.commit()
        # (R) the Results figures (money recovered through RemitWatch, the return, every list behind them), worked out after
        # the analysis and before the weekly report reads them; nothing is worked out when nothing they rest on changed
        # (results.data_rev). Before, only a person opening Results did (review rv2-11)
        from . import results
        with rl.step("results"):
            got = _ema_step(out, "results_error", results.refresh, store.conn, today=today, run_id=rl.run_id, host="server")
        if got and got.get("changed"):
            out["results"] = {k: got.get(k) for k in ("seconds", "items", "candidates")}
        from .runtime import practice_today
        with rl.step("alerts"):
            out["alerts"] = run_alerts(store.conn, run_id=rl.run_id, today=practice_today())   # deadlines close at midnight where the practice is
        out["notified"] = notify(store.conn, log=log) if email else {"sent": 0, "skipped": True}
        from .report import report_due
        # once per ISO week of the practice's day, the week the self-audit counts (report.report_due): this cycle audited
        # the week above when it was due, so its summary carries this week's money on the table
        due = report_due(_meta_get(store.conn, REPORT_KEY), _meta_get(store.conn, REPORT_DAY_KEY), day)
        # (G) a cycle under pressure leaves the weekly report for a calm one (never more than a week: plan_next); asked
        # for by hand, it goes out
        if report or (report is None and due and "report" not in plan["skip"]):
            from .report import build_report, email_report, save_report
            text = build_report(store, sync_stats=out.get("sync") if isinstance(out.get("sync"), dict) else None, ingest_stats=ingested,
                                today=day)
            out["report"] = save_report(build_report(store, sync_stats=out.get("sync") if isinstance(out.get("sync"), dict) else None,
                                                     ingest_stats=ingested, detail=True, today=day), report_dir)
            out["report_emailed"] = email_report(text) if email else False
            _meta_set(store.conn, REPORT_KEY, _now())
            _meta_set(store.conn, REPORT_DAY_KEY, day)
            ran.append("report")
        _ema_step(out, "selfcheck_did", sc.record_did, store.conn, {"shed": plan["skip"], "level": plan["level"], "ran": ran})
        if isinstance(out.get("sync"), dict) and out["sync"].get("error"):
            out["error"] = "Dropbox: " + out["sync"]["error"]          # the rest ran; the feed's failure still shows
        mark_store(db_path)             # notes, once, that the store holds the practice's remittances
        # (H) reports the readers held, the steps that went well (a killed run's count clears), old log rows
        _ema_step(out, "repair_sweep", repair.sweep_reports, store.conn, reg, rl.manifest["started_at"])
        repair.note_run_finished(reg, rl.manifest["steps"])
        _ema_step(out, "log_prune", runlog.prune_store, store.conn)
        _ema_step(out, "repair_prune", repair.prune, store.conn)
        if reg.dirty:
            reg.save()
        out["finished"] = _now()
        return out
    except Exception as exc:
        rl.fail(exc, "cycle")
        out["error"] = f"{type(exc).__name__}: {exc}"
        out["finished"] = _now()
        raise
    finally:
        for lg in lg_box:
            try:
                lg.close()
            except Exception as exc:
                runlog.caught(exc, "ledger_close", level="warning")
        try:
            store.conn.execute("SELECT 1")
        except Exception as exc:
            runlog.caught(exc, "store_reopen", level="warning")
            store = Store(db_path)
        try:        # the lock goes first and on its own, so a failure to write the summary can never leave it behind
            try:
                store.conn.rollback()
            except Exception as exc:
                runlog.caught(exc, "rollback", level="warning")
            release_lock(store.conn, token)
        finally:
            try:
                _meta_set(store.conn, LAST_KEY, out)
                store.conn.commit()
            except Exception as exc:
                runlog.caught(exc, "last_cycle", level="warning")
            try:
                rl.finish(conn=store.conn, out=out)
            except Exception as exc:        # noqa: BLE001  (the cycle's own summary is already in LAST_KEY)
                print(f"RemitWatch: the run's log could not be finished ({type(exc).__name__}).", file=sys.stderr, flush=True)
            store.close()


def _store_alert(db_path: str, why: str, log=print) -> None:
    """Mail the stop to the report address, at most once a day (the day is kept in the store's marker): every page that
    needs the store fails while it is missing, and the hourly run says why in the log."""
    from .store import _marker, _read_marker, _write_marker
    marker = _read_marker(db_path) or {}
    from .runtime import practice_today
    today = practice_today()        # once a day where the practice is: an evening's second stop is the same day
    if marker.get("alerted_on") == today:
        return
    try:
        from .report import email_report
        sent = email_report(f"RemitWatch stopped before changing anything.\n\n{why}\n\nThis message contains no patient information.",
                            subject="RemitWatch alert: the store is missing")
    except Exception as exc:        # a mail failure must never hide the stop itself
        log(f"store alert email failed: {type(exc).__name__}")
        return
    if sent and os.path.exists(_marker(db_path)):
        _write_marker(db_path, dict(marker, alerted_on=today))


def status(db_path: str) -> dict:
    """What the dashboard shows about the feed: is it configured, when it last ran, how current the data is."""
    from .store import store_problem
    why = store_problem(db_path)
    if why:             # opening the path would make a new empty store: say why the runs stop instead
        return {"dropbox_configured": dropbox_configured(), "webhook_ready": bool(os.environ.get("DROPBOX_APP_SECRET")),
                "interval_minutes": int(os.environ.get("REMITWATCH_SYNC_INTERVAL_MINUTES", "0") or 0),
                "scheduler_running": SCHEDULER.is_alive(), "next_run": SCHEDULER.next_run, "running": False, "running_since": None,
                "last_cycle": {"started": _now(), "finished": _now(), "trigger": "store check", "error": why}, "store_problem": why,
                "newest_payment_date": None, "days_behind": None, "last_file_ingested": None, "last_remit_ingested": None,
                "smtp_configured": bool(os.environ.get("SMTP_HOST") and os.environ.get("REPORT_TO")),
                "alert_webhook": bool(os.environ.get("ALERT_WEBHOOK_URL")), "note_review": bool(os.environ.get("ANTHROPIC_API_KEY"))}
    store = Store(db_path)
    c = store.conn
    try:
        last = _meta_get(c, LAST_KEY)
        lock = _meta_get(c, LOCK_KEY)
        newest = c.execute("SELECT MAX(payment_date) FROM transactions WHERE superseded=0").fetchone()[0]
        last_file = c.execute("SELECT MAX(ingested_at) FROM files").fetchone()[0]
        last_remit = c.execute("SELECT MAX(ingested_at) FROM files WHERE kind='835'").fetchone()[0]
        from .detect import feed_date
        from .runtime import practice_today
        today = practice_today()    # days behind count to the practice's day, as the stale-feed alert and the fax hold count
        feed = feed_date(c, today)  # how far the remittances reach for most payers: one stray newer file does not count
        behind = (datetime.fromisoformat(today).date() - datetime.fromisoformat(feed).date()).days if feed else None
        interval = int(os.environ.get("REMITWATCH_SYNC_INTERVAL_MINUTES", "0") or 0)
        return {
            "dropbox_configured": dropbox_configured(), "webhook_ready": bool(os.environ.get("DROPBOX_APP_SECRET")),
            "interval_minutes": interval, "scheduler_running": SCHEDULER.is_alive(), "next_run": SCHEDULER.next_run,
            "running": bool(lock), "running_since": json.loads(lock)["started"] if lock else None,
            "last_cycle": json.loads(last) if last else None, "last_sync": _meta_get(c, "sync:last_run"),
            "newest_payment_date": newest, "feed_date": feed, "days_behind": behind, "last_file_ingested": last_file, "last_remit_ingested": last_remit,
            "smtp_configured": bool(os.environ.get("SMTP_HOST") and os.environ.get("REPORT_TO")),
            "alert_webhook": bool(os.environ.get("ALERT_WEBHOOK_URL")), "note_review": bool(os.environ.get("ANTHROPIC_API_KEY")),
        }
    finally:
        store.close()


class Scheduler:
    """Background thread in the web process: runs a cycle every interval and whenever poked (webhook or the Sync now button)."""

    def __init__(self) -> None:
        self._thread: threading.Thread | None = None
        self._wake = threading.Event()
        self._stop = threading.Event()
        self.next_run: str | None = None
        self.db_path = ""
        self.interval = 0
        self._trigger = "schedule"
        self._children: dict[int, tuple[subprocess.Popen, float, str]] = {}   # running now: pid -> (process, started, store)
        self._guard = threading.Lock()

    def is_alive(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def argv(self, db_path: str) -> list[str]:
        """The command one cycle runs as, in its own process."""
        return [sys.executable, "-m", "remitwatch.cli", "--db", db_path, "cycle"]

    def start(self, db_path: str, interval_minutes: int) -> None:
        if self.is_alive() and not self._stop.is_set():
            return
        if self.is_alive():                 # a stop was requested and the old thread is still finishing
            self._thread.join(timeout=5)
        self.db_path, self.interval = db_path, interval_minutes
        self._stop.clear()
        self._wake.clear()
        self._thread = threading.Thread(target=self._loop, name="remitwatch-scheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """The server stops: no more cycles, and a cycle still running is ended (asked to stop, killed after
        STOP_WAIT_SECONDS). The container would end it anyway, and a cycle ended that way cannot release its lock: its
        locks are released here, so the next start's cycles are not refused for hours."""
        self._stop.set()
        self._wake.set()
        with self._guard:
            running = list(self._children.values())
        for proc, started, db_path in running:
            _end_child(proc)
            _release_child(db_path, proc.pid, started)
        if self._thread and self._thread.is_alive() and threading.current_thread() is not self._thread:
            self._thread.join(timeout=2)

    def poke(self, trigger: str = "webhook") -> None:
        """Ask for a cycle soon. Several pokes in a short time become one cycle."""
        self._trigger = trigger
        self._wake.set()

    def _loop(self) -> None:
        first = True
        while not self._stop.is_set():
            wait = (45 if first else self.interval * 60) if self.interval > 0 else None
            first = False
            self.next_run = (datetime.now(timezone.utc) + timedelta(seconds=wait)).isoformat(timespec="seconds") if wait else None
            poked = self._wake.wait(timeout=wait)
            if self._stop.is_set():
                break
            if poked:
                # let a batch of uploads finish; a stop request ends the wait at once
                if self._stop.wait(timeout=int(os.environ.get("REMITWATCH_WEBHOOK_DEBOUNCE_SECONDS", "45"))):
                    break
                self._wake.clear()
            trigger, self._trigger = (self._trigger if poked else "schedule"), "schedule"
            self.run_child(trigger)

    def run_child(self, trigger: str) -> int:
        env = dict(os.environ, REMITWATCH_TRIGGER=trigger)
        db_path, started = self.db_path, time.time()
        from . import runlog
        try:
            # stdout and stderr stay closed: the child's own run log has the detail, scrubbed (raw stderr could hold a cell)
            proc = subprocess.Popen(self.argv(db_path), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception as exc:
            runlog.record_early_failure(exc, "start_child", trigger=trigger, db_path=db_path)
            return -1
        with self._guard:
            self._children[proc.pid] = (proc, started, db_path)
        rc = -9
        try:
            rc = proc.wait(timeout=CHILD_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        finally:
            with self._guard:
                self._children.pop(proc.pid, None)
            # a child that ended without releasing its locks (killed: the time limit above, the system's memory limit, a
            # stop) left them behind: the cycle's, and the fax run's or the backup's when it was in one
            _release_child(db_path, proc.pid, started)
        if rc:
            runlog.note_child_exit(db_path, rc, trigger=trigger, started=started, stopped=self._stop.is_set())     # never raises; noted once
        return rc


def _end_child(proc: subprocess.Popen) -> None:
    try:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=STOP_WAIT_SECONDS)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=STOP_WAIT_SECONDS)
    except Exception as exc:
        from . import runlog
        runlog.caught(exc, "end_child", level="warning")


def _release_child(db_path: str, pid: int, started: float) -> None:
    try:
        if clear_lock_of_pid(db_path, pid, since=started):
            from . import repair
            repair.log_stale_locks([f"locks of process {pid}"], "pipeline.clear_lock_of_pid", db_path=db_path)
    except Exception as exc:        # a lock that cannot be removed now is removed at the next start, or goes stale
        from . import runlog
        runlog.caught(exc, "release_child", level="warning")


SCHEDULER = Scheduler()


DAILY_MINUTES = 24 * 60


def start_scheduler_from_env(db_path: str) -> bool:
    """The background cycles on a server: every REMITWATCH_SYNC_INTERVAL_MINUTES (60 is a good value), and at least once
    a day whenever a feed is set up (Dropbox or TriZetto) or the fax line is, as Vercel's daily scheduled calls do;
    Dropbox's webhook and the dashboard's Sync now add cycles in between. Each cycle also looks after the fax line
    (cli.cmd_cycle): its follow-ups, retries and the payers' faxes. First, the locks of runs that ended with the server's
    last container are removed (clear_locks_left_behind)."""
    from . import fax, trizetto
    try:
        gone = clear_locks_left_behind(db_path)
        if gone:
            print(f"RemitWatch: removed the lock of a run that ended with the server's last container ({', '.join(gone)}).",
                  file=sys.stderr, flush=True)
            from . import repair
            repair.log_stale_locks(gone, "pipeline.clear_locks_left_behind", db_path=db_path)
    except Exception as exc:     # never in the way of the server's start: a lock left behind still goes stale by itself
        print(f"RemitWatch: the run locks could not be checked at start ({type(exc).__name__}).", file=sys.stderr, flush=True)
    try:
        interval = int(os.environ.get("REMITWATCH_SYNC_INTERVAL_MINUTES", "0") or 0)
    except ValueError:
        interval = 0
    try:
        faxing = bool(fax.configured())
    except Exception:
        faxing = False
    feed = bool(os.environ.get("DROPBOX_APP_SECRET") or dropbox_configured() or trizetto.configured() or faxing)
    if interval <= 0 and not feed:
        return False
    SCHEDULER.start(db_path, interval if interval > 0 else DAILY_MINUTES)
    return True


def run_once_in_background(db_path: str, trigger: str = "button") -> None:
    """Sync now: use the scheduler when it is running, otherwise a one-off thread."""
    if SCHEDULER.is_alive():
        SCHEDULER.poke(trigger)
        return
    SCHEDULER.db_path = db_path
    threading.Thread(target=SCHEDULER.run_child, args=(trigger,), name="remitwatch-cycle", daemon=True).start()
