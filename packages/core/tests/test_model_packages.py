import re
from pathlib import PurePosixPath

import pytest
import yaml
from typer.testing import CliRunner

from hsl_datacore.cli.main import app
from hsl_datacore.clients.config import ClientConfigError, PackageInput, parse_client_config
from hsl_datacore.clients.scaffold import build_client_scaffold
from hsl_datacore.contracts.loader import parse_contract
from hsl_datacore.docs import generate_data_dictionary
from hsl_datacore.generators.dbt import generate_dbt_schema_yaml
from hsl_datacore.io.filesystem import write_artifacts
from hsl_datacore.model_packages import available_packages, load_package, package_errors, resolve_columns
from hsl_datacore.registry import build_artifacts, build_client_artifacts
from hsl_datacore.sources import DiscoveredColumn, DiscoveredTable
from hsl_datacore.sources.drafts import draft_contract_yaml

runner = CliRunner()

PKG = "generic_erp_sales"
BASE = {
    "apiVersion": "hsl-datacore/v1", "kind": "Client", "id": "acme", "name": "ACME", "profile": "small",
    "sources": [{"name": "erp", "type": "postgres", "secret": "erp_dsn"}],
}
SALES_MAPPING = {
    "from": "erp.ventas_detalle",
    "columns": {"order_id": "nro_factura", "order_date": "fecha", "amount": "cantidad * precio"},
}


def _client(*inputs: dict, **overrides):
    packages = [{"name": PKG, "inputs": inputs[0] if inputs else {"sales_lines": SALES_MAPPING}}]
    return parse_client_config({**BASE, "packages": packages, **overrides})


def _draft(table: str, *columns: str, key: tuple[str, ...] = ()):
    """A client contract for raw table erp.<table> with these columns."""
    client = parse_client_config(BASE)
    discovered = DiscoveredTable(
        table, [DiscoveredColumn(c, "string", nullable=c not in key, primary_key=c in key) for c in columns]
    )
    return parse_contract(yaml.safe_load(draft_contract_yaml(client, client.sources[0], discovered)))


# ── the package itself ───────────────────────────────────────────────────────

def test_generic_erp_sales_is_registered_and_consistent():
    assert PKG in available_packages()
    pkg = load_package(PKG)
    assert pkg.version == "0.1.0"
    assert {n: s.required for n, s in pkg.inputs.items()} == {"sales_lines": True, "customers": False, "products": False}
    assert set(pkg.models) == {c.dataset_name for c in pkg.outputs}  # every model documented by an output contract

    allowed = set(pkg.model_names)
    for name, sql in pkg.models.items():
        refs = set(re.findall(r"ref\('([^']+)'\)", sql))
        assert refs and refs <= allowed, f"{name} refs {refs - allowed}"
        assert "source(" not in sql  # packages only read their inputs


def test_package_personal_data_is_declared():
    pkg = load_package(PKG)
    customers = {c.name: c for c in pkg.inputs["customers"].columns}
    assert customers["customer_document"].pii.category == "identifier"
    outputs = {c.dataset_name: c for c in pkg.outputs}
    by_customer = {p.name: p for p in outputs["sales_by_customer"].primary_object.properties}
    assert by_customer["customer_name"].pii is not None


# ── client.yml packages ──────────────────────────────────────────────────────

def test_package_input_shorthand_and_validation():
    assert PackageInput.model_validate("erp.clientes").from_ == "erp.clientes"
    assert PackageInput.model_validate("erp.clientes").columns == {}
    mapping = PackageInput.model_validate(SALES_MAPPING)
    assert (mapping.source, mapping.table) == ("erp", "ventas_detalle")
    with pytest.raises(ClientConfigError, match="must be '<source name>.<table>'"):
        _client({"sales_lines": "ventas"})


