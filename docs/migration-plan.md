# Migration Plan

Incremental steps from v1.0.0 to the [target architecture](target-architecture.md). No big-bang rewrite: every step keeps the existing test suite green and the current CLI/API behavior working unless the step explicitly changes it.

Status key: `[ ]` not started · `[~]` in progress · `[x]` done

## Steps

### 0. Fix and harden `[ ]`
- [ ] Remove the `{% raw %}` wrapper around `source()` in `generators/dbt.py`
- [ ] Generate `sources.yml` so models compile
- [ ] Remove unused `colorama` dependency
- [ ] CI on GitHub Actions: pytest + ruff
- [ ] Check whether top-level `x_hsl` passes ODCS schema validation; if not, plan the move to `customProperties`
- [ ] Align FastAPI app version with package version

### 1. Artifact output `[ ]`
- [ ] Generators return `list[Artifact]`
- [ ] Filesystem writer, CLI `--dry-run`, and API PR endpoint consume artifacts (removes the triplicated path layout)
- Output must be byte-identical to step 0.

### 2. Plugin registry `[ ]`
- [ ] Entry-point based registry in core
- [ ] dbt and Airflow generators registered as built-in plugins
- [ ] CLI and API iterate the registry instead of importing generators

### 3. Contract model `[ ]`
- [ ] PII attributes per column
- [ ] Use column `type` in generated models
- [ ] `hsl docs`: data dictionary + PII inventory

### 4. Client config `[ ]`
- [ ] `ClientConfig` model (Pydantic)
- [ ] `hsl new-client`, `hsl validate`
- [ ] Move `schedule` and `dbt_schema` from contracts to client config; old contracts keep working with a deprecation warning

### 5. Warehouse + secrets `[ ]`
- [ ] Postgres warehouse adapter (dbt target + dlt destination + schema naming)
- [ ] `SecretsProvider` interface; env provider for dev; 1Password or Doppler provider (decision needed)

### 6. Source connectors `[ ]`
- [ ] dlt-based `sql` (Postgres, MySQL, SQL Server), `files` (Excel, CSV, Google Sheets)
- [ ] `hsl add-source` with `discover` → draft contracts

### 7. First model package `[ ]`
- [ ] `generic_erp_sales`: input/output contracts, dbt models, `serving` views
- [ ] Package input mapping → generated `sources.yml`

### 8. Runtime `[ ]`
- [ ] `hsl run`: ingest → `dbt build` → contract tests → alerts
- [ ] Run-log table; email notifier

### 9. Small profile `[ ]`
- [ ] Docker Compose bundle: Postgres, Metabase (Postgres app DB), runner with supercronic
- [ ] VM bootstrap (cloud-init or Ansible), provider-agnostic
- [ ] Metabase provisioning from dashboard specs via API
- [ ] `pg_dump` backups

### 10. Proof: one demo client end to end `[ ]`
- [ ] Demo client with a sample ERP Postgres + one Google Sheet, `generic_erp_sales` enabled
- [ ] Done when `new-client → add-source → validate → run` produces a working Metabase dashboard on one VM with no Python edits

### Later
- `managed` profile (BigQuery adapter, Dagster or Airflow plugin, Metabase or Superset)
- Superset serving adapter
- WhatsApp notifier
- More model packages (`finance_basic`, …)
- AI add-ons (text-to-SQL over serving views, document extraction)
- Predictive models
- Ideas in [ideas/](ideas/)

## Keep / refactor / park / delete

| Action | Item |
|---|---|
| **Keep** | ODCS model and loader, ODCS→dbt test mapping, Typer/Rich CLI, test suite, example contracts |
| **Refactor** | Generators → dbt transform plugin; `x_hsl` split between contract and client config; `io/filesystem.py` → artifact writer; API → thin layer over registry |
| **Park** (move to optional plugins, don't delete) | Airflow DAG generator → orchestrator plugin; GitHub PR flow → publisher plugin; API SQLite contract storage (git becomes the source of truth) |
| **Delete** | Hardcoded `profiles.yml` template (replaced by warehouse adapter); `colorama` |
