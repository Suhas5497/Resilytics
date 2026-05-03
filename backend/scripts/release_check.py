from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
FRONTEND_ROOT = REPO_ROOT / "frontend"


def run_step(label: str, command: list[str], cwd: Path) -> None:
    print(f"\n==> {label}")
    result = subprocess.run(command, cwd=str(cwd), check=False)
    if result.returncode != 0:
        raise SystemExit(result.returncode)


def main() -> int:
    python = sys.executable
    npm_executable = shutil.which("npm.cmd") or shutil.which("npm") or "npm"

    run_step(
        "Schema compatibility",
        [
            python,
            "-c",
            (
                "from app.database import engine; "
                "from app.migrations.runner import require_schema_compatible; "
                "status = require_schema_compatible(engine); "
                "print({"
                "'compatible': status.compatible, "
                "'latest_applied_version': status.latest_applied_version, "
                "'latest_code_version': status.latest_code_version, "
                "'pending_versions': list(status.pending_versions), "
                "'schema_history_present': status.schema_history_present, "
                "'unexpected_versions': list(status.unexpected_versions)"
                "})"
            ),
        ],
        BACKEND_ROOT,
    )
    run_step("Backend test suite", [python, "-m", "pytest", "tests", "-q"], BACKEND_ROOT)
    run_step("Frontend lint", [npm_executable, "run", "lint"], FRONTEND_ROOT)
    run_step("Frontend build", [npm_executable, "run", "build"], FRONTEND_ROOT)

    print("\nRelease check completed successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
