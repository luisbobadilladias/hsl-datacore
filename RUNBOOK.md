# HSL DataCore — Implementation Runbook

**Version:** v0.2.0
**Last updated:** 2026-03-12

This monorepo contains three packages: `core`, `api`, and `ui`.
This runbook tracks outstanding work across all three.

---

## Status Key

- `[ ]` Not started
- `[~]` In progress
- `[x]` Done

---

## Completed

- `[x]` ODCS v3.1.0 contract model (Pydantic)
- `[x]` ODCS contract loader
- `[x]` datacontract-cli integration for `--validate-only`
- `[x]` dbt SQL generator (config block + SELECT)
- `[x]` dbt schema.yml generator with tests from ODCS properties
- `[x]` `accepted_values` derived from `enum` field
- `[x]` `not_null` derived from `required: true`
- `[x]` `unique` derived from `quality: [{type: unique}]`
- `[x]` Airflow DAG generator — `default_args`, source stubs (s3, postgres, kinesis), task chain
- `[x]` CLI `--validate-only` flag
- `[x]` 27 passing tests across contracts, dbt, and Airflow
- `[x]` Monorepo structure (`packages/core`, `packages/api`, `packages/ui`)
- `[x]` FastAPI stub (`/health`, `/contracts/validate`, `/generate`)
- `[x]` UI stub (Data Contract Editor integration instructions)
- `[x]` Example contracts in ODCS format (customers_orders, products, orders_status)

---

## packages/core

### 1. Rich CLI Output

**File:** `packages/core/src/hsl_datacore/cli/main.py`

`rich` and `colorama` are already in dependencies but unused.

- [ ] Replace `typer.echo()` with `rich.console.Console` calls
- [ ] Colored success / warning / error messages
- [ ] Summary table of files generated (path, artifact type)
- [ ] Surface Pydantic / ODCS validation errors in readable format

---

### 2. CLI: Additional Flags

- [ ] `--dry-run` — print what would be generated without writing files
- [ ] `--verbose` / `-v` — debug output (show parsed contract fields)
- [ ] Batch input — accept a directory or glob of contract YAMLs

---

### 3. Project Layout Generator

New module: `packages/core/src/hsl_datacore/generators/project.py`

- [ ] Generate `dbt_project.yml` from contract metadata
- [ ] Generate `dbt/macros/` placeholder
- [ ] Generate `dbt/tests/` placeholder
- [ ] Generate `profiles.yml` stub (dev target)
- [ ] Wire into `write_project_files()` behind `--full-project` flag

---

### 4. Contract Model Expansion (ODCS extensions)

**File:** `packages/core/src/hsl_datacore/contracts/models.py`

All additions go into `HSLExtensions` or as proper ODCS fields.

- [ ] `freshness_sla` — `max_hours: int` (ODCS has an SLA section)
- [ ] `partitioning` — partition column + type
- [ ] Per-property `description` — already in model, populate from contract YAML
- [ ] `owners` list — ODCS has a `team` section; map multiple owners

---

### 5. Additional Example Contracts

**Files:** `packages/core/examples/contracts/`

- [ ] `postgres` source example
- [ ] `kinesis` source example
- [ ] Contract with `freshness_sla` (once added to model)

---

### 6. Test Coverage Gaps

- [ ] Test for `write_project_files()` using `tmp_path` fixture
- [ ] Test CLI `generate` command (Typer test runner or subprocess)
- [ ] Test `--dry-run` once implemented
- [ ] Test Pydantic raises on missing required ODCS fields (`apiVersion`, `kind`, etc.)

---

## packages/api

### 7. API: Core Routes (stub → real)

**Files:** `packages/api/src/hsl_api/routers/`

- [ ] `POST /contracts` — save a contract (in-memory or DB)
- [ ] `GET /contracts` — list saved contracts
- [ ] `GET /contracts/{id}` — fetch a contract by ID
- [ ] `DELETE /contracts/{id}` — remove a contract
- [ ] `POST /contracts/{id}/generate` — trigger generation for a saved contract

---

### 8. API: Storage Layer

- [ ] Decide on storage (SQLite for dev, Postgres for prod)
- [ ] Add SQLAlchemy or SQLModel models
- [ ] Add Alembic migrations

---

### 9. API: GitHub PR Automation

- [ ] `POST /contracts/{id}/pr` — open a GitHub PR with generated dbt + Airflow files
- [ ] GitHub token config via environment variable
- [ ] Target repo + branch configurable per request

---

### 10. API: Tests

- [ ] Test `/health`
- [ ] Test `/contracts/validate` (valid + invalid contract)
- [ ] Test `/generate` (assert all three artifacts present)

---

## packages/ui

### 11. UI: Custom Wrapper

The Data Contract Editor works out of the box for ODCS contracts.
When ready for a custom-branded experience:

- [ ] Scaffold Next.js or Vite + React app
- [ ] Embed Data Contract Editor as a component
- [ ] Add custom form fields for `x_hsl` extension block (layer, dbt_schema, materialization, schedule)
- [ ] Connect to API: wire "Generate" button to `POST /generate`
- [ ] Wire "Validate" button to `POST /contracts/validate`
- [ ] Show generated artifact preview (SQL, YAML, Python) in the UI

---

## Completion Order (Recommended)

1. **Rich CLI output** — quick win, deps installed
2. **API storage layer** — needed before contract CRUD routes
3. **API contract CRUD** — core API functionality
4. **API tests** — before shipping
5. **Project layout generator** — useful for onboarding users
6. **Contract model expansion** — `freshness_sla`, partitioning
7. **CLI batch + dry-run** — power user features
8. **GitHub PR automation** — high-value, medium complexity
9. **UI custom wrapper** — last, after API is stable
