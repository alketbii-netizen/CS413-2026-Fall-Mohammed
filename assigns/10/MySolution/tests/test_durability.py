"""Area 10: restart, crash during a transaction, integrity check, backup and restore."""
import os
import sqlite3
import subprocess
import sys
import textwrap
from pathlib import Path

from tests.helpers import API, ApiCase

ROOT = Path(__file__).resolve().parents[1]
DBCTL = [sys.executable, str(ROOT / "tools" / "dbctl.py")]


class TestDurability(ApiCase):
    def restart(self):
        self.app.config["DB"].close()
        self.app = self.make_app()
        c = self.app.test_client()
        r = self.login(c, "alice")
        self.assertEqual(r.status_code, 200)
        return c

    def test_data_survives_restart(self):
        p = self.program("keep", "1 + 2")
        coll = self.case(self.case(self.collection("tests"), "a"), "b")
        c = self.restart()
        self.assertEqual(c.get(API + f"/programs/{p['id']}").get_json()["program"], p)
        self.assertEqual(c.get(API + f"/collections/{coll['id']}").get_json()["collection"], coll)

    def test_crash_inside_transaction_leaves_prior_state(self):
        coll = self.case(self.case(self.collection("tests"), "a"), "b")
        self.app.config["DB"].close()
        # Simulate a process killed mid-mutation: delete the case rows and bump the
        # revision inside an open transaction, then os._exit before COMMIT.
        script = textwrap.dedent(f"""
            import os, sys
            sys.path.insert(0, {str(ROOT)!r})
            from server.storage.db import Database
            db = Database({self.db_path!r})
            db.conn.execute("BEGIN IMMEDIATE")
            db.conn.execute("DELETE FROM cases WHERE collection_id = ?", ({coll['id']!r},))
            db.conn.execute("UPDATE collections SET revision = 99 WHERE id = ?", ({coll['id']!r},))
            os._exit(9)
        """)
        proc = subprocess.run([sys.executable, "-c", script])
        self.assertEqual(proc.returncode, 9)
        r = subprocess.run(DBCTL + ["--db", self.db_path, "check"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)
        c = self.restart()
        self.assertEqual(c.get(API + f"/collections/{coll['id']}").get_json()["collection"], coll)

    def test_backup_restore_roundtrip(self):
        p = self.program("before-backup")
        sid = self.session_cookie(self.c)
        backup = os.path.join(self.tmp, "backups", "b1.db")
        r = subprocess.run(DBCTL + ["--db", self.db_path, "backup", backup], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertNotEqual(os.path.realpath(backup), os.path.realpath(self.db_path))
        b = sqlite3.connect(backup)
        self.assertEqual(b.execute("SELECT COUNT(*) FROM sessions").fetchone()[0], 0)
        self.assertEqual(b.execute("SELECT COUNT(*) FROM csrf_contexts").fetchone()[0], 0)
        self.assertEqual(b.execute("SELECT name FROM programs").fetchall(), [("before-backup",)])
        b.close()
        raw = Path(backup).read_bytes()
        self.assertNotIn(sid.encode(), raw)
        # change live data, then restore the backup
        self.ok(self.req("DELETE", f"/programs/{p['id']}", rev=1), 204)
        self.app.config["DB"].close()
        r = subprocess.run(DBCTL + ["--db", self.db_path, "restore", backup], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)
        c = self.restart()
        self.assertEqual(c.get(API + f"/programs/{p['id']}").get_json()["program"]["name"], "before-backup")
        old = self.app.test_client()
        old.set_cookie("studio_session", sid)
        self.assertEqual(old.get(API + "/auth/me").status_code, 401)   # restore never revives sessions

    def test_restore_rejects_corrupt_backup(self):
        self.program("live")
        bad = os.path.join(self.tmp, "corrupt.db")
        Path(bad).write_bytes(b"SQLite format 3\x00" + os.urandom(4096))
        self.app.config["DB"].close()
        r = subprocess.run(DBCTL + ["--db", self.db_path, "restore", bad], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("aborted", r.stdout)
        c = self.restart()
        self.assertEqual(len(c.get(API + "/programs").get_json()["items"]), 1)   # live data untouched

    def test_backup_refuses_live_file(self):
        r = subprocess.run(DBCTL + ["--db", self.db_path, "backup", self.db_path], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
