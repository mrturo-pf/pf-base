#!/usr/bin/env python3
"""Read-only GCP wrapper for the pf-agt-cloud-auditor agent (IMP-053).

Usage: python3 -I pf_cloud_read.py <verb> [args]. Only the verbs in VERBS and the fixed
queries in NEON_QUERIES run; every other word is refused. It starts gcloud from a clean environment, pinned to a dedicated
configuration directory and a short-lived access token that the owner mints, and prints a
projection of the JSON result (fixed fields, ids hashed or removed), never the raw output.
It fails closed: a missing, stale, wrong-mode or foreign token, or any stored credential in
the dedicated directory, stops it; there is no fallback to another credential.

IAM and the database grants, not this file, are the boundary: the GCP account holds read
permissions only, and the Neon role pf_agent_read can SELECT only the four rate tables and
alembic_version (pf-db docs/agent-read-role.md). The Neon verbs run one fixed read-only
query each, with the role's own pgpass file, never a query the agent wrote.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

CONFIG_DIR = Path(os.environ.get("PF_CLOUD_READ_DIR") or Path.home() / ".config" / "pf-agent-gcloud")
TOKEN_FILE = "token"
MAX_TOKEN_AGE = 55 * 60
NAME = re.compile(r"^[a-z][a-z0-9-]{0,62}$")
REGIONS = {"us-central1", "us-east1", "us-east4", "us-west1", "southamerica-east1", "southamerica-west1", "global"}
FRESHNESS = re.compile(r"^([1-9][0-9]?)([mhd])$")
SEVERITIES = {"DEFAULT", "INFO", "NOTICE", "WARNING", "ERROR", "CRITICAL"}
VIEWS = {"pf": "pf-agent-read", "sched": "pf-agent-read-sched", "runner": "pf-agent-read-runner"}
STORED_CREDENTIALS = ("credentials.db", "access_tokens.db", "legacy_credentials", "application_default_credentials.json")
# verb -> (gcloud words, positional kind, flags it accepts)
VERBS = {
    "run-services-list": (["run", "services", "list"], None, {"--region"}),
    "run-services-describe": (["run", "services", "describe"], "name", {"--region"}),
    "run-services-get-iam-policy": (["run", "services", "get-iam-policy"], "name", {"--region"}),
    "run-jobs-list": (["run", "jobs", "list"], None, {"--region"}),
    "run-jobs-describe": (["run", "jobs", "describe"], "name", {"--region"}),
    "scheduler-jobs-list": (["scheduler", "jobs", "list"], None, {"--location"}),
    "scheduler-jobs-describe": (["scheduler", "jobs", "describe"], "name", {"--location"}),
    "projects-get-iam-policy": (["projects", "get-iam-policy"], "project", set()),
    "service-accounts-list": (["iam", "service-accounts", "list"], None, set()),
    "service-accounts-get-iam-policy": (["iam", "service-accounts", "get-iam-policy"], "name", set()),
    "logs-read": (["logging", "read"], "view", {"--service", "--job", "--freshness", "--limit", "--severity"}),
}


NEON_DIR = Path(os.environ.get("PF_NEON_READ_DIR") or Path.home() / ".config" / "pf-agent-neon")
NEON_ROLE = "pf_agent_read"
PRIVILEGE_SQL = (
    "SELECT c.relname, has_table_privilege(current_user, c.oid, 'SELECT'), "
    "has_table_privilege(current_user, c.oid, 'INSERT'), has_table_privilege(current_user, c.oid, 'UPDATE'), "
    "has_table_privilege(current_user, c.oid, 'DELETE') FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
    "WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p', 'v', 'm') ORDER BY c.relname"
)
REFERENCE_TABLES = ("REF_RATE_UNIT", "REF_RATE_VALUE", "REF_ECON_INDEX", "REF_TAX_BRCKT")
# verb -> (column names, fixed SQL). No argument is ever placed in the SQL.
NEON_QUERIES = {
    "neon-table-counts": (["table", "approx_rows"], "SELECT relname, n_live_tup FROM pg_stat_user_tables ORDER BY relname"),
    "neon-migration-version": (["version"], "SELECT version_num FROM alembic_version"),
    "neon-privilege-check": (["relation", "select", "insert", "update", "delete"], PRIVILEGE_SQL),
    "neon-reference-counts": (
        ["table", "rows"],
        " UNION ALL ".join(f"SELECT '{t}', count(*) FROM \"{t}\"" for t in REFERENCE_TABLES),
    ),
    "neon-role": (
        ["role", "superuser", "createdb", "createrole", "bypassrls", "connection_limit"],
        "SELECT rolname, rolsuper, rolcreatedb, rolcreaterole, rolbypassrls, rolconnlimit FROM pg_roles WHERE rolname = current_user",
    ),
}


class Refused(Exception):
    """A request or state the wrapper will not run."""


def check_directory(now: float | None = None) -> Path:
    now = time.time() if now is None else now
    if not CONFIG_DIR.is_dir():
        raise Refused(f"dedicated directory missing: {CONFIG_DIR}; the owner must mint a token")
    for name in STORED_CREDENTIALS:
        if (CONFIG_DIR / name).exists():
            raise Refused(f"stored credential found in the dedicated directory: {name}; remove it")
    token = CONFIG_DIR / TOKEN_FILE
    try:
        info = token.stat()
    except FileNotFoundError:
        raise Refused("token missing; the owner must mint one") from None
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600:
        raise Refused("token must be owned by the user with mode 0600")
    if now - info.st_mtime > MAX_TOKEN_AGE:
        raise Refused("token expired; the owner must mint a new one")
    return token


def read_setting(name: str, required: bool = True) -> str:
    path = CONFIG_DIR / name
    try:
        value = path.read_text().strip()
    except FileNotFoundError:
        if required:
            raise Refused(f"{name} file missing in the dedicated directory") from None
        return ""
    if required and not value:
        raise Refused(f"{name} file is empty")
    return value


def parse(argv: list[str]) -> tuple[str, str | None, dict[str, str]]:
    if argv and argv[0] in NEON_QUERIES:
        if len(argv) != 1:
            raise Refused(f"{argv[0]} takes no argument")
        return argv[0], None, {}
    if not argv or argv[0] not in VERBS:
        raise Refused(f"verb not allowed; allowed: {', '.join(sorted(list(VERBS) + list(NEON_QUERIES)))}")
    verb = argv[0]
    _, kind, flags = VERBS[verb]
    rest = argv[1:]
    positional = None
    if kind:
        if not rest or rest[0].startswith("-"):
            raise Refused(f"{verb} needs a {kind}")
        positional, rest = rest[0], rest[1:]
        if kind == "view":
            if positional not in VIEWS:
                raise Refused(f"view must be one of {sorted(VIEWS)}")
        elif kind == "project":
            if positional != "project":
                raise Refused("projects-get-iam-policy takes the word 'project'")
        elif not NAME.match(positional):
            raise Refused("invalid resource name")
    options: dict[str, str] = {}
    for word in rest:
        key, sep, value = word.partition("=")
        if not sep or key not in flags or key in options or not value:
            raise Refused(f"option not allowed or malformed: {key}")
        options[key] = value
    for key in ("--region", "--location"):
        if key in options and options[key] not in REGIONS:
            raise Refused(f"{key} must be one of the fixed list")
    for key in ("--service", "--job"):
        if key in options and not NAME.match(options[key]):
            raise Refused(f"{key} must be a plain resource name")
    if "--freshness" in options:
        m = FRESHNESS.match(options["--freshness"])
        if not m or (m.group(2) == "d" and int(m.group(1)) > 7) or (m.group(2) == "h" and int(m.group(1)) > 168):
            raise Refused("--freshness at most 7d, as Nm, Nh or Nd")
    if "--limit" in options and not (options["--limit"].isdigit() and 1 <= int(options["--limit"]) <= 200):
        raise Refused("--limit must be 1 to 200")
    if "--severity" in options and options["--severity"] not in SEVERITIES:
        raise Refused("invalid --severity")
    return verb, positional, options


def build_command(verb: str, positional: str | None, options: dict[str, str], project: str, gcloud: str) -> list[str]:
    words, kind, _ = VERBS[verb]
    cmd = [gcloud, *words]
    if verb == "logs-read":
        assert positional is not None
        parts = []
        if "--service" in options:
            parts.append(f'resource.labels.service_name="{options["--service"]}"')
        if "--job" in options:
            parts.append(f'resource.labels.job_id="{options["--job"]}"')
        if "--severity" in options:
            parts.append(f"severity>={options['--severity']}")
        cmd += [
            " AND ".join(parts) if parts else 'timestamp>"2000-01-01T00:00:00Z"',
            f"--resource-names=projects/{project}/locations/global/buckets/_Default/views/{VIEWS[positional]}",
            f"--limit={options.get('--limit', '50')}",
            f"--freshness={options.get('--freshness', '1d')}",
        ]
    elif verb == "service-accounts-get-iam-policy":
        cmd.append(f"{positional}@{project}.iam.gserviceaccount.com")
    elif verb == "projects-get-iam-policy":
        cmd.append(project)
    elif positional:
        cmd.append(positional)
    if verb.startswith(("run-", "scheduler-")):
        for key in ("--region", "--location"):
            if key in options:
                cmd.append(f"{key}={options[key]}")
        if verb.startswith("run-") and "--region" not in options:
            cmd.append("--region=us-central1")
    cmd += [f"--project={project}", "--format=json", "--quiet"]
    return cmd


def clean_env(token: Path, gcloud: str) -> dict[str, str]:
    return {
        "PATH": f"{Path(gcloud).parent}:/opt/homebrew/bin:/usr/bin:/bin",
        "HOME": str(CONFIG_DIR),
        "CLOUDSDK_CONFIG": str(CONFIG_DIR),
        "CLOUDSDK_AUTH_ACCESS_TOKEN_FILE": str(token),
        "CLOUDSDK_CORE_DISABLE_PROMPTS": "1",
        "CLOUDSDK_CORE_DISABLE_USAGE_REPORTING": "true",
    }


class Redactor:
    def __init__(self, project: str, number: str) -> None:
        self.ids = [x for x in (project, number) if x]

    def text(self, value: str) -> str:
        for i in self.ids:
            value = value.replace(i, "<project>")
        value = re.sub(r"[a-z0-9-]+\.[a-z0-9-]+\.run\.app|[a-z0-9-]+-[a-z0-9]+\.a\.run\.app", "<run-host>", value)
        return value

    def member(self, member: str) -> str:
        prefix, _, ident = member.partition(":")
        if prefix in ("allUsers", "allAuthenticatedUsers"):
            return prefix
        if prefix == "user":
            return "user:" + hashlib.sha256(ident.encode()).hexdigest()[:8]
        if prefix in ("serviceAccount", "deleted") and "@" in ident:
            return f"{prefix}:" + self.text(ident.split("@")[0])
        return self.text(member)

    def policy(self, data: dict) -> dict:
        roles = {}
        for b in data.get("bindings", []):
            roles[self.text(b["role"])] = [self.member(m) for m in b.get("members", [])] + (["(conditional)"] if "condition" in b else [])
        return {"roles": roles, "public": any(m in ("allUsers", "allAuthenticatedUsers") for b in data.get("bindings", []) for m in b.get("members", []))}


def short(name: str) -> str:
    return name.rsplit("/", 1)[-1]


def project_service(item: dict, r: Redactor, detail: bool) -> dict:
    meta, spec, status = item.get("metadata", {}), item.get("spec", {}), item.get("status", {})
    template = spec.get("template", {})
    ann = template.get("metadata", {}).get("annotations", {})
    out = {
        "name": meta.get("name"),
        "location": meta.get("labels", {}).get("cloud.googleapis.com/location"),
        "latestReadyRevision": status.get("latestReadyRevisionName"),
        "ready": next((c.get("status") for c in status.get("conditions", []) if c.get("type") == "Ready"), None),
        "ingress": meta.get("annotations", {}).get("run.googleapis.com/ingress"),
        "scaling": {k.rsplit("/", 1)[-1]: v for k, v in ann.items() if k.endswith("Scale")},
        "serviceAccount": r.member("serviceAccount:" + template.get("spec", {}).get("serviceAccountName", "")),
    }
    if detail:
        containers = template.get("spec", {}).get("containers", [])
        out["envNames"] = sorted({e.get("name") for c in containers for e in c.get("env", []) if e.get("name")})
        out["images"] = [r.text(short(c.get("image", ""))) for c in containers]
    return out


def project_job(item: dict, r: Redactor, detail: bool) -> dict:
    out = project_service(item, r, detail)
    out.pop("ingress", None)
    return out


def project_scheduler(item: dict, r: Redactor, detail: bool) -> dict:
    return {
        "name": short(item.get("name", "")),
        "schedule": item.get("schedule"),
        "timeZone": item.get("timeZone"),
        "state": item.get("state"),
        "lastAttemptTime": item.get("lastAttemptTime"),
        "statusCode": item.get("status", {}).get("code", 0),
    }


def project_log(entry: dict, r: Redactor) -> dict:
    http = entry.get("httpRequest", {})
    payload = entry.get("jsonPayload", {}) if isinstance(entry.get("jsonPayload"), dict) else {}
    labels = entry.get("resource", {}).get("labels", {})
    return {k: v for k, v in {
        "time": entry.get("timestamp"),
        "severity": entry.get("severity"),
        "service": labels.get("service_name") or labels.get("job_id"),
        "revision": labels.get("revision_name"),
        "log": short(entry.get("logName", "")).replace("%2F", "/"),
        "method": http.get("requestMethod"),
        "path": r.text(http.get("requestUrl", "").split("?")[0].split("://")[-1].partition("/")[2]) or None,
        "status": http.get("status"),
        "latency": http.get("latency"),
        "event": payload.get("event"),
        "request_id": payload.get("request_id"),
        "outcome": payload.get("outcome"),
        "reason": payload.get("reason"),
        "attempt": payload.get("@type", "").rsplit(".", 1)[-1] or None,
        "jobStatus": payload.get("status"),
    }.items() if v not in (None, "")}


def render(verb: str, raw: str, r: Redactor) -> object:
    data = json.loads(raw or "null")
    if verb.endswith("get-iam-policy"):
        return r.policy(data)
    if verb == "logs-read":
        return [project_log(e, r) for e in data]
    detail = verb.endswith("describe")
    items = [data] if detail else data
    if verb.startswith("run-services"):
        out = [project_service(i, r, detail) for i in items]
    elif verb.startswith("run-jobs"):
        out = [project_job(i, r, detail) for i in items]
    elif verb.startswith("scheduler"):
        out = [project_scheduler(i, r, detail) for i in items]
    else:  # service-accounts-list
        out = [{"account": r.member("serviceAccount:" + i.get("email", "")), "disabled": i.get("disabled", False)} for i in items]
    return out[0] if detail else out


def neon_connection(now: float | None = None) -> tuple[Path, dict[str, str]]:
    """The role's pgpass file and its connection fields, after the same fail-closed checks as the token."""
    if not NEON_DIR.is_dir():
        raise Refused(f"dedicated Neon directory missing: {NEON_DIR}; the owner must create the role")
    extra = [p.name for p in NEON_DIR.iterdir() if p.name != "pgpass"]
    if extra:
        raise Refused(f"unexpected file in the dedicated Neon directory: {extra[0]}")
    pgpass = NEON_DIR / "pgpass"
    try:
        info = pgpass.stat()
    except FileNotFoundError:
        raise Refused("pgpass file missing; the owner must run the role script") from None
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600:
        raise Refused("pgpass must be owned by the user with mode 0600")
    fields = re.split(r"(?<!\\):", pgpass.read_text().strip(), maxsplit=4)
    if len(fields) != 5 or fields[3] != NEON_ROLE:
        raise Refused(f"pgpass must hold exactly the {NEON_ROLE} role")
    host, port, database, user, _ = fields
    return pgpass, {"host": host, "port": port, "database": database, "user": user}


