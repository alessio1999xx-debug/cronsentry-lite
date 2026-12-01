#!/usr/bin/env python3
"""cronsentry-lite: audit one crontab file for silent failures (read-only).

Reads one crontab file (--file PATH, --file - for stdin, or, with no --file,
the output of `crontab -l` for the current user) and flags three file-level
traps that make cron skip or truncate a job without a clear error:

  CRON001_NO_TRAILING_NEWLINE  the file does not end with a newline
  CRON002_CRLF_LINE_ENDINGS    the file contains carriage returns (\\r, CRLF)
  CRON009_UNESCAPED_PERCENT    a job command contains an unescaped %

It prints a plain-text report and never edits the file or runs any job.

Python 3.9+ standard library only. MIT license.

Exit codes: 0 = no findings, 1 = at least one finding,
2 = error (file not readable, no crontab, bad arguments).

Full version (directory scans such as /etc/cron.d, run-parts filename traps,
sudo/timeout/nice unwrapping with executable/shebang/PATH checks, syslog
failure clustering, JSON report):
https://py-forge.com/products/cronsentry-cron-preflight-auditor?utm_source=github&utm_medium=readme&utm_campaign=cronsentry-lite
"""

import argparse
import os
import re
import subprocess
import sys
from typing import List, NamedTuple, Optional, Tuple

__version__ = "0.1.0"

PRO_URL = (
    "https://py-forge.com/products/cronsentry-cron-preflight-auditor"
    "?utm_source=github&utm_medium=readme&utm_campaign=cronsentry-lite"
)
PASS_URL = (
    "https://py-forge.com/pass"
    "?utm_source=github&utm_medium=readme&utm_campaign=cronsentry-lite"
)

CODE_NEWLINE = "CRON001_NO_TRAILING_NEWLINE"
CODE_CRLF = "CRON002_CRLF_LINE_ENDINGS"
CODE_PERCENT = "CRON009_UNESCAPED_PERCENT"

# NAME=value lines (environment settings); % has no special meaning there.
ENV_LINE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\s*=")

DEMO_CRONTAB = (
    b"# demo crontab (built in)\r\n"
    b"MAILTO=ops@example.com\n"
    b"*/5 * * * * /usr/local/bin/healthcheck.sh\n"
    b"0 3 * * * tar czf /backup/www-$(date +%F).tgz /var/www\n"
    b"15 3 * * * echo \"done at $(date +\\%H:\\%M)\" >> /var/log/backup.log\n"
    b"@daily /usr/local/bin/rotate-logs.sh\r\n"
    b"30 4 * * 0 /usr/local/bin/weekly-report.sh"
)


class Finding(NamedTuple):
    code: str
    line: int
    message: str
    detail: str
    fix: str


def is_system_crontab(path: str) -> bool:
    """/etc/crontab and files under /etc/cron.d have a user field."""
    norm = os.path.normpath(os.path.abspath(path))
    parts = norm.split(os.sep)
    if norm == os.path.join(os.sep, "etc", "crontab"):
        return True
    return len(parts) >= 3 and parts[1] == "etc" and parts[2] == "cron.d"


def find_unescaped_percents(command: str) -> List[int]:
    """Positions of % not preceded by an odd number of backslashes."""
    found = []
    for i, ch in enumerate(command):
        if ch != "%":
            continue
        backslashes = 0
        k = i - 1
        while k >= 0 and command[k] == "\\":
            backslashes += 1
            k -= 1
        if backslashes % 2 == 0:
            found.append(i)
    return found


def split_lines(raw: bytes) -> List[bytes]:
    """Split on LF only, so carriage returns stay visible in each line."""
    if not raw:
        return []
    lines = raw.split(b"\n")
    if raw.endswith(b"\n"):
        lines.pop()
    return lines


def job_command(line: str, system: bool) -> Optional[str]:
    """Return the command part of a job line, or None if it is not a job."""
    stripped = line.strip()
    if not stripped or stripped.startswith("#") or ENV_LINE.match(stripped):
        return None
    if stripped.startswith("@"):
        parts = stripped.split(None, 2 if system else 1)
        want = 3 if system else 2
    else:
        parts = stripped.split(None, 6 if system else 5)
        want = 7 if system else 6
    if len(parts) < want:
        return None
    return parts[-1]


def shorten(text: str, width: int = 70) -> str:
    text = text.replace("\r", "\\r")
    return text if len(text) <= width else text[: width - 3] + "..."


