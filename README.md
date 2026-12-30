# CronLoom

**把一条 cron 拆开、读出来、投影到未来，再把同一台机器上的任务放到时间轴上查重。**

CronLoom 是一个只读的终端工具：不用打开网页、不用启动调度器、不会修改 crontab。它把三件在 GitHub 上被分别做得很好的事揉到一起，补上它们中间的空隙：

| 来自哪里 | 吸收了什么 | CronLoom 里的落点 |
| --- | --- | --- |
| [`pallets-eco/croniter`](https://github.com/pallets-eco/croniter) | 把 cron 表达式变成可迭代的日期时间，认真处理秒字段与 IANA 时区 | 纯标准库解析 5/6 字段、名称/范围/步长、`next` 投影、DST 缺失时间跳过 |
| [`bradymholt/cRonstrue`](https://github.com/bradymholt/cRonstrue) | 把 cron 读成一句人话 | `explain` 的紧凑英文读数；同时给出拆开的字段集合，二者可互相对照 |
| [`aptible/supercronic`](https://github.com/aptible/supercronic) | 面向容器/运维场景的可观察、可预测、低摩擦 cron 使用方式 | `lint` 静态盘点 crontab：逐行错误、每条任务的下一次触发、同一时刻的碰撞 |

CronLoom 没有复制上述项目的代码；它是独立实现的 stdlib-first 工具，详见 [docs/FUSION.md](docs/FUSION.md) 与 [NOTICE.md](NOTICE.md)。

## 30 秒上手

要求 **Python 3.10+**（仅使用标准库；Windows 上会按 `pyproject.toml` 的标记依赖自动安装 `tzdata`，因为 Windows 的 `zoneinfo` 默认没有 IANA 时区数据库）。

```bash
git clone https://github.com/passlife02/cronloom.git
cd cronloom
python -m pip install -e .
```

不安装也可以直接 `python -m cronloom ...`。如果安装后终端提示找不到 `cronloom`（常见于 Windows 的用户级 Scripts 目录不在 PATH），用 `python -m cronloom ...` 即可，所有选项完全一致。

```bash
# 工作日 02:30，以上海时间看接下来三次
cronloom explain "30 2 * * 1-5" --tz Asia/Shanghai --from 2026-12-31T12:00:00Z --next 3

# 每 15 分钟一次，输出 markdown 报告
cronloom next "*/15 * * * *" --tz UTC --from 2026-01-01T00:00:00Z --count 5 --format markdown

# 静态检查一份 crontab（不会安装或运行任何东西）
cronloom lint examples/maintenance.cron --tz UTC --from 2026-12-31T23:00:00Z --count 1

# 有碰撞、警告或错误时返回非零退出码，适合放进 CI
cronloom lint examples/collision.cron --from 2025-12-31T23:59:00Z --strict

# 机器可读
cronloom lint examples/maintenance.cron --tz UTC --format json --output report.json
```

> shell 里记得给 `*` 加引号；例如 `"*/15 * * * *"`。`--from` 用 ISO-8601，带 `Z` / 偏移或省略时区（省略按 `--tz` 解释）。

### explain 的实际输出

```text
CRONLOOM // explain
──────────────────────────────────────────────────────────
表达式  30 2 * * 1-5
读数    At 02:30 on Monday, Tuesday, Wednesday, Thursday, Friday.
精度    分钟级（5 字段）

字段拆解
minute        分     30
hour          时     2
day_of_month  日     *
month         月     *
day_of_week   周几    1-5

时区    Asia/Shanghai
接下来
   1. 2027-01-01 02:30:00 UTC+08:00  Friday
   2. 2027-01-04 02:30:00 UTC+08:00  Monday
   3. 2027-01-05 02:30:00 UTC+08:00  Tuesday

只读分析 · 纯标准库 · 不安装任务、不执行命令
```

### lint 的实际输出（碰撞示例）

```text
[OK] line 3  */15 * * * *  /usr/local/bin/heartbeat
         next: 2026-01-01T00:00:00+00:00  |  2026-01-01T00:15:00+00:00
[OK] line 4  0 * * * *  /usr/local/bin/hourly-audit
         next: 2026-01-01T00:00:00+00:00  |  2026-01-01T01:00:00+00:00

同一时刻的碰撞（在已投影的窗口内）
  2026-01-01T00:00:00+00:00  ← line 3, 4
```

`--strict` 遇到碰撞或警告时退出码为 `1`；有语法/投影错误也是 `1`；参数或 I/O 错误是 `2`。

## 它在检查什么

- **5 字段**：`分 时 日 月 周`；**6 字段**：`秒 分 时 日 月 周`（自动识别，不需要额外开关）。
- **集合语法**：`*/5`、`0,15,30,45`、`1-10/2`、`5/20`；月份和星期支持英文名/缩写，如 `JAN-MAR`、`MON-FRI`。
- **星期**：`0` 或 `7` 都表示周日，`1` 是周一。范围按数值展开后把 `7` 折回 `0`，所以 `5-7` 是周五、周六、周日。
- **宏**：`@hourly`、`@daily` / `@midnight`、`@weekly`、`@monthly`、`@yearly` / `@annually`。`lint` 还会识别 `@reboot`（只记录，不预测时间）。
- **`CRON_TZ`**：`lint` 按出现顺序把后续任务归到对应 IANA 时区；也可以给 `--tz` 设默认时区。不支持每行内联时区。`MAILTO` 等环境变量原样记录，不发送任何邮件。
- **DOM / DOW 语义**（按 Vixie cron 规则）：当“日”和“周几”都不以 `*` 开头时，匹配任一即可（OR）；若有一个以 `*` 开头，则两者都要满足（AND）。`*/2` 也属于“以 `*` 开头”，所以 `0 0 */2 * 1` 只落在奇数日期的周一。`explain` 会用 `or` / `and` 把这个差别写出来。
- **投影**：`next` 永远返回严格晚于起点的触发时刻；五月/二月等不存在日期自然不会产生匹配。最多向后看约 8 年：稀疏计划（如 2 月 29 日）若窗口内不足请求数，会返回已有部分；一个都没有则报错。
- **时区与 DST**：返回带本地偏移的时间。DST 向前跳导致不存在的本地时间会被跳过（例如 Europe/Berlin 的 2026-03-29 02:30 不存在，下一次为 03-30 02:30 +02:00）。DST 回拨造成的重复时段只取第一次出现（`fold=0`）。这避免了同一墙上时刻被执行两次；`cron` 各实现的 DST 策略不完全一致，请以你部署环境为准。

## 命令速查

```text
cronloom explain EXPR [--next N] [--from ISO] [--tz ZONE] [--format terminal|markdown|json] [--output FILE]
cronloom next EXPR [--count N] [--from ISO] [--tz ZONE] [--format terminal|markdown|json] [--output FILE]
cronloom lint FILE [--count N] [--from ISO] [--tz ZONE] [--format terminal|markdown|json] [--output FILE] [--strict]
cronloom --version
```

`--format json` 是稳定、平面的机器接口：`schema: 1`、`summary`、`jobs[].next[]` 用 ISO-8601 字符串；`lint` 的碰撞用 UTC 时刻和行号表示，不会因为两个任务使用不同时区而把同一绝对时刻报成两个。Markdown 适合贴进提交评论或发布说明。

## 作为库使用

```python
from datetime import datetime, timezone
from cronloom import Schedule, describe, next_fires, parse_crontab

sched = Schedule.parse("*/15 * * * *")
print(describe(sched))
runs = next_fires(sched, count=3, start=datetime(2026, 1, 1, tzinfo=timezone.utc), tz_name="UTC")

report = parse_crontab(open("examples/collision.cron", encoding="utf-8").read(), from_time="2025-12-31T23:59:00Z", default_tz="UTC")
print(report.summary())          # jobs / valid_jobs / errors / warnings / collisions
print(report.as_dict()["collisions"])
```

主要导出：`Schedule`、`describe`、`next_fires`、`get_timezone`、`parse_instant`、`parse_crontab`、`lint_crontab`、`CrontabResult`、`Job`。

## 验证

```bash
python -m unittest discover -s tests -v
```

24 个 `unittest` 测试（非法表达式的多组值由 `subTest` 展开），覆盖解析（集合、范围、步长、名称、7=周日、6 字段、宏）、Vixie DOM/DOW 语义、闰日/永不触发、秒级投影、IANA 时区、DST 跳过与回拨去重、描述、crontab 解析/错误行/环境变量/碰撞，以及 CLI 的黑盒 JSON、Markdown、`--output` 与退出码。GitHub Actions 在 Ubuntu 与 Windows × Python 3.10–3.13 上运行测试与 CLI 冒烟检查；CLI 会把标准输出切到 UTF-8，避免 Windows 的 cp1252 管道打印中文标签时抛异常。

## 不做什么

- **不是运行器**：不会安装 crontab、启动守护进程、执行命令、发通知或改任何文件；`lint` 只读取你给的文件。
- **不是完整的 cron 方言实现**：未实现 `L`、`W`、`#`、`?`、`@every`、按秒的随机偏移等扩展，也不解析命令中的 shell 引号/转义/`%` 重定向语义。遇到不支持的表达式会明确报错，而不是猜。
- **碰撞只是投影窗口内的观测**：`--count` 决定每条任务取多少个未来时刻；两个稀疏任务可能在窗口外才相遇。增大 `--count` 或 `--from` 可以看更远。
- **不替代 CI/内核调度器**：CronLoom 的快照不包含机器负载、时区数据库未来变更、夏令时规则修改与 cron 守护进程的具体 DST 实现差异。
- **英文读数不是自然语言翻译器**：覆盖本项目的集合语法，措辞固定且可测试；不会像 cRonstrue 那样提供多语言本地化。

## License

MIT。上游项目仅作为研究灵感，未拷贝其源码；名称、许可证与分工见 [NOTICE.md](NOTICE.md)。
