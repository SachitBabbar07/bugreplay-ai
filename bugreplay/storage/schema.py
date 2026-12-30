"""PostgreSQL schema. Each child references a parent in the same project."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

metadata = sa.MetaData()


def identity():
    return sa.Column("id", sa.Uuid, primary_key=True)


def timestamp(column="created_at"):
    return sa.Column(
        column, sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )


def project():
    return sa.Column("project_id", sa.Uuid, sa.ForeignKey("projects.id"), nullable=False)


def scoped_parent(column: str, table: str):
    return sa.ForeignKeyConstraint(["project_id", column], [f"{table}.project_id", f"{table}.id"])


sessions = sa.Table(
    "demo_sessions",
    metadata,
    identity(),
    sa.Column("token_hash", sa.LargeBinary, nullable=False, unique=True),
    timestamp(),
    sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("revoked_at", sa.DateTime(timezone=True)),
    sa.CheckConstraint("octet_length(token_hash) = 32", name="session_hash_size"),
)

projects = sa.Table(
    "projects",
    metadata,
    identity(),
    sa.Column("owner_id", sa.Uuid, sa.ForeignKey("demo_sessions.id"), nullable=False, unique=True),
    timestamp(),
)

reports = sa.Table(
    "reports",
    metadata,
    identity(),
    project(),
    timestamp(),
    sa.UniqueConstraint("project_id", "id"),
)

# Each immutable revision contains one typed review, question or refusal. No raw input.
revisions = sa.Table(
    "report_revisions",
    metadata,
    identity(),
    project(),
    sa.Column("report_id", sa.Uuid, nullable=False),
    sa.Column("number", sa.Integer, nullable=False),
    sa.Column("decision", JSONB, nullable=False),
    timestamp(),
    scoped_parent("report_id", "reports"),
    sa.UniqueConstraint("project_id", "id"),
    sa.UniqueConstraint("report_id", "number"),
    sa.CheckConstraint("number > 0", name="positive_revision"),
)

approvals = sa.Table(
    "approvals",
    metadata,
    identity(),
    project(),
    sa.Column("revision_id", sa.Uuid, nullable=False, unique=True),
    sa.Column("approval_sha256", sa.String(64), nullable=False),
    timestamp(),
    scoped_parent("revision_id", "report_revisions"),
    sa.UniqueConstraint("project_id", "id"),
)

experiments = sa.Table(
    "experiments",
    metadata,
    identity(),
    project(),
    sa.Column("approval_id", sa.Uuid, nullable=False),
    sa.Column("request_key", sa.String(96), nullable=False),
    sa.Column("state", sa.String(20), nullable=False),
    timestamp(),
    scoped_parent("approval_id", "approvals"),
    sa.UniqueConstraint("project_id", "id"),
    sa.UniqueConstraint("project_id", "request_key"),
    sa.CheckConstraint(
        "state IN ('queued', 'running', 'completed', 'failed', 'cancelled')",
        name="experiment_state",
    ),
)
sa.Index(
    "one_active_experiment",
    experiments.c.project_id,
    unique=True,
    postgresql_where=experiments.c.state.in_(["queued", "running"]),
)
sa.Index(
    "experiment_history",
    experiments.c.project_id,
    experiments.c.created_at.desc(),
    experiments.c.id.desc(),
)

# The first dispatch unit is a single approved export across all four controlled shops.
jobs = sa.Table(
    "jobs",
    metadata,
    identity(),
    project(),
    sa.Column("experiment_id", sa.Uuid, nullable=False, unique=True),
    timestamp("available_at"),
    scoped_parent("experiment_id", "experiments"),
)
sa.Index("jobs_available", jobs.c.available_at, jobs.c.id)

events = sa.Table(
    "experiment_events",
    metadata,
    project(),
    sa.Column("experiment_id", sa.Uuid, primary_key=True),
    sa.Column("sequence", sa.Integer, primary_key=True),
    sa.Column("kind", sa.String(48), nullable=False),
    timestamp(),
    scoped_parent("experiment_id", "experiments"),
    sa.CheckConstraint("sequence > 0", name="positive_event_sequence"),
)
