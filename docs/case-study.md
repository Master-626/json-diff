# Which channel changed? A JSON regression check

In a saved instrument configuration or API response, a new run ID is routine.
A channel changing from `CH1` to `CH9` warrants a review. Both fields are named
`id`. On the same synthetic pair, `--ignore id` hid both changes (B2), while
`--ignore-path /meta/id` left just `/channels/0/id` (B).

Comparing channels by index also turns a swap into four field differences.
For gain, binary floats can lose a meaningful digit on input, while strict
equality can flag changes within an allowed error. I added `--match-by` for
channel identity and `--tolerance` for the allowed error.

## Reproduce the comparison

Run from the repo root with Click and Rich in `../venv`, the pristine
`63f09be` checkout in `../base`, and jd 2.5.0 in `../bin/jd`. Both json-diff
checkouts report `0.2.1`. New results go to a temporary directory. See the
[benchmark guide](../bench/README.md) for binary verification.

```sh
out=$(mktemp -d)
../venv/bin/python bench/compare_jd.py --json-diff-src ../base --jd ../bin/jd \
  --label baseline-0.2.1-63f09be --runs 15 \
  --out-md "$out/baseline.md" --out-json "$out/baseline.json"
../venv/bin/python bench/compare_jd.py --json-diff-src . --jd ../bin/jd \
  --label with-matchby-tolerance --runs 15 \
  --out-md "$out/after.md" --out-json "$out/after.json"
```

**C, C2, D1 and D2 deliberately use `response-A.json` on the left in both rounds.**
It shares `run-02` with the right side. Using `baseline.json` would introduce
`/meta/id` noise. In a control run with that file, both tools exited `1` on D1
for the run ID alone and still missed the gain change.

The [runner](../bench/compare_jd.py) generates G–J locally and checks exits,
paths and diagnostics on every run. **The json-diff baseline used defaults
in C2, G and I** because it lacked the new flags. Result arrows mean
[before](../bench/results-baseline.json) → [after](../bench/results-after.json).
A single exit code applies to both rounds. Exit `0` means equal under the rules,
`1` means differences and `2` means error. Times are medians over 15 fresh CLI
processes per command. Both rounds used the same jd binary.

| Case | Left → right | Rules | json-diff exit | jd exit | json-diff ms | jd ms |
|---|---|---|---:|---:|---:|---:|
| A | baseline.json → response-A.json | Run ID | 0 | 0 | 73.421 → 74.726 | 1.815 → 2.357 |
| A0 | baseline.json → response-A.json | Default | 1 | 1 | 75.008 → 75.224 | 2.129 → 2.336 |
| B | baseline.json → response-B.json | Run ID | 1 | 1 | 73.876 → 73.449 | 2.393 → 2.270 |
| B2 | baseline.json → response-B.json | All IDs | 0 | 0 | 72.606 → 73.110 | 1.947 → 2.313 |
| C | response-A.json → response-C.json | Default | 1 | 1 | 72.038 → 75.090 | 1.953 → 2.479 |
| C2 | response-A.json → response-C.json | Keyed | **1 → 0** | 0 | 72.398 → 72.438 | 1.895 → 2.214 |
| D1 | response-A.json → response-D.json | Default | 0 | 0 | 73.750 → 74.000 | 2.008 → 2.220 |
| D2 | response-A.json → response-D.json | Exact | 1 | 0 | 75.971 → 73.773 | 1.882 → 2.314 |
| E | baseline.json → response-E.json | Default | 2 | 2 | 74.120 → 73.902 | 2.035 → 2.329 |
| F | baseline.json → missing.json | Default | 2 | 2 | 74.805 → 77.879 | 2.076 → 2.422 |
| G | gain-left.json → gain-right.json | Bound | **1 → 0** | 0 | 73.232 → 73.664 | 2.222 → 1.814 |
| H | duplicate-key.json → single-key.json | Default | 2 | 0 | 76.156 → 74.541 | 2.269 → 2.085 |
| I | duplicate-id.json → single-id.json | Keyed | **1 → 2** | 0 | 76.606 → 74.462 | 1.955 → 2.085 |
| J | siblings-left.json → siblings-right.json | Run ID | 1 | 0 | 74.875 → 72.732 | 2.524 → 1.997 |

### What the rules mean

