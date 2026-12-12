# JSON Diff

## 简要说明

`json-diff` 比较已经保存的 API 响应和 JSON 文件，适合在本地或 CI 里做回归检查。它只读取本地文件或标准输入，不访问网络。

- 安装（Python 3.8+；请安装本仓库，不要使用未经验证的同名包）：`python -m pip install .`
- 比较：`json-diff compare expected.json actual.json --ignore-path /meta/request_id`
- 退出码：`0` 相同，`1` 有差异，`2` 输入或用法错误。
- 可用 `--ignore`、`--ignore-path`、`--ignore-added` 过滤差异，`--match-by` 按键匹配数组元素，`--tolerance` 设置指定路径的绝对容差，`--exact-decimals` 精确读取小数。`compare` 支持 `--json-output` 和 `--quiet`，`report` 生成离线 HTML。
- 测试：`python -m pip install -e '.[dev]'`，然后运行 `python -m pytest` 和 `ruff check .`。

完整中文文档见 [README.zh-CN.md](README.zh-CN.md)。

Compare saved API responses and JSON documents in your terminal or CI. Ignore volatile fields, keep a machine-readable diff, and generate an offline HTML report.

[简体中文](README.zh-CN.md) · [Examples](examples) · [Contributing](CONTRIBUTING.md)
· [Case study comparing json-diff and jd](docs/case-study.md)

![Actual CLI output: one user role changed, another user added, and exit code 1.](docs/demo.svg)

Rendered from the bundled examples with [this script](docs/generate_demo.py). [Plain-text transcript](docs/demo.txt). Exit `1` means differences were found.

## Quick start

Python 3.8 or newer. Install **this repository** from source; the `json-diff` name on a package registry is not a verified distribution of this project.

```bash
git clone https://github.com/Master-626/json-diff.git
cd json-diff
python -m pip install .

json-diff compare examples/expected.json examples/actual.json \
  --ignore-path /meta/request_id \
  --ignore-path /meta/generated_at
```

The example finds two differences and exits **1**:

- `users[0].role`: `"reader"` → `"admin"`
- `users[1]`: added `{"id": 2, "name": "Lin", "role": "reader"}`

Change `examples/actual.json` to `examples/equivalent.json` in the command to get no differences and exit **0**. Whitespace and object-key order do not matter.

## A regression gate for saved responses

Capture responses separately, then compare local files. The tool does not fetch URLs, record requests, or send your data anywhere.

```bash
# JSON on stdout, including [] when equal. Differences still exit 1.
json-diff compare expected.json actual.json --json-output > diff.json

# Read one input from stdin. Use a saved file for the other input.
cat actual.json | json-diff compare expected.json - --ignore request_id

# Exit status only; errors are still written to stderr.
json-diff compare expected.json actual.json --quiet
```

`compare` exit codes:

| Code | Meaning |
| --- | --- |
| `0` | Equal under the selected comparison rules |
| `1` | Differences found |
| `2` | Invalid JSON, unreadable input, or usage error |

Malformed JSON, duplicate object keys, `NaN` and infinities are rejected rather than silently accepted. The default binary-float mode also rejects floating-point overflow. Input files and stdin use UTF-8; a leading UTF-8 BOM is accepted. A BOM after other characters is still invalid.

### Options

| Option | Command | Effect |
| --- | --- | --- |
| `--ignore`, `-i` | `compare`, `report` | Ignore this exact object-key name at every depth. Repeatable. |
| `--ignore-path` | `compare`, `report` | Ignore one JSON Pointer. A whole `*` segment matches one key or index. Repeatable. |
| `--ignore-added` | `compare`, `report` | Do not report keys or array elements that exist only in the second file. |
| `--match-by PATH=KEY` | `compare`, `report` | Pair array objects by a unique key, regardless of order. Repeatable. |
| `--tolerance PATH=ABS` | `compare`, `report` | Allow an absolute numeric difference at a pointer. Repeatable. |
| `--exact-decimals` | `compare`, `report` | Compare decimal and exponent tokens with `Decimal` instead of binary floats. |
| `--json-output` | `compare` | Print a JSON array, including `[]` when the inputs are equal. |
| `--quiet`, `-q` | `compare` | Print nothing on success or difference. Errors still go to stderr. |
| `--output`, `-o` | `report` | HTML report path. Default: `diff_report.html`. |
| `--fail-on-diff` | `report` | Exit `1` when the saved report contains differences. |

### Exact decimal comparison

Use `--exact-decimals` on either command when the digits in JSON numbers matter:

```bash
json-diff compare expected.json actual.json --exact-decimals --json-output
json-diff report expected.json actual.json --exact-decimals -o report.html --fail-on-diff
```

The option decodes numbers containing a decimal point or exponent using Python's `Decimal`, without rounding them to a binary float. It detects `0.10000000000000000` versus `0.10000000000000001` and `1e-400` versus `0.0`; both pairs compare equal in the default mode. Finite values such as `1e400` are accepted in exact mode, within the platform's Decimal exponent range. Unsupported exponents are input errors (exit `2`).

