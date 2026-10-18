import shutil
from pathlib import Path

import pytest
import yaml
from tests_support import dsn
from typer.testing import CliRunner

from hsl_datacore.cli.main import app
from hsl_datacore.clients.config import ClientConfigError, load_client_config, parse_client_config
from hsl_datacore.clients.scaffold import PLATFORM_SOURCE_ENV, build_client_scaffold
from hsl_datacore.clients.workspace import apply_client_defaults, check_workspace, resolve_workspace
from hsl_datacore.contracts.loader import load_contract

BASE_DIR = Path(__file__).resolve().parents[1]
CONTRACTS_DIR = BASE_DIR / "examples" / "contracts"

runner = CliRunner()

MINIMAL = {"apiVersion": "hsl-datacore/v1", "kind": "Client", "id": "demo-client", "name": "Demo", "profile": "small"}


def _client(**overrides):
    return parse_client_config({**MINIMAL, **overrides})


def _new_client(tmp_path, *contracts: str) -> Path:
    client_dir = tmp_path / "demo-client"
    result = runner.invoke(app, ["new-client", str(client_dir), "--name", "Demo S.A."])
    assert result.exit_code == 0, result.output
    for name in contracts:
        shutil.copy(CONTRACTS_DIR / name, client_dir / "contracts" / name)
    return client_dir


def _contract_without_settings(tmp_path, keep: tuple[str, ...] = ()) -> Path:
    data = yaml.safe_load((CONTRACTS_DIR / "customers_orders.yml").read_text())
    data["customProperties"] = [p for p in data["customProperties"] if p["property"] in keep]
    path = tmp_path / "customers_orders.yml"
    path.write_text(yaml.safe_dump(data, sort_keys=False))
    return path


# ── config ────────────────────────────────────────────────────────────────────

def test_minimal_config_defaults():
    c = _client()
    assert c.timezone == "America/Asuncion"
    assert c.contracts == "contracts"
    assert c.warehouse_type == "postgres"
    assert _client(profile="managed").warehouse_type == "bigquery"
    assert _client(profile="managed", warehouse={"type": "postgres"}).warehouse_type == "postgres"


def test_source_connector_fields_are_kept():
    c = _client(sources=[{"name": "erp", "type": "postgres", "secret": "erp_dsn", "tables": ["ventas"]}])
    assert c.sources[0].model_extra == {"tables": ["ventas"]}


@pytest.mark.parametrize(
    ("overrides", "fragment"),
    [
        ({"id": "Bad Id"}, "id: must be lowercase"),
        ({"profile": "huge"}, "profile"),
        ({"timezone": "Mars/Base"}, "unknown timezone"),
        ({"defualts": {}}, "defualts: Extra inputs are not permitted"),
        ({"sources": [{"name": "erp", "type": "postgres", "secret": dsn("postgres", "u", "p", "h/db")}]}, "sources/0/secret"),
    ],
)
def test_invalid_config_messages(overrides, fragment):
    with pytest.raises(ClientConfigError) as exc:
        _client(**overrides)
    assert any(fragment in e for e in exc.value.errors), exc.value.errors


# ── client defaults ───────────────────────────────────────────────────────────

def test_client_defaults_fill_unset_settings(tmp_path):
    contract = load_contract(_contract_without_settings(tmp_path, keep=("layer",)))
    client = _client(defaults={"dbtSchema": "client_analytics", "schedule": "0 4 * * *"})
    resolved = apply_client_defaults(contract, client)
    assert resolved.settings.dbt_schema == "client_analytics"
    assert resolved.settings.schedule == "0 4 * * *"
    assert resolved.settings.layer == "staging"


def test_contract_settings_win_over_client_defaults():
    contract = load_contract(CONTRACTS_DIR / "customers_orders.yml")  # sets dbtSchema + schedule
    resolved = apply_client_defaults(contract, _client(defaults={"dbtSchema": "other", "schedule": "@hourly"}))
    assert resolved.settings.dbt_schema == "analytics_staging"
    assert resolved.settings.schedule == "0 3 * * *"


# ── workspace ─────────────────────────────────────────────────────────────────

def test_resolve_client_dir_uses_contracts_dir(tmp_path):
    client_dir = _new_client(tmp_path, "products.yml")
    ws = resolve_workspace(client_dir)
    assert ws.client.id == "demo-client"
    assert [f.name for f in ws.contract_files] == ["products.yml"]


def test_check_reports_every_problem(tmp_path):
    client_dir = _new_client(tmp_path, "products.yml", "users_postgres.yml")
    # same id + dataset name as products.yml under another file name
    shutil.copy(CONTRACTS_DIR / "products.yml", client_dir / "contracts" / "products_copy.yml")
    (client_dir / "contracts" / "broken.yml").write_text("apiVersion: v3.1.0\nkind: DataContract\n")
    cfg = yaml.safe_load((client_dir / "client.yml").read_text())
    cfg["sources"] = [{"name": "erp", "type": "postgres"}, {"name": "erp", "type": "mysql"}]
    (client_dir / "client.yml").write_text(yaml.safe_dump(cfg))

    result = check_workspace(client_dir)
    joined = "\n".join(result.errors)
    assert "broken.yml" in joined
    assert "Duplicate contract id 'urn:datacontract:staging:products'" in joined
    assert "Duplicate dataset name 'products'" in joined
    assert "duplicate source name 'erp'" in joined
    assert len(result.contracts) == 3


