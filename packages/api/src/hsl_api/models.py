# packages/api/src/hsl_api/models.py
from datetime import datetime, timezone
from typing import Optional

from sqlmodel import Field, SQLModel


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


class PRRequest(SQLModel):
    repo: str                          # "owner/repo"
    base_branch: str = "main"
    pr_title: Optional[str] = None     # auto-generated if omitted
    pr_body: Optional[str] = None


class PRResponse(SQLModel):
    pr_url: str
    branch: str
    files_committed: list[str]
