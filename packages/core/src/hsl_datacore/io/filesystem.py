# src/hsl_datacore/io/filesystem.py
from dataclasses import dataclass
from pathlib import Path
from typing import List

from hsl_datacore.contracts.models import Contract
from hsl_datacore.generators.dbt import generate_dbt_model_sql, generate_dbt_schema_yaml
from hsl_datacore.generators.airflow import generate_airflow_dag


@dataclass
class GeneratedFile:
    path: Path
    artifact_type: str


def write_project_files(contract: Contract, base_path: Path) -> List[GeneratedFile]:
    """Write dbt + Airflow files and return a list of what was written."""
    dbt_models_path = base_path / "dbt" / "models" / contract.x_hsl.layer
    airflow_dags_path = base_path / "airflow" / "dags"

    dbt_models_path.mkdir(parents=True, exist_ok=True)
    airflow_dags_path.mkdir(parents=True, exist_ok=True)

    written: List[GeneratedFile] = []

    sql_path = dbt_models_path / f"{contract.dataset_name}.sql"
    sql_path.write_text(generate_dbt_model_sql(contract))
    written.append(GeneratedFile(path=sql_path, artifact_type="dbt model SQL"))

    schema_path = dbt_models_path / f"{contract.dataset_name}_schema.yml"
    schema_path.write_text(generate_dbt_schema_yaml(contract))
    written.append(GeneratedFile(path=schema_path, artifact_type="dbt schema YAML"))

    dag_path = airflow_dags_path / f"{contract.dataset_name}_dag.py"
    dag_path.write_text(generate_airflow_dag(contract))
    written.append(GeneratedFile(path=dag_path, artifact_type="Airflow DAG"))

    return written
