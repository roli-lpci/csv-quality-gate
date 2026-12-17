"""Profile checks accumulated as records arrive."""

from __future__ import annotations

from dataclasses import dataclass, field

from .models import Evidence, Issue, Severity
from .profiles import Profile, compile_patterns


@dataclass
class Affected:
    limit: int
    total: int = 0
    lines: list[int] = field(default_factory=list)

    def add(self, line: int) -> None:
        self.total += 1
        if len(self.lines) < self.limit:
            self.lines.append(line)

    def evidence(self, column: str) -> Evidence:
        return Evidence(column, self.total, tuple(self.lines))


def _percent(rate: float) -> str:
    return f"{rate * 100:.6g}%"


class ProfileChecks:
    def __init__(self, profile: Profile, header: list[str], limit: int):
        self.profile = profile
        # DictReader used the last value of identical keys. When distinct
        # names trim to the same key, the first raw spelling took precedence.
        self.columns: dict[str, int] = {}
        for name, index in {name: i for i, name in enumerate(header)}.items():
            self.columns.setdefault(name.strip(), index)

        self.empty = [
            (name, self.columns[name], Affected(limit))
            for name in profile.critical_columns if name in self.columns
        ]
        self.key = self.columns.get(profile.duplicate_column) if profile.duplicate_column else None
        self.seen: set[str] = set()
        self.duplicates = Affected(limit)
        column = profile.suspicious_column
        self.target = self.columns.get(column) if column else None
        self.patterns = (
            compile_patterns(profile.suspicious_patterns) if self.target is not None else []
        )
        self.suspicious = Affected(limit)

    def observe(self, row: list[str], line: int) -> None:
        for _, index, affected in self.empty:
            if index >= len(row) or not row[index].strip():
                affected.add(line)
        if self.key is not None and self.key < len(row):
            value = row[self.key].strip().casefold()
            if value:
                if value in self.seen:
                    self.duplicates.add(line)
                self.seen.add(value)
        if self.target is not None:
            value = row[self.target].strip() if self.target < len(row) else ""
            if any(pattern.search(value) for pattern in self.patterns):
                self.suspicious.add(line)

    def issues(self, rows: int) -> list[Issue]:
        profile = self.profile
        issues = [
            Issue(Severity.ERROR, f"missing required column: {name}")
            for name in profile.required_columns if name not in self.columns
        ]
        if not rows:
            issues.append(Issue(Severity.ERROR, "csv has no data rows"))
            return issues

        def check_rate(
            column: str, affected: Affected, warning: float, fail: float, template: str
        ) -> None:
            # A zero threshold means any occurrence.
            if not affected.total:
                return
            rate = affected.total / rows
            if rate >= fail:
                severity, kind, threshold = Severity.ERROR, "fail", fail
            elif rate >= warning:
                severity, kind, threshold = Severity.WARNING, "warning", warning
            else:
                return
            # Keep familiar whole percentages unless rounding would hide
            # a small rate or make a threshold comparison misleading.
            value = f"{rate:.0%}"
            boundary = _percent(threshold)
            if rate < 0.01 or value in (f"{threshold:.0%}", f"{fail:.0%}", "100%"):
                value = _percent(rate)
            comparison = "meets" if value == boundary else "exceeds"
            message = template.format(
                column=column, rate=value, comparison=comparison, kind=kind, threshold=boundary
            )
            issues.append(Issue(severity, message, affected.evidence(column)))

        for name, _, affected in self.empty:
            check_rate(
                name, affected, profile.empty_warning_rate, profile.empty_fail_rate,
                "empty rate for {column} is {rate}, {comparison} {kind} threshold {threshold}",
            )
        if profile.duplicate_column:
            check_rate(
                profile.duplicate_column, self.duplicates,
                profile.duplicate_warning_rate, profile.duplicate_fail_rate,
                "duplicate rate {rate} {comparison} {kind} threshold {threshold}",
            )
        if profile.suspicious_column:
            check_rate(
                profile.suspicious_column, self.suspicious,
                profile.suspicious_warning_rate, profile.suspicious_fail_rate,
                "suspicious {column} rate is {rate}",
            )
        return issues
