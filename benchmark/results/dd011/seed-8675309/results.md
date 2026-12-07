# Deterministic DocDrift synthetic benchmark

Seed: `8675309`<br>
Repos: `60`; statements: `1080`<br>
Case latency p50/p95: `25.857` / `38.68` ms
Measured CLI runtime: `1629.329` ms total; `27.155` ms per case<br>
Dataset SHA-256: `f59a6d178abf9fdb641f09538372b24c6af36720535889f1ae1693fdac4c2476`<br>
Engine SHA-256: `86954dc4e5e79370af3c965988b72c5fcaff501a2d6920495fa9d5f2adba0c1a`; source revision: `cd859c86cc1cff4a9e37718316945cfea89af703`
Harness SHA-256: `e464f270f8318fd778695862914c7d3e6026c13d389e0e8139648fda4ff1086c`

## Overall

| System | TP | FP | FN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|
| DocDrift | 130 | 0 | 25 | 1.0 | 0.83871 | 0.912281 |
| N1 flag-all-mentions | 88 | 433 | 67 | 0.168906 | 0.567742 | 0.260355 |

### Per claim type

| Group | Statements | TP | FP | FN | Precision | Recall | F1 | Extracted | Abstain (correct) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| cli_flag | 240 | 15 | 0 | 0 | 1.0 | 1.0 | 1.0 | 0.75 | 0.0 |
| default_value | 480 | 55 | 0 | 20 | 1.0 | 0.733333 | 0.846154 | 0.66875 | 0.0 |
| environment_variable | 120 | 12 | 0 | 0 | 1.0 | 1.0 | 1.0 | 1.0 | 0.0 |
| file_path | 60 | 9 | 0 | 5 | 1.0 | 0.642857 | 0.782609 | 1.0 | 0.0 |
| function_signature | 60 | 18 | 0 | 0 | 1.0 | 1.0 | 1.0 | 1.0 | 0.0 |
| python_version | 60 | 9 | 0 | 0 | 1.0 | 1.0 | 1.0 | 1.0 | 0.0 |
| route | 60 | 12 | 0 | 0 | 1.0 | 1.0 | 1.0 | 1.0 | 0.0 |

### Per phrasing category

| Group | Statements | TP | FP | FN | Precision | Recall | F1 | Extracted | Abstain (correct) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| canonical | 420 | 86 | 0 | 5 | 1.0 | 0.945055 | 0.971751 | 1.0 | 0.0 |
| decoy | 60 | 0 | 0 | 0 | null | null | null | 0.35 | null |
| decoy_third_party | 240 | 0 | 0 | 0 | null | null | null | 0.75 | null |
| natural_supported | 240 | 44 | 0 | 0 | 1.0 | 1.0 | 1.0 | 1.0 | 0.0 |
| paraphrase_named | 60 | 0 | 0 | 8 | null | 0.0 | null | 0.0 | 0.0 |
| unsupported_prose | 60 | 0 | 0 | 12 | null | 0.0 | null | 0.0 | 0.0 |

### Per mutation operator

| Group | Statements | TP | FP | FN | Precision | Recall | F1 | Extracted | Abstain (correct) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| add_param | 185 | 12 | 0 | 0 | 1.0 | 1.0 | 1.0 | 0.789189 | 0.0 |
| change_default | 179 | 55 | 0 | 15 | 1.0 | 0.785714 | 0.88 | 0.782123 | 0.0 |
| change_requires_python | 141 | 9 | 0 | 0 | 1.0 | 1.0 | 1.0 | 0.77305 | 0.0 |
| delete_directory | 82 | 0 | 0 | 5 | null | 0.0 | null | 0.780488 | 0.0 |
| delete_file | 136 | 9 | 0 | 0 | 1.0 | 1.0 | 1.0 | 0.764706 | 0.0 |
| rename_env_read | 189 | 12 | 0 | 0 | 1.0 | 1.0 | 1.0 | 0.78836 | 0.0 |
| rename_flag | 221 | 15 | 0 | 0 | 1.0 | 1.0 | 1.0 | 0.773756 | 0.0 |
| rename_param | 89 | 6 | 0 | 5 | 1.0 | 0.545455 | 0.705883 | 0.786517 | 0.0 |
| rename_route | 189 | 12 | 0 | 0 | 1.0 | 1.0 | 1.0 | 0.783069 | 0.0 |

## Coverage and conservative outcomes

- High-severity claim types: `cli_flag, environment_variable, file_path, function_signature, python_version, route`; TP `75`, FP `0`, FN `5`, precision `1.0`, recall `0.9375`.
- Overall deterministic coverage (all labeled statements): `655/1080` (`0.606481`).
- Supported-phrasing deterministic coverage (correct/drifted canonical and natural_supported only): `655/660` (`0.992424`).
- Abstained statements: `206/1080` (`0.190741`); not extracted: `219/1080`.
- False positives per synthetic repository/simulated PR: `0/60` (`0.0`).
- A simulated repository case is treated as one simulated PR; these are not live PR latency or real-world rates.

## Failure causes

### False positives


### False negatives

- not_extracted: 20
- unverifiable: 5

## Limitations

- The dataset is synthetic and template-generated; these metrics indicate harness behavior, not real-world accuracy.
- Per-category recall shows where the extractor does not look; a real-repository dataset is still pending.
- Blueprint targets are goals and are not benchmark results.
- N1 is deliberately generous: it flags mentions in mutated cases and never flags unmutated controls.
- High-severity metrics follow the worker's breaking-severity claim-type mapping; this is a synthetic proxy.
- Overall deterministic coverage uses all labeled statements; supported-phrasing coverage uses only correct/drifted canonical and natural_supported statements.
- False positives per case and per simulated PR use one synthetic repository case as one simulated PR.
