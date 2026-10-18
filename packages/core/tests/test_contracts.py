import copy
from pathlib import Path

import pytest
import yaml

from hsl_datacore.contracts.loader import ContractError, load_contract, parse_contract, validate_contract
from hsl_datacore.contracts.models import Contract

BASE_DIR = Path(__file__).resolve().parents[1]
CONTRACTS_DIR = BASE_DIR / "examples" / "contracts"
EXAMPLES = sorted(CONTRACTS_DIR.glob("*.yml"))


def _load(filename: str) -> Contract:
    return load_contract(CONTRACTS_DIR / filename)


def _raw(filename: str) -> dict:
    return yaml.safe_load((CONTRACTS_DIR / filename).read_text())


# ── ODCS v3.1.0 compliance ────────────────────────────────────────────────────

@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.name)
def test_every_example_is_valid_odcs(path):
    assert validate_contract(path) == (True, [])


def test_schema_violation_raises_with_path():
    data = _raw("customers_orders.yml")
    data["x_hsl"] = {"layer": "staging"}  # top-level extras are not allowed by ODCS
    with pytest.raises(ContractError) as exc:
        parse_contract(data)
    assert any("x_hsl" in e for e in exc.value.errors)


def test_missing_version_is_rejected():
    data = _raw("customers_orders.yml")
    del data["version"]
    with pytest.raises(ContractError, match="'version' is a required property"):
        parse_contract(data)


def test_wrong_api_version_format_is_rejected():
    data = _raw("customers_orders.yml")
    data["apiVersion"] = "3.1.0"
    with pytest.raises(ContractError, match="apiVersion"):
        parse_contract(data)


def test_validate_contract_reports_errors_without_raising(tmp_path):
    bad = tmp_path / "bad.yml"
    bad.write_text("apiVersion: v3.1.0\nkind: DataContract\n")
    passed, errors = validate_contract(bad)
    assert passed is False
    assert errors


def test_validate_contract_reports_invalid_yaml(tmp_path):
    bad = tmp_path / "bad.yml"
    bad.write_text("key: [unclosed\n")
    passed, errors = validate_contract(bad)
    assert passed is False
    assert errors[0].startswith("invalid YAML")


# ── core field parsing ────────────────────────────────────────────────────────

def test_required_odcs_fields_present():
    c = _load("customers_orders.yml")
    assert c.apiVersion == "v3.1.0"
    assert c.kind == "DataContract"
    assert c.id == "urn:datacontract:staging:customers_orders"
    assert c.version == "1.0.0"
    assert c.status == "active"
    assert c.name == "customers_orders"
    assert c.purpose == "Customer order records from raw S3 CSV source"


def test_convenience_properties():
    c = _load("customers_orders.yml")
    assert c.dataset_name == "customers_orders"
    assert c.primary_object.name == "customers_orders"
    assert c.primary_server.type == "s3"
    assert c.primary_server.location == "s3://company-raw/customers/orders.csv"


def test_schema_properties_parsed():
    c = _load("customers_orders.yml")
    props = {p.name: p for p in c.primary_object.properties}
    assert set(props) >= {"customer_id", "order_id", "order_date", "total_amount"}
    assert props["customer_id"].required is True
    assert props["total_amount"].required is False
    assert props["total_amount"].logicalType == "number"
    assert props["order_id"].unique is True


def test_valid_values_from_invalid_values_rule():
    c = _load("orders_status.yml")
    props = {p.name: p for p in c.primary_object.properties}
    assert props["status"].valid_values == ["pending", "confirmed", "shipped", "delivered", "cancelled"]
    assert props["order_id"].valid_values is None


def test_tags_parsed():
    c = _load("customers_orders.yml")
    assert {"staging", "finance"} <= set(c.tags)


def test_owner_is_team_name():
    assert _load("products.yml").owner == "data_team"


def test_team_members_parsed():
    c = _load("users_postgres.yml")
    assert [m.username for m in c.team.members] == ["data_team", "backend_team"]
    assert _load("customers_orders.yml").team.members == []


# ── server shapes ─────────────────────────────────────────────────────────────

def test_postgres_server_location_from_host_fields():
    assert _load("users_postgres.yml").primary_server.location == "prod-db.internal:5432/app.public"


def test_kinesis_server_location_from_stream_property():
    loc = _load("events_kinesis.yml").primary_server.location
    assert loc == "arn:aws:kinesis:us-east-1:123456789:stream/user-events"


# ── hsl-datacore settings (reserved customProperties) ─────────────────────────

def test_settings_read_from_custom_properties():
    s = _load("customers_orders.yml").settings
    assert s.layer == "staging"
    assert s.dbt_schema == "analytics_staging"
    assert s.materialization == "view"
    assert s.schedule == "0 3 * * *"


def test_optional_settings():
    s = _load("events_kinesis.yml").settings
    assert s.freshness_sla_hours == 1
    assert s.partition_by == "event_date"
    s = _load("customers_orders.yml").settings
    assert s.freshness_sla_hours is None
    assert s.partition_by is None


def test_settings_default_when_absent():
    data = _raw("customers_orders.yml")
    del data["customProperties"]
    s = parse_contract(data).settings
    assert (s.layer, s.materialization, s.dbt_schema, s.schedule) == ("staging", "view", "analytics", "@daily")


def test_unknown_custom_properties_are_ignored():
    data = _raw("customers_orders.yml")
    data["customProperties"].append({"property": "clientCostCenter", "value": "CC-12"})
    assert parse_contract(data).settings.layer == "staging"


@pytest.mark.parametrize(("prop", "value"), [("layer", "warehouse"), ("materialization", "ephemeral")])
def test_invalid_setting_names_the_custom_property(prop, value):
    data = _raw("customers_orders.yml")
    data["customProperties"] = [{"property": prop, "value": value}]
    with pytest.raises(ContractError, match=f"customProperties.{prop}"):
        parse_contract(data)


# ── PII ───────────────────────────────────────────────────────────────────────

def test_pii_attributes_parsed():
    props = {p.name: p for p in _load("users_postgres.yml").primary_object.properties}
    email = props["email"]
    assert email.classification == "restricted"
    assert email.pii.category == "contact"
    assert email.pii.access == "restricted"
    assert email.pii.retention == "5y"
    assert props["user_id"].pii is None


def test_pii_rejects_unknown_fields():
    data = copy.deepcopy(_raw("users_postgres.yml"))
    email = next(p for p in data["schema"][0]["properties"] if p["name"] == "email")
    email["customProperties"][0]["value"]["retencion"] = "5y"
    prop = next(p for p in parse_contract(data).primary_object.properties if p.name == "email")
    with pytest.raises(ValueError):
        _ = prop.pii


def test_model_errors_name_the_field():
    data = _raw("customers_orders.yml")
    del data["name"]  # optional in ODCS, required by hsl-datacore
    with pytest.raises(ContractError, match="name: Field required"):
        parse_contract(data)
