# src/hsl_datacore/io/filesystem.py
from pathlib import Path
from hsl_datacore.contracts.models import Contract
from hsl_datacore.generators.dbt import (
    generate_dbt_model_sql,
    generate_dbt_schema_yaml,
)
from hsl_datacore.generators.airflow import generate_airflow_dag

def write_project_files(contract: Contract, base_path: Path) -> None:
    dbt_models_path = base_path / "dbt" / "models" / contract.x_hsl.layer
    airflow_dags_path = base_path / "airflow" / "dags"

    dbt_models_path.mkdir(parents=True, exist_ok=True)
    airflow_dags_path.mkdir(parents=True, exist_ok=True)

    # dbt model
    (dbt_models_path / f"{contract.dataset_name}.sql").write_text(
        generate_dbt_model_sql(contract)
    )

    # dbt schema.yml
    (dbt_models_path / f"{contract.dataset_name}_schema.yml").write_text(
        generate_dbt_schema_yaml(contract)
    )

    # airflow dag
    (airflow_dags_path / f"{contract.dataset_name}_dag.py").write_text(
        generate_airflow_dag(contract)
    )