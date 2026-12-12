"""Compare json-diff and jd on synthetic inputs offline."""

import argparse
import hashlib
import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Optional, Tuple

FIXTURES = Path(__file__).resolve().parent / "fixtures"
BASE = "baseline.json"
A = "response-A.json"
B = "response-B.json"
C = "response-C.json"
D = "response-D.json"
E = "response-E.json"

# Keep the duplicate keys and the exact numeric spellings intact.
GENERATED = {
    "gain-left.json": '{"channels":[{"id":"CH1","gain":0.1}]}',
    "gain-right.json": '{"channels":[{"id":"CH1","gain":0.1004}]}',
    "duplicate-key.json": '{"a":1,"a":2}',
    "single-key.json": '{"a":2}',
    "duplicate-id.json": '{"channels":[{"id":"CH1","gain":0.1},{"id":"CH1","gain":0.2}]}',
    "single-id.json": '{"channels":[{"id":"CH1","gain":0.2}]}',
    "siblings-left.json": '{"meta":{"id":"a"},"other":{"id":"x"}}',
    "siblings-right.json": '{"meta":{"id":"b"},"other":{"id":"y"}}',
}


@dataclass(frozen=True)
class Check:
    """Expected behavior of this version, independent of the case's ideal verdict."""

    exit_code: int
    paths: Tuple[str, ...] = ()
    rules: Tuple[str, ...] = ()
    stderr_contains: str = ""
    gap: str = ""


@dataclass(frozen=True)
class Case:
    key: str
    name: str
    inputs: Tuple[str, str]
    ideal: str
    json_diff: Check
    jd: Check
    fallback: Optional[Check] = None


def jd_options(*options):
    return ("-opts", json.dumps(options, separators=(",", ":")))


def ignore(*path):
    return {"@": path, "^": ["DIFF_OFF"]}


SCOPED = ("--ignore-path", "/meta/id")
META = ignore("meta", "id")
KEYED = jd_options({"@": ["channels"], "^": ["SET", {"setkeys": ["id"]}]})
MATCH_ID = ("--match-by", "/channels=id")
CHANNEL_ID = "/channels/0/id"
GAIN = "/channels/0/gain"
INDEX_PATHS = (GAIN, CHANNEL_ID, "/channels/1/gain", "/channels/1/id")
EQUAL, REORDER, REJECT = "equal", "report reorder", "reject input (exit 2)"

