# src/hsl_datacore/artifacts.py
"""
Generated output as data: every generator plugin returns Artifacts with paths
relative to the output root. The filesystem writer, CLI dry-run, and API all
consume the same list (see registry.build_artifacts).
"""
from dataclasses import dataclass
from pathlib import PurePosixPath

# artifact_type labels — also the keys the API uses to pick artifacts out of a list
DBT_MODEL_SQL = "dbt model SQL"
DBT_SCHEMA_YAML = "dbt schema YAML"
DBT_SOURCES_YAML = "dbt sources YAML"
AIRFLOW_DAG = "Airflow DAG"


@dataclass(frozen=True)
class Artifact:
    path: PurePosixPath  # relative to the output root
    content: str
    artifact_type: str


def artifacts_by_type(artifacts: list[Artifact]) -> dict[str, Artifact]:
    return {a.artifact_type: a for a in artifacts}
