#!/usr/bin/env python3
"""Cloud Scheduler operator wrapper for the pf-agt-cloud-operator agent (IMP-055, slice 1a).

Usage: python3 -I pf_cloud_operate.py <pause|resume|run> <job alias>. Nothing else runs: no other verb, no
flag, no job name and no location from the caller. The alias maps to one exact (job name, location) pair held
in a private file OUTSIDE the repository (the repository is public: no project, job or account identifier is
kept here). It runs one `gcloud scheduler jobs <verb>` call as the dedicated service account, impersonated
with the owner's own credential (no key file, no copy of any credential).

It fails closed: a missing or foreign configuration, a wrong file mode, an account that does not match the
hash pinned below, a changed wrapper file, a corrupt state file, or a `run` inside the minimum interval stops
it. It never retries and never prints raw gcloud output (the result is one fixed line).

Deliberate reductions against the plan wording (recorded for the owner): no fixed interpreter (CLOUDSDK_PYTHON is not set:
the SDK uses its bundled one) and no separate effective-account probe (the pinned account is passed in argv on every call).

Known limits (security review, 2026-12-21): the integrity pin is checked by this same file, so it catches an accidental or
branch-switch change, not a deliberate edit that also removes the check; the control for that is review plus the
GUARD_FILES coverage. The per-operation confirmation lives in the hook, so a same-user process that imports this module
by another route (for example `python3 -c`) skips it and meets only the alias list, the interval and the account pin.

IAM, not this file, is the boundary: the service account holds only pause, enable and run on Scheduler jobs.
This file narrows that project-wide grant to the owner-approved jobs (decision D21-5). It is a guard against
accidents and prompt injection in a subagent, not a sandbox: same OS user as the owner.
"""
from __future__ import annotations

import configparser
import fcntl
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

CONFIG_DIR = Path.home() / ".config" / "pf-agent-operator"
JOBS_FILE = "jobs.json"            # {"project": ..., "gcloud": "/abs/gcloud", "jobs": {alias: {"name": ..., "location": ...}}}
STATE_FILE = "state.json"          # {alias: last RunJob attempt, epoch seconds}
LOCK_FILE = "lock"
LOG_FILE = "invocations.log"       # append-only local record of every attempt
INTEGRITY_FILE = "wrapper.sha256"  # sha256 of this file, written by the owner after each reviewed change
GCLOUD_CONFIG_NAME = "pf-operator"  # named gcloud configuration in the DEFAULT configuration directory
# sha256 of the impersonated service account email. The owner sets it once (see the plan, step 5). Empty = refuse.
ACCOUNT_SHA256 = "1a199e70216f651331448b3da1f1a149e9bde5b351fcb61dfe450414d2425ec9"
MIN_RUN_INTERVAL = 300             # seconds between two `run` attempts of the same alias (D20-9)
CALL_TIMEOUT = 60
VERBS = {"pause": "pause", "resume": "resume", "run": "run"}
ALIAS = re.compile(r"^[a-z][a-z0-9-]{0,30}$")
JOB_NAME = re.compile(r"^pf-[a-z0-9-]{1,58}$")  # the external runner job does not start with pf-
LOCATION = re.compile(r"^[a-z]+-[a-z]+[0-9]$")
PROJECT = re.compile(r"^[a-z][a-z0-9-]{4,28}[a-z0-9]$")
# gcloud configuration properties the wrapper accepts; any other key is refused (proxy, endpoint overrides, ...).
CONFIG_ALLOWED = {"core": {"account", "project"}, "auth": {"impersonate_service_account"}}


class Refused(Exception):
    """A request or state the wrapper will not run."""


def _private(path: Path, directory: bool = False) -> None:
    info = path.stat()
    wanted = 0o700 if directory else 0o600
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != wanted:
        raise Refused(f"{path.name} must be owned by the user with mode {oct(wanted)[2:]}")


