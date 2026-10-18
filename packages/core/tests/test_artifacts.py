from pathlib import Path, PurePosixPath

from hsl_datacore.artifacts import (
    AIRFLOW_DAG,
    DBT_MODEL_SQL,
    DBT_SCHEMA_YAML,
    DBT_SOURCES_YAML,
    artifacts_by_type,
)
from hsl_datacore.contracts.loader import load_contract
from hsl_datacore.generators.dbt import generate_dbt_model_sql
from hsl_datacore.registry import build_artifacts

BASE_DIR = Path(__file__).resolve().parents[1]


def _load(filename: str):
    return load_contract(BASE_DIR / "examples" / "contracts" / filename)


def test_core_artifacts_paths_are_relative_and_layer_scoped():
    contract = _load("events_kinesis.yml")
    by_type = artifacts_by_type(build_artifacts(contract))
    assert by_type[DBT_MODEL_SQL].path == PurePosixPath("dbt/models/raw/events_kinesis.sql")
    assert by_type[DBT_SCHEMA_YAML].path == PurePosixPath("dbt/models/raw/events_kinesis_schema.yml")
    assert by_type[DBT_SOURCES_YAML].path == PurePosixPath("dbt/models/raw/events_kinesis_sources.yml")
    assert by_type[AIRFLOW_DAG].path == PurePosixPath("airflow/dags/events_kinesis_dag.py")
    assert all(not a.path.is_absolute() for a in by_type.values())


def test_artifact_content_matches_generator():
    contract = _load("customers_orders.yml")
    by_type = artifacts_by_type(build_artifacts(contract))
    assert by_type[DBT_MODEL_SQL].content == generate_dbt_model_sql(contract)


def test_full_project_adds_scaffold():
    contract = _load("customers_orders.yml")
    core = build_artifacts(contract)
    full = build_artifacts(contract, full_project=True)
    assert full[: len(core)] == core
    extra = {str(a.path) for a in full[len(core):]}
    assert {"dbt/dbt_project.yml", "profiles.yml", "dbt/macros/.gitkeep", "dbt/snapshots/.gitkeep"} <= extra
