# Implementation record

The [roadmap](ROADMAP.md) lists targets. Only verified work belongs here.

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
