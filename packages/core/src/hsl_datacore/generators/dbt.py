# src/hsl_datacore/generators/dbt.py
from pathlib import PurePosixPath
from typing import Any

from hsl_datacore.artifacts import DBT_MODEL_SQL, DBT_SCHEMA_YAML, DBT_SOURCES_YAML, Artifact
from hsl_datacore.contracts.models import Contract, ODCSProperty
from hsl_datacore.generators.project import generate_dbt_project_yml, generate_gitkeep, generate_schema_name_macro
from hsl_datacore.registry import GenerateContext
from hsl_datacore.sources import raw_schema
from hsl_datacore.warehouses import warehouse_for

DBT_PLACEHOLDER_DIRS = ["macros", "tests", "seeds", "analyses", "snapshots"]

# ODCS logicalType → portable SQL type. dbt's cross-database type macros keep the
# generated models warehouse-agnostic (Postgres, BigQuery, …); object/array stay uncast.
CAST_TYPES = {
    "string": "{{ dbt.type_string() }}",
    "integer": "{{ dbt.type_bigint() }}",
    "number": "{{ dbt.type_numeric() }}",
    "boolean": "{{ dbt.type_boolean() }}",
    "timestamp": "{{ dbt.type_timestamp() }}",
    "date": "date",
    "time": "time",
}


class DbtGenerator:
    """Generator plugin: dbt model, schema tests, and sources (+ project scaffold with full_project)."""

    name = "dbt"

    def generate(self, contract: Contract, ctx: GenerateContext) -> list[Artifact]:
        name = contract.dataset_name
        models = PurePosixPath("dbt", "models", contract.settings.layer)

        artifacts = [
            Artifact(models / f"{name}.sql", generate_dbt_model_sql(contract), DBT_MODEL_SQL),
            Artifact(models / f"{name}_schema.yml", generate_dbt_schema_yaml(contract), DBT_SCHEMA_YAML),
            Artifact(models / f"{name}_sources.yml", generate_dbt_sources_yaml(contract), DBT_SOURCES_YAML),
        ]

        # ── full project scaffold (--full-project) ─────────────────────
        if ctx.full_project:
            artifacts.append(
                Artifact(PurePosixPath("dbt", "dbt_project.yml"), generate_dbt_project_yml(contract), "dbt_project.yml")
            )
            schema = contract.settings.dbt_schema
            profiles = warehouse_for(ctx.client).dbt_profiles_yml(profile=schema, schema=schema)
            artifacts.append(Artifact(PurePosixPath("profiles.yml"), profiles, "profiles.yml"))
            artifacts.append(
                Artifact(
                    PurePosixPath("dbt", "macros", "generate_schema_name.sql"),
                    generate_schema_name_macro(),
                    "dbt schema naming macro",
                )
            )
            for placeholder_dir in DBT_PLACEHOLDER_DIRS:
                artifacts.append(
                    Artifact(
                        PurePosixPath("dbt", placeholder_dir, ".gitkeep"), generate_gitkeep(), f"dbt {placeholder_dir}/"
                    )
                )

        return artifacts


def _tests_for_property(prop: ODCSProperty) -> list[str | dict[str, Any]]:
    """
    Derive dbt tests from an ODCS property's attributes:
      required: true | primaryKey: true | {metric: nullValues, mustBe: 0}           → not_null
      {metric: invalidValues, arguments: {validValues: [...]}}                      → accepted_values
      unique: true | primaryKey: true | {metric: duplicateValues, mustBe: 0}        → unique
    """
    tests: list[str | dict[str, Any]] = []

    if prop.required or prop.primaryKey or prop.has_zero_rule("nullValues"):
        tests.append("not_null")

    valid_values = prop.valid_values
    if valid_values:
        tests.append({"accepted_values": {"values": valid_values}})

    if prop.unique or prop.primaryKey or prop.has_zero_rule("duplicateValues"):
        tests.append("unique")

    return tests


def _select_column(prop: ODCSProperty) -> str:
    sql_type = CAST_TYPES.get(prop.logicalType or "")
    return f"cast({prop.name} as {sql_type}) as {prop.name}" if sql_type else prop.name


def _source_ref(contract: Contract) -> tuple[str, str, str | None]:
    """(dbt source name, table, warehouse schema) the model reads from.

    With the `source` setting it's an ingested raw table (erp.ventas → raw_erp.ventas);
    otherwise a source named after the layer, with a table named after the model.
    """
    if contract.settings.source:
        source, table = contract.settings.source.split(".", 1)
        return source, table, raw_schema(source)
    return contract.settings.layer, contract.dataset_name, None


def generate_dbt_model_sql(contract: Contract) -> str:
    source, table, _ = _source_ref(contract)
    obj = contract.primary_object
    cols = ",\n    ".join([_select_column(p) for p in obj.properties]) if obj else ""
    return f"""{{{{ config(
    materialized='{contract.settings.materialization}',
    schema='{contract.settings.dbt_schema}'
) }}}}

SELECT
    {cols}
FROM {{{{ source('{source}', '{table}') }}}}
"""


def generate_dbt_sources_yaml(contract: Contract) -> str:
    """Generate the dbt sources.yml entry that the model's source() call resolves against."""
    source, table, schema = _source_ref(contract)
    lines: list[str] = []
    lines.append("version: 2")
    lines.append("")
    lines.append("sources:")
    lines.append(f"  - name: {source}")
    if schema:
        lines.append(f"    schema: {schema}")
    lines.append("    tables:")
    lines.append(f"      - name: {table}")
    lines.append(f'        description: "{contract.purpose}"')
    return "\n".join(lines) + "\n"


def generate_dbt_schema_yaml(contract: Contract) -> str:
    """Generate a dbt schema.yml for a single model, including column tests."""
    obj = contract.primary_object
    properties = obj.properties if obj else []

    lines: list[str] = []
    lines.append("version: 2")
    lines.append("")
    lines.append("models:")
    lines.append(f"  - name: {contract.dataset_name}")
    lines.append('    description: "Model generated by hsl-datacore"')
    lines.append("    columns:")

    for prop in properties:
        lines.append(f"      - name: {prop.name}")
        lines.append(f'        description: "{prop.description}"')
        tests = _tests_for_property(prop)
        if tests:
            lines.append("        tests:")
            for t in tests:
                if isinstance(t, str):
                    lines.append(f"          - {t}")
                else:
                    for test_name, test_body in t.items():
                        lines.append(f"          - {test_name}:")
                        if isinstance(test_body, dict):
                            for key, val in test_body.items():
                                if isinstance(val, list):
                                    lines.append(f"              {key}:")
                                    for item in val:
                                        lines.append(f"                - {item}")
                                else:
                                    lines.append(f"              {key}: {val}")

    return "\n".join(lines) + "\n"
