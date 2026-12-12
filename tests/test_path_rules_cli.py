"""End-to-end behavior of repeatable pointer rules on both commands."""

import json
import subprocess
import sys
from decimal import Decimal
from html import unescape

import pytest
from click.testing import CliRunner

from json_diff.cli import main


@pytest.fixture
def channels(tmp_path):
    old, new = tmp_path / "old.json", tmp_path / "new.json"
    old.write_text('{"channels":[{"id":"CH1","gain":0.1},{"id":"CH2","gain":0.2}]}')
    new.write_text('{"channels":[{"id":"CH2","gain":0.2},{"id":"CH1","gain":0.1004}]}')
    return str(old), str(new)


@pytest.mark.parametrize("exact", [False, True])
def test_keyed_json_output_and_repeated_tolerances(channels, exact):
    runner = CliRunner()
    args = ["compare", *channels, "--match-by", "/channels=id", "--json-output"]
    if exact:
        args.append("--exact-decimals")
    result = runner.invoke(main, args)
    assert result.exit_code == 1
    assert json.loads(result.output, parse_float=Decimal) == [
        {
            "path": 'channels[id="CH1"].gain',
            "pointer": "/channels/0/gain",
            "type": "changed",
            "old_value": Decimal("0.1"),
            "new_value": Decimal("0.1004"),
        }
    ]
    for bound in ("0.0004", "0.001"):
        equal = runner.invoke(main, args + ["--tolerance", "/channels/*/gain=" + bound])
        assert equal.exit_code == 0
        assert json.loads(equal.output) == []
    tighter = runner.invoke(
        main, args + ["--tolerance", "/channels/*/gain=0.0003", "--tolerance", "/channels/*/gain=1"]
    )
    assert tighter.exit_code == 1
    assert tighter.output == result.output


@pytest.mark.parametrize("command", ["compare", "report"])
def test_both_options_with_nested_matches_ignores_and_exact_input(tmp_path, command):
    source = tmp_path / "old.json"
    source.write_text(
        '{"groups":[{"id":1,"rows":[{"code":"a","n":1.0,"noise":1,"x":1},{"code":"b"}]},{"id":2}]}'
    )
    new = (
        '{"groups":[{"id":2},{"id":1,"rows":[{"code":"b"},'
        '{"code":"a","n":1.00000000000000001,"noise":2,"x":2},{"code":"new"}]}]}'
    )
    target = tmp_path / "report.html"
    args = [
        command,
        str(source),
        "-",
        "--match-by",
        "/groups=id",
        "--match-by",
        "/groups/*/rows=code",
        "--exact-decimals",
        "--ignore",
        "noise",
        "--ignore-path",
        "/groups/*/rows/*/x",
        "--ignore-added",
        "--tolerance",
        "/groups/*/rows/*/n=1e-17",
    ]
    args += ["--json-output"] if command == "compare" else ["--fail-on-diff", "-o", str(target)]
    equal = CliRunner().invoke(main, args, input=new)
    assert equal.exit_code == 0, equal.output
    if command == "compare":
        assert json.loads(equal.output) == []
    else:
        assert "No differences found." in target.read_text()
    changed = CliRunner().invoke(main, args + ["--tolerance", "/groups/*/rows/*/*=0"], input=new)
    assert changed.exit_code == 1, changed.output
    if command == "compare":
        (diff,) = json.loads(changed.output, parse_float=Decimal)
        assert diff["pointer"] == "/groups/0/rows/0/n"
        assert diff["new_value"] == Decimal("1.00000000000000001")
    else:
        html = unescape(target.read_text())
        assert "/groups/0/rows/0/n" in html
        assert 'groups[id=1].rows[code="a"].n' in html
        assert "1.00000000000000001" in html