def test_check_empty_client_is_a_warning(tmp_path):
    result = check_workspace(_new_client(tmp_path))
    assert result.ok
    assert result.warnings == ["No contracts found"]


def test_check_invalid_client_yml(tmp_path):
    client_dir = _new_client(tmp_path)
    (client_dir / "client.yml").write_text("apiVersion: hsl-datacore/v1\nkind: Client\n")
    result = check_workspace(client_dir)
    assert not result.ok
    assert all(e.startswith("client.yml:") for e in result.errors)


# ── scaffold + CLI ────────────────────────────────────────────────────────────

def test_scaffold_is_valid_and_pinned(monkeypatch):
    monkeypatch.setenv(PLATFORM_SOURCE_ENV, "git+ssh://git@example.com/fork/hsl-datacore.git")
    files = {str(a.path): a.content for a in build_client_scaffold("acme", "ACME", platform_version="9.9.9")}
    assert parse_client_config(yaml.safe_load(files["client.yml"])).id == "acme"
    assert files["requirements.txt"].strip().endswith(
        "hsl-datacore[ingest,dbt] @ git+ssh://git@example.com/fork/hsl-datacore.git@v9.9.9#subdirectory=packages/core"
    )
    assert "generated_project/" in files[".gitignore"]


def test_new_client_creates_loadable_client(tmp_path):
    client_dir = _new_client(tmp_path)
    assert load_client_config(client_dir).name == "Demo S.A."
    assert (client_dir / "contracts").is_dir()


def test_new_client_refuses_non_empty_dir(tmp_path):
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "keep.txt").write_text("hi")
    result = runner.invoke(app, ["new-client", str(tmp_path / "x"), "--name", "X"])
    assert result.exit_code == 1


def test_new_client_rejects_bad_id_without_writing(tmp_path):
    result = runner.invoke(app, ["new-client", str(tmp_path / "x"), "--name", "X", "--id", "Bad Id"])
    assert result.exit_code == 1
    assert not (tmp_path / "x").exists()


def test_validate_command(tmp_path):
    client_dir = _new_client(tmp_path, "products.yml")
    ok = runner.invoke(app, ["validate", str(client_dir)])
    assert ok.exit_code == 0, ok.output
    assert "1 contract(s) valid" in ok.output

    shutil.copy(CONTRACTS_DIR / "products.yml", client_dir / "contracts" / "products_copy.yml")
    bad = runner.invoke(app, ["validate", str(client_dir)])
    assert bad.exit_code == 1
    assert "Duplicate contract id" in bad.output


def test_generate_in_client_dir_applies_defaults(tmp_path):
    client_dir = _new_client(tmp_path)
    shutil.copy(_contract_without_settings(tmp_path, keep=("layer",)), client_dir / "contracts" / "orders.yml")
    out = tmp_path / "out"
    result = runner.invoke(app, ["generate", str(client_dir), "--output", str(out)])
    assert result.exit_code == 0, result.output
    sql = (out / "dbt" / "models" / "staging" / "customers_orders.sql").read_text()
    assert "schema='analytics'" in sql  # from the scaffold's client defaults
    dag = (out / "airflow" / "dags" / "customers_orders_dag.py").read_text()
    assert 'schedule="0 5 * * *"' in dag


def test_docs_in_client_dir(tmp_path):
    client_dir = _new_client(tmp_path, "users_postgres.yml")
    result = runner.invoke(app, ["docs", str(client_dir), "--output", str(tmp_path / "docs")])
    assert result.exit_code == 0, result.output
    assert "2 personal-data column(s)" in result.output


def _set_client_yml(client_dir: Path, **overrides) -> None:
    cfg = yaml.safe_load((client_dir / "client.yml").read_text())
    cfg.update(overrides)
    (client_dir / "client.yml").write_text(yaml.safe_dump(cfg))


def test_new_client_defaults_to_doppler(tmp_path):
    client = load_client_config(_new_client(tmp_path))
    assert client.secrets.provider == "doppler"
    assert client.warehouse.secret == "warehouse_dsn"


def test_validate_check_secrets(tmp_path, monkeypatch):
    client_dir = _new_client(tmp_path, "products.yml")
    _set_client_yml(client_dir, secrets={"provider": "env"}, sources=[{"name": "erp", "type": "postgres", "secret": "erp_dsn"}])
    monkeypatch.setenv("WAREHOUSE_DSN", dsn("postgresql", "u", "topsecret", "h/db"))
    monkeypatch.delenv("ERP_DSN", raising=False)

    bad = runner.invoke(app, ["validate", str(client_dir), "--check-secrets"])
    assert bad.exit_code == 1
    assert "secret 'erp_dsn' not found (env)" in bad.output
    assert "topsecret" not in bad.output

    monkeypatch.setenv("ERP_DSN", dsn("postgresql", "u", "p", "erp/db"))
    ok = runner.invoke(app, ["validate", str(client_dir), "--check-secrets"])
    assert ok.exit_code == 0, ok.output


def test_validate_rejects_unavailable_plugins(tmp_path):
    client_dir = _new_client(tmp_path, "products.yml")
    _set_client_yml(client_dir, profile="managed", secrets={"provider": "vault"})
    result = runner.invoke(app, ["validate", str(client_dir)])
    assert result.exit_code == 1
    assert "warehouse 'bigquery' is not available" in result.output
    assert "secrets provider 'vault' is not available" in result.output
