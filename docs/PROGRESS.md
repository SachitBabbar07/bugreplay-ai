# Implementation record

The [roadmap](ROADMAP.md) lists targets. Only verified work belongs here.

## 31 December 2026

- Applied the first Alembic migration to an empty PostgreSQL 18.7 database. Verified schema parity, then exercised upgrade, downgrade and re-upgrade in a new schema. The [local API guide](API.md) covers both disposable and persistent lab databases.
- Added one-hour demo sessions, owner-scoped report revisions, explicit approvals and experiment snapshots. Recreated the HTTP service with fresh connections to the same database. Both sessions retained access to their own experiments, received 404 for the other session's experiment and received 401 after logout.
- Four simultaneous submissions with the same key created one experiment, one job and one event. An injected error on the event insert rolled back all three writes and a retry succeeded. The API stops at `queued`. Use the CLI for browser execution until the worker is connected.
- Verified the documented PowerShell flow over loopback. All 278 tests passed locally with warnings treated as errors, covering 252 fast tests, seven PostgreSQL tests and 19 browser tests. Lock, lint and format checks passed. Next is worker leasing, attempt history and stale-worker rejection.

## 30 December 2026

- Added [named draft revisions](INTAKE.md#edit-a-draft) to deterministic and local model intake. Repeated previews keep the current revision. Editing the setup order and reverting it both require fresh approval. The CLI keeps review fingerprints locally and records the approved revision outside the test ZIP.
- Confirmed that the first approval was rejected after changing a two-mouse draft to add the mouse first. Revision 2 validated on all four shops. The original and partial builds showed ₹52,000 and ₹51,000. Both correct builds showed the expected ₹50,000.
- Finished the [evidence-linked explanations](PLANS.md#investigate-a-discrepancy) just after midnight on 31 December. The comparison saves deterministic results first. Recorded steps, screenshots and arithmetic are linked within each case. Optional suggestions must cite the measurements and include an alternative and a check for each possibility.
- Verified an eight-case comparison with the local CPU model. All three eligible failures returned supported suggestions using 767 input and 63 output tokens in total. The partial fix still failed the sum check with an inconclusive verdict for the unchanged-subtotal claim. These authored cases demonstrate the integration only.
- All 259 local tests passed with warnings treated as errors, including 19 browser tests. Lock, lint and format checks passed. Tested stale approvals, provider timeouts, invalid citations and attempts to supply a verdict. Checked the expanded report at five widths from 320 to 1,280 pixels. Next is the PostgreSQL schema and session-scoped API.

## 29 December 2026

- Added an [optional local model](MODEL.md) on Windows x64. Qwen2.5-0.5B-Instruct proposes two labels. The application checks source spans, resolves missing details and constructs the approved cart plan. Clarification and approval reuse the interpretation without another inference.
- Ran seven authored development examples on CPU after refining the evidence checks. Three reached review, three asked for clarification and one stopped because the proposed general sum check conflicted with a report of a frozen subtotal. The seven calls used 1,319 input and 76 output tokens in total. No external inference service was used. These examples informed development and are excluded from accuracy claims.
- Approved the one-unit colloquial example and ran its exported test. The original showed ₹51,000 and failed at the intended assertion. The partial, reference and alternative builds each showed ₹50,000 and passed.
- Added a per-session ledger and tests for malformed output, invented fields, conflicting facts, provider failures, usage limits, budget reservations and stale review tokens. Missing usage retains the reservation. The ledger is local to the process.
- All 238 local tests passed with warnings treated as errors. Lock, lint and format checks passed. A separate offline installation without the model or runtime passed all 219 non-browser tests. Next is revision-bound approval and evidence-linked explanations.

## 28 December 2026

- Added [deterministic report intake](INTAKE.md) and a catalog for the cart removal policy. The CLI identifies the source of each fact, asks one question at a time and exposes a machine-readable review. Unsupported cases cannot start a report-driven export.
- Verified that a missing surface and a missing action each elicit a targeted question. Tested ambiguous removals, conflicting outcomes, negation, invalid quantities, unsolicited answers and stale approvals.
- Ran a synthetic report about removing two mice, supplied the missing cart surface and reviewed the eight steps. After a parser change altered a source span, the earlier approval was rejected with exit code 2 and no new artifact directory. The newly approved run matched the built-in ZIP byte for byte. The original and partial shops displayed ₹52,000 and ₹51,000 respectively. Both correct shops displayed ₹50,000.
- All 187 local tests passed with warnings treated as errors, including 53 intake tests and 19 browser tests. The lock, lint and format checks passed. These are authored development examples. The parser is English-only and rule-based. Next is a structured planning provider with offline operation and budget checks.

## 27 December 2026

- Shipped [standalone pytest export](EXPORT.md) for a reviewed built-in cart plan. Each ZIP includes the browser helpers, local synthetic shop, typed JSON input, file hashes, pinned requirements and setup instructions. Test code and case data are separate.
- Ran one, two and three units against all four shops. All 12 results matched the authored expectations. The partial repair left ₹50,000, ₹51,000 and ₹52,000 respectively. Both correct implementations always left ₹50,000. All three exports had the same test file SHA-256, and rebuilding each ZIP reproduced its bytes.
- Extracted the two-unit ZIP outside the project, installed its 22 pinned packages from the local cache into a fresh Python 3.12 environment and confirmed the project was unavailable for import. Using the installed Chromium shell, the same test failed at the subtotal assertion on the original and partial builds and passed on the reference and alternative. All four readings matched the validation record.
- Confirmed a damaged starting cart, a wrong assertion, a timeout, changed output files and stale approval cannot validate a regression. Added bounded retries for a transient Windows working-directory lock observed during cleanup.
- All 134 local tests passed with warnings treated as errors, including 19 browser tests. The dependency lock and Ruff checks passed. These are synthetic controls. The current approval confirms only a local built-in export. Next is deterministic report parsing, a policy catalog and a clarification step for incomplete reports.

## 26 December 2026

- Added per-case checkpoints, Ctrl+C cancellation, time budgets and bounded browser diagnostics. The local report identifies interrupted and unstarted cases separately.
- Interrupted the second case of a real Chromium panel in a test. The first result was preserved, the second was cancelled, six never started, and the CLI exited with code 130. A separate Windows console interrupt also saved the result. The driver disconnected during cleanup and the report retained a warning. No headless Chromium process remained in the follow-up check.
- Crashed the Chromium renderer during removal, verified the failed case and closed browser, then passed a fresh reference run. Tested missing, delayed and duplicate controls. A transient wrong subtotal while busy was ignored. An acknowledged update without a completed render stayed unverified.
- Checked that private test messages and unknown endpoints were excluded from diagnostics. Simulated a failed checkpoint replacement and confirmed the previous JSON remained readable.
- Repeated the one-versus-three panel across all four synthetic builds. It saved 16 frames without warnings and exposed the partial fix's ₹2,000 excess. All 108 local tests passed with warnings treated as errors. The dependency lock, Ruff lint and formatting checks passed.
- Cancellation and deadlines are cooperative in this CLI. Worker recovery and process containment remain separate milestones. Next is a standalone regression export verified with identical test bytes on the original and reference builds.

## 25 December 2026

- Added six typed operations, strict JSON validation, quantity and step limits, ordered observation references and offline plan inspection. Imported files are for validation only.
- Replaced the fixed browser sequence with an interpreter. A browser test confirmed that reversing the valid setup order changes the observed click order.
- Bound each run to an active synthetic shop. Tested stale bindings, missing and duplicate controls, unplanned requests, a mismatched cart update and a redirect to a second local shop. No request reached the redirected destination.
- Added an 8 MiB screenshot budget per case and numbered evidence linked to the plan digest. An intentionally tiny quota omitted the images with warnings and preserved the numeric check.
- Verified the one-versus-three comparison with the same three-unit plan digest on all four builds. The partial fix left ₹52,000 instead of ₹50,000. Both valid implementations returned ₹50,000. These are controlled examples only.
- All 95 local tests passed with warnings treated as errors. Ruff lint and formatting passed. The next milestone is cancellation, diagnostics, delayed rendering and cleanup after interrupted runs.

## 24 December 2026

- Initialized the workspace and separated local research, credentials and run artifacts from the public project.
- Selected Python 3.12 and pinned the browser dependency. The local development path uses native Chromium and a loopback-only synthetic shop. Container isolation is a separate release gate.
- Implemented four cart behaviors and an independent verifier that separates monetary correctness from reproduction of the reported symptom.
- Ran the eight-case Chromium panel three times locally, including the integration test. Each panel exposed the two-unit partial repair and accepted both correct implementations. This is a controlled demonstration with author-designed cases.
- Verified the local HTML report at desktop and mobile widths. It includes before/after frames, action times and a JSON download. Local artifacts remain ignored.
- All 37 local tests passed with warnings treated as errors, including the missing-control case. Ruff lint and formatting passed.
- Next milestone covers typed, bounded actions and plan validation. This version still uses a fixed browser journey.
