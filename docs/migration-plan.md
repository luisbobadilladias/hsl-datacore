# Migration Plan

Incremental steps from v1.0.0 to the [target architecture](target-architecture.md). No big-bang rewrite: every step keeps the existing test suite green and the current CLI/API behavior working unless the step explicitly changes it.

Status key: `[ ]` not started · `[~]` in progress · `[x]` done

## Steps

### 0. Fix and harden `[x]`
- [x] Remove the `{% raw %}` wrapper around `source()` in `generators/dbt.py`
- [x] Generate `sources.yml` so models compile (verified with `dbt compile` on dbt-duckdb, now a CI job)
- [x] Fix `hsl-datacore generate <path>`: Typer collapsed the single-command app, so the documented command failed
- [x] Remove unused `colorama` dependency
- [x] CI on GitHub Actions: ruff, pytest (Python 3.10 + 3.13), dbt compile of generated example project
- [x] Raise `requires-python` to `>=3.10` (3.9 is EOL; `datacontract-cli` already needs 3.10)
- [x] Check ODCS compliance → **the example contracts are not valid ODCS v3.1.0**, well beyond `x_hsl`. Findings and mapping in step 3.
- [x] Align FastAPI app version with package version

### 1. Artifact output `[x]`
- [x] `artifacts.build_artifacts()` assembles generator output into `list[Artifact]` (relative path, content, type)
- [x] Filesystem writer, CLI `--dry-run`, and both API generate endpoints + PR endpoint consume artifacts (removes the triplicated path layout)
- [x] Output verified byte-identical to step 0 for all example contracts (with `--full-project`). `--dry-run` now also lists the scaffold `.gitkeep` files, matching what is written.

### 2. Plugin registry `[x]`
- [x] Entry-point based registry in core (`registry.py`, group `hsl_datacore.generators`, `Generator` protocol + `GenerateContext`)
- [x] dbt and Airflow generators registered as built-in plugins (`DbtGenerator`, `AirflowGenerator`)
- [x] CLI and API iterate the registry instead of importing generators
- [x] CLI `--target/-t` selects generators (e.g. dbt only)
- Output still byte-identical to step 0. Artifact order is now by generator name (Airflow DAG listed first).

### 3. Contract model: valid ODCS v3.1.0 `[x]`

Validating the five example contracts against the official ODCS v3.1.0 JSON Schema (`additionalProperties: false` at the top level) gives 14–21 errors each. The current format is ODCS-like, not ODCS. Required changes:

| Current | ODCS v3.1.0 |
|---|---|
| `apiVersion: 3.1.0` | `apiVersion: v3.1.0` |
| *(missing)* | `version: 1.0.0` (required) |
| `description: "text"` | `description: {purpose: …, usage: …, limitations: …}` |
| `owner`, `owners` | `team: {name: …, members: […]}` |
| `x_hsl: {…}` | `customProperties: [{property: …, value: …}]` (contract level) |
| `servers: {source: {type, location}}` (map) | `servers: [{server: source, type: s3, location: …}]` (list; fields depend on type) |
| schema object `type: table` | `physicalType: table` |
| property `type: string` | `logicalType: string` (+ optional `physicalType`) |
| property `enum: […]` | quality rule `{type: library, metric: invalidValues, arguments: {validValues: […]}, mustBe: 0}` |
| `quality: [{type: unique}]` | property `unique: true` (or `metric: duplicateValues`) |

