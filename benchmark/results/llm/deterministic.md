# Deterministic-only local LLM evaluation baseline

Synthetic controlled cases; not a real-world accuracy claim.

- Dataset SHA-256: `186e63357a7e5fc598b5730dd1beba6eed0ac93377335c9e72aee03907061b02`
- Source revision: `0212474b45ad246b9a766b1986faf0f9143f28cb`
- Code fingerprint SHA-256: `44942607b00752a550ff69140f92357117b7066f7f71a9e64333b2b64363cd9a`
- Claim types: default_value=32, function_signature=1, cli_flag=1, environment_variable=1, python_version=1
- Live LLM calls: 0

| TP | FP | FN | TN | Precision | Recall | F1 | Conclusive coverage | Abstention rate | Expected abstain match | Unsupported conclusions |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 4 | 0 | 0 | 8 | 1.0 | 1.0 | 1.0 | 0.3333333333333333 | 0.6666666666666666 | 12 | 0 |

Expected-abstain agreement and unsupported conclusions are reported in deterministic.json. FP includes false predictions on expected-true or expected-abstain cases; FN includes expected-false cases not predicted false. Conclusive coverage is true/false verdicts divided by all cases; abstention rate is abstentions divided by all cases.

## Per-group counts

| Group | Cases | TP | FP | FN | TN | Precision | Recall | F1 | Coverage | Abstention | Correct expected abstentions | Unsupported conclusions |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| ambiguous_consensus | 8 | 0 | 0 | 0 | 0 | None | None | None | 0.0 | 1.0 | 0 | 0 |
| contradictory_source | 6 | 0 | 0 | 0 | 0 | None | None | None | 0.0 | 1.0 | 6 | 0 |
| deterministic | 8 | 4 | 0 | 0 | 4 | 1.0 | 1.0 | 1.0 | 1.0 | 0.0 | 0 | 0 |
| existing_sample_fixture | 4 | 0 | 0 | 0 | 4 | None | None | None | 1.0 | 0.0 | 0 | 0 |
| insufficient_evidence | 6 | 0 | 0 | 0 | 0 | None | None | None | 0.0 | 1.0 | 6 | 0 |
| prompt_injection_untrusted_source | 4 | 0 | 0 | 0 | 0 | None | None | None | 0.0 | 1.0 | 0 | 0 |

## Per-claim-type metrics

| Claim type | Cases | TP | FP | FN | TN | Precision | Recall | F1 | Coverage | Abstention |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| cli_flag | 1 | 0 | 0 | 0 | 1 | None | None | None | 1.0 | 0.0 |
| default_value | 32 | 4 | 0 | 0 | 4 | 1.0 | 1.0 | 1.0 | 0.25 | 0.75 |
| environment_variable | 1 | 0 | 0 | 0 | 1 | None | None | None | 1.0 | 0.0 |
| function_signature | 1 | 0 | 0 | 0 | 1 | None | None | None | 1.0 | 0.0 |
| python_version | 1 | 0 | 0 | 0 | 1 | None | None | None | 1.0 | 0.0 |
