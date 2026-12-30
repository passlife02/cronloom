"""Human-friendly renderers for the CLI. No third-party libraries."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from .crontab import CrontabResult
from .schedule import Schedule, describe, format_instant


def _compact(values: frozenset[int], lo: int, hi: int) -> str:
    ordered = sorted(values)
    if ordered == list(range(lo, hi + 1)):
        return "*"
    runs: list[str] = []
    start = prev = ordered[0]
    for value in ordered[1:]:
        if value == prev + 1:
            prev = value
            continue
        runs.append(str(start) if start == prev else f"{start}-{prev}")
        start = prev = value
    runs.append(str(start) if start == prev else f"{start}-{prev}")
    return ",".join(runs)


def field_map(schedule: Schedule) -> dict[str, str]:
    result = {
        "minute": _compact(schedule.minute, 0, 59),
        "hour": _compact(schedule.hour, 0, 23),
        "day_of_month": _compact(schedule.day_of_month, 1, 31),
        "month": _compact(schedule.month, 1, 12),
        "day_of_week": _compact(schedule.day_of_week, 0, 6),
    }
    if schedule.seconds is not None:
        return {"second": _compact(schedule.seconds, 0, 59), **result}
    return result


def _instant(row: datetime) -> str:
    return row.strftime("%Y-%m-%d %H:%M:%S %Z") + f"  {row.strftime('%A')}"


def describe_payload(
    schedule: Schedule,
    runs: list[datetime],
    *,
    timezone_name: str | None,
) -> dict[str, Any]:
    return {
        "schema": 1,
        "expression": schedule.raw,
        "reading": describe(schedule),
        "precision": "second" if schedule.has_seconds else "minute",
        "fields": field_map(schedule),
        "timezone": timezone_name or "local",
        "next": [format_instant(row) for row in runs],
    }


def render_explain_terminal(payload: dict[str, Any]) -> str:
    label = {"second": "秒", "minute": "分", "hour": "时", "day_of_month": "日", "month": "月", "day_of_week": "周几"}
    rows = list(payload["fields"].items())
    width = max(len(k) for k, _ in rows)
    lines = [
        "CRONLOOM // explain",
        "─" * 58,
        f"表达式  {payload['expression']}",
        f"读数    {payload['reading']}",
        f"精度    {'秒级（6 字段）' if payload['precision'] == 'second' else '分钟级（5 字段）'}",
        "",
        "字段拆解",
    ]
    for key, value in rows:
        lines.append(f"{key.ljust(width)}  {label.get(key, ''):<4}  {value}")
    lines.append("")
    lines.append(f"时区    {payload['timezone']}")
    if payload["next"]:
        lines.append("接下来")
        lines.extend(f"  {index:>2}. {_instant(datetime.fromisoformat(value))}" for index, value in enumerate(payload["next"], 1))
    else:
        lines.append("接下来  （没有给出数量）")
    lines.append("")
    lines.append("只读分析 · 纯标准库 · 不安装任务、不执行命令")
    return "\n".join(lines) + "\n"


def render_explain_markdown(payload: dict[str, Any]) -> str:
    lines = [
        "# CronLoom · Cron 解读",
        "",
        f"```cron\n{payload['expression']}\n```",
        "",
        f"**读数：** {payload['reading']}",
        "",
        "| 字段 | 表达式 |",
        "| --- | --- |",
    ]
    lines.extend(f"| `{key}` | `{value}` |" for key, value in payload["fields"].items())
    lines.extend(["", f"**时区：** `{payload['timezone']}`", ""])
    if payload["next"]:
        lines += ["## 接下来", "", "| # | 触发时间 |", "| ---: | --- |"]
        lines.extend(f"| {i} | `{value}` |" for i, value in enumerate(payload["next"], 1))
        lines.append("")
    return "\n".join(lines) + "\n"


def render_next_terminal(schedule: Schedule, runs: list[datetime], timezone_name: str | None) -> str:
    lines = [
        "CRONLOOM // next",
        "─" * 58,
        f"表达式  {schedule.raw}",
        f"读数    {describe(schedule)}",
        f"时区    {timezone_name or 'local'}",
        "",
    ]
    lines.extend(f"{index:>3}. {_instant(row)}" for index, row in enumerate(runs, 1))
    lines += ["", "只读预测 · 时区/DST 使用当前系统时区数据库"]
    return "\n".join(lines) + "\n"


def render_next_markdown(schedule: Schedule, runs: list[datetime], timezone_name: str | None) -> str:
    lines = [
        "# CronLoom · Next",
        "",
        f"```cron\n{schedule.raw}\n```",
        "",
        f"**{describe(schedule)}**  ",
        f"Timezone: `{timezone_name or 'local'}`",
        "",
        "| # | Firing instant |",
        "| ---: | --- |",
    ]
    lines += [f"| {index} | `{format_instant(row)}` |" for index, row in enumerate(runs, 1)]
    return "\n".join(lines) + "\n"


def render_lint_terminal(result: CrontabResult) -> str:
    summary = result.summary()
    lines = [
        "CRONLOOM // lint",
        "─" * 70,
        f"文件    {result.source}",
        f"起点    {result.from_instant}",
        f"时区    {result.default_timezone or 'local'}",
        f"条目    {summary['jobs']}  ·  有效 {summary['valid_jobs']}  ·  错误 {summary['errors']}  ·  碰撞 {summary['collisions']}",
        "",
    ]
    if not result.jobs:
        lines.append("（没有任务行）")
    for job in result.jobs:
        status = "REBOOT" if job.reboot else ("OK" if job.ok else "ERROR")
        lines.append(f"[{status}] line {job.line_no}  {job.schedule_text}  {job.command}")
        if job.next_runs:
            lines.append("         next: " + "  |  ".join(job.next_runs))
        if job.error:
            lines.append("         error: " + job.error)
        elif job.reboot:
            lines.append("         next: (not predictable)")
    if result.environment:
        lines += ["", "ENVIRONMENT", "  " + "  ".join(f"{k}={v}" for k, v in result.environment.items())]
    if result.collisions:
        lines += ["", "同一时刻的碰撞（在已投影的窗口内）"]
        for hit in result.collisions:
            lines.append(f"  {hit['at']}  ← line " + ", ".join(map(str, hit["lines"])))
    if result.warnings:
        lines += ["", "WARNINGS"] + ["  " + warning for warning in result.warnings]
    if result.errors:
        lines += ["", "ERRORS"] + ["  " + error for error in result.errors]
    lines += ["", "静态检查 · 不安装 crontab · 不执行命令 · 不修改任何文件"]
    return "\n".join(lines) + "\n"


def render_lint_markdown(result: CrontabResult) -> str:
    summary = result.summary()
    lines = [
        "# CronLoom · Crontab lint",
        "",
        f"来源：`{result.source}` · 起点 `{result.from_instant}` · 时区 `{result.default_timezone or 'local'}`",
        "",
        f"**{summary['jobs']}** 条任务 · **{summary['valid_jobs']}** 有效 · **{summary['errors']}** 错误 · **{summary['collisions']}** 碰撞",
        "",
        "| 行 | 状态 | 计划 | 命令 | 接下来 |",
        "| ---: | --- | --- | --- | --- |",
    ]
    for job in result.jobs:
        status = "REBOOT" if job.reboot else ("OK" if job.ok else "ERROR")
        upcoming = "<br>".join(f"`{value}`" for value in job.next_runs) or ("—" if not job.error else "—")
        command = job.command.replace("|", "\\|").replace("`", "'")
        lines.append(f"| {job.line_no} | {status} | `{job.schedule_text}` | {command} | {upcoming} |")
    if result.collisions:
        lines += ["", "## 同一时刻碰撞", ""]
        for hit in result.collisions:
            lines.append(f"- `{hit['at']}` ← line " + ", ".join(map(str, hit["lines"])))
    if result.warnings:
        lines += ["", "## Warnings", ""] + ["- " + item for item in result.warnings]
    if result.errors:
        lines += ["", "## Errors", ""] + ["- " + item for item in result.errors]
    return "\n".join(lines) + "\n"
