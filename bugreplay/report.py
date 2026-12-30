"""Read-only local comparison with evidence links, rendered entirely from measured legs."""

import json
from dataclasses import asdict
from html import escape
from pathlib import Path
from string import Template
from typing import Literal

from .artifacts import write_checkpoint
from .browser import Leg
from .explanation import Analysis, Explanation, explain, money
from .plan import CartPlan
from .verification import Check, Verdict


def _build_label(build: str) -> str:
    return {"partial": "Partial fix", "alternative": "Alternate fix"}.get(build, build.title())


def _observations(path: str, explanation: Explanation) -> str:
    items = []
    for fact in explanation.evidence:
        links = []
        if fact.step is not None:
            links.append(f'<a href="#{path}-step-{fact.step}">Step {fact.step}</a>')
        if fact.frame:
            links.append(f'<a href="{path}/{escape(fact.frame)}">Frame</a>')
        links.extend(f'<a href="#{path}-{key}">{key.title()}</a>' for key in fact.sources)
        items.append(
            f'<div id="{path}-{fact.id}"><dt>{fact.id.title()}</dt>'
            f"<dd>{escape(fact.detail)} <small>{' · '.join(links)}</small></dd></div>"
        )
    return '<dl class="observations">' + "".join(items) + "</dl>"


def _hypotheses(path: str, analysis: Analysis | None) -> str:
    if analysis is None:
        return ""
    if not analysis.hypotheses:
        return f"<p>Optional analysis unavailable ({escape(analysis.status.value)}).</p>"
    items = "".join(
        f"<p><strong>{label}</strong><br>{escape(item.possibility)} "
        f'<a href="#{path}-{item.evidence_id}">See {item.evidence_id}</a><br>'
        f"{escape(item.check)}</p>"
        for label, item in zip(("Hypothesis", "Alternative"), analysis.hypotheses, strict=True)
    )
    return (
        "<aside><strong>Checks suggested by the local model</strong>"
        f"<p>{escape(analysis.limitation)}</p>"
        f"{items}</aside>"
    )


def _row(build: str, leg: Leg, explanation: Explanation, analysis: Analysis | None) -> str:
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
        f'<li id="{path}-step-{item.step}" value="{item.step}">'
        f"{escape(item.action)} <small>+{item.elapsed_ms} ms</small></li>"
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
        <strong>{stopped}{escape(explanation.summary)}</strong>
        <p><small title="{escape(leg.plan_digest)}">Plan {escape(leg.plan_digest[:12])}</small>
           <small> · {leg.elapsed_ms} ms · {leg.frame_bytes:,} screenshot bytes</small></p>
        {warnings}
        {_observations(path, explanation)}
        {_hypotheses(path, analysis)}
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


def write_report(
    folder: Path,
    legs: dict[str, list[Leg]],
    started_at: str,
    plans: tuple[CartPlan, ...],
    *,
    partial: Literal["running", "cancelled"] | None = None,
    analyses: dict[tuple[str, int], Analysis] | None = None,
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
    analyses = analyses or {}
    explanations = {
        (build, leg.quantity): explain(leg, plans[index])
        for build, runs in legs.items()
        for index, leg in enumerate(runs)
    }

    def record(build: str, leg: Leg) -> dict:
        key = (build, leg.quantity)
        analysis = analyses.get(key)
        return {
            **asdict(leg),
            "explanation": asdict(explanations[key]),
            "analysis": analysis.model_dump(mode="json") if analysis else None,
        }

    data = {
        "schema_version": 2,
        "status": status,
        "recorded_cases": recorded,
        "planned_cases": planned,
        "started_at": started_at,
        "rule": plans[0].rule,
        "plans": {plan.digest: plan.model_dump(mode="json") for plan in plans},
        "builds": {key: [record(key, leg) for leg in runs] for key, runs in legs.items()},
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
            _row(build, runs[index], explanations[build, quantity], analyses.get((build, quantity)))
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
    write_checkpoint(folder / "evidence.json", json.dumps(data, indent=2))
    write_checkpoint(folder / "index.html", html)
