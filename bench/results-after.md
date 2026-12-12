# json-diff vs jd — with-matchby-tolerance

json-diff 0.2.1 (Python 3.13.5, Click 8.5.1, Rich 15.0.0) and jd 2.5.0 on Linux-6.12.115+-x86_64-with-glibc2.41.

jd SHA-256 `785dbbb8af613269539de952f7444f66f7cfbeb886c037495c4f0b2c3680db27`

Median wall time over **15 runs per command**. These tiny synthetic inputs emphasize startup. Each json-diff invocation starts Python and loads Click and Rich. jd is a static Go binary. Times measure complete CLI invocations and do not isolate the diff algorithms.

Each result shows the verdict and any reported JSON Pointers. The adjacent numbers give exit code / configuration tokens / median milliseconds. NO EQUIVALENT flags a missing rule and shows how the fallback performed. An ideal pointer must be reported.

| Case | Ideal verdict | json-diff | Exit / tokens / ms | jd | Exit / tokens / ms |
|---|---|---|---:|---|---:|
| **A** Noise only | equal | OK | 0 / 2 / 74.726 | OK | 0 / 2 / 2.357 |
| **A0** Noise, no rules | `/meta/id` | OK<br>`/meta/id` | 1 / 0 / 75.224 | OK<br>`/meta/id` | 1 / 0 / 2.336 |
| **B** Ignore run ID, catch CH1 → CH9 | `/channels/0/id` | OK<br>`/channels/0/id` | 1 / 2 / 73.449 | OK<br>`/channels/0/id` | 1 / 2 / 2.270 |
| **B2** Over-broad ignore | `/channels/0/id` | MISSED | 0 / 2 / 73.110 | NO EQUIVALENT · MISSED<br>jd has no recursive key-name ignore. Explicit DIFF_OFF paths were used. | 0 / 4 / 2.313 |
| **C** Reorder, no rules | report reorder | OK<br>`/channels/0/gain`, `/channels/0/id`, `/channels/1/gain`, `/channels/1/id` | 1 / 0 / 75.090 | OK<br>`/channels/0`, `/channels/2` | 1 / 0 / 2.479 |
| **C2** Reorder, match by id | equal | OK | 0 / 2 / 72.438 | OK | 0 / 3 / 2.214 |
| **D1** Decimal drift, defaults | `/channels/0/gain` | MISSED | 0 / 0 / 74.000 | MISSED | 0 / 0 / 2.220 |
| **D2** Exact decimal drift | `/channels/0/gain` | OK<br>`/channels/0/gain` | 1 / 1 / 73.773 | NO EQUIVALENT · MISSED<br>Zero tolerance still compares binary floats. | 0 / 2 / 2.314 |
| **E** Malformed JSON | reject input (exit 2) | ERROR-HANDLING OK | 2 / 0 / 73.902 | ERROR-HANDLING OK | 2 / 0 / 2.329 |
| **F** Missing file | reject input (exit 2) | ERROR-HANDLING OK | 2 / 0 / 77.879 | ERROR-HANDLING OK | 2 / 0 / 2.422 |
| **G** Absolute tolerance 0.001 | equal | OK | 0 / 2 / 73.664 | OK | 0 / 2 / 1.814 |
| **H** Duplicate object key | reject input (exit 2) | ERROR-HANDLING OK | 2 / 0 / 74.541 | ERROR-HANDLING BAD | 0 / 0 / 2.085 |
| **I** Duplicate channel id | reject input (exit 2) | ERROR-HANDLING OK | 2 / 2 / 74.462 | ERROR-HANDLING BAD | 0 / 3 / 2.085 |
| **J** Scoped ignore leaks to sibling | `/other/id` | OK<br>`/other/id` | 1 / 2 / 72.732 | MISSED | 0 / 2 / 1.997 |

## Input diagnostics

First stderr line from the first run. A dash means empty stderr.

| Case | Tool | Exit | Stdout empty | Stderr |
|---|---|---:|---|---|
| E | json-diff | 2 | yes | `Error: Cannot read 'response-E.json': Expecting ',' delimiter: line 2 column 1 (char 101)` |
| E | jd | 2 | yes | `2026/12/13 03:57:04 unexpected end of JSON input` |
| F | json-diff | 2 | yes | `Error: Cannot read 'missing.json': [Errno 2] No such file or directory: 'missing.json'` |
| F | jd | 2 | yes | `2026/12/13 03:57:06 open missing.json: no such file or directory` |
| H | json-diff | 2 | yes | `Error: Cannot read 'duplicate-key.json': Duplicate object key: 'a'` |
| H | jd | 0 | yes | — |
| I | json-diff | 2 | yes | `Error: Cannot compare inputs: old document /channels index 1: duplicate 'id' value 'CH1' (first at index 0)` |
| I | jd | 0 | yes | — |

## Reading the comparison

- C treats order as significant. jd reports edit positions in the evolving array. Its removal at `/channels/2` follows an insertion at `/channels/0`.
- C, C2, D1 and D2 use response A on the left so the run ID already matches.
- H and I require duplicate input to produce exit 2, empty stdout and a diagnostic.
- J tests only the rule form `-opts '[{"@":["meta","id"],"^":["DIFF_OFF"]}]'`. With this rule, jd 2.5.0 exited 0 with empty stdout and stderr. json-diff reported `/other/id`.

See [the benchmark guide](README.md) for rules and token counting.