# A has the same run ID as C and D. These comparisons need no implicit ignore rule.
CASES = (
    Case(
        "A",
        "Noise only",
        (BASE, A),
        EQUAL,
        Check(0, rules=SCOPED),
        Check(0, rules=jd_options(META)),
    ),
    Case(
        "A0",
        "Noise, no rules",
        (BASE, A),
        "/meta/id",
        Check(1, ("/meta/id",)),
        Check(1, ("/meta/id",)),
    ),
    Case(
        "B",
        "Ignore run ID, catch CH1 → CH9",
        (BASE, B),
        CHANNEL_ID,
        Check(1, (CHANNEL_ID,), SCOPED),
        Check(1, (CHANNEL_ID,), jd_options(META)),
    ),
    Case(
        "B2",
        "Over-broad ignore",
        (BASE, B),
        CHANNEL_ID,
        Check(0, rules=("--ignore", "id")),
        Check(
            0,
            rules=jd_options(META, ignore("channels", 0, "id"), ignore("channels", 1, "id")),
            gap="jd has no recursive key-name ignore. Explicit DIFF_OFF paths were used.",
        ),
    ),
    Case(
        "C",
        "Reorder, no rules",
        (A, C),
        REORDER,
        Check(1, INDEX_PATHS),
        Check(1, ("/channels/0", "/channels/2")),
    ),
    Case(
        "C2",
        "Reorder, match by id",
        (A, C),
        EQUAL,
        Check(0, rules=MATCH_ID),
        Check(0, rules=KEYED),
        fallback=Check(1, INDEX_PATHS, gap="No keyed arrays. The fallback compares by index."),
    ),
    Case(
        "D1",
        "Decimal drift, defaults",
        (A, D),
        GAIN,
        Check(0),
        Check(0),
    ),
    Case(
        "D2",
        "Exact decimal drift",
        (A, D),
        GAIN,
        Check(1, (GAIN,), ("--exact-decimals",)),
        Check(0, rules=("-precision", "0"), gap="Zero tolerance still compares binary floats."),
    ),
    Case(
        "E",
        "Malformed JSON",
        (BASE, E),
        REJECT,
        Check(2, stderr_contains="Expecting ',' delimiter"),
        Check(2, stderr_contains="unexpected end of JSON input"),
    ),
    Case(
        "F",
        "Missing file",
        (BASE, "missing.json"),
        REJECT,
        Check(2, stderr_contains="No such file or directory"),
        Check(2, stderr_contains="no such file or directory"),
    ),
    Case(
        "G",
        "Absolute tolerance 0.001",
        ("gain-left.json", "gain-right.json"),
        EQUAL,
        Check(0, rules=("--tolerance", "/channels/*/gain=0.001")),
        Check(0, rules=("-precision", "0.001")),
        fallback=Check(1, (GAIN,), gap="No numeric tolerance. The fallback compares by value."),
    ),
    Case(
        "H",
        "Duplicate object key",
        ("duplicate-key.json", "single-key.json"),
        REJECT,
        Check(2, stderr_contains="Duplicate object key: 'a'"),
        Check(0),
    ),
    Case(
        "I",
        "Duplicate channel id",
        ("duplicate-id.json", "single-id.json"),
        REJECT,
        Check(
            2,
            rules=MATCH_ID,
            stderr_contains="old document /channels index 1: duplicate 'id' value 'CH1'",
        ),
        Check(0, rules=KEYED),
        fallback=Check(
            1, (GAIN, "/channels/1"), gap="No keyed arrays. The fallback compares by index."
        ),
    ),
    Case(
        "J",
        "Scoped ignore leaks to sibling",
        ("siblings-left.json", "siblings-right.json"),
        "/other/id",
        Check(1, ("/other/id",), SCOPED),
        Check(0, rules=jd_options(META)),
    ),
)


def config_tokens(rules):
    # Expand the -opts payload into one token per operation at each path.
    if rules and rules[0] == "-opts":
        return 1 + sum(len(option["^"]) for option in json.loads(rules[1]))
    return len(rules)


def jd_pointer(header):
    components = json.loads(header)
    if not isinstance(components, list) or any(type(c) not in (str, int) for c in components):
        raise ValueError(f"Expected a jd key/index path, got {header!r}")
    return "".join("/" + str(c).replace("~", "~0").replace("/", "~1") for c in components)


def check_output(tool, check, proc):
    if proc.returncode != check.exit_code:
        raise ValueError(f"expected exit {check.exit_code}, got {proc.returncode}")
    if check.stderr_contains:
        if proc.stdout or check.stderr_contains not in proc.stderr:
            raise ValueError(
                f"expected empty stdout and stderr containing {check.stderr_contains!r}"
            )
        return []
    if proc.stderr:
        raise ValueError("unexpected stderr")
    if tool == "json-diff":
        diffs = json.loads(proc.stdout)
        if not isinstance(diffs, list):
            raise ValueError("expected a JSON array")
        paths = [diff["pointer"] for diff in diffs]
    else:
        if proc.returncode == 0 and proc.stdout:
            raise ValueError("expected empty jd stdout when equal")
        paths = [jd_pointer(s[2:]) for s in proc.stdout.splitlines() if s.startswith("@ ")]
    if sorted(paths) != sorted(check.paths):
        raise ValueError(f"expected paths {check.paths}, got {paths}")
    return paths


def verdict(ideal, code, paths, stdout_empty, stderr):
    if ideal == REJECT:
        valid_error = code == 2 and stdout_empty and stderr
        return "ERROR-HANDLING OK" if valid_error else "ERROR-HANDLING BAD"
    if ideal == EQUAL:
        return "OK" if code == 0 else "FALSE POSITIVE"
    found = bool(paths) if ideal == REORDER else ideal in paths
    return "OK" if code == 1 and found else "MISSED"


