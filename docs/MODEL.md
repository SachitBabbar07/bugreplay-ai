# Optional local model planning

Run one CPU inference on a redacted synthetic cart report. The default [intake command](INTAKE.md) still works without model weights or the optional Python packages. No hosted provider, paid fallback or API key is configured.

## Setup on Windows x64

Use Python 3.12 and uv from the [project setup](../README.md#run-the-experiment). The optional extra installs the CPU build of [llama-cpp-python 0.3.19](https://github.com/abetlen/llama-cpp-python/releases/tag/v0.3.19). The model is [Qwen2.5-0.5B-Instruct Q5_K_M](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/blob/9217f5db79a29953eb74d5343926648285ec7e67/qwen2.5-0.5b-instruct-q5_k_m.gguf). Its 522,186,592 bytes stay in an ignored directory. These initial downloads require internet access.

Run in PowerShell from the project root.

```powershell
uv sync --locked --extra local-model
$dir = New-Item -ItemType Directory -Path private/models -Force
$name = 'qwen2.5-0.5b-instruct-q5_k_m.gguf'
$file = Join-Path $dir.FullName $name
$revision = '9217f5db79a29953eb74d5343926648285ec7e67'
$sha = '041474553fcabfc2a2d67903f9d2c2e50bd92528e670da4f33b5d0ce6e59fd55'
if (-not (Test-Path -LiteralPath $file)) {
    $part = Join-Path $dir.FullName ([guid]::NewGuid().ToString() + '.part')
    $url = "https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/$revision/$name"
    Invoke-WebRequest -Uri $url -OutFile $part -ErrorAction Stop
    if ((Get-FileHash -LiteralPath $part).Hash -ne $sha) { throw 'Unexpected model checksum' }
    Move-Item -LiteralPath $part -Destination $file -ErrorAction Stop
}
if ((Get-FileHash -LiteralPath $file).Hash -ne $sha) { throw 'Unexpected model checksum' }
```

## Review a report

```powershell
$report = 'I tossed the mouse out of my cart. The subtotal never budged.'
$result = $report | uv run --frozen --extra local-model python -m bugreplay intake --local-model --json | ConvertFrom-Json
$result.call
$result.decision | ConvertTo-Json -Depth 12
```

Check `decision.status`. The model mode wraps the usual decision with a model ID, prompt version, call record and, if resumable, a token. Inspect the proposed rule, facts, assumptions, quantities, actions and target builds. Only after reviewing a `review_required` decision, run the following to export and validate.

```powershell
$report | uv run --frozen python -m bugreplay intake --resume $result.resume --approve $result.decision.approval_sha256
```

For a missing action, use the question's listed choices. For example, if the action really was whole-line removal, answer the question as follows.

```powershell
$report = 'The cart subtotal stayed the same.'
$first = $report | uv run --frozen --extra local-model python -m bugreplay intake --local-model --json | ConvertFrom-Json
$first.decision
$report | uv run --frozen python -m bugreplay intake --resume $first.resume --answer action=remove_line
```

Retain the same input, token and any answers in order when continuing. The resume token contains two labels and a digest bound to the report, model and prompt. Resumption runs validation again without loading the model. It records no additional call. Any edited report needs a new review. Tokens identify interpretations and do not authenticate a reviewer or prove where an interpretation originated.

## Limits and failure behavior

- A single [provider request](../bugreplay/planning/provider.py) uses [schema-constrained generation](https://llama-cpp-python.readthedocs.io/en/latest/#json-schema-mode) for two labels. The action can be whole-line removal, missing or other. The symptom can be unchanged, a general sum check or missing. A second, strict parser rejects malformed JSON, duplicate fields, unexpected values and extra keys.
- The [planner](../bugreplay/planning/model.py) checks text spans and includes a small set of additional phrases for model suggestions. Missing support leads to clarification. A contradiction can stop planning. Quantities, products, selectors, prices, build choices and verdicts never come from model output. The same approved cart rules and typed steps govern both intake modes.
- The local worker checks the model file hash, runs in a separate Python process and has a 35-second timeout. Report text travels through stdin. Only the pinned model is configured. The runner starts only after approval. Use already redacted examples. Local execution is not an operating-system sandbox.
- Each new CLI request reserves one call, up to 1,984 input and 64 output tokens, and a zero provider-fee budget. The ledger reconciles reported usage, rounds estimated fees up in micro-US dollars and keeps the reservation if usage is unknown. Zero represents local provider fees only. Power and machine costs are excluded. The ledger is in memory for one planning session. Starting a new CLI request creates a new ledger.
- `call.status` records the provider result. A received reply can still produce `decision.status = planning_failed` if a label conflicts with the report. Timeouts, missing weights, invalid replies, missing usage and exhausted budgets stop without a browser run or automatic retry. Exit code 3 indicates a planning failure. Repeat the original `intake` command without model options for the deterministic path.

The local model is small and can misread negation, guess missing details or propose a general sum check for an unchanged subtotal. The development examples exercise the integration. They do not measure accuracy on unseen reports.
