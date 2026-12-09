# DD-012 real-world pilot — 2026-12-09

**Status: PARTIAL.** The repository and benchmark evidence was audited, and a small evidence-backed pilot was run. All labels below are provisional Codex review, not independent human validation. No real-world accuracy target is passed by this pilot.

## Corpus and provenance

- 12 local public-repository clones; configured origins matched and all clones were clean at audit time.
- 150 historical documentation-change candidates. All 300 parent/commit references resolve locally; no duplicate historical candidate keys. All 150 source labels remain blank.
- The original 100-case review packet remains intact and all 100 entries are still `automatic_candidate_only`. `cases.json` remains empty.
- The checked-in `fp_review.csv` has 123 old rows, 7 duplicate rows, and 0 labels. Its candidates were created before later checker hardening. Rechecking the 40 current-finding entries in the old packet at this source revision gave 4 FALSE, 34 unverifiable, and 2 ambiguous matches. This is not a current prediction sample.
- A fresh `benchmark.real fp-sample` run at `85eb4c4539afe50ceccf1278e3120251c9f58364` produced 6 current FALSE findings across four repositories. That fresh file is saved as `current_findings_reproduced.csv`; it was not written over the legacy CSV.

See `resource_audit.json` and `legacy_packet_reconciliation.json` for repository pins and the old-packet reconciliation.

## Historical drift sample

Fifteen selected historical candidates span 12 repositories. Provisional labels: **4 drifted, 10 not drift, 1 skip**. The four positive cases were evaluated from their exact parent and corrected commits:

| Provisional drift cases | Pipeline outcome | Reason |
|---|---:|---|
| Click `docs/arguments.rst` (2 cases) | 0/2 detected | reStructuredText is not extracted |
| Gunicorn `README.rst` (Python 3 support) | 0/1 detected | reStructuredText is not extracted |
| Gunicorn `docs/content/dirty.md` (JSON vs TLV) | 0/1 detected | general prose is not extracted; miner guessed `environment_variable` because of `JSON` |

The deterministic run produced **TP 0, FN 4, recall 0/4 = 0%** (provisional labels; 95% Wilson interval 0–49.0%). The evaluator skipped no cases and found no FALSE claim on the corrected revisions. All four misses were reported as `not_extracted`, not as abstentions. The candidate-type breakdown is in `historical_run/results.md`; the reviewed semantic type for the TLV statement is `other`, while the miner guessed `environment_variable`.

## Current finding precision sample

The fresh run produced four `python_version` and two `file_path` FALSE findings. Provisional review:

| Unit | Genuine drift | False positive | Precision | 95% Wilson interval |
|---|---:|---:|---:|---:|
| Finding locations (n=6) | 4 | 2 | 4/6 = 66.7% | 30.0–90.3% |
| Unique factual assertions (n=5) | 3 | 2 | 3/5 = 60.0% | 23.1–88.2% |

The HTTPX Python 3.9 minimum appears in both README and docs/index and is grouped as one assertion in the second row. The two reviewed false alarms are MkDocs example/generated paths. The three unique confirmed mismatches are Black's development Python minimum, HTTPX's minimum Python version, and Rich's minimum Python version.

False-discovery proportion is 2/6 (33.3%) by location or 2/5 (40%) by unique assertion. These are small provisional sample ratios, not estimates for arbitrary repositories.

## Metric boundaries and blueprint comparison

No combined confusion matrix or F1 is reported: the historical sample contains only provisional drift-positive labels, and the separate current sample contains only predicted FALSE findings. There are no true-negative controls, no full claim denominator, and no severity field in the sampled finding records. High-severity precision/recall, false-positive rate, deterministic overall coverage, abstention rate, and production latency are therefore unavailable.

The documented blueprint goals are 75% recall, 85% high-severity precision, and 60% findings resolved without LLM. This pilot cannot assess those acceptance goals: it has zero independent human labels, only four provisional historical positives, and no severity or overall coverage denominator. Its provisional point estimates (0/4 historical recall and 4/6 current precision) are below the first two targets, but are not target-validation results.

## Representative findings

- **Historical miss:** Click's `@click.argument('--src', ...)` did not match the callback parameter `src`; current core did not extract the `.rst` example.
- **Historical miss:** Gunicorn's Markdown said JSON while the pinned source already used TLV; this prose claim was not extracted.
- **Current correct finding:** HTTPX and Rich metadata requires Python >=3.10 while their docs say Python 3.9+ and 3.8+, respectively.
- **Current false finding:** MkDocs documentation describes build-generated artifacts and hypothetical documentation files, not files that must already exist in its source checkout.

## DD008 evidence preservation

The existing live Ollama reports and four-case diagnostic artifacts were inspected, parsed, and scanned for common private-key, GitHub-token, and credential-assignment patterns; none matched. Their original hashes are recorded in `results.json`. They remain untracked and are excluded from this commit. DD008's conclusion remains: live inference worked, added no verification coverage, and must stay optional and experimental.

## Reproduce

From the repository root in PowerShell:

```powershell
$env:PYTHONPATH = ".;apps/api/src;packages/core/src;packages/cli/src;apps/mcp/src"
python -m benchmark.real fp-sample --max 150 --out benchmark/results/dd012/pilot-20261209/current_findings_reproduced.csv
python -m benchmark.real evaluate --cases benchmark/results/dd012/pilot-20261209/historical_cases.json --out benchmark/results/dd012/pilot-20261209/historical_run
```

The source CSV labels and prior packet were not edited. The independent-review packet is `independent_review_packet.json`; completing an independent review is still required before making real-world accuracy claims.