def measure(case, tool, command, check, runs, cwd, env):
    args = (*command, *check.rules, *case.inputs)
    samples = []
    for trial in range(runs):
        start = time.perf_counter()
        proc = subprocess.run(args, cwd=cwd, env=env, capture_output=True, encoding="utf-8")
        samples.append((time.perf_counter() - start) * 1000)
        try:
            paths = check_output(tool, check, proc)
        except (ValueError, KeyError, TypeError) as exc:
            raise ValueError(
                f"{case.key} {tool} run {trial + 1}: {exc}\n"
                f"stdout={proc.stdout[:500]!r} stderr={proc.stderr[:500]!r}"
            ) from exc
        if trial == 0:
            stderr = proc.stderr.partition("\n")[0]
            result = {
                "rules": check.rules,
                "config_tokens": config_tokens(check.rules),
                "gap": check.gap,
                "paths": paths,
                "exit_code": proc.returncode,
                "stdout_empty": not proc.stdout,
                "stderr_first_line": stderr,
                "verdict": verdict(case.ideal, proc.returncode, paths, not proc.stdout, stderr),
            }
    result["samples_ms"] = samples
    result["median_ms"] = statistics.median(samples)
    return result


def benchmark(args, cwd):
    for filename in (BASE, A, B, C, D, E):
        shutil.copyfile(FIXTURES / filename, cwd / filename)
    for filename, content in GENERATED.items():
        (cwd / filename).write_text(content, encoding="utf-8")

    src = args.json_diff_src.resolve() / "src"
    if not (src / "json_diff" / "cli.py").is_file():
        raise ValueError(f"json_diff/cli.py not found in {src}")
    env = dict(os.environ, PYTHONPATH=str(src), PYTHONDONTWRITEBYTECODE="1", LC_ALL="C")
    python = (sys.executable, "-m", "json_diff.cli")
    jd = (str(args.jd.resolve()),)
    options = subprocess.check_output(
        (*python, "compare", "--help"), cwd=cwd, env=env, text=True
    ).split()
    report = {
        "label": args.label,
        "runs": args.runs,
        "platform": platform.platform(),
        "python": platform.python_version(),
        "click": version("click"),
        "rich": version("rich"),
        "json_diff_version": subprocess.check_output(
            (*python, "--version"), cwd=cwd, env=env, text=True
        ).split()[-1],
        "jd_version": subprocess.check_output(
            (*jd, "-version"), cwd=cwd, env=env, text=True
        ).split()[-1],
        "jd_sha256": hashlib.sha256(args.jd.read_bytes()).hexdigest(),
        "input_sha256": {
            file.name: hashlib.sha256(file.read_bytes()).hexdigest()
            for file in sorted(cwd.glob("*.json"))
        },
        "cases": [],
    }
    for case in CASES:
        row = {
            "id": case.key,
            "name": case.name,
            "inputs": case.inputs,
            "ideal_verdict": case.ideal,
        }
        selected = case.json_diff
        if case.fallback and selected.rules[0] not in options:
            selected = case.fallback
        for tool, command, check in (
            ("json-diff", (*python, "compare", "--json-output"), selected),
            ("jd", jd, case.jd),
        ):
            row[tool] = measure(case, tool, command, check, args.runs, cwd, env)
        report["cases"].append(row)
    return report


def tool_cells(result):
    status = result["verdict"]
    if result["gap"]:
        status = "NO EQUIVALENT · " + status + "<br>" + result["gap"]
    paths = ", ".join(f"`{path}`" for path in result["paths"])
    if paths:
        status += "<br>" + paths
    stats = "{exit_code} / {config_tokens} / {median_ms:.3f}".format(**result)
    return f"{status} | {stats}"


