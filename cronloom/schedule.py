"""Cron expression parsing, human explanation and timezone-aware projection.

Supported syntax:
  * five fields: minute hour day-of-month month day-of-week
  * six fields: second minute hour day-of-month month day-of-week
  * lists, ranges, steps (``*/15``, ``1-10/2``), month/day names
  * macros @yearly, @annually, @monthly, @weekly, @daily, @midnight, @hourly

Day-of-month / day-of-week semantics follow Vixie cron: when both fields are
restricted (neither begins with ``*``), matching either one is sufficient.
When either field begins with ``*``, both restrictions must match.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone, tzinfo
from typing import Iterator
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

__all__ = [
    "CronError",
    "Schedule",
    "describe",
    "format_instant",
    "get_timezone",
    "next_fires",
    "parse_instant",
    "parse_schedule",
]


class CronError(ValueError):
    """A cron expression, timezone or instant could not be interpreted."""


MONTHS = {name.lower(): i for i, name in enumerate(calendar.month_name) if name}
MONTHS.update({name.lower(): i for i, name in enumerate(calendar.month_abbr) if name})
MONTHS["sept"] = 9
WEEKDAYS = {
    "sun": 0,
    "sunday": 0,
    "mon": 1,
    "monday": 1,
    "tue": 2,
    "tuesday": 2,
    "wed": 3,
    "wednesday": 3,
    "thu": 4,
    "thursday": 4,
    "fri": 5,
    "friday": 5,
    "sat": 6,
    "saturday": 6,
}
MONTH_NAMES = [""] + list(calendar.month_name)[1:]
WEEKDAY_NAMES = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
MACROS = {
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
    "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
}
HORIZON_DAYS = 8 * 366 + 1


def _error(field: str, token: str) -> CronError:
    return CronError(f"{field}: invalid value {token!r}")


def _atom(token: str, field: str, lo: int, hi: int, names: dict[str, int] | None) -> int:
    raw = token.strip().lower()
    if names and raw in names:
        return names[raw]
    try:
        number = int(raw, 10)
    except ValueError:
        raise _error(field, token) from None
    if number < lo or number > hi:
        raise CronError(f"{field}: value {number} is outside {lo}-{hi}")
    return number


def _parse_field(text: str, field: str, lo: int, hi: int, names: dict[str, int] | None = None) -> frozenset[int]:
    text = text.strip()
    if not text:
        raise CronError(f"{field}: empty field")
    values: set[int] = set()
    for part in text.split(","):
        part = part.strip()
        if not part:
            raise _error(field, text)
        if "/" in part:
            base, step_text = part.split("/", 1)
            if not step_text.isdigit() or int(step_text) <= 0:
                raise CronError(f"{field}: step must be a positive integer in {part!r}")
            step = int(step_text)
            if not base:
                base = "*"
        else:
            base, step = part, 1
        if base == "*":
            start, end = lo, hi
        elif "-" in base:
            left, right = base.split("-", 1)
            start = _atom(left, field, lo, hi, names)
            end = _atom(right, field, lo, hi, names)
            if end < start:
                raise CronError(f"{field}: range start is greater than range end in {part!r}")
        else:
            start = _atom(base, field, lo, hi, names)
            end = hi if "/" in part else start
        values.update(range(start, end + 1, step))
    if not values:
        raise _error(field, text)
    return frozenset(values)


def parse_schedule(expression: str) -> "Schedule":
    """Parse a five- or six-field expression, or a standard cron macro."""
    return Schedule.parse(expression)


@dataclass(frozen=True)
class Schedule:
    """A compiled cron expression. Instances are immutable and hashable."""

    raw: str
    minute: frozenset[int]
    hour: frozenset[int]
    day_of_month: frozenset[int]
    month: frozenset[int]
    day_of_week: frozenset[int]
    seconds: frozenset[int] | None = None
    dom_star: bool = False
    dow_star: bool = False

    @classmethod
    def parse(cls, expression: str) -> "Schedule":
        raw = (expression or "").strip()
        if not raw:
            raise CronError("empty cron expression")
        if raw.startswith("@"):
            key = raw.lower()
            if key == "@reboot":
                raise CronError("@reboot has no fixed-time occurrences; use `cronloom lint` to inspect it")
            if key not in MACROS:
                raise CronError(f"unsupported macro {raw!r}; supported: {', '.join(MACROS)}")
            raw = MACROS[key]
        parts = raw.split()
        if len(parts) == 6:
            sec_text, min_text, hour_text, dom_text, month_text, dow_text = parts
            seconds: frozenset[int] | None = _parse_field(sec_text, "second", 0, 59)
        elif len(parts) == 5:
            min_text, hour_text, dom_text, month_text, dow_text = parts
            seconds = None
        else:
            raise CronError(f"expected 5 fields (or 6 with seconds), got {len(parts)}: {expression!r}")
        minute = _parse_field(min_text, "minute", 0, 59)
        hour = _parse_field(hour_text, "hour", 0, 23)
        dom = _parse_field(dom_text, "day-of-month", 1, 31)
        month = _parse_field(month_text, "month", 1, 12, MONTHS)
        raw_dow = _parse_field(dow_text, "day-of-week", 0, 7, WEEKDAYS)
        # Cron accepts 7 as Sunday; fold it into 0 only after the range has expanded.
        dow = frozenset(0 if value == 7 else value for value in raw_dow)
        return cls(
            raw=" ".join(parts),
            minute=minute,
            hour=hour,
            day_of_month=dom,
            month=month,
            day_of_week=dow,
            seconds=seconds,
            dom_star=dom_text.startswith("*"),
            dow_star=dow_text.startswith("*"),
        )

    @property
    def has_seconds(self) -> bool:
        return self.seconds is not None

    def day_matches(self, d: date) -> bool:
        if d.month not in self.month:
            return False
        dom_ok = d.day in self.day_of_month
        # datetime.weekday(): Monday=0 .. Sunday=6; cron: Sunday=0 .. Saturday=6.
        dow_ok = ((d.weekday() + 1) % 7) in self.day_of_week
        if self.dom_star or self.dow_star:
            return dom_ok and dow_ok
        return dom_ok or dow_ok

    def matches(self, moment: datetime) -> bool:
        """Whether an aware datetime is one of this schedule's firing instants."""
        if not self.day_matches(moment.date()):
            return False
        if moment.hour not in self.hour or moment.minute not in self.minute:
            return False
        if self.seconds is None:
            return moment.second == 0 and moment.microsecond == 0
        return moment.second in self.seconds and moment.microsecond == 0

    def iter_occurrences(self, start: datetime, tz: tzinfo | None = None) -> Iterator[datetime]:
        """Yield strictly-later firing instants.

        Naive ``start`` values are interpreted in ``tz``; aware values are
        converted to it. Nonexistent wall times are skipped. At a repeated
        fall-back hour only the first occurrence (PEP 495 fold=0) is yielded,
        so one wall-clock time produces one firing per schedule.
        """
        if tz is None:
            tz = get_timezone(None)
        local = start.replace(tzinfo=tz) if start.tzinfo is None else start.astimezone(tz)
        first_day = local.date()
        hour_values = sorted(self.hour)
        minute_values = sorted(self.minute)
        second_values = sorted(self.seconds) if self.seconds is not None else [0]
        last_utc: datetime | None = None
        for offset in range(HORIZON_DAYS):
            d = first_day + timedelta(days=offset)
            if not self.day_matches(d):
                continue
            for hour_value in hour_values:
                for minute_value in minute_values:
                    for second_value in second_values:
                        candidate = datetime(
                            d.year,
                            d.month,
                            d.day,
                            hour_value,
                            minute_value,
                            second_value,
                            tzinfo=tz,
                            fold=0,
                        )
                        if candidate <= local:
                            continue
                        # Round-trip through UTC: rejects wall times skipped by a DST jump.
                        back = candidate.astimezone(timezone.utc).astimezone(tz)
                        if back.replace(tzinfo=None) != candidate.replace(tzinfo=None) or back.fold != 0:
                            continue
                        utc = candidate.astimezone(timezone.utc)
                        if last_utc is not None and utc <= last_utc:
                            continue
                        last_utc = utc
                        yield candidate
        return

    def next(self, count: int = 5, start: datetime | None = None, tz_name: str | None = None) -> list[datetime]:
        """Return up to ``count`` next firings, or raise when none exist in the horizon."""
        return next_fires(self, count=count, start=start, tz_name=tz_name)


