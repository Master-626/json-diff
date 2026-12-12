# JSON Diff

比较保存下来的 API 响应和 JSON 文件：过滤易变字段、输出机器可读的差异，并生成离线 HTML 报告。

[English / 完整文档](README.md) · [示例文件](examples) · [贡献指南](CONTRIBUTING.md)

![真实命令行输出：一个用户的角色改变，另一个用户新增，退出码为 1。](docs/demo.svg)

演示由[生成脚本](docs/generate_demo.py)实际运行仓库示例后生成，并附[纯文本输出](docs/demo.txt)。退出码 `1` 表示发现差异。

## 快速使用

需要 Python 3.8 或更新版本。请从**本仓库源码**安装；我们没有验证软件包仓库中同名 `json-diff` 包属于这个项目。

```bash
git clone https://github.com/Master-626/json-diff.git
cd json-diff
python -m pip install .

json-diff compare examples/expected.json examples/actual.json \
  --ignore-path /meta/request_id \
  --ignore-path /meta/generated_at
```

示例会找出两处差异并返回退出码 `1`：

- `users[0].role` 从 `"reader"` 变成 `"admin"`。
- `users[1]` 新增了一个用户对象。

将命令里的 `examples/actual.json` 换成 `examples/equivalent.json`，结果应为无差异，退出码 `0`。

## 常用命令

```bash
# JSON 输出；相等时也输出合法 JSON：[]。
json-diff compare expected.json actual.json --json-output > diff.json

# 全局忽略同名字段，包括新增和删除。
json-diff compare expected.json actual.json --ignore generated_at

# 只忽略指定位置。* 匹配一层键名或数组下标，必须加引号。
json-diff compare expected.json actual.json --ignore-path '/users/*/last_seen'

# 第二个文件多出来的键或数组尾部元素不算失败；删除、改值和类型变化仍会报告。
json-diff compare expected.json actual.json --ignore-added

# 从标准输入读取其中一个文件。
cat actual.json | json-diff compare expected.json -

# 生成报告；保存后若有差异则返回 1。
json-diff report expected.json actual.json -o report.html --fail-on-diff
```

`compare` 的退出码：`0` 表示相等，`1` 表示有差异，`2` 表示输入或用法错误。报错写入 stderr。`report` 默认在成功保存后返回 `0`；添加 `--fail-on-diff` 才会对差异返回 `1`。

`--ignore-added` 适合“实际响应可以多字段”的兼容性检查。数组默认按下标比较，在中间插入元素时，后面的下标仍会报差异。标准输入和文件一样接受开头的 UTF-8 BOM。

JSON 输出中的 `pointer` 是 RFC 6901 JSON Pointer，可准确区分含点号、斜杠等字符的键名。根节点的 pointer 是空字符串。忽略路径中的 `/` 和 `~` 分别编码为 `~1` 和 `~0`。

## 精确小数比较

两个命令均支持显式开启 `--exact-decimals`：

```bash
json-diff compare expected.json actual.json --exact-decimals --json-output
json-diff report expected.json actual.json --exact-decimals -o report.html --fail-on-diff
```

该模式用 Python `Decimal` 精确读取带小数点或指数的数值，可识别 `0.10000000000000000` 与 `0.10000000000000001`、`1e-400` 与 `0.0` 的差异；默认二进制浮点模式会将这两组分别视为相等。精确模式也接受 `1e400` 等有限数，但受平台 Decimal 指数范围限制，超出范围返回输入错误（退出码 `2`）。

- 未设置容差的路径仍区分整数与小数，`1` 与 `1.0`、`1` 与 `1e0` 均不同。`1.0`、`1.00`、`1e0` 数值相等，小数正负零也相等，不比较原始写法或末尾零的数量。
- JSON 和 HTML 保留完整数值，包括整个容器的新增或删除。JSON 输出仍是数值，不转成字符串，并保留小数点或指数以区分整数。
- 为兼容现有调用，默认仍使用二进制浮点数。已经转成 float 的数据无法恢复丢失的数字。单独开启精确模式不会设置容差。
- 读取差异报告时也需使用精确解析器，例如 Python 的 `json.loads(text, parse_float=Decimal)`。JavaScript `Number` 或 Python `float` 仍可能再次丢失精度。

Python API 可在两次 `load_json` 或 `load_json_stream` 调用中都传入 `exact_decimals=True`。输出包含 Decimal 时，使用 `json_diff.serialization.dumps_json(diffs, indent=2)`，不要转成 float 或通过 `default=str` 把数值变成字符串。未匹配容差规则时，手动传入的 float 与 Decimal 仍按不同类型处理。

## 按键匹配数组元素

