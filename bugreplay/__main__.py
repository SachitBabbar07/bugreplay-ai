"""Preview and validate cart plans, or run a built-in comparison in the local lab."""

import argparse
import signal
from datetime import UTC, datetime
from pathlib import Path
from threading import Event
from uuid import uuid4

from playwright.sync_api import sync_playwright

from apps.shop.cart import Build
from apps.shop.server import live_shop

from .browser import Leg, measure
from .plan import MAX_PLAN_BYTES, parse_plan, removal_plan
from .replay import export_case
from .report import write_report
from .verification import Check


def run_panel(folder: Path, variation: int = 2, *, cancel: Event | None = None) -> bool:
    if variation not in (2, 3):
        raise ValueError("Compare one mouse with two or three.")
    plans = (removal_plan(1), removal_plan(variation))
    started_at = datetime.now(UTC).isoformat()
    folder.mkdir(parents=True, exist_ok=False)
    if cancel is None:
        cancel = Event()
    legs: dict[str, list[Leg]] = {build.value: [] for build in Build}
    complete = True
    write_report(folder, legs, started_at, plans, partial="running")
    print(f"Report: {(folder / 'index.html').resolve()}", flush=True)
    with sync_playwright() as playwright:
        for build in Build:
            if cancel.is_set():
                break
            with live_shop(build) as binding:
                for plan in plans:
                    if cancel.is_set():
                        break
                    quantity = plan.quantity
                    leg = measure(
                        playwright, binding, plan, folder / f"{build}-{quantity}", cancel=cancel
                    )
                    decision = leg.assessment
                    if decision is None:
                        raise RuntimeError("The runner did not return a decision.")
                    legs[build.value].append(leg)
                    write_report(folder, legs, started_at, plans, partial="running")
                    if decision.check == Check.UNVERIFIED:
                        complete = False
                    print(
                        f"{build.value:12} qty={quantity}  {decision.check.value:10} "
                        f"{decision.verdict.value:18} {decision.reason}",
                        flush=True,
                    )
    if cancel.is_set():
        write_report(folder, legs, started_at, plans, partial="cancelled")
        return False
    write_report(folder, legs, started_at, plans)
    return complete


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare local synthetic shopping carts.")
    commands = parser.add_subparsers(dest="command", required=True)
    preview = commands.add_parser("plan", help="Print a built-in cart plan as JSON.")
    preview.add_argument("--quantity", type=int, choices=(1, 2, 3), default=1)
    validate = commands.add_parser("validate", help="Check a JSON plan without running it.")
    validate.add_argument("file", type=Path)
    compare = commands.add_parser("compare", help="Launch eight isolated local browser cases.")
    compare.add_argument("--variation", type=int, choices=(2, 3), default=2)
    export = commands.add_parser("export", help="Preview or approve a standalone cart regression.")
    export.add_argument("--quantity", type=int, choices=(1, 2, 3), default=2)
    export.add_argument("--approve", metavar="SHA256", help="Confirm the displayed plan digest.")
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
    if args.command == "export":
        plan = removal_plan(args.quantity)
        if args.approve is None:
            print(plan.model_dump_json(indent=2))
            print("Review this plan before running it against the four synthetic builds.")
            print(
                f"uv run --frozen python -m bugreplay export "
                f"--quantity {plan.quantity} --approve {plan.digest}"
            )
            return
        try:
            validated = export_case(folder, plan, approved_digest=args.approve)
        except ValueError as exc:
            parser.error(str(exc))
        except OSError:
            raise SystemExit("Could not save the export. Check local storage.") from None
        if not validated:
            raise SystemExit("Export unvalidated. Inspect validation.json.")
        print("Validated on all four local builds. See validation.json beside the archive.")
        return
    cancel = Event()
    previous = signal.signal(signal.SIGINT, lambda *_: cancel.set())
    try:
        complete = run_panel(folder, args.variation, cancel=cancel)
    finally:
        signal.signal(signal.SIGINT, previous)
    if cancel.is_set():
        print("Comparison cancelled. Partial results saved.")
        raise SystemExit(130)
    if not complete:
        raise SystemExit("Incomplete comparison. Inspect the evidence.")


if __name__ == "__main__":
    main()
