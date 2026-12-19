"""pf_cloud_read.py: verb allowlist, fail-closed token checks, command building and output projection."""
import json
import os
import sys
import time
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HOOKS))

import pf_cloud_read as w  # noqa: E402


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    monkeypatch.setattr(w, "CONFIG_DIR", tmp_path)
    token = tmp_path / "token"
    token.write_text("t")
    token.chmod(0o600)
    return tmp_path


@pytest.mark.parametrize("argv", [
    [], ["auth"], ["run-services-delete", "x"], ["run-services-describe"], ["run-services-describe", "-x"],
    ["run-services-describe", "Bad_Name"], ["run-services-describe", "a", "--region=mars"],
    ["run-services-describe", "a", "--format=json"], ["run-services-list", "--region=us-central1", "--region=us-east1"],
    ["run-services-list", "x"], ["logs-read", "all"], ["logs-read", "pf", "--freshness=8d"],
    ["logs-read", "pf", "--freshness=1d;ls"], ["logs-read", "pf", "--limit=201"], ["logs-read", "pf", "--limit=0"],
    ["logs-read", "pf", "--severity=ERROR OR x"], ["logs-read", "pf", "--service=a b"],
    ["projects-get-iam-policy", "other"], ["logs-read", "pf", "--filter=x"], ["logs-read", "pf", "--service="],
])
def test_refused(argv):
    with pytest.raises(w.Refused):
        w.parse(argv)


def test_accepted_and_command_is_pinned():
    verb, pos, opts = w.parse(["logs-read", "sched", "--job=a-b", "--limit=5", "--freshness=2h", "--severity=ERROR"])
    cmd = w.build_command(verb, pos, opts, "proj", "/g")
    assert cmd[:3] == ["/g", "logging", "read"]
    assert "--project=proj" in cmd and "--format=json" in cmd
    assert any(c.endswith("/views/pf-agent-read-sched") for c in cmd)
    assert cmd[3] == 'resource.labels.job_id="a-b" AND severity>=ERROR'


def test_env_is_clean(cfg):
    env = w.clean_env(cfg / "token", "/opt/g/bin/gcloud")
    assert set(env) == {"PATH", "HOME", "CLOUDSDK_CONFIG", "CLOUDSDK_AUTH_ACCESS_TOKEN_FILE",
                        "CLOUDSDK_CORE_DISABLE_PROMPTS", "CLOUDSDK_CORE_DISABLE_USAGE_REPORTING"}


def test_token_ok(cfg):
    assert w.check_directory() == cfg / "token"


def test_missing_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(w, "CONFIG_DIR", tmp_path / "none")
    with pytest.raises(w.Refused, match="missing"):
        w.check_directory()


def test_missing_token(cfg):
    (cfg / "token").unlink()
    with pytest.raises(w.Refused, match="token missing"):
        w.check_directory()


def test_wrong_mode(cfg):
    (cfg / "token").chmod(0o640)
    with pytest.raises(w.Refused, match="0600"):
        w.check_directory()


def test_expired_token(cfg):
    old = time.time() - 56 * 60
    os.utime(cfg / "token", (old, old))
    with pytest.raises(w.Refused, match="expired"):
        w.check_directory()


@pytest.mark.parametrize("name", w.STORED_CREDENTIALS)
def test_stored_credential_blocks(cfg, name):
    (cfg / name).write_text("x")
    with pytest.raises(w.Refused, match="stored credential"):
        w.check_directory()


def test_policy_is_redacted():
    r = w.Redactor("proj-1", "999")
    out = r.policy({"bindings": [
        {"role": "roles/run.invoker", "members": ["serviceAccount:a@proj-1.iam.gserviceaccount.com", "user:me@x.com", "allUsers"]},
        {"role": "projects/proj-1/roles/c", "members": ["deleted:serviceAccount:999-compute@developer.gserviceaccount.com?uid=1"], "condition": {}},
    ]})
    text = json.dumps(out)
    assert "proj-1" not in text.replace("<project>", "") and "me@x.com" not in text and "@" not in text
    assert out["public"] is True and "serviceAccount:a" in out["roles"]["roles/run.invoker"]


def test_service_projection_drops_env_values_and_hosts():
    r = w.Redactor("proj-1", "999")
    item = {"metadata": {"name": "s", "labels": {}}, "status": {"conditions": [{"type": "Ready", "status": "True"}]},
            "spec": {"template": {"spec": {"serviceAccountName": "sa@proj-1.iam.gserviceaccount.com",
                     "containers": [{"image": "r/proj-1/img@sha256:ab", "env": [{"name": "K", "value": "SECRET"}]}]}}}}
    out = w.render("run-services-describe", json.dumps(item), r)
    assert "SECRET" not in json.dumps(out) and out["envNames"] == ["K"] and out["ready"] == "True"


