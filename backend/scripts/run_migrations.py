from __future__ import annotations

from app.migrations.cli import main


if __name__ == "__main__":
    raise SystemExit(main(["migrate"]))
