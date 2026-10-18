# src/hsl_datacore/contracts/models.py
"""
ODCS v3.1.0 contract model.
Spec: https://bitol-io.github.io/open-data-contract-standard/v3.1.0/

Contracts are validated against the official JSON Schema before they reach this
model (see loader.py), so the model only types the fields hsl-datacore uses and
lets everything else through.

hsl-datacore settings are ODCS customProperties with reserved names
(see CONTRACT_SETTINGS and PROPERTY_PII); any other customProperties are kept
but ignored, so clients can add their own.
"""
from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

# ── reserved customProperties ──────────────────────────────────────────────

# contract-level customProperty name → ContractSettings field
CONTRACT_SETTINGS = {
    "layer": "layer",
    "materialization": "materialization",
    "dbtSchema": "dbt_schema",
    "schedule": "schedule",
    "freshnessSlaHours": "freshness_sla_hours",
    "partitionBy": "partition_by",
    "source": "source",
}

SOURCE_REF = re.compile(r"^[a-z][a-z0-9_]{0,62}\.[A-Za-z0-9_]+$")

# property-level customProperty holding personal-data attributes
PROPERTY_PII = "pii"


class _ODCSModel(BaseModel):
    model_config = ConfigDict(extra="allow", populate_by_name=True)


class CustomProperty(_ODCSModel):
    property: str
    value: Any = None


def _custom(props: list[CustomProperty], name: str) -> Any:
    for p in props:
        if p.property == name:
            return p.value
    return None


class ODCSQuality(_ODCSModel):
    """A quality rule. Only `type: library` metrics are mapped to dbt tests today."""
    type: str = "library"           # library | sql | text | custom
    metric: str | None = None       # nullValues | missingValues | invalidValues | duplicateValues | rowCount
    arguments: dict[str, Any] = {}  # e.g. {validValues: [...]} for invalidValues
    mustBe: Any = None
    query: str | None = None        # type: sql


class PIIAttributes(BaseModel):
    """Personal-data attributes for one column (customProperty `pii`)."""
    model_config = ConfigDict(extra="forbid")

    category: str                   # identifier | contact | financial | health | …
    access: Literal["public", "internal", "restricted"] = "restricted"
    retention: str | None = None    # e.g. "5y", "18m"
    purpose: str | None = None


class ODCSProperty(_ODCSModel):
    """A column / field in an ODCS schema object."""
    name: str
    logicalType: str | None = None   # string | date | timestamp | number | integer | boolean | object | array
    physicalType: str | None = None
    description: str = ""
    required: bool = False
    unique: bool = False
    primaryKey: bool = False
    primaryKeyPosition: int | None = None  # order within a composite primary key
    classification: str | None = None
    quality: list[ODCSQuality] = []
    customProperties: list[CustomProperty] = []

    @property
    def pii(self) -> PIIAttributes | None:
        value = _custom(self.customProperties, PROPERTY_PII)
        return PIIAttributes.model_validate(value) if value is not None else None

    @property
    def valid_values(self) -> list[Any] | None:
        """Allowed values from an `invalidValues` rule with `validValues` (→ accepted_values)."""
        for q in self.quality:
            if q.metric == "invalidValues" and "validValues" in q.arguments:
                return list(q.arguments["validValues"])
        return None

    def has_zero_rule(self, metric: str) -> bool:
        """True if a library rule asserts `metric` must be 0 (e.g. nullValues, duplicateValues)."""
        return any(q.metric == metric and q.mustBe == 0 for q in self.quality)


class ODCSObject(_ODCSModel):
    """A table / document in an ODCS schema."""
    name: str
    physicalType: str = "table"
    description: str = ""
    properties: list[ODCSProperty] = []

    @property
    def primary_key(self) -> list[str]:
        """Primary key column names, in primaryKeyPosition order (several = composite key)."""
        keys = [p for p in self.properties if p.primaryKey]
        return [p.name for p in sorted(keys, key=lambda p: p.primaryKeyPosition or 0)]


