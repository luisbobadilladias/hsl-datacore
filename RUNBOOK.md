# hsl-datacore — Implementation Runbook

**Version:** v1.0.0
**Last updated:** 2026-03-13

This monorepo contains three packages: `core`, `api`, and `ui`.

---

## Status Key

- `[ ]` Not started
- `[~]` In progress
- `[x]` Done

---

## Completed (v1.0.0)

### packages/core

- `[x]` ODCS v3.1.0 contract model (Pydantic v2)
- `[x]` ODCS contract loader
- `[x]` datacontract-cli integration for `--validate-only`
- `[x]` dbt SQL generator (config block + SELECT)
- `[x]` dbt schema.yml generator with tests from ODCS properties
- `[x]` `accepted_values` derived from `enum` field
- `[x]` `not_null` derived from `required: true`
- `[x]` `unique` derived from `quality: [{type: unique}]`
- `[x]` Airflow DAG generator — `default_args`, source stubs (s3, postgres, kinesis), task chain
- `[x]` CLI `--validate-only` flag
- `[x]` CLI `--dry-run` flag
- `[x]` CLI `-v` / `--verbose` flag
- `[x]` CLI `--full-project` flag — generates dbt_project.yml, profiles.yml, macro/test scaffolding
- `[x]` CLI batch input — accepts a directory or glob, processes all `.yml` contracts
- `[x]` Rich CLI output — colored console, summary tables, separator rules
- `[x]` Contract model: `freshness_sla_hours` (HSLExtensions)
- `[x]` Contract model: `partition_by` (HSLExtensions)
- `[x]` Contract model: `owners` list (Contract)
- `[x]` Project layout generator (`generators/project.py`) — `dbt_project.yml`, `profiles.yml`, `.gitkeep` placeholders
- `[x]` Example contracts: `customers_orders.yml`, `products.yml`, `orders_status.yml`, `events_kinesis.yml`, `users_postgres.yml`
- `[x]` 44 passing tests (contracts, filesystem, dbt generator, airflow generator)

### packages/api

- `[x]` FastAPI API — `GET /health`, `POST /contracts/validate`, `POST /generate`
- `[x]` API contract CRUD — `POST /contracts`, `GET /contracts`, `GET /contracts/{id}`, `DELETE /contracts/{id}`
- `[x]` API `POST /contracts/{id}/generate`
- `[x]` API `POST /contracts/{id}/pr` — GitHub PR automation via PyGitHub
- `[x]` GitHub token config via `GITHUB_TOKEN` environment variable
- `[x]` PR: create branch `data-contract/{name}`, commit artifacts, open PR
- `[x]` API storage — SQLModel + SQLite (configurable via `DATABASE_URL`)
- `[x]` API tests — 16 passing via httpx TestClient (including PR endpoint mock)

### Infrastructure

- `[x]` Docker — `Dockerfile` for API + `docker-compose.yml` (API + UI)
- `[x]` UI stub (Data Contract Editor integration instructions)
- `[x]` Monorepo structure (`packages/core`, `packages/api`, `packages/ui`)

---

## Post-v1.0 Ideas

### packages/api

#### Storage Migrations
- [ ] Add Alembic for schema migrations (when model changes are needed)

### packages/ui

#### Custom Wrapper
- [ ] Scaffold Next.js or Vite + React app
- [ ] Embed Data Contract Editor as a component
- [ ] Add custom form fields for `x_hsl` extension block
- [ ] Connect to API: wire "Generate" button to `POST /generate`
- [ ] Wire "Validate" button to `POST /contracts/validate`
- [ ] Show generated artifact preview (SQL, YAML, Python) in the UI

### packages/core

#### Additional Quality Rules
- [ ] `freshness` rule → Airflow SLA operator
- [ ] Cross-column relationships → dbt `relationships` test