def test_report_escapes_match_labels_and_compare_shows_added_removed(tmp_path):
    source, target = tmp_path / "old.json", tmp_path / "report.html"
    source.write_text('[{"id":"gone"},{"id":1}]')
    new = '[{"id":1},{"id":"<script>"}]'
    args = [str(source), "-", "--match-by", "=id"]
    runner = CliRunner()
    result = runner.invoke(main, ["compare", *args, "--json-output"], input=new)
    assert result.exit_code == 1
    assert [(d["type"], d["pointer"], d["path"]) for d in json.loads(result.output)] == [
        ("removed", "/0", '[id="gone"]'),
        ("added", "/1", '[id="<script>"]'),
    ]
    report = runner.invoke(main, ["report", *args, "-o", str(target)], input=new)
    assert report.exit_code == 0
    html = target.read_text()
    assert "<script>" not in html
    assert '[id="<script>"]' in unescape(html)


NESTED_MATCH = ("/g=gid", "/g/*/items=id")
BEFORE_TAG = '{"g":[{"gid":"G1","items":[{"id":"I1","tags":[]}]},{"gid":"G2","v":1}]}'
AFTER_TAG = '{"g":[{"gid":"G2","v":2},{"gid":"G1","items":[{"id":"I1","tags":["z"]}]}]}'


@pytest.mark.parametrize("command", ["compare", "report"])
@pytest.mark.parametrize(
    "old,new,rules,literal,wildcard,remaining",
    [
        pytest.param(
            '{"g":[{"gid":"G1","items":[{"id":"I1","v":1}]},{"gid":"G2","items":[{"id":"I2","v":2}]}]}',
            '{"g":[{"gid":"G2","items":[]},{"gid":"G1","items":[{"id":"I_NEW","v":9},{"id":"I1","v":1}]}]}',
            NESTED_MATCH,
            "/g/1/items/0",
            "/g/*/items/*",
            [],
            id="N06-keyed-items",
        ),
        pytest.param(
            '{"g":[{"gid":"G1","tags":["a"]},{"gid":"G2","tags":["b","gone"]}]}',
            '{"g":[{"gid":"G2","tags":["b"]},{"gid":"G1","tags":["a","newtag"]}]}',
            ("/g=gid",),
            "/g/1/tags/1",
            "/g/*/tags/1",
            [],
            id="N07-positional-tags",
        ),
        pytest.param(
            BEFORE_TAG,
            AFTER_TAG,
            NESTED_MATCH,
            "/g/1/items/0/tags",
            "/g/*/items/*/tags",
            ["/g/1/v"],
            id="N08-tag-container",
        ),
        pytest.param(BEFORE_TAG, AFTER_TAG, NESTED_MATCH, "/g/1", "/g/*", [], id="N09-whole-group"),
        pytest.param(
            '{"items":[{"id":"a"},{"id":"b"}]}',
            '{"items":[{"id":"b"},{"id":"a","extra":99}]}',
            ("/items=id",),
            "/items/0/extra",
            "/items/*/extra",
            [],
            id="M43-added-field",
        ),
        pytest.param(
            '{"items":[{"id":"a","extra":1},{"id":"b"}]}',
            '{"items":[{"id":"b","extra":2},{"id":"a"}]}',
            ("/items=id",),
            "/items/0/extra",
            "/items/*/extra",
            [],
            id="M44-removed-and-added-fields",
        ),
    ],
)
def test_ignore_path_requires_wildcards_under_matched_arrays(
    tmp_path, command, old, new, rules, literal, wildcard, remaining
):
    source, target = tmp_path / "old.json", tmp_path / "report.html"
    source.write_text(old)
    args = [command, str(source), "-"]
    for rule in rules:
        args += ["--match-by", rule]
    args += ["--json-output"] if command == "compare" else ["--fail-on-diff", "-o", str(target)]
    runner = CliRunner()
    invalid = runner.invoke(main, args + ["--ignore-path", literal], input=new)
    assert invalid.exit_code == 2
    assert "--ignore-path" in invalid.output and literal in invalid.output
    assert f"matched array {rules[0].split('=')[0]}" in invalid.output
    assert "use '*'" in invalid.output
    assert not target.exists()

    result = runner.invoke(main, args + ["--ignore-path", wildcard], input=new)
    assert result.exit_code == (1 if remaining else 0), result.output
    if command == "compare":
        assert [d["pointer"] for d in json.loads(result.output)] == remaining
    else:
        assert f"({len(remaining)} differences)" in result.output
        html = target.read_text()
        assert all(pointer in html for pointer in remaining)


