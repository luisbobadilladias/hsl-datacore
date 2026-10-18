import sqlite3
from pathlib import Path

import pytest
import yaml
from tests_support import dsn
from typer.testing import CliRunner

from hsl_datacore.cli.main import app
from hsl_datacore.clients.config import SourceConfig, add_source_entry, load_client_config, parse_client_config
from hsl_datacore.clients.scaffold import build_client_scaffold
from hsl_datacore.clients.workspace import check_workspace
from hsl_datacore.contracts.loader import ContractError, parse_contract
from hsl_datacore.generators.dbt import generate_dbt_model_sql, generate_dbt_sources_yaml
from hsl_datacore.io.filesystem import write_artifacts
from hsl_datacore.sources import SourceError, connector_for, raw_schema, source_config_errors
from hsl_datacore.sources.drafts import draft_contract_yaml, looks_personal
from hsl_datacore.sources.google_sheets import logical_type, rows_to_records

runner = CliRunner()

BASE = {"apiVersion": "hsl-datacore/v1", "kind": "Client", "id": "acme", "name": "ACME", "profile": "small"}


def _client(**overrides):
    return parse_client_config({**BASE, **overrides})


class FakeSecrets:
    name = "fake"

    def __init__(self, values):
        self.values = values

    def get(self, secret):
        if secret not in self.values:
            raise KeyError(secret)
        return self.values[secret]


def _erp(path: Path) -> str:
    db = path / "erp.db"
    con = sqlite3.connect(db)
    con.executescript(
        """
        create table Ventas (
            IdVenta integer primary key, "Código Cliente" text not null, FechaVenta timestamp,
            Monto numeric(12, 2), email_cliente varchar(200), updated_at timestamp
        );
        insert into Ventas values (1, 'C1', '2026-01-01 10:00:00', 100.5, 'a@x.com', '2026-01-01 00:00:00');
        insert into Ventas values (2, 'C2', '2026-01-02 11:00:00', 20, 'b@x.com', '2026-01-02 00:00:00');
        create table clientes (id integer primary key, nombre text);
        insert into clientes values (1, 'Juan');
        """
    )
    con.commit()
    con.close()
    return f"sqlite:///{db}"


def _sql_source(**options) -> SourceConfig:
    return SourceConfig(name="erp", type="sqlite", secret="erp_dsn", **options)


# ── client.yml sources ───────────────────────────────────────────────────────

def test_add_source_entry_replaces_empty_list_and_keeps_comments():
    text = next(a.content for a in build_client_scaffold("acme", "ACME") if str(a.path) == "client.yml")
    updated = add_source_entry(text, {"name": "erp", "type": "postgres", "secret": "erp_dsn"})
    data = yaml.safe_load(updated)
    assert data["sources"] == [{"name": "erp", "type": "postgres", "secret": "erp_dsn"}]
    assert "# Data sources." in updated and "#  - name: erp" in updated

    again = add_source_entry(updated, {"name": "planillas", "type": "files", "files": {"metas": "data/m.xlsx"}})
    assert [s["name"] for s in yaml.safe_load(again)["sources"]] == ["erp", "planillas"]


def test_add_source_entry_appends_to_existing_list_before_next_key():
    text = "id: acme\nsources:\n- name: a\n  type: files\n\n# trailing\nprofile: small\n"
    data = yaml.safe_load(add_source_entry(text, {"name": "b", "type": "sqlite"}))
    assert [s["name"] for s in data["sources"]] == ["a", "b"]
    assert data["profile"] == "small"


def test_add_source_entry_adds_key_when_missing():
    data = yaml.safe_load(add_source_entry("id: acme", {"name": "b", "type": "sqlite"}))
    assert data == {"id": "acme", "sources": [{"name": "b", "type": "sqlite"}]}


def test_source_config_errors():
    assert source_config_errors(_sql_source()) == []
    assert "Unknown sources plugin 'oracle'" in source_config_errors(SourceConfig(name="x", type="oracle"))[0]
    assert source_config_errors(SourceConfig(name="x", type="postgres")) == ["secret: required for this source type"]
    assert source_config_errors(_sql_source(tabels=["x"])) == ["tabels: Extra inputs are not permitted"]
    assert source_config_errors(SourceConfig(name="x", type="files")) == ["files: Field required"]


def test_validate_checks_sources_and_contract_source_refs(tmp_path):
    client_dir = tmp_path / "acme"
    write_artifacts(build_client_scaffold("acme", "ACME"), client_dir)
    client_file = client_dir / "client.yml"
    client_file.write_text(add_source_entry(client_file.read_text(), {"name": "erp", "type": "postgres"}))
    contract = draft_contract_yaml(load_client_config(client_dir), SourceConfig(name="crm", type="x"), _table())
    (client_dir / "contracts" / "stg_crm__ventas.yml").write_text(contract)

    errors = check_workspace(client_dir).errors
    assert "client.yml: source 'erp': secret: required for this source type" in errors
    assert "stg_crm__ventas: source 'crm.ventas' is not a source in client.yml" in errors


