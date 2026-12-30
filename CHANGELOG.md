# Changelog

## 1.0.0 — 2026-12-30

First public release.

### Added

- Zero-third-party-parser cron engine: 5-field minute schedules and 6-field second schedules; `*`, lists, ranges, steps, month/weekday names, `0`/`7` Sunday alias, `@hourly`/`@daily`/`@midnight`/`@weekly`/`@monthly`/`@yearly`/`@annually`.
- Vixie-compatible day-of-month / day-of-week OR/AND semantics with explicit `and`/`or` wording in `describe()`.
- Strictly-later projection with an eight-year horizon, partial results for sparse schedules, nonexistent dates never firing, and timezone-aware DST handling (skip missing wall times; first occurrence at repeated fall-back hour).
- `cronloom explain` — compact English reading, decomposed fields, optional upcoming runs, terminal/Markdown/JSON, `--output`.
- `cronloom next` — upcoming firings with `--count`, `--from`, `--tz` and three report formats.
- `cronloom lint` — static crontab reader (never mutates or executes): line-numbered errors, `CRON_TZ` scoping, environment recording, per-job next-run projections, cross-timezone collision detection in the projected window, `--strict` CI exit code, terminal/Markdown/JSON.
- Python library exports and `python -m cronloom` entry point; console script `cronloom`.
- 24 unit/black-box tests and GitHub Actions matrix across Ubuntu/Windows and Python 3.10–3.13.
- Documentation: Chinese README, `docs/FUSION.md`, NOTICE with research references, MIT LICENSE, synthetic example crontabs.

### Fixed

- Force UTF-8 on stdout/stderr before emitting reports, fixing `UnicodeEncodeError` when the Windows CLI output is captured through a cp1252 pipe (as on GitHub-hosted runners).

### Platform note

- Windows installs pull `tzdata` automatically via an environment marker so IANA names such as `Asia/Shanghai` work with stdlib `zoneinfo`.
