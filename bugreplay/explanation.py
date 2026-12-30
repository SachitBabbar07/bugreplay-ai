"""Explain a completed cart observation without giving a provider access to the runner."""

import json
from dataclasses import dataclass
from typing import Literal

from .browser import Leg
from .plan import CartPlan, Contract
from .planning.local import MODEL, LocalModel
from .planning.provider import Call, Ledger, Provider, ProviderError, Status
from .verification import Check


def money(paise: int | None) -> str:
    if paise is None:
        return "—"
    whole, fraction = divmod(abs(paise), 100)
    sign = "-" if paise < 0 else ""
    return f"{sign}₹{whole:,}.{fraction:02}"


@dataclass(frozen=True)
class Evidence:
    id: str
    detail: str
    step: int | None = None
    frame: str | None = None
    sources: tuple[str, ...] = ()


@dataclass(frozen=True)
class Explanation:
    summary: str
    evidence: tuple[Evidence, ...]
    pattern: Literal["unchanged", "one_unit", "other"] | None = None


def explain(leg: Leg, plan: CartPlan) -> Explanation:
    """Use only recorded steps, cart snapshots and the verifier's existing assessment."""
    decision = leg.assessment
    if decision is None or leg.plan_digest != plan.digest or leg.quantity != plan.quantity:
        raise ValueError("A matching plan and completed assessment are required.")
    steps = {event.step: event for event in leg.events}
    facts = []

    def record(
        key: str,
        detail: str,
        number: int | None = None,
        frame: str = "",
        *,
        sources: tuple[str, ...] = (),
    ) -> None:
        facts.append(
            Evidence(
                key,
                detail,
                number if number in steps else None,
                frame if frame in leg.frames else None,
                sources,
            )
        )

    before, after = leg.before, leg.after
    end = len(plan.steps)
    if before:
        record(
            "before", f"Starting subtotal {money(before.subtotal_paise)}.", end - 3, "before.png"
        )
    removal = steps.get(end - 2)
    if removal and removal.http_status is not None:
        record("remove", f"Removal returned HTTP {removal.http_status}.", end - 2)
    if after:
        record("after", f"Displayed subtotal {money(after.subtotal_paise)}.", end - 1, "after.png")
    expected = decision.expected_paise
    if decision.check == Check.UNVERIFIED or not before or not after or expected is None:
        where = f" at step {leg.stopped_at_step}" if leg.stopped_at_step else ""
        record("gap", f"Subtotal check unverified{where}.", frame="failure.png")
        return Explanation(decision.reason, tuple(facts))

    retained = after.lines[0]
    delta = after.subtotal_paise - expected
    difference = "The displayed amount matches."
    if delta:
        direction = "high" if delta > 0 else "low"
        difference = f"The displayed amount is {money(abs(delta))} too {direction}."
    record(
        "expected",
        f"Only the laptop remains at {money(retained.unit_paise)}. {difference}",
        end,
        sources=("after",),
    )
    mouse = next(line for line in before.lines if line.sku == "mouse")
    removed = mouse.quantity * mouse.unit_paise
    decrease = before.subtotal_paise - after.subtotal_paise
    count = "1 mouse" if mouse.quantity == 1 else f"{mouse.quantity} mice"
    movement = "The subtotal stayed the same."
    if decrease:
        verb = "fell" if decrease > 0 else "rose"
        movement = f"The subtotal {verb} by {money(abs(decrease))}."
    record(
        "change",
        f"Removing {count} at {money(mouse.unit_paise)} each should reduce the subtotal "
        f"by {money(removed)}. {movement}",
        sources=("before", "after"),
    )
    pattern = None
    if decision.check == Check.FAIL:
        if decrease == 0:
            pattern = "unchanged"
        elif mouse.quantity > 1 and decrease == mouse.unit_paise:
            pattern = "one_unit"
        else:
            pattern = "other"
    return Explanation(decision.reason, tuple(facts), pattern)


Area = Literal["refresh", "quantity", "calculation"]
Reference = Literal["change", "expected"]


class Suggestion(Contract):
    primary: Area
    evidence: Reference
    alternative: Area
    alternative_evidence: Reference


class LocalAnalyst(LocalModel):
    schema = Suggestion
    system = (
        "Suggest two different checks for a cart discrepancy. Cite each evidence ID. "
        "For unchanged, inspect refresh using change. For one_unit, inspect quantity "
        "using change. For a mismatch with the remaining sum, inspect calculation "
        "using expected. Choose a different alternative. Respond with JSON.\n"
        'Example for unchanged: {"primary":"refresh","evidence":"change",'
        '"alternative":"calculation","alternative_evidence":"expected"}\n'
        'Example for one_unit: {"primary":"quantity","evidence":"change",'
        '"alternative":"calculation","alternative_evidence":"expected"}'
    )

    def data(self, report: str) -> str:
        return report


class Hypothesis(Contract):
    area: Area
    evidence_id: Reference
    possibility: str
    check: str


class Analysis(Contract):
    status: Status
    call: Call | None
    model: str = MODEL
    prompt_version: str = "cart-explanation-v1"
    hypotheses: tuple[Hypothesis, ...] = ()
    limitation: str = (
        "Support is indirect. The browser recorded displayed values. "
        "Service response bodies and internal state were unavailable."
    )


_CHECKS = {
    "refresh": Hypothesis(
        area="refresh",
        evidence_id="change",
        possibility="The subtotal display may have retained its previous value.",
        check="Inspect the render input after removal. A stale input would point upstream.",
    ),
    "quantity": Hypothesis(
        area="quantity",
        evidence_id="change",
        possibility="The update may subtract one unit price for the whole line.",
        check="Trace the deduction with three units. A full line deduction rules this out.",
    ),
    "calculation": Hypothesis(
        area="calculation",
        evidence_id="expected",
        possibility="The cart service may have supplied an incorrect remaining sum.",
        check="Compare the service subtotal with the retained row. A match rules this out.",
    ),
}


def analyse(explanation: Explanation, provider: Provider, ledger: Ledger) -> Analysis | None:
    """Allow only supported, cited checks. Never forward prose or accept a verdict."""
    if explanation.pattern not in ("unchanged", "one_unit"):
        return None
    facts = {fact.id: fact.detail for fact in explanation.evidence}
    payload = json.dumps({"pattern": explanation.pattern, "facts": facts}, ensure_ascii=False)
    previous = len(ledger.calls)
    try:
        choice = ledger.structured(provider, payload, Suggestion)
    except ProviderError as exc:
        call = ledger.calls[-1] if len(ledger.calls) > previous else None
        return Analysis(status=exc.status, call=call)
    call = ledger.calls[-1]
    allowed = {"calculation"}
    if explanation.pattern == "unchanged":
        allowed.add("refresh")
    elif explanation.pattern == "one_unit":
        allowed.add("quantity")
    primary, alternative = _CHECKS[choice.primary], _CHECKS[choice.alternative]
    if (
        primary == alternative
        or not {primary.area, alternative.area} <= allowed
        or primary.evidence_id != choice.evidence
        or alternative.evidence_id != choice.alternative_evidence
        or not {choice.evidence, choice.alternative_evidence} <= facts.keys()
    ):
        return Analysis(status=Status.CONFLICT, call=call)
    return Analysis(status=Status.RECEIVED, call=call, hypotheses=(primary, alternative))
