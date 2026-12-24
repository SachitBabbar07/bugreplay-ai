# Implementation record

The [roadmap](ROADMAP.md) lists targets. Only verified work belongs here.

## 24 December 2026

- Initialized the workspace and separated local research, credentials and run artifacts from the public project.
- Selected Python 3.12 and pinned the browser dependency. The local development path uses native Chromium and a loopback-only synthetic shop. Container isolation is a separate release gate.
- Implemented four cart behaviors and an independent verifier that separates monetary correctness from reproduction of the reported symptom.
- Ran the eight-case Chromium panel three times locally, including the integration test. Each panel exposed the two-unit partial repair and accepted both correct implementations. This is a controlled demonstration with author-designed cases.
- Verified the local HTML report at desktop and mobile widths. It includes before/after frames, action times and a JSON download. Local artifacts remain ignored.
- All 37 local tests passed with warnings treated as errors, including the missing-control case. Ruff lint and formatting passed.
- Next milestone covers typed, bounded actions and plan validation. This version still uses a fixed browser journey.
