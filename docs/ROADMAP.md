# Delivery roadmap

Target release **13 January 2027**. The first release focuses on an end-to-end workflow for three families of functional defects. A daily milestone is complete only when the corresponding check passes. [Progress](PROGRESS.md) records what was actually delivered.

## 1. Establish the browser experiment

| Date | Work | Exit check |
| --- | --- | --- |
| Dec 24 | Create the synthetic shop, four implementations, and independent cart checks | A real browser exposes an incomplete fix with two mice. A second correct implementation passes. |
| Dec 25 | Formalize the typed action registry, validated plans and evidence limits | Unknown operations, out-of-scope origins, ambiguous locators and invalid data flow stop safely. |
| Dec 26 | Harden execution, cancellation, diagnostics and evidence collection | Test crash, delayed update, missing control and cleanup. Preserve only safe local evidence. |
| Dec 27 | Compile standalone regression tests from approved cases | A clean runner reproduces the intended failure and passes the reference with identical test bytes. |

## 2. Interpret reports and keep humans in control

| Date | Work | Exit check |
| --- | --- | --- |
| Dec 28 | Build the deterministic intent parser and policy catalog | Missing surface or action leads to one useful question. No execution without approval. |
| Dec 29 | Add a provider interface and structured model planning | Test provider failures, schema and semantic checks, usage and budget limits. Preserve offline mode. |
| Dec 30 | Add revision-bound approval and evidence-linked explanations | A plan edit invalidates approval. Optional analysis cannot change a verdict. |

## 3. Make runs recoverable

| Date | Work | Exit check |
| --- | --- | --- |
| Dec 31 | Add PostgreSQL migrations, scoped demo identity and minimal API | Start from a blank database. Two sessions cannot read each other's runs. |
| Jan 1 | Persist jobs, attempts and lease-based recovery | Duplicate submits schedule once. A stale worker cannot finalize a newer attempt. |
| Jan 2 | Stream persisted progress, accept cancellation and authorize downloads | Refresh from an event cursor. Test cancellation races and expired access. |
| Jan 3 | Package the controlled lab with Linux containers and CI | Check non-root browser startup, restricted network access and cleanup in a Linux test environment. |

## 4. Connect the workspace and expand coverage

| Date | Work | Exit check |
| --- | --- | --- |
| Jan 4 | Build the Next.js intake, clarification and approval flow | Submit a report and inspect the exact policy and actions before starting. |
| Jan 5 | Build the live execution and comparison view | Open the matching frame and values for any completed case. Show offline and partial states. |
| Jan 6 | Complete history, report export and keyboard access | Reopen and rerun a previous experiment. Test small screens. |
| Jan 7 | Add numerical price sorting and its four implementations | Include decimal ordering, ties and complete product IDs. |
| Jan 8 | Add filter reset and explicit page navigation | Check page identity and visible items for both transitions. Credit the public issue history. |

## 5. Evaluate and deliver

| Date | Work | Exit check |
| --- | --- | --- |
| Jan 9 | Freeze prompts, adapters and build manifests, prepare the evaluation | Keep development examples and unseen reports separate. Record author and data limitations. |
| Jan 10 | Run manual and parser baselines, model path if available, and comparison strategies | Publish counts, failures, coverage, time and costs. Identify unavailable results explicitly. |
| Jan 11 | Review isolation, quotas, error handling and fresh installation | Exercise real recovery and cross-session controls. Fix release blockers first. |
| Jan 12 | Prepare documentation, demo walkthrough and release candidate | Verify setup and standalone export from a clean checkout. Identify all remaining gaps. |
| Jan 13 | Final verification and release | Run the release suite, inspect CI, publish validated scope and known limitations, verify the remote commit. |

## Quality rules

- Catch up on missed gates before adding breadth. Do not present a pilot as a complete study.
- Keep a deterministic path. Optional services and public hosting require separate configuration.
- Every run uses a controlled synthetic shop. Never publish secrets, private prompts, raw traces or local run folders.
- Ship small, descriptive commits with the corresponding tests. Keep this roadmap and the progress log aligned with changes in scope.
