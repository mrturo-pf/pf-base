"""Behavior tests for scripts/update-workspace.py (generates modules/INDEX.json).

The script takes its workspace root from --root, so each test builds a throwaway tree
(<tmp>/root/modules/...) and runs a copy of the script against it. The real repository
and its real modules/INDEX.json are never read or written. Hosts, users and tokens are
fictitious.
"""

from __future__ import annotations

import importlib.util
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

SCRIPT = s.QUALITY_DIR.parent / "update-workspace.py"
USER, TOKEN = "fake-user", "fake-token-123"


def load_module():
    spec = importlib.util.spec_from_file_location("update_workspace_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def tree(base: Path) -> set:
    return {
        p.relative_to(base).as_posix()
        for p in base.rglob("*")
        if ".git" not in p.relative_to(base).parts
    }


class WorkspaceCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name).resolve()
        self.root = self.base / "root"
        self.modules = self.root / "modules"
        self.modules.mkdir(parents=True)
        self.script = self.root / "scripts" / "update-workspace.py"
        self.script.parent.mkdir(parents=True)
        shutil.copy(SCRIPT, self.script)

    def repo(self, name, files=None, commit=True, parent=None):
        path = (parent or self.modules) / name
        path.mkdir(parents=True)
        s.init_repo(path)
        s.git(path, "checkout", "-q", "-b", "main")
        for rel, content in (files or {}).items():
            s.write(path, rel, content)
        if commit:
            self.commit(path)
        return path

    def commit(self, path, message="initial"):
        s.git(path, "add", "-A")
        s.git(path, "commit", "-q", "--allow-empty", "-m", message)

    def run_script(self, *extra):
        return s.run(self.script, ["--root", str(self.root), "--quiet", *extra], cwd=self.base)

    def index(self):
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return json.loads((self.modules / "INDEX.json").read_text(encoding="utf-8"))

    def entry(self, name):
        return next(e for e in self.index() if e["name"] == name)


