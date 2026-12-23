"""Shared helpers for the IMP-064 contract tests (stdlib only, no network).

Every secret-looking value is built at runtime from fragments so that no source line
here matches a detector pattern (the self-scan test relies on this).
"""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

QUALITY_DIR = Path(__file__).resolve().parent.parent
DETECTOR = QUALITY_DIR / "detect-secrets.py"
LOCKCHECK = QUALITY_DIR / "check-lockfiles.py"

GIT_ENV = {
    **os.environ,
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_SYSTEM": os.devnull,
    "GIT_AUTHOR_NAME": "Test",
    "GIT_AUTHOR_EMAIL": "test@example.invalid",
    "GIT_COMMITTER_NAME": "Test",
    "GIT_COMMITTER_EMAIL": "test@example.invalid",
}
for _k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
    GIT_ENV.pop(_k, None)


def _join(*parts: str) -> str:
    return "".join(parts)


# Synthetic values: no 8-character window of any of them appears in a fixture path,
# a rule id or a tool name used by these tests.
AWS_VALUE = _join("AK", "IA", "7QZXWVBN3MLK5JHG")
GITHUB_VALUE = _join("gh", "p_", "q8Zx3WvB7nMl5KjH2gFd9SaP4oIu6YtR1eWc")
GOOGLE_VALUE = _join("AI", "za", "Xq7Lm2Vb9Nc4Zk8Jh3Gf6Ds1Pa5Oi0UyTrE")
GENERIC_NAME = _join("pass", "word")
GENERIC_VALUE = _join("v7Kq2Zm9", "Xt4Rb8Wn3Lp")
KEY_BEGIN = _join("-----BEG", "IN RSA PRIV", "ATE KEY-----")
KEY_END = _join("-----EN", "D RSA PRIV", "ATE KEY-----")
KEY_BODY = _join("Zr4Tq9Wk", "2Xv7Bn5M", "c8LjYh3F")

# rule id -> (file content line builder, the planted value)
RULE_LINES = {
    "aws-access-key": (lambda: f"key_id: {AWS_VALUE}", AWS_VALUE),
    "github-token": (lambda: f"auth: {GITHUB_VALUE}", GITHUB_VALUE),
    "google-api-key": (lambda: f"maps: {GOOGLE_VALUE}", GOOGLE_VALUE),
    "generic-secret-assignment": (
        lambda: f'{GENERIC_NAME} = "{GENERIC_VALUE}"',
        GENERIC_VALUE,
    ),
}


def windows(value: str, size: int = 8):
    return [value[i : i + size] for i in range(len(value) - size + 1)]


def git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, env=GIT_ENV, check=True, capture_output=True)


def init_repo(root: Path) -> None:
    git(root, "init", "-q")


def write(root: Path, rel: str, content: str | bytes) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")
    return path


@contextlib.contextmanager
def fixture_repo(files: dict | None = None, untracked: dict | None = None):
    """A temp git repo: `files` are tracked (git add), `untracked` are left alone.

    A .gitignore entry in `files` makes the matching untracked files git-ignored.
    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "repo"
        root.mkdir()
        init_repo(root)
        for rel, content in (files or {}).items():
            write(root, rel, content)
        for rel, content in (untracked or {}).items():
            write(root, rel, content)
        if files:
            git(root, "add", "--", *files)
        try:
            yield root
        finally:
            # let TemporaryDirectory remove files a test made unreadable
            for p in root.rglob("*"):
                if not p.is_symlink():
                    with contextlib.suppress(OSError):
                        p.chmod(0o700 if p.is_dir() else 0o600)


def run(script: Path, args: list[str], cwd: Path | None = None, timeout: int = 60):
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=cwd,
        env=GIT_ENV,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def symlink_tracked(root: Path, rel: str, target: Path) -> None:
    """Track `rel` as a symlink to `target` (a file outside the repo)."""
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    os.symlink(target, root / rel)
    git(root, "add", "--", rel)


def parse(result) -> dict:
    return json.loads(result.stdout)
