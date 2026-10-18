# src/hsl_datacore/generators/project.py
"""
Generates a full dbt project scaffold from an ODCS contract.
Used by the CLI --full-project flag.
"""
from hsl_datacore.contracts.models import Contract


def generate_dbt_project_yml(contract: Contract) -> str:
    schema = contract.settings.dbt_schema
    layer = contract.settings.layer
    mat = contract.settings.materialization
    return f"""\
name: '{schema}'
version: '1.0.0'
config-version: 2

profile: '{schema}'

model-paths: ['models']
macro-paths: ['macros']
test-paths: ['tests']
seed-paths: ['seeds']
analysis-paths: ['analyses']
snapshot-paths: ['snapshots']

target-path: 'target'
clean-targets:
  - 'target'
  - 'dbt_packages'

models:
  {schema}:
    {layer}:
      +materialized: {mat}
      +schema: {schema}
"""


def generate_schema_name_macro() -> str:
    """
    Use a model's custom schema as-is. dbt's default prefixes it with the target
    schema (`analytics_staging_analytics_staging`), which isn't what contracts mean.
    """
    return """\
{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- if custom_schema_name is none -%}{{ target.schema }}{%- else -%}{{ custom_schema_name | trim }}{%- endif -%}
{%- endmacro %}
"""


UNIQUE_COMBINATION_TEST = "hsl_unique_combination"


def generate_unique_combination_test() -> str:
    """Generic test for a composite primary key: no two rows share the same combination of columns."""
    return """\
{% test hsl_unique_combination(model, columns) %}
select {{ columns | join(', ') }}
from {{ model }}
group by {{ columns | join(', ') }}
having count(*) > 1
{% endtest %}
"""


def generate_gitkeep() -> str:
    return ""
