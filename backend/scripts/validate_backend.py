#!/usr/bin/env python3
import argparse
import compileall
import importlib
import json
import os
import pkgutil
import sys
from pathlib import Path
from typing import List, Tuple
from urllib import error, request


ROOT = Path(__file__).resolve().parents[1]
APP_DIR = ROOT / "app"


def run_compile_check() -> bool:
    ok = compileall.compile_dir(str(APP_DIR), quiet=1)
    if ok:
        print("[OK] compileall")
        return True
    print("[FAIL] compileall")
    return False


def run_import_check() -> Tuple[bool, List[Tuple[str, str]]]:
    # Keep import checks self-contained when shell env is not fully configured.
    os.environ.setdefault("DATABASE_URL", "sqlite:///./validation.db")
    os.environ.setdefault("JWT_SECRET_KEY", "validation_only_secret")
    os.environ.setdefault("INTERNAL_API_KEY", "validation_only_key")

    sys.path.insert(0, str(ROOT))
    failures: List[Tuple[str, str]] = []
    for module in pkgutil.walk_packages([str(APP_DIR)], prefix="app."):
        name = module.name
        try:
            importlib.import_module(name)
        except Exception as exc:  # noqa: BLE001
            failures.append((name, f"{type(exc).__name__}: {exc}"))

    if failures:
        print(f"[FAIL] import sweep ({len(failures)} failures)")
        for name, message in failures:
            print(f"  - {name}: {message}")
        return False, failures

    print("[OK] import sweep")
    return True, failures


def _request_status(url: str, method: str = "GET", headers: dict | None = None, data: bytes | None = None) -> int:
    req = request.Request(url=url, method=method, headers=headers or {}, data=data)
    try:
        with request.urlopen(req, timeout=10) as resp:
            return int(resp.status)
    except error.HTTPError as exc:
        return int(exc.code)


def run_http_smoke(base_url: str) -> bool:
    checks = [
        ("GET /", _request_status(f"{base_url}/", "GET"), {200}),
        ("GET /openapi.json", _request_status(f"{base_url}/openapi.json", "GET"), {200}),
        (
            "GET /api/v1/kpi/snapshot (unauth)",
            _request_status(f"{base_url}/api/v1/kpi/snapshot", "GET"),
            {401},
        ),
        (
            "POST /api/v1/auth/login-json (invalid creds)",
            _request_status(
                f"{base_url}/api/v1/auth/login-json",
                "POST",
                headers={"Content-Type": "application/json"},
                data=json.dumps({"email": "none@example.com", "password": "wrong"}).encode("utf-8"),
            ),
            {401},
        ),
        (
            "GET /api/v1/kpi/kpi/snapshot (legacy unauth)",
            _request_status(f"{base_url}/api/v1/kpi/kpi/snapshot", "GET"),
            {401},
        ),
    ]

    ok = True
    for label, status_code, expected in checks:
        if status_code in expected:
            print(f"[OK] {label}: {status_code}")
        else:
            ok = False
            print(f"[FAIL] {label}: got {status_code}, expected {sorted(expected)}")
    return ok


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate backend integrity and runtime smoke behavior.")
    parser.add_argument(
        "--base-url",
        default=None,
        help="Optional base URL for live HTTP smoke checks (e.g. http://localhost:8001).",
    )
    args = parser.parse_args()

    checks_ok = True
    checks_ok &= run_compile_check()

    imports_ok, _ = run_import_check()
    checks_ok &= imports_ok

    if args.base_url:
        checks_ok &= run_http_smoke(args.base_url.rstrip("/"))

    if checks_ok:
        print("Validation passed.")
        return 0

    print("Validation failed.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
