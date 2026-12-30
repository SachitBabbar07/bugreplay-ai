# Cart execution plans

A plan defines what to do, what to read and which readings a rule may use. It has no URL, selector, script, credentials, expected price or predicted verdict. The same plan runs on each build. The verifier calculates the amount independently.

## Example

This is the default quantity variation printed by `python -m bugreplay plan --quantity 2`.

```json
{
  "rule": "cart.remove_line.retained_sum.v1",
  "quantity": 2,
  "steps": [
    {"op": "open_shop"},
    {"op": "add", "sku": "laptop"},
    {"op": "add", "sku": "mouse"},
    {"op": "increase", "sku": "mouse"},
    {"op": "read_cart"},
    {"op": "remove_line", "sku": "mouse"},
    {"op": "read_cart"},
    {"op": "verify_removal", "before_step": 5, "after_step": 7}
  ]
}
```

The quantity is the number of mice on a single line. The step numbers start at one. Step 5 captures the two lines and their subtotal. Step 7 captures the remaining cart. Step 8 evaluates those observations. Pointing to step 6 would be invalid because clicking a button does not produce a cart reading.

## Allowed operations

| Operation | Preconditions and effects |
| --- | --- |
| `open_shop` | First step only. Open the process-owned shop and require an empty cart. |
| `add` | Add the laptop and mouse once each, in either order. |
| `increase` | Increase an existing mouse line by one, up to three units. |
| `read_cart` | Capture the visible rows, quantities, unit prices and subtotal immediately before or after removal. |
| `remove_line` | Remove the whole mouse line once. The starting quantities must match the plan. |
| `verify_removal` | Last step only. Reference the two readings in order. Report the arithmetic check and the stale-subtotal complaint separately. |

The [contract](../bugreplay/plan.py) rejects duplicate JSON keys, unknown operations, unexpected fields, string quantities, references to future steps and inconsistent transitions. Plan files must be UTF-8, at most 8,192 bytes. The general ceiling is 20 steps. This policy uses seven to nine steps. A change in order or quantity changes the plan identifier. A different JSON indentation does not. The digest identifies plan content. It does not grant permission to execute.

## Execution boundary

- The [runner](../bugreplay/browser.py) revalidates the plan and requires a live binding issued by the local shop harness before launching Chromium. Bindings expire when the shop stops.
- The [traffic policy](../bugreplay/traffic.py) allows the main page, CSS, script and catalog once each. A planned click permits one matching cart update by action and product. Unexpected requests and redirects stop the experiment. Service workers are blocked.
- Stable role names and row-scoped buttons must resolve to exactly one control. A late button may appear within the readiness window. The runner checks uniqueness again before clicking. A missing or duplicated control stops the case. New locators cannot be supplied by a plan.
- These checks are for synthetic local fixtures only. They are not a general network sandbox. A separate containment layer is required before considering other targets.

## Waiting and stopping

Each mutation requires a successful cart response and a visible cart showing the next revision with `aria-busy="false"` in the same observation. The price plays no part in deciding when to read. This keeps a transient amount from becoming a finding and lets a settled wrong price fail immediately. The runner never retries a click to obtain better evidence.

The local runner checks a 45-second case budget and a 5-second action budget at checkpoints. Browser startup has a 12-second timeout. Most browser operations have a 4.5-second timeout. Readiness waits allow up to 4 seconds, checking for cancellation every 200 ms while waiting. These limits are cooperative. An in-flight call or cleanup may finish later. There is no independent process watchdog in this version.

| Observation | Result |
| --- | --- |
| Acknowledged change without a settled cart, or ambiguous money | `INCONCLUSIVE` and `UNVERIFIED` |
| Missing or duplicate control, blocked traffic, browser crash or expired execution budget | `EXECUTION_FAILED` and `UNVERIFIED` |
| Cancellation accepted during a case, including cleanup | `CANCELLED` and `UNVERIFIED` |
| Settled cart with a changed but incorrect subtotal | `INCONCLUSIVE` for the unchanged-price symptom and `FAIL` for the amount |

The context closes before its browser. A cleanup error adds a warning and prevents a successful result. On Windows a console interrupt can disconnect the driver before it acknowledges closure. The warning stays visible even when cancellation takes precedence.

## Reading the evidence

`evidence.json` schema version 2 includes a `plans` dictionary indexed by digest. Each case under `builds` records its `plan_digest`, numbered completed events, optional `stopped_at_step`, observations, assessment and screenshot byte count. The HTML report shows a short digest in the expanded row. A comparison with inconsistent plan identities or quantities is rejected.

The CLI creates the report before starting the first case and updates it after each result. A checkpoint has a `status` of `running`, `complete`, `incomplete` or `cancelled`. Compare `recorded_cases` with `planned_cases`. Only cases with results appear in the build arrays. A complete comparison can include failing business checks. An incomplete one has an unverified case. A cancelled one keeps previous cases and any interrupted case.

The JSON and HTML files are each replaced atomically, JSON first. A forced shutdown can leave the two files one checkpoint apart or leave a `running` snapshot. Use the JSON as the record of saved cases. There is no automatic resume.

Each case has a `stop_code` for execution interruptions and a `diagnostics` summary. The runner records crash state, counts of console warnings, console errors and uncaught page errors, and up to 16 catalog or cart response labels with status codes. It discards message text, URLs, request and response bodies, headers and driver exception details. Timing and the step number remain available in the event list.

The runner attempts 1200 × 730 viewport images before and after removal. On a control mismatch or observation error, it can also save a failure frame if the local page is still available. All frames share an 8 MiB budget per case. A missing optional frame creates a warning. Screenshots contain the visible synthetic shop. Keep the evidence folder local.

## Investigate a discrepancy

Each recorded case includes an `explanation` alongside its `assessment`. The summary comes from the verifier. IDs in `explanation.evidence` are local to that case. A source ID refers to another fact in the same list. A step refers to a completed event, and a frame refers to a saved file in that case's directory.

In the two-mouse partial fix, expand the row and follow **Change**. Two mice worth ₹2,000 disappear, while the subtotal falls by ₹1,000. Follow **After** to the ₹51,000 reading, **Step 7** to the observation time or **Frame** to the screenshot. **Expected** shows the ₹50,000 retained row. An HTTP 200 records the response status alone. It cannot establish what the service calculated.

For optional analysis, complete the [local model setup](MODEL.md) and run `uv run --frozen --extra local-model python -m bugreplay compare --local-analysis`. Only a finished comparison with all cases verified is eligible. The CLI saves the full deterministic report before starting inference. An unchanged subtotal or a deduction of just one unit from a multi-unit line can trigger a request. Other cases keep `analysis` null.

The local worker receives the measured pattern and labeled numeric observations. It has no access through the prompt to the report, build name, verdict, event text or screenshots. The reply selects two different areas to inspect and cites the corresponding fact IDs. The application supplies the check descriptions, verifies the references and rejects conflicts or extra fields. Each hypothesis is an investigation lead. The service response body and internal application state would be needed to distinguish causes.

Analysis uses a separate in-memory budget for at most three calls per comparison. Each reserves up to 1,984 input and 64 output tokens with a 35-second worker timeout and zero provider fees. Unavailable weights, timeouts, invalid responses or unsupported citations leave the assessment intact. Check `analysis.status` for the outcome and `analysis.call` for usage when available.

## Test the guardrails

To explore the guardrails, edit a copy of the example so `before_step` points at step 6. Run `python -m bugreplay validate cart-plan.json`. Validation should exit with code 2 before creating artifacts. The test suite also checks that a valid plan with reversed setup order actually changes the recorded browser actions.