# ── contracts: `source` setting → dbt ────────────────────────────────────────

def _table():
    from hsl_datacore.sources import DiscoveredColumn, DiscoveredTable

    return DiscoveredTable(
        name="ventas",
        columns=[
            DiscoveredColumn("id_venta", "integer", "INTEGER", nullable=False, primary_key=True),
            DiscoveredColumn("email_cliente", "string", "VARCHAR(200)"),
            DiscoveredColumn("monto", "number", "NUMERIC(12, 2)", description='Total "con IVA"'),
        ],
    )


def test_draft_contract_is_valid_odcs_and_reads_the_raw_table():
    text = draft_contract_yaml(_client(), _sql_source(), _table())
    contract = parse_contract(yaml.safe_load(text))
    assert contract.status == "draft"
    assert contract.dataset_name == "stg_erp__ventas"
    assert contract.settings.source == "erp.ventas"
    pk = contract.primary_object.properties[0]
    assert pk.primaryKey and pk.required
    assert contract.primary_object.properties[2].description == 'Total "con IVA"'
    assert "# review: personal data?" in text.split("name: email_cliente")[1].split("name: monto")[0]

    assert "FROM {{ source('erp', 'ventas') }}" in generate_dbt_model_sql(contract)
    sources = yaml.safe_load(generate_dbt_sources_yaml(contract))["sources"][0]
    assert sources["name"] == "erp" and sources["schema"] == raw_schema("erp") == "raw_erp"
    assert sources["tables"][0]["name"] == "ventas"


def test_source_setting_is_validated():
    data = yaml.safe_load(draft_contract_yaml(_client(), _sql_source(), _table()))
    data["customProperties"][1]["value"] = "ventas"
    with pytest.raises(ContractError, match="customProperties.source: must be '<source name>.<table>'"):
        parse_contract(data)


def test_personal_data_hints():
    assert looks_personal("email_cliente") and looks_personal("ruc") and looks_personal("nombre")
    assert not looks_personal("monto") and not looks_personal("precio")


# ── SQL connector ────────────────────────────────────────────────────────────

def test_sql_discover_reads_types_keys_and_normalizes_names(tmp_path):
    pytest.importorskip("dlt")
    secrets = FakeSecrets({"erp_dsn": _erp(tmp_path)})
    tables = {t.name: t for t in connector_for(_sql_source(), tmp_path, secrets).discover()}
    assert set(tables) == {"ventas", "clientes"}
    cols = {c.name: c for c in tables["ventas"].columns}
    assert list(cols) == ["id_venta", "codigo_cliente", "fecha_venta", "monto", "email_cliente", "updated_at"]
    assert cols["id_venta"].primary_key and not cols["id_venta"].nullable
    assert not cols["codigo_cliente"].nullable and cols["fecha_venta"].nullable
    assert [cols[c].logical_type for c in ("id_venta", "codigo_cliente", "fecha_venta", "monto")] == [
        "integer", "string", "timestamp", "number"
    ]

    only = connector_for(_sql_source(tables=["clientes"]), tmp_path, secrets).discover()
    assert [t.name for t in only] == ["clientes"]


def test_sql_secret_errors_never_echo_the_dsn(tmp_path):
    url = dsn("postgresql", "etl", "s3cret", "db.acme.py/erp")
    with pytest.raises(SourceError, match="must be a sqlite connection URL") as e:
        connector_for(_sql_source(), tmp_path, FakeSecrets({"erp_dsn": url})).discover()
    assert "s3cret" not in str(e.value)
    with pytest.raises(SourceError, match="secret 'erp_dsn' not found"):
        connector_for(_sql_source(), tmp_path, FakeSecrets({})).discover()


def test_plain_scheme_gets_the_default_driver():
    source = SourceConfig(name="erp", type="mysql", secret="erp_dsn")
    connector = connector_for(source, Path("."), FakeSecrets({"erp_dsn": dsn("mysql", "u", "p", "h/erp")}))
    assert connector.url() == dsn("mysql+pymysql", "u", "p", "h/erp")
    connector = connector_for(source, Path("."), FakeSecrets({"erp_dsn": dsn("mysql+mysqldb", "u", "p", "h/erp")}))
    assert connector.url() == dsn("mysql+mysqldb", "u", "p", "h/erp")


# ── files connector ──────────────────────────────────────────────────────────

