# DD-012 real-repository human review packet

Review items: 100 (60 historical candidates; 40 current FALSE findings).

All entries remain `needs_independent_review`. No entry is a human-reviewed or evidence-verified label. Historical documentation edits and current checker FALSE findings are sampling frames, not ground truth.

## Composition

- cli_flag: 9
- default_value: 11
- environment_variable: 11
- file_path: 36
- other: 11
- python_version: 22

## Review procedure

For historical candidates, compare the old documentation line with the source at `parent_sha`; use the new line and commit only as context. Label `drifted` only if source evidence proves the old claim false, `not_drift` when it is supported or the edit is unrelated, and `skip` when uncertain.

For current FALSE findings, compare the pinned documentation line with the cited source evidence. Label `real_drift` only if the claim is actually wrong, `false_positive` if it is correct or the cited evidence is irrelevant, and `unclear` otherwise.

Each item includes immutable GitHub links where available. The CSV source files remain unchanged; proposed labels in this packet must not be copied into the benchmark until a reviewer completes the comparison.

## Why no real accuracy rate is reported

The checked-in label columns are empty and `cases.json` contains no reviewed cases. The current real evaluator can therefore report no TP/FP/FN/TN, precision, recall, F1, coverage, abstention, or correction rate. Do not interpret 0/0 as 0% or as a passing score.
