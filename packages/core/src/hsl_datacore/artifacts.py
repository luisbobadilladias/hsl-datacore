# src/hsl_datacore/artifacts.py
"""
Generated output as data: every generator result is an Artifact with a path
relative to the output root. The filesystem writer, CLI dry-run, and API all
consume the same list, so the output layout is defined only here.
"""
from dataclasses import dataclass
from pathlib import PurePosixPath

from hsl_datacore.contracts.models import Contract
from hsl_datacore.generators.airflow import generate_airflow_dag
from hsl_datacore.generators.dbt import (
    generate_dbt_model_sql,
    generate_dbt_schema_yaml,
    generate_dbt_sources_yaml,
)
from hsl_datacore.generators.project import (
    generate_dbt_project_yml,
    generate_gitkeep,
    generate_profiles_yml,
)

# artifact_type labels — also the keys the API uses to pick artifacts out of a list
DBT_MODEL_SQL = "dbt model SQL"
DBT_SCHEMA_YAML = "dbt schema YAML"
DBT_SOURCES_YAML = "dbt sources YAML"
AIRFLOW_DAG = "Airflow DAG"

DBT_PLACEHOLDER_DIRS = ["macros", "tests", "seeds", "analyses", "snapshots"]


@dataclass(frozen=True)
class Artifact:
    path: PurePosixPath  # relative to the output root
    content: str
    artifact_type: str


def build_artifacts(contract: Contract, full_project: bool = False) -> list[Artifact]:
    """
    All artifacts generated for one contract.

    Args:
        full_project: also generate dbt_project.yml, profiles.yml, and
                      placeholder macros/, tests/, … directories.
    """
    name = contract.dataset_name
    models = PurePosixPath("dbt", "models", contract.x_hsl.layer)

    # ── core artifacts (always generated) ──────────────────────────────
    artifacts = [
        Artifact(models / f"{name}.sql", generate_dbt_model_sql(contract), DBT_MODEL_SQL),
        Artifact(models / f"{name}_schema.yml", generate_dbt_schema_yaml(contract), DBT_SCHEMA_YAML),
        Artifact(models / f"{name}_sources.yml", generate_dbt_sources_yaml(contract), DBT_SOURCES_YAML),
        Artifact(PurePosixPath("airflow", "dags", f"{name}_dag.py"), generate_airflow_dag(contract), AIRFLOW_DAG),
    ]

    # ── full project scaffold (--full-project) ─────────────────────────
    if full_project:
        artifacts.append(
            Artifact(PurePosixPath("dbt", "dbt_project.yml"), generate_dbt_project_yml(contract), "dbt_project.yml")
        )
        artifacts.append(Artifact(PurePosixPath("profiles.yml"), generate_profiles_yml(contract), "profiles.yml"))
        for placeholder_dir in DBT_PLACEHOLDER_DIRS:
            artifacts.append(
                Artifact(PurePosixPath("dbt", placeholder_dir, ".gitkeep"), generate_gitkeep(), f"dbt {placeholder_dir}/")
            )

    return artifacts


def artifacts_by_type(artifacts: list[Artifact]) -> dict[str, Artifact]:
    return {a.artifact_type: a for a in artifacts}
