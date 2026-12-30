# NOTICE

CronLoom is an independent, clean-room-style Python implementation released under the MIT License (see [LICENSE](LICENSE)). No upstream source code was copied into this repository.

## Research references

The design was informed by the following public GitHub repositories (metadata observed 2026-12-30; linked READMEs are not mirrored here):

- **pallets-eco/croniter** — <https://github.com/pallets-eco/croniter> — MIT. A Python library for parsing cron schedules into datetime iterators. Inspired CronLoom's emphasis on timezone-aware iteration, seconds support, and strict next-run computation.
- **bradymholt/cRonstrue** — <https://github.com/bradymholt/cRonstrue> — MIT. A TypeScript library that translates cron expressions into human-readable descriptions. Inspired CronLoom's `explain` reading; CronLoom's wording is its own, deterministic, English-only compact description.
- **aptible/supercronic** — <https://github.com/aptible/supercronic> — MIT. A cron-compatible job runner for containers. Inspired CronLoom's container/CI-friendly, transparent, low-friction operational posture. CronLoom is **not** a job runner and contains no scheduler or daemon.

No code, tests, localization catalogs, prompt text, or documentation prose from these projects is bundled or copied. Their names and licenses are listed here for attribution and research traceability only.

## Runtime dependencies

- Python 3.10+ standard library (`datetime`, `zoneinfo`, `argparse`, `unittest`, etc.).
- On Windows only, `tzdata` is installed automatically (environment marker `platform_system == 'Windows'`) so that IANA timezone names resolve through the standard `zoneinfo` module. `tzdata` is distributed under the Apache License 2.0; it is not vendored in this repository.

## Assets

CronLoom contains no third-party images, fonts, sounds, or examples copied from other repositories. The `.cron` files under `examples/` are synthetic demos written for this project.
