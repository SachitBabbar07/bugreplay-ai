"""Preview and validate cart plans, or run a built-in comparison in the local lab."""

import argparse
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from playwright.sync_api import sync_playwright

from apps.shop.cart import Build
from apps.shop.server import live_shop

from .browser import Leg, measure
from .plan import MAX_PLAN_BYTES, parse_plan, removal_plan
from .report import write_report
from .verification import Check


def run_panel(folder: Path) -> bool:
    started_at = datetime.now(UTC).isoformat()
    folder.mkdir(parents=True, exist_ok=False)
    legs: dict[str, list[Leg]] = {}
    complete = True
    with sync_playwright() as playwright:
        for build in Build:
            legs[build.value] = []
            with live_shop(build) as origin:
                for quantity in (1, 2):
                    leg = measure(playwright, origin, quantity, folder / f"{build}-{quantity}")
                    legs[build.value].append(leg)
                    decision = leg.assessment
                    if decision is None:
                        raise RuntimeError("The runner did not return a decision.")
                    if decision.check == Check.UNVERIFIED:
                        complete = False
                    print(
                        f"{build.value:12} qty={quantity}  {decision.check.value:10} "
                        f"{decision.verdict.value:18} {decision.reason}",
                        flush=True,
                    )
    write_report(folder, legs, started_at)
    return complete


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare local synthetic shopping carts.")
    commands = parser.add_subparsers(dest="command", required=True)
    preview = commands.add_parser("plan", help="Print a built-in cart plan as JSON.")
    preview.add_argument("--quantity", type=int, choices=(1, 2, 3), default=1)
    validate = commands.add_parser("validate", help="Check a JSON plan without running it.")
    validate.add_argument("file", type=Path)
    commands.add_parser("compare", help="Launch eight isolated local browser cases.")
    args = parser.parse_args()
    if args.command == "plan":
        print(removal_plan(args.quantity).model_dump_json(indent=2))
        return
    if args.command == "validate":
        try:
            with args.file.open("rb") as stream:
                plan = parse_plan(stream.read(MAX_PLAN_BYTES + 1))
        except OSError:
            parser.error("Could not read the plan file.")
        except ValueError as exc:
            parser.error(str(exc))
        print(f"Valid {plan.rule} ({len(plan.steps)} steps) SHA-256 {plan.digest}")
        return
    folder = Path("artifacts") / uuid4().hex
    complete = run_panel(folder)
    print(f"Report: {(folder / 'index.html').resolve()}")
    if not complete:
        raise SystemExit("Incomplete comparison. Inspect the evidence.")


if __name__ == "__main__":
    main()
