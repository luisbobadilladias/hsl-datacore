# src/hsl_datacore/generators/dbt.py
import json
from pathlib import PurePosixPath
from typing import Any

from hsl_datacore.artifacts import DBT_MODEL_SQL, DBT_SCHEMA_YAML, DBT_SOURCES_YAML, Artifact
from hsl_datacore.clients.config import ClientConfig, PackageInput
from hsl_datacore.contracts.models import Contract, ODCSProperty
from hsl_datacore.generators.project import (
    UNIQUE_COMBINATION_TEST,
    generate_dbt_project_yml,
    generate_gitkeep,
    generate_schema_name_macro,
    generate_unique_combination_test,
)
from hsl_datacore.model_packages import PackageInputSpec, load_package, resolve_columns, source_contracts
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
    """Generator plugin: dbt model, schema tests, and sources (+ project scaffold with full_project),
    and per client its model packages (`generate_client`)."""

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
            artifacts.append(
                Artifact(
                    PurePosixPath("dbt", "macros", f"{UNIQUE_COMBINATION_TEST}.sql"),
                    generate_unique_combination_test(),
                    "dbt composite key test",
                )
            )
            for placeholder_dir in DBT_PLACEHOLDER_DIRS:
                artifacts.append(
                    Artifact(
                        PurePosixPath("dbt", placeholder_dir, ".gitkeep"), generate_gitkeep(), f"dbt {placeholder_dir}/"
                    )
                )

        return artifacts

    def generate_client(self, client: ClientConfig, contracts: list[Contract], ctx: GenerateContext) -> list[Artifact]:
        """The client's model packages: typed input models, sources, and the package models with their tests."""
        artifacts: list[Artifact] = []
        declared = set(source_contracts(contracts))  # raw tables a client contract already declares in sources.yml
        for pc in client.packages:
            package = load_package(pc.name)
            base = PurePosixPath("dbt", "models", "packages", package.name)
            new_sources: dict[str, list[str]] = {}

            for spec in package.inputs.values():
                model = package.input_model(spec.name)
                mapping = pc.inputs.get(spec.name)
                if mapping is None:
                    sql = generate_empty_input_sql(spec)
                else:
                    columns, errors = resolve_columns(spec, mapping, source_contracts(contracts).get(mapping.from_))
                    if errors:
                        raise ValueError(f"package '{pc.name}' input '{spec.name}': {'; '.join(errors)}")
                    sql = generate_input_sql(spec, mapping, columns)
                    if mapping.from_ not in declared:
                        declared.add(mapping.from_)
                        new_sources.setdefault(mapping.source, []).append(mapping.table)
                artifacts.append(Artifact(base / "inputs" / f"{model}.sql", sql, DBT_MODEL_SQL))
                artifacts.append(
                    Artifact(
                        base / "inputs" / f"{model}_schema.yml",
                        generate_dbt_schema_yaml(_renamed(spec.contract, model)),
                        DBT_SCHEMA_YAML,
                    )
                )

            if new_sources:
                artifacts.append(
                    Artifact(base / f"_{package.name}_sources.yml", generate_package_sources_yaml(new_sources), DBT_SOURCES_YAML)
                )
            for model, sql in package.models.items():
                artifacts.append(Artifact(base / f"{model}.sql", sql, DBT_MODEL_SQL))
            for contract in package.outputs:
                artifacts.append(
                    Artifact(base / f"{contract.dataset_name}_schema.yml", generate_dbt_schema_yaml(contract), DBT_SCHEMA_YAML)
                )
        return artifacts


def _renamed(contract: Contract, model: str) -> Contract:
    obj = contract.primary_object
    return contract.model_copy(update={"schema_": [obj.model_copy(update={"name": model})]}) if obj else contract


def _cast(expression: str | None, prop: ODCSProperty) -> str:
    sql_type = CAST_TYPES.get(prop.logicalType or "")
    expression = "null" if expression is None else expression
    return f"cast({expression} as {sql_type}) as {prop.name}" if sql_type else f"{expression} as {prop.name}"


def generate_input_sql(spec: PackageInputSpec, mapping: PackageInput, columns: dict[str, str | None]) -> str:
    """A package input from the client's raw table: columns renamed / computed and cast to the input contract."""
    cols = ",\n    ".join(_cast(columns[p.name], p) for p in spec.columns)
    return f"""-- {spec.name} for this client, mapped in client.yml from {mapping.from_}
{{{{ config(materialized='view') }}}}

SELECT
    {cols}
FROM {{{{ source('{mapping.source}', '{mapping.table}') }}}}
"""


def generate_empty_input_sql(spec: PackageInputSpec) -> str:
    """An optional input the client doesn't map: no rows, so the package's models still build."""
    cols = ",\n        ".join(_cast(None, p) for p in spec.columns)
    return f"""-- {spec.name} is not mapped in client.yml: empty, so the package's models still build
{{{{ config(materialized='view') }}}}

SELECT * FROM (
    SELECT
        {cols}
) AS empty_input
WHERE 1 = 0
"""


def generate_package_sources_yaml(tables: dict[str, list[str]]) -> str:
    lines = ["version: 2", "", "sources:"]
    for source, names in sorted(tables.items()):
        lines.append(f"  - name: {source}")
        lines.append(f"    schema: {raw_schema(source)}")
        lines.append("    tables:")
        lines.extend(f"      - name: {name}" for name in names)
    return "\n".join(lines) + "\n"


def _tests_for_property(prop: ODCSProperty, single_key: bool = True) -> list[str | dict[str, Any]]:
    """
    Derive dbt tests from an ODCS property's attributes:
      required: true | primaryKey: true | {metric: nullValues, mustBe: 0}           → not_null
      {metric: invalidValues, arguments: {validValues: [...]}}                      → accepted_values
      unique: true | primaryKey: true | {metric: duplicateValues, mustBe: 0}        → unique
    A column of a composite primary key (single_key=False) is not unique on its own;
    the key is tested as a whole by the model-level hsl_unique_combination test.
    """
    tests: list[str | dict[str, Any]] = []

    if prop.required or prop.primaryKey or prop.has_zero_rule("nullValues"):
        tests.append("not_null")

    valid_values = prop.valid_values
    if valid_values:
        tests.append({"accepted_values": {"values": valid_values}})

    if prop.unique or (prop.primaryKey and single_key) or prop.has_zero_rule("duplicateValues"):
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
    key = obj.primary_key if obj else []
    if len(key) > 1:
        lines.append("    tests:")
        lines.append(f"      - {UNIQUE_COMBINATION_TEST}:")
        lines.append(f"          columns: [{', '.join(key)}]")
    lines.append("    columns:")

    for prop in properties:
        lines.append(f"      - name: {prop.name}")
        lines.append(f"        description: {json.dumps(prop.description, ensure_ascii=False)}")
        tests = _tests_for_property(prop, single_key=len(key) <= 1)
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