- [x] Vendor the ODCS v3.1.0 JSON Schema; every contract is validated on load, and a test checks every example
- [x] Rewrite `Contract` model to the real ODCS shape. No legacy loader: there were no contracts in the old format besides the examples, which were converted
- [x] hsl-datacore settings moved from `x_hsl` to reserved, unprefixed `customProperties` (`layer`, `materialization`, `dbtSchema`, `schedule`, `freshnessSlaHours`, `partitionBy`); unknown custom properties are ignored
- [x] Map `required`/`primaryKey`/`nullValues`, `invalidValues`+`validValues`, `unique`/`primaryKey`/`duplicateValues` to dbt tests
- [x] PII attributes per column (ODCS `classification` + `pii` customProperty: category, access, retention, purpose)
- [x] `--validate-only` and `POST /contracts/validate` use the bundled schema (no `datacontract-cli` needed); CLI exits 1 on invalid contracts
- [x] `hsl-datacore docs`: data dictionary (`data_dictionary.md`) + PII inventory (`pii_inventory.csv`) across contracts. Inventory fields still to be confirmed with legal counsel for Ley 7593
- Moved to step 5: use column `logicalType` in generated models (casts are warehouse-specific)

### 4. Client config `[x]`
- [x] `ClientConfig` model (`clients/config.py`): strict `client.yml` (unknown keys rejected), slug id, profile → default warehouse, timezone check, sources with secret *names* only
- [x] `hsl-datacore new-client`: scaffolds a standalone client repo (client.yml, contracts/, pinned platform requirement, README, .gitignore)
- [x] `hsl-datacore validate`: client.yml + every contract + duplicate contract ids / dataset names / source names; reports every problem
- [x] `generate` and `docs` accept a client directory and apply its `defaults`
- [x] `schedule` / `dbtSchema`: contracts may still set them; client `defaults` apply when a contract doesn't (no deprecation needed — no existing users)
- Not yet: secret references are checked for format only; resolving them needs the secrets provider (step 5)

