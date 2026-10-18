# Current State (v1.0.0)

Snapshot of the codebase as of 2026-10-18, before the migration started. All 60 tests passed (44 core, 16 API). Items fixed since are marked *(fixed in step 0)*.

## How contracts flow today

1. A contract is an ODCS v3.1.0 YAML file. HSL-specific settings live under a top-level `x_hsl` key (layer, dbt_schema, materialization, schedule, freshness_sla_hours, partition_by).
2. `contracts/loader.load_contract()` parses it into the Pydantic `Contract` model.
3. Optional validation via `datacontract-cli` (`validate_contract`), soft-imported; not installed in the API Docker image, so `/contracts/validate` returns 501 there.
4. "Execution" is code generation only: one dbt model SQL, one dbt `schema.yml`, one Airflow DAG per contract. Nothing ingests data, runs dbt, or schedules anything.

## Modules

| Module | Role |
|---|---|
| `core/contracts` | ODCS model + loader + validation wrapper |
| `core/generators` | `dbt.py`, `airflow.py`, `project.py` (dbt scaffold) — f-string generators |
| `core/io/filesystem.py` | Writes generated files to an output tree |
| `core/cli` | Typer/Rich `hsl-datacore generate` |
| `api` | FastAPI: contract CRUD in SQLite, stateless + stored generation, GitHub PR creation |
| `ui` | Stock Data Contract Editor image; not connected to the API |

## Coupling points

- The CLI and three API routes import the dbt and Airflow generator functions directly. There is no plugin interface; adding a target means editing core, CLI and API.
- Source handling is an `if/elif` on `server.type` inside the Airflow generator (s3, postgres, kinesis, fallback).
- The output path layout (`dbt/models/<layer>/…`, `airflow/dags/…`) is duplicated in `io/filesystem.py`, the CLI `--dry-run` table, and the API PR endpoint.
- Deployment concerns (`schedule`, `dbt_schema`) live inside the contract, so a contract can't be reused across clients with different schedules or schemas.
- Generators only use the first schema object and the first server.

## Hardcoded values

- `profiles.yml` template: Postgres, `localhost`, `dbname: analytics`
- Airflow: `postgres_conn_id="postgres_default"`, `start_date=datetime(2024, 1, 1)`, retries
- API PR body links to a fixed GitHub URL
- *(fixed in step 0)* FastAPI app reports version `0.1.0` while the package is `1.0.0`
- *(fixed in step 0)* `colorama` is a declared dependency but unused

## Known bugs and gaps

- *(fixed in step 0)* **Generated dbt SQL doesn't compile:** `source()` is wrapped in `{% raw %}…{% endraw %}`, so dbt emits it literally. No `sources.yml` is generated either.
- `freshness_sla_hours` and `partition_by` are parsed but unused; `incremental` produces no incremental logic; column `type` is ignored.
- Airflow ingest tasks are stubs (`NotImplementedError` / SQL comment); no DAG runs dbt; `PostgresOperator` is deprecated.
- Only the `unique` ODCS quality rule is mapped.
- API: no auth, no contract versioning, `GET /contracts/{id}` doesn't return YAML, no migrations.
- *(fixed in step 0, except type checking)* No CI, lint, or type checking.
- **Contracts are not valid ODCS v3.1.0** (found in step 0): wrong `apiVersion` format, missing `version`, string `description`, `owner`/`x_hsl` top-level keys, `servers` as a map, `type`/`enum` on properties. See migration step 3.
- *(fixed in step 0)* `hsl-datacore generate <path>` failed: with one command Typer drops the subcommand name.
