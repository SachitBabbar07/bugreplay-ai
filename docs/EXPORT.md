# Standalone cart regression

A reviewer can run the regression outside this repository with Python 3.12, the bundled requirements and Chromium. The package includes all four synthetic shops. The test itself sees the cart through the browser and never reads a build label, product catalog or expected price from the server.

## Review and export

From a [configured checkout](../README.md#run-the-experiment), run `uv run --frozen python -m bugreplay export --quantity 2`. The preview prints the exact plan and an approval command. Check the quantity, button sequence and the two reading references. Run that command if the preview is correct. Use 1, 2 or 3 as the quantity.

Approval here confirms a built-in plan for a local four-build experiment. A different quantity or setup order changes the SHA-256. The separate [report intake](INTAKE.md) command also binds approval to the report, interpretation and selected policy. The CLI refuses mismatched approval before creating the directory or launching a browser. It does not execute imported plans, source files or downloaded ZIPs. The digest is a content identifier. It provides no user authentication or record of consent.

Each approved export gets its own ignored directory under `artifacts/`.

| File | Purpose |
| --- | --- |
| `cart-regression.zip` | Standalone test, bounded JSON input, browser helpers, synthetic shop, pinned dependencies, manifest and instructions |
| `test_removal.py` | Byte-identical copy of the test inside the ZIP for reading or code review |
| `validation.json` | Archive and test hashes, plan and assertion identities, per-build outcomes, expected and observed paise, and elapsed times |

## Replay independently

Check the ZIP hash against `archive_sha256` in the separate validation record. On Windows use `Get-FileHash .\cart-regression.zip -Algorithm SHA256`. Only run code from a source you trust. Extract the ZIP into a new folder outside the repository and follow [the bundled instructions](../bugreplay/templates/cart_v1/README.md). Keep the helpers beside the test.

For the two-unit case, running the test on the original shop should produce a `RetainedSumMismatch` for 5,200,000 paise observed against 5,000,000 expected. The partial repair should fail the same assertion at 5,100,000 paise. The reference and alternative should both pass. Switch only the `--shop-build` option. Each invocation owns a fresh loopback shop and a sandboxed Chromium session.

## What counts as validation

The [compiler](../bugreplay/export.py) revalidates the plan and packages a fixed list of reviewed files. Only `case.json` and `manifest.json` vary with the plan. The test interprets the typed operations, checks the starting amounts, confirms the exact retained line and sums its visible merchandise in integer paise. The final assertion tests correct behavior. The [live report](PLANS.md#reading-the-evidence) separately describes whether the original unchanged-total symptom occurred.

The [validator](../bugreplay/replay.py) checks the saved bytes against the generated ZIP. It extracts the in-memory copy into a separate temporary directory per build. Python runs in isolated mode with third-party pytest plugin discovery disabled. The validator uses the current interpreter's installed dependencies. The independent setup above checks installation from the bundled pins.

A result must identify the right test, plan and rule. Only an exact `RetainedSumMismatch` at the final check with unequal amounts and pytest exit code 1 counts as an assertion failure. A pass requires equal amounts and exit code 0. The test hook records results only after successful teardown. Setup errors, timeouts, unrelated assertions and missing records cannot validate a case.

The record starts as `unvalidated` and is replaced after each build. It changes to `validated` only when the expected pattern holds on all four builds, the expected subtotal agrees across builds and both saved copies still match. A 75-second subprocess timeout applies per build. This check uses local processes, with no separate container or process-tree watchdog. The checks cover authored fixtures only. They do not measure accuracy on unseen reports.
