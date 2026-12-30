"""Command-line interface for CronLoom."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from . import __version__
from .crontab import lint_crontab
from .render import (
    describe_payload,
    render_explain_markdown,
    render_explain_terminal,
    render_lint_markdown,
    render_lint_terminal,
    render_next_markdown,
    render_next_terminal,
)
from .schedule import CronError, Schedule, describe, format_instant, get_timezone, next_fires, parse_instant

__all__ = ["build_parser", "main"]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cronloom",
        description="CronLoom: explain cron expressions, project upcoming firings and lint crontabs. Read-only.",
        epilog="Tip: quote cron expressions in shells, e.g. cronloom next \"*/15 * * * *\" --count 5",
    )
    parser.add_argument("--version", action="version", version=f"cronloom {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    explain = sub.add_parser("explain", help="explain fields and upcoming firings")
    explain.add_argument("expression", help="5 or 6-field cron expression, or a standard @macro (quote it)")
    explain.add_argument("--next", dest="next_count", type=int, default=3, metavar="N", help="firings to project (default 3)")
    explain.add_argument("--from", dest="from_time", metavar="ISO", help="project relative to this ISO-8601 instant")
    explain.add_argument("--tz", "--timezone", dest="tz_name", metavar="ZONE", help="IANA timezone, e.g. Asia/Shanghai (default: local)")
    explain.add_argument("--format", choices=("terminal", "markdown", "json"), default="terminal")
    explain.add_argument("--output", metavar="FILE", help="write output to a UTF-8 file instead of stdout")

    nxt = sub.add_parser("next", help="print upcoming firings")
    nxt.add_argument("expression", help="5 or 6-field cron expression, or a standard @macro (quote it)")
    nxt.add_argument("--count", "-n", type=int, default=5, metavar="N", help="number of firings (default 5)")
    nxt.add_argument("--from", dest="from_time", metavar="ISO", help="project relative to this ISO-8601 instant")
    nxt.add_argument("--tz", "--timezone", dest="tz_name", metavar="ZONE", help="IANA timezone (default: local)")
    nxt.add_argument("--format", choices=("terminal", "markdown", "json"), default="terminal")
    nxt.add_argument("--output", metavar="FILE", help="write output to a UTF-8 file instead of stdout")

    lint = sub.add_parser("lint", help="statically inspect a crontab file and find observed collisions")
    lint.add_argument("file", help="path to a UTF-8 crontab file (never the live system crontab is modified)")
    lint.add_argument("--count", "-n", type=int, default=2, metavar="N", help="firings shown per job (default 2)")
    lint.add_argument("--from", dest="from_time", metavar="ISO", help="project relative to this ISO-8601 instant")
    lint.add_argument("--tz", "--timezone", dest="tz_name", metavar="ZONE", help="default timezone for jobs without CRON_TZ")
    lint.add_argument("--format", choices=("terminal", "markdown", "json"), default="terminal")
    lint.add_argument("--output", metavar="FILE", help="write report to a UTF-8 file instead of stdout")
    lint.add_argument("--strict", action="store_true", help="exit 1 when collisions or warnings exist")
    return parser


def _emit(text: str, output: str | None) -> None:
    if output:
        target = Path(output)
        if target.parent and not target.parent.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")
    else:
        sys.stdout.write(text)
        sys.stdout.flush()


def _json(payload: object) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def _configure_stdio() -> None:
    """Windows pipes can default to cp1252; our reports contain CJK text."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (AttributeError, ValueError, OSError):
                pass


def main(argv: Sequence[str] | None = None) -> int:
    _configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "explain":
            schedule = Schedule.parse(args.expression)
            tz = get_timezone(args.tz_name)
            start = parse_instant(args.from_time, tz)
            runs = next_fires(schedule, count=args.next_count, start=start, tz_name=args.tz_name)
            payload = describe_payload(schedule, runs, timezone_name=args.tz_name)
            if args.format == "json":
                text = _json(payload)
            elif args.format == "markdown":
                text = render_explain_markdown(payload)
            else:
                text = render_explain_terminal(payload)
            _emit(text, args.output)
            return 0
        if args.command == "next":
            schedule = Schedule.parse(args.expression)
            tz = get_timezone(args.tz_name)
            start = parse_instant(args.from_time, tz)
            runs = next_fires(schedule, count=args.count, start=start, tz_name=args.tz_name)
            if args.format == "json":
                payload = {
                    "schema": 1,
                    "expression": schedule.raw,
                    "reading": describe(schedule),
                    "timezone": args.tz_name or "local",
                    "from": format_instant(start),
                    "next": [format_instant(row) for row in runs],
                }
                text = _json(payload)
            elif args.format == "markdown":
                text = render_next_markdown(schedule, runs, args.tz_name)
            else:
                text = render_next_terminal(schedule, runs, args.tz_name)
            _emit(text, args.output)
            return 0
        if args.command == "lint":
            result = lint_crontab(args.file, from_time=args.from_time, count=args.count, default_tz=args.tz_name)
            if args.format == "json":
                text = _json(result.as_dict())
            elif args.format == "markdown":
                text = render_lint_markdown(result)
            else:
                text = render_lint_terminal(result)
            _emit(text, args.output)
            if result.errors:
                return 1
            if args.strict and (result.collisions or result.warnings):
                return 1
            return 0
        parser.error(f"unknown command {args.command!r}")
    except CronError as exc:
        print(f"cronloom: error: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"cronloom: I/O error: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
