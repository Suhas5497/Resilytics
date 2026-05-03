from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.database import SessionLocal
from app.services.onboarding.demo_state_service import DemoStateError, DemoStateService
from sqlalchemy.exc import OperationalError


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Prepare or reset tenant-scoped demo states for Resilytics."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("list-companies", help="List available companies for demo prep.")

    reset_parser = subparsers.add_parser(
        "reset-demo-tenant",
        help="Reset one tenant back to a clean onboarding state.",
    )
    reset_parser.add_argument("--company-id", type=int, required=True)
    reset_parser.add_argument("--yes", action="store_true", help="Skip interactive confirmation.")

    prepare_parser = subparsers.add_parser(
        "prepare-demo-state",
        help="Prepare a tenant for a specific demo scenario.",
    )
    prepare_parser.add_argument("--company-id", type=int, required=True)
    prepare_parser.add_argument(
        "--preset",
        choices=[
            DemoStateService.PRESET_ZERO_DATA,
            DemoStateService.PRESET_SAMPLE_DATA,
            DemoStateService.PRESET_LIVE_DATA,
        ],
        required=True,
    )
    prepare_parser.add_argument(
        "--file",
        type=str,
        help="Local dataset path for the live-data preset.",
    )
    prepare_parser.add_argument(
        "--user-id",
        type=int,
        help="Optional user to attribute seeded uploads/sample loads to.",
    )
    prepare_parser.add_argument("--yes", action="store_true", help="Skip interactive confirmation.")
    return parser


def _confirm_or_exit(*, company_name: str, preset: str, assume_yes: bool) -> None:
    if assume_yes:
        return
    print(
        f"You are about to reset tenant '{company_name}' and prepare preset '{preset}'. Type RESET to continue:",
        flush=True,
    )
    response = input().strip()
    if response != "RESET":
        raise SystemExit("Aborted. No demo state changes were applied.")


def _print_json(payload: object) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, default=str))


def main() -> None:
    parser = _build_parser()
    args = parser.parse_args()

    session = SessionLocal()
    try:
        service = DemoStateService(session)

        if args.command == "list-companies":
            _print_json({"companies": service.list_companies()})
            return

        company = service._require_company(args.company_id)  # noqa: SLF001

        if args.command == "reset-demo-tenant":
            _confirm_or_exit(
                company_name=company.name,
                preset=DemoStateService.PRESET_ZERO_DATA,
                assume_yes=bool(args.yes),
            )
            _print_json(service.reset_tenant(company_id=args.company_id))
            return

        if args.command == "prepare-demo-state":
            _confirm_or_exit(
                company_name=company.name,
                preset=args.preset,
                assume_yes=bool(args.yes),
            )
            file_path = Path(args.file).expanduser() if args.file else None
            _print_json(
                service.prepare_preset(
                    company_id=args.company_id,
                    preset=args.preset,
                    user_id=args.user_id,
                    dataset_path=file_path,
                )
            )
            return

        raise SystemExit(f"Unsupported command: {args.command}")
    except DemoStateError as exc:
        raise SystemExit(str(exc)) from exc
    except OperationalError as exc:
        raise SystemExit(
            "Database connection failed. Start Postgres first, then rerun the demo-state command."
        ) from exc
    finally:
        session.close()


if __name__ == "__main__":
    main()
