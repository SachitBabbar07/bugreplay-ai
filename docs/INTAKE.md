# From a report to a reviewed regression

The default deterministic planner reads a redacted English report and proposes one local cart test. Planning works offline. An unnamed preview starts no browser, creates no artifacts and calls no model. The [optional local model](MODEL.md) can propose two fields using the same cart policy. Only the explicit approval command starts the [export and validation workflow](EXPORT.md).

## Try one missing detail

Run these PowerShell commands after [setup](../README.md#run-the-experiment).

```powershell
$report = 'The merchandise subtotal in my basket did not update.'
$report | uv run --frozen python -m bugreplay intake
$report | uv run --frozen python -m bugreplay intake --answer action=remove_line
```

The planner asks which action triggered the issue. Confirming whole-line removal yields a proposal for one mouse because the report names no product or quantity. Choosing `--answer action=decrease` stops at the policy boundary. Decreasing a quantity and removing an entire line require different checks.

For machine-readable output, add `--json` to a preview. A valid preview returns one of three states.

| State | What to do next |
| --- | --- |
| `needs_clarification` | Read the one question and choose a listed value. Repeat the same input, retaining earlier answers and appending `--answer field=value`. |
| `unsupported` | Read the reason. This report has no runnable proposal. |
| `review_required` | Inspect the interpretation, default choices, policy, ordered actions and four target aliases. If correct, repeat the input and answers with `--approve` and the displayed review digest. |

For example, `The total is stuck.` first needs the surface. With `--answer surface=cart` the next question asks about the action. With `--answer action=remove_line` appended, the next question distinguishes the merchandise subtotal from an order total. Add `--answer amount=subtotal` only if that matches the report. A stale or unsolicited answer cannot replace an already detected fact.

## What the rule covers

The current [catalog](../bugreplay/planning/catalog.py) supports one versioned policy. Remove the entire Arc Mouse line and retain one Field Laptop. The quantity is one to three mice on that line. Unspecified products use the mouse as a synthetic example. An unspecified count defaults to one. A plural count without a number needs clarification. The subtotal is merchandise in INR without adjustments.

The planner distinguishes an unchanged amount from a general request to check the sum. A report describing a correct decrease can still request a check. An ambiguous attempt such as clicking Remove requires clarification about whether the line disappeared. The browser must independently confirm removal and the retained row before the numeric check. A line that remained visible requires a different policy.

Each fact records its source as `report`, `answer`, `default` or `model`. A fact extracted from a report includes a zero-based character span with an exclusive end. Spans refer to decoded text after removing a UTF-8 byte order mark and trailing line endings. The JSON contains normalized choices and offsets, without the original wording or a predicted verdict.

## Edit a draft

Use a short, non-sensitive name for each incident. Compare the first two setup actions in these previews.

```powershell
$report = 'The cart subtotal stayed the same after I removed two mice.'
$report | uv run --frozen python -m bugreplay intake --draft cart-7
$report | uv run --frozen python -m bugreplay intake --draft cart-7 --first-add mouse
```

The second preview adds the mouse before the laptop. The quantity and removal rule stay fixed. To approve it, repeat the first command with `--approve` and the second preview's digest. Omit `--first-add` when approving. Use `--first-add laptop` on another preview to restore the original order. This creates a third revision, so the first approval stays invalid. The model path supports the same edits with `--resume`.

The local CLI stores a name, random draft ID, revision number, fingerprint and setup choice in `artifacts/reviews.sqlite3`. A repeated preview of the same decision and setup keeps the same revision. A changed proposal, unresolved question or unsupported decision supersedes the previous runnable review. A rejected approval never updates the draft. Deleting the journal loses that history. An export records the approved revision and build set in `validation.json` outside the portable ZIP.

## Approval and limits

The review digest covers the report, resolved facts and their sources, policy, typed plan and export scope. Named drafts also bind the draft ID and revision. The CLI recomputes these before dispatch. A plan digest from `validate` or `export` cannot approve an intake review. Unnamed previews remain stateless. This local confirmation has no account identity and can be reused while the revision remains current.

Send plain UTF-8 text of up to 4,096 bytes through standard input. Only use synthetic or already redacted reports. The parser rejects some obvious links and credential markers. It is not a general redaction system. The keyword rules can miss paraphrases or misread context. Review every assumption and edit the report if the interpretation is wrong. No report text can set a destination, selector, script, price or expected verdict.

Invalid input, out-of-order answers and mismatched approvals exit with code 2. A completed preview exits with code 0, including a clarification or unsupported result. Read the status before offering an approval action. Keep any approved run's evidence local.
