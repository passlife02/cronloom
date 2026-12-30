"""Unit and black-box CLI tests for CronLoom (stdlib unittest only)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cronloom import (  # noqa: E402
    CronError,
    Schedule,
    describe,
    format_instant,
    get_timezone,
    next_fires,
    parse_crontab,
)
from cronloom.render import field_map  # noqa: E402

UTC_START = datetime(2026, 1, 1, tzinfo=timezone.utc)


def iso(values: list[datetime]) -> list[str]:
    return [format_instant(value) for value in values]


class ScheduleParsingTests(unittest.TestCase):
    def test_lists_ranges_steps_and_names(self) -> None:
        schedule = Schedule.parse("0,15,30,45 1-3 * JAN-MAR mon-fri")
        self.assertEqual(schedule.minute, frozenset({0, 15, 30, 45}))
        self.assertEqual(schedule.hour, frozenset({1, 2, 3}))
        self.assertEqual(schedule.month, frozenset({1, 2, 3}))
        self.assertEqual(schedule.day_of_week, frozenset({1, 2, 3, 4, 5}))
        self.assertIsNone(schedule.seconds)
        self.assertFalse(schedule.has_seconds)

    def test_stepped_range_and_open_ended_step(self) -> None:
        self.assertEqual(Schedule.parse("0-10/5 * * * *").minute, frozenset({0, 5, 10}))
        self.assertEqual(Schedule.parse("5/20 * * * *").minute, frozenset({5, 25, 45}))
        self.assertEqual(Schedule.parse("0 0 * * */2").day_of_week, frozenset({0, 2, 4, 6}))

    def test_sunday_alias_and_six_fields(self) -> None:
        self.assertEqual(Schedule.parse("0 0 * * 7").day_of_week, frozenset({0}))
        self.assertEqual(Schedule.parse("0 0 * * 5-7").day_of_week, frozenset({0, 5, 6}))
        schedule = Schedule.parse("5/20 0 1 1 1 0-1")
        self.assertEqual(schedule.seconds, frozenset({5, 25, 45}))
        self.assertEqual(schedule.day_of_week, frozenset({0, 1}))
        self.assertTrue(schedule.has_seconds)

    def test_macros(self) -> None:
        self.assertEqual(Schedule.parse("@hourly").raw, "0 * * * *")
        self.assertEqual(Schedule.parse("@daily").raw, "0 0 * * *")
        self.assertEqual(Schedule.parse("@midnight").raw, "0 0 * * *")
        self.assertEqual(Schedule.parse("@monthly").raw, "0 0 1 * *")
        self.assertEqual(Schedule.parse("@weekly").raw, "0 0 * * 0")
        self.assertEqual(next_fires("@weekly", 2, UTC_START, "UTC")[0].strftime("%a"), "Sun")

    def test_invalid_expressions_raise_cron_error(self) -> None:
        bad = [
            "",
            "@reboot",
            "@sometimes",
            "* * *",
            "* * * * * * *",
            "60 * * * *",
            "* 24 * * *",
            "* * 0 * *",
            "* * 32 * *",
            "* * * 13 *",
            "* * * * 8",
            "*/0 * * * *",
            "10-5 * * * *",
            "monday * * * *",
            "1,,2 * * * *",
        ]
        for expression in bad:
            with self.subTest(expression=expression):
                with self.assertRaises(CronError):
                    Schedule.parse(expression)

    def test_field_compaction(self) -> None:
        self.assertEqual(field_map(Schedule.parse("*/15 * * * *"))["minute"], "0,15,30,45")
        self.assertEqual(field_map(Schedule.parse("0-10/5 0 * * *"))["minute"], "0,5,10")
        self.assertEqual(field_map(Schedule.parse("* * * * *"))["hour"], "*")
        self.assertEqual(list(field_map(Schedule.parse("*/20 * * * * *")))[0], "second")


class ProjectionTests(unittest.TestCase):
    def test_strictly_later_and_daily(self) -> None:
        runs = next_fires("0 0 * * *", 2, UTC_START, "UTC")
        self.assertEqual(iso(runs), ["2026-01-02T00:00:00+00:00", "2026-01-03T00:00:00+00:00"])
        runs = next_fires("*/15 * * * *", 4, datetime(2026, 1, 1, 0, 1, 30, tzinfo=timezone.utc), "UTC")
        self.assertEqual(iso(runs), [
            "2026-01-01T00:15:00+00:00",
            "2026-01-01T00:30:00+00:00",
            "2026-01-01T00:45:00+00:00",
            "2026-01-01T01:00:00+00:00",
        ])

    def test_vixie_day_of_month_or_day_of_week(self) -> None:
        # Jan 1 2026 is Thursday; 00:00 Jan 1 is already in the future? Strictly after,
        # so the first two Mondays (Jan 5, Jan 12) are the expected fires.
        runs = next_fires("0 0 1 * 1", 3, UTC_START, "UTC")
        self.assertEqual([r.date().isoformat() for r in runs], ["2026-01-05", "2026-01-12", "2026-01-19"])
        # March 1 rules are also Monday rules. From Feb 25, the OR schedule fires on Mar 1
        # (day-of-month) as well as the following Mondays.
        runs = next_fires("0 0 1 * 1", 2, datetime(2026, 2, 25, tzinfo=timezone.utc), "UTC")
        self.assertEqual([r.date().isoformat() for r in runs], ["2026-03-01", "2026-03-02"])

    def test_star_dom_uses_and_semantics(self) -> None:
        # */2 in DOM begins with '*', so both odd days and Monday are required.
        runs = next_fires("0 0 */2 * 1", 3, UTC_START, "UTC")
        self.assertEqual([r.date().isoformat() for r in runs], ["2026-01-05", "2026-01-19", "2026-02-09"])
        self.assertTrue(all(r.weekday() == 0 and r.day % 2 == 1 for r in runs))

    def test_seconds_field(self) -> None:
        runs = next_fires("*/20 * * * * *", 4, datetime(2026, 1, 1, 0, 0, 7, tzinfo=timezone.utc), "UTC")
        self.assertEqual(iso(runs), [
            "2026-01-01T00:00:20+00:00",
            "2026-01-01T00:00:40+00:00",
            "2026-01-01T00:01:00+00:00",
            "2026-01-01T00:01:20+00:00",
        ])

    def test_leap_day_partial_window_and_never(self) -> None:
        runs = next_fires("0 0 29 2 *", 3, UTC_START, "UTC")
        self.assertEqual([r.date().isoformat() for r in runs], ["2028-02-29", "2032-02-29"])
        with self.assertRaisesRegex(CronError, "no matching firing time"):
            next_fires("0 0 31 2 *", 1, UTC_START, "UTC")

    def test_negative_or_zero_count(self) -> None:
        self.assertEqual(next_fires("* * * * *", 0, UTC_START, "UTC"), [])
        with self.assertRaises(CronError):
            next_fires("* * * * *", -1, UTC_START, "UTC")

    def test_named_timezone_and_explicit_offset(self) -> None:
        runs = next_fires("0 9 * * *", 2, datetime(2026, 1, 1, tzinfo=timezone.utc), "Asia/Shanghai")
        self.assertEqual(iso(runs), ["2026-01-01T09:00:00+08:00", "2026-01-02T09:00:00+08:00"])
        with self.assertRaises(CronError):
            get_timezone("Mars/Olympus_Mons")

    def test_dst_missing_time_is_skipped(self) -> None:
        try:
            runs = next_fires(
                "30 2 * * *", 3,
                datetime(2026, 3, 29, 0, 0, tzinfo=timezone.utc), "Europe/Berlin",
            )
        except CronError as exc:
            self.skipTest(f"IANA timezone database unavailable: {exc}")
        self.assertEqual(iso(runs), [
            "2026-03-30T02:30:00+02:00",
            "2026-03-31T02:30:00+02:00",
            "2026-04-01T02:30:00+02:00",
        ])

    def test_dst_repeated_hour_fires_once(self) -> None:
        try:
            runs = next_fires(
                "30 2 * * *", 2,
                datetime(2026, 10, 25, 0, 0, tzinfo=timezone.utc), "Europe/Berlin",
            )
        except CronError as exc:
            self.skipTest(f"IANA timezone database unavailable: {exc}")
        self.assertEqual(iso(runs), ["2026-10-25T02:30:00+02:00", "2026-10-26T02:30:00+01:00"])


class DescriptionTests(unittest.TestCase):
    def test_simple_readings(self) -> None:
        self.assertEqual(describe("* * * * *"), "Every minute.")
        self.assertEqual(describe("30 2 * * 1"), "At 02:30 on Monday.")
        self.assertEqual(describe("*/15 * * * *"), "At minutes 0, 15, 30, 45 of every hour.")
        self.assertEqual(describe("0 9 * * 1-5"), "At 09:00 on Monday, Tuesday, Wednesday, Thursday, Friday.")
        self.assertEqual(describe("0 0 1 1 *"), "At 00:00 in January on day 1 of the month.")
        self.assertEqual(describe("30 4 1 * 1"), "At 04:30 on day 1 of the month or on Monday.")
        self.assertIn(" and on Monday.", describe("0 0 */2 * 1"))
        self.assertEqual(describe("5 0 1 * * *"), "At 01:00:05.")
        self.assertEqual(describe("*/20 * 1 * * *"), "At seconds 0,20,40 of every minute of hour 01.")


class CrontabTests(unittest.TestCase):
    TEXT = "\n".join([
        "# nightly jobs",
        "MAILTO=ops@example.com",
        "CRON_TZ=UTC",
        "*/15 * * * * /usr/bin/fetch --quiet",
        "0 2 * * * /usr/bin/backup",
        "@daily /usr/bin/rotate",
        "@reboot /usr/bin/onboot",
        "bad line /bin/false",
        "0 0 29 2 * /usr/bin/leap",
    ])

    def test_parse_env_macros_errors_and_collisions(self) -> None:
        result = parse_crontab(self.TEXT, source="demo", from_time="2025-12-31T23:59:00Z", count=2, default_tz="UTC")
        data = result.as_dict()
        self.assertEqual(data["source"], "demo")
        self.assertEqual(data["environment"]["CRON_TZ"], "UTC")
        self.assertEqual(data["environment"]["MAILTO"], "ops@example.com")
        self.assertEqual(data["summary"]["jobs"], 6)
        self.assertEqual(data["summary"]["valid_jobs"], 5)
        self.assertEqual(data["summary"]["errors"], 1)
        self.assertEqual(data["summary"]["warnings"], 1)
        self.assertTrue(data["jobs"][3]["reboot"])
        self.assertEqual(data["jobs"][0]["next"][0], "2026-01-01T00:00:00+00:00")
        self.assertIn("line 8", data["errors"][0])
        self.assertEqual(len(data["jobs"][5]["next"]), 2)
        collisions = {hit["at"]: set(hit["lines"]) for hit in data["collisions"]}
        self.assertIn("2026-01-01T00:00:00+00:00", collisions)
        self.assertEqual(collisions["2026-01-01T00:00:00+00:00"], {4, 6})

    def test_local_timezone_follows_cron_tz_to_following_assignment(self) -> None:
        text = "CRON_TZ=Asia/Tokyo\n0 9 * * * /bin/tokyo\nCRON_TZ=UTC\n0 9 * * * /bin/utc\n"
        result = parse_crontab(text, from_time="2026-01-01T00:00:00Z", count=1, default_tz="UTC")
        rows = [job.as_dict() for job in result.jobs]
        self.assertEqual(rows[0]["timezone"], "Asia/Tokyo")
        self.assertEqual(rows[0]["next"], ["2026-01-02T09:00:00+09:00"])
        self.assertEqual(rows[1]["next"], ["2026-01-01T09:00:00+00:00"])
        self.assertEqual(result.collisions, [])

    def test_bad_macro_and_blank_command_are_errors(self) -> None:
        result = parse_crontab("@sometimes /bin/true\n@daily\n* * * * * \n", from_time="2026-01-01T00:00:00Z", default_tz="UTC")
        self.assertEqual(len(result.errors), 3)
        self.assertTrue(all(not job.ok or job.reboot for job in result.jobs))


class CliTests(unittest.TestCase):
    def run_cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        env["PYTHONPATH"] = str(ROOT)
        return subprocess.run(
            [sys.executable, "-m", "cronloom", *args],
            cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8",
            timeout=30, check=False,
        )

    def test_next_json_and_markdown(self) -> None:
        result = self.run_cli("next", "*/15 * * * *", "--count", "3", "--tz", "UTC", "--from", "2026-01-01T00:00:00Z", "--format", "json")
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["expression"], "*/15 * * * *")
        self.assertEqual(payload["next"], [
            "2026-01-01T00:15:00+00:00",
            "2026-01-01T00:30:00+00:00",
            "2026-01-01T00:45:00+00:00",
        ])
        md = self.run_cli("next", "0 2 * * 1", "--count", "1", "--tz", "UTC", "--from", "2026-01-01T00:00:00Z", "--format", "markdown")
        self.assertEqual(md.returncode, 0, md.stderr)
        self.assertIn("| 1 | `2026-01-05T02:00:00+00:00` |", md.stdout)

    def test_non_utf8_console_encoding_is_handled(self) -> None:
        # GitHub's Windows runners default stdout to cp1252. The CLI must not
        # crash while printing its Chinese labels.
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "cp1252"
        env.pop("PYTHONUTF8", None)
        env["PYTHONPATH"] = str(ROOT)
        result = subprocess.run(
            [sys.executable, "-m", "cronloom", "explain", "0 9 * * 1-5", "--tz", "UTC", "--next", "1"],
            cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8",
            timeout=30, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("字段拆解", result.stdout)

    def test_explain_text_json_and_output_file(self) -> None:
        result = self.run_cli("explain", "30 2 * * 1", "--tz", "UTC", "--from", "2026-01-01T00:00:00Z", "--next", "1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("At 02:30 on Monday.", result.stdout)
        self.assertIn("字段拆解", result.stdout)
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "nested" / "out.json"
            saved = self.run_cli("explain", "0 9 * * 1-5", "--next", "1", "--tz", "UTC", "--from", "2026-01-02T10:00:00Z", "--format", "json", "--output", str(target))
            self.assertEqual(saved.returncode, 0, saved.stderr)
            payload = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual(payload["next"], ["2026-01-05T09:00:00+00:00"])
            self.assertEqual(payload["fields"]["day_of_week"], "1-5")

    def test_lint_exit_codes_and_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            good = Path(tmp) / "good.cron"
            good.write_text("CRON_TZ=UTC\n0 3 * * * /bin/a\n30 4 * * * /bin/b\n", encoding="utf-8")
            ok = self.run_cli("lint", str(good), "--from", "2026-01-01T00:00:00Z", "--format", "json")
            self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
            data = json.loads(ok.stdout)
            self.assertEqual(data["summary"]["valid_jobs"], 2)
            self.assertEqual(data["summary"]["collisions"], 0)
            self.assertEqual(data["jobs"][0]["next"], ["2026-01-01T03:00:00+00:00", "2026-01-02T03:00:00+00:00"])
            collide = Path(tmp) / "collide.cron"
            collide.write_text("CRON_TZ=UTC\n*/5 * * * * /bin/a\n0 0 * * * /bin/b\n", encoding="utf-8")
            normal = self.run_cli("lint", str(collide), "--from", "2025-12-31T23:59:00Z")
            self.assertEqual(normal.returncode, 0, normal.stderr)
            self.assertIn("碰撞", normal.stdout)
            strict = self.run_cli("lint", str(collide), "--from", "2025-12-31T23:59:00Z", "--strict")
            self.assertEqual(strict.returncode, 1)
            bad = Path(tmp) / "bad.cron"
            bad.write_text("61 * * * * /bin/bad\n", encoding="utf-8")
            failure = self.run_cli("lint", str(bad))
            self.assertEqual(failure.returncode, 1)
            self.assertIn("61", failure.stdout)

    def test_argument_errors_exit_two(self) -> None:
        result = self.run_cli("next", "not a cron", "--tz", "UTC")
        self.assertEqual(result.returncode, 2)
        self.assertIn("cronloom: error:", result.stderr)
        result = self.run_cli("next", "* * * * *", "--count", "-2", "--tz", "UTC")
        self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
