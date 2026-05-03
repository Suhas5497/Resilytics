#!/usr/bin/env python3
from __future__ import annotations

import subprocess
import sys
import os
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def run_step(name: str, cmd: list[str]) -> int:
    print(f"[quality-gate] {name}: {' '.join(cmd)}")
    env = os.environ.copy()
    existing_path = env.get("PYTHONPATH", "")
    path_prefix = str(ROOT)
    env["PYTHONPATH"] = f"{path_prefix}{os.pathsep}{existing_path}" if existing_path else path_prefix
    result = subprocess.run(cmd, cwd=str(ROOT.parent), check=False, env=env)
    if result.returncode != 0:
        print(f"[quality-gate] FAILED: {name}")
    else:
        print(f"[quality-gate] OK: {name}")
    return int(result.returncode)


def main() -> int:
    failures = 0
    failures += run_step(
        "compileall",
        [sys.executable, "-m", "compileall", "backend/app", "backend/scripts", "backend/tests"],
    )
    failures += run_step(
        "validate_backend",
        [sys.executable, "backend/scripts/validate_backend.py"],
    )
    failures += run_step(
        "pytest",
        [sys.executable, "-m", "pytest", "backend/tests", "-q"],
    )
    if failures != 0:
        print("[quality-gate] FAILED")
        return 1
    print("[quality-gate] PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
