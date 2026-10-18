# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

hsl-datacore turns ODCS v3.1.0 data contracts (YAML) into dbt models, dbt schema tests, and Airflow DAGs. Python monorepo with two installable packages plus a UI stub:

- `packages/core` — `hsl-datacore` (Pydantic v2 models, generators, Typer/Rich CLI)
- `packages/api` — `hsl-datacore-api` (FastAPI + SQLModel/SQLite), depends on `hsl-datacore`
- `packages/ui` — no source; just runs the upstream `datacontract/editor` Docker image / `npx datacontract-editor`

`RUNBOOK.md` tracks v1.0.0 feature status. The platform is being restructured into a modular, plugin-based system: see `docs/` — `target-architecture.md` for the design, `migration-plan.md` for the incremental steps (update its checkboxes as steps land), and `decisions.md` for made/open decisions. Check `decisions.md` before choosing cloud provider, orchestrator, BI tool or secrets manager.

Use [Conventional Commits](https://www.conventionalcommits.org/) for commit messages (`feat:`, `fix:`, `docs:`, `chore:`, `test:`, `refactor:`, optional scope e.g. `feat(api):`).

## Commands

```bash
# Setup (from repo root; api needs core installed first)
pip install -e 'packages/core[dev,ingest]' -e 'packages/api[dev]'   # + [dbt] to use `run` for real

# Tests
pytest packages/core/tests/ packages/api/tests/ -v
cd packages/core && pytest tests/test_generators_dbt.py::test_name -v   # single test

# CLI
hsl-datacore generate packages/core/examples/contracts/ --output ./generated_project [--dry-run] [--full-project] [-v]
hsl-datacore generate <file-or-dir> --validate-only   # ODCS v3.1.0 JSON Schema check; exit 1 if any contract is invalid
hsl-datacore docs <file-or-dir> --output ./generated_docs   # data_dictionary.md + pii_inventory.csv (docs.py)
hsl-datacore new-client <dir> --name "…"                   # scaffold a client repo
hsl-datacore validate <client-dir-or-contracts>            # client.yml + contracts + cross-checks; exit 1 on errors
hsl-datacore bundle <client-dir>                           # deploy/ for the small profile (compose, cloud-init)
hsl-datacore add-source <client> postgres --name erp       # client.yml entry + draft contracts (needs [ingest])
hsl-datacore ingest <client>                               # dlt load into raw_<source>
hsl-datacore package [name]                                # list model packages / show inputs to map
hsl-datacore run <client>                                  # validate → ingest → generate → dbt build → bi → run log → notify (needs [ingest,dbt])
hsl-datacore bi <client>                                   # create/update Metabase dashboards from specs

# API
uvicorn hsl_api.main:app --reload --app-dir packages/api/src   # or after pip install -e; Swagger at /docs

# Docker: API on :8000, UI on :4173
docker compose up
```

Releases: bump `version` in both `pyproject.toml` files (+ the API's `hsl-datacore>=` floor), add a `CHANGELOG.md` entry, tag `vX.Y.Z` — client repos pin these tags.

Lint with `uvx ruff check packages` (config in `ruff.toml`; `ruff format` is not enforced). CI (`.github/workflows/ci.yml`) runs lint, pytest on Python 3.10 and 3.13, a `dbt compile` (dbt-duckdb) of the project generated from the example contracts, and `dbt-postgres`: add-source → `hsl-datacore run` (ingest, dbt build, run log, e-mail to a Mailpit service) on a real Postgres, including a failing run; and `bundle-compose`: `hsl-datacore bundle` → `docker compose up` → a run inside the runner container → dashboards checked through Metabase's API, backups, read-only role. Docker isn't available locally — the bundle is only proven in CI. Requires Python ≥ 3.10.

## Architecture

**Data flow:** YAML → `contracts/loader.load_contract()` → `Contract` (Pydantic) → generator plugins (discovered by `registry.py` from the `hsl_datacore.generators` entry-point group in `packages/core/pyproject.toml`) each return `list[Artifact]` (relative path + content + type) → `registry.build_artifacts()` concatenates them → written to disk (`io/filesystem.write_artifacts`), listed by the CLI `--dry-run`, or returned as JSON / committed to GitHub (API).

- **Contracts are strict ODCS v3.1.0.** `contracts/loader.parse_contract()` validates against the vendored official JSON Schema (`contracts/schema/`) *before* building the Pydantic model, raising `ContractError` with every error (`path: message`). The model (`contracts/models.py`) only types fields hsl-datacore uses (`extra="allow"`). hsl-datacore settings are ODCS `customProperties` with reserved camelCase names (`CONTRACT_SETTINGS`: layer, materialization, dbtSchema, schedule, freshnessSlaHours, partitionBy → `contract.settings`; column-level `pii` → `ODCSProperty.pii`). Never add top-level keys to contracts — the schema rejects them. The YAML key `schema` maps to the field `schema_` via alias. Generators only use the *first* schema object (`contract.primary_object` / `dataset_name`) and *first* server (`primary_server`) — multi-table contracts are not fully supported.
- **Generators** (`generators/dbt.py`, `airflow.py`, `project.py`) build output with f-strings, not templates or YAML dumpers. Watch brace escaping: `{{{{` emits `{{` for Jinja in dbt SQL. ODCS→dbt test mapping lives in `dbt._tests_for_property` (`required`/`primaryKey`/`nullValues` rule→`not_null`, `invalidValues` with `validValues`→`accepted_values`, `unique`/`primaryKey`/`duplicateValues` rule→`unique`). `ODCSServer.location` normalizes type-specific server fields (S3 `location`, Postgres host/port/database/schema, Kinesis `stream` customProperty). Airflow source stubs are chosen by `server.type` in `airflow._ingest_operator_block` (s3, postgres, kinesis, fallback EmptyOperator).
- **Output path layout** (`dbt/models/<layer>/<name>.sql`, `_schema.yml`, `_sources.yml`, `airflow/dags/<name>_dag.py`, full-project scaffold) is defined only inside each generator plugin's `generate()` (`DbtGenerator`, `AirflowGenerator`). Consumers must use the artifact list, never rebuild paths. A new target = a class with `name` + `generate(contract, ctx)` registered as an entry point; no CLI/API changes. Reinstall the package (`pip install -e`) after adding an entry point. The API's `GeneratedArtifacts.from_contract()` picks artifacts by their `artifact_type` constants.
- **API** calls core generators directly. `load_contract` only accepts a path, so routers write uploaded bytes to a temp file before parsing. Contracts are stored as raw YAML in `ContractRecord.yaml_content` (source of truth) keyed by the ODCS `id`; `POST /contracts` upserts. Tables are created at startup via `create_db_and_tables()` (no migrations). `DATABASE_URL` configures the DB; `GITHUB_TOKEN` enables `POST /contracts/{id}/pr` (PyGitHub, branch `data-contract/<name>`, timestamp suffix if it exists).
- `validate_contract(path)` returns `(passed, errors)` and never raises; the API's `hsl_api/parsing.py` wraps `parse_contract` for uploads (HTTP 422 with an `errors` list).

- **Clients** (`clients/`): a client lives in its *own* repo (`client.yml` + `contracts/`), never in this repo, which must stay generic because it may be forked. Every CLI command takes a path that `clients/workspace.resolve_workspace()` resolves to a contract file, a contracts directory, or a client directory; in a client directory `apply_client_defaults()` fills settings a contract doesn't set (detected via Pydantic `model_fields_set`). `check_workspace()` collects all errors rather than stopping at the first. `clients/scaffold.py` pins the platform via a VCS URL (`DEFAULT_PLATFORM_SOURCE`, overridable with `HSL_DATACORE_SOURCE`).
- **Secrets and warehouses** are plugins too (`hsl_datacore.secrets`: `env`, `doppler`; `hsl_datacore.warehouses`: `postgres`), looked up with `registry.plugin_class()`. Secret *names* live in `client.yml` (lowercase; `erp_dsn` ↔ `ERP_DSN` in env/Doppler); values only exist in memory. Generated files must never contain credentials — `profiles.yml` uses `env_var('HSL_PG_*')`, filled by `Warehouse.connection_env()`. Error messages must not echo secret values or DSNs.
- **Sources** (`sources/`, entry-point group `hsl_datacore.sources`, keyed by the source `type` in client.yml): a connector validates its options (extra keys of the source entry) with its `Config` model, `discover()`s tables for draft contracts (`sources/drafts.py`), and returns a `dlt_source()`; `ingest.py` owns the dlt pipeline and destination (`Warehouse.dlt_destination()`). dlt, drivers and pandas are the optional `ingest` extra — import them inside methods, never at module level, so `validate` works without them. Raw tables land in `raw_<source>`; contracts reference them with the `source` setting. Names go through `sources.normalize_name()` / `sources/naming.py` (dlt snake_case minus accents) so drafts match loaded tables. dlt's `sql_database` appends by default — the SQL connector sets `replace` unless a table is incremental.
- **Model packages** (`model_packages/`, group `hsl_datacore.model_packages`; the entry point is a *module* whose directory holds `package.yml`, `inputs/*.yml`, `models/*.sql`, `outputs/*.yml`). Package SQL refs inputs as `ref('<package>__<input>')` and may only use dbt cross-db macros; every model needs an output contract (a test checks this). Client-level generation goes through `registry.build_client_artifacts()` → generators' optional `generate_client(client, contracts, ctx)`; `DbtGenerator.generate_client` writes typed input models from the `client.yml` column mapping (`model_packages.resolve_columns`, shared with `validate`). Two `sources.yml` files must never declare the same table — package sources skip tables a client contract already declares.
- **Runtime** (`runtime.py`): `run_client()` never raises for a failing step — each step is wrapped by `_step()` and recorded (`RunResult.steps`); only "can't start" raises `RunError`. It regenerates the project into `<client>/.hsl/project` (paths must be absolute: dbt runs with cwd in the project), runs dbt as a subprocess (`dbt_command()`: same venv, else PATH), parses `target/run_results.json`, appends to `hsl_meta.run_log` via dlt, then notifies. Tests inject `dbt=[python, fake_dbt.py]` and a duckdb `destination`. Notifiers (`notifiers/`, group `hsl_datacore.notifiers`) mirror source connectors: options = extra keys validated by `Config`, credentials from `secret`. The SMTP module is `notifiers/smtp.py` — never name a module `email.py` (shadows the stdlib). In YAML never use `on` as a key (YAML 1.1 reads it as `true`).
- **Serving** (`serving/`, group `hsl_datacore.serving`: `metabase`): dashboard specs (YAML, native SQL that reads only `serving.*`/`hsl_meta.*`) live in a package's `dashboards/` or `serving/dashboards/`; `MetabaseServing.provision()` is idempotent via a description marker. `bundle.py` emits the `small` deploy/ files with f-strings like the generators; generated shell/compose may only reference secrets as `${VAR}`.
- Generated model SQL casts columns via dbt cross-db macros (`CAST_TYPES` in `generators/dbt.py`); keep model SQL warehouse-agnostic. CI's `dbt-postgres` job runs a real `dbt build`.
- CLI output goes through Rich: escape any user/contract-provided text with `rich.markup.escape`, or `[...]` in messages is eaten as markup.

## Testing notes

- GitGuardian monitors this repo: never commit credential-shaped strings (`scheme://user:pass@host`), not even fakes. Tests build them with `tests_support.dsn()`; CI uses a per-run password and assembles DSNs in a step.
- API tests (`packages/api/tests/test_routes.py`) use an in-memory SQLite `StaticPool` engine via `app.dependency_overrides[get_session]`, and deliberately don't use `TestClient` as a context manager (to avoid the lifespan touching the real DB). GitHub calls are mocked.
- API tests load fixture contracts from `packages/core/examples/contracts/`, so changing those examples can break API tests.
