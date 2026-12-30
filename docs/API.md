# Local demo API

The API lets a reviewer submit a synthetic cart report, clarify it, approve a specific revision and queue one experiment. A successful submission returns **202** and `state = queued`. The job and its first event are in PostgreSQL. The worker that consumes these jobs is still planned. Use [CLI intake](INTAKE.md) for a browser replay today.

## Start a disposable workspace

Use Python 3.12 and uv from the [project setup](../README.md#run-the-experiment). Windows users can use an existing PostgreSQL installation or the [EDB binary archive](https://www.enterprisedb.com/download-postgresql-binaries) linked from [PostgreSQL for Windows](https://www.postgresql.org/download/windows/). Verify the archive against the published checksum and extract it under `private/` so that `private/pgsql/bin` contains `postgres.exe`, `initdb.exe` and `pg_ctl.exe`. For another installation, set `PGBIN` to its bin directory. The local verification used PostgreSQL 18.7.

From the project root, run the following in PowerShell.

```powershell
uv sync --locked
uv run --frozen python scripts/postgres_lab.py serve
```

The helper creates a new temporary cluster on a loopback port with a random password. It applies the migration, checks for schema differences and serves the API at `http://127.0.0.1:8030`. Stop it with Ctrl+C. Normal shutdown stops PostgreSQL and removes the temporary database. This command starts a fresh workspace every time. It never needs the password for an existing installation.

For a persistent local development database, supply `BUGREPLAY_DATABASE_URL` through the process environment. Use a dedicated blank lab database with a URL of the form `postgresql+psycopg://USER:PASSWORD@127.0.0.1:PORT/DATABASE` and no query parameters. Keep credentials out of source control. Run these commands instead of the disposable helper.

```powershell
uv run --frozen alembic upgrade head
uv run --frozen alembic check
uv run --frozen python -m apps.api
```

## Try a review

Keep the server running. Open a second PowerShell window. The API requires its exact origin on writes. Use a fresh web session for each demo user.

```powershell
$origin = 'http://127.0.0.1:8030'
$api = "$origin/api/v1"
$headers = @{ Origin = $origin }
$me = Invoke-RestMethod "$api/sessions/demo" -Method Post -Headers $headers -SessionVariable lab
$headers['X-CSRF-Token'] = $me.csrf_token
$write = @{ Method = 'Post'; Headers = $headers; WebSession = $lab; ContentType = 'application/json' }
$body = @{ report = 'The cart subtotal stayed the same after I removed two mice.' }
$item = Invoke-RestMethod "$api/projects/$($me.project_id)/reports" @write -Body ($body | ConvertTo-Json)
$item.decision | ConvertTo-Json -Depth 12
```

Inspect the policy, setup order, quantity, four builds and verification steps. Only continue for a `review_required` decision you approve.

```powershell
$confirm = @{ approval_sha256 = $item.decision.approval_sha256 } | ConvertTo-Json
$approval = Invoke-RestMethod "$api/plans/$($item.plan_id)/approvals" @write -Body $confirm
$headers['Idempotency-Key'] = [guid]::NewGuid().ToString()
$dispatch = @{ approval_id = $approval.id } | ConvertTo-Json
$run = Invoke-RestMethod "$api/experiments" @write -Body $dispatch
Invoke-RestMethod "$api/experiments/$($run.id)" -WebSession $lab
```

Retry the last POST with the same key and approval to recover the same experiment ID. Reusing that key with a different approval returns 409. The demo allows one queued or running experiment per project. Signing out revokes the cookie on the server.

```powershell
Invoke-RestMethod "$api/sessions/current" -Method Delete -Headers $headers -WebSession $lab
```

## Contract

Routes below are relative to `/api/v1`. The machine-readable schema is available at `/openapi.json`.

| Request | Behavior |
| --- | --- |
| `POST /sessions/demo` | Create a one-hour demo session and project. An active session must sign out first. |
| `GET /me` | Return the project ID, expiry and CSRF token for this session. |
| `DELETE /sessions/current` | Revoke the session and expire its cookie. |
| `POST /projects/{id}/reports` | Interpret a redacted English report offline. Optional fields are ordered `answers` and `first_add` (`laptop` or `mouse`). |
| `GET /reports/{id}` | Get the current revision and its decision. |
| `POST /reports/{id}/revisions` | Submit the full report, choices and `previous_revision`. A stale edit returns 409. |
| `GET /plans/{id}` | Inspect a reviewable revision. Its plan ID identifies the immutable revision. |
| `POST /plans/{id}/approvals` | Confirm its exact `approval_sha256`. An older plan cannot be approved or dispatched again. |
| `POST /experiments` | Supply `approval_id` and an `Idempotency-Key` header of 8–96 letters, digits, hyphens or underscores. |
| `GET /experiments` | Return the latest 25 experiments in the current project. |
| `GET /experiments/{id}` | Return the owned snapshot with its state and latest saved event sequence. |

The API persists the normalized decision, including extracted choices and offsets, without storing the report text. For clarification, resubmit the original text with the ordered [answers](INTAKE.md) in a new revision. An unanswered question or unsupported report has no plan ID. Later edits do not rewrite a previously accepted experiment.

Demo cookies are HttpOnly, SameSite Strict and scoped to the API path. The server stores a hash of the opaque session token. Authenticated writes require the current session's CSRF header. This HTTP service is for a trusted local machine. Keep it on loopback and use only synthetic data. Public hosting, account recovery, expired identity cleanup and a worker are outside this milestone.

Failures carry an error code, message, retryable flag and request ID. Missing or expired sessions return 401, origin or CSRF failures return 403, and missing or inaccessible resources return 404. Validation errors omit input values. A failed database write rolls back the transaction.

## Verify

```powershell
uv run --frozen python scripts/postgres_lab.py test
```

The helper uses a fresh database, runs Alembic and executes the PostgreSQL integration tests. These include a downgrade and re-upgrade confined to a new schema, two independent sessions, stale approvals, duplicate submissions and an injected failure before the first event is saved. Ordinary pytest runs skip the database cases without the test connection supplied by this helper.
