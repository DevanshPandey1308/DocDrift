# Deterministic-engine benchmark

This package generates small, reproducible repositories, runs the shipped
DocDrift CLI in JSON mode, and reports precision, recall, F1, extraction,
abstention, supported-claim coverage, and high-severity metrics. The harness
uses the Python standard library and the core dependencies already required by
DocDrift. Synthetic results are not human-labeled real-repository results and
must not be presented as production accuracy.

Deterministic coverage has two distinct denominators. `deterministic_coverage_overall`
is the share of **all labeled statements** with a conclusive `true` or `false`
verdict. `deterministic_coverage_supported` is the share of only correct/drifted
statements in the `canonical` and `natural_supported` phrasing categories with
such a verdict. The latter excludes unsupported prose, named paraphrases, and
decoys by design, so it is not overall coverage. Abstentions and missing findings
are not conclusive in either measure. Extraction rate is reported separately and
includes findings that are unverifiable. Neither coverage score is the blueprint's
workflow-level share of findings resolved without LLM assistance: this synthetic
benchmark does not execute or measure that production workflow.

## Run it

From the repository root, with the core and CLI dependencies installed and the
monorepo source paths available:

```powershell
$env:PYTHONPATH = ".;apps/api/src;packages/core/src;packages/cli/src;apps/mcp/src"
python -m benchmark.harness generate --seed 1337 --repos 60
python -m benchmark.harness run --seed 1337 --repos 60
python -m benchmark.harness check --baseline benchmark/baseline.json --tolerance 0.02
```

`generate` defaults to seed `1337` and 60 repositories. It replaces only the
generated `benchmark/datasets/synthetic/` directory. Repeating the same seed
and repository count produces byte-identical dataset files. `run` defaults to
`benchmark/results/latest` and prints progress after every ten repositories.
It writes `results.json`, `results.md`, and `failures.csv`; the Markdown report
is also copied to `benchmark/results/latest.md`. `--write-baseline` stores
overall precision/recall and per-claim-type recall in `benchmark/baseline.json`
without timestamps or latency. `check` compares those values to the most
recent results and exits 1 when any current metric is below its baseline by
more than the tolerance.

For a comparable multi-seed evaluation, generate a fresh dataset per seed and
write each run to a distinct output directory. Do not update the baseline just
because a new evaluation was run. The benchmark results committed under
`benchmark/results/dd011/` record the exact seeds, generator version, dataset,
harness and deterministic engine SHA-256 fingerprints, source revision, Python version,
and scoring definitions in `results.json`; the sibling Markdown and CSV files
are generated from that same result. `benchmark/results/latest.md` is only a
convenience view and is overwritten by each run.

Options `--dataset-root` and `--out` are available on `generate` and `run` to
use temporary datasets or output directories. `check` also accepts `--out`.

## Dataset format (schema version 1)

Generator version 3 preserves the original seeded statements and appends four
third-party decoy commands from an independent `Random(seed + 1)` stream. The
new `delete_directory` mutation uses an independent `Random(seed + 2)` stream
so it does not perturb existing seeded statement values or the v2 mutation
stream. The same decoys occur in mutated and unmutated controls. Each case has a normal
repository tree and a manifest:

```text
benchmark/datasets/<name>/<case_id>/
  repo/                 # source, docs, metadata and referenced files
  manifest.json
```

The manifest is UTF-8 JSON with this shape:

```json
{
  "schema_version": 1,
  "generator_version": 3,
  "case_id": "case-0000",
  "mutated": false,
  "statements": [
    {
      "path": "docs/README.md",
      "line": 12,
      "claim_type": "default_value",
      "category": "canonical",
      "label": "correct",
      "subject": "timeout",
      "operator": null,
      "text": "The default timeout is 30."
    }
  ]
}
```

`path`, one-based `line`, and `text` must point to the exact line in the case
repository. Supported claim types are `default_value`, `function_signature`,
`cli_flag`, `environment_variable`, `file_path`, `python_version`, and `route`.
Categories are `canonical`, `natural_supported`, `unsupported_prose`,
`paraphrase_named`, `decoy`, and `decoy_third_party`. Labels are `correct`,
`drifted`, and `decoy`. An operator names the source-code mutation responsible
for a drifted statement; otherwise it is null. A v2 case has 18 statements
with one statement per line: the original 14 plus four third-party decoys,
including `pytest --cov`, `HTTP_PROXY`, `pip install -e .`, and
`docker run --rm`. Hand-mined real-repository cases can use the same schema.

