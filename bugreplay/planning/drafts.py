"""Local CLI review journal. Persist only fingerprints and the permitted setup choice."""

import re
import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from ..plan import CartPlan
from .intent import Decision, Proposal, Review

JOURNAL = Path("artifacts") / "reviews.sqlite3"


def _proposal(original: Proposal, first: str) -> Proposal:
    plan = original.plan
    opening, laptop, mouse, *rest = plan.steps
    if first == "mouse":
        plan = CartPlan(
            rule=plan.rule,
            quantity=plan.quantity,
            steps=(opening, mouse, laptop, *rest),
        )
    return Proposal(
        mode=original.mode,
        policy=original.policy,
        facts=original.facts,
        plan=plan,
        plan_sha256=plan.digest,
    )


def _revision(
    db: sqlite3.Connection, name: str, decision: Decision, first: str | None, approving: bool
) -> Decision:
    db.execute("BEGIN IMMEDIATE")
    db.execute(
        """CREATE TABLE IF NOT EXISTS revisions (
            name TEXT, number INTEGER, draft_id TEXT, fingerprint TEXT, first_add TEXT,
            PRIMARY KEY(name, number)
        )"""
    )
    previous = db.execute(
        "SELECT number, draft_id, fingerprint, first_add FROM revisions "
        "WHERE name = ? ORDER BY number DESC LIMIT 1",
        (name,),
    ).fetchone()
    number, draft_id, prior, setup = previous or (0, uuid4().hex, None, "laptop")
    setup = first or setup
    if setup not in ("mouse", "laptop"):
        raise ValueError("Unknown setup order.")
    # An unresolved revision also invalidates the previous runnable preview.
    fingerprint = sha256(decision.model_dump_json().encode()).hexdigest()
    if previous is None or prior != fingerprint or previous[3] != setup:
        if approving:
            raise ValueError("Preview the current draft before approval.")
        number += 1
        db.execute(
            "INSERT INTO revisions VALUES (?, ?, ?, ?, ?)",
            (name, number, draft_id, fingerprint, setup),
        )
    return bind_revision(decision, draft_id, number, setup)


def bind_revision(decision: Decision, draft_id: str, number: int, setup: str) -> Decision:
    """Bind a freshly interpreted decision to one CLI draft or one server-owned report."""
    if not isinstance(decision, Review):
        return decision
    fingerprint = sha256(decision.model_dump_json().encode()).hexdigest()
    proposal = _proposal(decision.proposal, setup)
    material = f"draft-v1\0{draft_id}\0{number}\0{fingerprint}\0{proposal.plan_sha256}"
    return Review(
        revision=number,
        draft_id=draft_id,
        proposal=proposal,
        approval_sha256=sha256(material.encode()).hexdigest(),
    )


def _confirm(decision: Decision, approval: str | None) -> Decision:
    if approval is not None and (
        not isinstance(decision, Review) or approval != decision.approval_sha256
    ):
        raise ValueError("Approval must match the current review revision.")
    return decision


def current_review(
    decision: Decision, *, draft: str | None, first: str | None, approval: str | None
) -> Decision:
    """Always start from freshly interpreted input. An approval never edits the draft."""
    if first is not None and (draft is None or approval is not None):
        raise ValueError("Use --first-add only when previewing a named --draft.")
    if draft is not None:
        if not re.fullmatch(r"[a-z0-9_-]{1,48}", draft):
            raise ValueError("Use 1 to 48 lowercase letters, digits, underscores or hyphens.")
        if approval is not None and not JOURNAL.is_file():
            raise ValueError("Preview the current draft before approval.")
        try:
            JOURNAL.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(JOURNAL)) as db, db:
                decision = _revision(db, draft, decision, first, approval is not None)
                return _confirm(decision, approval)
        except (OSError, sqlite3.Error):
            raise ValueError("Could not access the local review journal.") from None
    return _confirm(decision, approval)
