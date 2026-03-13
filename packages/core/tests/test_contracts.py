from pathlib import Path

import pytest
from pydantic import ValidationError

from hsl_datacore.contracts.loader import load_contract
from hsl_datacore.contracts.models import Contract, HSLExtensions, ODCSObject, ODCSServer


BASE_DIR = Path(__file__).resolve().parents[1]


def _load(filename: str) -> Contract:
    return load_contract(BASE_DIR / "examples" / "contracts" / filename)


# ── core field parsing ────────────────────────────────────────────────────────

def test_required_odcs_fields_present():
    c = _load("customers_orders.yml")
    assert c.apiVersion == "3.1.0"
    assert c.kind == "DataContract"
    assert c.id == "urn:datacontract:staging:customers_orders"
    assert c.status == "active"
    assert c.name == "customers_orders"


def test_x_hsl_extensions_parsed():
    c = _load("customers_orders.yml")
    assert c.x_hsl.layer == "staging"
    assert c.x_hsl.dbt_schema == "analytics_staging"
    assert c.x_hsl.materialization == "view"
    assert c.x_hsl.schedule == "0 3 * * *"


def test_convenience_properties():
    c = _load("customers_orders.yml")
    assert c.dataset_name == "customers_orders"
    assert c.primary_object is not None
    assert c.primary_object.name == "customers_orders"
    assert c.primary_server is not None
    assert c.primary_server.type == "s3"


def test_schema_properties_parsed():
    c = _load("customers_orders.yml")
    obj = c.primary_object
    names = [p.name for p in obj.properties]
    assert "customer_id" in names
    assert "order_id" in names
    assert "order_date" in names
    assert "total_amount" in names


def test_required_flag_on_properties():
    c = _load("customers_orders.yml")
    props = {p.name: p for p in c.primary_object.properties}
    assert props["customer_id"].required is True
    assert props["order_id"].required is True
    assert props["total_amount"].required is False


def test_quality_unique_on_property():
    c = _load("customers_orders.yml")
    props = {p.name: p for p in c.primary_object.properties}
    order_id_qualities = [q.type for q in props["order_id"].quality]
    assert "unique" in order_id_qualities


def test_enum_parsed_on_property():
    c = _load("orders_status.yml")
    props = {p.name: p for p in c.primary_object.properties}
    assert props["status"].enum == [
        "pending", "confirmed", "shipped", "delivered", "cancelled"
    ]


def test_tags_parsed():
    c = _load("customers_orders.yml")
    assert "staging" in c.tags
    assert "finance" in c.tags


def test_owner_parsed():
    c = _load("products.yml")
    assert c.owner == "data_team"


def test_products_materialization_is_table():
    c = _load("products.yml")
    assert c.x_hsl.materialization == "table"


# ── new model fields ──────────────────────────────────────────────────────────

def test_freshness_sla_hours_parsed():
    c = _load("events_kinesis.yml")
    assert c.x_hsl.freshness_sla_hours == 1


def test_partition_by_parsed():
    c = _load("events_kinesis.yml")
    assert c.x_hsl.partition_by == "event_date"


def test_owners_list_parsed():
    c = _load("users_postgres.yml")
    assert "data_team" in c.owners
    assert "backend_team" in c.owners


def test_freshness_sla_defaults_to_none():
    c = _load("customers_orders.yml")
    assert c.x_hsl.freshness_sla_hours is None


def test_partition_by_defaults_to_none():
    c = _load("customers_orders.yml")
    assert c.x_hsl.partition_by is None


def test_owners_defaults_to_empty():
    c = _load("customers_orders.yml")
    assert c.owners == []


# ── Pydantic validation ───────────────────────────────────────────────────────

def test_missing_api_version_raises():
    with pytest.raises(ValidationError):
        Contract(
            kind="DataContract",
            id="urn:x",
            status="active",
            name="test",
        )


def test_invalid_kind_raises():
    with pytest.raises(ValidationError):
        Contract(
            apiVersion="3.1.0",
            kind="NotAContract",
            id="urn:x",
            status="active",
            name="test",
        )


def test_invalid_status_raises():
    with pytest.raises(ValidationError):
        Contract(
            apiVersion="3.1.0",
            kind="DataContract",
            id="urn:x",
            status="unknown_status",
            name="test",
        )


def test_invalid_layer_raises():
    with pytest.raises(ValidationError):
        HSLExtensions(layer="warehouse")


def test_invalid_materialization_raises():
    with pytest.raises(ValidationError):
        HSLExtensions(materialization="ephemeral")
