"""One atomic dispatch creates an owned experiment, its job and the first cursor."""

from typing import Annotated
from uuid import UUID, uuid4

import sqlalchemy as sa
from fastapi import APIRouter, Header, HTTPException

from bugreplay.storage.schema import approvals, events, experiments, jobs

from .access import Owner
from .contracts import DispatchInput, Experiment
from .reviews import require_current

router = APIRouter()
Key = Annotated[str, Header(alias="Idempotency-Key", pattern=r"^[A-Za-z0-9_-]{8,96}$")]


def _owned(owner: Owner):
    cursor = (
        sa.select(sa.func.max(events.c.sequence))
        .where(
            events.c.project_id == owner.project_id,
            events.c.experiment_id == experiments.c.id,
        )
        .scalar_subquery()
    )
    return sa.select(
        experiments.c.id,
        experiments.c.project_id,
        experiments.c.approval_id,
        experiments.c.state,
        experiments.c.created_at,
        cursor.label("event_cursor"),
    ).where(experiments.c.project_id == owner.project_id)


@router.get("/experiments")
def history(owner: Owner) -> list[Experiment]:
    query = _owned(owner).order_by(experiments.c.created_at.desc(), experiments.c.id.desc())
    return [Experiment.model_validate(row) for row in owner.db.execute(query.limit(25)).mappings()]


@router.get("/experiments/{experiment_id}")
def snapshot(experiment_id: UUID, owner: Owner) -> Experiment:
    query = _owned(owner).where(experiments.c.id == experiment_id)
    row = owner.db.execute(query).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "not_found")
    return Experiment.model_validate(row)


@router.post("/experiments", status_code=202)
def dispatch(body: DispatchInput, key: Key, owner: Owner) -> Experiment:
    # Approval ID is the entire dispatch body. An approved plan fixes all four local targets.
    prior = (
        owner.db.execute(_owned(owner).where(experiments.c.request_key == key))
        .mappings()
        .one_or_none()
    )
    if prior is not None:
        if prior["approval_id"] != body.approval_id:
            raise HTTPException(409, "key_conflict")
        return Experiment.model_validate(prior)
    approval = owner.db.execute(
        sa.select(approvals).where(
            approvals.c.project_id == owner.project_id,
            approvals.c.id == body.approval_id,
        )
    ).one_or_none()
    if approval is None:
        raise HTTPException(404, "not_found")
    require_current(owner, approval.revision_id, approval.approval_sha256)
    active = owner.db.scalar(
        sa.select(experiments.c.id).where(
            experiments.c.project_id == owner.project_id,
            experiments.c.state.in_(["queued", "running"]),
        )
    )
    if active is not None:
        raise HTTPException(409, "experiment_active")
    identifier = uuid4()
    owner.db.execute(
        experiments.insert().values(
            id=identifier,
            project_id=owner.project_id,
            approval_id=body.approval_id,
            request_key=key,
            state="queued",
        )
    )
    owner.db.execute(
        jobs.insert().values(
            id=uuid4(),
            project_id=owner.project_id,
            experiment_id=identifier,
        )
    )
    owner.db.execute(
        events.insert().values(
            project_id=owner.project_id,
            experiment_id=identifier,
            sequence=1,
            kind="queued",
        )
    )
    return snapshot(identifier, owner)
