"""Closed review state for the offline planner. No raw report text is returned."""

from hashlib import sha256
from typing import Literal

from apps.shop.cart import Build

from ..plan import CartPlan, Contract
from .catalog import Clarification, FieldName, Policy


class Fact(Contract):
    field: FieldName
    value: str
    source: Literal["report", "answer", "default", "model"]
    span: tuple[int, int] | None = None


class Unsupported(Contract):
    status: Literal["unsupported"] = "unsupported"
    reason: str


class Proposal(Contract):
    mode: Literal["deterministic", "local_model"] = "deterministic"
    operation: Literal["export_and_validate"] = "export_and_validate"
    builds: tuple[str, ...] = tuple(build.value for build in Build)
    policy: Policy
    facts: tuple[Fact, ...]
    plan: CartPlan
    plan_sha256: str


class Review(Contract):
    status: Literal["review_required"] = "review_required"
    revision: int = 1
    draft_id: str | None = None
    proposal: Proposal
    approval_sha256: str


Decision = Review | Clarification | Unsupported


def review(
    report: str,
    policy: Policy,
    facts: tuple[Fact, ...],
    plan: CartPlan,
    *,
    binding: str | None = None,
) -> Review:
    if plan.rule != policy.rule:
        raise ValueError("The plan and policy do not agree.")
    proposal = Proposal(
        mode="local_model" if binding else "deterministic",
        policy=policy,
        facts=facts,
        plan=plan,
        plan_sha256=plan.digest,
    )
    # Bind the confirmation to this wording, resolved facts, policy, scope and typed steps.
    digest = sha256(b"bugreplay-intake-v1\0")
    digest.update(sha256(report.encode()).digest())
    digest.update(proposal.model_dump_json().encode())
    if binding:
        digest.update(binding.encode())
    return Review(proposal=proposal, approval_sha256=digest.hexdigest())
