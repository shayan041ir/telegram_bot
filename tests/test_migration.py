"""Upgrade an actual v1 schema, then reopen it in a second Python process."""

import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class Upgrade(unittest.TestCase):
    def test_existing_database(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "old.db"
            with sqlite3.connect(path) as old:
                old.executescript(
                    (root / "tests/legacy.sql").read_text(encoding="utf-8")
                )
            env = dict(
                os.environ,
                DATABASE_URL=f"sqlite+aiosqlite:///{path}",
                BOT_TOKEN="123:offline",
                ADMIN_IDS="987",
                LEGACY_COIN_TOMAN="0",
            )

            def run():
                return subprocess.run(
                    [sys.executable, "database.py"],
                    cwd=root,
                    env=env,
                    capture_output=True,
                    text=True,
                )

            self.assertNotEqual(run().returncode, 0)
            with sqlite3.connect(path) as db:
                self.assertEqual(
                    db.execute("SELECT price_coins FROM products").fetchone()[0], 30
                )
            env["LEGACY_COIN_TOMAN"] = "1250"
            for _ in range(2):
                result = run()
                self.assertEqual(result.returncode, 0, result.stderr)
            with sqlite3.connect(path) as db:
                self.assertEqual(
                    db.execute("SELECT balance FROM wallets").fetchone(), (62500,)
                )
                self.assertEqual(
                    db.execute("SELECT price_toman,link FROM products").fetchone(),
                    (37500, ""),
                )
                self.assertEqual(
                    db.execute("SELECT title,price,links FROM orders").fetchone(),
                    ("purchased title", 37500, "https://t.me/+first"),
                )
                self.assertEqual(
                    db.execute("SELECT SUM(delta) FROM wallet_transactions").fetchone(),
                    (62500,),
                )
                self.assertEqual(
                    db.execute(
                        "SELECT toman,credit,status FROM payment_requests"
                    ).fetchone(),
                    (100000, 100000, "review"),
                )
                self.assertEqual(
                    db.execute("SELECT count(*) FROM payment_receipts").fetchone(), (1,)
                )
                self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
