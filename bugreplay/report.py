"""Read-only local comparison with evidence links, rendered entirely from measured legs."""

import json
from dataclasses import asdict
from html import escape
from pathlib import Path
from string import Template
from typing import Literal

from .browser import Leg
from .plan import CartPlan
from .verification import Check, Verdict


def _build_label(build: str) -> str:
    return {"partial": "Partial fix", "alternative": "Alternate fix"}.get(build, build.title())


def money(paise: int | None) -> str:
    if paise is None:
        return "—"
    whole, fraction = divmod(abs(paise), 100)
    sign = "-" if paise < 0 else ""
    return f"{sign}₹{whole:,}.{fraction:02}"


def _row(build: str, leg: Leg) -> str:
    decision = leg.assessment
    if decision is None:
        raise ValueError("The report requires a completed measurement.")
    amounts = [
        money(leg.before.subtotal_paise if leg.before else None),
        money(decision.expected_paise),
        money(leg.after.subtotal_paise if leg.after else None),
    ]
    claim = {
        Verdict.REPRODUCED: "Reproduced",
        Verdict.NOT_REPRODUCED: "Not reproduced",
        Verdict.INCONCLUSIVE: "Inconclusive",
        Verdict.EXECUTION_FAILED: "Execution failed",
        Verdict.CANCELLED: "Cancelled",
    }[decision.verdict]
    path = f"{escape(build)}-{leg.quantity}"
    labels = {
        "before.png": "Before removal",
        "after.png": "After removal",
        "failure.png": "At interruption",
    }
    frames = "".join(
        f'<a href="{path}/{frame}"><img src="{path}/{frame}" '
        f'alt="Cart · {label}"><span>{label}</span></a>'
        for frame, label in labels.items()
        if frame in leg.frames
    )
    steps = "".join(
        f'<li value="{item.step}">{escape(item.action)} <small>+{item.elapsed_ms} ms</small></li>'
        for item in leg.events
    )
    warnings = "".join(f"<p>{escape(warning)}</p>" for warning in leg.warnings)
    signals = leg.diagnostics
    responses = " · ".join(f"{escape(r.endpoint)} {r.status}" for r in signals.responses)
    if signals.responses_truncated:
        responses += " · …"
    diagnostics = (
        f"Console warnings {signals.console_warnings} · Console errors {signals.console_errors} "
        f"· Page errors {signals.page_errors}"
    )
    stopped = f"Stopped at step {leg.stopped_at_step}. " if leg.stopped_at_step else ""
    outcome = decision.check.value
    return f"""
    <details>
      <summary class="grid">
        <strong>{escape(_build_label(build))}</strong>
        <span class="num">{amounts[0]}</span>
        <span class="num">{amounts[1]}</span>
        <span class="num">{amounts[2]}</span>
        <span><b class="{outcome}">{outcome.title()}</b></span>
        <span class="claim">{claim}</span>
      </summary>
      <div class="proof">
        <strong>{stopped}{escape(decision.reason)}</strong>
        <p><small title="{escape(leg.plan_digest)}">Plan {escape(leg.plan_digest[:12])}</small>
           <small> · {leg.elapsed_ms} ms · {leg.frame_bytes:,} screenshot bytes</small></p>
        {warnings}
        <div class="frames">{frames}</div>
        <ol>{steps}</ol>
        <p class="diagnostics"><small>{diagnostics}<br>{responses}</small></p>
      </div>
    </details>"""


def _finding(legs: dict[str, list[Leg]]) -> tuple[str, str]:
    for build, measurements in legs.items():
        first, *variations = measurements
        if not first.assessment or first.assessment.check != Check.PASS:
            continue
        for leg in variations:
            result = leg.assessment
            if result and result.check == Check.FAIL and leg.after and result.expected_paise:
                delta = leg.after.subtotal_paise - result.expected_paise
                direction = "high" if delta > 0 else "low"
                return (
                    f"{_build_label(build)} passes with one mouse, fails with "
                    f"{'two' if leg.quantity == 2 else 'three'}.",
                    f"Removing the whole line leaves the subtotal {money(abs(delta))} too "
                    f"{direction}. Expected {money(result.expected_paise)}, "
                    f"observed {money(leg.after.subtotal_paise)}.",
                )
    return (
        "Cart removal comparison",
        "No confirmed pass-to-fail transition across quantities. Review the individual checks.",
    )


def _replace(path: Path, content: str) -> None:
    # A reader can open the last complete file while the next checkpoint is written.
    temporary = path.with_suffix(path.suffix + ".tmp")
    try:
        temporary.write_text(content, encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def write_report(
    folder: Path,
    legs: dict[str, list[Leg]],
    started_at: str,
    plans: tuple[CartPlan, ...],
    *,
    partial: Literal["running", "cancelled"] | None = None,
) -> None:
    expected = [(plan.quantity, plan.digest) for plan in plans]
    for runs in legs.values():
        required = expected[: len(runs)] if partial else expected
        if [(leg.quantity, leg.plan_digest) for leg in runs] != required:
            raise ValueError("Cannot compare evidence from different plan revisions.")
    recorded = sum(map(len, legs.values()))
    planned = len(plans) * len(legs)
    unverified = sum(
        leg.assessment is not None and leg.assessment.check == Check.UNVERIFIED
        for runs in legs.values()
        for leg in runs
    )
    status = partial or ("incomplete" if unverified else "complete")
    data = {
        "schema_version": 2,
        "status": status,
        "recorded_cases": recorded,
        "planned_cases": planned,
        "started_at": started_at,
        "rule": plans[0].rule,
        "plans": {plan.digest: plan.model_dump(mode="json") for plan in plans},
        "builds": {key: [asdict(leg) for leg in runs] for key, runs in legs.items()},
    }
    if status == "complete":
        headline, message = _finding(legs)
    else:
        headline = f"Comparison {status}"
        message = f"{recorded} of {planned} cases recorded. {unverified} unverified."
        if status == "running":
            message += " This is a checkpoint. Reload to see later results."
    panels = []
    for index, plan in enumerate(plans):
        quantity = plan.quantity
        label = "Reported case" if index == 0 else "Quantity variation"
        title = "1 mouse" if quantity == 1 else f"{quantity} mice"
        pending = "Not started" if status == "cancelled" else "Awaiting result"
        rows = "".join(
            _row(build, runs[index])
            if len(runs) > index
            else f'<div class="pending"><bdi>{escape(_build_label(build))}</bdi>{pending}</div>'
            for build, runs in legs.items()
        )
        panels.append(f"""
          <section>
            <h2>{title} <small>{label}</small></h2>
            <div class="table">
              <div class="grid head">
                <span>Build</span><span>Before</span><span>Expected</span>
                <span>Observed</span><span>Subtotal</span><span>Stale amount</span>
              </div>
              {rows}
            </div>
          </section>""")
    template = Template(Path(__file__).with_name("report.html").read_text(encoding="utf-8"))
    html = template.substitute(
        headline=escape(headline),
        message=escape(message),
        panels="".join(panels),
        date=escape(started_at[:10]),
    )
    _replace(folder / "evidence.json", json.dumps(data, indent=2))
    _replace(folder / "index.html", html)
