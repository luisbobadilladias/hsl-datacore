# HSL DataCore — Implementation Runbook

**Version:** v0.2.0
**Last updated:** 2026-03-13

This monorepo contains three packages: `core`, `api`, and `ui`.
This runbook tracks outstanding work across all three.

---

## Status Key

- `[ ]` Not started
- `[~]` In progress
- `[x]` Done

---

## Completed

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
- `[x]` Rich CLI output — colored console, summary table
- `[x]` 40 passing tests (27 core + 13 API)
- `[x]` Monorepo structure (`packages/core`, `packages/api`, `packages/ui`)
- `[x]` FastAPI API — `GET /health`, `POST /contracts/validate`, `POST /generate`
- `[x]` API contract CRUD — `POST /contracts`, `GET /contracts`, `GET /contracts/{id}`, `DELETE /contracts/{id}`
- `[x]` API `POST /contracts/{id}/generate`
- `[x]` API storage — SQLModel + SQLite (configurable via `DATABASE_URL`)
- `[x]` API tests — 13 passing via httpx TestClient
- `[x]` Docker — `Dockerfile` for API + `docker-compose.yml` (API + UI)
- `[x]` UI stub (Data Contract Editor integration instructions)
- `[x]` Example contracts in ODCS format (customers_orders, products, orders_status)

---

## packages/core

### 1. CLI: Batch Input

**File:** `packages/core/src/hsl_datacore/cli/main.py`

- [ ] Accept a directory or glob of contract YAMLs (run generate on all)

---

### 2. Project Layout Generator

New module: `packages/core/src/hsl_datacore/generators/project.py`

- [ ] Generate `dbt_project.yml` from contract metadata
- [ ] Generate `dbt/macros/` placeholder
- [ ] Generate `dbt/tests/` placeholder
- [ ] Generate `profiles.yml` stub (dev target)
- [ ] Wire into `write_project_files()` behind `--full-project` flag

---

### 3. Contract Model Expansion (ODCS extensions)

**File:** `packages/core/src/hsl_datacore/contracts/models.py`

- [ ] `freshness_sla` — `max_hours: int` (in `HSLExtensions`)
- [ ] `partitioning` — partition column + type (in `HSLExtensions`)
- [ ] `owners` list — ODCS has a `team` section; map multiple owners

---

### 4. Additional Example Contracts

**Files:** `packages/core/examples/contracts/`

- [ ] `postgres` source example
- [ ] `kinesis` source example
- [ ] Contract with `freshness_sla` (once added to model)

---

### 5. Test Coverage Gaps

- [ ] Test for `write_project_files()` using `tmp_path` fixture
- [ ] Test CLI `generate` command (Typer test runner or subprocess)
- [ ] Test Pydantic raises on missing required ODCS fields (`apiVersion`, `kind`, etc.)

---

## packages/api

### 6. GitHub PR Automation

- [ ] `POST /contracts/{id}/pr` — open a GitHub PR with generated dbt + Airflow files
- [ ] GitHub token config via `GITHUB_TOKEN` environment variable
- [ ] Target repo + branch configurable per request body
- [ ] Create branch, commit generated files, open PR via PyGitHub

---

### 7. API: Storage Migrations

- [ ] Add Alembic for schema migrations (when model changes are needed)

---

## packages/ui

### 8. UI: Custom Wrapper

The Data Contract Editor works out of the box via `docker-compose up`.
When ready for a custom-branded experience:

- [ ] Scaffold Next.js or Vite + React app
- [ ] Embed Data Contract Editor as a component
- [ ] Add custom form fields for `x_hsl` extension block (layer, dbt_schema, materialization, schedule)
- [ ] Connect to API: wire "Generate" button to `POST /generate`
- [ ] Wire "Validate" button to `POST /contracts/validate`
- [ ] Show generated artifact preview (SQL, YAML, Python) in the UI

---

## Completion Order (Recommended)

1. **GitHub PR automation** — high value, enables end-to-end workflow
2. **Project layout generator** — useful for dbt onboarding
3. **Contract model expansion** — `freshness_sla`, partitioning
4. **CLI batch input** — power user feature
5. **UI custom wrapper** — last, after API is stable