def markdown(report):
    unit = "run" if report["runs"] == 1 else "runs"
    lines = [
        "# json-diff vs jd" + (f" — {report['label']}" if report["label"] else ""),
        "",
        "json-diff {json_diff_version} (Python {python}, Click {click}, Rich {rich}) "
        "and jd {jd_version} on {platform}.".format(**report),
        "",
        f"jd SHA-256 `{report['jd_sha256']}`",
        "",
        f"Median wall time over **{report['runs']} {unit} per command**. These tiny synthetic "
        "inputs emphasize startup. Each json-diff invocation starts Python and loads Click "
        "and Rich. jd is a static Go binary. Times measure complete CLI invocations and "
        "do not isolate the diff algorithms.",
        "",
        "Each result shows the verdict and any reported JSON Pointers. The adjacent numbers "
        "give exit code / configuration tokens / median milliseconds. NO EQUIVALENT flags a "
        "missing rule and shows how the fallback performed. An ideal pointer must be reported.",
        "",
        "| Case | Ideal verdict | json-diff | Exit / tokens / ms | jd | Exit / tokens / ms |",
        "|---|---|---|---:|---|---:|",
    ]
    for row in report["cases"]:
        ideal = row["ideal_verdict"]
        if ideal.startswith("/"):
            ideal = f"`{ideal}`"
        lines.append(
            f"| **{row['id']}** {row['name']} | {ideal} | "
            f"{tool_cells(row['json-diff'])} | {tool_cells(row['jd'])} |"
        )
    lines.extend(
        [
            "",
            "## Input diagnostics",
            "",
            "First stderr line from the first run. A dash means empty stderr.",
            "",
            "| Case | Tool | Exit | Stdout empty | Stderr |",
            "|---|---|---:|---|---|",
        ]
    )
    for row in report["cases"]:
        if row["ideal_verdict"] != REJECT:
            continue
        for tool in ("json-diff", "jd"):
            result = row[tool]
            empty = "yes" if result["stdout_empty"] else "no"
            error = result["stderr_first_line"].replace("|", r"\|")
            message = f"`{error}`" if error else "—"
            lines.append(f"| {row['id']} | {tool} | {result['exit_code']} | {empty} | {message} |")
    lines.extend(
        [
            "",
            "## Reading the comparison",
            "",
            "- C treats order as significant. jd reports edit positions in the evolving array. "
            "Its removal at `/channels/2` follows an insertion at `/channels/0`.",
            "- C, C2, D1 and D2 use response A on the left so the run ID already matches.",
            "- H and I require duplicate input to produce exit 2, empty stdout and a diagnostic.",
            f"- J tests only the rule form `-opts '{jd_options(META)[1]}'`. "
            f"With this rule, jd {report['jd_version']} exited 0 with empty stdout and stderr. "
            "json-diff reported `/other/id`.",
        ]
    )
    lines.extend(["", "See [the benchmark guide](README.md) for rules and token counting.", ""])
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json-diff-src", type=Path, required=True, help="json-diff repo root")
    parser.add_argument("--jd", type=Path, required=True, help="path to the jd executable")
    parser.add_argument("--runs", type=int, default=15, help="trials per command (default 15)")
    parser.add_argument("--out-md", type=Path, default=Path("bench/results.md"))
    parser.add_argument("--out-json", type=Path, default=Path("bench/results.json"))
    parser.add_argument("--label", default="")
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be positive")
    if args.out_md.resolve() == args.out_json.resolve():
        parser.error("use different paths for --out-md and --out-json")
    try:
        with tempfile.TemporaryDirectory(prefix="compare-jd-") as directory:
            report = benchmark(args, Path(directory))
        for path in (args.out_md, args.out_json):
            path.parent.mkdir(parents=True, exist_ok=True)
        args.out_md.write_text(markdown(report), encoding="utf-8")
        args.out_json.write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    except PackageNotFoundError as exc:
        parser.exit(1, f"Install the json-diff CLI dependencies (Click and Rich) first. {exc}\n")
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Benchmark failed: {exc}\n")
    print(f"Wrote {args.out_md} and {args.out_json}")


if __name__ == "__main__":
    main()