def check_integrity() -> None:
    try:
        pinned = (CONFIG_DIR / INTEGRITY_FILE).read_text().strip()
    except FileNotFoundError:
        raise Refused("integrity file missing; the owner must pin this wrapper") from None
    actual = hashlib.sha256(Path(__file__).resolve().read_bytes()).hexdigest()
    if pinned != actual:
        raise Refused("the wrapper file changed since the owner pinned it")


def load_config() -> dict:
    if not CONFIG_DIR.is_dir() or CONFIG_DIR.is_symlink():
        raise Refused("configuration directory missing; the owner must create it")
    _private(CONFIG_DIR, directory=True)
    path = CONFIG_DIR / JOBS_FILE
    try:
        _private(path)
        data = json.loads(path.read_text())
    except FileNotFoundError:
        raise Refused("jobs file missing in the configuration directory") from None
    except (ValueError, OSError):
        raise Refused("jobs file unreadable") from None
    if not isinstance(data, dict) or not isinstance(data.get("jobs"), dict) or not data["jobs"]:
        raise Refused("jobs file malformed")
    project, gcloud = data.get("project"), data.get("gcloud")
    if not isinstance(project, str) or not PROJECT.match(project):
        raise Refused("jobs file: invalid project")
    if not isinstance(gcloud, str) or not os.path.isabs(gcloud) or not os.access(gcloud, os.X_OK):
        raise Refused("jobs file: gcloud must be an absolute, executable path")
    ginfo = os.stat(gcloud)
    if ginfo.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        raise Refused("gcloud must not be writable by group or others")
    pairs = [(p.get("name"), p.get("location")) for p in data["jobs"].values() if isinstance(p, dict)]
    if len(set(pairs)) != len(pairs):
        raise Refused("jobs file: two aliases name the same job")
    for alias, pair in data["jobs"].items():
        if not (ALIAS.match(alias) and isinstance(pair, dict) and set(pair) == {"name", "location"}
                and isinstance(pair["name"], str) and JOB_NAME.match(pair["name"])
                and isinstance(pair["location"], str) and LOCATION.match(pair["location"])):
            raise Refused("jobs file: invalid entry")
    return data


def describe(alias: str) -> tuple[str, str]:
    """(job name, location) of an alias, for the confirmation prompt of the hook."""
    jobs = load_config()["jobs"]
    if alias not in jobs:
        raise Refused("alias not in the fixed list")
    return jobs[alias]["name"], jobs[alias]["location"]


def pinned_account(project: str) -> str:
    """The impersonated service account from the named configuration, after the property allowlist and the hash pin."""
    if not re.fullmatch(r"[0-9a-f]{64}", ACCOUNT_SHA256):
        raise Refused("account hash not pinned in the wrapper; the owner must set ACCOUNT_SHA256")
    cfg = Path.home() / ".config" / "gcloud" / "configurations" / f"config_{GCLOUD_CONFIG_NAME}"
    if not cfg.is_file() or cfg.is_symlink():
        raise Refused("named gcloud configuration missing")
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read(cfg)
    except (configparser.Error, ValueError, OSError):
        raise Refused("named gcloud configuration unreadable") from None
    for section in parser.sections():
        extra = set(parser[section]) - CONFIG_ALLOWED.get(section, set())
        if section not in CONFIG_ALLOWED or extra:
            raise Refused("named gcloud configuration holds a property the wrapper does not allow")
    account = parser.get("auth", "impersonate_service_account", fallback="")
    if hashlib.sha256(account.encode()).hexdigest() != ACCOUNT_SHA256 or not account.endswith(f"@{project}.iam.gserviceaccount.com"):
        raise Refused("impersonated account does not match the pinned hash")
    if parser.get("core", "project", fallback=project) != project:
        raise Refused("named gcloud configuration project differs from the jobs file")
    return account


def parse(argv: list[str]) -> tuple[str, str]:
    if len(argv) != 2 or argv[0] not in VERBS:
        raise Refused(f"usage: <{'|'.join(VERBS)}> <job alias>; nothing else is accepted")
    if not ALIAS.match(argv[1]):
        raise Refused("invalid job alias")
    return argv[0], argv[1]


