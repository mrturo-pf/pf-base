"""recorder_guard.py: Edit only, only record-metadata lines under improvements/records/, ask in default mode."""
import io
import json
import sys
import tempfile
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HOOKS))

import recorder_guard as g  # noqa: E402

OLD = "Title\nSuperseded-by: none\nBody\n"
_TMP = tempfile.TemporaryDirectory()  # the guard reads the real file, so the tests use a throwaway workspace
ROOT = str(Path(_TMP.name).resolve())
FILE = f"{ROOT}/improvements/records/IMP-001/recommendation.md"
Path(FILE).parent.mkdir(parents=True)
Path(FILE).write_text(OLD)


def ev(new, old=OLD, path=FILE, tool="Edit", mode="default", **extra):
    return g.evaluate(tool, {"file_path": path, "old_string": old, "new_string": new, **extra}, ROOT, mode)


def test_empty_approved_placeholder_can_be_filled_but_not_written():
    assert edit("Approved:", "Approved: 2026-12-28 by owner", "Title\nApproved:\nBody\n")[0] == "ask"
    assert edit("Approved: x", "Approved:", "Title\nApproved: x\nBody\n")[0] == "deny"  # an empty line is never added


def test_approved_line_asks_with_the_exact_lines():
    verdict, reason = ev("Title\nApproved: 2026-12-28 by owner (conversation)\nSuperseded-by: none\nBody\n")
    assert verdict == "ask" and "Approved: 2026-12-28 by owner (conversation)" in reason


@pytest.mark.parametrize("line", ["Product-review: approved (role, 2026-12-28)", "**Tech-review:** approved with conditions", "**Approved:** 2026-10-04 by Arturo (conversation)"])
def test_other_kinds_ask(line):
    assert ev(f"Title\n{line}\nSuperseded-by: none\nBody\n")[0] == "ask"


@pytest.mark.parametrize("new", [
    "Title\nSuperseded-by: none\nBody\nA new paragraph\n",         # not a record line
    "Title\nApproved: x @someone\nSuperseded-by: none\nBody\n",     # @
    "Title\nApproved:\nSuperseded-by: none\nBody\n",                # empty text
    "Title\nApproved: " + "x" * 400 + "\nSuperseded-by: none\nBody\n",
    "Title\nApproved: ok\nSuperseded-by: none\nBody changed\n",     # record line plus other change
    OLD,                                                             # no change
])
def test_other_changes_deny(new):
    assert ev(new)[0] == "deny"


def test_deleting_a_non_record_line_denies():
    assert ev("Title\nSuperseded-by: none\n")[0] == "deny"


@pytest.mark.parametrize("path", [f"{ROOT}/improvements/index.md", f"{ROOT}/modules/pf-db/README.md", f"{ROOT}/improvements/records/x.txt", f"{ROOT}/improvements/records/../index.md", "/etc/passwd"])
def test_paths_outside_records_deny(path):
    assert ev("Title\nApproved: ok\nSuperseded-by: none\nBody\n", path=path)[0] == "deny"


def test_write_and_replace_all_deny():
    assert ev("Approved: ok\n", tool="Write")[0] == "deny"
    assert ev("Title\nApproved: ok\nSuperseded-by: none\nBody\n", replace_all=True)[0] == "deny"


@pytest.mark.parametrize("mode", ["auto", "acceptEdits", "plan", "bypassPermissions", "", None])
def test_only_default_mode(mode):
    assert ev("Title\nApproved: ok\nSuperseded-by: none\nBody\n", mode=mode)[0] == "deny"


def test_main_prints_ask_and_blocks_on_garbage(monkeypatch, capsys):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", ROOT)
    payload = {"tool_name": "Edit", "permission_mode": "default",
               "tool_input": {"file_path": FILE, "old_string": OLD, "new_string": "Title\nApproved: ok\nSuperseded-by: none\nBody\n"}}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    assert g.guarded_main() == 0
    assert json.loads(capsys.readouterr().out)["hookSpecificOutput"]["permissionDecision"] == "ask"
    monkeypatch.setattr(sys, "stdin", io.StringIO("not json"))
    assert g.guarded_main() == 2


def edit(old, new, text=None):
    """Run the guard against FILE holding `text` (default OLD)."""
    Path(FILE).write_bytes((OLD if text is None else text).encode())
    try:
        return g.evaluate("Edit", {"file_path": FILE, "old_string": old, "new_string": new}, ROOT, "default")
    finally:
        Path(FILE).write_text(OLD)


def test_fragment_inside_a_line_is_judged_on_the_whole_line():
    # the fragment "ok" alone is not a record line, but it extends a record line: whole resulting line is checked
    assert edit("none", "none; ok", "Superseded-by: none\n")[0] == "ask"
    assert edit("none", "none @x", "Superseded-by: none\n")[0] == "deny"
    # a fragment in the middle of a non-record line (matching text mid-line) is refused
    assert edit("Approved: a", "Approved: b", "- note Approved: a\n")[0] == "deny"


@pytest.mark.parametrize("sep", ["\r", "\u2028", "\u2029", "\x85", "\x0b"])
def test_hidden_line_separators_deny(sep):
    assert edit("none", f"none{sep}Body injected", "Superseded-by: none\n")[0] == "deny"


def test_crlf_record_line_is_accepted():
    assert edit("none", "approved", "Superseded-by: none\r\nBody\r\n")[0] == "ask"


def test_two_lines_in_one_edit_are_both_checked():
    ok = "Approved: a\nProduct-review: b\n"
    assert edit("Superseded-by: none\n", ok)[0] == "ask"
    assert edit("Superseded-by: none\n", "Approved: a\nfree text\n")[0] == "deny"


