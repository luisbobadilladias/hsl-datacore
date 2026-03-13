# src/hsl_datacore/contracts/models.py
"""
ODCS v3.1.0 contract model.
Spec: https://bitol-io.github.io/open-data-contract-standard/v3.1.0/
"""
from __future__ import annotations

from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class ODCSQuality(BaseModel):
    """Per-property or model-level quality check."""
    type: str           # e.g. "unique", "custom", "sql"
    query: Optional[str] = None


class ODCSProperty(BaseModel):
    """A column / field in an ODCS schema object."""
    model_config = ConfigDict(extra="allow")

    name: str
    type: str
    description: str = ""
    required: bool = False
    enum: Optional[List[str]] = None        # → accepted_values dbt test
    quality: List[ODCSQuality] = []         # e.g. [{type: unique}] → unique dbt test


class ODCSObject(BaseModel):
    """A table / document in an ODCS schema."""
    name: str
    type: str = "table"
    description: str = ""
    properties: List[ODCSProperty] = []


class ODCSServer(BaseModel):
    """Infrastructure / source configuration."""
    model_config = ConfigDict(extra="allow")  # allow non-standard fields

    type: str       # s3, postgres, kinesis, bigquery, …
    location: str   # path, connection string, stream ARN, …


class HSLExtensions(BaseModel):
    """
    HSL-specific fields not covered by ODCS.
    Stored under the x_hsl key in the contract YAML.
    """
    layer: Literal["raw", "staging", "intermediate", "mart"] = "staging"
    dbt_schema: str = "analytics"
    materialization: Literal["view", "table", "incremental"] = "view"
    schedule: str = "@daily"
    # Freshness SLA: raise alert if data is older than this many hours
    freshness_sla_hours: Optional[int] = None
    # Partitioning: column name to partition dbt incremental models by
    partition_by: Optional[str] = None


class Contract(BaseModel):
    """
    ODCS v3.1.0 data contract.
    Required: apiVersion, kind, id, status.
    """
    model_config = ConfigDict(populate_by_name=True)

    apiVersion: str
    kind: Literal["DataContract"]
    id: str
    status: Literal["proposed", "draft", "active", "deprecated", "retired"]
    name: str
    description: str = ""
    owner: str = ""
    owners: List[str] = []   # additional owners beyond the primary owner field
    tags: List[str] = []
    servers: Dict[str, ODCSServer] = {}
    schema_: List[ODCSObject] = Field(default=[], alias="schema")
    x_hsl: HSLExtensions = Field(default_factory=HSLExtensions)

    # ── convenience helpers used by generators ─────────────────────────

    @property
    def dataset_name(self) -> str:
        """Primary model name — first schema object, falls back to contract name."""
        if self.schema_:
            return self.schema_[0].name
        return self.name

    @property
    def primary_object(self) -> Optional[ODCSObject]:
        return self.schema_[0] if self.schema_ else None

    @property
    def primary_server(self) -> Optional[ODCSServer]:
        if self.servers:
            return next(iter(self.servers.values()))
        return None
