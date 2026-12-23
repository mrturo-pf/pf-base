"""Contract tests for scripts/quality/detect-secrets.py (IMP-064, criteria 1-5, 7, 8)."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

try:
    from . import _support as s
except ImportError:  # run with `-s scripts/quality/tests`
    import _support as s

TESTS_DIR = Path(__file__).resolve().parent
KEY_FILE = "\n".join(["# header", "x = 1", s.KEY_BEGIN, s.KEY_BODY, s.KEY_END, ""])


def scan(root, *paths):
    return s.run(s.DETECTOR, ["--root", str(root), *paths], cwd=root)


class DetectSecretsTest(unittest.TestCase):
    def assertNoLeak(self, result, *values):
        text = result.stdout + result.stderr
        for value in values:
            self.assertNotIn(value, text)
            for window in s.windows(value):
                self.assertNotIn(window, text)

    def assertErrorShape(self, result, *values):
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        body = s.parse(result)
        self.assertEqual(set(body), {"tool", "error"})
        self.assertEqual(body["tool"], "detect-secrets")
        self.assertIsInstance(body["error"], str)
        self.assertTrue(body["error"])
        self.assertNoLeak(result, *values)

    def test_each_rule_is_detected_with_redacted_value(self):
        for rule, (line, value) in s.RULE_LINES.items():
            with self.subTest(rule=rule):
                with s.fixture_repo({"conf/settings.txt": f"first\n{line()}\nlast\n"}) as root:
                    result = scan(root)
                    self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                    body = s.parse(result)
                    self.assertEqual(body["tool"], "detect-secrets")
                    self.assertEqual(
                        body["findings"],
                        [{"path": "conf/settings.txt", "line": 2, "rule": rule, "value": "REDACTED"}],
                    )
                    self.assertEqual(body["skipped"], [])
                    self.assertNoLeak(result, value)

    def test_private_key_finding_points_to_the_begin_line(self):
        with s.fixture_repo({"keys/id.txt": KEY_FILE}) as root:
            result = scan(root)
            self.assertEqual(result.returncode, 1)
            body = s.parse(result)
            self.assertEqual(
                body["findings"],
                [{"path": "keys/id.txt", "line": 3, "rule": "private-key", "value": "REDACTED"}],
            )
            self.assertNoLeak(result, s.KEY_BODY)

    def test_limits_field_is_present_and_non_empty(self):
        with s.fixture_repo({"a.txt": "nothing here\n"}) as root:
            body = s.parse(scan(root))
            self.assertIsInstance(body["limits"], list)
            self.assertTrue(body["limits"])
            self.assertTrue(all(isinstance(x, str) and x for x in body["limits"]))

    def test_clean_repo_exits_zero_with_empty_findings(self):
        files = {"a.txt": "plain prose mentioning a password in words only\n", "b.md": "# title\n"}
        with s.fixture_repo(files) as root:
            result = scan(root)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            body = s.parse(result)
            self.assertEqual(body["findings"], [])
            self.assertEqual(body["skipped"], [])

    def test_several_findings_report_their_own_lines(self):
        content = "\n".join(["a", s.RULE_LINES["aws-access-key"][0](), "b", "c",
                             s.RULE_LINES["github-token"][0](), ""])
        with s.fixture_repo({"multi.txt": content}) as root:
            body = s.parse(scan(root))
            got = sorted((f["line"], f["rule"]) for f in body["findings"])
            self.assertEqual(got, [(2, "aws-access-key"), (5, "github-token")])

    def test_untracked_and_ignored_files_never_appear(self):
        line = s.RULE_LINES["aws-access-key"][0]()
        tracked = {".gitignore": "secrets/\n", "ok.txt": "fine\n"}
        untracked = {"secrets/ignored.txt": line + "\n", "loose.txt": line + "\n"}
        with s.fixture_repo(tracked, untracked) as root:
            result = scan(root)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            body = s.parse(result)
            self.assertEqual(body["findings"], [])
            self.assertEqual(body["skipped"], [])
            self.assertNotIn("ignored.txt", result.stdout)
            self.assertNotIn("loose.txt", result.stdout)

    def test_nested_paths_are_relative_to_root(self):
        line = s.RULE_LINES["github-token"][0]()
        with s.fixture_repo({"deep/er/file.txt": line + "\n"}) as root:
            body = s.parse(scan(root))
            self.assertEqual(body["findings"][0]["path"], "deep/er/file.txt")
            self.assertNotIn(str(root), s.parse(scan(root)).__repr__())

    def test_explicit_tracked_path_is_scanned_alone(self):
        line = s.RULE_LINES["aws-access-key"][0]()
        files = {"hit.txt": line + "\n", "other.txt": line + "\n"}
        with s.fixture_repo(files) as root:
            result = scan(root, "hit.txt")
            self.assertEqual(result.returncode, 1)
            self.assertEqual([f["path"] for f in s.parse(result)["findings"]], ["hit.txt"])

    def test_explicit_path_errors_exit_two(self):
        line = s.RULE_LINES["aws-access-key"][0]() + "\n"
        files = {".gitignore": "ign.txt\n", "tracked.txt": "ok\n", "sub/f.txt": "ok\n"}
        untracked = {"ign.txt": line, "new.txt": line}
        cases = {
            "untracked": "new.txt",
            "ignored": "ign.txt",
            "directory": "sub",
            "nonexistent": "nope.txt",
        }
        for name, path in cases.items():
            with self.subTest(case=name):
                with s.fixture_repo(files, untracked) as root:
                    result = scan(root, path)
                    self.assertErrorShape(result, s.AWS_VALUE)
                    # an error is not a skipped entry
                    self.assertNotIn("skipped", s.parse(result))

    def test_non_git_root_exits_two(self):
        with tempfile.TemporaryDirectory() as tmp:
            s.write(Path(tmp), "a.txt", s.RULE_LINES["aws-access-key"][0]() + "\n")
            result = s.run(s.DETECTOR, ["--root", tmp], cwd=Path(tmp))
            self.assertErrorShape(result, s.AWS_VALUE)

    def test_symlink_is_reported_and_not_followed(self):
        with tempfile.TemporaryDirectory() as outside:
            target = s.write(Path(outside), "target.txt", s.RULE_LINES["aws-access-key"][0]() + "\n")
            with s.fixture_repo({"keep.txt": "fine\n"}) as root:
                os.symlink(target, root / "link.txt")
                s.git(root, "add", "link.txt")
                result = scan(root)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                body = s.parse(result)
                self.assertEqual(body["findings"], [])
                self.assertEqual(body["skipped"], [{"path": "link.txt", "reason": "symlink"}])
                self.assertNoLeak(result, s.AWS_VALUE)

    def test_binary_file_is_reported_not_scanned(self):
        data = b"\x00\x01\x02" + s.RULE_LINES["aws-access-key"][0]().encode() + b"\n"
        with s.fixture_repo({"blob.bin": data}) as root:
            result = scan(root)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            body = s.parse(result)
            self.assertEqual(body["findings"], [])
            self.assertEqual(body["skipped"], [{"path": "blob.bin", "reason": "binary"}])
            self.assertNoLeak(result, s.AWS_VALUE)

    def test_oversized_file_is_reported_not_scanned(self):
        text = s.RULE_LINES["aws-access-key"][0]() + "\n" + ("pad line\n" * 130000)
        self.assertGreater(len(text.encode()), 1024 * 1024)
        with s.fixture_repo({"big.txt": text}) as root:
            result = scan(root)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            body = s.parse(result)
            self.assertEqual(body["findings"], [])
            self.assertEqual(body["skipped"], [{"path": "big.txt", "reason": "oversized"}])
            self.assertNoLeak(result, s.AWS_VALUE)

    @unittest.skipIf(
        os.geteuid() == 0,
        "root bypasses file permissions, so chmod 000 cannot make the file unreadable",
    )
    def test_unreadable_file_is_reported_not_scanned(self):
        line = s.RULE_LINES["aws-access-key"][0]() + "\n"
        with s.fixture_repo({"locked.txt": line}) as root:
            (root / "locked.txt").chmod(0o000)
            result = scan(root)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            body = s.parse(result)
            self.assertEqual(body["findings"], [])
            self.assertEqual(body["skipped"], [{"path": "locked.txt", "reason": "unreadable"}])
            self.assertNoLeak(result, s.AWS_VALUE)

    def test_no_value_fragment_in_stdout_or_stderr_for_any_rule(self):
        for rule, (line, value) in s.RULE_LINES.items():
            with self.subTest(rule=rule):
                with s.fixture_repo({"conf/settings.txt": line() + "\n"}) as root:
                    self.assertNoLeak(scan(root), value)
        with s.fixture_repo({"keys/id.txt": KEY_FILE}) as root:
            self.assertNoLeak(scan(root), s.KEY_BODY)

    def test_error_paths_never_carry_file_content(self):
        line = s.RULE_LINES["github-token"][0]() + "\n"
        with s.fixture_repo({".gitignore": "ign.txt\n"}, {"ign.txt": line}) as root:
            self.assertErrorShape(scan(root, "ign.txt"), s.GITHUB_VALUE)

    def test_self_scan_of_the_test_sources_is_clean(self):
        with s.fixture_repo() as root:
            names = []
            for src in sorted(TESTS_DIR.glob("*.py")):
                shutil.copy(src, root / src.name)
                names.append(src.name)
            self.assertTrue(names)
            s.git(root, "add", "--", *names)
            result = scan(root)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(s.parse(result)["findings"], [])

    # ---- IMP-064 security-review gaps -------------------------------------------------

    def test_pathological_lines_finish_quickly_without_findings(self):
        cases = {
            "repeated-name": "token" * 150000 + "\n",
            "name-then-word-chars": "token" + "a" * 300000 + "\n",
        }
        for name, text in cases.items():
            with self.subTest(case=name):
                self.assertLess(len(text.encode()), 1024 * 1024)
                with s.fixture_repo({"evil.txt": text}) as root:
                    try:
                        result = s.run(s.DETECTOR, ["--root", str(root)], cwd=root, timeout=20)
                    except subprocess.TimeoutExpired:
                        self.fail("detector did not finish within 20s (ReDoS)")
                    self.assertEqual(result.returncode, 0, result.stdout[:500] + result.stderr[:500])
                    self.assertEqual(s.parse(result)["findings"], [])

    def test_generic_assignment_negatives_are_not_findings(self):
        name = s.GENERIC_NAME
        base = s.GENERIC_VALUE  # 8 + 11 = 19 chars, letters and digits
        cases = {
            "template": f'{name} = "v7Kq2Zm9${{Xt4Rb8Wn3Lp}}"',
            "path-with-slash": f'{name} = "v7Kq2Zm9/Xt4Rb8Wn3Lp"',
            "shorter-than-12": f'{name} = "v7Kq2Zm9Xt4"',
            "letters-no-digit": f'{name} = "vKqZmXtRbWnLpQ"',
            "digits-no-letter": f'{name} = "739482615037"',
            "unquoted": f"{name} = {base}",
        }
        for case, line in cases.items():
            with self.subTest(case=case):
                with s.fixture_repo({"conf/settings.txt": line + "\n"}) as root:
                    result = scan(root)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertEqual(s.parse(result)["findings"], [])

    def test_generic_assignment_positive_still_detected(self):
        line, _ = s.RULE_LINES["generic-secret-assignment"]
        with s.fixture_repo({"conf/settings.txt": line() + "\n"}) as root:
            result = scan(root)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertEqual([f["rule"] for f in s.parse(result)["findings"]], ["generic-secret-assignment"])

    def test_incomplete_is_false_when_nothing_was_skipped(self):
        with s.fixture_repo({"a.txt": "nothing here\n"}) as root:
            body = s.parse(scan(root))
            self.assertIs(body["incomplete"], False)
            self.assertEqual(body["skipped"], [])
        with s.fixture_repo({"a.txt": s.RULE_LINES["aws-access-key"][0]() + "\n"}) as root:
            result = scan(root)
            self.assertEqual(result.returncode, 1)
            self.assertIs(s.parse(result)["incomplete"], False)

    def test_incomplete_is_true_when_something_was_skipped(self):
        big = "pad line\n" * 130000
        cases = {
            "binary": ("blob.bin", b"\x00\x01\x02 data\n"),
            "oversized": ("big.txt", big),
        }
        for name, (rel, content) in cases.items():
            with self.subTest(case=name):
                with s.fixture_repo({rel: content, "ok.txt": "fine\n"}) as root:
                    result = scan(root)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    body = s.parse(result)
                    self.assertTrue(body["skipped"])
                    self.assertIs(body["incomplete"], True)
        with self.subTest(case="symlink"):
            with tempfile.TemporaryDirectory() as outside:
                target = s.write(Path(outside), "t.txt", "fine\n")
                with s.fixture_repo({"ok.txt": "fine\n"}) as root:
                    s.symlink_tracked(root, "link.txt", target)
                    result = scan(root)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertIs(s.parse(result)["incomplete"], True)
        if os.geteuid() != 0:  # root bypasses chmod 000
            with self.subTest(case="unreadable"):
                with s.fixture_repo({"locked.txt": "fine\n"}) as root:
                    (root / "locked.txt").chmod(0o000)
                    result = scan(root)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    body = s.parse(result)
                    self.assertTrue(body["skipped"])
                    self.assertIs(body["incomplete"], True)

    def test_incomplete_scan_still_exits_by_findings(self):
        files = {"hit.txt": s.RULE_LINES["aws-access-key"][0]() + "\n", "blob.bin": b"\x00\x01"}
        with s.fixture_repo(files) as root:
            result = scan(root)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            body = s.parse(result)
            self.assertIs(body["incomplete"], True)
            self.assertEqual([f["path"] for f in body["findings"]], ["hit.txt"])

    def test_limits_say_unquoted_short_or_slash_secrets_are_not_detected(self):
        with s.fixture_repo({"a.txt": "x\n"}) as root:
            limits = s.parse(scan(root))["limits"]
            self.assertTrue(any("unquoted" in entry for entry in limits), limits)

    def test_tracked_file_under_a_symlinked_directory_is_not_scanned(self):
        line = s.RULE_LINES["aws-access-key"][0]() + "\n"
        with tempfile.TemporaryDirectory() as outside:
            s.write(Path(outside), "f.txt", line)
            with s.fixture_repo({"d/f.txt": line, "ok.txt": "fine\n"}) as root:
                shutil.rmtree(root / "d")
                os.symlink(outside, root / "d")  # the index still lists d/f.txt
                result = scan(root)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(s.parse(result)["findings"], [])
                self.assertNoLeak(result, s.AWS_VALUE)

    def test_non_utf8_tracked_name_never_gives_a_traceback(self):
        with s.fixture_repo({"ok.txt": "fine\n"}) as root:
            bad = os.path.join(os.fsencode(str(root)), b"bad-\xff-name.txt")
            try:
                with open(bad, "wb") as fh:
                    fh.write(b"plain text\n")
            except OSError:
                self.skipTest("this filesystem refuses a file name that is not valid UTF-8")
            subprocess.run(
                ["git", "add", "--", b"bad-\xff-name.txt"], cwd=os.fsencode(str(root)), env=s.GIT_ENV,
                check=True, capture_output=True,
            )
            result = scan(root)
            self.assertNotIn("Traceback", result.stderr)
            self.assertIn(result.returncode, (0, 2), result.stdout + result.stderr)
            if result.returncode == 2:
                self.assertEqual(set(s.parse(result)), {"tool", "error"})


if __name__ == "__main__":
    unittest.main()