def run_neon(verb: str) -> int:
    pgpass, conn = neon_connection()
    columns, sql = NEON_QUERIES[verb]
    psql = shutil.which("psql", path=os.environ.get("PATH", "") + ":/opt/homebrew/bin:/usr/local/bin")
    if not psql:
        raise Refused("psql not found on PATH")
    env = {"PATH": f"{Path(psql).parent}:/usr/bin:/bin", "PGPASSFILE": str(pgpass), "PGCONNECT_TIMEOUT": "15", "PGSSLMODE": "require"}
    cmd = [psql, "-X", "-A", "-t", "-F", "\x1f", "-v", "ON_ERROR_STOP=1", "-h", conn["host"], "-p", conn["port"],
           "-U", conn["user"], "-d", conn["database"], "-c", sql]
    result = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        message = result.stderr
        for secret in (conn["host"], conn["database"]):
            message = message.replace(secret, "<redacted>")
        denied = re.search(r"password authentication|permission denied|no pg_hba", message)
        print("pf_cloud_read: " + ("Neon denied the role; the owner must check it" if denied else "psql failed")
              + " (no other credential is tried)", file=sys.stderr)
        return 1
    rows = [dict(zip(columns, line.split("\x1f"))) for line in result.stdout.splitlines() if line]
    print(json.dumps(rows, indent=2, sort_keys=True))
    return 0