- Integer tokens remain integers. Without a matching tolerance, `1` differs from `1.0` and `1e0`.
- Decimal values compare numerically: `1.0`, `1.00` and `1e0` are equal; signed decimal zeros are equal. Original spelling and trailing-zero counts are not compared.
- JSON and HTML reports retain the full numeric value, including nested added/removed containers. JSON uses number tokens, never quoted numbers. A decimal point or exponent is retained so an exact parser can distinguish decimals from integers.
- The default remains binary floats for compatibility. Existing Python floats cannot recover digits already lost before calling this library. Exact mode alone applies no tolerance or currency rounding.

Consumers of JSON output must also use an exact parser, for example `json.loads(text, parse_float=Decimal)` in Python. Parsing the report into JavaScript `Number` or Python `float` can lose precision again.

### Match array objects by key

`--match-by PATH=KEY` pairs objects by a unique string or integer field and compares each pair recursively. The two channels below swap places. Only the gain changes, so `compare` exits `1`.

```bash
json-diff compare bench/fixtures/response-A.json - --match-by /channels=id --json-output <<'JSON'
{"meta":{"id":"run-02"},"channels":[{"id":"CH2","gain":0.2},{"id":"CH1","gain":0.1004}]}
JSON
```

```json
[
  {
    "path": "channels[id=\"CH1\"].gain",
    "pointer": "/channels/0/gain",
    "type": "changed",
    "old_value": 0.1,
    "new_value": 0.1004
  }
]
```

A missing path is allowed. A non-array, a non-object item, or a missing, invalid or duplicate ID gives exit `2`, even for ignored additions. The IDs `1` and `"1"` are distinct. The CLI requires exactly one `=` in `--match-by PATH=KEY`. An `=` inside either `PATH` or `KEY` makes the rule ambiguous and gives exit `2`.

Under `--match-by`, pointers are **report coordinates**. Matched and removed elements keep their old indexes, even for keys added to a matched object. Only a whole new array element uses new indexes from the root. Different items can share a pointer after a reorder. The IDs in `path` tell them apart. `--ignore-added` skips both new keys and new elements.

In `--ignore-path` and `--tolerance`, **use `*` for the element index of every matched array**. It covers all elements. When `--match-by /channels=id` finds an array in either input, `/channels` and `/channels/*/gain` are valid. Both `/channels/0` and `/channels/0/gain` cause exit `2` (`ValueError` in `compare_json`), even for identical inputs.

For nested `--match-by` rules, prefer `*` for the parent index, as in `--match-by '/groups/*/items=id'`. Literal indexes in these rules select positions in each file before matching and can target different parents after a reorder.

### Allow a numeric difference at a path

`--tolerance PATH=ABS` splits at the last `=`, so `--tolerance '/a=b=0.1'` targets the key `a=b`. Use a finite, non-negative decimal written with ASCII digits, such as `0`, `.1`, `0.1` or `1e-1`. A decimal point must be followed by digits. Only the exponent may have a sign. Whitespace and underscores are invalid.

Both options use the same JSON Pointer escapes and single-segment `*` as `--ignore-path`. The smallest matching bound wins. The difference here is exactly `0.0004`, so the inclusive comparison exits `0`.

```bash
json-diff compare bench/fixtures/response-A.json - --match-by /channels=id \
  --tolerance '/channels/*/gain=0.0004' --exact-decimals --json-output <<'JSON'
{"meta":{"id":"run-02"},"channels":[{"id":"CH2","gain":0.2},{"id":"CH1","gain":0.1004}]}
JSON
```

```json
[]
```

At a matching pointer, integers, floats and decimals compare by `abs(a - b) <= ABS`. Decimal arithmetic uses the bound's text and `Decimal(str(value))` for floats. Use `--exact-decimals` to preserve the original digits on input. Booleans and other non-numeric values keep their usual comparison rules.

### Ignore exactly what is volatile

`--ignore NAME` skips that exact object-key name at every depth, including additions and removals. Repeat it to skip several names:

```bash
json-diff compare expected.json actual.json --ignore request_id --ignore generated_at
```

`--ignore-path POINTER` scopes the ignore to a location. Quote wildcard patterns to prevent shell expansion:

```bash
json-diff compare expected.json actual.json \
  --ignore-path /meta/request_id \
  --ignore-path '/users/*/last_seen'
```

- `/meta/request_id` does not ignore `/users/0/request_id`.
- A whole `*` segment matches exactly one object key or array index. It is not a recursive wildcard.
- Escape `/` in a key as `~1` and `~` as `~0`, following JSON Pointer. For example, `/a~1b` targets the key `a/b`.
- An empty pointer (`--ignore-path ''`) ignores the entire document. Use it with care.
- A literal key named `*` cannot be selected exactly by an ignore-path pattern. `--ignore '*'` ignores that key at every depth.
- Ignoring a container skips its entire subtree. Children are visited only when both sides are the same container type. A newly added, removed or type-changed container is reported as a whole, so a rule for only its child does not suppress the parent change.
- `--ignore-added` skips extra keys and array items in the second file. Removals and edits still count. Unless you use `--match-by`, inserting an element in the middle still shifts later indexes.

