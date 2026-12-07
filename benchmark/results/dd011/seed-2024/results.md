# Deterministic DocDrift synthetic benchmark

Seed: `2024`<br>
Repos: `60`; statements: `1080`<br>
Case latency p50/p95: `27.92` / `46.029` ms
Measured CLI runtime: `1871.507` ms total; `31.192` ms per case<br>
Dataset SHA-256: `dd2a54c2850d98181d6890de35b7d9fcb3a317265e9c7e874230768717702018`<br>
Engine SHA-256: `86954dc4e5e79370af3c965988b72c5fcaff501a2d6920495fa9d5f2adba0c1a`; source revision: `cd859c86cc1cff4a9e37718316945cfea89af703`
Harness SHA-256: `e464f270f8318fd778695862914c7d3e6026c13d389e0e8139648fda4ff1086c`

## Overall

| System | TP | FP | FN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|
| DocDrift | 126 | 0 | 24 | 1.0 | 0.84 | 0.913043 |
| N1 flag-all-mentions | 93 | 410 | 57 | 0.184891 | 0.62 | 0.28484 |

### Per claim type

| Group | Statements | TP | FP | FN | Precision | Recall | F1 | Extracted | Abstain (correct) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| cli_flag | 240 | 11 | 0 | 0 | 1.0 | 1.0 | 1.0 | 0.75 | 0.0 |
| default_value | 480 | 55 | 0 | 22 | 1.0 | 0.714286 | 0.833334 | 0.66875 | 0.0 |
| environment_variable | 120 | 8 | 0 | 0 | 1.0 | 1.0 | 1.0 | 1.0 | 0.0 |
| file_path | 60 | 12 | 0 | 2 | 1.0 | 0.857143 | 0.923077 | 1.0 | 0.0 |
| function_signature | 60 | 20 | 0 | 0 | 1.0 | 1.0 | 1.0 | 1.0 | 0.0 |
| python_version | 60 | 7 | 0 | 0 | 1.0 | 1.0 | 1.0 | 1.0 | 0.0 |
| route | 60 | 13 | 0 | 0 | 1.0 | 1.0 | 1.0 | 1.0 | 0.0 |

### Per phrasing category

| Group | Statements | TP | FP | FN | Precision | Recall | F1 | Extracted | Abstain (correct) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| canonical | 420 | 82 | 0 | 2 | 1.0 | 0.97619 | 0.987952 | 1.0 | 0.0 |
| decoy | 60 | 0 | 0 | 0 | null | null | null | 0.35 | null |
| decoy_third_party | 240 | 0 | 0 | 0 | null | null | null | 0.75 | null |
| natural_supported | 240 | 44 | 0 | 0 | 1.0 | 1.0 | 1.0 | 1.0 | 0.0 |
| paraphrase_named | 60 | 0 | 0 | 11 | null | 0.0 | null | 0.0 | 0.0 |
| unsupported_prose | 60 | 0 | 0 | 11 | null | 0.0 | null | 0.0 | 0.0 |

### Per mutation operator

| Group | Statements | TP | FP | FN | Precision | Recall | F1 | Extracted | Abstain (correct) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| add_param | 208 | 13 | 0 | 0 | 1.0 | 1.0 | 1.0 | 0.778846 | 0.0 |
| change_default | 179 | 55 | 0 | 18 | 1.0 | 0.753425 | 0.859375 | 0.776536 | 0.0 |
| change_requires_python | 104 | 7 | 0 | 0 | 1.0 | 1.0 | 1.0 | 0.798077 | 0.0 |
| delete_directory | 27 | 0 | 0 | 2 | null | 0.0 | null | 0.740741 | 0.0 |
| delete_file | 194 | 12 | 0 | 0 | 1.0 | 1.0 | 1.0 | 0.783505 | 0.0 |
| rename_env_read | 126 | 8 | 0 | 0 | 1.0 | 1.0 | 1.0 | 0.785714 | 0.0 |
| rename_flag | 171 | 11 | 0 | 0 | 1.0 | 1.0 | 1.0 | 0.777778 | 0.0 |
| rename_param | 96 | 7 | 0 | 4 | 1.0 | 0.636364 | 0.777778 | 0.770833 | 0.0 |
| rename_route | 189 | 13 | 0 | 0 | 1.0 | 1.0 | 1.0 | 0.798942 | 0.0 |

## Coverage and conservative outcomes

- High-severity claim types: `cli_flag, environment_variable, file_path, function_signature, python_version, route`; TP `71`, FP `0`, FN `2`, precision `1.0`, recall `0.972603`.
- Overall deterministic coverage (all labeled statements): `658/1080` (`0.609259`).
- Supported-phrasing deterministic coverage (correct/drifted canonical and natural_supported only): `658/660` (`0.99697`).
- Abstained statements: `203/1080` (`0.187963`); not extracted: `219/1080`.
- False positives per synthetic repository/simulated PR: `0/60` (`0.0`).
- A simulated repository case is treated as one simulated PR; these are not live PR latency or real-world rates.

## Failure causes

### False positives


### False negatives

- not_extracted: 22
- unverifiable: 2

## Limitations

- The dataset is synthetic and template-generated; these metrics indicate harness behavior, not real-world accuracy.
- Per-category recall shows where the extractor does not look; a real-repository dataset is still pending.
- Blueprint targets are goals and are not benchmark results.
- N1 is deliberately generous: it flags mentions in mutated cases and never flags unmutated controls.
- High-severity metrics follow the worker's breaking-severity claim-type mapping; this is a synthetic proxy.
- Overall deterministic coverage uses all labeled statements; supported-phrasing coverage uses only correct/drifted canonical and natural_supported statements.
- False positives per case and per simulated PR use one synthetic repository case as one simulated PR.