def main(argv: list[str]) -> int:
    try:
        verb, positional, options = parse(argv)
        if verb in NEON_QUERIES:
            return run_neon(verb)
        token = check_directory()
        project = read_setting("project")
        gcloud = shutil.which("gcloud", path=os.environ.get("PATH", ""))
        if not gcloud:
            raise Refused("gcloud not found on PATH")
        cmd = build_command(verb, positional, options, project, gcloud)
        result = subprocess.run(cmd, env=clean_env(token, gcloud), capture_output=True, text=True, timeout=60)
    except Refused as exc:
        print(f"pf_cloud_read: refused: {exc}", file=sys.stderr)
        return 2
    except subprocess.TimeoutExpired:
        print("pf_cloud_read: gcloud timed out", file=sys.stderr)
        return 1
    if result.returncode != 0:
        denied = re.search(r"\b(401|403|UNAUTHENTICATED|PERMISSION_DENIED|expired|invalid_grant)\b", result.stderr)
        message = "token expired or denied; the owner must mint a new one" if denied else "gcloud failed"
        print(f"pf_cloud_read: {message} (no other credential is tried)", file=sys.stderr)
        return 1
    redactor = Redactor(project, read_setting("project_number", required=False))
    print(json.dumps(render(verb, result.stdout, redactor), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
