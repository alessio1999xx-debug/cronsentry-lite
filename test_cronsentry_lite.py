#!/usr/bin/env python3
"""Offline tests for cronsentry-lite (python3 test_cronsentry_lite.py)."""

import contextlib
import io
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import cronsentry_lite as cl  # noqa: E402

FIX = os.path.join(HERE, "fixtures")


def codes(findings):
    return [f.code for f in findings]


def run_main(argv, stdin_bytes=None):
    out, err = io.StringIO(), io.StringIO()
    patches = [contextlib.redirect_stdout(out), contextlib.redirect_stderr(err)]
    if stdin_bytes is not None:
        fake = io.TextIOWrapper(io.BytesIO(stdin_bytes))
        patches.append(mock.patch.object(sys, "stdin", fake))
    with contextlib.ExitStack() as stack:
        for p in patches:
            stack.enter_context(p)
        rc = cl.main(argv)
    return rc, out.getvalue(), err.getvalue()


class TrailingNewline(unittest.TestCase):
    def test_missing_newline_flagged(self):
        f, jobs = cl.audit_bytes(b"* * * * * /bin/true")
        self.assertEqual(codes(f), [cl.CODE_NEWLINE])
        self.assertEqual(f[0].line, 1)
        self.assertEqual(jobs, 1)

    def test_newline_present_ok(self):
        f, _ = cl.audit_bytes(b"* * * * * /bin/true\n")
        self.assertEqual(f, [])

    def test_empty_file_ok(self):
        self.assertEqual(cl.audit_bytes(b""), ([], 0))

    def test_last_line_number(self):
        f, _ = cl.audit_bytes(b"# a\n# b\n0 1 * * * /x")
        self.assertEqual(f[0].line, 3)
        self.assertIn("0 1 * * * /x", f[0].detail)


class Crlf(unittest.TestCase):
    def test_crlf_flagged_with_lines(self):
        f, jobs = cl.audit_bytes(b"* * * * * /a\r\n* * * * * /b\n* * * * * /c\r\n")
        self.assertEqual(codes(f), [cl.CODE_CRLF])
        self.assertEqual(f[0].line, 1)
        self.assertIn("lines: 1, 3", f[0].detail)
        self.assertEqual(jobs, 3)

    def test_lone_cr_flagged(self):
        f, _ = cl.audit_bytes(b"* * * * * /a\r* * * * * /b\n")
        self.assertIn(cl.CODE_CRLF, codes(f))

    def test_crlf_does_not_hide_percent(self):
        f, _ = cl.audit_bytes(b"* * * * * date +%s\r\n")
        self.assertEqual(sorted(codes(f)), sorted([cl.CODE_CRLF, cl.CODE_PERCENT]))

    def test_many_cr_lines_truncated(self):
        raw = b"".join(b"* * * * * /x%d\r\n" % i for i in range(15))
        f, _ = cl.audit_bytes(raw)
        self.assertIn("15 lines in total", f[0].detail)


class Percent(unittest.TestCase):
    def test_find_unescaped(self):
        self.assertEqual(cl.find_unescaped_percents("date +%Y-%m"), [6, 9])
        self.assertEqual(cl.find_unescaped_percents(r"date +\%Y"), [])
        self.assertEqual(cl.find_unescaped_percents(r"a \\%b"), [4])
        self.assertEqual(cl.find_unescaped_percents(r"a \\\%b"), [])

    def test_quotes_do_not_protect(self):
        f, _ = cl.audit_bytes(b"0 3 * * * echo \"$(date +'%F')\"\n")
        self.assertEqual(codes(f), [cl.CODE_PERCENT])

    def test_escaped_ok(self):
        f, _ = cl.audit_bytes(b"0 3 * * * tar czf /b/$(date +\\%F).tgz /w\n")
        self.assertEqual(f, [])

    def test_env_line_and_comment_ignored(self):
        raw = b"# 50% of disk\nMSG=100%\nPATH = /bin:%x\n0 3 * * * /bin/true\n"
        self.assertEqual(cl.audit_bytes(raw)[0], [])

    def test_shortcut_line(self):
        f, jobs = cl.audit_bytes(b"@daily date +%F > /tmp/d\n")
        self.assertEqual(codes(f), [cl.CODE_PERCENT])
        self.assertEqual(jobs, 1)

    def test_system_user_field(self):
        raw = b"0 2 * * * root date +%F\n"
        self.assertEqual(codes(cl.audit_bytes(raw, system=True)[0]), [cl.CODE_PERCENT])
        self.assertIn("command: date +%F", cl.audit_bytes(raw, system=True)[0][0].detail)

    def test_short_line_not_a_job(self):
        self.assertEqual(cl.audit_bytes(b"0 2 * * %\n"), ([], 0))
        self.assertEqual(cl.audit_bytes(b"@daily root\n", system=True), ([], 0))


