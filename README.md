# cronsentry-lite: audit crontab silent failures, read-only

[![PyPI](https://img.shields.io/pypi/v/cronsentry-lite)](https://pypi.org/project/cronsentry-lite/)

cronsentry-lite helps with a quick audit of crontab silent failures on one file: it reads one crontab and flags a missing final newline, CRLF line endings, and unescaped `%` signs that make cron skip or truncate jobs without a clear error. It prints a plain-text report, exits `1` when something is flagged (so it fits a CI step or a pre-deploy check), and never edits the file or runs a job. One file, Python 3.9+ standard library only, MIT.

Need to scan `/etc/cron.d`, catch run-parts filename traps, or check that the script behind `sudo`/`timeout`/`nice` is executable and on cron's `PATH`? That is the full [CronSentry Cron Preflight Auditor](https://py-forge.com/products/cronsentry-cron-preflight-auditor?utm_source=github&utm_medium=readme&utm_campaign=cronsentry-lite) (one-time payment, yours to keep, no subscription). A table later in this README lists what lite does and what the paid tool adds. Or get every PyForge tool, current and future, with the [All-Access Pass](https://py-forge.com/pass?utm_source=github&utm_medium=readme&utm_campaign=cronsentry-lite) ($99, one payment).

- Optional `pip install`, or just download the one file. No config, no state, no network access.
- Reads one crontab: `--file PATH`, `--file -` for stdin, or (with no `--file`) the output of `crontab -l` for the current user. Nothing is written.
- Byte-accurate checks: the file is read as raw bytes, so a missing final newline or a stray `\r` is not hidden by text-mode newline handling.
- Flags: `--file`, `--system` / `--user`, `--demo`, `--version`. After `pip install`, use `cronsentry-lite` in place of `python3 cronsentry_lite.py`.

![Real terminal demo of cronsentry-lite on a broken crontab (CRLF, unescaped %, missing final newline) and on a clean one.](docs/demo.gif)

Recorded on December 1, 2026 with asciinema + agg; real commands and output against the files in `fixtures/`, no simulated results. [Recording source](docs/demo.cast) · [Capture script](docs/record-demo.py).

## Install

```bash
pip install cronsentry-lite
# or: pipx install cronsentry-lite
cronsentry-lite --help
```

Or download the single file (Python 3.9+, stdlib only, no extra packages):

```bash
curl -fsSLO https://raw.githubusercontent.com/alessio1999xx-debug/cronsentry-lite/main/cronsentry_lite.py
python3 cronsentry_lite.py --help
```

## See the output first (offline demo)

```bash
python3 cronsentry_lite.py --demo
# cronsentry-lite 0.1.0: demo (built-in sample crontab) (user crontab, 5 job line(s))
#
#   FLAG  line 1: CRON002_CRLF_LINE_ENDINGS
#           carriage return (\r, Windows CRLF): cron keeps the \r in the command, so the job can fail
#           lines: 1, 6
#           fix: convert to Unix LF line endings (dos2unix, or tr -d '\r')
#   FLAG  line 4: CRON009_UNESCAPED_PERCENT
#           unescaped % (1): cron cuts the command at the first one and sends the rest to stdin
#           command: tar czf /backup/www-$(date +%F).tgz /var/www
#           fix: escape each % as \% (quotes do not protect it), e.g. date +\%F
#   FLAG  line 7: CRON001_NO_TRAILING_NEWLINE
#           file does not end with a newline; classic Vixie cron can silently drop the last line
#           last line: 30 4 * * 0 /usr/local/bin/weekly-report.sh
#           fix: add a newline at the end of the file
#
# 3 finding(s).
# Read-only: the file was not changed and no job was run.
```

The demo uses a small built-in sample crontab; nothing on your system is read.

## Audit a crontab for silent failures

```bash
python3 cronsentry_lite.py                                  # your own `crontab -l` output
python3 cronsentry_lite.py --file deploy/crontab            # a crontab file in your repo
sudo python3 cronsentry_lite.py --file /etc/crontab         # system crontab (user field auto-detected)
sudo python3 cronsentry_lite.py --file /etc/cron.d/backup   # one file under /etc/cron.d
crontab -l -u deploy | python3 cronsentry_lite.py --file -  # stdin
python3 cronsentry_lite.py --file ops/cron.d/app --system   # force system format (user field)
```

`/etc/crontab` and files under `/etc/cron.d/` are treated as system crontabs (`<schedule> <user> <command>`); everything else as a user crontab (`<schedule> <command>`). Use `--system` or `--user` to override. The format only matters for the `%` check, which looks at the command part of each job line; comments and `NAME=value` lines are skipped.

## What gets flagged

| Finding | Meaning |
| --- | --- |
| `CRON001_NO_TRAILING_NEWLINE` | The file does not end with a newline. Classic Vixie cron silently drops the last line; modern `crontab` refuses to install such a file, but a file copied straight into `/etc/cron.d` or the spool can still be affected |
| `CRON002_CRLF_LINE_ENDINGS` | The file contains carriage returns (Windows CRLF or a lone `\r`). Cron keeps the `\r` at the end of the command, so the job fails with a confusing "not found" or is ignored. All affected line numbers are listed |
| `CRON009_UNESCAPED_PERCENT` | A job command contains a `%` that is not escaped as `\%`. Cron turns the first one into a newline and feeds the rest to the command's stdin, so the command is cut there. Quotes do not protect it, because cron handles `%` before the shell sees the line |

These are the same codes the full CronSentry uses for the same checks. Lite does not report anything else (no schedule syntax, no users, no file permissions).

## Exit codes for CI

| Exit code | Meaning |
| --- | --- |
| `0` | No findings |
| `1` | At least one finding (any of the three, including unescaped `%`) |
| `2` | File not readable, `crontab -l` failed or not installed, or bad arguments |

```yaml
# example CI step: fail the build if the crontab you ship has one of these traps
- run: python3 cronsentry_lite.py --file deploy/crontab
```

## Already using chkcrontab?

[lyda/chkcrontab](https://github.com/lyda/chkcrontab) (PyPI `chkcrontab`, also a Rust port) wins for general crontab linting: schedule syntax, users, a missing trailing newline, bare `%`, and Debian `cron.d` filenames. Keep using it if that is what you need. As far as we can tell from its source, it does not flag CRLF line endings. [alphapialpha/cronlint](https://github.com/alphapialpha/cronlint) is a POSIX shell script that does flag CRLF and a missing final newline. `crontab -T` / `crontab -n` (where available) and `man 5 crontab` remain the references for install-time syntax.

cronsentry-lite is not a chkcrontab replacement. Its niche is narrow: one Python file, no extra package, that checks those three silent-skip traps together and returns a CI exit code.

## Did it run vs will it run: cronpulse-lite

cronsentry-lite asks "will this crontab run as written?" before you deploy it. [cronpulse-lite](https://github.com/alessio1999xx-debug/cronpulse-lite) asks "did the job run, and did it succeed?" at run time: it wraps a job, records its exit code and output, and alerts a webhook when it fails. They do different jobs and work well together.

## cronsentry-lite vs CronSentry

cronsentry-lite reads one crontab and checks three file-level traps. That's it.

The full [CronSentry Cron Preflight Auditor](https://py-forge.com/products/cronsentry-cron-preflight-auditor?utm_source=github&utm_medium=readme&utm_campaign=cronsentry-lite) audits a whole directory such as `/etc/cron.d` (`--dir`), flags Debian run-parts filename traps (files with a dot in the name are silently ignored), parses schedules and reports unknown `@` shortcuts and missing fields, unwraps `sudo`, `timeout`, `nice` and similar wrappers to check the real script (executable bit, shebang with CRLF, interpreter present, command on cron's `PATH`), clusters cron failures from syslog or journal output (`--syslog`), and can write JSON (`--json`). It never runs your jobs either. One-time payment, yours to keep. No subscription.

Lite is not a strict subset: the `crontab -l` / stdin input, `--demo`, and exit code `1` on an unescaped `%` are lite-only (the paid tool reports `%` as a warning and exits `0` unless there are errors).

| Capability | Lite (free) | Paid CronSentry |
| --- | --- | --- |
| One crontab file (`--file`) | Yes | Yes |
| Missing final newline, CRLF, unescaped `%` | Yes | Yes |
| `crontab -l` output or stdin as input | Yes | No |
| Directory scan, e.g. `/etc/cron.d` (`--dir`) | No | Yes |
| Debian run-parts filename traps | No | Yes |
| Schedule syntax: unknown `@` shortcuts, missing fields | No | Yes |
| `sudo` / `timeout` / `nice` unwrapping, executable bit, shebang, interpreter, cron `PATH` | No | Yes |
| Syslog / journal failure clustering (`--syslog`) | No | Yes |
| Output | Plain text | Text or JSON (`--json`) |
| Exit code `1` on an unescaped `%` alone | Yes | No (warning, exit `0`) |

Neither version edits your crontab or runs your jobs.

> Need the full version? **CronSentry Cron Preflight Auditor** on PyForge:
> [py-forge.com/products/cronsentry-cron-preflight-auditor](https://py-forge.com/products/cronsentry-cron-preflight-auditor?utm_source=github&utm_medium=readme&utm_campaign=cronsentry-lite)
>
> Or get every PyForge tool, current and future, with the All-Access Pass ($99, one payment):
> [py-forge.com/pass](https://py-forge.com/pass?utm_source=github&utm_medium=readme&utm_campaign=cronsentry-lite)

## FAQ

**Is there a write-up of these traps?** Yes: [How to Audit Crontabs and Catch Silent Cron Failures in Linux](https://dev.to/alessio99xx/how-to-audit-crontabs-and-catch-silent-cron-failures-in-linux-l42) on dev.to.

**Does it fix my crontab?** No. It only reports. The `fix:` line in each finding tells you what to change.

**Is it a cron monitoring tool?** No. It checks the file before cron reads it; it does not watch jobs run. For run-time failure alerts see cronpulse-lite above.

## Tests

```bash
python3 test_cronsentry_lite.py
```

The tests are offline and use the sample crontabs in `fixtures/` plus a fake `crontab` command for the `crontab -l` path. CI runs them on Ubuntu (Python 3.9 and 3.12) and macOS.

## License

MIT (this lite version). The full CronSentry is sold separately under its own license.
