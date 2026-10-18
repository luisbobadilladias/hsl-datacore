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
pip install -e 'packages/core[dev]' -e 'packages/api[dev]'

# Tests
pytest packages/core/tests/ packages/api/tests/ -v
cd packages/core && pytest tests/test_generators_dbt.py::test_name -v   # single test

# CLI
hsl-datacore generate packages/core/examples/contracts/ --output ./generated_project [--dry-run] [--full-project] [-v]
hsl-datacore generate <file.yml> --validate-only   # needs Python 3.10+ and 'datacontract-cli[all]' (core's [validation] extra)

# API
uvicorn hsl_api.main:app --reload --app-dir packages/api/src   # or after pip install -e; Swagger at /docs

# Docker: API on :8000, UI on :4173
docker compose up
```

Lint with `uvx ruff check packages` (config in `ruff.toml`; `ruff format` is not enforced). CI (`.github/workflows/ci.yml`) runs lint, pytest on Python 3.10 and 3.13, and a `dbt compile` (dbt-duckdb) of the project generated from the example contracts. Requires Python ≥ 3.10.

## Architecture

**Data flow:** YAML → `contracts/loader.load_contract()` → `Contract` (Pydantic) → generator plugins (discovered by `registry.py` from the `hsl_datacore.generators` entry-point group in `packages/core/pyproject.toml`) each return `list[Artifact]` (relative path + content + type) → `registry.build_artifacts()` concatenates them → written to disk (`io/filesystem.write_artifacts`), listed by the CLI `--dry-run`, or returned as JSON / committed to GitHub (API).

- **`contracts/models.py`** is the central schema. HSL-specific config lives under the `x_hsl` key (`HSLExtensions`: layer, dbt_schema, materialization, schedule, freshness_sla_hours, partition_by). The YAML key `schema` maps to the field `schema_` via alias. Generators only use the *first* schema object (`contract.primary_object` / `dataset_name`) and *first* server (`primary_server`) — multi-table contracts are not fully supported.
- **Generators** (`generators/dbt.py`, `airflow.py`, `project.py`) build output with f-strings, not templates or YAML dumpers. Watch brace escaping: `{{{{` emits `{{` for Jinja in dbt SQL. ODCS→dbt test mapping lives in `dbt._tests_for_property` (`required`→`not_null`, `enum`→`accepted_values`, `quality: [{type: unique}]`→`unique`). Airflow source stubs are chosen by `server.type` in `airflow._ingest_operator_block` (s3, postgres, kinesis, fallback EmptyOperator).
- **Output path layout** (`dbt/models/<layer>/<name>.sql`, `_schema.yml`, `_sources.yml`, `airflow/dags/<name>_dag.py`, full-project scaffold) is defined only inside each generator plugin's `generate()` (`DbtGenerator`, `AirflowGenerator`). Consumers must use the artifact list, never rebuild paths. A new target = a class with `name` + `generate(contract, ctx)` registered as an entry point; no CLI/API changes. Reinstall the package (`pip install -e`) after adding an entry point. The API's `GeneratedArtifacts.from_contract()` picks artifacts by their `artifact_type` constants.
- **API** calls core generators directly. `load_contract` only accepts a path, so routers write uploaded bytes to a temp file before parsing. Contracts are stored as raw YAML in `ContractRecord.yaml_content` (source of truth) keyed by the ODCS `id`; `POST /contracts` upserts. Tables are created at startup via `create_db_and_tables()` (no migrations). `DATABASE_URL` configures the DB; `GITHUB_TOKEN` enables `POST /contracts/{id}/pr` (PyGitHub, branch `data-contract/<name>`, timestamp suffix if it exists).
- `validate_contract` soft-imports `datacontract-cli` and raises `RuntimeError` if missing; the CLI maps that to exit code 2 and the API to HTTP 501.

## Testing notes

- API tests (`packages/api/tests/test_routes.py`) use an in-memory SQLite `StaticPool` engine via `app.dependency_overrides[get_session]`, and deliberately don't use `TestClient` as a context manager (to avoid the lifespan touching the real DB). GitHub calls are mocked.
- API tests load fixture contracts from `packages/core/examples/contracts/`, so changing those examples can break API tests.
