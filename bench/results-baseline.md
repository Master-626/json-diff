# json-diff vs jd — baseline-0.2.1-63f09be

json-diff 0.2.1 (Python 3.13.5, Click 8.5.1, Rich 15.0.0) and jd 2.5.0 on Linux-6.12.115+-x86_64-with-glibc2.41.

jd SHA-256 `785dbbb8af613269539de952f7444f66f7cfbeb886c037495c4f0b2c3680db27`

Median wall time over **15 runs per command**. These tiny synthetic inputs emphasize startup. Each json-diff invocation starts Python and loads Click and Rich. jd is a static Go binary. Times measure complete CLI invocations and do not isolate the diff algorithms.

Each result shows the verdict and any reported JSON Pointers. The adjacent numbers give exit code / configuration tokens / median milliseconds. NO EQUIVALENT flags a missing rule and shows how the fallback performed. An ideal pointer must be reported.

| Case | Ideal verdict | json-diff | Exit / tokens / ms | jd | Exit / tokens / ms |
|---|---|---|---:|---|---:|
| **A** Noise only | equal | OK | 0 / 2 / 73.421 | OK | 0 / 2 / 1.815 |
| **A0** Noise, no rules | `/meta/id` | OK<br>`/meta/id` | 1 / 0 / 75.008 | OK<br>`/meta/id` | 1 / 0 / 2.129 |
| **B** Ignore run ID, catch CH1 → CH9 | `/channels/0/id` | OK<br>`/channels/0/id` | 1 / 2 / 73.876 | OK<br>`/channels/0/id` | 1 / 2 / 2.393 |
| **B2** Over-broad ignore | `/channels/0/id` | MISSED | 0 / 2 / 72.606 | NO EQUIVALENT · MISSED<br>jd has no recursive key-name ignore. Explicit DIFF_OFF paths were used. | 0 / 4 / 1.947 |
| **C** Reorder, no rules | report reorder | OK<br>`/channels/0/gain`, `/channels/0/id`, `/channels/1/gain`, `/channels/1/id` | 1 / 0 / 72.038 | OK<br>`/channels/0`, `/channels/2` | 1 / 0 / 1.953 |
| **C2** Reorder, match by id | equal | NO EQUIVALENT · FALSE POSITIVE<br>No keyed arrays. The fallback compares by index.<br>`/channels/0/gain`, `/channels/0/id`, `/channels/1/gain`, `/channels/1/id` | 1 / 0 / 72.398 | OK | 0 / 3 / 1.895 |
| **D1** Decimal drift, defaults | `/channels/0/gain` | MISSED | 0 / 0 / 73.750 | MISSED | 0 / 0 / 2.008 |
| **D2** Exact decimal drift | `/channels/0/gain` | OK<br>`/channels/0/gain` | 1 / 1 / 75.971 | NO EQUIVALENT · MISSED<br>Zero tolerance still compares binary floats. | 0 / 2 / 1.882 |
| **E** Malformed JSON | reject input (exit 2) | ERROR-HANDLING OK | 2 / 0 / 74.120 | ERROR-HANDLING OK | 2 / 0 / 2.035 |
| **F** Missing file | reject input (exit 2) | ERROR-HANDLING OK | 2 / 0 / 74.805 | ERROR-HANDLING OK | 2 / 0 / 2.076 |
| **G** Absolute tolerance 0.001 | equal | NO EQUIVALENT · FALSE POSITIVE<br>No numeric tolerance. The fallback compares by value.<br>`/channels/0/gain` | 1 / 0 / 73.232 | OK | 0 / 2 / 2.222 |
| **H** Duplicate object key | reject input (exit 2) | ERROR-HANDLING OK | 2 / 0 / 76.156 | ERROR-HANDLING BAD | 0 / 0 / 2.269 |
| **I** Duplicate channel id | reject input (exit 2) | NO EQUIVALENT · ERROR-HANDLING BAD<br>No keyed arrays. The fallback compares by index.<br>`/channels/0/gain`, `/channels/1` | 1 / 0 / 76.606 | ERROR-HANDLING BAD | 0 / 3 / 1.955 |
| **J** Scoped ignore leaks to sibling | `/other/id` | OK<br>`/other/id` | 1 / 2 / 74.875 | MISSED | 0 / 2 / 2.524 |

## Input diagnostics

First stderr line from the first run. A dash means empty stderr.

| Case | Tool | Exit | Stdout empty | Stderr |
|---|---|---:|---|---|
| E | json-diff | 2 | yes | `Error: Cannot read 'response-E.json': Expecting ',' delimiter: line 2 column 1 (char 101)` |
| E | jd | 2 | yes | `2026/12/13 03:56:48 unexpected end of JSON input` |
| F | json-diff | 2 | yes | `Error: Cannot read 'missing.json': [Errno 2] No such file or directory: 'missing.json'` |
| F | jd | 2 | yes | `2026/12/13 03:56:49 open missing.json: no such file or directory` |
| H | json-diff | 2 | yes | `Error: Cannot read 'duplicate-key.json': Duplicate object key: 'a'` |
| H | jd | 0 | yes | — |
| I | json-diff | 1 | no | — |
| I | jd | 0 | yes | — |

## Reading the comparison

- C treats order as significant. jd reports edit positions in the evolving array. Its removal at `/channels/2` follows an insertion at `/channels/0`.
- C, C2, D1 and D2 use response A on the left so the run ID already matches.
- H and I require duplicate input to produce exit 2, empty stdout and a diagnostic.
- J tests only the rule form `-opts '[{"@":["meta","id"],"^":["DIFF_OFF"]}]'`. With this rule, jd 2.5.0 exited 0 with empty stdout and stderr. json-diff reported `/other/id`.

See [the benchmark guide](README.md) for rules and token counting.