def test_resolve_columns():
    spec = load_package(PKG).inputs["sales_lines"]
    mapping = PackageInput.model_validate({**SALES_MAPPING, "columns": {**SALES_MAPPING["columns"], "currency": None}})

    # no client contract for the raw table: unmapped columns are taken by name
    columns, errors = resolve_columns(spec, mapping, None)
    assert errors == []
    assert columns["amount"] == "cantidad * precio" and columns["quantity"] == "quantity" and columns["currency"] is None

    # with one: unmapped optional columns it doesn't have become null
    columns, errors = resolve_columns(spec, mapping, _draft("ventas_detalle", "nro_factura", "fecha", "quantity"))
    assert errors == []
    assert columns["quantity"] == "quantity" and columns["unit_price"] is None

    bad = PackageInput.model_validate({"from": "erp.ventas_detalle", "columns": {"order_id": None, "amout": "x"}})
    _, errors = resolve_columns(spec, bad, _draft("ventas_detalle", "fecha"))
    assert errors[0].startswith("unknown column 'amout'")
    assert "required column 'order_id' is mapped to null" in errors[1]
    assert "required column 'order_date' is not a column of erp.ventas_detalle" in errors[2]


def test_package_errors():
    assert package_errors(_client(), []) == []

    errors = package_errors(_client({"sales_lines": "crm.ventas", "orders": "erp.x"}), [])
    assert f"client.yml: package '{PKG}': unknown input 'orders' (inputs: sales_lines, customers, products)" in errors
    assert f"client.yml: package '{PKG}': input 'sales_lines': 'crm' is not a source in client.yml" in errors

    assert package_errors(_client({"customers": "erp.clientes"}), []) == [
        f"client.yml: package '{PKG}': required input 'sales_lines' is not mapped"
    ]

    unknown = parse_client_config({**BASE, "packages": [{"name": "finance_pro"}]})
    assert "Unknown model_packages plugin 'finance_pro'" in package_errors(unknown, [])[0]

    clash = _draft("sales_daily", "x")
    clash = clash.model_copy(update={"schema_": [clash.primary_object.model_copy(update={"name": "sales_daily"})]})
    assert package_errors(_client(), [clash]) == [
        f"client.yml: package '{PKG}': model 'sales_daily' clashes with contract sales_daily"
    ]


# ── dbt artifacts ────────────────────────────────────────────────────────────

def _artifacts(client, contracts=()):
    return {str(a.path): a.content for a in build_client_artifacts(client, list(contracts), generators=["dbt"])}


def test_package_artifacts():
    base = f"dbt/models/packages/{PKG}"
    files = _artifacts(_client({"sales_lines": SALES_MAPPING, "customers": "erp.clientes"}))

    sales = files[f"{base}/inputs/{PKG}__sales_lines.sql"]
    assert "cast(nro_factura as {{ dbt.type_string() }}) as order_id" in sales
    assert "cast(cantidad * precio as {{ dbt.type_numeric() }}) as amount" in sales
    assert "cast(fecha as date) as order_date" in sales
    assert "cast(quantity as {{ dbt.type_numeric() }}) as quantity" in sales
    assert "FROM {{ source('erp', 'ventas_detalle') }}" in sales

    products = files[f"{base}/inputs/{PKG}__products.sql"]
    assert "WHERE 1 = 0" in products and "cast(null as {{ dbt.type_string() }}) as product_id" in products

    customers = yaml.safe_load(files[f"{base}/inputs/{PKG}__customers_schema.yml"])["models"][0]
    assert customers["name"] == f"{PKG}__customers"
    assert customers["columns"][0]["tests"] == ["not_null", "unique"]

    sources = yaml.safe_load(files[f"{base}/_{PKG}_sources.yml"])["sources"]
    assert sources == [{"name": "erp", "schema": "raw_erp", "tables": [{"name": "ventas_detalle"}, {"name": "clientes"}]}]

    assert files[f"{base}/sales_daily.sql"] == load_package(PKG).models["sales_daily"]
    daily = yaml.safe_load(files[f"{base}/sales_daily_schema.yml"])["models"][0]
    assert daily["columns"][0] == {"name": "order_date", "description": "Sale date", "tests": ["not_null", "unique"]}


