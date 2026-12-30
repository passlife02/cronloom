"""Crontab reader and static linter.

This is a static reader. It never installs a crontab, touches ``crontab -e``,
executes commands or starts a daemon. It understands comments, blank lines,
environment assignments, CRON_TZ, standard macros and five-field jobs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .schedule import CronError, Schedule, format_instant, get_timezone, next_fires, parse_instant

__all__ = ["CrontabResult", "Job", "parse_crontab", "lint_crontab"]

_ENV_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")


@dataclass
class Job:
    line_no: int
    raw: str
    schedule_text: str
    command: str
    schedule: Schedule | None = None
    timezone: str | None = None
    next_runs: list[str] = field(default_factory=list)
    error: str | None = None
    reboot: bool = False

    @property
    def ok(self) -> bool:
        return self.error is None

    def as_dict(self) -> dict[str, Any]:
        return {
            "line": self.line_no,
            "schedule": self.schedule_text,
            "command": self.command,
            "timezone": self.timezone,
            "description": None if self.schedule is None else _describe(self.schedule),
            "next": list(self.next_runs),
            "error": self.error,
            "reboot": self.reboot,
            "ok": self.ok,
        }


def _describe(schedule: Schedule) -> str:
    from .schedule import describe

    return describe(schedule)


@dataclass
class CrontabResult:
    source: str
    default_timezone: str | None
    from_instant: str
    jobs: list[Job]
    environment: dict[str, str]
    errors: list[str]
    warnings: list[str]
    collisions: list[dict[str, Any]]

    @property
    def ok(self) -> bool:
        return not self.errors

    def summary(self) -> dict[str, int]:
        return {
            "lines": len(self.jobs),
            "jobs": len(self.jobs),
            "valid_jobs": sum(1 for j in self.jobs if j.ok),
            "errors": len(self.errors),
            "warnings": len(self.warnings),
            "collisions": len(self.collisions),
        }

    def as_dict(self) -> dict[str, Any]:
        return {
            "schema": 1,
            "source": self.source,
            "timezone": self.default_timezone or "local",
            "from": self.from_instant,
            "summary": self.summary(),
            "jobs": [j.as_dict() for j in self.jobs],
            "environment": self.environment,
            "errors": self.errors,
            "warnings": self.warnings,
            "collisions": self.collisions,
        }


def _coerce_start(from_time: str | datetime | None, default_tz: str | None) -> datetime:
    tz = get_timezone(default_tz)
    if from_time is None:
        return datetime.now(tz)
    if isinstance(from_time, datetime):
        return from_time.replace(tzinfo=tz) if from_time.tzinfo is None else from_time.astimezone(tz)
    return parse_instant(from_time, tz)


def parse_crontab(
    text: str,
    *,
    source: str = "<crontab>",
    from_time: str | datetime | None = None,
    count: int = 2,
    default_tz: str | None = None,
) -> CrontabResult:
    """Parse and lint crontab text. Never executes commands or reads the system crontab."""
    if count < 0:
        raise CronError("count cannot be negative")
    base_tz = get_timezone(default_tz)
    start = _coerce_start(from_time, default_tz)
    jobs: list[Job] = []
    errors: list[str] = []
    warnings: list[str] = []
    environment: dict[str, str] = {}
    current_tz = default_tz
    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        env_match = _ENV_RE.match(stripped)
        if env_match:
            key, value = env_match.group(1), env_match.group(2).strip()
            if (len(value) >= 2) and value[0] == value[-1] and value[0] in {"'", '"'}:
                value = value[1:-1]
            environment[key] = value
            if key == "CRON_TZ":
                current_tz = value or None
            continue
        if stripped.startswith("@"):
            pieces = stripped.split(None, 1)
            schedule_text = pieces[0]
            command = pieces[1].strip() if len(pieces) > 1 else ""
            if not command:
                error = f"line {line_no}: missing command"
                errors.append(error)
                jobs.append(Job(line_no, raw_line, schedule_text, "", error=error))
                continue
            if schedule_text.lower() == "@reboot":
                jobs.append(
                    Job(line_no, raw_line, "@reboot", command, timezone=current_tz, reboot=True)
                )
                warnings.append(f"line {line_no}: @reboot has no predictable firing time")
                continue
        else:
            pieces = stripped.split(None, 5)
            if len(pieces) < 6:
                error = f"line {line_no}: expected 5 schedule fields followed by a command"
                errors.append(error)
                jobs.append(Job(line_no, raw_line, "", stripped, error=error))
                continue
            schedule_text = " ".join(pieces[:5])
            command = pieces[5].strip()
        job = Job(line_no, raw_line, schedule_text, command, timezone=current_tz)
        try:
            sched = Schedule.parse(schedule_text)
        except CronError as exc:
            job.error = str(exc)
            jobs.append(job)
            errors.append(f"line {line_no}: {exc}")
            continue
        job.schedule = sched
        try:
            runs = next_fires(sched, count=count, start=start, tz_name=current_tz)
        except CronError as exc:
            job.error = str(exc)
            jobs.append(job)
            errors.append(f"line {line_no}: {exc}")
            continue
        job.next_runs = [format_instant(run) for run in runs]
        jobs.append(job)

    # Observed collisions inside the common projection window. UTC keys avoid
    # reporting the same instant twice when two jobs use different timezones.
    buckets: dict[datetime, list[Job]] = {}
    for job in jobs:
        if not job.ok:
            continue
        for run in job.next_runs:
            instant = datetime.fromisoformat(run).astimezone(timezone.utc)
            buckets.setdefault(instant, []).append(job)
    collisions: list[dict[str, Any]] = []
    for instant in sorted(buckets):
        same = buckets[instant]
        if len(same) < 2:
            continue
        collisions.append(
            {
                "at": instant.isoformat(timespec="seconds"),
                "lines": [j.line_no for j in same],
                "schedules": [j.schedule_text for j in same],
                "commands": [j.command for j in same],
            }
        )
    return CrontabResult(
        source=source,
        default_timezone=default_tz,
        from_instant=format_instant(start),
        jobs=jobs,
        environment=environment,
        errors=errors,
        warnings=warnings,
        collisions=collisions,
    )


def lint_crontab(
    path: str | Path,
    *,
    from_time: str | datetime | None = None,
    count: int = 2,
    default_tz: str | None = None,
) -> CrontabResult:
    """Read a UTF-8 crontab file and return a lint result."""
    file_path = Path(path)
    text = file_path.read_text(encoding="utf-8-sig")
    return parse_crontab(
        text,
        source=str(file_path),
        from_time=from_time,
        count=count,
        default_tz=default_tz,
    )
