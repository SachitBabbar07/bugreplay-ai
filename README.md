# BugReplay AI

[![Checks](https://github.com/SachitBabbar07/bugreplay-ai/actions/workflows/checks.yml/badge.svg?branch=main)](https://github.com/SachitBabbar07/bugreplay-ai/actions/workflows/checks.yml)

**A regression test went green. Which nearby input still breaks the fix?**

BugReplay AI is an independent browser testing project. The first working experiment removes a product line from a synthetic shopping cart. It repeats that action with two units and compares what Chromium actually displays across four implementations.

![Comparison captured from a local Chromium run. The partial fix passes with one mouse and leaves an extra ₹1,000 with two.](docs/cart-comparison.png)

## Run the experiment

The current milestone runs locally on Windows with [uv](https://docs.astral.sh/uv/) and Git. The Python version is pinned to 3.12. Setup downloads dependencies and the matching Chromium headless shell. The experiment requires no account, API key or paid service.

```powershell
git clone https://github.com/SachitBabbar07/bugreplay-ai.git
Set-Location bugreplay-ai
uv sync --locked
uv run --frozen playwright install chromium --only-shell
uv run --frozen python -m bugreplay compare
```

Open the printed `index.html` path. Expand a row to compare the screenshots, prices and action timings. Follow **Change** to the before and after readings, then select a step or captured frame. Each run has its own directory under `artifacts/` with a machine-readable `evidence.json` and a local report. Keep its relative folders together.

The report path appears at startup. Reload the page to see results after each case. Press **Ctrl+C** to stop the comparison. The CLI finishes cleanup, keeps earlier results, marks any interrupted case as cancelled and exits with code 130. Cases that never started have no measurements. Cancellation can take a few seconds while a browser operation returns.

The command launches eight browser cases and exits successfully when the checks could be evaluated. Some **business checks should fail** in this controlled experiment. An unverified measurement causes a nonzero exit. Use the automated test suite to enforce the expected outcomes across all builds.

## Start with a bug report

Use the offline English parser with a redacted description. In this example the report omits the screen where the issue occurred.

```powershell
$report = 'The subtotal stayed the same after I removed two mice.'
$report | uv run --frozen python -m bugreplay intake
$report | uv run --frozen python -m bugreplay intake --answer surface=cart
```

The first command asks where the issue occurred. The second shows the rule, assumptions, quantity and exact actions. Neither starts Chromium. After reviewing, repeat the second command with the printed `--approve` option to export the regression and run it across four local builds. Any change to the report or answers requires a fresh review.

Add `--draft cart-7` to track revisions. Preview a different setup order with `--draft cart-7 --first-add mouse`. A previous approval stays invalid even after restoring the original order. See [editing a draft](docs/INTAKE.md#edit-a-draft) for the approval command and local storage details. Use `uv run --frozen python -m bugreplay policies` to inspect the catalog.

### Try a local language model

The optional [CPU planner](docs/MODEL.md) uses a pinned Qwen model to suggest the action and the reported symptom. Try it on Windows x64 after installing the optional runtime and model file.

```powershell
$report = 'I tossed the mouse out of my cart. The subtotal never budged.'
$report | uv run --frozen --extra local-model python -m bugreplay intake --local-model
```

The CLI checks those suggestions against the report and the catalog. It can ask for a missing detail or stop on a conflict. Keep the printed `--resume` value for clarification and approval. These steps reuse the original interpretation without another model call. The model has no browser tools and cannot choose a verdict.

To investigate a measured failure, run the comparison with optional [local analysis](docs/PLANS.md#investigate-a-discrepancy).

```powershell
uv run --frozen --extra local-model python -m bugreplay compare --local-analysis
```

The runner saves the deterministic results first. On supported discrepancies, the model selects two possible explanations from a short catalog. Each suggestion links to the measurement behind it and includes a way to test it. The report remains usable if inference fails.

## Try the local API

The [demo API](docs/API.md) gives each session a separate project. A reviewer can submit a report, answer a question, approve a revision and queue its experiment. The API saves the experiment, job and first event together. The worker is still planned, so use the CLI for an immediate replay.

With PostgreSQL binaries available in `private/pgsql/bin` or via `PGBIN`, run the following for a disposable database and API on loopback.

```powershell
uv run --frozen python scripts/postgres_lab.py serve
```

Follow the [PowerShell walkthrough](docs/API.md#try-a-review) in a second terminal. The disposable database is removed on normal shutdown. The CLI comparison works without PostgreSQL.

## Inspect the plan

Preview a plan, check a JSON file offline, or try a different quantity in the controlled experiment.

```powershell
uv run --frozen python -m bugreplay plan --quantity 3 | Set-Content -Encoding utf8 cart-plan.json
uv run --frozen python -m bugreplay validate cart-plan.json
uv run --frozen python -m bugreplay compare --variation 3
```

`validate` checks the file without opening a browser. `compare` constructs its own validated plans for one mouse and the selected variation. The CLI never executes an imported file. The SHA-256 identifier from validation lets you match an unchanged preview to the plan in the run's JSON evidence. See [plan rules and evidence](docs/PLANS.md) for the six operations and failure behavior.

## Take the regression test with you

Preview the two-unit case without launching a browser.

```powershell
uv run --frozen python -m bugreplay export --quantity 2
```

Review the printed actions. To approve that exact plan, run the command printed at the end of the preview. The CLI builds a ZIP and replays a fresh copy against each synthetic shop. Try `--quantity 1` to see the partial fix pass the ordinary case.

The printed folder contains `cart-regression.zip`, a readable copy of `test_removal.py` and `validation.json`. The ZIP includes the shop, so you can take it to a clean Python 3.12 environment and follow its README. See [standalone replay](docs/EXPORT.md) for the validation checks and limitations.

## Why the second case matters

The cart contains a ₹50,000 laptop and a ₹1,000 mouse. There are no discounts, fees, delivery charges or quantity price breaks. Removing the entire mouse line should leave exactly the laptop price.

| Implementation | One mouse removed | Two mice removed |
| --- | ---: | ---: |
| Original, stale subtotal | ₹51,000 | ₹52,000 |
| Partial fix, subtract one unit | ₹50,000 | ₹51,000 |
| Reference, recompute remaining lines | ₹50,000 | ₹50,000 |
| Alternate fix, subtract removed line value | ₹50,000 | ₹50,000 |

These are deliberately authored fixtures. They demonstrate the distinction between two questions.

- **Is the subtotal correct?** The independent verifier uses visible unit prices and quantities in integer paise. It checks the starting total, confirms removal and checks that the retained row stayed unchanged.
- **Was the reported symptom reproduced?** On the partial fix the two-unit subtotal changes, but by the wrong amount. The arithmetic check fails and the original unchanged-total complaint is inconclusive. A missing button is an execution failure.

The [browser journey](bugreplay/browser.py) and [decision logic](bugreplay/verification.py) never select a verdict from a build label. The [fixture](apps/shop/cart.py) and [integration test](tests/test_browser.py) specify the four implementations and the expected outcomes independently.

## Try it by hand

```powershell
uv run --frozen python -m apps.shop --build partial
```

Open [the loopback shop](http://127.0.0.1:8020). Add a laptop, add a mouse, increase the mouse quantity to two and remove the mouse line. Stop the server with Ctrl+C. Other choices are `original`, `reference` and `alternative`.

## Development checks

```powershell
uv run --frozen ruff check .
uv run --frozen ruff format --check .
uv run --frozen pytest -q -W error
```

Run `uv run --frozen pytest -m "not browser and not postgres"` for the fast suite. Run `uv run --frozen python scripts/postgres_lab.py test` for migrations and database integration tests. If Chromium is missing after a dependency change, rerun the Playwright installation command above.

## Current limits

The project currently supports one policy for removing an entire cart line. Every build receives the same typed plan for a given quantity. Each case gets a new browser process, a fresh context and an active local shop binding. Browser routing is a secondary guard. The lab cannot safely run arbitrary websites and exposes no user-entered target URL.

English intake defaults to deterministic rules and requires explicit local approval for report-driven execution. CLI drafts and API reviews have separate histories. The API uses expiring local demo sessions. Worker recovery, the live web application and broader evaluation are planned. The screenshot documents local execution of authored examples. It does not establish accuracy on unseen reports.

[Delivery roadmap](docs/ROADMAP.md) · [Implementation record](docs/PROGRESS.md) · [CI runs](https://github.com/SachitBabbar07/bugreplay-ai/actions)
