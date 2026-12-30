"""Preview and validate cart plans, or run a built-in comparison in the local lab."""

import argparse
import json
import signal
import sys
from datetime import UTC, datetime
from pathlib import Path
from threading import Event
from uuid import uuid4

from playwright.sync_api import sync_playwright

from apps.shop.cart import Build
from apps.shop.server import live_shop

from .browser import Leg, measure
from .explanation import LocalAnalyst, analyse, explain
from .plan import MAX_PLAN_BYTES, CartPlan, parse_plan, removal_plan
from .planning.catalog import POLICIES, Clarification
from .planning.drafts import current_review
from .planning.intent import Decision, Review, Unsupported
from .planning.local import LocalModel
from .planning.model import (
    Blocked,
    ModelReview,
    plan_with_model,
    resume_review,
)
from .planning.parser import MAX_REPORT_BYTES, interpret
from .planning.provider import INPUT_LIMIT, OUTPUT_LIMIT, Ledger, Limits, Provider
from .replay import export_case
from .report import write_report
from .verification import Check


def run_panel(
    folder: Path,
    variation: int = 2,
    *,
    cancel: Event | None = None,
    analyst: Provider | None = None,
) -> bool:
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
    # The final deterministic report is on disk before any optional inference.
    if analyst is not None and complete:
        ledger = Ledger(Limits(calls=3, tokens=3 * (INPUT_LIMIT + OUTPUT_LIMIT)))
        analyses = {}
        for build, runs in legs.items():
            for plan, leg in zip(plans, runs, strict=True):
                if cancel.is_set():
                    return False
                analysis = analyse(explain(leg, plan), analyst, ledger)
                if analysis:
                    analyses[build, leg.quantity] = analysis
                    print(f"{build:12} qty={leg.quantity}  analysis {analysis.status.value}")
        write_report(folder, legs, started_at, plans, analyses=analyses)
    return complete


def _preview(decision: Decision) -> None:
    if isinstance(decision, Clarification):
        print(decision.question)
        print("Append one answer and repeat the same report.")
        for choice in decision.choices:
            print(f"  --answer {decision.field}={choice}")
    elif isinstance(decision, Unsupported):
        print(f"Unsupported. {decision.reason}")
    else:
        proposal = decision.proposal
        mode = "Local model" if proposal.mode == "local_model" else "Deterministic"
        print(f"{mode} review | Revision {decision.revision} | {proposal.policy.rule}")
        print(proposal.policy.trigger)
        print(proposal.policy.expected)
        print("Review the interpretation and assumptions")
        for fact in proposal.facts:
            print(f"  {fact.field} = {fact.value} ({fact.source})")
        for assumption in proposal.policy.assumptions:
            print(f"  - {assumption}")
        print(proposal.plan.model_dump_json(indent=2))
        print("Approval exports the regression and runs it on " + ", ".join(proposal.builds) + ".")
        print("Repeat the same report, draft and answers without setup edits to approve.")
        print(f"  --approve {decision.approval_sha256}")


def _model_preview(result: ModelReview, as_json: bool) -> None:
    if as_json:
        print(result.model_dump_json(indent=2))
    else:
        print(f"Local model | {result.model} | {result.prompt_version}")
        if result.call:
            call = result.call
            tokens = "unknown usage"
            if call.usage:
                tokens = (
                    f"{call.usage.input_tokens} input and {call.usage.output_tokens} output tokens"
                )
            print(f"{call.status.value} · {call.elapsed_ms} ms · {tokens}")
        if isinstance(result.decision, Blocked):
            print(f"Planning stopped ({result.decision.code.value}).")
            print("For the deterministic parser, repeat intake without the model options.")
        else:
            if result.resume:
                print("Use this option in place of --local-model on subsequent commands.")
                print(f"  --resume {result.resume}")
            _preview(result.decision)
    if isinstance(result.decision, Blocked):
        raise SystemExit(3)


