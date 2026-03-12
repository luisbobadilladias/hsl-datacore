# src/hsl_datacore/contracts/models.py
from pydantic import BaseModel, Field
from typing import List, Literal, Optional


class Column(BaseModel):
    name: str
    type: str
    nullable: bool = True


class QualityRule(BaseModel):
    type: Literal["not_null", "unique", "accepted_values"]
    columns: List[str]
    values: Optional[List[str]] = None  # required when type == "accepted_values"


class Source(BaseModel):
    type: Literal["s3_csv", "postgres", "kinesis"]
    path: str
    schedule: str  # cron for now


class Contract(BaseModel):
    dataset_name: str
    layer: Literal["raw", "staging", "mart"]
    owner: str
    source: Source

    # new dbt-specific fields
    dbt_schema: str = "analytics"  # logical dbt schema name
    materialization: Literal["view", "table", "incremental"] = "view"

    # internal name: columns, external YAML key: schema
    columns: List[Column] = Field(..., alias="schema")

    quality_rules: List[QualityRule] = []
    tags: List[str] = []

    class Config:
        allow_population_by_field_name = True