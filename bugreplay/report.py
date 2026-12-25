"""Read-only local comparison with evidence links, rendered entirely from measured legs."""

import json
from dataclasses import asdict
from html import escape
from pathlib import Path
from string import Template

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
    path = f"{build}-{leg.quantity}"
    frames = "".join(
        f'<a href="{path}/{frame}"><img src="{path}/{frame}" '
        f'alt="Cart {frame[:-4]} removal"><span>{frame[:-4].title()} removal</span></a>'
        for frame in ("before.png", "after.png")
        if frame in leg.frames
    )
    steps = "".join(
        f'<li value="{item.step}">{escape(item.action)} <small>+{item.elapsed_ms} ms</small></li>'
        for item in leg.events
    )
    warnings = "".join(f"<p>{escape(warning)}</p>" for warning in leg.warnings)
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
    folder: Path, legs: dict[str, list[Leg]], started_at: str, plans: tuple[CartPlan, ...]
) -> None:
    expected = [(plan.quantity, plan.digest) for plan in plans]
    if any([(leg.quantity, leg.plan_digest) for leg in runs] != expected for runs in legs.values()):
        raise ValueError("Cannot compare evidence from different plan revisions.")
    data = {
        "schema_version": 2,
        "started_at": started_at,
        "rule": plans[0].rule,
        "plans": {plan.digest: plan.model_dump(mode="json") for plan in plans},
        "builds": {key: [asdict(leg) for leg in runs] for key, runs in legs.items()},
    }
    (folder / "evidence.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    headline, message = _finding(legs)
    panels = []
    for index, comparison in enumerate(zip(*legs.values(), strict=True)):
        quantity = comparison[0].quantity
        label = "Reported case" if index == 0 else "Quantity variation"
        title = "1 mouse" if quantity == 1 else f"{quantity} mice"
        rows = "".join(_row(build, leg) for build, leg in zip(legs, comparison, strict=True))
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
    (folder / "index.html").write_text(html, encoding="utf-8")
