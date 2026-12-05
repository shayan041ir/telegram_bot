"""Consistent local backup of the configured database. Run before database.py."""

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.engine import make_url

from config import settings


def backup_dir():
    u = make_url(settings.database_url)
    identity = (
        str(Path(u.database).resolve())
        if u.get_backend_name() == "sqlite"
        else f"{u.host}:{u.port or 3306}/{u.database}"
    )
    return (
        Path(os.getenv("FILMSHOP_BACKUP_DIR", "backups"))
        / hashlib.sha256(identity.encode()).hexdigest()[:16]
    )


def last_backup():
    try:
        folder = backup_dir()
        manifest = json.loads((folder / "latest.json").read_text(encoding="utf-8"))
        if (folder / manifest["name"]).is_file():
            return manifest["time"]
    except (OSError, ValueError, KeyError):
        pass
    return "هنوز نسخهٔ پشتیبان ثبت نشده است"


def backup():
    u = make_url(settings.database_url)
    directory = backup_dir()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    time = datetime.now(timezone.utc)
    sqlite = u.get_backend_name() == "sqlite"
    name = time.strftime("%Y%m%dT%H%M%S%fZ") + (".sqlite3" if sqlite else ".sql")
    tmp = directory / (name + ".partial")
    try:
        if sqlite:
            src = sqlite3.connect(
                Path(u.database).resolve().as_uri() + "?mode=ro", uri=True
            )
            dst = sqlite3.connect(tmp)
            try:
                src.backup(dst)
                if dst.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                    raise RuntimeError("SQLite backup integrity check failed")
            finally:
                dst.close()
                src.close()
        else:
            tool = shutil.which("mysqldump")
            if not tool:
                raise RuntimeError(
                    "پوشهٔ bin مربوط به MySQL در Laragon را به PATH اضافه کنید."
                )
            cmd = [
                tool,
                "--no-defaults",
                "--single-transaction",
                "--quick",
                "--no-tablespaces",
                "--host",
                u.host or "localhost",
                "--port",
                str(u.port or 3306),
                "--user",
                u.username or "",
                "--result-file",
                str(tmp),
                u.database,
            ]
            subprocess.run(
                cmd, env={**os.environ, "MYSQL_PWD": u.password or ""}, check=True
            )
        if not tmp.stat().st_size:
            raise RuntimeError("پشتیبان خالی است.")
        tmp.chmod(0o600)
        tmp.replace(directory / name)
        manifest = directory / (name + ".json.tmp")
        manifest.write_text(
            json.dumps({"name": name, "time": time.strftime("%Y-%m-%d %H:%M UTC")}),
            encoding="utf-8",
        )
        manifest.replace(directory / "latest.json")
        return directory / name
    finally:
        tmp.unlink(missing_ok=True)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--upgrade",
        action="store_true",
        help="Run database migrations after a successful backup",
    )
    args = parser.parse_args()
    print(backup())
    if args.upgrade:
        import asyncio

        from database import engine, init_db

        async def upgrade():
            try:
                await init_db()
            finally:
                await engine.dispose()

        asyncio.run(upgrade())