### 5. Warehouse + secrets `[x]`
- [x] Columns cast by `logicalType` with dbt's cross-database type macros (`dbt.type_string()`, …) — portable without a per-warehouse cast table
- [x] Postgres warehouse adapter: `profiles.yml` with `env_var()` references only; `connection_env()` turns the client's `warehouse_dsn` secret into `HSL_PG_*` variables at run time
- [x] `SecretsProvider` plugins: `env` (also works under `doppler run`) and `doppler` (API + service token in `$DOPPLER_TOKEN`; one Doppler project per client, config `prd` by default); new client repos default to Doppler
- [x] `validate --check-secrets` resolves every referenced secret without printing values; `validate` rejects warehouse types / providers that aren't installed
- [x] Full project ships a `generate_schema_name` macro (dbt's default produced `analytics_staging_analytics_staging`)
- [x] Verified end to end on real Postgres (local + new `dbt-postgres` CI job): client repo → env secrets → generated project → `dbt build`, models and tests pass
- Moved to step 6: dlt destination (belongs with ingestion). Schema naming: not needed — each client has its own database, so schemas need no client prefix

### 6. Source connectors `[x]`
- [x] `hsl_datacore.sources` plugins on dlt: `postgres`, `mysql`, `mssql`, `sqlite` (SQLAlchemy reflection + dlt `sql_database`), `files` (CSV/Excel via pandas; Spanish-locale CSV detected), `google_sheets` (Sheets API, service account). Optional `ingest` extra; importing a connector needs no drivers
- [x] Postgres warehouse `dlt_destination()`; each source lands in `raw_<source>`; full replace by default, `incremental: {table: cursor}` merges on the primary key
- [x] Names normalized like dlt's snake_case but accent-stripped (`Código` → `codigo`, not `c_digo`), shared by discovery and loading
- [x] `add-source` (validates, discovers, then writes `client.yml` + drafts; nothing written on failure), `discover` (new tables only unless `--force`), `ingest`
- [x] Draft contracts: types, primary keys → tests, `source` setting (`erp.ventas` → dbt `source('erp', 'ventas')` with `schema: raw_erp`), personal-data review hints
- [x] `validate` checks source options and that contracts' `source` names a configured source
- [x] CI `dbt-postgres` job now runs the whole flow: Postgres ERP + Spanish CSV → `add-source` → `ingest` ×2 (no duplicates) → `generate` → `dbt build`
- [ ] Google Sheets verified against a real spreadsheet (only tested with a mocked API)

### 7. First model package `[x]`
- [x] Model packages as plugins (`hsl_datacore.model_packages` entry points → a directory: `package.yml`, `inputs/`, `models/`, `outputs/`); `hsl-datacore package [name]` lists them / shows what to map
- [x] `generic_erp_sales` 0.1.0: inputs `sales_lines` (required), `customers`, `products` (optional → empty input models); `fct_sales_lines` + `serving.sales_daily`, `sales_monthly` (avg ticket, growth vs previous calendar month), `sales_by_customer`, `sales_by_product`; cancelled lines excluded; personal data declared on customer name / RUC
- [x] `client.yml` `packages:` maps each input to a raw table, with column renames or SQL expressions (`amount: cantidad * precio`, `is_cancelled: anulado = 'S'`) or `null`; unmapped columns are taken by name, and when the client has a contract for the raw table, missing optional columns become null
- [x] dbt generator `generate_client()`: typed input models `<package>__<input>`, package models + tests from output contracts, `sources.yml` entries only for raw tables no client contract declares
- [x] `validate` checks package names, inputs, column mappings and model-name clashes; `docs` includes package output contracts (PII inventory)
- [x] Composite primary keys (ODCS `primaryKeyPosition`; drafts set it): tested as a whole with a portable `hsl_unique_combination` test instead of `unique` per column (a v1 bug, found by the end-to-end run)
- [x] CI `dbt-postgres` builds the package on a seeded ERP and checks the serving numbers

### 8. Runtime `[x]`
- [x] `hsl-datacore run <client>`: validate → ingest each source → regenerate the dbt project (`.hsl/project`) → `dbt build` (models + contract tests) → run log → notifications; exit 1 if any step failed. A failed source doesn't stop dbt (it builds on the last good load); invalid config skips everything. One run per client at a time (lock)
- [x] dbt run via subprocess; results from `run_results.json` (counts + failing models/tests by name); full log in `.hsl/logs/`
- [x] Run log `hsl_meta.run_log` in the warehouse (dlt; warehouse-agnostic)
- [x] Notifier plugins (`hsl_datacore.notifiers`) and `email` over SMTP (`smtp://` STARTTLS, `smtps://`, `smtp+insecure://` for local relays); URL in a secret; `when: failure | always`; plain-text report in the client's timezone
- [x] `dbt` extra (dbt-core + dbt-postgres); new client repos pin `hsl-datacore[ingest,dbt]`
- [x] `client.yml` rejects duplicate keys (a mis-indented edit used to silently override a source's `type`)
- [x] CI `dbt-postgres` now drives everything through `hsl-datacore run` (twice, then a failing run) with a Mailpit SMTP server and checks the e-mails
- [ ] Metric alerts (`serving.alerts` rules, e.g. sales drop vs 7-day average) — with dashboards in step 9

### 9. Small profile `[x]`
- [x] Docker Compose bundle: Postgres, Metabase (Postgres app DB), runner with supercronic — `hsl-datacore bundle` writes `deploy/` into the client repo; optional Caddy (HTTPS) with `bi.domain`
- [x] VM bootstrap (cloud-init), provider-agnostic: Ubuntu 24.04 / Debian 12, Docker, Doppler CLI, ufw, key-only SSH
- [x] Metabase provisioning from dashboard specs via API — serving plugins (`hsl_datacore.serving`), `bi` command and a `run` step; specs in packages' `dashboards/` plus the platform's run-health dashboard
- [x] `pg_dump` backups — nightly, every database, logged to `hsl_meta.backup_log`; copying off the VM is left to the operator
- CI brings the bundle up with Docker Compose and checks the dashboards through Metabase's API

### 10. Proof: one demo client end to end `[ ]`
- [ ] Demo client with a sample ERP Postgres + one Google Sheet, `generic_erp_sales` enabled
- [ ] Done when `new-client → add-source → validate → run` produces a working Metabase dashboard on one VM with no Python edits

### Later
- dbt ≥ 1.10 warns that generic-test arguments (e.g. `accepted_values` `values`) should be nested under `arguments:`; switch once the minimum supported dbt version allows it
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