```bash
json-diff compare expected.json actual.json --ignore-added --ignore-path /meta/request_id
```

**Ignore rules are comparison filters, not redaction.** Whole-container differences and reports may still contain sensitive values. Sanitize snapshots and review reports before sharing them or uploading CI artifacts.

### Machine-readable output

The output is a JSON array. Each difference has `path`, `pointer`, `type`, `old_value` and `new_value`:

```json
[
  {
    "path": "users[0].role",
    "pointer": "/users/0/role",
    "type": "changed",
    "old_value": "reader",
    "new_value": "admin"
  }
]
```

`pointer` is an RFC 6901 JSON Pointer, including `""` for the root. See [matching by key](#match-array-objects-by-key) for which document supplies the indexes. `type` is `added`, `removed` or `changed`. The absent side uses JSON `null`. Use `type` to distinguish an absent value from a real `null`.

This is a comparison report, **not** an RFC 6902 patch. The JSON and HTML formats retain full values; the terminal view truncates long values.

### Safe, offline HTML reports

```bash
json-diff report examples/expected.json examples/actual.json \
  --ignore-path /meta/request_id \
  --ignore-path /meta/generated_at \
  --output report.html --fail-on-diff
```

Input names, keys and values are escaped as text. Reports contain no JavaScript or external resources. Output is replaced atomically, and the command refuses to overwrite either input, including symlink or hard-link aliases.

`report` normally exits `0` after saving, even when differences exist. Add `--fail-on-diff` for exit `1` on differences, after the report is saved. Input, output and usage errors exit `2`. It accepts the same comparison options and one stdin input as `compare`.

## Use in GitHub Actions

After installing from your reviewed checkout and generating `expected.json` and `actual.json`, run:

```yaml
- name: Compare saved responses
  run: >-
    json-diff compare expected.json actual.json
    --ignore-path /meta/request_id
    --json-output > diff.json
```

A changed response fails the step. Do not add `|| true` to a regression gate: it also hides invalid input. If installing from Git in another repository, pin a reviewed commit rather than a moving branch. Upload reports only after checking whether they contain private data.

The repository's own [CI workflow](.github/workflows/ci.yml) runs tests, lint, packaging and an installed-wheel smoke test.

## Python API

```python
from json_diff.comparator import compare_json, load_json

diffs = compare_json(
    load_json("expected.json"),
    load_json("actual.json"),
    ignore_fields=["generated_at"],
    ignore_paths=["/meta/request_id"],
    match_by={"/channels": "id"},
    tolerances={"/channels/*/gain": "0.0004"},
)
```

Pass JSON-compatible values. Comparison does not modify them. `ignore_fields` and `ignore_paths` must be lists of strings; a bare string is rejected so it cannot be read character by character. The optional legacy `path` argument prefixes display paths only; pointers always start at the compared document's root. `ignore_added=True` matches `--ignore-added`.

The keyword-only arguments `match_by` and `tolerances` take mappings from pointer patterns to field names and absolute bounds, respectively. For exact input, pass `exact_decimals=True` to **both** `load_json` calls (also supported by `load_json_stream`). These loaders return `Decimal` for decimal/exponent tokens and `int` for integer tokens. Outside tolerance paths, `compare_json` distinguishes a caller-supplied `float` from `Decimal`.

```python
from json_diff.serialization import dumps_json

diffs = compare_json(
    load_json("expected.json", exact_decimals=True),
    load_json("actual.json", exact_decimals=True),
)
print(dumps_json(diffs, indent=2))
```

Use `dumps_json` for Decimal-containing results; the standard `json.dumps` does not support Decimal. It accepts JSON values with string object keys plus finite Decimal values, escapes strings and rejects non-finite numbers and circular containers. Do not convert Decimal values to float or use `default=str`, which changes JSON numbers into strings.

## Comparison rules and limits

- Object keys are visited in sorted order for stable output.
- Arrays default to **index order**, with each added or removed tail element reported. With `--match-by`, results follow the old order, then new elements in new order.
- By default `true`, `1` and `1.0` are distinct. Decimal values use binary floating point by default. Use `--exact-decimals` to preserve exact numeric values.
- `compare_json` rejects non-finite floats and `Decimal` values it would compare or put in a result. Explicit array matching validates IDs before applying ignore filters.
- Inputs and results are held in memory. Files with more than 200 nested containers are rejected with an input error. There is no streaming mode, schema validation, patch application, or automatic compatibility assessment. A data difference is not necessarily a breaking API change.

For minimal array diffs or patch formats, see [jd](https://github.com/josephburnett/jd). For CSV/TSV or flat JSON rows matched by an ID, see [csv-diff](https://github.com/simonw/csv-diff). This project focuses on a small Python CLI for saved JSON regression checks.

## Development

```bash
python -m pip install -e '.[dev]'
python -m pytest --cov=json_diff --cov-report=term-missing
ruff check .
ruff format --check .
python -m build
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for the test and bug-report workflow. Licensed under [MIT](LICENSE).
