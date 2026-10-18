# src/hsl_datacore/io/filesystem.py
from dataclasses import dataclass
from pathlib import Path
from typing import List

from hsl_datacore.contracts.models import Contract
from hsl_datacore.generators.dbt import (
    generate_dbt_model_sql,
    generate_dbt_schema_yaml,
    generate_dbt_sources_yaml,
)
from hsl_datacore.generators.airflow import generate_airflow_dag
from hsl_datacore.generators.project import (
    generate_dbt_project_yml,
    generate_profiles_yml,
    generate_gitkeep,
)


@dataclass
class GeneratedFile:
    path: Path
    artifact_type: str


def write_project_files(
    contract: Contract,
    base_path: Path,
    full_project: bool = False,
) -> List[GeneratedFile]:
    """
    Write dbt + Airflow files and return a list of what was written.

    Args:
        full_project: also generate dbt_project.yml, profiles.yml, and
                      placeholder macros/ and tests/ directories.
    """
    dbt_path = base_path / "dbt"
    dbt_models_path = dbt_path / "models" / contract.x_hsl.layer
    airflow_dags_path = base_path / "airflow" / "dags"

    dbt_models_path.mkdir(parents=True, exist_ok=True)
    airflow_dags_path.mkdir(parents=True, exist_ok=True)

    written: List[GeneratedFile] = []

    # ── core artifacts (always generated) ──────────────────────────────
    sql_path = dbt_models_path / f"{contract.dataset_name}.sql"
    sql_path.write_text(generate_dbt_model_sql(contract))
    written.append(GeneratedFile(path=sql_path, artifact_type="dbt model SQL"))

    schema_path = dbt_models_path / f"{contract.dataset_name}_schema.yml"
    schema_path.write_text(generate_dbt_schema_yaml(contract))
    written.append(GeneratedFile(path=schema_path, artifact_type="dbt schema YAML"))

    sources_path = dbt_models_path / f"{contract.dataset_name}_sources.yml"
    sources_path.write_text(generate_dbt_sources_yaml(contract))
    written.append(GeneratedFile(path=sources_path, artifact_type="dbt sources YAML"))

    dag_path = airflow_dags_path / f"{contract.dataset_name}_dag.py"
    dag_path.write_text(generate_airflow_dag(contract))
    written.append(GeneratedFile(path=dag_path, artifact_type="Airflow DAG"))

    # ── full project scaffold (--full-project) ─────────────────────────
    if full_project:
        project_yml = dbt_path / "dbt_project.yml"
        project_yml.write_text(generate_dbt_project_yml(contract))
        written.append(GeneratedFile(path=project_yml, artifact_type="dbt_project.yml"))

        profiles_yml = base_path / "profiles.yml"
        profiles_yml.write_text(generate_profiles_yml(contract))
        written.append(GeneratedFile(path=profiles_yml, artifact_type="profiles.yml"))

        for placeholder_dir in ["macros", "tests", "seeds", "analyses", "snapshots"]:
            gitkeep = dbt_path / placeholder_dir / ".gitkeep"
            gitkeep.parent.mkdir(parents=True, exist_ok=True)
            gitkeep.write_text(generate_gitkeep())
            written.append(GeneratedFile(path=gitkeep, artifact_type=f"dbt {placeholder_dir}/"))

    return written
