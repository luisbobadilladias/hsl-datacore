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


def generate_profiles_yml(contract: Contract) -> str:
    schema = contract.settings.dbt_schema
    return f"""\
# profiles.yml — place this in ~/.dbt/ or set DBT_PROFILES_DIR
{schema}:
  target: dev
  outputs:
    dev:
      type: postgres           # TODO: update to your warehouse type
      host: localhost
      port: 5432
      user: "{{ env_var('DBT_USER') }}"
      password: "{{ env_var('DBT_PASSWORD') }}"
      dbname: analytics
      schema: {schema}
      threads: 4
"""


def generate_gitkeep() -> str:
    return ""
