"""Resolve bounded input and one closed-choice answer at a time, entirely offline."""

from collections.abc import Callable

from ..plan import CartPlan, removal_plan
from . import rules
from .catalog import CART_REMOVAL, Clarification
from .intent import Decision, Fact, Review, Unsupported, review

MAX_REPORT_BYTES = 4096
MAX_ANSWERS = len(rules.DETECTORS)


def decode_report(payload: bytes) -> str:
    if len(payload) > MAX_REPORT_BYTES:
        raise ValueError(f"Report exceeds {MAX_REPORT_BYTES} bytes.")
    try:
        text = payload.decode("utf-8-sig").rstrip("\r\n")
    except UnicodeDecodeError:
        raise ValueError("The report must be UTF-8.") from None
    if not text.strip() or any(not ch.isprintable() and ch not in "\r\n\t" for ch in text):
        raise ValueError("Provide a non-empty plain-text report.")
    return text


def _resolve(question: Clarification, token: str) -> Fact:
    field, _, value = token.partition("=")
    if field != question.field or value not in question.choices:
        raise ValueError(f"Choose a listed answer for the current {question.field} question.")
    return Fact(field=question.field, value=value, source="answer")


def interpret(payload: bytes, answers: tuple[str, ...] = ()) -> Decision:
    report = decode_report(payload)
    return resolve(report, answers, rules.DETECTORS)


def resolve(
    report: str,
    answers: tuple[str, ...],
    detectors: tuple[Callable[[str], rules.Evidence], ...],
    *,
    binding: str | None = None,
) -> Decision:
    """Both modes resolve the same slots, catalog, questions and typed plan."""
    if len(answers) > MAX_ANSWERS or any(type(a) is not str or len(a) > 40 for a in answers):
        raise ValueError("Invalid clarification answers.")
    # The one-for-one apostrophe substitution preserves character offsets.
    text = report.replace("\u2019", "'")
    refusal = rules.boundary(text)
    if refusal:
        return refusal

    facts = []
    cursor = 0
    for detect in detectors:
        result = detect(text)
        if isinstance(result, Clarification):
            if cursor == len(answers):
                return result
            result = _resolve(result, answers[cursor])
            cursor += 1
        if isinstance(result, Unsupported):
            return result
        if not CART_REMOVAL.accepts(result.field, result.value):
            return Unsupported(reason="This case falls outside the whole-line subtotal policy.")
        facts.append(result)
    if cursor != len(answers):
        raise ValueError("An answer was supplied for a question that was not asked.")

    slots = {fact.field: fact.value for fact in facts}
    plan = removal_plan(int(slots["quantity"]))
    return review(report, CART_REMOVAL, tuple(facts), plan, binding=binding)


def approved_plan(payload: bytes, answers: tuple[str, ...], approval: str) -> CartPlan:
    """Recompute the proposal. A supplied preview or bare plan digest grants no approval."""
    decision = interpret(payload, answers)
    if not isinstance(decision, Review) or decision.approval_sha256 != approval:
        raise ValueError("Approval must match a complete, current report review.")
    return decision.proposal.plan
