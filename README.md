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

Open the printed `index.html` path. Expand a row to compare the screenshots, prices and action timings. Each run has its own directory under `artifacts/` with a machine-readable `evidence.json` and a local report. Keep its relative folders together.

The command launches eight browser cases and exits successfully when the checks could be evaluated. Some **business checks should fail** in this controlled experiment. An unverified measurement causes a nonzero exit. Use the automated test suite to enforce the expected outcomes across all builds.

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

Run `uv run --frozen pytest -m "not browser"` for the faster API and verification tests. If Chromium is missing after a dependency change, rerun the Playwright installation command above.

## Current limits

The project currently uses a fixed, deterministic browser journey and synthetic data. Each case gets a new browser process, a fresh context and a local loopback target. Browser routing is a secondary guard. The lab cannot safely run arbitrary websites and exposes no user-entered target URL.

Natural-language planning, standalone regression export, approvals, durable jobs, the live web application and broader evaluation are planned. The screenshot documents local execution of the authored examples. It does not establish accuracy on unseen reports.

[Delivery roadmap](docs/ROADMAP.md) · [Implementation record](docs/PROGRESS.md) · [CI runs](https://github.com/SachitBabbar07/bugreplay-ai/actions)
