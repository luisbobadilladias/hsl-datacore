# src/hsl_datacore/io/filesystem.py
from dataclasses import dataclass
from pathlib import Path

from hsl_datacore.artifacts import Artifact
from hsl_datacore.contracts.models import Contract
from hsl_datacore.registry import build_artifacts


@dataclass
class GeneratedFile:
    path: Path
    artifact_type: str


def write_artifacts(artifacts: list[Artifact], base_path: Path) -> list[GeneratedFile]:
    """Write artifacts under base_path and return what was written."""
    written: list[GeneratedFile] = []
    for artifact in artifacts:
        path = base_path / artifact.path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(artifact.content)
        written.append(GeneratedFile(path=path, artifact_type=artifact.artifact_type))
    return written


def write_project_files(
    contract: Contract,
    base_path: Path,
    full_project: bool = False,
) -> list[GeneratedFile]:
    """
    Write dbt + Airflow files and return a list of what was written.

    Args:
        full_project: also generate dbt_project.yml, profiles.yml, and
                      placeholder macros/ and tests/ directories.
    """
    return write_artifacts(build_artifacts(contract, full_project=full_project), base_path)
