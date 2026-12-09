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

The score table reports positive-class recall for drift detection, but recall
alone does not show whether expected-true claims were resolved. It also reports
answerable accuracy and answerable coverage over cases labeled `true` or
`false`. An abstention on either such case is unresolved and counts as incorrect
for answerable accuracy. Expected-abstain cases are excluded from that
answerable denominator and reported separately. Overall coverage still uses all
cases.

## Review of the recorded llama3.2:1b run

The original `latest.json` and `latest.md` are retained unchanged. They record
36 cases, 24 model calls, zero provider exceptions, 9,429 model-reported tokens,
and 269.42 seconds elapsed. The per-case hybrid latency was 7.48 seconds mean
and 15.71 seconds p95. There were no new conclusive verdicts over deterministic
analysis.

The 24 abstentions break down as follows from the saved `hybrid_explanation`
and verification method: 9 valid model abstentions, 13 exact-quote citation
rejections, 1 unrecognized evidence-reference rejection, and 1 verification
timeout. No saved case reports malformed structured output or an evidence
sufficiency-gate rejection. The 14 citation rejections occur before a model
true/false verdict can pass the grounded validator. Because the artifact does
not save the exact request snippets or raw provider response, those details
cannot be reconstructed for the rejected calls. The `grounded_llm` method on
all 24 cases confirms each reached the LLM path with selected evidence, but
does not itself prove that the selected snippets were semantically sufficient.

The old score's 100% recall is valid for its narrow positive class: the four
expected-false drift cases were all predicted false, so `TP=4` and `FN=0`.
It does not mean every answerable claim was resolved. Of 24 cases labeled true
or false, only 12 received a conclusive verdict; 12 expected-true claims
abstained. Recomputed across the saved predictions, answerable accuracy is
12/24 (50%), answerable coverage is 12/24 (50%), and overall coverage is
12/36 (33.33%). The 12 expected abstentions were also all abstained on; no
unsupported conclusive answer was produced. Ground-truth labels were not
changed. The duplicate-source and prompt-injection cases remain labeled true
under the existing fixture policy, though the broad phrase “the default timeout”
leaves their scope less precise than the one-function deterministic cases.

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

For a small diagnostic run, name at least one and no more than six case IDs;
these are representative examples from the saved live outcomes:

```powershell
python -m benchmark.llm_evaluation --run-live --diagnostic `
  --case ambiguous-consensus-02 `
  --case prompt-injection-01 `
  --case contradictory-source-02 `
  --case insufficient-dynamic-evidence-01
```

Diagnostic-run aggregate metrics describe only that selected subset and are not
directly comparable to the complete 36-case report.

The evaluation requires a reachable Ollama `/api/version`, `/api/tags`, and
`/api/chat` endpoint. It uses a 100,000-token run budget for the 36-case
comparison; Ollama's prompt/evaluation token counts are model-reported counts,
not hosted billing. The deterministic-only baseline is written to
`benchmark/results/llm/deterministic.json` and `deterministic.md`. After a
genuine live run, hybrid and paired deterministic results are written to
`benchmark/results/llm/diagnostic-<UTC timestamp>.json` or
`run-<UTC timestamp>.json`, with a matching Markdown report. The runner never
overwrites prior live results. It checkpoints atomic `.partial.json` and
`.partial.md` files after each completed case; these remain marked incomplete
if interrupted or timed out. The overall deadline is 600 seconds by default
and can be lowered with `--overall-timeout-seconds`.

For the Docker worker, container `localhost` is the container itself. Configure
`DOCDRIFT_OLLAMA_BASE_URL` to a Docker-reachable local host/service address (for
Docker Desktop, commonly `http://host.docker.internal:11434`). Ollama's API has
no authentication by default; keep it local/private and do not expose it to the
public internet. Local inference can exceed the worker's production job timeout
or local hardware capacity; test realistic model latency before enabling it for
PR jobs. LLM support remains disabled by default.

## Current execution status

The saved live run was produced by the user in a normal Windows session and is
reviewed above. During this follow-up, `http://127.0.0.1:11434/api/version` was
unreachable from the Codex execution context, so no additional inference was
attempted. A local daemon should be started in the user's normal Windows
session; no model download is required by DocDrift.