def describe(schedule: Schedule | str) -> str:
    """Return a compact English reading of a schedule."""
    if isinstance(schedule, str):
        schedule = Schedule.parse(schedule)
    s = schedule
    secs = sorted(s.seconds) if s.seconds is not None else None
    mins, hours = sorted(s.minute), sorted(s.hour)
    if secs is None:
        if len(mins) == 60 and len(hours) == 24:
            time_text = "Every minute"
        elif len(mins) == 60:
            time_text = "Every minute during hours " + ", ".join(f"{h:02d}" for h in hours)
        elif len(hours) == 24 and len(mins) == 1:
            time_text = f"At minute {mins[0]} of every hour"
        elif len(hours) == 24:
            time_text = "At minutes " + ", ".join(str(m) for m in mins) + " of every hour"
        elif len(hours) * len(mins) <= 6:
            time_text = "At " + ", ".join(f"{h:02d}:{m:02d}" for h in hours for m in mins)
        else:
            time_text = (
                "At minutes " + ", ".join(str(m) for m in mins) + " during hours "
                + ", ".join(f"{h:02d}" for h in hours)
            )
    else:
        assert secs is not None
        if len(secs) == 60 and len(mins) == 60 and len(hours) == 24:
            time_text = "Every second"
        elif len(secs) * len(mins) * len(hours) <= 6:
            time_text = "At " + ", ".join(
                f"{h:02d}:{m:02d}:{sec:02d}" for h in hours for m in mins for sec in secs
            )
        else:
            sec_text = "every second" if len(secs) == 60 else (
                f"second {secs[0]}" if len(secs) == 1 else "seconds " + ",".join(map(str, secs))
            )
            min_text = "every minute" if len(mins) == 60 else (
                f"minute {mins[0]}" if len(mins) == 1 else "minutes " + ",".join(map(str, mins))
            )
            hour_text = "every hour" if len(hours) == 24 else (
                f"hour {hours[0]:02d}" if len(hours) == 1 else "hours " + ",".join(f"{h:02d}" for h in hours)
            )
            time_text = f"At {sec_text} of {min_text} of {hour_text}"
    dom_all = len(s.day_of_month) == 31
    dow_all = len(s.day_of_week) == 7
    month_all = len(s.month) == 12
    chunks: list[str] = []
    if not month_all:
        chunks.append("in " + ", ".join(MONTH_NAMES[m] for m in sorted(s.month)))
    dom_part = "" if dom_all else "day " + ", ".join(map(str, sorted(s.day_of_month))) + " of the month"
    dow_part = "" if dow_all else ", ".join(WEEKDAY_NAMES[d] for d in sorted(s.day_of_week))
    if dom_part and dow_part:
        join = " and " if (s.dom_star or s.dow_star) else " or "
        chunks.append("on " + dom_part + join + "on " + dow_part)
    elif dom_part:
        chunks.append("on " + dom_part)
    elif dow_part:
        chunks.append("on " + dow_part)
    if not chunks and not month_all:
        chunks.append("every day")
    return time_text + ((" " + " ".join(chunks)) if chunks else "") + "."