def _export(folder: Path, plan: CartPlan, digest: str, review: Review | None = None) -> None:
    try:
        validated = export_case(folder, plan, approved_digest=digest, review=review)
    except OSError:
        raise SystemExit("Could not save the export. Check local storage.") from None
    if not validated:
        raise SystemExit("Export unvalidated. Inspect validation.json.")
    print("Validated on all four local builds. See validation.json beside the archive.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare local synthetic shopping carts.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("policies", help="List the supported local shop rules.")
    intake = commands.add_parser("intake", help="Read a redacted English report from stdin.")
    source = intake.add_mutually_exclusive_group()
    source.add_argument(
        "--local-model", action="store_true", help="Request one local CPU inference."
    )
    source.add_argument("--resume", metavar="TOKEN", help="Reuse a model interpretation offline.")
    intake.add_argument("--draft", metavar="NAME", help="Track local review revisions.")
    intake.add_argument(
        "--first-add", choices=("laptop", "mouse"), help="Edit a draft's setup order."
    )
    intake.add_argument(
        "--answer",
        action="append",
        default=[],
        metavar="FIELD=CHOICE",
        help="Resolve one question. Repeat earlier answers in order.",
    )
    mode = intake.add_mutually_exclusive_group()
    mode.add_argument("--json", action="store_true", help="Print the offline review as JSON.")
    mode.add_argument("--approve", metavar="SHA256", help="Approve this review and export it.")
    preview = commands.add_parser("plan", help="Print a built-in cart plan as JSON.")
    preview.add_argument("--quantity", type=int, choices=(1, 2, 3), default=1)
    validate = commands.add_parser("validate", help="Check a JSON plan without running it.")
    validate.add_argument("file", type=Path)
    compare = commands.add_parser("compare", help="Launch eight isolated local browser cases.")
    compare.add_argument("--variation", type=int, choices=(2, 3), default=2)
    compare.add_argument(
        "--local-analysis", action="store_true", help="Suggest checks from measured cart facts."
    )
    export = commands.add_parser("export", help="Preview or approve a standalone cart regression.")
    export.add_argument("--quantity", type=int, choices=(1, 2, 3), default=2)
    export.add_argument("--approve", metavar="SHA256", help="Confirm the displayed plan digest.")
    args = parser.parse_args()
    if args.command == "policies":
        print(json.dumps([policy.model_dump(mode="json") for policy in POLICIES], indent=2))
        return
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
    if args.command == "intake":
        try:
            if sys.stdin.isatty():
                print("Enter one redacted report and press Enter.", file=sys.stderr)
                payload = sys.stdin.buffer.readline(MAX_REPORT_BYTES + 1)
            else:
                payload = sys.stdin.buffer.read(MAX_REPORT_BYTES + 1)
            answers = tuple(args.answer)
            model = None
            if args.local_model:
                if args.approve is not None or answers:
                    parser.error(
                        "Use --resume with answers or approval to avoid another model call."
                    )
                model = plan_with_model(payload, LocalModel(), Ledger())
            elif args.resume is not None:
                model = resume_review(payload, args.resume, answers)
            if model and isinstance(model.decision, Blocked):
                _model_preview(model, args.json)
                return
            decision = current_review(
                model.decision if model else interpret(payload, answers),
                draft=args.draft,
                first=args.first_add,
                approval=args.approve,
            )
            if args.approve is not None:
                if not isinstance(decision, Review):
                    parser.error("A complete review is required.")
                plan = decision.proposal.plan
                _export(folder, plan, decision.proposal.plan_sha256, decision)
            elif model:
                _model_preview(model.model_copy(update={"decision": decision}), args.json)
            elif args.json:
                print(decision.model_dump_json(indent=2))
            else:
                _preview(decision)
        except ValueError as exc:
            parser.error(str(exc))
        return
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
            _export(folder, plan, args.approve)
        except ValueError as exc:
            parser.error(str(exc))
        return
    cancel = Event()
    previous = signal.signal(signal.SIGINT, lambda *_: cancel.set())
    try:
        complete = run_panel(
            folder,
            args.variation,
            cancel=cancel,
            analyst=LocalAnalyst() if args.local_analysis else None,
        )
    finally:
        signal.signal(signal.SIGINT, previous)
    if cancel.is_set():
        print("Comparison cancelled. Partial results saved.")
        raise SystemExit(130)
    if not complete:
        raise SystemExit("Incomplete comparison. Inspect the evidence.")


if __name__ == "__main__":
    main()
