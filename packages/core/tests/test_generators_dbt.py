from pathlib import Path

import yaml

from hsl_datacore.contracts.loader import load_contract
from hsl_datacore.generators.dbt import (
    generate_dbt_model_sql,
    generate_dbt_schema_yaml,
    generate_dbt_sources_yaml,
)

BASE_DIR = Path(__file__).resolve().parents[1]


def _load(filename: str):
    return load_contract(BASE_DIR / "examples" / "contracts" / filename)


def test_sql_contains_columns():
    contract = _load("customers_orders.yml")
    sql = generate_dbt_model_sql(contract)
    assert "SELECT" in sql
    assert "customer_id" in sql
    assert "order_id" in sql
    assert "FROM" in sql
    assert contract.dataset_name in sql


def test_sql_config_uses_settings():
    contract = _load("customers_orders.yml")
    sql = generate_dbt_model_sql(contract)
    assert "materialized='view'" in sql
    assert "schema='analytics_staging'" in sql
    assert "staging" in sql


def test_schema_yaml_columns_present():
    contract = _load("customers_orders.yml")
    schema_yaml = generate_dbt_schema_yaml(contract)
    assert "customer_id" in schema_yaml
    assert "order_id" in schema_yaml


def test_not_null_derived_from_required():
    contract = _load("customers_orders.yml")
    schema_yaml = generate_dbt_schema_yaml(contract)
    assert "not_null" in schema_yaml


def test_unique_derived_from_quality():
    contract = _load("customers_orders.yml")
    schema_yaml = generate_dbt_schema_yaml(contract)
    assert "unique" in schema_yaml


def test_products_generates_not_null_and_unique():
    contract = _load("products.yml")
    schema_yaml = generate_dbt_schema_yaml(contract)
    assert "product_id" in schema_yaml
    assert "not_null" in schema_yaml
    assert "unique" in schema_yaml


def test_accepted_values_renders_valid_yaml():
    contract = _load("orders_status.yml")
    schema_yaml = generate_dbt_schema_yaml(contract)

    assert "accepted_values" in schema_yaml
    assert "values" in schema_yaml
    for v in ("pending", "confirmed", "shipped", "delivered", "cancelled"):
        assert v in schema_yaml

    parsed = yaml.safe_load(schema_yaml)
    status_col = next(
        c for c in parsed["models"][0]["columns"] if c["name"] == "status"
    )
    av_test = next(t for t in status_col["tests"] if isinstance(t, dict))
    assert av_test["accepted_values"]["values"] == [
        "pending", "confirmed", "shipped", "delivered", "cancelled"
    ]


def test_products_materialization_table():
    contract = _load("products.yml")
    sql = generate_dbt_model_sql(contract)
    assert "materialized='table'" in sql


def test_sql_source_is_not_escaped_as_raw_jinja():
    contract = _load("customers_orders.yml")
    sql = generate_dbt_model_sql(contract)
    assert "{% raw %}" not in sql
    assert "{{ source('staging', 'customers_orders') }}" in sql


def test_sources_yaml_declares_source_used_by_model():
    contract = _load("customers_orders.yml")
    parsed = yaml.safe_load(generate_dbt_sources_yaml(contract))
    source = parsed["sources"][0]
    assert source["name"] == contract.settings.layer
    assert source["tables"][0]["name"] == contract.dataset_name


def test_users_postgres_tests_from_unique_and_valid_values():
    parsed = yaml.safe_load(generate_dbt_schema_yaml(_load("users_postgres.yml")))
    cols = {c["name"]: c.get("tests", []) for c in parsed["models"][0]["columns"]}
    assert cols["email"] == ["not_null", "unique"]
    assert cols["account_status"][0] == "not_null"
    assert cols["account_status"][1]["accepted_values"]["values"] == ["active", "inactive", "suspended", "deleted"]


def test_primary_key_and_zero_rules_map_to_tests():
    from hsl_datacore.contracts.models import ODCSProperty
    from hsl_datacore.generators.dbt import _tests_for_property

    assert _tests_for_property(ODCSProperty(name="id", primaryKey=True)) == ["not_null", "unique"]
    prop = ODCSProperty(
        name="code",
        quality=[
            {"type": "library", "metric": "nullValues", "mustBe": 0},
            {"type": "library", "metric": "duplicateValues", "mustBe": 0},
        ],
    )
    assert _tests_for_property(prop) == ["not_null", "unique"]
    lenient = ODCSProperty(name="code", quality=[{"type": "library", "metric": "nullValues", "mustBe": 5}])
    assert _tests_for_property(lenient) == []
