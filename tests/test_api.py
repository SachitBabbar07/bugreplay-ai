"""Exercise the HTTP boundary and real PostgreSQL together on a disposable lab."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from apps.api.access import COOKIE, PREFIX
from apps.api.server import ORIGIN, create_api
from bugreplay.storage import connect_lab
from bugreplay.storage.schema import (
    events,
    experiments,
    jobs,
    metadata,
    revisions,
    sessions,
)

pytestmark = pytest.mark.postgres
REPORT = "The cart subtotal stayed the same after I removed two mice."
KEY = {"Idempotency-Key": "cart-demo-01"}


@pytest.fixture(scope="module")
def engine():
    url = os.environ.get("BUGREPLAY_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Use uv run --frozen python scripts/postgres_lab.py test")
    db = connect_lab(url)
    try:
        yield db
    finally:
        db.dispose()


@pytest.fixture
def app(engine):
    return create_api(engine)


def client(app):
    return TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN})


def login(session):
    response = session.post(f"{PREFIX}/sessions/demo")
    assert response.status_code == 201, response.text
    profile = response.json()
    session.headers["X-CSRF-Token"] = profile["csrf_token"]
    return profile["project_id"]


def submit(session, project, report=REPORT):
    response = session.post(f"{PREFIX}/projects/{project}/reports", json={"report": report})
    assert response.status_code == 201, response.text
    return response.json()


def approve(session, item):
    result = session.post(
        f"{PREFIX}/plans/{item['plan_id']}/approvals",
        json={"approval_sha256": item["decision"]["approval_sha256"]},
    )
    assert result.status_code == 201, result.text
    return result.json()["id"]


def dispatch(session, approval, headers=KEY):
    return session.post(f"{PREFIX}/experiments", json={"approval_id": approval}, headers=headers)


def test_migration_round_trip_in_new_schema(engine):
    # Only the new schema is visible. Roll the entire DDL rehearsal back at the end.
    with engine.connect() as db, db.begin() as tx:
        name = "migration_" + uuid4().hex
        db.execute(sa.schema.CreateSchema(name))
        db.exec_driver_sql(f"SET LOCAL search_path TO {name}")
        config = Config("alembic.ini")
        config.attributes["connection"] = db
        assert not sa.inspect(db).get_table_names(schema=name)
        command.upgrade(config, "head")
        assert set(sa.inspect(db).get_table_names(schema=name)) == {
            *metadata.tables,
            "alembic_version",
        }
        command.downgrade(config, "base")
        assert sa.inspect(db).get_table_names(schema=name) == ["alembic_version"]
        command.upgrade(config, "head")
        tx.rollback()


def test_owner_scope_in_both_directions_for_reads_and_mutations(app, engine):
    with client(app) as first, client(app) as second:
        projects = [login(s) for s in (first, second)]
        assert projects[0] != projects[1]
        reviews = [submit(first, projects[0]), submit(second, projects[1])]
        assert (
            reviews[0]["decision"]["approval_sha256"] != reviews[1]["decision"]["approval_sha256"]
        )
        ids = [approve(first, reviews[0]), approve(second, reviews[1])]
        runs = [dispatch(first, ids[0]), dispatch(second, ids[1])]
        assert all(r.status_code == 202 for r in runs)
        for index, session in enumerate((first, second)):
            other = 1 - index
            own = runs[index].json()
            assert own["state"] == "queued" and own["event_cursor"] == 1
            assert own["project_id"] == projects[index]
            assert session.get(f"{PREFIX}/experiments").json() == [own]
            assert session.get(f"{PREFIX}/experiments/{own['id']}").json() == own
            report = reviews[other]["report_id"]
            plan = reviews[other]["plan_id"]
            for response in (
                session.get(f"{PREFIX}/experiments/{runs[other].json()['id']}"),
                session.get(f"{PREFIX}/plans/{plan}"),
                session.get(f"{PREFIX}/reports/{report}"),
                session.post(
                    f"{PREFIX}/projects/{projects[other]}/reports", json={"report": REPORT}
                ),
                session.post(
                    f"{PREFIX}/reports/{report}/revisions",
                    json={"report": REPORT, "previous_revision": 1},
                ),
                session.post(
                    f"{PREFIX}/plans/{plan}/approvals",
                    json={"approval_sha256": reviews[other]["decision"]["approval_sha256"]},
                ),
                dispatch(session, ids[other], {"Idempotency-Key": "second-key"}),
            ):
                assert response.status_code == 404
                assert response.json()["error"]["code"] == "not_found"
                assert projects[other] not in response.text
        with engine.begin() as db, pytest.raises(sa.exc.IntegrityError), db.begin_nested():
            db.execute(
                experiments.insert().values(
                    id=uuid4(),
                    project_id=UUID(projects[0]),
                    approval_id=UUID(ids[1]),
                    state="completed",
                    request_key="wrong-project",
                )
            )


def test_session_hash_expiry_revocation_and_csrf(app, engine):
    with client(app) as s:
        response = s.post(f"{PREFIX}/sessions/demo")
        assert response.status_code == 201
        assert response.headers["cache-control"] == "no-store"
        cookie = response.headers["set-cookie"].lower()
        assert "httponly" in cookie and "samesite=strict" in cookie and "path=/api/v1" in cookie
        token = s.cookies.get(COOKIE)
        digest = sha256(token.encode()).digest()
        assert token not in response.text
        assert s.get(f"{PREFIX}/me").json() == response.json()
        assert s.post(f"{PREFIX}/sessions/demo").status_code == 409
        assert s.delete(f"{PREFIX}/sessions/current").status_code == 403
        assert (
            s.delete(f"{PREFIX}/sessions/current", headers={"X-CSRF-Token": "bad"}).status_code
            == 403
        )
        s.headers["X-CSRF-Token"] = response.json()["csrf_token"]
        assert s.delete(f"{PREFIX}/sessions/current").status_code == 204
        assert s.get(f"{PREFIX}/me").status_code == 401
        assert s.get(f"{PREFIX}/me", headers={"Cookie": f"{COOKIE}={token}"}).status_code == 401
        with engine.begin() as db:
            row = db.execute(sa.select(sessions).where(sessions.c.token_hash == digest)).one()
            assert row.revoked_at is not None and row.expires_at > row.created_at
        login(s)
        digest = sha256(s.cookies.get(COOKIE).encode()).digest()
        with engine.begin() as db:
            db.execute(
                sessions.update()
                .where(sessions.c.token_hash == digest)
                .values(expires_at=sa.func.now())
            )
        assert s.get(f"{PREFIX}/me").status_code == 401
        assert s.get(f"{PREFIX}/experiments").status_code == 401


def test_revision_after_clarification_and_edit_rejects_stale_approvals(app, engine):
    with client(app) as s:
        project = login(s)
        text = "Removed two mice. The subtotal stayed the same."
        initial = submit(s, project, text)
        assert initial["plan_id"] is None
        assert initial["decision"]["status"] == "needs_clarification"
        path = f"{PREFIX}/reports/{initial['report_id']}"
        edit = {"report": text, "answers": ["surface=cart"], "previous_revision": 1}
        saved = s.post(path + "/revisions", json=edit)
        assert saved.status_code == 201
        item = saved.json()
        assert item["revision"] == 2 and item == s.get(path).json()
        assert s.post(path + "/revisions", json=edit).status_code == 409
        assert text not in saved.text
        action = f"{PREFIX}/plans/{item['plan_id']}/approvals"
        assert s.post(action, json={"approval_sha256": "0" * 64}).status_code == 409
        old = approve(s, item)
        assert old == approve(s, item)
        amended = s.post(
            path + "/revisions", json=edit | {"previous_revision": 2, "first_add": "mouse"}
        )
        assert amended.status_code == 201
        assert amended.json()["decision"]["proposal"]["plan"]["steps"][1]["sku"] == "mouse"
        assert dispatch(s, old).status_code == 409
        assert (
            s.post(
                action, json={"approval_sha256": item["decision"]["approval_sha256"]}
            ).status_code
            == 409
        )
        assert dispatch(s, approve(s, amended.json())).status_code == 202
        with engine.connect() as db:
            payloads = db.scalars(
                sa.select(revisions.c.decision).where(revisions.c.project_id == UUID(project))
            ).all()
            assert len(payloads) == 3 and text not in json.dumps(payloads)


def test_duplicate_dispatch_serializes_and_conflicting_reuse_fails(app, engine):
    with client(app) as session:
        project = login(session)
        approved = approve(session, submit(session, project))
        other = approve(session, submit(session, project))
        assert dispatch(session, approved, {}).status_code == 422
        with ThreadPoolExecutor(max_workers=4) as pool:
            responses = list(pool.map(lambda _: dispatch(session, approved), range(4)))
        assert all(r.status_code == 202 for r in responses)
        assert all(r.json() == responses[0].json() for r in responses)
        assert dispatch(session, other).json()["error"]["code"] == "key_conflict"
        assert dispatch(session, approved, {"Idempotency-Key": "another-key"}).status_code == 409
        with engine.connect() as db:
            for relation in (experiments, jobs, events):
                query = sa.select(sa.func.count()).where(relation.c.project_id == UUID(project))
                assert db.scalar(query) == 1


def test_invalid_reports_and_extra_target_fields_never_reach_storage(app, engine):
    with client(app) as s:
        project = login(s)
        path = f"{PREFIX}/projects/{project}/reports"
        for body in (
            {"report": REPORT, "url": "https://private.invalid"},
            {"report": REPORT, "answers": ["item=private"]},
            {"report": " "},
            {"report": "₹" * 1500},
        ):
            result = s.post(path, json=body)
            assert result.status_code == 422 and "private" not in result.text
        with engine.connect() as db:
            query = sa.select(revisions.c.id).where(revisions.c.project_id == UUID(project))
            assert db.scalar(query) is None
        refusal = submit(s, project, "Visit https://private.invalid in my cart.")
        assert refusal["decision"]["status"] == "unsupported" and not refusal["plan_id"]
        assert "private" not in json.dumps(refusal)


def test_submission_failure_rolls_back_entire_dispatch(app, engine):
    def interrupt(connection, cursor, statement, parameters, context, executemany):
        if statement.startswith("INSERT INTO experiment_events"):
            raise sa.exc.SQLAlchemyError("private database detail")

    with client(app) as s:
        project = login(s)
        approved = approve(s, submit(s, project))
        sa.event.listen(engine, "before_cursor_execute", interrupt)
        try:
            failure = dispatch(s, approved)
        finally:
            sa.event.remove(engine, "before_cursor_execute", interrupt)
        assert failure.status_code == 503 and "private" not in failure.text
        assert failure.json()["error"]["retryable"]
        assert s.get(f"{PREFIX}/experiments").json() == []
        with engine.connect() as db:
            assert db.scalar(sa.select(jobs.c.id).where(jobs.c.project_id == UUID(project))) is None
        assert dispatch(s, approved).status_code == 202