def build_command(verb: str, job: dict, project: str, gcloud: str, account: str) -> list[str]:
    return [gcloud, "scheduler", "jobs", VERBS[verb], job["name"], f"--location={job['location']}",
            f"--project={project}", f"--impersonate-service-account={account}", "--quiet", "--format=none"]


def clean_env() -> dict[str, str]:
    return {
        "PATH": "/usr/bin:/bin",
        "HOME": str(Path.home()),
        "CLOUDSDK_ACTIVE_CONFIG_NAME": GCLOUD_CONFIG_NAME,
        "CLOUDSDK_CORE_DISABLE_PROMPTS": "1",
        "CLOUDSDK_CORE_DISABLE_USAGE_REPORTING": "true",
    }


def log(verb: str, alias: str, outcome: str) -> None:
    fd = os.open(CONFIG_DIR / LOG_FILE, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, f"{datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')} {verb} {alias} {outcome}\n".encode())
    finally:
        os.close(fd)


def record_attempt(alias: str, now: float) -> None:
    """Under the lock: refuse inside the minimum interval, then write the attempt BEFORE the call (corrupt = refuse)."""
    path = CONFIG_DIR / STATE_FILE
    state: dict = {}
    if path.exists():
        _private(path)
        try:
            state = json.loads(path.read_text())
        except ValueError:
            raise Refused("state file corrupt; the owner must reset it") from None
        if not isinstance(state, dict) or any(
            isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or v in (float("inf"), float("-inf"))
            for v in state.values()
        ):
            raise Refused("state file corrupt; the owner must reset it")
    last = state.get(alias)
    if last is not None and now - last < MIN_RUN_INTERVAL:
        raise Refused(f"run refused: the minimum interval of {MIN_RUN_INTERVAL // 60} minutes has not passed")
    state[alias] = now
    tmp = CONFIG_DIR / (STATE_FILE + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, json.dumps(state).encode())
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, path)


def main(argv: list[str]) -> int:
    verb = alias = "?"
    try:
        verb, alias = parse(argv)
        check_integrity()
        config = load_config()
        if alias not in config["jobs"]:
            raise Refused("alias not in the fixed list")
        account = pinned_account(config["project"])
        job = config["jobs"][alias]
        lock = os.open(CONFIG_DIR / LOCK_FILE, os.O_WRONLY | os.O_CREAT, 0o600)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refused("another operation is running") from None
        try:
            if verb == "run":
                record_attempt(alias, time.time())
            cmd = build_command(verb, job, config["project"], config["gcloud"], account)
            try:
                result = subprocess.run(cmd, env=clean_env(), capture_output=True, text=True, timeout=CALL_TIMEOUT)
            except subprocess.TimeoutExpired:
                log(verb, alias, "timeout")
                note = "; a run already counts as an attempt" if verb == "run" else ""
                print(f"pf_cloud_operate: {verb} {alias}: outcome unknown (timeout; do not repeat{note})", file=sys.stderr)
                return 1
        finally:
            os.close(lock)
    except OSError:
        try:
            log(verb, alias, "oserror")
        except OSError:
            pass
        print(f"pf_cloud_operate: {verb} {alias}: outcome unknown (local file or process error; do not repeat; stop and report)", file=sys.stderr)
        return 1
    except Refused as exc:
        try:
            if CONFIG_DIR.is_dir() and verb != "?":
                log(verb, alias, "refused")
        except OSError:
            pass
        print(f"pf_cloud_operate: refused: {exc}", file=sys.stderr)
        return 2
    if result.returncode != 0:
        denied = re.search(r"\b(401|403|UNAUTHENTICATED|PERMISSION_DENIED|expired|invalid_grant)\b", result.stderr)
        log(verb, alias, "denied" if denied else "failed")
        print(f"pf_cloud_operate: {verb} {alias}: {'denied or credential problem' if denied else 'gcloud failed'}; stop and report (no retry)", file=sys.stderr)
        return 1
    log(verb, alias, "ok")
    print(f"ok: {verb} {alias}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
