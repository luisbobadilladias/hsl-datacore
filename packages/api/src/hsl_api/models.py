# packages/api/src/hsl_api/models.py
from datetime import datetime, timezone

from sqlmodel import Field, SQLModel

from hsl_datacore.artifacts import (
    AIRFLOW_DAG,
    DBT_MODEL_SQL,
    DBT_SCHEMA_YAML,
    DBT_SOURCES_YAML,
    artifacts_by_type,
)
from hsl_datacore.contracts.models import Contract
from hsl_datacore.registry import build_artifacts


class ContractRecord(SQLModel, table=True):
    """Persisted ODCS contract — stored as raw YAML text."""
    id: str = Field(primary_key=True)           # ODCS contract id (e.g. urn:...)
    name: str
    status: str
    owner: str = ""
    yaml_content: str                            # raw YAML, source of truth
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


# ── Response schemas (not table=True) ──────────────────────────────────────

class ContractSummary(SQLModel):
    id: str
    name: str
    status: str
    owner: str
    created_at: datetime
    updated_at: datetime


class GeneratedArtifacts(SQLModel):
    dataset_name: str
    dbt_model_sql: str
    dbt_schema_yaml: str
    dbt_sources_yaml: str
    airflow_dag: str

    @classmethod
    def from_contract(cls, contract: Contract) -> "GeneratedArtifacts":
        by_type = artifacts_by_type(build_artifacts(contract))
        return cls(
            dataset_name=contract.dataset_name,
            dbt_model_sql=by_type[DBT_MODEL_SQL].content,
            dbt_schema_yaml=by_type[DBT_SCHEMA_YAML].content,
            dbt_sources_yaml=by_type[DBT_SOURCES_YAML].content,
            airflow_dag=by_type[AIRFLOW_DAG].content,
        )


class PRRequest(SQLModel):
    repo: str                          # "owner/repo"
    base_branch: str = "main"
    pr_title: str | None = None     # auto-generated if omitted
    pr_body: str | None = None


class PRResponse(SQLModel):
    pr_url: str
    branch: str
    files_committed: list[str]