def get_timezone(name: str | None) -> tzinfo:
    """Resolve an IANA zone name; None means the machine's local timezone."""
    if not name:
        local = datetime.now().astimezone().tzinfo
        return local or timezone.utc
    if name.strip().upper() in {"UTC", "Z", "ETC/UTC"}:
        return timezone.utc
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise CronError(f"unknown timezone {name!r} (install tzdata for IANA zones offline)") from exc


def parse_instant(text: str | None, tz: tzinfo) -> datetime:
    """Parse an ISO-8601 instant; naive values are interpreted in ``tz``."""
    if text is None:
        return datetime.now(tz)
    raw = text.strip()
    if raw.endswith(("z", "Z")):
        raw = raw[:-1] + "+00:00"
    try:
        value = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise CronError(f"invalid ISO-8601 instant {text!r}") from exc
    if value.tzinfo is None:
        return value.replace(tzinfo=tz)
    return value.astimezone(tz)


def format_instant(value: datetime) -> str:
    return value.isoformat(timespec="seconds")


def next_fires(
    expression: str | Schedule,
    count: int = 5,
    start: datetime | None = None,
    tz_name: str | None = None,
) -> list[datetime]:
    """Return ``count`` upcoming firings for an expression (or raise CronError)."""
    sched = Schedule.parse(expression) if isinstance(expression, str) else expression
    tz = get_timezone(tz_name)
    if start is None:
        start = datetime.now(tz)
    elif start.tzinfo is None:
        start = start.replace(tzinfo=tz)
    else:
        start = start.astimezone(tz)
    if count < 0:
        raise CronError("count cannot be negative")
    if count == 0:
        return []
    result: list[datetime] = []
    iterator = sched.iter_occurrences(start, tz)
    for _ in range(count):
        try:
            result.append(next(iterator))
        except StopIteration:
            break
    if not result:
        raise CronError("no matching firing time in the next eight years")
    return result