class SystemDetection(unittest.TestCase):
    def test_paths(self):
        self.assertTrue(cl.is_system_crontab("/etc/crontab"))
        self.assertTrue(cl.is_system_crontab("/etc/cron.d/backup"))
        self.assertFalse(cl.is_system_crontab("/var/spool/cron/crontabs/alice"))
        self.assertFalse(cl.is_system_crontab("/home/me/etc/crontab"))
        self.assertFalse(cl.is_system_crontab("mycrontab"))


class Fixtures(unittest.TestCase):
    def test_clean(self):
        rc, out, _ = run_main(["--file", os.path.join(FIX, "clean.crontab")])
        self.assertEqual(rc, 0)
        self.assertIn("0 finding(s).", out)
        self.assertIn("3 job line(s)", out)

    def test_broken(self):
        path = os.path.join(FIX, "broken.crontab")
        with open(path, "rb") as fh:
            before = fh.read()
        rc, out, _ = run_main(["-f", path])
        self.assertEqual(rc, 1)
        for code in (cl.CODE_NEWLINE, cl.CODE_CRLF, cl.CODE_PERCENT):
            self.assertIn(code, out)
        self.assertIn("3 finding(s).", out)
        self.assertIn("lines: 1, 3", out)
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), before, "file must not change")

    def test_system_flag(self):
        path = os.path.join(FIX, "system.crontab")
        rc, out, _ = run_main(["-f", path, "--system"])
        self.assertEqual(rc, 1)
        self.assertIn("system crontab", out)
        self.assertIn("command: /opt/backup.sh", out)  # user field dropped
        rc, out, _ = run_main(["-f", path, "--user"])
        self.assertIn("user crontab", out)
        self.assertIn("command: backup /opt/backup.sh", out)


class Cli(unittest.TestCase):
    def test_stdin(self):
        rc, out, _ = run_main(["--file", "-"], b"* * * * * /bin/true\n")
        self.assertEqual(rc, 0)
        self.assertIn("<stdin>", out)

    def test_missing_file(self):
        rc, _, err = run_main(["--file", "/nonexistent/crontab"])
        self.assertEqual(rc, 2)
        self.assertIn("error", err)

    def test_demo(self):
        rc, out, _ = run_main(["--demo"])
        self.assertEqual(rc, 1)
        self.assertIn("3 finding(s).", out)

    def test_help_prints_unwrapped_url(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            cl.main(["--help"])
        self.assertIn(cl.PRO_URL, out.getvalue().splitlines())

    def test_crontab_l_default(self):
        tmp = tempfile.mkdtemp()
        try:
            fake = os.path.join(tmp, "crontab")
            with open(fake, "w") as fh:
                fh.write("#!/bin/sh\nprintf '0 1 * * * date +%%F'\n")
            os.chmod(fake, os.stat(fake).st_mode | stat.S_IEXEC)
            env_path = tmp + os.pathsep + os.environ.get("PATH", "")
            with mock.patch.dict(os.environ, {"PATH": env_path}):
                rc, out, _ = run_main([])
            self.assertEqual(rc, 1)
            self.assertIn("crontab -l", out)
            self.assertIn(cl.CODE_NEWLINE, out)
            self.assertIn(cl.CODE_PERCENT, out)
        finally:
            shutil.rmtree(tmp)

    def test_crontab_l_failure(self):
        tmp = tempfile.mkdtemp()
        try:
            fake = os.path.join(tmp, "crontab")
            with open(fake, "w") as fh:
                fh.write("#!/bin/sh\necho 'no crontab for me' >&2\nexit 1\n")
            os.chmod(fake, os.stat(fake).st_mode | stat.S_IEXEC)
            with mock.patch.dict(os.environ, {"PATH": tmp}):
                rc, _, err = run_main([])
            self.assertEqual(rc, 2)
            self.assertIn("no crontab for me", err)
        finally:
            shutil.rmtree(tmp)

    def test_crontab_not_installed(self):
        with mock.patch.object(subprocess, "run", side_effect=FileNotFoundError):
            rc, _, err = run_main([])
        self.assertEqual(rc, 2)
        self.assertIn("not found", err)

    def test_script_runs_as_subprocess(self):
        proc = subprocess.run(
            [sys.executable, os.path.join(HERE, "cronsentry_lite.py"),
             "--file", os.path.join(FIX, "broken.crontab")],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(proc.returncode, 1)
        self.assertIn(b"CRON002_CRLF_LINE_ENDINGS", proc.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
