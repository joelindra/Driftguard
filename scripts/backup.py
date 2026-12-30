import argparse
import os
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Consistent online SQLite backup; never overwrites a destination.")
    parser.add_argument("--source", default=os.getenv("DRIFTGUARD_DB", str(ROOT / "data" / "driftguard.sqlite3")))
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    source, target = Path(args.source).resolve(), Path(args.output).resolve()
    if not source.is_file():
        parser.error("Source database does not exist")
    if target.exists() or source == target:
        parser.error("Destination already exists; choose a new backup filename")
    target.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as live:
        with sqlite3.connect(target) as backup:
            live.backup(backup)
            if backup.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise RuntimeError("Backup failed integrity check")
    print(f"Verified backup: {target}")