def test_log_projection_has_no_free_text_or_query():
    r = w.Redactor("proj-1", "999")
    entry = {"timestamp": "t", "textPayload": "secret body", "logName": "projects/proj-1/logs/run.googleapis.com%2Frequests",
             "httpRequest": {"requestUrl": "https://h.run.app/path?token=abc", "status": 200, "userAgent": "ua", "remoteIp": "1.1.1.1"},
             "jsonPayload": {"event": "e", "request_id": "r", "body": "leak"}, "resource": {"labels": {"service_name": "s"}}}
    out = w.render("logs-read", json.dumps([entry]), r)[0]
    text = json.dumps(out)
    assert "secret body" not in text and "token=abc" not in text and "ua" not in out.values() and "leak" not in text
    assert out["path"] == "path" and out["event"] == "e" and out["log"] == "run.googleapis.com/requests"


def test_main_refuses_without_running_gcloud(cfg, monkeypatch, capsys):
    monkeypatch.setattr(w.subprocess, "run", lambda *a, **k: pytest.fail("gcloud must not run"))
    assert w.main(["auth"]) == 2
    assert "refused" in capsys.readouterr().err


def test_main_denied_message_has_no_fallback(cfg, monkeypatch, capsys):
    (cfg / "project").write_text("p")
    monkeypatch.setattr(w.shutil, "which", lambda *a, **k: "/g")
    monkeypatch.setattr(w.subprocess, "run", lambda *a, **k: type("R", (), {"returncode": 1, "stderr": "PERMISSION_DENIED", "stdout": ""})())
    assert w.main(["run-services-list"]) == 1
    assert "owner must mint" in capsys.readouterr().err


# --- Neon verbs ---------------------------------------------------------------------------------

@pytest.fixture
def neon(tmp_path, monkeypatch):
    monkeypatch.setattr(w, "NEON_DIR", tmp_path)
    pgpass = tmp_path / "pgpass"
    pgpass.write_text("h.example.test:5432:db:pf_agent_read:pw\n")
    pgpass.chmod(0o600)
    return tmp_path


@pytest.mark.parametrize("argv", [["neon-table-counts", "x"], ["neon-sql"], ["neon-table-counts", "--limit=1"]])
def test_neon_refused(argv):
    with pytest.raises(w.Refused):
        w.parse(argv)


@pytest.mark.parametrize("verb", sorted(w.NEON_QUERIES))
def test_neon_queries_are_fixed_selects(verb):
    columns, sql = w.NEON_QUERIES[verb]
    assert sql.lstrip().upper().startswith("SELECT") and ";" not in sql
    assert not any(word in sql.upper() for word in (" INSERT ", " UPDATE ", " DELETE ", " DROP ", " ALTER ", " CREATE "))
    assert columns


def test_neon_connection_ok(neon):
    pgpass, conn = w.neon_connection()
    assert pgpass == neon / "pgpass" and conn["user"] == "pf_agent_read" and conn["port"] == "5432"


def test_neon_wrong_mode(neon):
    (neon / "pgpass").chmod(0o640)
    with pytest.raises(w.Refused, match="0600"):
        w.neon_connection()


def test_neon_missing_file(neon):
    (neon / "pgpass").unlink()
    with pytest.raises(w.Refused, match="missing"):
        w.neon_connection()


def test_neon_extra_file_blocks(neon):
    (neon / "other").write_text("x")
    with pytest.raises(w.Refused, match="unexpected file"):
        w.neon_connection()


def test_neon_only_the_agent_role(neon):
    (neon / "pgpass").write_text("h:5432:db:neondb_owner:pw\n")
    with pytest.raises(w.Refused, match="exactly"):
        w.neon_connection()


def test_neon_run_projects_rows_and_hides_the_host(neon, monkeypatch, capsys):
    monkeypatch.setattr(w.shutil, "which", lambda *a, **k: "/bin/psql")
    seen = {}

    def fake(cmd, **kw):
        seen["cmd"], seen["env"] = cmd, kw["env"]
        return type("R", (), {"returncode": 0, "stdout": "REF_RATE_UNIT\x1f5\n", "stderr": ""})()

    monkeypatch.setattr(w.subprocess, "run", fake)
    assert w.main(["neon-reference-counts"]) == 0
    assert json.loads(capsys.readouterr().out) == [{"table": "REF_RATE_UNIT", "rows": "5"}]
    assert set(seen["env"]) == {"PATH", "PGPASSFILE", "PGCONNECT_TIMEOUT", "PGSSLMODE"}
    assert seen["cmd"][-2] == "-c" and seen["cmd"][-1] == w.NEON_QUERIES["neon-reference-counts"][1]


def test_neon_failure_hides_the_host_and_has_no_fallback(neon, monkeypatch, capsys):
    monkeypatch.setattr(w.shutil, "which", lambda *a, **k: "/bin/psql")
    monkeypatch.setattr(w.subprocess, "run", lambda *a, **k: type(
        "R", (), {"returncode": 2, "stdout": "", "stderr": "connection to h.example.test failed: permission denied"})())
    assert w.main(["neon-role"]) == 1
    err = capsys.readouterr().err
    assert "h.example.test" not in err and "no other credential" in err
