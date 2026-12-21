"""pf_cloud_operate.py: argument shape, fail-closed configuration checks, interval, command building."""
import hashlib
import json
import sys
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HOOKS))

import pf_cloud_operate as w  # noqa: E402

ACCOUNT = "op@proj-test-1.iam.gserviceaccount.com"


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    d = tmp_path / "op"
    d.mkdir(mode=0o700)
    gcloud = tmp_path / "gcloud"
    gcloud.write_text("#!/bin/sh\n")
    gcloud.chmod(0o755)
    jobs = d / "jobs.json"
    jobs.write_text(json.dumps({"project": "proj-test-1", "gcloud": str(gcloud),
                                "jobs": {"daily": {"name": "pf-daily", "location": "us-central1"}}}))
    jobs.chmod(0o600)
    monkeypatch.setattr(w, "CONFIG_DIR", d)
    return d


@pytest.mark.parametrize("argv", [
    [], ["pause"], ["delete", "daily"], ["pause", "daily", "x"], ["pause", "Daily"], ["pause", "a;b"],
    ["run", "--location=x"], ["pause", ""], ["describe", "daily"],
])
def test_parse_refused(argv):
    with pytest.raises(w.Refused):
        w.parse(argv)


def test_parse_ok():
    assert w.parse(["resume", "daily"]) == ("resume", "daily")


def test_config_loads_and_describes(cfg):
    assert w.describe("daily") == ("pf-daily", "us-central1")
    with pytest.raises(w.Refused):
        w.describe("other")


@pytest.mark.parametrize("name", ["gcp-scheduler-runner-job", "PF-x", "pf-", "pf-x y"])
def test_job_names_outside_the_pf_pattern_are_refused(cfg, name):
    data = json.loads((cfg / "jobs.json").read_text())
    data["jobs"]["daily"]["name"] = name
    (cfg / "jobs.json").write_text(json.dumps(data))
    with pytest.raises(w.Refused):
        w.load_config()


def test_wrong_mode_or_missing_file_is_refused(cfg):
    (cfg / "jobs.json").chmod(0o644)
    with pytest.raises(w.Refused):
        w.load_config()
    (cfg / "jobs.json").unlink()
    with pytest.raises(w.Refused):
        w.load_config()


def test_directory_mode_is_checked(cfg):
    cfg.chmod(0o755)
    with pytest.raises(w.Refused):
        w.load_config()


def test_account_pin_empty_refuses(cfg):
    with pytest.raises(w.Refused):
        w.pinned_account("proj-test-1")


def _named_config(tmp_path, monkeypatch, body):
    home = tmp_path / "home"
    (home / ".config" / "gcloud" / "configurations").mkdir(parents=True, exist_ok=True)
    (home / ".config" / "gcloud" / "configurations" / "config_pf-operator").write_text(body)
    monkeypatch.setattr(w.Path, "home", classmethod(lambda cls: home))


def test_account_pin_matches_and_extra_property_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(w, "ACCOUNT_SHA256", hashlib.sha256(ACCOUNT.encode()).hexdigest())
    _named_config(tmp_path, monkeypatch, f"[core]\naccount = o@example.org\nproject = proj-test-1\n[auth]\nimpersonate_service_account = {ACCOUNT}\n")
    assert w.pinned_account("proj-test-1") == ACCOUNT
    _named_config(tmp_path, monkeypatch, f"[core]\naccount = o@example.org\n[auth]\nimpersonate_service_account = {ACCOUNT}\n[proxy]\naddress = x\n")
    with pytest.raises(w.Refused):
        w.pinned_account("proj-test-1")
    _named_config(tmp_path, monkeypatch, f"[auth]\nimpersonate_service_account = {ACCOUNT}\naccess_token_file = /x\n")
    with pytest.raises(w.Refused):
        w.pinned_account("proj-test-1")
    _named_config(tmp_path, monkeypatch, "[auth]\nimpersonate_service_account = other@proj-test-1.iam.gserviceaccount.com\n")
    with pytest.raises(w.Refused):
        w.pinned_account("proj-test-1")


def test_interval_state_is_written_before_and_refuses_inside_the_window(cfg):
    w.record_attempt("daily", 1000.0)
    assert json.loads((cfg / "state.json").read_text()) == {"daily": 1000.0}
    with pytest.raises(w.Refused):
        w.record_attempt("daily", 1000.0 + w.MIN_RUN_INTERVAL - 1)
    w.record_attempt("daily", 1000.0 + w.MIN_RUN_INTERVAL)
    w.record_attempt("other", 1001.0)


@pytest.mark.parametrize("body", ["not json", "[1]", '{"daily": "x"}'])
def test_corrupt_state_refuses(cfg, body):
    (cfg / "state.json").write_text(body)
    (cfg / "state.json").chmod(0o600)
    with pytest.raises(w.Refused):
        w.record_attempt("daily", 5.0)


def test_command_is_pinned():
    cmd = w.build_command("pause", {"name": "pf-daily", "location": "us-central1"}, "proj-test-1", "/g", ACCOUNT)
    assert cmd == ["/g", "scheduler", "jobs", "pause", "pf-daily", "--location=us-central1", "--project=proj-test-1",
                   f"--impersonate-service-account={ACCOUNT}", "--quiet", "--format=none"]


