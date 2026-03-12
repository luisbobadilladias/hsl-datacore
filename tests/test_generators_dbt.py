from pathlib import Path

from hsl_datacore.contracts.loader import load_contract
from hsl_datacore.generators.dbt import (
    generate_dbt_model_sql,
    generate_dbt_schema_yaml,
)


BASE_DIR = Path(__file__).resolve().parents[1]


def test_generate_dbt_model_sql_contains_columns():
    contract_path = BASE_DIR / "examples" / "contracts" / "customers_orders.yml"
    contract = load_contract(contract_path)

    sql = generate_dbt_model_sql(contract)

    # basic sanity checks
    assert "SELECT" in sql
    assert "customer_id" in sql
    assert "order_id" in sql
    assert "FROM" in sql
    assert contract.dataset_name in sql


def test_generate_dbt_schema_yaml_uses_quality_rules():
    contract_path = BASE_DIR / "examples" / "contracts" / "customers_orders.yml"
    contract = load_contract(contract_path)

    schema_yaml = generate_dbt_schema_yaml(contract)

    # columns
    assert "customer_id" in schema_yaml
    assert "order_id" in schema_yaml

    # tests from quality_rules
    # not_null on customer_id, order_id, order_date
    assert "not_null" in schema_yaml
    # unique on order_id
    assert "unique" in schema_yaml

def test_products_contract_generates_tests():
    contract_path = BASE_DIR / "examples" / "contracts" / "products.yml"
    contract = load_contract(contract_path)

    schema_yaml = generate_dbt_schema_yaml(contract)

    # product_id should be not_null + unique
    assert "product_id" in schema_yaml
    assert "not_null" in schema_yaml
    assert "unique" in schema_yaml


def test_accepted_values_renders_valid_yaml():
    contract_path = BASE_DIR / "examples" / "contracts" / "orders_status.yml"
    contract = load_contract(contract_path)

    schema_yaml = generate_dbt_schema_yaml(contract)

    # accepted_values test present on status column
    assert "accepted_values" in schema_yaml
    assert "values" in schema_yaml
    # all allowed values appear
    for v in ("pending", "confirmed", "shipped", "delivered", "cancelled"):
        assert v in schema_yaml

    # must be parseable as valid YAML (not a Python dict repr)
    import yaml
    parsed = yaml.safe_load(schema_yaml)
    status_col = next(
        c for c in parsed["models"][0]["columns"] if c["name"] == "status"
    )
    av_test = next(t for t in status_col["tests"] if isinstance(t, dict))
    assert av_test["accepted_values"]["values"] == [
        "pending", "confirmed", "shipped", "delivered", "cancelled"
    ]


def test_accepted_values_model_parses_values_field():
    contract_path = BASE_DIR / "examples" / "contracts" / "orders_status.yml"
    contract = load_contract(contract_path)

    av_rule = next(r for r in contract.quality_rules if r.type == "accepted_values")
    assert av_rule.values == ["pending", "confirmed", "shipped", "delivered", "cancelled"]