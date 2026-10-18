import json
import sqlite3
import sys
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest
import yaml
from tests_support import dsn
from typer.testing import CliRunner

from hsl_datacore import runtime
from hsl_datacore.cli.main import app
from hsl_datacore.clients.config import ClientConfigError, NotificationConfig, load_client_config, parse_client_config
from hsl_datacore.clients.scaffold import build_client_scaffold
from hsl_datacore.io.filesystem import write_artifacts
from hsl_datacore.notifiers import NotifyError, notification_config_errors, notifier_for
from hsl_datacore.runtime import RunError, RunResult, StepResult, report, run_client, summarize_dbt
from hsl_datacore.sources import DiscoveredColumn, DiscoveredTable
from hsl_datacore.sources.drafts import draft_contract_yaml

runner = CliRunner()

BASE = {"apiVersion": "hsl-datacore/v1", "kind": "Client", "id": "acme", "name": "ACME S.A.", "profile": "small"}
EMAIL = {"type": "email", "secret": "smtp_url", "to": ["ops@example.com"]}


class FakeSecrets:
    name = "fake"

    def __init__(self, values):
        self.values = values

    def get(self, secret):
        if secret not in self.values:
            raise KeyError(secret)
        return self.values[secret]


# ── notifications config ─────────────────────────────────────────────────────

def test_notification_config():
    client = parse_client_config({**BASE, "notifications": [EMAIL]})
    assert client.notifications[0].when == "failure"
    assert client.secret_names == ["warehouse_dsn", "smtp_url"]
    assert notification_config_errors(client.notifications[0]) == []

    errors = notification_config_errors(NotificationConfig(type="email", secret="smtp_url", to=["nope"], cc=["x"]))
    assert errors == ["to: not e-mail addresses: nope", "cc: Extra inputs are not permitted"]
    assert notification_config_errors(NotificationConfig(type="email", to=["a@b.c"])) == [
        "secret: required for this notification type"
    ]
    assert "Unknown notifiers plugin 'whatsapp'" in notification_config_errors(NotificationConfig(type="whatsapp"))[0]


def test_client_yml_rejects_duplicate_keys(tmp_path):
    (tmp_path / "client.yml").write_text(yaml.safe_dump(BASE) + "sources:\n  - name: erp\n    type: postgres\n    type: files\n")
    with pytest.raises(ClientConfigError, match="duplicate key 'type'"):
        load_client_config(tmp_path)


# ── e-mail over SMTP ─────────────────────────────────────────────────────────

def _email(url, **extra):
    return notifier_for(NotificationConfig(**{**EMAIL, **extra}), FakeSecrets({"smtp_url": url}))


@pytest.mark.parametrize(
    "url, cls, port, starttls",
    [
        (dsn("smtp", "u%40x.com", "p%3Ass", "mail.example.com"), "SMTP", 587, True),
        (dsn("smtps", "u%40x.com", "p%3Ass", "mail.example.com"), "SMTP_SSL", 465, False),
        (dsn("smtp+insecure", "u%40x.com", "p%3Ass", "localhost:1025"), "SMTP", 1025, False),
    ],
)
def test_email_sends_over_smtp(url, cls, port, starttls):
    with patch(f"hsl_datacore.notifiers.smtp.smtplib.{cls}") as smtp_cls:
        smtp = smtp_cls.return_value.__enter__.return_value
        _email(url).send("Subject", "Body")
    assert smtp_cls.call_args.args[1] == port
    assert smtp.starttls.called is starttls
    smtp.login.assert_called_once_with("u@x.com", "p:ss")
    msg = smtp.send_message.call_args.args[0]
    assert (msg["Subject"], msg["To"], msg["From"]) == ("Subject", "ops@example.com", "u@x.com")


def test_email_from_and_errors_never_echo_the_password():
    msg = _email(dsn("smtp", "u", "p", "h"), **{"from": "Reportes <r@example.com>"}).message("S", "B", "u")
    assert msg["From"] == "Reportes <r@example.com>"

    with pytest.raises(NotifyError, match="must be an SMTP URL") as e:
        _email(dsn("https", "u", "s3cret", "h")).send("S", "B")
    assert "s3cret" not in str(e.value)

    import smtplib

    with patch("hsl_datacore.notifiers.smtp.smtplib.SMTP") as smtp_cls:
        smtp_cls.return_value.__enter__.return_value.login.side_effect = smtplib.SMTPAuthenticationError(535, b"no")
        with pytest.raises(NotifyError, match="login failed for user 'u'") as e:
            _email(dsn("smtp", "u", "s3cret", "h")).send("S", "B")
    assert "s3cret" not in str(e.value)


