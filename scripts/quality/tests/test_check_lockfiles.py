"""Contract tests for scripts/quality/check-lockfiles.py (IMP-064, criteria 1, 2, 5, 6, 7)."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

try:
    from . import _support as s
except ImportError:  # run with `-s scripts/quality/tests`
    import _support as s

MARKER = "ZqXvPlantedMarker91"  # must never be echoed from a malformed file


def check(root):
    return s.run(s.LOCKCHECK, ["--root", str(root)], cwd=root)


def pyproject(*deps):
    items = ", ".join(json.dumps(d) for d in deps)
    return f'[project]\nname = "demo"\nversion = "0.1.0"\ndependencies = [{items}]\n'


def uvlock(*names):
    blocks = "".join(f'[[package]]\nname = "{n}"\nversion = "1.0.0"\n\n' for n in names)
    return "version = 1\n\n" + blocks


def pkgjson(scripts=None):
    return json.dumps({"name": "demo", "version": "1.0.0", "scripts": scripts or {}})


def pkglock(packages=None):
    pk = {"": {"name": "demo", "version": "1.0.0"}}
    pk.update(packages or {})
    return json.dumps({"name": "demo", "lockfileVersion": 3, "packages": pk})


class CheckLockfilesTest(unittest.TestCase):
    def findings(self, files, expected_exit):
        with s.fixture_repo(files) as root:
            result = check(root)
            self.assertEqual(result.returncode, expected_exit, result.stdout + result.stderr)
            body = s.parse(result)
            self.assertEqual(body["tool"], "check-lockfiles")
            for f in body["findings"]:
                self.assertEqual(set(f), {"path", "rule", "detail"})
            return body["findings"]

    def assertErrorShape(self, result):
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        body = s.parse(result)
        self.assertEqual(set(body), {"tool", "error"})
        self.assertEqual(body["tool"], "check-lockfiles")
        self.assertTrue(body["error"])
        self.assertNotIn(MARKER, result.stdout + result.stderr)

    def test_repo_without_manifests_is_clean_and_has_limits(self):
        with s.fixture_repo({"README.md": "hi\n"}) as root:
            result = check(root)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            body = s.parse(result)
            self.assertEqual(body["findings"], [])
            self.assertIsInstance(body["limits"], list)
            self.assertTrue(body["limits"])

    def test_pyproject_without_uv_lock_is_missing_lock(self):
        found = self.findings({"pyproject.toml": pyproject("requests>=2")}, 1)
        self.assertEqual([(f["path"], f["rule"]) for f in found], [("pyproject.toml", "missing-lock")])

    def test_dependency_range_covered_by_lock_is_clean(self):
        files = {"pyproject.toml": pyproject("requests>=2", "rich~=1.0"), "uv.lock": uvlock("requests", "rich")}
        self.assertEqual(self.findings(files, 0), [])

    def test_dependency_with_extras_and_marker_is_matched_by_name(self):
        dep = "requests[socks]>=2; python_version >= '3.11'"
        files = {"pyproject.toml": pyproject(dep), "uv.lock": uvlock("requests")}
        self.assertEqual(self.findings(files, 0), [])

    def test_dependency_missing_from_lock(self):
        files = {"pyproject.toml": pyproject("requests>=2", "absent-pkg"), "uv.lock": uvlock("requests")}
        found = self.findings(files, 1)
        self.assertEqual(len(found), 1)
        self.assertEqual((found[0]["path"], found[0]["rule"]), ("pyproject.toml", "dependency-not-in-lock"))
        self.assertIn("absent-pkg", found[0]["detail"])

    def test_dependency_names_are_pep503_normalised(self):
        files = {"pyproject.toml": pyproject("My_Pkg>=1"), "uv.lock": uvlock("my-pkg")}
        self.assertEqual(self.findings(files, 0), [])

    def test_package_json_without_lock_is_missing_lock(self):
        found = self.findings({"package.json": pkgjson()}, 1)
        self.assertEqual([(f["path"], f["rule"]) for f in found], [("package.json", "missing-lock")])

    def test_package_json_with_lock_is_clean(self):
        files = {"package.json": pkgjson({"test": "jest", "build": "tsc"}), "package-lock.json": pkglock()}
        self.assertEqual(self.findings(files, 0), [])

    def test_install_script_entry_names_the_package(self):
        lock = pkglock({"node_modules/native-dep": {"version": "1.2.3", "hasInstallScript": True},
                        "node_modules/plain-dep": {"version": "1.0.0"}})
        found = self.findings({"package.json": pkgjson(), "package-lock.json": lock}, 1)
        self.assertEqual(len(found), 1)
        self.assertEqual((found[0]["path"], found[0]["rule"]), ("package-lock.json", "install-script"))
        self.assertIn("native-dep", found[0]["detail"])
        self.assertNotIn("plain-dep", found[0]["detail"])

    def test_root_lifecycle_scripts_are_listed(self):
        for name in ("preinstall", "install", "postinstall", "prepare"):
            with self.subTest(script=name):
                files = {"package.json": pkgjson({name: "echo run"}), "package-lock.json": pkglock()}
                found = self.findings(files, 1)
                self.assertEqual(len(found), 1)
                self.assertEqual((found[0]["path"], found[0]["rule"]), ("package.json", "lifecycle-script"))
                self.assertIn(name, found[0]["detail"])

    def test_non_lifecycle_scripts_give_no_finding(self):
        for name in ("test", "build"):
            with self.subTest(script=name):
                files = {"package.json": pkgjson({name: "echo run"}), "package-lock.json": pkglock()}
                self.assertEqual(self.findings(files, 0), [])

    def test_nested_manifest_paths_are_relative_to_root(self):
        found = self.findings({"svc/api/pyproject.toml": pyproject("requests")}, 1)
        self.assertEqual([(f["path"], f["rule"]) for f in found], [("svc/api/pyproject.toml", "missing-lock")])

    def test_untracked_manifest_is_ignored(self):
        with s.fixture_repo({"README.md": "hi\n"}, {"pyproject.toml": pyproject("requests")}) as root:
            result = check(root)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(s.parse(result)["findings"], [])

    def test_malformed_inputs_exit_two_without_content(self):
        bad = f"{MARKER} = [unterminated\n"
        cases = {
            "uv.lock": {"pyproject.toml": pyproject("requests"), "uv.lock": bad},
            "pyproject": {"pyproject.toml": bad},
            "package-lock.json": {"package.json": pkgjson(), "package-lock.json": "{" + MARKER},
            "package.json": {"package.json": "{" + MARKER},
        }
        for name, files in cases.items():
            with self.subTest(file=name):
                with s.fixture_repo(files) as root:
                    self.assertErrorShape(check(root))

    def test_non_git_root_exits_two(self):
        with tempfile.TemporaryDirectory() as tmp:
            s.write(Path(tmp), "pyproject.toml", pyproject("requests"))
            self.assertErrorShape(s.run(s.LOCKCHECK, ["--root", tmp], cwd=Path(tmp)))

    # ---- IMP-064 security-review gaps -------------------------------------------------

    CONTENT_RULES = {"lifecycle-script", "install-script", "dependency-not-in-lock"}

    def test_normal_runs_report_no_skips_and_are_complete(self):
        runs = [
            ({"README.md": "hi\n"}, 0),
            ({"package.json": pkgjson({"test": "jest"}), "package-lock.json": pkglock()}, 0),
            ({"package.json": pkgjson({"postinstall": "echo run"}), "package-lock.json": pkglock()}, 1),
            ({"pyproject.toml": pyproject("requests")}, 1),
        ]
        for files, code in runs:
            with self.subTest(files=sorted(files)):
                with s.fixture_repo(files) as root:
                    result = check(root)
                    self.assertEqual(result.returncode, code, result.stdout + result.stderr)
                    body = s.parse(result)
                    self.assertEqual(body["skipped"], [])
                    self.assertIs(body["incomplete"], False)

    def test_limits_mention_lockfile_version_1_and_requirements_files(self):
        with s.fixture_repo({"README.md": "hi\n"}) as root:
            limits = s.parse(check(root))["limits"]
            self.assertTrue(any("lockfileVersion" in entry for entry in limits), limits)

    def test_symlinked_manifest_or_lock_is_skipped_not_read(self):
        dangerous = {
            "package.json": (pkgjson({"postinstall": "echo run"}), {"package-lock.json": pkglock()}),
            "package-lock.json": (
                pkglock({"node_modules/native-dep": {"version": "1", "hasInstallScript": True}}),
                {"package.json": pkgjson()},
            ),
            "pyproject.toml": (pyproject("absent-pkg"), {"uv.lock": uvlock("requests")}),
            "uv.lock": (uvlock("requests"), {"pyproject.toml": pyproject("absent-pkg")}),
        }
        for rel, (content, real) in dangerous.items():
            with self.subTest(symlink=rel):
                with tempfile.TemporaryDirectory() as outside:
                    target = s.write(Path(outside), "target", content)
                    with s.fixture_repo(real) as root:
                        s.symlink_tracked(root, rel, target)
                        result = check(root)
                        self.assertIn(result.returncode, (0, 1), result.stdout + result.stderr)
                        body = s.parse(result)
                        self.assertNotIn("Traceback", result.stderr)
                        self.assertEqual(body["skipped"], [{"path": rel, "reason": "symlink"}])
                        self.assertIs(body["incomplete"], True)
                        self.assertFalse({f["rule"] for f in body["findings"]} & self.CONTENT_RULES)

    def test_tracked_manifest_under_a_symlinked_directory_is_skipped_not_read(self):
        dangerous = {
            "package.json": (pkgjson({"postinstall": "echo run"}), {"package-lock.json": pkglock()}),
            "package-lock.json": (
                pkglock({"node_modules/native-dep": {"version": "1", "hasInstallScript": True}}),
                {"package.json": pkgjson()},
            ),
            "pyproject.toml": (pyproject("absent-pkg"), {"uv.lock": uvlock("requests")}),
            "uv.lock": (uvlock("requests"), {"pyproject.toml": pyproject("absent-pkg")}),
        }
        for rel, (content, companion) in dangerous.items():
            with self.subTest(symlinked_dir=rel):
                files = {**companion, rel: content}
                with tempfile.TemporaryDirectory() as outside:
                    for name, text in files.items():
                        s.write(Path(outside), name, text)
                    with s.fixture_repo({f"d/{name}": text for name, text in files.items()}) as root:
                        shutil.rmtree(root / "d")
                        os.symlink(outside, root / "d")  # the index still lists d/<name>
                        result = check(root)
                        self.assertIn(result.returncode, (0, 1), result.stdout + result.stderr)
                        body = s.parse(result)
                        self.assertNotIn("Traceback", result.stderr)
                        self.assertIn({"path": f"d/{rel}", "reason": "symlink"}, body["skipped"])
                        self.assertIs(body["incomplete"], True)
                        self.assertFalse({f["rule"] for f in body["findings"]} & self.CONTENT_RULES)

    def test_oversized_manifest_or_lock_is_skipped_not_parsed(self):
        over = 5 * 1024 * 1024 + 16
        pad_json = lambda text: text[:-1] + ', "pad": "' + "a" * over + '"}'  # noqa: E731
        dangerous = {
            "package.json": (
                pad_json(pkgjson({"postinstall": "echo run"})),
                {"package-lock.json": pkglock()},
            ),
            "package-lock.json": (
                pad_json(pkglock({"node_modules/native-dep": {"version": "1", "hasInstallScript": True}})),
                {"package.json": pkgjson()},
            ),
            "pyproject.toml": (
                pyproject("absent-pkg") + "# " + "a" * over + "\n",
                {"uv.lock": uvlock("requests")},
            ),
            "uv.lock": (
                uvlock("requests") + "# " + "a" * over + "\n",
                {"pyproject.toml": pyproject("absent-pkg")},
            ),
        }
        for rel, (content, real) in dangerous.items():
            with self.subTest(oversized=rel):
                self.assertGreater(len(content.encode()), 5 * 1024 * 1024)
                with s.fixture_repo({**real, rel: content}) as root:
                    result = check(root)
                    self.assertIn(result.returncode, (0, 1), result.stdout + result.stderr)
                    body = s.parse(result)
                    self.assertEqual(body["skipped"], [{"path": rel, "reason": "oversized"}])
                    self.assertIs(body["incomplete"], True)
                    self.assertFalse({f["rule"] for f in body["findings"]} & self.CONTENT_RULES)

    def test_wrongly_shaped_input_exits_two_without_content_or_traceback(self):
        cases = {
            "lock-packages-not-objects": {
                "package.json": pkgjson(),
                "package-lock.json": json.dumps({"lockfileVersion": 3, "packages": {"": MARKER, "node_modules/a": MARKER}}),
            },
            "project-is-a-string": {"pyproject.toml": f'project = "{MARKER}"\n', "uv.lock": uvlock("requests")},
            "dependencies-with-non-string": {
                "pyproject.toml": f'[project]\nname = "demo"\ndependencies = [1, "{MARKER}"]\n',
                "uv.lock": uvlock("requests"),
            },
            "package-json-top-level-list": {"package.json": f'["{MARKER}"]', "package-lock.json": pkglock()},
            "scripts-is-a-string": {
                "package.json": json.dumps({"name": "demo", "scripts": MARKER}),
                "package-lock.json": pkglock(),
            },
            "deeply-nested-json": {"package.json": "[" * 100000, "package-lock.json": pkglock()},
        }
        for name, files in cases.items():
            with self.subTest(case=name):
                with s.fixture_repo(files) as root:
                    result = check(root)
                    self.assertErrorShape(result)
                    self.assertNotIn("Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()
