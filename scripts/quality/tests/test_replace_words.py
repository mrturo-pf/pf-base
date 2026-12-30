"""Behavior tests for scripts/quality/replace-words.py (the pre-commit 'word-check' step).

The script derives its root from its own location, so each test copies it into a
throwaway tree (<tmp>/root/scripts/quality/) and runs that copy. The real repository,
its modules and any real config are never read or written. Terms are fictitious.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

try:
    from . import _support as s
except ImportError:  # run with `-s scripts/quality/tests`
    import _support as s

SCRIPT = s.QUALITY_DIR / "replace-words.py"
FROM, TO = "zorbit", "quuxel"
PAIR = ["--replace", f"{FROM}={TO}"]


def snapshot(base: Path) -> dict:
    """Relative path -> (bytes, mtime_ns) for every regular file, symlinks not followed."""
    return {
        str(p.relative_to(base)): (p.read_bytes(), p.stat().st_mtime_ns)
        for p in sorted(base.rglob("*"))
        if p.is_file() and not p.is_symlink() and ".git" not in p.relative_to(base).parts
    }


class ReplaceWordsCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.root = self.base / "root"
        self.outside = self.base / "outside"
        self.outside.mkdir()
        self.script = self.root / "scripts" / "quality" / "replace-words.py"
        self.script.parent.mkdir(parents=True)
        shutil.copy(SCRIPT, self.script)
        s.init_repo(self.root)

    def put(self, rel, content):
        return s.write(self.root, rel, content)

    def config(self, **cfg):
        return self.put("scripts/search-words.json", json.dumps(cfg))

    def commit(self):
        s.git(self.root, "add", "-A")
        s.git(self.root, "commit", "-q", "-m", "fixtures")

    def rep(self, *args):
        return s.run(self.script, list(args), cwd=self.root)

    def text(self, rel):
        return (self.root / rel).read_text(encoding="utf-8")


class TestReplacement(ReplaceWordsCase):
    def test_apply_replaces_content_and_rewrites_file(self):
        self.put("a.txt", f"keep\nuse {FROM} here\n")
        self.commit()
        r = self.rep("--apply", *PAIR)
        self.assertEqual(self.text("a.txt"), f"keep\nuse {TO} here\n")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("1 replacement(s) across 1 file(s)", r.stdout)
        self.assertIn("Applied: wrote 1 file(s).", r.stdout)

    def test_dry_run_is_default_and_writes_nothing(self):
        self.put("a.txt", f"use {FROM}\n")
        self.commit()
        before = snapshot(self.root)
        r = self.rep(*PAIR)
        self.assertEqual(r.returncode, 1)
        self.assertIn("DRY RUN -- nothing written", r.stdout)
        self.assertIn(f"-> use {TO}", r.stdout)
        self.assertEqual(snapshot(self.root), before)

    def test_config_file_pairs_are_used(self):
        self.config(replacements=[{"from": FROM, "to": TO}])
        self.put("a.txt", f"{FROM}\n")
        self.commit()
        self.assertEqual(self.rep("--apply").returncode, 0)
        self.assertEqual(self.text("a.txt"), f"{TO}\n")

    def test_clean_tree_reports_nothing_to_replace(self):
        self.put("a.txt", "nothing banned here\n")
        self.commit()
        before = snapshot(self.root)
        for extra in ([], ["--apply"]):
            r = self.rep(*PAIR, *extra)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("0 replacement(s) across 0 file(s)", r.stdout)
        self.assertEqual(snapshot(self.root), before)  # content and mtime equal

    def test_crlf_and_missing_trailing_newline_preserved(self):
        self.put("a.txt", f"{FROM}\r\nlast {FROM}")
        self.commit()
        self.rep("--apply", *PAIR)
        self.assertEqual((self.root / "a.txt").read_bytes(), f"{TO}\r\nlast {TO}".encode())

    def test_mixed_line_endings_preserved_byte_for_byte(self):
        self.put("a.txt", f"{FROM}\nkeep\r\n{FROM}\r\nend {FROM}\n")
        self.commit()
        self.rep("--apply", *PAIR)
        self.assertEqual((self.root / "a.txt").read_bytes(), f"{TO}\nkeep\r\n{TO}\r\nend {TO}\n".encode())

    def test_lines_are_split_only_on_lf(self):
        # \x0b, \x0c and \u2028 are line breaks for str.splitlines but not for the file.
        content = f"ok\nx\x0b{FROM}\x0cy\u2028z\nend\n"
        self.put("a.txt", content)
        self.commit()
        r = self.rep(*PAIR)
        self.assertEqual(r.returncode, 1)
        self.assertIn("1 replacement(s) across 1 file(s)", r.stdout)
        self.assertIn("\n  2: ", r.stdout)
        for other in (1, 3, 4, 5):
            self.assertNotIn(f"\n  {other}: ", r.stdout)
        r = self.rep("--apply", *PAIR)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("1 replacement(s) across 1 file(s)", r.stdout)
        self.assertIn("\n  2: ", r.stdout)
        self.assertEqual(self.text("a.txt"), content.replace(FROM, TO))


class TestCasing(ReplaceWordsCase):
    def test_three_exact_casings_replaced(self):
        self.put("a.txt", f"{FROM} {FROM.upper()} {FROM.capitalize()}\n")
        self.commit()
        self.rep("--apply", *PAIR)
        self.assertEqual(self.text("a.txt"), f"{TO} {TO.upper()} {TO.capitalize()}\n")

    def test_mixed_casing_is_ambiguous_left_untouched_and_exit_1(self):
        self.put("a.txt", "ZoRbit\n")
        self.commit()
        r = self.rep(*PAIR)
        self.assertEqual(r.returncode, 1)
        self.assertIn("AMBIGUOUS CASING", r.stdout)
        self.assertIn("1 ambiguous match(es) need manual review", r.stdout)
        r = self.rep("--apply", *PAIR)
        self.assertEqual(r.returncode, 1)  # apply still fails while ambiguity remains
        self.assertIn("still need manual review", r.stdout)
        self.assertEqual(self.text("a.txt"), "ZoRbit\n")

    def test_ambiguous_does_not_block_other_replacements_in_same_line(self):
        self.put("a.txt", f"ZoRbit and {FROM}\n")
        self.commit()
        self.rep("--apply", *PAIR)
        self.assertEqual(self.text("a.txt"), f"ZoRbit and {TO}\n")

    def test_no_word_boundaries_substrings_are_replaced(self):
        # The implementation is a plain case-insensitive substring match.
        self.put("a.txt", f"un{FROM}ing\n")
        self.commit()
        self.rep("--apply", *PAIR)
        self.assertEqual(self.text("a.txt"), f"un{TO}ing\n")

    def test_hyphenated_base_uses_str_capitalize(self):
        self.put("a.txt", "zor-bit Zor-bit Zor-Bit\n")
        self.commit()
        r = self.rep("--apply", "--replace", "zor-bit=quu-xel")
        self.assertEqual(self.text("a.txt"), "quu-xel Quu-xel Zor-Bit\n")  # last one ambiguous
        self.assertEqual(r.returncode, 1)

    def test_longest_base_wins(self):
        self.put("a.txt", "zorbit zorbitron\n")
        self.commit()
        self.rep("--apply", "--replace", "zorbit=aaa", "--replace", "zorbitron=bbb")
        self.assertEqual(self.text("a.txt"), "aaa bbb\n")


class TestPathMatches(ReplaceWordsCase):
    def test_term_only_inside_path_is_reported_and_file_untouched(self):
        self.put("a.txt", f"see /srv/{FROM}/data for details\n")
        self.commit()
        before = snapshot(self.root)
        for extra in ([], ["--apply"]):
            r = self.rep(*PAIR, *extra)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("PATH MATCH -- left untouched", r.stdout)
            self.assertIn("1 match(es) skipped because they occur inside a path", r.stdout)
            self.assertIn("0 replacement(s)", r.stdout)
        self.assertEqual(snapshot(self.root), before)

    def test_prose_replaced_but_path_on_same_line_kept(self):
        self.put("a.txt", f"{FROM} lives at /srv/{FROM}/x\n")
        self.commit()
        self.rep("--apply", *PAIR)
        self.assertEqual(self.text("a.txt"), f"{TO} lives at /srv/{FROM}/x\n")

    def test_home_relative_and_quoted_paths_are_protected(self):
        self.put("a.txt", f'cd ~/{FROM}\nopen "/opt/{FROM}"\n')
        self.commit()
        before = snapshot(self.root)
        self.rep("--apply", *PAIR)
        self.assertEqual(snapshot(self.root), before)

    def test_relative_path_is_not_a_path_token_and_is_replaced(self):
        self.put("a.txt", f"src/{FROM}/x\n")
        self.commit()
        self.rep("--apply", *PAIR)
        self.assertEqual(self.text("a.txt"), f"src/{TO}/x\n")


class TestLineFilters(ReplaceWordsCase):
    def test_ignore_match_skips_whole_line(self):
        self.put("a.txt", f"{FROM} keepme\n{FROM}\n")
        self.commit()
        self.rep("--apply", *PAIR, "--ignore-match", "KeepMe")  # case-insensitive
        self.assertEqual(self.text("a.txt"), f"{FROM} keepme\n{TO}\n")

    def test_protect_lines_regex_protects_structure_not_comments(self):
        self.config(protect_lines=[r"^\s*registry\s*="])
        self.put(".npmrc", f"registry=https://{FROM}.example.invalid\n# about {FROM}\n")
        self.commit()
        r = self.rep("--apply", *PAIR)
        self.assertEqual(self.text(".npmrc"), f"registry=https://{FROM}.example.invalid\n# about {TO}\n")
        self.assertIn("PROTECTED LINE", r.stdout)
        self.assertIn("1 line(s) skipped by protect_lines", r.stdout)

    def test_protect_lines_dollar_anchor_works_on_crlf_lines(self):
        # \S+ stops at the \r, so "$" only matches when the pattern sees the line without its CRLF.
        self.config(protect_lines=[r"^registry=\S+$"])
        self.put(".npmrc", f"registry=https://{FROM}.example.invalid\r\n# about {FROM}\r\n")
        self.commit()
        r = self.rep("--apply", *PAIR)
        self.assertEqual(
            (self.root / ".npmrc").read_bytes(),
            f"registry=https://{FROM}.example.invalid\r\n# about {TO}\r\n".encode(),
        )
        self.assertIn("1 line(s) skipped by protect_lines", r.stdout)
        self.assertIn("1 replacement(s) across 1 file(s)", r.stdout)

    def test_exclude_file_and_dir_flags_and_structural_dirs(self):
        for rel in ("skip.csv", "vendor/x.txt", "logs/x.txt", "ok.txt"):
            self.put(rel, f"{FROM}\n")
        self.commit()
        self.rep("--apply", *PAIR, "--exclude-file", "*.csv", "--exclude-dir", "vendor")
        self.assertEqual(self.text("skip.csv"), f"{FROM}\n")
        self.assertEqual(self.text("vendor/x.txt"), f"{FROM}\n")
        self.assertEqual(self.text("logs/x.txt"), f"{FROM}\n")  # structural exclude
        self.assertEqual(self.text("ok.txt"), f"{TO}\n")

    def test_config_exclude_files_and_ignore_matches(self):
        self.config(exclude_files=["*.lock"], ignore_matches=["keepme"])
        self.put("a.lock", f"{FROM}\n")
        self.put("b.txt", f"{FROM} keepme\n")
        self.commit()
        self.rep("--apply", *PAIR)
        self.assertEqual(self.text("a.lock"), f"{FROM}\n")
        self.assertEqual(self.text("b.txt"), f"{FROM} keepme\n")

    def test_config_file_is_never_rewritten(self):
        cfg = self.config(replacements=[{"from": FROM, "to": TO}])
        self.commit()
        cfg_before = cfg.read_bytes()
        self.rep("--apply")
        self.assertEqual(cfg.read_bytes(), cfg_before)

    def test_module_gitignore_is_respected(self):
        mod = self.root / "modules" / "m1"
        mod.mkdir(parents=True)
        s.init_repo(mod)
        s.write(mod, ".gitignore", "secret.txt\n")
        s.write(mod, "secret.txt", f"{FROM}\n")
        s.write(mod, "code.txt", f"{FROM}\n")
        s.git(mod, "add", ".gitignore", "code.txt")
        s.git(mod, "commit", "-q", "-m", "m")
        self.commit()
        self.rep("--apply", *PAIR)
        self.assertEqual((mod / "secret.txt").read_text(), f"{FROM}\n")
        self.assertEqual((mod / "code.txt").read_text(), f"{TO}\n")


class TestFileKinds(ReplaceWordsCase):
    def test_binary_file_with_nul_is_not_touched(self):
        # Valid UTF-8 on purpose: only the NUL check keeps this file out of the rewrite.
        data = b"\x00" + FROM.encode() + b"\x00"
        self.put("blob.bin", data)
        self.commit()
        before = snapshot(self.root)
        r = self.rep("--apply", *PAIR)
        self.assertEqual(r.returncode, 0)
        self.assertEqual(snapshot(self.root), before)

    def test_non_utf8_text_without_nul_is_not_corrupted(self):
        data = FROM.encode() + b" caf\xe9\n"  # latin-1, invalid UTF-8
        self.put("latin.txt", data)
        self.commit()
        before = snapshot(self.root)
        r = self.rep("--apply", *PAIR)
        self.assertEqual(r.returncode, 0)
        self.assertEqual(snapshot(self.root), before)

    def test_utf8_non_ascii_content_survives_rewrite(self):
        self.put("u.txt", f"caf\u00e9 {FROM} \u00f1\n")
        self.commit()
        self.rep("--apply", *PAIR)
        self.assertEqual(self.text("u.txt"), f"caf\u00e9 {TO} \u00f1\n")

    def test_symlinked_file_is_not_written_through_outside_root(self):
        target = self.outside / "target.txt"
        target.write_text(f"{FROM}\n", encoding="utf-8")
        link = self.root / "link.txt"
        link.symlink_to(target)
        self.put("a.txt", f"{FROM}\n")
        self.commit()
        r = self.rep("--apply", *PAIR)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(link.is_symlink())
        self.assertEqual(link.resolve(), target.resolve())
        self.assertEqual(target.read_text(), f"{FROM}\n")
        self.assertEqual(self.text("a.txt"), f"{TO}\n")

    def test_symlinked_directory_is_not_followed_outside_root(self):
        (self.outside / "x.txt").write_text(f"{FROM}\n", encoding="utf-8")
        (self.root / "link").symlink_to(self.outside, target_is_directory=True)
        self.put("a.txt", f"{FROM}\n")
        self.commit()
        self.rep("--apply", *PAIR)
        self.assertEqual((self.outside / "x.txt").read_text(), f"{FROM}\n")
        self.assertEqual(self.text("a.txt"), f"{TO}\n")


class TestErrors(ReplaceWordsCase):
    def test_no_pairs_and_no_config_exits_1_with_message_and_no_changes(self):
        self.put("a.txt", f"{FROM}\n")
        self.commit()
        before = snapshot(self.root)
        r = self.rep("--apply")
        self.assertEqual(r.returncode, 1)
        self.assertIn("No replacement pairs configured", r.stderr)
        self.assertEqual(snapshot(self.root), before)

    def test_malformed_config_exits_nonzero_and_touches_nothing(self):
        self.put("scripts/search-words.json", "{not json")
        self.put("a.txt", f"{FROM}\n")
        self.commit()
        before = snapshot(self.root)
        r = self.rep("--apply", *PAIR)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("is not valid JSON", r.stderr)
        self.assertEqual(snapshot(self.root), before)

    def test_replace_without_equals_is_an_error(self):
        self.put("a.txt", f"{FROM}\n")
        self.commit()
        before = snapshot(self.root)
        r = self.rep("--apply", "--replace", FROM)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("--replace expects FROM=TO", r.stderr)
        self.assertEqual(snapshot(self.root), before)

    def test_dirty_repo_refuses_apply_unless_forced(self):
        self.put("a.txt", f"{FROM}\n")
        self.commit()
        self.put("other.txt", "uncommitted\n")  # untracked file makes the repo dirty
        r = self.rep("--apply", *PAIR)
        self.assertEqual(r.returncode, 1)
        self.assertIn("refusing to --apply", r.stderr)
        self.assertEqual(self.text("a.txt"), f"{FROM}\n")
        r = self.rep("--apply", "--force", *PAIR)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.text("a.txt"), f"{TO}\n")


class TestInvariants(ReplaceWordsCase):
    def test_apply_twice_is_idempotent(self):
        self.put("a.txt", f"{FROM}\n")
        self.commit()
        self.assertEqual(self.rep("--apply", *PAIR).returncode, 0)
        s.git(self.root, "commit", "-qam", "applied")
        after_first = snapshot(self.root)
        r = self.rep("--apply", *PAIR)
        self.assertEqual(r.returncode, 0)
        self.assertIn("0 replacement(s) across 0 file(s)", r.stdout)
        self.assertEqual(snapshot(self.root), after_first)

    def test_summary_counts_match_changes(self):
        self.put("a.txt", f"{FROM}\n{FROM.upper()}\nclean\n")
        self.put("sub/b.txt", f"{FROM} {FROM}\n")  # two hits on one line count once
        self.put("c.txt", "clean\n")
        self.commit()
        r = self.rep("--apply", *PAIR)
        self.assertIn("3 replacement(s) across 2 file(s)", r.stdout)
        self.assertIn("Applied: wrote 2 file(s).", r.stdout)
        self.assertEqual(self.text("sub/b.txt"), f"{TO} {TO}\n")
        self.assertEqual(self.text("c.txt"), "clean\n")

    def test_nothing_outside_the_root_is_written(self):
        (self.outside / "x.txt").write_text(f"{FROM}\n", encoding="utf-8")
        self.put("a.txt", f"{FROM}\n")
        self.commit()
        before = snapshot(self.outside)
        self.rep("--apply", "--force", *PAIR)
        self.assertEqual(snapshot(self.outside), before)
        self.assertEqual(sorted(p.name for p in self.base.iterdir() if p.name != "root"), ["outside"])


if __name__ == "__main__":
    unittest.main()