# ── dbt results and reports ──────────────────────────────────────────────────

RUN_RESULTS = {
    "results": [
        {"unique_id": "model.analytics.stg_erp__ventas", "status": "success", "message": "SELECT 2"},
        {"unique_id": "test.analytics.unique_stg_erp__ventas_id.abc123", "status": "fail",
         "message": "Got 2 results, configured to fail if != 0"},
        {"unique_id": "test.analytics.not_null_stg_erp__ventas_id.def456", "status": "pass", "message": None},
        {"unique_id": "model.analytics.sales_daily", "status": "error", "message": "relation does not exist\nmore"},
    ]
}


def test_summarize_dbt():
    ok, problems, detail = summarize_dbt(RUN_RESULTS)
    assert not ok and problems == 2
    lines = detail.splitlines()
    assert lines[0] == "1 model error, 1 model success, 1 test fail, 1 test pass"
    assert lines[1] == "test unique_stg_erp__ventas_id: fail — Got 2 results, configured to fail if != 0"
    assert lines[2] == "model sales_daily: error — relation does not exist"


def test_report_uses_client_timezone():
    client = parse_client_config(BASE)
    start = datetime(2026, 10, 18, 9, 0, tzinfo=timezone.utc)
    result = RunResult("r1", client, start, start.replace(minute=2))
    result.steps = [
        StepResult("ingest erp", "success", start, start.replace(second=12), rows=1234),
        StepResult("dbt build", "failed", start, start, detail="test x: fail"),
    ]
    subject, body = report(result)
    assert subject == "[hsl-datacore] ACME S.A.: run FAILED (1 step(s))"
    assert "Started   2026-10-18 06:00:00 -03" in body
    assert "1,234" in body and "12.0s" in body
    assert "- dbt build: test x: fail" in body


# ── run_client end to end (sqlite source → duckdb warehouse, fake dbt) ────────

FAKE_DBT = """\
import json, pathlib, sys
project = pathlib.Path(sys.argv[sys.argv.index("--project-dir") + 1])
assert (project / "dbt_project.yml").exists() and (project.parent / "profiles.yml").exists()
target = project / "target"
target.mkdir(exist_ok=True)
status = "fail" if (project.parents[3] / "FAIL_TESTS").exists() else "pass"  # tmp_path/acme/.hsl/project/dbt
results = [{"unique_id": "model.analytics.stg_erp__ventas", "status": "success", "message": ""},
           {"unique_id": "test.analytics.unique_x.h", "status": status, "message": "Got 1 result"}]
(target / "run_results.json").write_text(json.dumps({"results": results}))
sys.exit(1 if status == "fail" else 0)
"""


def _client_dir(tmp_path, notifications=()):
    pytest.importorskip("dlt")
    duckdb = pytest.importorskip("duckdb")
    client_dir = tmp_path / "acme"
    write_artifacts(build_client_scaffold("acme", "ACME S.A."), client_dir)
    db = tmp_path / "erp.db"
    con = sqlite3.connect(db)
    con.executescript("create table ventas (id integer primary key, monto numeric); insert into ventas values (1, 10);")
    con.commit()
    con.close()
    text = (client_dir / "client.yml").read_text().replace("provider: doppler", "provider: env")
    text = text.replace("sources: []", "sources: [{name: erp, type: sqlite, secret: erp_dsn}]")
    text = text.replace("notifications: []", f"notifications: {json.dumps(list(notifications))}")
    (client_dir / "client.yml").write_text(text)
    (tmp_path / "fake_dbt.py").write_text(FAKE_DBT)
    client = load_client_config(client_dir)
    table = DiscoveredTable("ventas", [DiscoveredColumn("id", "integer", primary_key=True, nullable=False)])
    (client_dir / "contracts" / "stg_erp__ventas.yml").write_text(draft_contract_yaml(client, client.sources[0], table))

    secrets = FakeSecrets({
        "erp_dsn": f"sqlite:///{db}",
        "warehouse_dsn": dsn("postgresql", "u", "p", "localhost/acme"),  # only parsed for dbt's env vars
        "smtp_url": dsn("smtp", "u", "p", "mail.example.com"),
    })
    import dlt

    warehouse = tmp_path / "warehouse.duckdb"
    run = {
        "secrets": secrets,
        "dbt": [sys.executable, str(tmp_path / "fake_dbt.py")],
        "destination": dlt.destinations.duckdb(str(warehouse)),
        "pipelines_dir": tmp_path / "pipelines",
    }
    return client_dir, run, lambda sql: duckdb.connect(str(warehouse)).sql(sql).fetchall()