class TestUrlSanitizing(WorkspaceCase):
    def url_of(self, url):
        repo = self.repo("m")
        s.git(repo, "remote", "add", "origin", url)
        return self.entry("m")["url"]

    def test_credentials_are_redacted_and_never_survive(self):
        cases = [
            (f"https://{USER}:{TOKEN}@host.example.invalid/org/r.git", "https://[REDACTED]@host.example.invalid/org/r.git"),
            (f"https://{TOKEN}@host.example.invalid/org/r.git", "https://[REDACTED]@host.example.invalid/org/r.git"),
            (f"https://{USER}:{TOKEN}@host.example.invalid:8443/org/r.git", "https://[REDACTED]@host.example.invalid:8443/org/r.git"),  # port kept; query/fragment are not pinned
            (f"ssh://{USER}:{TOKEN}@host.example.invalid:2222/org/r.git", "ssh://[REDACTED]@host.example.invalid:2222/org/r.git"),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.setUp()  # fresh tree per case
                got = self.url_of(raw)
                self.assertEqual(got, expected)
                self.assertNotIn(TOKEN, got)
                self.assertNotIn(USER, got)
                index_text = (self.modules / "INDEX.json").read_text(encoding="utf-8")
                self.assertNotIn(TOKEN, index_text)
                self.assertNotIn(USER, index_text)

    def assert_clean(self, secrets, got):
        index_text = (self.modules / "INDEX.json").read_text(encoding="utf-8")
        for secret in secrets:
            self.assertNotIn(secret, got)
            self.assertNotIn(secret, index_text)

    def test_token_in_query_only_is_dropped(self):
        got = self.url_of(f"https://host.example.invalid/org/r.git?access_token={TOKEN}")
        self.assertEqual(got, "https://host.example.invalid/org/r.git")
        self.assert_clean([TOKEN, "access_token"], got)

    def test_token_in_fragment_only_is_dropped(self):
        got = self.url_of(f"https://host.example.invalid/org/r.git#{TOKEN}")
        self.assertEqual(got, "https://host.example.invalid/org/r.git")
        self.assert_clean([TOKEN], got)

    def test_query_and_fragment_dropped_with_userinfo(self):
        got = self.url_of(f"https://{USER}:{TOKEN}@host.example.invalid/org/r.git?token={TOKEN}#{TOKEN}")
        self.assertEqual(got, "https://[REDACTED]@host.example.invalid/org/r.git")
        self.assert_clean([USER, TOKEN], got)

    def test_plain_https_url_loses_its_query(self):
        # intended behavior: the stored URL never keeps a query, credentials or not
        self.assertEqual(
            self.url_of("https://host.example.invalid/org/r.git?ref=main"),
            "https://host.example.invalid/org/r.git",
        )

    def test_password_with_hash_or_question_mark_is_fully_redacted(self):
        for password in ("fake#pass?word", "fake?pass#word"):
            with self.subTest(password=password):
                self.setUp()
                got = self.url_of(f"https://{USER}:{password}@host.example.invalid/org/r.git")
                self.assertEqual(got, "https://[REDACTED]@host.example.invalid/org/r.git")
                self.assert_clean([USER, password, "pass", "word"], got)

    def test_empty_userinfo_is_redacted(self):
        self.assertEqual(
            self.url_of("https://@host.example.invalid/org/r.git"),
            "https://[REDACTED]@host.example.invalid/org/r.git",
        )

    def test_invalid_port_does_not_crash_and_other_modules_survive(self):
        for raw in (
            f"https://{USER}:{TOKEN}@host.example.invalid:abc/org/r.git",
            "https://host.example.invalid:abc/org/r.git",
        ):
            with self.subTest(raw=raw):
                self.setUp()
                self.repo("healthy", {"a.py": "x = 1\n"})
                bad = self.repo("bad")
                s.git(bad, "remote", "add", "origin", raw)
                r = self.run_script()
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                index_text = (self.modules / "INDEX.json").read_text(encoding="utf-8")
                entries = {e["name"]: e for e in json.loads(index_text)}
                self.assertEqual(set(entries), {"bad", "healthy"})
                self.assertEqual(entries["bad"]["url"], "[INVALID URL]")
                for secret in (USER, TOKEN):
                    for text in (r.stdout, r.stderr, index_text):
                        self.assertNotIn(secret, text)

    def test_slash_inside_password_fails_closed(self):
        for raw in (
            f"https://{USER}:1/{TOKEN}@host.example.invalid/org/r.git",
            f"https://abc/{TOKEN}@host.example.invalid/org/r.git",
        ):
            with self.subTest(raw=raw):
                self.setUp()
                got = self.url_of(raw)
                self.assertEqual(got, "[INVALID URL]")
                self.assert_clean([USER, TOKEN], got)

    def test_ipv6_host_never_leaks_the_secret_or_crashes(self):
        got = self.url_of(f"https://{USER}:{TOKEN}@[2001:db8::1]:8443/org/r.git?t={TOKEN}")
        self.assert_clean([USER, TOKEN], got)
        self.assertEqual(got, "https://[REDACTED]@[2001:db8::1]:8443/org/r.git")

    def test_urls_without_credentials_are_kept_verbatim(self):
        for raw in (
            "https://host.example.invalid/org/r.git",
            "git@host.example.invalid:org/r.git",  # scp-like ssh form
            "/tmp/some/local/path.git",
        ):
            with self.subTest(raw=raw):
                self.setUp()
                self.assertEqual(self.url_of(raw), raw)


class TestInference(WorkspaceCase):
    def test_markers_map_to_metadata(self):
        self.repo(
            "m",
            {
                "pyproject.toml": "[project]\nname='x'\n",
                "requirements.txt": "x\n",
                "package.json": '{"dependencies": {"React": "1"}}',
                "Makefile": "all:\n",
                "Dockerfile": "FROM scratch\n",
                ".github/workflows/ci.yml": "name: ci\n",
                "README.md": "# r\n",
                "AGENTS.md": "# a\n",
                "docs/guide.md": "x\n",
                "src/a.py": "x = 1\n",
                "src/b.ts": "export {}\n",
                "run.sh": "#!/bin/sh\n",
                "node_modules/dep/index.js": "ignored\n",
                "dist/out.go": "ignored\n",
            },
        )
        e = self.entry("m")
        self.assertEqual(e["technologies"], ["Docker", "Make", "Node.js", "Python", "React", "Shell"])
        self.assertEqual(e["languages"], ["JSON", "Python", "TypeScript", "YAML"])
        self.assertEqual(e["ci"], ["GitHub Actions"])
        self.assertEqual(e["documentation"], ["AGENTS.md", "README.md"])
        self.assertEqual(e["buildSystems"], ["Docker", "Make", "npm", "pip", "Python Packaging"])

    def test_other_ci_and_build_markers(self):
        self.repo(
            "m",
            {
                "Jenkinsfile": "x\n",
                ".gitlab-ci.yml": "x: 1\n",
                "Dockerfile.dev": "FROM scratch\n",
                "go.mod": "module x\n",
                "Cargo.toml": "[package]\n",
                "yarn.lock": "x\n",
                "pnpm-lock.yaml": "x\n",
                "tsconfig.json": "{}\n",
            },
        )
        e = self.entry("m")
        self.assertEqual(e["ci"], ["GitLab CI", "Jenkins"])
        self.assertEqual(e["buildSystems"], ["Cargo", "Docker", "Go Modules", "pnpm", "Yarn"])
        self.assertEqual(e["technologies"], ["Docker", "Go", "Rust", "TypeScript"])

    def test_kitt_file_in_root_or_workflows_is_detected(self):
        self.repo("root-kitt", {"kitt-ci.yml": "x: 1\n"})
        self.repo("wf-kitt", {".github/workflows/kitt-build.yaml": "x: 1\n"})
        self.assertEqual(self.entry("root-kitt")["ci"], ["Kitt"])
        self.assertEqual(self.entry("wf-kitt")["ci"], ["GitHub Actions", "Kitt"])

    def test_kitt_file_in_subfolder_is_not_detected(self):
        self.repo("m", {"ci/kitt-ci.yml": "x: 1\n", "docs/kitt-x.yaml": "x: 1\n"})
        self.assertEqual(self.entry("m")["ci"], [])

    def test_package_json_without_react_is_not_react(self):
        self.repo("m", {"package.json": '{"name": "x"}'})
        e = self.entry("m")
        self.assertEqual(e["technologies"], ["Node.js"])

    def test_empty_module_has_empty_lists(self):
        self.repo("m", {"notes.txt": "x\n"})
        e = self.entry("m")
        for key in ("technologies", "languages", "ci", "documentation", "buildSystems"):
            self.assertEqual(e[key], [], key)


class TestDiscovery(WorkspaceCase):
    def test_only_direct_real_repos_under_modules_are_indexed(self):
        self.repo("real")
        (self.modules / "plain").mkdir()
        (self.modules / "plain" / "f.py").write_text("x = 1\n")
        self.repo("outer", {"a.txt": "x\n"})
        self.repo("inner", parent=self.modules / "outer" / "vendor")
        self.repo("elsewhere", parent=self.root / "other")
        (self.modules / "loose.txt").write_text("x\n")
        self.assertEqual([e["name"] for e in self.index()], ["outer", "real"])

    def test_symlinked_alias_is_excluded(self):
        self.repo("real")
        os.symlink(self.modules / "real", self.modules / "alias")
        ext = self.repo("ext", parent=self.base / "ext")
        os.symlink(ext, self.modules / "link-ext")
        idx = self.index()
        self.assertEqual([e["name"] for e in idx], ["real"])
        self.assertEqual([e["path"] for e in idx], ["modules/real"])

    def test_missing_modules_directory_gives_empty_index(self):
        shutil.rmtree(self.modules)
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(json.loads((self.modules / "INDEX.json").read_text()), [])

    def test_linked_worktree_with_git_file_is_indexed(self):
        main = self.repo("main-co")
        s.git(main, "worktree", "add", "-q", str(self.modules / "wt"), "-b", "wt-branch")
        self.assertTrue((self.modules / "wt" / ".git").is_file())
        idx = {e["name"]: e for e in self.index()}
        self.assertEqual(idx["wt"]["currentBranch"], "wt-branch")


class TestStructure(WorkspaceCase):
    KEYS = {
        "name", "path", "technologies", "languages", "ci", "documentation",
        "buildSystems", "currentBranch", "workingTreeClean",
    }

    def test_full_entry_with_commit_remote_and_tracking(self):
        remote = self.base / "remote.git"
        s.git(self.base, "init", "-q", "--bare", str(remote))
        repo = self.repo("m", {"a.py": "x = 1\n"})
        s.git(repo, "remote", "add", "origin", str(remote))
        s.git(repo, "push", "-q", "-u", "origin", "main")
        s.write(repo, "b.py", "y = 2\n")
        self.commit(repo, "second change")
        e = self.entry("m")
        self.assertEqual(set(e), self.KEYS | {"lastCommit", "tracking", "url"})
        self.assertEqual(e["name"], "m")
        self.assertEqual(e["path"], "modules/m")
        self.assertEqual(e["currentBranch"], "main")
        self.assertIs(e["workingTreeClean"], True)
        self.assertEqual(set(e["lastCommit"]), {"hash", "date", "subject"})
        self.assertEqual(e["lastCommit"]["subject"], "second change")
        self.assertRegex(e["lastCommit"]["hash"], r"^[0-9a-f]{40}$")
        self.assertEqual(e["tracking"], {"branch": "origin/main", "ahead": 1, "behind": 0})
        self.assertEqual(e["url"], str(remote))

    def test_dirty_tree_is_not_clean(self):
        repo = self.repo("m", {"a.txt": "x\n"})
        self.assertIs(self.entry("m")["workingTreeClean"], True)
        s.write(repo, "untracked.txt", "y\n")
        self.assertIs(self.entry("m")["workingTreeClean"], False)

    def test_repo_without_commits_or_remote_omits_git_fields(self):
        self.repo("m", {"a.txt": "x\n"}, commit=False)
        e = self.entry("m")
        self.assertEqual(set(e), self.KEYS)
        self.assertEqual(e["currentBranch"], "main")
        self.assertIs(e["workingTreeClean"], False)  # the file is untracked

    def test_detached_head_has_null_branch(self):
        repo = self.repo("m", {"a.txt": "x\n"})
        s.git(repo, "checkout", "-q", "--detach")
        e = self.entry("m")
        self.assertIsNone(e["currentBranch"])
        self.assertIn("lastCommit", e)
        self.assertNotIn("tracking", e)

    def test_remote_without_upstream_has_url_but_no_tracking(self):
        repo = self.repo("m")
        s.git(repo, "remote", "add", "origin", "https://host.example.invalid/o/r.git")
        e = self.entry("m")
        self.assertIn("url", e)
        self.assertNotIn("tracking", e)


class TestRunBehavior(WorkspaceCase):
    def test_writes_only_index_and_workspace_file(self):
        self.repo("m", {"a.py": "x = 1\n"})
        before = tree(self.base)
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(
            tree(self.base) - before, {"root/modules/INDEX.json", "root/pf.code-workspace"}
        )
        self.assertFalse(list(self.modules.glob(".INDEX.json.*")), "temporary file left behind")

    def test_second_run_is_identical_and_does_not_rewrite(self):
        self.repo("a", {"x.py": "x = 1\n"})
        self.repo("b", {"y.js": "1\n"})
        self.assertEqual(self.run_script().returncode, 0)
        path = self.modules / "INDEX.json"
        first = (path.read_bytes(), path.stat().st_mtime_ns)
        r = s.run(self.script, ["--root", str(self.root)], cwd=self.base)
        self.assertEqual(r.returncode, 0)
        self.assertIn("module index already up to date", r.stdout)
        self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), first)

    def test_check_mode_reports_stale_index_without_writing(self):
        self.repo("m")
        r = self.run_script("--check")
        self.assertEqual(r.returncode, 1)
        self.assertFalse((self.modules / "INDEX.json").exists())
        self.assertEqual(self.run_script().returncode, 0)
        self.assertEqual(self.run_script("--check").returncode, 0)

    def test_order_is_deterministic_and_case_insensitive(self):
        for name in ("zeta", "Alpha", "beta", "Gamma"):
            self.repo(name)
        self.assertEqual(
            [e["name"] for e in self.index()], ["Alpha", "beta", "Gamma", "zeta"]
        )

    def test_inferred_lists_are_sorted_case_insensitively(self):
        self.repo("m", {"a.py": "x\n", "b.ts": "x\n", "c.js": "x\n", "d.json": "{}\n", "e.css": "x\n"})
        self.assertEqual(
            self.entry("m")["languages"], ["CSS", "JavaScript", "JSON", "Python", "TypeScript"]
        )


class TestUnits(unittest.TestCase):
    def test_render_is_stable_utf8_with_trailing_newline(self):
        mod = load_module()
        out = mod.render([{"b": 1, "a": "é"}])
        self.assertTrue(out.endswith("]\n"))
        self.assertIn("é", out)
        self.assertEqual(out, mod.render([{"b": 1, "a": "é"}]))


if __name__ == "__main__":
    unittest.main()