The `delete_file` operator leaves its `reference/` parent directory in place,
adding a sibling README when needed. In v2, deletion removed the only file in
that directory, so the parent disappeared and did not model a typical file
deletion. The separate `delete_directory` operator removes the full directory
that contained the referenced file. It is recorded as drifted; the current
engine is expected to abstain on that unanchored path, so its recall is
reported separately from the hard `delete_file` recall gate.

The seeded generator includes at least six phrase templates each for
unsupported prose, named paraphrases, and the original decoys. Roughly 35% of generated
repositories are unmutated negative controls. Mutations change code, not docs,
using default changes, parameter/flag/environment/route renames, parameter
addition, file deletion, and Python-version changes.

## Metrics

A statement is predicted drifted only when any finding on its line is `false`.
The positive ground-truth label is `drifted`; negative labels are `correct` and
`decoy`. TP = drifted + false verdict; FP = negative + false verdict; FN = any
drifted statement without a false verdict (including true, `unverifiable`, and
not extracted); TN = negative + true verdict. Abstentions are never counted as
TP. Negative abstentions are also reported separately rather than being
described as confirmed TN. Precision is TP/(TP+FP); recall is TP/(TP+FN); F1 is
their harmonic mean. A zero denominator yields null. Extraction counts any
finding on the statement line; non-extraction and `unverifiable` are reported
separately, including the overall and drifted/negative abstention rates.

Deterministic coverage is the share of canonical and `natural_supported`
correct/drifted statements with a conclusive true/false verdict; unsupported
phrasing stays visible in the per-category metrics. The high-severity proxy
uses the worker's `breaking` claim-type mapping: function signatures, CLI
flags, environment variables, routes, paths, and Python versions. A generated
repository case is one simulated PR; FP-per-case and FP-per-simulated-PR both
use that denominator and are not live comment counts. Runtime and p50/p95
measure only deterministic CLI analysis per generated case, excluding data
generation, webhook delivery, queueing, GitHub publication, and dashboard work.
Results include overall, per-claim-type, per-category, per-operator,
claim-type-by-category, and claim-type-by-label metrics.

N1, `flag-all-mentions`, flags a statement when its subject appears among
symbols or repository paths in the code of a mutated case. It deliberately
flags nothing in unmutated cases, making it a generous baseline. FP/FN details
are listed in `failures.csv`.

## Limitations

This dataset is synthetic and template-generated, so its metrics indicate
harness behavior and are not evidence of real-world accuracy. Recall by
category shows where the extractor does not look. A real-repository dataset and
the blueprint's approximately 200-claim manually labeled gold set are still
pending. The blueprint goals are at least 85% high-severity precision and 75%
recall, plus at least 60% of findings resolved without an LLM. Synthetic
metrics may be compared descriptively to the numeric goals, but do not satisfy
the human-labeled/gold-set acceptance criterion. `benchmark/results/before.json` contains aggregate metrics for the v2 generator with the pre-policy engine on seeds 1337, 2024, and 777.
`benchmark/results/triage.md` records seed-1337 failure classifications. The
independent label audit checks generated statements against code using
standard-library AST/regex/TOML handling; it does not establish coverage for
arbitrary prose or repositories.

## Offline real-repository evaluation

The real-repository pipeline is standard-library-only and never clones or fetches
repositories. Place configured local clones under `benchmark/real/repos/`
(`repos.json` lists their GitHub URLs for attribution). It mines reviewed
documentation changes, builds fixed-revision cases, and scores the shipped core
engine:

```powershell
$env:PYTHONPATH = ".;apps/api/src;packages/core/src;packages/cli/src;apps/mcp/src"
python -m benchmark.real mine
# Review candidates.csv using REVIEW.md; fill human_label with drifted, not_drift, or skip.
python -m benchmark.real build
python -m benchmark.real evaluate
# Independently review current FALSE findings:
python -m benchmark.real fp-sample
# Fill fp_review.csv with real_drift, false_positive, or unclear.
python -m benchmark.real fp-score
```

