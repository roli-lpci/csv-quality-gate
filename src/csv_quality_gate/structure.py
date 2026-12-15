"""Header and record checks independent of any business schema."""

from __future__ import annotations

import argparse
import csv
from collections import Counter
from io import StringIO
from pathlib import Path
from typing import TextIO

from .models import Evidence, GateResult, Issue, Severity, Status
from .report import exit_code, to_json, to_json_many, to_text_many
from .validator import DEFAULT_MAX_EXAMPLES

# Fixed examples and fixed messages keep shared reviews independent of source text.
EXAMPLES = {
    "valid": 'id,city\n1,"Portland, OR"\n',
    "wide": "id,city\n1,Portland, OR\n",
    "short": "id,city\n1\n",
    "header": "id,id\n1,2\n",
    "empty": "id,city\n",
    "quotes": 'id,city\n1,"Portland\n',
}
MESSAGES = {
    "wide": "more fields than the header",
    "short": "fewer fields than the header",
    "header": "header needs distinct, nonblank names after trimming",
    "empty": "no data records",
    "quotes": "CSV parsing failed (check quoting or field size)",
    "encoding": "expected UTF-8 input",
    "read": "could not read CSV file",
}


def _inspect(stream: TextIO, path: str, limit: int) -> GateResult:
    reader = csv.reader(stream, strict=True)
    counts: Counter[str] = Counter()
    lines: dict[str, list[int]] = {"wide": [], "short": []}
    issues = []
    rows = 0
    try:
        header = [name.strip() for name in next(reader, [])]
        if not header or "" in header or len(set(header)) != len(header):
            issues.append(Issue(Severity.ERROR, MESSAGES["header"]))
        for record in reader:
            if not record:  # Blank physical lines between records.
                continue
            rows += 1
            if len(record) == len(header):
                continue
            key = "wide" if len(record) > len(header) else "short"
            counts[key] += 1
            if len(lines[key]) < limit:
                lines[key].append(reader.line_num)
        if not rows:
            issues.append(Issue(Severity.ERROR, MESSAGES["empty"]))
    except UnicodeDecodeError:
        issues.append(Issue(Severity.ERROR, MESSAGES["encoding"]))
    except csv.Error:
        issues.append(Issue(Severity.ERROR, MESSAGES["quotes"]))
    except OSError:
        issues.append(Issue(Severity.ERROR, MESSAGES["read"]))
    for key, count in counts.items():
        evidence = Evidence("*", count, tuple(lines[key]))
        issues.append(Issue(Severity.ERROR, MESSAGES[key], evidence))
    status = Status.FAIL if issues else Status.PASS
    return GateResult(path, "structure", rows, issues, status)


def check_table(path: Path, limit: int) -> GateResult:
    try:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            return _inspect(stream, str(path), limit)
    except OSError:
        issue = Issue(Severity.ERROR, MESSAGES["read"])
        return GateResult(str(path), "structure", 0, [issue], Status.FAIL)


def _review(results: list[GateResult]) -> str:
    failed = sum(r.status == Status.FAIL for r in results)
    output = [
        "### CSV structure review",
        f"Files checked {len(results)} · Failed {failed}. "
        "Only headers, CSV parsing and record widths were checked.",
    ]
    examples = []
    for key, message in MESSAGES.items():
        count = sum(any(i.message == message for i in r.issues) for r in results)
        if count:
            output.append(f"- {message} — {count} affected")
            if key in EXAMPLES:
                examples.append(key)
    if examples or not failed:
        output += [
            "",
            "Try synthetic examples with uv. Failing examples exit 2 and valid exits 0.",
            "The examples illustrate the checks without reproducing the original data.",
            "",
            "```sh",
        ]
        for name in [*examples, "valid"]:
            output.append(f"uvx csv-quality-gate==0.4.0 structure --example {name}")
        output.append("```")
    return "\n".join(output)


def configure(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("paths", nargs="*", type=Path, metavar="CSV")
    parser.add_argument("--example", choices=EXAMPLES, help="check one built-in synthetic CSV")
    parser.add_argument("--max-examples", type=int, default=DEFAULT_MAX_EXAMPLES)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--json", action="store_true", help="include local file paths and evidence")
    mode.add_argument("--review", action="store_true", help="share counts and synthetic examples")


def run(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    if bool(args.paths) == bool(args.example):
        parser.error("structure expects files or one --example")
    if args.max_examples < 0:
        parser.error("--max-examples must be >= 0")
    if args.example:
        stream = StringIO(EXAMPLES[args.example])
        results = [_inspect(stream, f"example/{args.example}.csv", args.max_examples)]
    else:
        results = [check_table(path, args.max_examples) for path in args.paths]
    if args.review:
        print(_review(results))
    elif args.json:
        print(to_json(results[0]) if len(results) == 1 else to_json_many(results))
    else:
        if args.example:
            print(EXAMPLES[args.example])
        print(to_text_many(results))
    return max(map(exit_code, results))