def test_files_discover_spanish_locale_csv_and_latin1(tmp_path):
    pytest.importorskip("pandas")
    pytest.importorskip("dlt")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "precios_1.csv").write_bytes("Producto;Precio;Año\nAzúcar;1.234,5;2026\n".encode("latin-1"))
    (tmp_path / "data" / "precios_2.csv").write_text("Producto;Precio;Año\nSal;3;2025\n")
    source = SourceConfig(name="planillas", type="files", files={"precios": "data/precios_*.csv"})
    [table] = connector_for(source, tmp_path, None).discover()
    assert table.name == "precios"
    assert [(c.name, c.logical_type) for c in table.columns] == [
        ("producto", "string"), ("precio", "number"), ("ano", "integer")
    ]


def test_files_reads_excel_sheets(tmp_path):
    pd = pytest.importorskip("pandas")
    pytest.importorskip("openpyxl")
    pytest.importorskip("dlt")
    with pd.ExcelWriter(tmp_path / "metas.xlsx") as writer:
        pd.DataFrame({"Mes": ["2026-01"], "Meta": [10]}).to_excel(writer, sheet_name="Resumen", index=False)
        pd.DataFrame({"Vendedor": ["Ana"], "Meta Mensual": [1.5]}).to_excel(writer, sheet_name="Metas", index=False)
    source = SourceConfig(name="planillas", type="files", files={"metas": "metas.xlsx"}, sheet="Metas")
    [table] = connector_for(source, tmp_path, None).discover()
    assert [(c.name, c.logical_type) for c in table.columns] == [("vendedor", "string"), ("meta_mensual", "number")]


def test_files_missing_glob_is_an_error(tmp_path):
    pytest.importorskip("pandas")
    source = SourceConfig(name="planillas", type="files", files={"metas": "nope/*.xlsx"})
    with pytest.raises(SourceError, match="no files match 'nope/\\*.xlsx'"):
        connector_for(source, tmp_path, None).discover()


# ── Google Sheets connector ──────────────────────────────────────────────────

def test_sheet_rows_become_records():
    values = [["Vendedor", "Meta", ""], ["Ana", 10, "x"], [], ["Luis"]]
    assert rows_to_records(values) == [{"Vendedor": "Ana", "Meta": 10}, {"Vendedor": "Luis", "Meta": None}]
    assert logical_type([1, 2, None]) == "integer"
    assert logical_type([1, 2.5]) == "number"
    assert logical_type([True, ""]) == "boolean"
    assert logical_type(["a", 1]) == "string"


def test_sheets_discover_with_mocked_api(monkeypatch):
    pytest.importorskip("dlt")
    source = SourceConfig(name="metas", type="google_sheets", secret="sa", spreadsheet="abc123")
    connector = connector_for(source, Path("."), FakeSecrets({"sa": "{}"}))
    calls = []

    def fake_get(path, **params):
        calls.append(path)
        if path == "":
            return {"sheets": [{"properties": {"title": "Metas 2026"}}]}
        return {"values": [["Vendedor", "Meta Mensual"], ["Ana", 10], ["Luis", 12]]}

    monkeypatch.setattr(connector, "_get", fake_get)
    [table] = connector.discover()
    assert table.name == "metas_2026"
    assert [(c.name, c.logical_type) for c in table.columns] == [("vendedor", "string"), ("meta_mensual", "integer")]
    assert calls == ["", "/values/Metas%202026"]


def test_sheets_bad_service_account_key(tmp_path):
    pytest.importorskip("google.auth")
    source = SourceConfig(name="metas", type="google_sheets", secret="sa", spreadsheet="abc123")
    connector = connector_for(source, tmp_path, FakeSecrets({"sa": '{"private_key": "nope"}'}))
    with pytest.raises(SourceError, match="secret 'sa': not a usable service account key") as e:
        connector.discover()
    assert "nope" not in str(e.value)


# ── ingestion (dlt → duckdb) ─────────────────────────────────────────────────

def _duckdb(tmp_path):
    dlt = pytest.importorskip("dlt")
    duckdb = pytest.importorskip("duckdb")
    path = tmp_path / "warehouse.duckdb"
    return dlt.destinations.duckdb(str(path)), lambda sql: duckdb.connect(str(path)).sql(sql).fetchall()


