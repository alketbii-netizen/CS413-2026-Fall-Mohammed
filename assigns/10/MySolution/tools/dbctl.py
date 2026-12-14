"""Database administration: init, check, backup, restore.

Run from assigns/10/ (uses STUDIO_DB or MySolution/data/studio.db):
    python MySolution/tools/dbctl.py init
    python MySolution/tools/dbctl.py check
    python MySolution/tools/dbctl.py backup  backups/studio-YYYYMMDD.db
    python MySolution/tools/dbctl.py restore backups/studio-YYYYMMDD.db   (service stopped)

Backups use SQLite's online backup API (safe while the service runs), then
the copy's sessions and CSRF contexts are deleted and the copy is
integrity-checked. Restore validates the backup BEFORE touching live data.
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server.storage.db import connect, db_path, integrity_ok  # noqa: E402
from server.storage.migrations import LATEST, migrate  # noqa: E402


def cmd_init(live: Path) -> int:
    live.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(live)
    v = migrate(conn)
    conn.close()
    print(f"schema at version {v}: {live}")
    return 0


def check_file(path: Path) -> tuple[bool, list[str]]:
    if not path.exists():
        return False, ["file does not exist"]
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        ok, problems = integrity_ok(conn)
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "schema_version" not in tables:
            return False, problems + ["missing schema_version table"]
        v = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0]
        if v is None or v > LATEST:
            problems.append(f"unsupported schema version {v}")
        conn.close()
        return (not problems), problems
    except sqlite3.DatabaseError as e:
        return False, [f"not a valid database: {e}"]


def cmd_check(live: Path) -> int:
    ok, problems = check_file(live)
    print("integrity: ok" if ok else "integrity: FAILED\n  " + "\n  ".join(problems))
    return 0 if ok else 1


def cmd_backup(live: Path, dest: Path) -> int:
    dest = dest.resolve()
    if dest == live.resolve():
        print("refusing to back up onto the live database file"); return 2
    if dest.exists():
        print(f"refusing to overwrite existing file {dest}"); return 2
    dest.parent.mkdir(parents=True, exist_ok=True)
    src = connect(live)
    out = sqlite3.connect(str(dest))
    src.backup(out)                       # consistent online snapshot
    src.close()
    # Never ship usable session or CSRF state in a backup.
    out.execute("DELETE FROM sessions")
    out.execute("DELETE FROM csrf_contexts")
    out.commit()
    out.execute("VACUUM")                 # drop freed pages that held the deleted rows
    out.close()
    try:
        os.chmod(dest, 0o600)             # verifiers inside: owner-only access
    except OSError:
        pass
    ok, problems = check_file(dest)
    print(f"backup written to {dest}: " + ("verified" if ok else "FAILED " + "; ".join(problems)))
    return 0 if ok else 1


def cmd_restore(live: Path, src: Path) -> int:
    ok, problems = check_file(src)
    if not ok:
        print("restore aborted, backup is not valid:\n  " + "\n  ".join(problems)); return 1
    live.parent.mkdir(parents=True, exist_ok=True)
    s = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
    d = connect(live)
    s.backup(d)                           # atomic page copy into the live file
    s.close()
    d.execute("DELETE FROM sessions")     # restored data never revives sessions
    d.execute("DELETE FROM csrf_contexts")
    migrate(d)
    d.close()
    ok, problems = check_file(live)
    print("restore complete, integrity ok" if ok else "restore FAILED: " + "; ".join(problems))
    return 0 if ok else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", type=Path, default=None, help="database file (default: STUDIO_DB or data/studio.db)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init"); sub.add_parser("check")
    sub.add_parser("backup").add_argument("dest", type=Path)
    sub.add_parser("restore").add_argument("src", type=Path)
    a = ap.parse_args(argv)
    live = a.db or db_path()
    if a.cmd == "init": return cmd_init(live)
    if a.cmd == "check": return cmd_check(live)
    if a.cmd == "backup": return cmd_backup(live, a.dest)
    return cmd_restore(live, a.src)


if __name__ == "__main__":
    sys.exit(main())
