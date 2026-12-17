from __future__ import annotations

import csv
from pathlib import Path
from typing import TextIO

from ._checks import Affected, ProfileChecks
from .models import GateResult, Issue, Severity, Status
from .profiles import Profile, get_profile

DEFAULT_MAX_EXAMPLES = 5

MESSAGES = {
    "wide": "more fields than the header",
    "short": "fewer fields than the header",
    "header": "header needs distinct, nonblank names after trimming",
    "empty": "no data records",
    "quotes": "CSV parsing failed (check quoting or field size)",
    "encoding": "expected UTF-8 input",
    "read": "could not read CSV file",
}


def validate_csv(
    path: Path,
    profile_name: str = "generic",
    *,
    profile: Profile | None = None,
    max_examples: int = DEFAULT_MAX_EXAMPLES,
    config: str | None = None,
    require_structure: bool = False,
) -> GateResult:
    """Validate one CSV file against a profile.

    ``profile`` overrides ``profile_name`` when given (for project-specific
    profiles loaded with :func:`csv_quality_gate.profiles.load_config`).
    ``max_examples`` caps how many affected line numbers each issue carries as
    evidence; ``0`` keeps the affected-row count but lists no rows.
    With ``require_structure=True``, structural failures take precedence:
    no profile findings are reported for misaligned or unparseable tables.
    The default retains the original Python API's OSError behavior.
    """
    if profile is None:
        profile = get_profile(profile_name)
    if max_examples < 0:
        raise ValueError("max_examples must be >= 0")
    try:
        with path.open(newline="", encoding="utf-8-sig") as handle:
            return inspect_table(
                handle, str(path), max_examples, profile=profile, config=config,
                require_structure=require_structure,
            )
    except OSError:
        if not require_structure:
            raise
        issue = Issue(Severity.ERROR, MESSAGES["read"])
        return GateResult(str(path), profile.name, 0, [issue], Status.FAIL, config)


def inspect_table(
    stream: TextIO,
    path: str,
    limit: int,
    *,
    profile: Profile | None = None,
    config: str | None = None,
    require_structure: bool = True,
) -> GateResult:
    """Scan once. Without a profile, perform just the structure check."""
    reader = csv.reader(stream, strict=require_structure)
    name = profile.name if profile else "structure"
    issues: list[Issue] = []
    widths: dict[str, Affected] = {}
    rows = 0
    checks = None
    try:
        header = next(reader, [])
        if require_structure:
            names = {field.strip() for field in header}
            if not names or "" in names or len(names) != len(header):
                issues.append(Issue(Severity.ERROR, MESSAGES["header"]))
        if profile and not issues:
            checks = ProfileChecks(profile, header, limit)
        for record in reader:
            if not record:  # Blank physical lines between records.
                continue
            rows += 1
            if require_structure and len(record) != len(header):
                key = "wide" if len(record) > len(header) else "short"
                if key not in widths:
                    widths[key] = Affected(limit)
                widths[key].add(reader.line_num)
                # Column positions are unreliable. Keep scanning only for shape.
                checks = None
            if checks:
                checks.observe(record, reader.line_num)
        if require_structure and not rows:
            issues.append(Issue(Severity.ERROR, MESSAGES["empty"]))
    except UnicodeDecodeError:
        if not require_structure:
            rows = 0
        message = MESSAGES["encoding"] if require_structure else "csv is not valid UTF-8"
        issues.append(Issue(Severity.ERROR, message))
    except csv.Error as exc:
        if not require_structure:
            rows = 0
        message = MESSAGES["quotes"] if require_structure else f"csv parse error: {exc}"
        issues.append(Issue(Severity.ERROR, message))
    except OSError:
        if not require_structure:
            raise
        issues.append(Issue(Severity.ERROR, MESSAGES["read"]))

    for key, affected in widths.items():
        issues.append(Issue(Severity.ERROR, MESSAGES[key], affected.evidence("*")))
    if checks and not issues:
        issues = checks.issues(rows)
    status = Status.PASS
    if issues:
        status = Status.FAIL if any(i.severity is Severity.ERROR for i in issues) else Status.WARN
    return GateResult(path, name, rows, issues, status, config)