def test_empty_or_ambiguous_old_string_denies(tmp_path):
    assert edit("", "Approved: a\n")[0] == "deny"
    assert edit("x", "Approved: a\n", "x\nx\n")[0] == "deny"  # not unique
    assert edit("zzz", "Approved: a\n")[0] == "deny"  # absent


def test_missing_file_denies_even_with_empty_old_string():
    missing = f"{ROOT}/improvements/records/IMP-404/new.md"
    verdict, _ = g.evaluate("Edit", {"file_path": missing, "old_string": "", "new_string": "Approved: a\n"}, ROOT, "default")
    assert verdict == "deny" and not Path(missing).exists()


# --- hardening (IMP-062 Amendment 2 review) ---
def test_the_300_limit_counts_the_whole_line_including_the_prefix():
    for prefix in ("Approved: ", "**Approved:** "):
        fits = prefix + "x" * (300 - len(prefix))
        assert len(fits) == 300 and edit("Superseded-by: none", fits, "Superseded-by: none\n")[0] == "ask", prefix
        assert edit("Superseded-by: none", fits + "x", "Superseded-by: none\n")[0] == "deny", prefix


@pytest.mark.parametrize("text", ["<!--", "a <b> c", "see [x](http://e.com)", "x](y"])
def test_markup_and_links_deny(text):
    assert edit("none", f"Approved: {text}", "Superseded-by: none\n")[0] == "deny"


def test_at_most_four_changed_lines():
    three = "Approved: a\nProduct-review: b\nTech-review: c\n"
    assert edit("Superseded-by: none\n", three)[0] == "ask"  # 3 added + 1 removed = 4
    assert edit("Superseded-by: none\n", three + "Approved: d\n")[0] == "deny"  # 5


def test_relative_file_path_denies():
    verdict, reason = ev("Title\nApproved: ok\nSuperseded-by: none\nBody\n", path="improvements/records/IMP-001/recommendation.md")
    assert verdict == "deny" and "absolute" in reason


def test_symlinks_leaving_records_deny(tmp_path):
    outside = Path(ROOT) / "improvements" / "index.md"
    outside.write_text("Superseded-by: none\n")
    link = Path(ROOT) / "improvements/records/IMP-001/link.md"
    link.symlink_to(outside)
    try:
        assert ev("Approved: ok\n", old="Superseded-by: none\n", path=str(link))[0] == "deny"
        folder = Path(ROOT) / "improvements/records/IMP-001/dir"
        folder.symlink_to(Path(ROOT) / "improvements")
        assert ev("Approved: ok\n", old="Superseded-by: none\n", path=f"{folder}/index.md")[0] == "deny"
    finally:
        link.unlink()
        (Path(ROOT) / "improvements/records/IMP-001/dir").unlink(missing_ok=True)
        outside.unlink()


def test_large_inputs_deny_before_the_diff(monkeypatch):
    big = "x" * (g.MAX_INPUT + 1)
    monkeypatch.setattr(g.difflib, "SequenceMatcher", lambda *a, **k: pytest.fail("diff reached"))
    assert ev("Approved: a\n", old=big)[0] == "deny"
    assert ev(big)[0] == "deny"
    monkeypatch.setattr(g, "MAX_FILE", 5)
    assert ev("Title\nApproved: ok\nSuperseded-by: none\nBody\n")[0] == "deny"  # file larger than the cap


def test_the_adapter_pins_tools_and_the_edit_hook():
    """Fail-closed drift probe: tools are exactly Read, Glob, Grep, Edit and a PreToolUse `Edit` hook runs recorder_guard.py."""
    import re
    text = (HOOKS.parent / "agents" / "pf-agt-recorder.md").read_text()
    front = re.match(r"---\n(.*?)\n---", text, re.S).group(1)
    tools = [t.strip() for t in re.search(r"^tools:\s*(.*)$", front, re.M).group(1).split(",")]
    assert tools == ["Read", "Glob", "Grep", "Edit"]  # no Write, MultiEdit, NotebookEdit or Bash
    hook = re.search(r'PreToolUse:\s*\n\s*- matcher: "([^"]*)"\s*\n\s*hooks:\s*\n\s*- type: command\s*\n\s*command: (.*)', front)
    assert hook and hook.group(1) == "Edit" and "recorder_guard.py" in hook.group(2)  # matcher exactly Edit: tools has no other write tool


@pytest.mark.parametrize("char", ["\u200b", "\u200e", "\u202e", "\u2066", "\ufeff"])
def test_invisible_format_characters_deny(char):
    assert edit("Approved: a", f"Approved: a{char}", "Title\nApproved: a\nBody\n")[0] == "deny"
    assert edit("Approved:", f"Approved: {char}", "Title\nApproved:\nBody\n")[0] == "deny"


def test_a_huge_record_of_identical_lines_is_diffed_locally():
    import time
    text = "Title\nApproved:\n" + "x\n" * 400_000  # about 800 kB, inside the file cap
    start = time.monotonic()
    verdict, _ = edit("Title\nApproved:\n", "Title\nApproved: ok\n", text)
    assert verdict == "ask" and time.monotonic() - start < 2
    assert edit("x\nx\nx\n", "x\nApproved: no\nx\n", text)[0] == "deny"  # not unique, never reaches the diff


@pytest.mark.parametrize("char", ["\u3164", "\uffa0", "\u2800", "\u115f", "\u17b4"])
def test_blank_looking_values_deny(char):
    assert edit("Approved:", f"Approved: {char}", "Title\nApproved:\nBody\n")[0] == "deny"
