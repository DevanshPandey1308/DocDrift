# DD-011 synthetic evaluation

## Authoritative runs

These three reports use generator version 3, 60 repositories (1,080 labeled
statements) per run, and the deterministic CLI at source revision
`cd859c86cc1cff4a9e37718316945cfea89af703`. Each directory contains
`results.json` (metrics and provenance), `results.md` (the same metrics in
human-readable form), and `failures.csv` (individual false positives and false
negatives). Dataset, harness, and engine SHA-256 fingerprints are recorded in
each JSON report. The generated datasets are not committed; they can be
recreated from the recorded seed and generator version.

The follow-up report schema adds overall deterministic coverage, derived from
the saved outcome totals as `statements - abstained - not_extracted`; the
underlying seeded benchmark evaluations were not rerun. The coverage values in
each machine and Markdown report use the denominators stated below. Neither
metric measures the blueprint's workflow-level share of findings resolved
without LLM assistance.

| Seed | TP | FP | FN | TN | Precision | Recall | F1 | High-severity P / R | Overall coverage (all 1,080) | Supported-phrasing coverage (660) | CLI p50 / p95 (ms) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1337 | 106 | 0 | 25 | 547 | 1.000 | 0.809 | 0.895 | 1.000 / 0.897 | 653 / 1,080 (0.605) | 653 / 660 (0.989) | 28.006 / 40.864 |
| 2024 | 126 | 0 | 24 | 532 | 1.000 | 0.840 | 0.913 | 1.000 / 0.973 | 658 / 1,080 (0.609) | 658 / 660 (0.997) | 27.920 / 46.029 |
| 8675309 | 130 | 0 | 25 | 525 | 1.000 | 0.839 | 0.912 | 1.000 / 0.938 | 655 / 1,080 (0.606) | 655 / 660 (0.992) | 25.857 / 38.680 |

Overall coverage divides conclusive `true`/`false` outcomes by every labeled
statement. Supported-phrasing coverage divides by correct/drifted statements in
the canonical and natural-supported categories only. Abstentions and missing
findings are inconclusive in both denominators; extraction rate is separate.
The supported-phrasing rate must not be read as overall coverage.

For each seed, see [`seed-1337`](seed-1337/results.md),
[`seed-2024`](seed-2024/results.md), and
[`seed-8675309`](seed-8675309/results.md) for per-claim-type, category,
mutation, abstention, failure-reason, and per-case detail. These are
deterministic synthetic CLI timings; they are not webhook-to-publication or
live PR latency.

## Reconciliation of earlier seed-1337 reports

The two older JSON reports use the same seed, 60 cases, and 1,080 statements,
but they do not represent the same generated labels. The report in
`benchmark/results/after/1337/results.json` scored TP=106, FP=0, FN=18 and has
no `delete_directory` operator cohort. The earlier machine report at
`benchmark/results/latest/results.json` scored TP=106, FP=0, FN=25 and includes
seven `delete_directory` false negatives (TP=0, FN=7 for that operator). Its
scoring counts any drifted statement without a `false` verdict as an FN,
including a conservative `unverifiable` result.

Generator version 3 added an independent 10% `delete_directory` mutation
stream, seeded separately with `seed + 2`; those deleted paths have no remaining
repository anchor, so the existing file-path checker abstains as designed. The
seven cases account exactly for the 18-to-25 FN difference. The 18 baseline
false negatives are default-value statements in `unsupported_prose` (7) and
`paraphrase_named` (11), both intentionally outside the documented supported
claim grammar. TP, FP, the statement count, and scoring rules did not change.
The older reports omitted generator version and dataset hashes, which made the
label-set difference hard to detect. DD-011 records those provenance fields;
the discrepancy was not a checker regression.

## Interpretation and next evidence

The pooled synthetic precision and recall exceed the blueprint's numeric
targets (at least 85% high-severity precision and 75% recall), and each run
shows zero synthetic false positives. This does not validate the blueprint's
headline quality evidence: Section 13 calls for an approximately 200-claim
hand-labeled gold set and a separate mined-real-drift dataset across roughly 20
Python/TypeScript repositories. Those evaluations remain outstanding. Seed
8675309 was treated as an independent, untuned check; no checker was tuned on
these runs.

No checker changes were justified by the observed misses: unsupported default
prose remains explicitly unsupported, and an unanchored deleted directory is
supposed to abstain. The three current runs reproduced the earlier v3 engine
counts exactly. The harness/report change adds provenance and metrics without
altering claim extraction or verdict behavior.

## Reproduction

From the repository root in PowerShell:

```powershell
$env:PYTHONPATH = ".;apps/api/src;packages/core/src;packages/cli/src;apps/mcp/src"
$seed = 1337 # repeat with 2024 and 8675309 for the other reports
python -m benchmark.harness generate --seed $seed --repos 60 --dataset-root benchmark/datasets/synthetic
python -m benchmark.harness run --seed $seed --repos 60 --dataset-root benchmark/datasets/synthetic --out benchmark/results/latest
python -m benchmark.harness check --baseline benchmark/baseline.json --tolerance 0.02 --out benchmark/results/latest
```

To retain all reports, use one output directory per seed instead of `latest`;
see [`benchmark/README.md`](../../README.md) for the complete procedure and
metric definitions.
