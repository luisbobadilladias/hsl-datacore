# src/hsl_datacore/contracts/models.py
from pydantic import BaseModel
from typing import List, Literal, Optional

class Column(BaseModel):
    name: str
    type: str
    nullable: bool = True

class QualityRule(BaseModel):
    type: Literal["not_null", "unique", "accepted_values"]
    columns: List[str]
    params: Optional[dict] = None

class Source(BaseModel):
    type: Literal["s3_csv", "postgres", "kinesis"]
    path: str
    schedule: str  # cron for now

class Contract(BaseModel):
    dataset_name: str
    layer: Literal["raw", "staging", "mart"]
    owner: str
    source: Source
    schema: List[Column]
    quality_rules: List[QualityRule] = []
    tags: List[str] = []