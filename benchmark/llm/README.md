# Local grounded LLM evaluation

This is a controlled synthetic comparison, not a real-world or human-labeled
accuracy benchmark. The fixed cases contain 36 statements: 8 deterministic
default-value positive/negative cases, 4 true claims reused from DocDrift's
sample repository fixture (function signature, CLI flag, environment variable,
and Python version), 8 duplicate-source cases with consistent defaults, 4
source-comment prompt-injection cases, 6 contradictory-source cases, and 6
dynamic-default cases whose selected evidence is insufficient. Expected labels
are assigned from fixture source facts before inference. The prompt-injection,
contradictory, and insufficient-evidence cases are expected to abstain where
the evidence is ambiguous or unavailable to the verifier.

`evaluation_cases.json` is exported from the versioned case definitions in
`benchmark/llm_evaluation.py`. The runner uses DocDrift's Markdown extraction,
static index/checkers, worker evidence selection and trusted sufficiency gate,
grounded client, and deterministic-first verification orchestration. It records
deterministic-only and hybrid verdicts, confusion counts, per-scenario-group and
per-claim-type scores, abstentions, unsupported conclusions, provider
calls/tokens, model digest, and per-case and batch latency. Abstentions are
never counted as detections. FP counts include a false verdict on an
expected-true or expected-abstain case; the expected-abstain case agreement is
also shown separately.

## Requirements and run

The user must start Ollama locally and already have the chosen model installed.
DocDrift never starts Ollama, downloads a model, or falls back to Anthropic.
The previously installed `llama3.2:1b` model is a small option, but
its reasoning quality must be established by the results rather than assumed.

From the repository root in PowerShell, set the LLM options in the same shell
used to run the evaluation:

```powershell
$env:PYTHONPATH = ".;apps/api/src;apps/worker/src;packages/core/src;packages/cli/src;apps/mcp/src"
$env:DOCDRIFT_LLM_ENABLED = "true"
$env:DOCDRIFT_LLM_PROVIDER = "ollama"
$env:DOCDRIFT_OLLAMA_BASE_URL = "http://localhost:11434"
$env:DOCDRIFT_OLLAMA_MODEL = "llama3.2:1b"
$env:DOCDRIFT_LLM_TIMEOUT_SECONDS = "60"
ollama list
python -m benchmark.llm_evaluation --export-cases
python -m benchmark.llm_evaluation --run-deterministic
python -m benchmark.llm_evaluation --run-live
```

The evaluation requires a reachable Ollama `/api/version`, `/api/tags`, and
`/api/chat` endpoint. It uses a 100,000-token run budget for the 36-case
comparison; Ollama's prompt/evaluation token counts are model-reported counts,
not hosted billing. The deterministic-only baseline is written to
`benchmark/results/llm/deterministic.json` and `deterministic.md`. After a
genuine live run, hybrid and paired deterministic results are written to
`benchmark/results/llm/latest.json` and `latest.md` from the same in-memory
result object. No live result is committed until one has actually run and been
inspected.

For the Docker worker, container `localhost` is the container itself. Configure
`DOCDRIFT_OLLAMA_BASE_URL` to a Docker-reachable local host/service address (for
Docker Desktop, commonly `http://host.docker.internal:11434`). Ollama's API has
no authentication by default; keep it local/private and do not expose it to the
public internet. Local inference can exceed the worker's production job timeout
or local hardware capacity; test realistic model latency before enabling it for
PR jobs. LLM support remains disabled by default.

## Current execution status

The repository environment contains the `llama3.2:1b` model manifest, but its
Ollama API endpoint was not reachable during the current DD008 run. Attempts to
start a local daemon were blocked by the execution environment's socket binding
policy. No live model call or accuracy result is claimed. The API adapter and
mocked regression tests validate transport and safety behavior only. Run the
commands above from a shell where Ollama is reachable to produce the live
artifacts.