def test_package_sources_skip_tables_a_client_contract_declares():
    files = _artifacts(_client(), [_draft("ventas_detalle", "nro_factura", "fecha", "cantidad", "precio")])
    assert f"dbt/models/packages/{PKG}/_{PKG}_sources.yml" not in files


def test_invalid_mapping_fails_generation():
    client = _client({"sales_lines": {"from": "erp.ventas_detalle", "columns": {"order_id": None}}})
    with pytest.raises(ValueError, match="required column 'order_id' is mapped to null"):
        _artifacts(client)


# ── composite primary keys ───────────────────────────────────────────────────

def test_composite_primary_key():
    contract = _draft("ventas_detalle", "nro_factura", "nro_linea", "fecha", key=("nro_factura", "nro_linea"))
    props = contract.primary_object.properties
    assert [(p.primaryKey, p.primaryKeyPosition) for p in props] == [(True, 1), (True, 2), (False, None)]
    assert contract.primary_object.primary_key == ["nro_factura", "nro_linea"]

    model = yaml.safe_load(generate_dbt_schema_yaml(contract))["models"][0]
    assert model["tests"] == [{"hsl_unique_combination": {"columns": ["nro_factura", "nro_linea"]}}]
    assert model["columns"][0]["tests"] == ["not_null"]  # not unique on its own
    assert "key: nro_factura + nro_linea" in generate_data_dictionary([contract])

    paths = [a.path for a in build_artifacts(contract, full_project=True, generators=["dbt"])]
    assert PurePosixPath("dbt/macros/hsl_unique_combination.sql") in paths


# ── CLI ──────────────────────────────────────────────────────────────────────

def _client_repo(tmp_path):
    client_dir = tmp_path / "acme"
    write_artifacts(build_client_scaffold("acme", "ACME"), client_dir)
    (client_dir / "contracts" / "stg_erp__ventas_detalle.yml").write_text(
        draft_contract_yaml(
            parse_client_config(BASE),
            parse_client_config(BASE).sources[0],
            DiscoveredTable("ventas_detalle", [DiscoveredColumn(c, "string") for c in ("nro_factura", "fecha")]),
        )
    )
    text = (client_dir / "client.yml").read_text().replace("sources: []", "sources: [{name: erp, type: postgres, secret: erp_dsn}]")
    text += yaml.safe_dump({"packages": [{"name": PKG, "inputs": {"sales_lines": SALES_MAPPING}}]}, sort_keys=False)
    (client_dir / "client.yml").write_text(text)
    return client_dir


def test_cli_generate_validate_and_docs_include_packages(tmp_path):
    client_dir = _client_repo(tmp_path)
    assert runner.invoke(app, ["validate", str(client_dir)]).exit_code == 0

    out = tmp_path / "out"
    result = runner.invoke(app, ["generate", str(client_dir), "--output", str(out), "--full-project", "-t", "dbt"])
    assert result.exit_code == 0, result.output
    assert (out / "dbt/models/packages" / PKG / "sales_monthly.sql").is_file()
    assert (out / "dbt/models/packages" / PKG / "inputs" / f"{PKG}__sales_lines.sql").is_file()

    result = runner.invoke(app, ["docs", str(client_dir), "--output", str(tmp_path / "docs")])
    assert result.exit_code == 0, result.output
    inventory = (tmp_path / "docs" / "pii_inventory.csv").read_text()
    assert "sales_by_customer,customer_name" in inventory


def test_cli_package_command():
    result = runner.invoke(app, ["package"])
    assert result.exit_code == 0 and PKG in result.output
    result = runner.invoke(app, ["package", PKG])
    assert result.exit_code == 0 and "sales_lines" in result.output and "is_cancelled" in result.output
    result = runner.invoke(app, ["package", "nope"])
    assert result.exit_code == 1 and "Unknown model_packages plugin 'nope'" in result.output