`compare` 和 `report` 都可重复使用 `--match-by PATH=KEY`，按唯一的字符串或整数键值配对，再递归比较。下例中两个通道交换了位置，只有增益发生变化，退出码为 `1`。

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

路径不存在时允许继续比较。路径指向非数组、元素不是对象、缺少指定键、键值类型不合法或重复时，退出码为 `2`。即使忽略新增项也会校验。整数 `1` 和字符串 `"1"` 是不同的键值。命令行参数 `--match-by PATH=KEY` 中只能有一个 `=`。`PATH` 或 `KEY` 内含 `=` 会产生歧义，退出码为 `2`。

按键匹配时，`pointer` 是**报告中的位置坐标**。已删除的元素和已配对对象内的字段（包括新增的键）使用旧文件下标。只有整项新增的数组元素才从根节点起使用新文件下标。重排后，不同元素的指针可能相同，可通过 `path` 中的 ID 区分。`--ignore-added` 可忽略新增的键和数组元素。

`--ignore-path` 和 `--tolerance` 中，**每层按键匹配的数组都必须用 `*` 表示所有元素**。例如，`--match-by /channels=id` 在任一文件中匹配到数组时，`/channels` 和 `/channels/*/gain` 合法。即使输入完全相同，`/channels/0` 和 `/channels/0/gain` 也会导致命令退出 `2`，Python 的 `compare_json` 会抛出 `ValueError`。

嵌套使用 `--match-by` 时，建议将父数组下标写成 `*`，如 `--match-by '/groups/*/items=id'`。这类规则中的数字下标按两个文件配对前的位置分别解析，重排后可能指向不同的父对象。

## 为指定路径设置绝对容差

两个命令都可重复使用 `--tolerance PATH=ABS`。规则按最后一个 `=` 分隔，因此 `--tolerance '/a=b=0.1'` 可匹配键 `a=b`。容差必须是用 ASCII 数字表示的有限非负十进制数，如 `0`、`.1`、`0.1` 或 `1e-1`。小数点后必须有数字，只有指数部分可带正负号，不允许空白字符或下划线。

多条容差规则匹配时取最小值。这两个新选项的路径转义规则与 `--ignore-path` 相同，`*` 仅匹配一层。下例的差值恰好等于容差 `0.0004`，因此退出码为 `0`。

```bash
json-diff compare bench/fixtures/response-A.json - --match-by /channels=id \
  --tolerance '/channels/*/gain=0.0004' --exact-decimals --json-output <<'JSON'
{"meta":{"id":"run-02"},"channels":[{"id":"CH2","gain":0.2},{"id":"CH1","gain":0.1004}]}
JSON
```

```json
[]
```

匹配路径上的整数、浮点数和 Decimal 按 `abs(a - b) <= ABS` 判断是否相等。计算使用十进制算术，直接解析容差文本，浮点数通过 `Decimal(str(value))` 转换。可同时使用 `--exact-decimals` 保留输入精度。布尔值等非数值仍按原规则比较。Python API 可传入 `match_by={"/channels": "id"}` 和 `tolerances={"/channels/*/gain": "0.0004"}`。

## 使用边界

- 数组默认按下标比较，新增和删除的尾部元素会单独报告。按键匹配时先按旧文件顺序报告，再按新文件顺序列出新增的数组元素。
- 默认区分 `true`、`1`、`1.0`。小数默认使用 Python 二进制浮点数，精确模式需显式开启。
- 拒绝重复键、非法 JSON 和非有限数，默认模式还拒绝浮点数溢出。文件和标准输入使用 UTF-8，开头的 UTF-8 BOM 会被接受。`compare_json` 在实际比较或写入结果时也会拒绝 `NaN` 和无穷大。按键匹配时先校验键值，再应用忽略规则。
- 忽略一个容器会跳过其子树；整个容器新增、删除或类型改变时，会报告完整容器，子字段的忽略规则不会取消父节点变化。
- 忽略规则不是脱敏工具。报告可能包含敏感数据，分享或上传 CI 附件前请检查。
- 报告中的文件名、键和值会转义，不包含脚本或外部资源；禁止覆盖输入文件。
- 工具只读取本地文件或标准输入，不发送网络请求；不提供 schema 校验、补丁应用或 API 兼容性判定。数据有差异不一定意味着接口不兼容。
- 全部数据保存在内存中，不是流式处理器；输入文件最多允许 200 层嵌套容器。完整规则、限制和 Python API 见[英文文档](README.md)。

开发验证：

```bash
python -m pip install -e '.[dev]'
python -m pytest --cov=json_diff --cov-report=term-missing
ruff check .
ruff format --check .
python -m build
```

[MIT 许可证](LICENSE)。