- **Default** adds no comparison flags. In C, json-diff reported four fields by index and jd reported two array edits. Both tools rejected malformed JSON (E) and a missing file (F).
- **Run ID** pairs `--ignore-path /meta/id` with jd `-opts '[{"@":["meta","id"],"^":["DIFF_OFF"]}]'`.
- **All IDs** uses `--ignore id`. The jd approximation lists `DIFF_OFF` for `/meta/id`, `/channels/0/id` and `/channels/1/id` in one `-opts` array.
- **Keyed** pairs `--match-by /channels=id` with jd `-opts '[{"@":["channels"],"^":["SET",{"setkeys":["id"]}]}]'`.
- **Exact** uses the existing `--exact-decimals`. It distinguished `0.10000000000000000` from `0.10000000000000001` at `/channels/0/gain`. The jd fallback `-precision 0` missed that difference, just like both defaults.
- **Bound** pairs `--tolerance '/channels/*/gain=0.001'` with jd's global `-precision 0.001`. G has only one gain, changing from `0.1` to `0.1004`.

## What changed

**Matching by key** lets the reorder pass in C2. Each selected array needs
unique string or integer IDs. The CLI rejects missing, invalid or duplicate
IDs before applying ignore rules. In case I, the left array contains two
`CH1` entries (gains `0.1`, `0.2`). The right array contains only the latter.
Pairing is ambiguous, so json-diff now exits `2` with a diagnostic.

Under a matched array, pointers are **report coordinates**. Removals and
matched objects keep the old indexes, even for newly added object keys.
Only a whole new array element uses the new indexes from the root. After
a reorder, a removal and an addition can share a pointer. The IDs in
`path` show which items changed.

**Absolute tolerance** lets G pass when `abs(old - new) <= bound`. The smallest
matching bound wins so a broad rule cannot relax a stricter one. Use
`--exact-decimals` at load time when the original digits matter.

The [CLI regression tests](../tests/test_path_rules_cli.py) check literal and
wildcard paths on both commands after a reorder. The full local run of
`../venv/bin/python -m pytest --cov -q` passed all 330 tests with 99.66%
coverage, including branches.

## Known limitations

- `--ignore-path` and `--tolerance` must use `*` at each matched array's element index. With `--match-by /channels=id`, `/channels/*/gain` covers every channel. A literal such as `/channels/0/gain` gives exit `2` even for identical inputs. These rules cannot target a single channel by ID.
- For nested `--match-by` rules, prefer `*` for the parent index, as in `--match-by '/groups/*/items=id'`. This option still resolves literal indexes in each file before pairing. A reorder can select different parents, and conflicting match keys give exit `2`.
- The CLI rejects `=` inside the `PATH` or `KEY` of `--match-by` because the split would be ambiguous. `--tolerance` splits at the last `=`, so `--tolerance '/a=b=0.1'` works for the key `a=b`.

## Tool choice

Each result below was observed with jd 2.5.0 and the stated rule form, not root-caused.

- In J, `meta.id` changed from `a` to `b` and `other.id` from `x` to `y`. With the Run ID rule, jd exited `0` with empty output. json-diff reported `/other/id`.
- In H, jd accepted `{"a":1,"a":2}` and returned `0` against `{"a":2}`. A control against `{"a":1}` returned `1`, consistent with last-key-wins.
- A separate check kept both entries on each side. With `jd -setkeys id` on `[{"id":"CH1","gain":0.1},{"id":"CH1","gain":0.2}]`, changing only the first gain to `0.8` gave exit `0` and empty output. Changing only the last to `0.9` gave exit `1`.

On one Linux machine, json-diff took **36.6× as long as jd in the baseline
and 32.3× as long after the changes** (median of the per-case time ratios).
Startup dominates these tiny inputs. In a separate check, running
`../venv/bin/python -c 'import json_diff.cli'` took a median 73.142 ms over
15 fresh processes, including Click and Rich imports. These timings cannot
isolate algorithm speed.

I'd choose jd's standalone Go binary for frequent CLI calls, mature set and
multiset handling, YAML, or patch and merge formats. This regression check has
a narrower scope. json-diff lacks general set semantics for nested arrays, YAML,
JUnit output, relative tolerance, regex ignores and streaming. All data here
is synthetic. No real instrument data or calibration limits were validated.
