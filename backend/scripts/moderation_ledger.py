"""Offline moderation ledger export and restore utility."""

import argparse
import os
from pathlib import Path

from backend.app.db.session import SessionLocal
from backend.app.services.moderation_ledger import (
    export_takedown_ledger,
    replay_takedown_ledger,
)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["export", "replay"])
    parser.add_argument("file", type=Path)
    args = parser.parse_args()

    os.umask(0o077)

    with SessionLocal() as db:
        if args.action == "export":
            with args.file.open("x", encoding="utf-8") as stream:
                count = export_takedown_ledger(db, stream)
                os.fsync(stream.fileno())
        else:
            with args.file.open("r", encoding="utf-8") as stream:
                count = replay_takedown_ledger(db, stream)

    print(f"{args.action}: {count} events")


if __name__ == "__main__":
    main()