class ODCSServer(_ODCSModel):
    """Infrastructure / source configuration; type-specific fields (location, host, …) are extras."""
    server: str
    type: str       # s3, postgres, kinesis, bigquery, …
    description: str = ""
    customProperties: list[CustomProperty] = []

    @property
    def location(self) -> str:
        """Human-readable pointer to the data, whatever the server type."""
        extra = self.model_extra or {}
        if "location" in extra:
            return str(extra["location"])
        if "host" in extra:
            return f"{extra['host']}:{extra.get('port', '')}/{extra.get('database', '')}.{extra.get('schema', '')}"
        stream = _custom(self.customProperties, "stream")
        if stream:
            return str(stream)
        return self.description


class ODCSDescription(_ODCSModel):
    purpose: str = ""
    usage: str = ""
    limitations: str = ""


class TeamMember(_ODCSModel):
    username: str
    name: str = ""
    role: str = ""


class Team(_ODCSModel):
    name: str = ""
    members: list[TeamMember] = []


class ContractSettings(BaseModel):
    """hsl-datacore settings, read from reserved contract-level customProperties."""
    model_config = ConfigDict(extra="forbid")

    layer: Literal["raw", "staging", "intermediate", "mart"] = "staging"
    dbt_schema: str = "analytics"
    materialization: Literal["view", "table", "incremental"] = "view"
    schedule: str = "@daily"
    # Freshness SLA: raise alert if data is older than this many hours
    freshness_sla_hours: int | None = None
    # Partitioning: column name to partition dbt incremental models by
    partition_by: str | None = None
    # Raw table the model reads, as `<source name>.<table>` (a client.yml source, ingested into raw_<source>)
    source: str | None = None

    @field_validator("source")
    @classmethod
    def _source_ref(cls, value: str | None) -> str | None:
        if value is not None and not SOURCE_REF.match(value):
            raise ValueError("must be '<source name>.<table>', e.g. erp.ventas")
        return value


class Contract(_ODCSModel):
    """
    ODCS v3.1.0 data contract.
    Required: apiVersion, kind, id, version, status.
    """
    apiVersion: str
    kind: Literal["DataContract"]
    id: str
    version: str
    status: str
    name: str
    description: ODCSDescription = Field(default_factory=ODCSDescription)
    team: Team = Field(default_factory=Team)
    tags: list[str] = []
    servers: list[ODCSServer] = []
    schema_: list[ODCSObject] = Field(default=[], alias="schema")
    customProperties: list[CustomProperty] = []
    settings: ContractSettings = Field(default_factory=ContractSettings, exclude=True)

    @model_validator(mode="after")
    def _read_settings(self) -> Contract:
        values = {
            field: p.value
            for p in self.customProperties
            if (field := CONTRACT_SETTINGS.get(p.property)) is not None
        }
        try:
            self.settings = ContractSettings(**values)
        except ValidationError as e:
            reverse = {v: k for k, v in CONTRACT_SETTINGS.items()}
            problems = "; ".join(
                f"customProperties.{reverse.get(str(err['loc'][0]), err['loc'][0])}: "
                f"{err['msg'].removeprefix('Value error, ')}"
                for err in e.errors()
            )
            raise ValueError(f"Invalid hsl-datacore setting — {problems}") from None
        return self

    # ── convenience helpers used by generators ─────────────────────────

    @property
    def owner(self) -> str:
        return self.team.name

    @property
    def purpose(self) -> str:
        return self.description.purpose

    @property
    def dataset_name(self) -> str:
        """Primary model name — first schema object, falls back to contract name."""
        if self.schema_:
            return self.schema_[0].name
        return self.name

    @property
    def primary_object(self) -> ODCSObject | None:
        return self.schema_[0] if self.schema_ else None

    @property
    def primary_server(self) -> ODCSServer | None:
        return self.servers[0] if self.servers else None
