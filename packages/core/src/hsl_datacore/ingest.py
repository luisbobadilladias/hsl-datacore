# src/hsl_datacore/ingest.py
"""
Ingestion: load a client's sources into the warehouse with dlt.

Each source gets its own dlt pipeline (`hsl_<client>_<source>`) and raw schema
(`raw_<source>`). Tables are replaced on every run unless the connector sets an
incremental cursor. dlt keeps incremental state in the warehouse itself, so a
run on a fresh machine continues where the last one stopped.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from hsl_datacore.clients.config import ClientConfig, SourceConfig
from hsl_datacore.secrets import SecretsProvider
from hsl_datacore.sources import SourceError, connector_for, quiet_dlt, raw_schema
from hsl_datacore.warehouses import warehouse_for

NAMING_CONVENTION = "hsl_datacore.sources.naming"


@dataclass
class IngestResult:
    source: str
    schema: str
    rows: dict[str, int] = field(default_factory=dict)  # raw table → rows loaded


def pipeline_name(client: ClientConfig, source: SourceConfig) -> str:
    return f"hsl_{client.id.replace('-', '_')}_{source.name}"


def ingest_source(
    client: ClientConfig,
    client_dir: Path,
    source: SourceConfig,
    secrets: SecretsProvider,
    destination: Any = None,
    pipelines_dir: Path | None = None,
) -> IngestResult:
    """
    Extract one source and load it into the client's warehouse (or `destination`,
    any dlt destination — tests use duckdb). Raises SourceError on failure.
    """
    quiet_dlt()
    try:
        import dlt
        from dlt.pipeline.exceptions import PipelineStepFailed
    except ImportError:
        raise SourceError("ingestion needs the ingest extra: pip install 'hsl-datacore[ingest]'") from None

    dlt.config["schema.naming"] = NAMING_CONVENTION
    connector = connector_for(source, client_dir, secrets)
    pipeline = dlt.pipeline(
        pipeline_name=pipeline_name(client, source),
        destination=destination or warehouse_for(client).dlt_destination(client, secrets),
        dataset_name=raw_schema(source.name),
        pipelines_dir=str(pipelines_dir) if pipelines_dir else None,
    )
    try:
        info = pipeline.run(connector.dlt_source())
        info.raise_on_failed_jobs()
    except PipelineStepFailed as e:
        # a connector's own SourceError, however deep dlt wrapped it, is the clearest message
        cause = e.__cause__ or e.exception
        while cause is not None and not isinstance(cause, SourceError):
            cause = cause.__cause__ or cause.__context__
        if cause is not None:
            raise SourceError(str(cause)) from None
        raise SourceError(f"source '{source.name}': {e.step} failed — {e.__cause__ or e.exception}") from None

    counts = pipeline.last_trace.last_normalize_info.row_counts if pipeline.last_trace else {}
    rows = {table: n for table, n in counts.items() if not table.startswith("_dlt")}
    return IngestResult(source=source.name, schema=raw_schema(source.name), rows=rows)
