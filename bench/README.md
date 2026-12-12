# Reproduce the json-diff vs jd comparison

[Baseline table](results-baseline.md) · [Baseline samples](results-baseline.json) ·
[Updated table](results-after.md) · [Updated samples](results-after.json)

## Setup and run

Use Python 3.8+ with the checkout's CLI dependencies installed (Click and Rich).
The runner uses only the standard library. For Linux amd64, download the binary
from the [jd v2.5.0 release](https://github.com/josephburnett/jd/releases/tag/v2.5.0)
and save it as `bench/bin/jd`. From the repo root, verify it before running it.

```sh
echo '785dbbb8af613269539de952f7444f66f7cfbeb886c037495c4f0b2c3680db27  bench/bin/jd' | sha256sum -c -
chmod +x bench/bin/jd
bench/bin/jd -version
```

The benchmark runs offline. To reproduce both tables with the supplied sibling
checkout and binary, run the following from the repo root. For a downloaded
binary, substitute `--jd bench/bin/jd`.

```sh
python3 bench/compare_jd.py --json-diff-src ../base --jd ../bin/jd \
  --label baseline-0.2.1-63f09be --runs 15 \
  --out-md bench/results-baseline.md --out-json bench/results-baseline.json

python3 bench/compare_jd.py --json-diff-src . --jd ../bin/jd \
  --label with-matchby-tolerance --runs 15 \
  --out-md bench/results-after.md --out-json bench/results-after.json
```

The runner sets `PYTHONPATH=<checkout>/src`, disables bytecode writes and uses
the invoking Python for `-m json_diff.cli compare --json-output`. It copies the
fixtures byte for byte to a temporary directory and creates G–J there. The
default outputs are `bench/results.md` and `bench/results.json`.

## Reading the results

The ideal verdict describes the comparison goal. The script separately checks
the expected exits, paths and diagnostics on **every** run. Unexpected behavior
stops the script with a nonzero exit. A known miss can pass those checks.
**NO EQUIVALENT** labels the measured fallback. The runner checks each
checkout's `compare --help` for `--match-by` and `--tolerance` before timing.
For an unavailable option, it runs the default comparison for that case.

- A, B and J pair `--ignore-path /meta/id` with jd
  `-opts '[{"@":["meta","id"],"^":["DIFF_OFF"]}]'`. B2 pairs `--ignore id`
  with explicit DIFF_OFF paths for all IDs in this fixture because jd has no
  recursive key-name ignore. Both hide CH9.
- C and D use response A as the reference to keep the run ID fixed. C treats
  array order as significant. C2 and I pair `--match-by /channels=id` with jd
  `-opts '[{"@":["channels"],"^":["SET",{"setkeys":["id"]}]}]'`.
- D compares `0.10000000000000000` with `0.10000000000000001`. D2 uses
  `--exact-decimals` and jd `-precision 0`. G compares `0.1` with `0.1004`
  using `--tolerance '/channels/*/gain=0.001'` and jd `-precision 0.001`.
- E–F require a distinct error exit, stderr and empty stdout. H–I apply the
  same strict policy to duplicates. H compares `{"a":1,"a":2}` with `{"a":2}`.
  I compares two CH1 entries with gains `0.1` and `0.2` against the latter alone.

J compares `{"meta":{"id":"a"},"other":{"id":"x"}}` with
`{"meta":{"id":"b"},"other":{"id":"y"}}`. Only `/meta/id` should be ignored.
json-diff reported `/other/id` and exited `1`. With the single rule form
`-opts '[{"@":["meta","id"],"^":["DIFF_OFF"]}]'`, jd 2.5.0 exited `0`
with empty stdout and stderr. This observation covers only that rule form.

Paths use JSON Pointer syntax. Tokens count rule flags and values, excluding
file names and output flags. For jd `-opts`, count the flag plus each operation
in each `^` array. A path with `SET` and `setkeys` therefore costs three tokens.
This count measures configuration size only in that convention.

These are synthetic inputs on one machine with two tools. Each median covers
15 fresh processes by default, timed with `time.perf_counter` around
`subprocess.run`. Startup dominates these small comparisons. json-diff starts
Python and imports Click and Rich. jd is a static Go binary. The timings cover
whole CLI invocations and cannot isolate algorithm performance.
