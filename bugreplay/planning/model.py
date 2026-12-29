"""Model suggestions are evidence candidates. Only trusted code builds the cart plan."""

from hashlib import sha256
from typing import Literal

from ..plan import CartPlan, Contract
from . import catalog, rules
from .intent import Decision, Fact, Review, Unsupported
from .local import CHECKSUM, MODEL, PROMPT_VERSION, SYSTEM
from .parser import decode_report, resolve
from .provider import Call, Ledger, Prediction, Provider, ProviderError, Status


class Blocked(Contract):
    status: Literal["planning_failed"] = "planning_failed"
    code: Status


class ModelReview(Contract):
    model: str = MODEL
    prompt_version: str = PROMPT_VERSION
    call: Call | None = None
    resume: str | None = None
    decision: Decision | Blocked


def _ticket(report: str, prediction: Prediction) -> str:
    # Stateless replay, not authentication. No report, prompt or raw model output in the token.
    data = "\0".join((CHECKSUM, PROMPT_VERSION, SYSTEM, report, prediction.model_dump_json()))
    return f"{prediction.action}.{prediction.outcome}.{sha256(data.encode()).hexdigest()}"


def _restore(report: str, token: str) -> Prediction:
    try:
        if len(token) > 120:
            raise ValueError
        action, outcome, _ = token.split(".")
        prediction = Prediction(action=action, outcome=outcome)
        if _ticket(report, prediction) == token:
            return prediction
    except ValueError:
        pass
    raise ValueError("The saved interpretation does not match this report or planner version.")


def _ground(
    proposal: str, observed: rules.Evidence, question: catalog.Clarification
) -> rules.Evidence:
    if not isinstance(observed, Fact):
        # No source span, or contradictory evidence. Never manufacture the missing fact.
        return observed
    if proposal == "missing":
        return question
    if proposal != observed.value:
        raise ProviderError(Status.CONFLICT)
    return Fact(field=observed.field, value=proposal, source="model", span=observed.span)


def _route(report: str, prediction: Prediction, token: str, answers: tuple[str, ...]) -> Decision:
    def action(text: str) -> rules.Evidence:
        observed = rules.action(text)
        if prediction.action == "other":
            return Unsupported(reason="The proposed action is outside this policy.")
        if observed == catalog.ACTION:
            # Additional phrases are eligible only when both the model and the text agree.
            phrase = rules.find(
                r"\b(?:tossed|took|taking|pulled) (?:the |my |an? )?(?:arc )?mouse out of\b", text
            )
            if phrase and not rules.find(
                r"\b(?:never|not|didn't|can't|couldn't)\b", text[: phrase.start()]
            ):
                observed = rules.reported("action", "remove_line", phrase)
        return _ground(prediction.action, observed, catalog.ACTION)

    def outcome(text: str) -> rules.Evidence:
        observed = rules.outcome(text)
        if observed == catalog.OUTCOME:
            phrase = rules.find(
                r"\b(?:subtotal|sub-total) (?:never|didn't|did not) (?:budge|move)d?\b", text
            )
            if phrase and not rules.find(r"\b(?:dropped|decreased|went down)\b", text):
                observed = rules.reported("outcome", "unchanged", phrase)
        return _ground(prediction.outcome, observed, catalog.OUTCOME)

    overrides = {rules.action: action, rules.outcome: outcome}
    detectors = tuple(overrides.get(d, d) for d in rules.DETECTORS)
    return resolve(report, answers, detectors, binding=token)


def plan_with_model(payload: bytes, provider: Provider, ledger: Ledger) -> ModelReview:
    report = decode_report(payload)
    text = report.replace("\u2019", "'")
    for screen in (rules.boundary, *rules.DETECTORS):
        decision = screen(text)
        if isinstance(decision, Unsupported):
            return ModelReview(decision=decision)

    previous = len(ledger.calls)
    try:
        prediction = ledger.request(provider, report)
        token = _ticket(report, prediction)
        decision = _route(report, prediction, token, ())
    except ProviderError as exc:
        call = ledger.calls[-1] if len(ledger.calls) > previous else None
        return ModelReview(decision=Blocked(code=exc.status), call=call)
    return ModelReview(
        decision=decision,
        call=ledger.calls[-1],
        resume=None if isinstance(decision, Unsupported) else token,
    )


def resume_review(payload: bytes, token: str, answers: tuple[str, ...]) -> ModelReview:
    report = decode_report(payload)
    prediction = _restore(report, token)
    try:
        decision = _route(report, prediction, token, answers)
    except ProviderError:
        raise ValueError("The proposed facts conflict with the report.") from None
    return ModelReview(decision=decision, resume=token)


def approve_model_review(
    payload: bytes, token: str, answers: tuple[str, ...], digest: str
) -> CartPlan:
    decision = resume_review(payload, token, answers).decision
    if not isinstance(decision, Review) or decision.approval_sha256 != digest:
        raise ValueError("Approval must match a complete, current model review.")
    return decision.proposal.plan
