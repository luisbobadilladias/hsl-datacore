# tests/test_filesystem.py
from pathlib import Path

import pytest

from hsl_datacore.contracts.loader import load_contract
from hsl_datacore.io.filesystem import write_project_files


BASE_DIR = Path(__file__).resolve().parents[1]


def _load(filename: str):
    return load_contract(BASE_DIR / "examples" / "contracts" / filename)


def test_write_project_files_creates_four_artifacts(tmp_path):
    contract = _load("customers_orders.yml")
    written = write_project_files(contract, tmp_path)
    assert len(written) == 4
    for f in written:
        assert f.path.exists()


def test_write_project_files_correct_paths(tmp_path):
    contract = _load("customers_orders.yml")
    written = write_project_files(contract, tmp_path)
    paths = {f.artifact_type: f.path for f in written}
    layer = contract.x_hsl.layer
    name = contract.dataset_name

    assert paths["dbt model SQL"] == tmp_path / "dbt" / "models" / layer / f"{name}.sql"
    assert paths["dbt schema YAML"] == tmp_path / "dbt" / "models" / layer / f"{name}_schema.yml"
    assert paths["dbt sources YAML"] == tmp_path / "dbt" / "models" / layer / f"{name}_sources.yml"
    assert paths["Airflow DAG"] == tmp_path / "airflow" / "dags" / f"{name}_dag.py"


def test_write_project_files_sql_content(tmp_path):
    contract = _load("customers_orders.yml")
    write_project_files(contract, tmp_path)
    sql = (tmp_path / "dbt" / "models" / "staging" / "customers_orders.sql").read_text()
    assert "customer_id" in sql
    assert "SELECT" in sql


def test_write_project_files_full_project(tmp_path):
    contract = _load("customers_orders.yml")
    written = write_project_files(contract, tmp_path, full_project=True)
    artifact_types = {f.artifact_type for f in written}

    assert "dbt_project.yml" in artifact_types
    assert "profiles.yml" in artifact_types
    assert "dbt macros/" in artifact_types

    assert (tmp_path / "dbt" / "dbt_project.yml").exists()
    assert (tmp_path / "profiles.yml").exists()
    assert (tmp_path / "dbt" / "macros" / ".gitkeep").exists()
    assert (tmp_path / "dbt" / "tests" / ".gitkeep").exists()


def test_full_project_dbt_project_yml_content(tmp_path):
    contract = _load("customers_orders.yml")
    write_project_files(contract, tmp_path, full_project=True)
    content = (tmp_path / "dbt" / "dbt_project.yml").read_text()
    assert contract.x_hsl.dbt_schema in content
    assert contract.x_hsl.materialization in content


def test_write_multiple_contracts_same_output(tmp_path):
    for filename in ("customers_orders.yml", "products.yml"):
        contract = _load(filename)
        write_project_files(contract, tmp_path)
    # both model files should exist
    staging = tmp_path / "dbt" / "models" / "staging"
    assert (staging / "customers_orders.sql").exists()
    assert (staging / "products.sql").exists()