def test_env_is_clean():
    env = w.clean_env()
    assert set(env) == {"PATH", "HOME", "CLOUDSDK_ACTIVE_CONFIG_NAME", "CLOUDSDK_CORE_DISABLE_PROMPTS", "CLOUDSDK_CORE_DISABLE_USAGE_REPORTING"}
    assert env["CLOUDSDK_ACTIVE_CONFIG_NAME"] == "pf-operator"


def test_integrity_pin(cfg):
    with pytest.raises(w.Refused):
        w.check_integrity()
    (cfg / "wrapper.sha256").write_text("0" * 64)
    with pytest.raises(w.Refused):
        w.check_integrity()
    (cfg / "wrapper.sha256").write_text(hashlib.sha256(Path(w.__file__).read_bytes()).hexdigest())
    w.check_integrity()


def test_main_refuses_without_configuration(cfg, capsys):
    assert w.main(["pause", "daily"]) == 2
    assert "refused" in capsys.readouterr().err
    assert w.main(["delete", "daily"]) == 2


# ---- main(): success, failure, timeout, ordering, concurrency, log ----
import subprocess  # noqa: E402


@pytest.fixture
def ready(cfg, monkeypatch):
    monkeypatch.setattr(w, "check_integrity", lambda: None)
    monkeypatch.setattr(w, "pinned_account", lambda project: ACCOUNT)
    return cfg


def _fake(returncode=0, stderr="", calls=None, check=None):
    def run(cmd, **kw):
        if calls is not None:
            calls.append(cmd)
        if check:
            check()
        return subprocess.CompletedProcess(cmd, returncode, "", stderr)
    return run


def test_main_success_prints_one_fixed_line_and_logs(ready, monkeypatch, capsys):
    monkeypatch.setattr(w.subprocess, "run", _fake())
    assert w.main(["pause", "daily"]) == 0
    assert capsys.readouterr().out == "ok: pause daily\n"
    assert (ready / "invocations.log").read_text().endswith(" pause daily ok\n")
    assert (ready / "invocations.log").stat().st_mode & 0o777 == 0o600


def test_main_failure_never_prints_gcloud_output(ready, monkeypatch, capsys):
    monkeypatch.setattr(w.subprocess, "run", _fake(1, "ERROR PERMISSION_DENIED secret-detail"))
    assert w.main(["resume", "daily"]) == 1
    err = capsys.readouterr().err
    assert "denied or credential problem" in err and "secret-detail" not in err
    monkeypatch.setattr(w.subprocess, "run", _fake(1, "boom detail"))
    assert w.main(["resume", "daily"]) == 1
    err = capsys.readouterr().err
    assert "gcloud failed" in err and "detail" not in err


def test_main_timeout_reports_unknown_and_run_stays_recorded(ready, monkeypatch, capsys):
    def boom(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, 1)
    monkeypatch.setattr(w.subprocess, "run", boom)
    assert w.main(["run", "daily"]) == 1
    assert "outcome unknown" in capsys.readouterr().err
    assert "daily" in json.loads((ready / "state.json").read_text())
    assert w.main(["run", "daily"]) == 2  # the attempt counted: inside the interval


def test_run_state_is_written_before_the_call(ready, monkeypatch):
    seen = {}
    monkeypatch.setattr(w.subprocess, "run", _fake(check=lambda: seen.update(state=(ready / "state.json").exists())))
    assert w.main(["run", "daily"]) == 0
    assert seen["state"] is True


def test_pause_does_not_touch_the_interval_state(ready, monkeypatch):
    monkeypatch.setattr(w.subprocess, "run", _fake())
    assert w.main(["pause", "daily"]) == 0
    assert not (ready / "state.json").exists()


def test_concurrent_operation_is_refused(ready, monkeypatch, capsys):
    import fcntl
    import os
    held = os.open(ready / "lock", os.O_WRONLY | os.O_CREAT, 0o600)
    fcntl.flock(held, fcntl.LOCK_EX)
    try:
        monkeypatch.setattr(w.subprocess, "run", _fake())
        assert w.main(["pause", "daily"]) == 2
        assert "another operation" in capsys.readouterr().err
    finally:
        os.close(held)


def test_os_error_is_reported_as_unknown(ready, monkeypatch, capsys):
    def boom(cmd, **kw):
        raise FileNotFoundError("x")
    monkeypatch.setattr(w.subprocess, "run", boom)
    assert w.main(["pause", "daily"]) == 1
    assert "outcome unknown" in capsys.readouterr().err


@pytest.mark.parametrize("bad", ["NaN", "Infinity", "-Infinity", "true"])
def test_state_with_non_finite_or_boolean_values_refuses(cfg, bad):
    (cfg / "state.json").write_text('{"daily": ' + bad + "}")
    (cfg / "state.json").chmod(0o600)
    with pytest.raises(w.Refused):
        w.record_attempt("daily", 5.0)


def test_two_aliases_for_one_job_are_refused(cfg):
    data = json.loads((cfg / "jobs.json").read_text())
    data["jobs"]["again"] = dict(data["jobs"]["daily"])
    (cfg / "jobs.json").write_text(json.dumps(data))
    with pytest.raises(w.Refused):
        w.load_config()