def test_ingest_sql_replaces_by_default_and_merges_incremental_tables(tmp_path):
    from hsl_datacore.ingest import ingest_source

    destination, query = _duckdb(tmp_path)
    dsn = _erp(tmp_path)
    secrets = FakeSecrets({"erp_dsn": dsn})
    run = {"client": _client(), "client_dir": tmp_path, "secrets": secrets, "destination": destination,
           "pipelines_dir": tmp_path / "pipelines"}

    for _ in range(2):
        result = ingest_source(source=_sql_source(), **run)
    assert result.schema == "raw_erp"
    assert result.rows == {"ventas": 2, "clientes": 1}
    assert query("select count(*) from raw_erp.ventas") == [(2,)]
    assert query("select codigo_cliente from raw_erp.ventas order by id_venta") == [("C1",), ("C2",)]

    incremental = _sql_source(incremental={"Ventas": "updated_at"})
    ingest_source(source=incremental, **run)
    con = sqlite3.connect(dsn.removeprefix("sqlite:///"))
    con.execute("update Ventas set Monto = 77, updated_at = '2026-03-01 00:00:00' where IdVenta = 2")
    con.commit()
    con.close()
    result = ingest_source(source=incremental, **run)
    assert result.rows["ventas"] == 1
    assert query("select id_venta, cast(monto as double) from raw_erp.ventas order by 1") == [(1, 100.5), (2, 77.0)]


def test_ingest_files(tmp_path):
    from hsl_datacore.ingest import ingest_source

    pytest.importorskip("pandas")
    destination, query = _duckdb(tmp_path)
    (tmp_path / "precios.csv").write_text("Producto;Precio\nA;10,5\nB;3\n")
    source = SourceConfig(name="planillas", type="files", files={"precios": "precios.csv"})
    for _ in range(2):
        ingest_source(_client(), tmp_path, source, FakeSecrets({}), destination, tmp_path / "pipelines")
    assert query("select producto, precio from raw_planillas.precios order by 1") == [("A", 10.5), ("B", 3.0)]


def test_ingest_unknown_incremental_table(tmp_path):
    from hsl_datacore.ingest import ingest_source

    destination, _ = _duckdb(tmp_path)
    secrets = FakeSecrets({"erp_dsn": _erp(tmp_path)})
    with pytest.raises(SourceError, match="incremental table\\(s\\) not found: Nope"):
        ingest_source(_client(), tmp_path, _sql_source(incremental={"Nope": "x"}), secrets, destination)


# ── CLI ──────────────────────────────────────────────────────────────────────

def _client_repo(tmp_path) -> Path:
    client_dir = tmp_path / "acme"
    write_artifacts(build_client_scaffold("acme", "ACME"), client_dir)
    client_file = client_dir / "client.yml"
    client_file.write_text(client_file.read_text().replace("provider: doppler", "provider: env"))
    return client_dir


def test_cli_add_source_drafts_contracts_that_validate(tmp_path, monkeypatch):
    pytest.importorskip("dlt")
    client_dir = _client_repo(tmp_path)
    monkeypatch.setenv("ERP_DSN", _erp(tmp_path))
    result = runner.invoke(app, ["add-source", str(client_dir), "sqlite", "--name", "erp", "-o", "tables=[Ventas]"])
    assert result.exit_code == 0, result.output
    assert load_client_config(client_dir).sources[0].model_extra == {"tables": ["Ventas"]}
    assert sorted(p.name for p in (client_dir / "contracts").glob("*.yml")) == ["stg_erp__ventas.yml"]

    result = runner.invoke(app, ["validate", str(client_dir)])
    assert result.exit_code == 0, result.output

    # re-running discovery keeps reviewed contracts
    (client_dir / "contracts" / "stg_erp__ventas.yml").write_text(
        (client_dir / "contracts" / "stg_erp__ventas.yml").read_text().replace("status: draft", "status: active")
    )
    result = runner.invoke(app, ["discover", str(client_dir), "erp"])
    assert result.exit_code == 0 and "kept existing" in result.output
    assert "status: active" in (client_dir / "contracts" / "stg_erp__ventas.yml").read_text()

    result = runner.invoke(app, ["add-source", str(client_dir), "sqlite", "--name", "erp"])
    assert result.exit_code == 1 and "already exists" in result.output


def test_cli_add_source_writes_nothing_when_invalid_or_unreachable(tmp_path, monkeypatch):
    client_dir = _client_repo(tmp_path)
    before = (client_dir / "client.yml").read_text()

    result = runner.invoke(app, ["add-source", str(client_dir), "files", "--name", "planillas", "-o", "fils=x"])
    assert result.exit_code == 1 and "fils: Extra inputs are not permitted" in result.output

    monkeypatch.delenv("ERP_DSN", raising=False)
    result = runner.invoke(app, ["add-source", str(client_dir), "postgres", "--name", "erp"])
    assert result.exit_code == 1 and "secret 'erp_dsn' not found" in result.output
    assert (client_dir / "client.yml").read_text() == before
    assert not list((client_dir / "contracts").glob("*.yml"))

    result = runner.invoke(app, ["add-source", str(client_dir), "postgres", "--name", "erp", "--no-discover"])
    assert result.exit_code == 0, result.output
    assert load_client_config(client_dir).sources[0].secret == "erp_dsn"
