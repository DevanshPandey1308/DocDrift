# DD-012 real-world accuracy evaluation

Status: **UNMEASURABLE** — zero independently reviewed benchmark cases across 12 configured local repositories.

The pinned review packet contains 60 historical documentation-change candidates and 40 current FALSE-finding candidates. None is labeled as ground truth.

## Real-world metrics

TP, FP, FN, TN, precision, recall, F1, high-severity precision/recall, coverage, abstention, extraction failure, false positives per repository, and verified-correction correctness are **not available**. Their denominators are zero; they are null, not zero-percent scores.

## Limits and next action

Only 12 configured local repositories are available (target: about 20). A bounded GitHub connectivity probe failed at DNS resolution, so no repositories were fetched. The current label columns are blank and the historical case set is empty. Independent human review is required before cases can be built and scored.

The existing synthetic benchmark is a different population and is not substituted for real-world accuracy. Blueprint accuracy targets cannot be assessed from this unlabeled corpus.

See [review_packet.md](review_packet.md) and [review_packet.json](review_packet.json). Once labels are independently completed, use the documented `benchmark.real build` and `benchmark.real evaluate` commands; review current findings with `fp-score`.
