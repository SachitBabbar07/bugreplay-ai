"""Small, closed request and response shapes for the local demo API."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from bugreplay.planning.intent import Decision
from bugreplay.planning.parser import MAX_ANSWERS, MAX_REPORT_BYTES


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReportInput(Input):
    report: str = Field(min_length=1, max_length=MAX_REPORT_BYTES)
    answers: list[str] = Field(default_factory=list, max_length=MAX_ANSWERS)
    first_add: Literal["laptop", "mouse"] = "laptop"


class RevisionInput(ReportInput):
    previous_revision: int = Field(strict=True, gt=0)


class ApprovalInput(Input):
    approval_sha256: str = Field(pattern="^[a-f0-9]{64}$")


class DispatchInput(Input):
    approval_id: UUID


class Profile(BaseModel):
    project_id: UUID
    expires_at: datetime
    csrf_token: str


class Snapshot(BaseModel):
    report_id: UUID
    revision: int
    plan_id: UUID | None
    decision: Decision


class Approval(BaseModel):
    id: UUID
    plan_id: UUID
    approval_sha256: str


class Experiment(BaseModel):
    id: UUID
    project_id: UUID
    approval_id: UUID
    state: Literal["queued", "running", "completed", "failed", "cancelled"]
    created_at: datetime
    event_cursor: int
