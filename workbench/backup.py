"""Take a consistent SQLite snapshot for local disaster recovery."""

import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from harbor.db import connect, database_path


def backup(folder):
    if not database_path().is_file():
        raise SystemExit("No database found. Run Harbor first.")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    dest = folder / datetime.now().strftime("harbor-%Y%m%d-%H%M%S-%f.sqlite3")
    dest.touch(mode=0o600, exist_ok=False)
    with connect() as src:
        dst = sqlite3.connect(dest)
        try:
            src.backup(dst)
            dst.execute("DELETE FROM sessions")
            dst.commit()
            dst.execute("VACUUM")
            if dst.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise RuntimeError("Backup validation failed")
        finally:
            dst.close()
    return dest


if __name__ == "__main__":
    if os.name == "posix":
        os.umask(0o077)
    print(backup(Path(sys.argv[1]) if len(sys.argv) > 1 else database_path().parent / "backups"))
