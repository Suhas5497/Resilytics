from __future__ import annotations

import argparse
import json

from app import models  # noqa: F401 - ensure model metadata registration
from app.database import engine
from app.migrations.runner import get_schema_status, run_migrations


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Resilytics schema migration CLI")
    subcommands = parser.add_subparsers(dest="command", required=True)

    subcommands.add_parser("migrate", help="Apply all pending schema migrations.")
    subcommands.add_parser("status", help="Print current database schema compatibility status.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "migrate":
        run_migrations(engine)
        print("[migrations] completed")
        return 0

    status = get_schema_status(engine)
    print(
        json.dumps(
            {
                "latest_code_version": status.latest_code_version,
                "latest_applied_version": status.latest_applied_version,
                "pending_versions": list(status.pending_versions),
                "unexpected_versions": list(status.unexpected_versions),
                "schema_history_present": status.schema_history_present,
                "compatible": status.compatible,
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