def test_reordered_field_removal_and_addition_keep_distinct_report_pointers(tmp_path):
    source, target = tmp_path / "old.json", tmp_path / "report.html"
    source.write_text('{"items":[{"id":"a","extra":1},{"id":"b"}]}')
    new = '{"items":[{"id":"b","extra":2},{"id":"a"}]}'
    args = [str(source), "-", "--match-by", "/items=id"]
    runner = CliRunner()
    result = runner.invoke(main, ["compare", *args, "--json-output"], input=new)
    assert result.exit_code == 1
    assert json.loads(result.output) == [
        {
            "path": 'items[id="a"].extra',
            "pointer": "/items/0/extra",
            "type": "removed",
            "old_value": 1,
            "new_value": None,
        },
        {
            "path": 'items[id="b"].extra',
            "pointer": "/items/1/extra",
            "type": "added",
            "old_value": None,
            "new_value": 2,
        },
    ]
    report = runner.invoke(main, ["report", *args, "--fail-on-diff", "-o", str(target)], input=new)
    assert report.exit_code == 1
    html = unescape(target.read_text())
    assert "/items/1/extra" in html and 'items[id="b"].extra' in html
    assert "/items/0/extra" in html and 'items[id="a"].extra' in html


@pytest.mark.parametrize("command", ["compare", "report"])
def test_literal_tolerance_rejected_inside_nested_match_even_when_equal(tmp_path, command):
    source, target = tmp_path / "old.json", tmp_path / "report.html"
    source.write_text(BEFORE_TAG)
    target.write_text("keep")
    args = [
        command,
        str(source),
        str(source),
        "--match-by",
        "/g=gid",
        "--match-by",
        "/g/*/items=id",
    ]
    args += ["--json-output"] if command == "compare" else ["-o", str(target)]
    result = subprocess.run(
        [sys.executable, "-m", "json_diff.cli", *args, "--tolerance", "/g/*/items/0=1"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 2
    assert result.stdout == ""
    assert "--tolerance" in result.stderr and "/g/*/items/0" in result.stderr
    assert "matched array /g/0/items" in result.stderr and "use '*'" in result.stderr
    assert target.read_text() == "keep"


def test_literal_child_indexes_under_reordered_parent_report_conflicting_keys(tmp_path):
    source = tmp_path / "old.json"
    groups = [{"gid": "A", "items": [{"k": 1, "m": 1}]}, {"gid": "B", "items": [{"k": 2, "m": 2}]}]
    source.write_text(json.dumps({"g": groups}))
    args = [
        "compare",
        str(source),
        "-",
        "--match-by",
        "/g=gid",
        "--match-by",
        "/g/0/items=k",
        "--match-by",
        "/g/1/items=m",
    ]
    result = CliRunner().invoke(main, args, input=json.dumps({"g": groups[::-1]}))
    assert result.exit_code == 2
    assert "Conflicting match keys at /g/0/items and /g/1/items" in result.output


@pytest.mark.parametrize("bound", ["0.1", ".1", ".1E+0", "1e-1"])
def test_tolerance_splits_on_last_equals(tmp_path, bound):
    source = tmp_path / "old.json"
    source.write_text('{"a=b":1.0}')
    args = ["compare", str(source), "-", "--tolerance", f"/a=b={bound}", "--json-output"]
    result = CliRunner().invoke(main, args, input='{"a=b":1.05}')
    assert result.exit_code == 0
    assert json.loads(result.output) == []


@pytest.mark.parametrize(
    "bound", ["١", "1e١", " +0.1 ", " 0.1", "0.1 ", "0.1\n", "+0.1", "-0.0", "1_000", "1.", "1e+"]
)
def test_tolerance_rejects_invalid_decimal_tokens(channels, bound):
    args = ["compare", *channels, "--tolerance", f"/channels/*/gain={bound}"]
    result = CliRunner().invoke(main, args)
    assert result.exit_code == 2
    assert "Invalid value for '--tolerance'" in result.output


@pytest.mark.parametrize("command", ["compare", "report"])
@pytest.mark.parametrize(
    "option,rule,message",
    [
        ("--match-by", "/channels", "PATH=KEY"),
        ("--match-by", "/channels=", "PATH=KEY"),
        ("--match-by", "/a=b=id", "'=' inside PATH or KEY is not supported"),
        ("--match-by", "/channels=a=b", "'=' inside PATH or KEY is not supported"),
        ("--match-by", "/bad~2=id", "JSON Pointers"),
        ("--tolerance", "/n", "PATH=ABS"),
        ("--tolerance", "/n=", "PATH=ABS"),
        ("--tolerance", "bad=1", "JSON Pointers"),
        ("--tolerance", "/n=-0.1", "finite non-negative"),
        ("--tolerance", "/n=NaN", "finite non-negative"),
        ("--tolerance", "/n=inf", "finite non-negative"),
        ("--tolerance", "/n=oops", "finite non-negative"),
        ("--tolerance", "/n=1e9999999999999999999", "finite non-negative"),
    ],
)
def test_invalid_rule_is_error(command, channels, option, rule, message, tmp_path):
    args = [command, *channels, option, rule]
    target = tmp_path / "report.html"
    if command == "report":
        args += ["-o", str(target)]
    result = CliRunner().invoke(main, args)
    assert result.exit_code == 2
    assert message in result.output
    assert "Traceback" not in result.output
    assert not target.exists()


def test_conflicting_repeat_is_usage_error(channels):
    result = CliRunner().invoke(
        main, ["compare", *channels, "--match-by", "/channels=id", "--match-by", "/channels=gain"]
    )
    assert result.exit_code == 2
    assert "Conflicting match keys" in result.output


@pytest.mark.parametrize("option,rule", [("--match-by", "/channels="), ("--tolerance", "/n=NaN")])
def test_bad_option_is_a_usage_error_on_stderr(channels, option, rule):
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "json_diff.cli",
            "compare",
            *channels,
            "--json-output",
            option,
            rule,
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 2
    assert result.stdout == ""
    assert "Usage:" in result.stderr and option in result.stderr


@pytest.mark.parametrize(
    "command,source,diagnostic",
    [
        (
            "compare",
            '[{"id":"CH1"},{"id":"CH1"}]',
            "index 1: duplicate 'id' value 'CH1'",
        ),
        ("report", "[{}]", "index 0: missing key 'id'"),
        (
            "compare",
            '[{"id":true}]',
            "index 0: key 'id' must be a string or integer",
        ),
        (
            "compare",
            '[{"id":1.0}]',
            "index 0: key 'id' must be a string or integer",
        ),
        ("report", "null", "expected an array"),
    ],
)
def test_bad_input_writes_only_stderr(command, source, diagnostic, channels, tmp_path):
    target = tmp_path / "report.html"
    target.write_text("keep")
    args = [
        command,
        channels[0],
        "-",
        "--match-by",
        "/channels=id",
        "--ignore-added",
        "--exact-decimals",
    ]
    args += ["--json-output"] if command == "compare" else ["-o", str(target)]
    result = subprocess.run(
        [sys.executable, "-m", "json_diff.cli", *args],
        input='{"channels":' + source + "}",
        capture_output=True,
        text=True,
    )
    assert result.returncode == 2
    assert result.stdout == ""
    assert "new document /channels" in result.stderr
    assert diagnostic in result.stderr
    assert "Traceback" not in result.stderr
    assert target.read_text() == "keep"