Mining is limited to recent non-merge commits and selected README/docs text
files, with deterministic per-type balancing and caps. Evaluation archives the
parent and fixed commits into ignored snapshots; it does not run repository
code. Results and confirmed documentation bugs are written under
`benchmark/results/real/`.

Interpret these metrics cautiously. The mined sample is selection-biased toward
documentation changes maintainers noticed; mined lines are not random. Recall
applies only to reviewed mined lines, precision is measured only over sampled
`FALSE` findings, labels can be noisy, and small sample sizes are descriptive
counts rather than reliable rates. These figures are not an acceptance claim
for arbitrary repositories.

### DD-012 real-world evaluation status

The real-repository corpus currently has 12 configured local clones, 150 mined
historical candidates and 123 sampled current `FALSE` findings. The historical
candidate labels and false-finding labels are blank, and `cases.json` has zero
reviewed cases. A bounded GitHub connectivity probe failed at DNS resolution;
the corpus was not expanded. Consequently, no real-world TP/FP/FN/TN, precision,
recall, F1, coverage, abstention, extraction-failure, per-repository false
positive, or correction-correctness metric is available. Empty denominators are
reported as null, never as zero or as a passing score.

Generate a deterministic, stratified packet of 60 historical candidates and 40
current false findings for independent human review:

```powershell
$env:PYTHONPATH = ".;apps/api/src;packages/core/src;packages/cli/src;apps/mcp/src"
python -m benchmark.real review-packet
```

The packet is written to `benchmark/results/dd012/review_packet.json` and
`review_packet.md`, with immutable revision links and explicit review status.
Each entry remains `needs_independent_review`; candidate generation, a DocDrift
prediction, or an LLM judgment is not a human or evidence-verified label. The
accompanying `results.json`/`results.md` record null accuracy metrics and the
reason. Review labels in the source CSVs, then use `build` and `evaluate` for
historical recall, and `fp-score` for an independently reviewed precision
sample. These are separate selected samples and must not be combined into a
single accuracy rate without a paired, explicitly labeled case set. The
approximately 200-case blueprint gold set and its accuracy targets remain
unverified until adequate independent labels exist.

#### DD-012 pilot and candidate freshness

The 2026-12-09 pilot is recorded separately in
[`benchmark/results/dd012/pilot-20261209/`](results/dd012/pilot-20261209/).
It contains provisional AI-assisted labels and scored evaluations; none are
independent human labels. The original review packet and null-metric report are
preserved. The audit found that the checked-in `fp_review.csv` was generated
before later checker hardening and its 40-item packet sample does not reproduce
as current FALSE findings. Before starting a new review, generate a fresh sample
to a separate file so existing review labels are not overwritten, then pass that
file explicitly to `review-packet`:

```powershell
$env:PYTHONPATH = ".;apps/api/src;packages/core/src;packages/cli/src;apps/mcp/src"
python -m benchmark.real fp-sample --max 150 --out benchmark/results/dd012/current-fp-review.csv
python -m benchmark.real review-packet --fp-review benchmark/results/dd012/current-fp-review.csv
```

Record the DocDrift source revision with the sample. Candidate files and packet
items are not current predictions unless `fp-sample` reproduces them at that
revision. Keep provisional labels separate from human-reviewed labels and do
not use them to claim that the blueprint's accuracy targets have been met.

## Optional local LLM evaluation

The optional Ollama adapter has a separate 36-case synthetic controlled
comparison. It runs the production extraction, deterministic checker, evidence
selection, grounding gate and verification orchestration with and without the
local model. See [`benchmark/llm/README.md`](llm/README.md) for the fixed labels,
reproduction command, metric definitions and current live-inference status. This
controlled set is not a human-labeled real-repository benchmark.

Its live report includes positive-class recall, overall coverage, answerable
accuracy/coverage, and abstentions on expected-true and expected-false cases.
Use `--diagnostic --case <case-id>` for a bounded selection of up to six cases;
the runner checkpoints incomplete work and writes unique run artifacts without
overwriting earlier results.