def audit_bytes(raw: bytes, system: bool = False) -> Tuple[List[Finding], int]:
    """Audit crontab bytes. Returns (findings, number of job lines)."""
    findings: List[Finding] = []
    lines = split_lines(raw)

    if raw and not raw.endswith(b"\n"):
        last = lines[-1].decode("utf-8", "replace") if lines else ""
        findings.append(Finding(
            CODE_NEWLINE, len(lines),
            "file does not end with a newline; classic Vixie cron can silently "
            "drop the last line",
            "last line: " + shorten(last),
            "add a newline at the end of the file",
        ))

    cr_lines = [n for n, b in enumerate(lines, start=1) if b"\r" in b]
    if cr_lines:
        shown = ", ".join(str(n) for n in cr_lines[:10])
        if len(cr_lines) > 10:
            shown += ", ... (%d lines in total)" % len(cr_lines)
        findings.append(Finding(
            CODE_CRLF, cr_lines[0],
            "carriage return (\\r, Windows CRLF): cron keeps the \\r in the "
            "command, so the job can fail",
            "lines: " + shown,
            "convert to Unix LF line endings (dos2unix, or tr -d '\\r')",
        ))

    jobs = 0
    for n, b in enumerate(lines, start=1):
        line = b.decode("utf-8", "replace").replace("\r", "")
        cmd = job_command(line, system)
        if cmd is None:
            continue
        jobs += 1
        pcts = find_unescaped_percents(cmd)
        if pcts:
            findings.append(Finding(
                CODE_PERCENT, n,
                "unescaped %% (%d): cron cuts the command at the first one and "
                "sends the rest to stdin" % len(pcts),
                "command: " + shorten(cmd),
                "escape each % as \\% (quotes do not protect it), e.g. date +\\%F",
            ))

    findings.sort(key=lambda f: (f.line, f.code))
    return findings, jobs


def format_report(source: str, findings: List[Finding], jobs: int,
                  system: bool, demo: bool = False) -> str:
    kind = "system crontab" if system else "user crontab"
    title = "demo (built-in sample crontab)" if demo else source
    out = ["cronsentry-lite %s: %s (%s, %d job line(s))" % (__version__, title, kind, jobs), ""]
    if not findings:
        out.append("  OK    no missing final newline, no CRLF, no unescaped %")
    for f in findings:
        out.append("  FLAG  line %d: %s" % (f.line, f.code))
        out.append("          %s" % f.message)
        out.append("          %s" % f.detail)
        out.append("          fix: %s" % f.fix)
    out.append("")
    out.append("%d finding(s)." % len(findings))
    out.append("Read-only: the file was not changed and no job was run.")
    return "\n".join(out)


def read_source(path: Optional[str]) -> Tuple[str, bytes]:
    """Return (label, bytes). Raises OSError / RuntimeError on failure."""
    if path == "-":
        return "<stdin>", sys.stdin.buffer.read()
    if path:
        with open(path, "rb") as fh:
            return path, fh.read()
    try:
        proc = subprocess.run(["crontab", "-l"], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, check=False)
    except FileNotFoundError:
        raise RuntimeError("`crontab` command not found; pass --file PATH")
    if proc.returncode != 0:
        msg = proc.stderr.decode("utf-8", "replace").strip() or "crontab -l failed"
        raise RuntimeError("%s (pass --file PATH to audit a file)" % msg)
    return "crontab -l", proc.stdout


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cronsentry-lite",
        description=(
            "Audit one crontab for silent failures: missing final newline,\n"
            "CRLF line endings and unescaped %. Read-only, never runs jobs."
        ),
        epilog=(
            "With no --file, the output of `crontab -l` is audited.\n"
            "Exit codes: 0 = no findings, 1 = findings, 2 = error.\n\n"
            "Full version (--dir, run-parts traps, sudo/timeout/nice unwrapping,\n"
            "executable/shebang/PATH checks, --syslog, --json):\n"
            + PRO_URL
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--file", "-f", metavar="PATH",
                        help="crontab file to audit ('-' reads stdin)")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--system", action="store_true",
                       help="treat the file as a system crontab (user field after the schedule)")
    group.add_argument("--user", action="store_true",
                       help="treat the file as a user crontab (no user field)")
    parser.add_argument("--demo", action="store_true",
                        help="audit a built-in sample crontab and exit")
    parser.add_argument("--version", action="version",
                        version="cronsentry-lite %s" % __version__)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)

    if args.demo:
        system = bool(args.system)
        findings, jobs = audit_bytes(DEMO_CRONTAB, system)
        print(format_report("demo", findings, jobs, system, demo=True))
        return 1 if findings else 0

    try:
        label, raw = read_source(args.file)
    except (OSError, RuntimeError) as exc:
        print("cronsentry-lite: error: %s" % exc, file=sys.stderr)
        return 2

    if args.system:
        system = True
    elif args.user:
        system = False
    else:
        system = bool(args.file) and args.file != "-" and is_system_crontab(args.file)

    findings, jobs = audit_bytes(raw, system)
    print(format_report(label, findings, jobs, system))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