def test_run_client_success_logs_and_notifies_when_always(tmp_path):
    client_dir, run, query = _client_dir(tmp_path, [{**EMAIL, "when": "always"}, EMAIL])
    with patch("hsl_datacore.notifiers.smtp.smtplib.SMTP") as smtp_cls:
        result = run_client(client_dir, **run)

    assert result.ok, [(s.step, s.detail) for s in result.failures]
    assert [(s.step, s.status) for s in result.steps] == [
        ("validate", "success"), ("ingest erp", "success"), ("generate", "success"),
        ("dbt build", "success"), ("run log", "success"),
    ]
    assert result.steps[1].rows == 1
    assert result.steps[3].detail == "1 model success, 1 test pass"
    assert (client_dir / ".hsl" / "project" / "dbt" / "dbt_project.yml").exists()
    assert list((client_dir / ".hsl" / "logs").glob(f"{result.run_id}-dbt.log"))

    log = query("select step, status, rows from hsl_meta.run_log order by step")
    assert log == [("dbt build", "success", None), ("generate", "success", None), ("ingest erp", "success", 1),
                   ("run", "success", None), ("validate", "success", None)]
    # `when: always` is sent, the default (`failure`) isn't
    assert smtp_cls.return_value.__enter__.return_value.send_message.call_count == 1


def test_run_client_failures_are_reported_not_raised(tmp_path):
    client_dir, run, query = _client_dir(tmp_path, [EMAIL])
    (tmp_path / "FAIL_TESTS").write_text("")
    run["secrets"].values.pop("erp_dsn")
    with patch("hsl_datacore.notifiers.smtp.smtplib.SMTP") as smtp_cls:
        result = run_client(client_dir, **run)

    statuses = {s.step: s.status for s in result.steps}
    assert not result.ok
    assert statuses == {"validate": "success", "ingest erp": "failed", "generate": "success",
                        "dbt build": "failed", "run log": "success"}
    assert {s.step: s.detail for s in result.failures}["ingest erp"] == "secret 'erp_dsn' not found"
    assert query("select status from hsl_meta.run_log where step = 'run'") == [("failed",)]
    body = smtp_cls.return_value.__enter__.return_value.send_message.call_args.args[0].get_content()
    assert "- ingest erp: secret 'erp_dsn' not found" in body and "test unique_x: fail" in body


def test_run_client_invalid_config_skips_everything(tmp_path):
    client_dir, run, _ = _client_dir(tmp_path)
    (client_dir / "contracts" / "bad.yml").write_text("apiVersion: v3.1.0\nkind: DataContract\n")
    result = run_client(client_dir, **run)
    assert [(s.step, s.status) for s in result.steps] == [
        ("validate", "failed"), ("ingest erp", "skipped"), ("generate", "skipped"),
        ("dbt build", "skipped"), ("run log", "success"),
    ]
    assert "bad.yml" in result.steps[0].detail


def test_run_client_lock(tmp_path):
    client_dir, run, _ = _client_dir(tmp_path)
    with runtime._lock(client_dir / ".hsl"), pytest.raises(RunError, match="another run of this client is in progress"):
        run_client(client_dir, **run)


def test_cli_run(tmp_path, monkeypatch):
    client_dir, run, _ = _client_dir(tmp_path)
    fake = MagicMock(wraps=run_client)
    monkeypatch.setattr(runtime, "run_client", lambda path, **kw: fake(path, **{**kw, **run}))
    result = runner.invoke(app, ["run", str(client_dir), "--no-notify"])
    assert result.exit_code == 0, result.output
    assert "succeeded" in result.output and "ingest erp" in result.output
    assert fake.call_args.kwargs["send_notifications"] is False

    (tmp_path / "FAIL_TESTS").write_text("")
    result = runner.invoke(app, ["run", str(client_dir)])
    assert result.exit_code == 1 and "test unique_x: fail" in result.output
