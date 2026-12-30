"""Store immutable deterministic interpretations. Only the latest review can be approved."""

from uuid import UUID, uuid4

import sqlalchemy as sa
from fastapi import APIRouter, HTTPException
from pydantic import TypeAdapter

from apps.shop.cart import Build
from bugreplay.planning.catalog import CART_REMOVAL
from bugreplay.planning.drafts import bind_revision
from bugreplay.planning.intent import Decision, Review
from bugreplay.planning.parser import interpret
from bugreplay.storage.schema import approvals, reports, revisions

from .access import Owner
from .contracts import Approval, ApprovalInput, ReportInput, RevisionInput, Snapshot

router = APIRouter()
DECISIONS = TypeAdapter(Decision)


def _save(owner: Owner, report_id: UUID, number: int, body: ReportInput) -> Snapshot:
    try:
        base = interpret(body.report.encode(), tuple(body.answers))
    except ValueError:
        raise HTTPException(422, "invalid_report") from None
    decision = bind_revision(base, report_id.hex, number, body.first_add)
    revision_id = uuid4()
    owner.db.execute(
        revisions.insert().values(
            id=revision_id,
            project_id=owner.project_id,
            report_id=report_id,
            number=number,
            decision=decision.model_dump(mode="json"),
        )
    )
    return Snapshot(
        report_id=report_id,
        revision=number,
        decision=decision,
        plan_id=revision_id if isinstance(decision, Review) else None,
    )


@router.post("/projects/{project_id}/reports", status_code=201)
def submit(project_id: UUID, body: ReportInput, owner: Owner) -> Snapshot:
    if project_id != owner.project_id:
        raise HTTPException(404, "not_found")
    report_id = uuid4()
    owner.db.execute(reports.insert().values(id=report_id, project_id=project_id))
    return _save(owner, report_id, 1, body)


def _snapshot(owner: Owner, predicate: sa.ColumnElement[bool]) -> Snapshot:
    row = owner.db.execute(
        sa.select(
            revisions.c.id,
            revisions.c.report_id,
            revisions.c.number,
            sa.cast(revisions.c.decision, sa.Text).label("payload"),
        )
        .where(revisions.c.project_id == owner.project_id, predicate)
        .order_by(revisions.c.number.desc())
        .limit(1)
    ).one_or_none()
    if row is None:
        raise HTTPException(404, "not_found")
    # PostgreSQL stores arrays in JSONB. Validate with JSON semantics for strict tuple fields.
    decision = DECISIONS.validate_json(row.payload)
    return Snapshot(
        report_id=row.report_id,
        revision=row.number,
        decision=decision,
        plan_id=row.id if isinstance(decision, Review) else None,
    )


@router.get("/reports/{report_id}")
def latest(report_id: UUID, owner: Owner) -> Snapshot:
    return _snapshot(owner, revisions.c.report_id == report_id)


@router.post("/reports/{report_id}/revisions", status_code=201)
def revise(report_id: UUID, body: RevisionInput, owner: Owner) -> Snapshot:
    current = latest(report_id, owner)
    if current.revision != body.previous_revision:
        raise HTTPException(409, "stale_revision")
    return _save(owner, report_id, current.revision + 1, body)


@router.get("/plans/{plan_id}")
def plan(plan_id: UUID, owner: Owner) -> Snapshot:
    item = _snapshot(owner, revisions.c.id == plan_id)
    if item.plan_id is None:
        raise HTTPException(404, "not_found")
    return item


def require_current(owner: Owner, plan_id: UUID, digest: str) -> None:
    item = plan(plan_id, owner)
    review = item.decision
    if (
        not isinstance(review, Review)
        or review.approval_sha256 != digest
        or review.draft_id != item.report_id.hex
        or review.revision != item.revision
        or review.proposal.plan.digest != review.proposal.plan_sha256
        or review.proposal.policy != CART_REMOVAL
        or review.proposal.builds != tuple(build.value for build in Build)
        or latest(item.report_id, owner).plan_id != plan_id
    ):
        raise HTTPException(409, "stale_review")


@router.post("/plans/{plan_id}/approvals", status_code=201)
def approve(plan_id: UUID, body: ApprovalInput, owner: Owner) -> Approval:
    require_current(owner, plan_id, body.approval_sha256)
    identifier = owner.db.scalar(
        sa.select(approvals.c.id).where(
            approvals.c.project_id == owner.project_id,
            approvals.c.revision_id == plan_id,
        )
    )
    if identifier is None:
        identifier = uuid4()
        owner.db.execute(
            approvals.insert().values(
                id=identifier,
                project_id=owner.project_id,
                revision_id=plan_id,
                approval_sha256=body.approval_sha256,
            )
        )
    return Approval(id=identifier, plan_id=plan_id, approval_sha256=body.approval_sha256)
