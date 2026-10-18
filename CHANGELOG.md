# Changelog

All notable changes to hsl-datacore. Versions follow [semver](https://semver.org/); client repos pin a tag (`vX.Y.Z`) in `requirements.txt`.

## Unreleased

### Added
- `small` deployment bundle: `bundle` command writes `deploy/` into a client repo — Docker Compose with Postgres, Metabase (Postgres app DB), a runner image running `hsl-datacore run` on `schedule` with supercronic, nightly `pg_dump` backups (`hsl_meta.backup_log`), optional Caddy HTTPS (`bi.domain`); a read-only `bi_reader` role; `up.sh` (secrets via `doppler run`); provider-agnostic cloud-init; a README listing the Doppler secrets.
- Serving plugins (`hsl_datacore.serving`) and `metabase`: dashboards from YAML specs created or updated through Metabase's API; `bi` command and a `bi dashboards` step in `run`; `client.yml` `bi:` and `schedule:`.
- Dashboards: `generic_erp_sales.executive` (ventas del mes, crecimiento, ticket promedio, clientes, tendencias, top clientes/productos) and `platform.health` (run log).
- `run` command: validate → ingest → generate → `dbt build` → run log (`hsl_meta.run_log`) → notifications; exit 1 on any failed step; one run per client at a time.
- Notifier plugins (`hsl_datacore.notifiers`) and `email` over SMTP; `client.yml` `notifications:` with `when: failure | always`.
- `dbt` extra; new client repos pin `hsl-datacore[ingest,dbt]` and ignore `.hsl/`.
- Model packages (`hsl_datacore.model_packages` plugins) and the first one, `generic_erp_sales`: daily/monthly sales, average ticket, month-over-month growth, sales by customer and product, as `serving.*` views.
- `client.yml` `packages:` with per-input column mappings; `package` command; `validate` and `docs` cover packages.
- Composite primary keys (`primaryKeyPosition`) tested with a portable `hsl_unique_combination` test.
- Source connectors (`hsl_datacore.sources` plugins, `ingest` extra): `postgres`, `mysql`, `mssql`, `sqlite`, `files` (CSV/Excel), `google_sheets`.
- `add-source` (adds a source to `client.yml` and drafts a contract per table), `discover`, and `ingest` (dlt → `raw_<source>` schemas; replace by default, `incremental` merge per table).
- Contract setting `source` (`erp.ventas`): the model reads the ingested raw table.
- `validate` checks source options and contract `source` references.
- New client repos pin `hsl-datacore[ingest]`.
- Secrets providers (`hsl_datacore.secrets` plugins): `env` and `doppler` (API, `$DOPPLER_TOKEN`); `client.yml` `secrets:` block; new client repos default to Doppler.
- Warehouse adapters (`hsl_datacore.warehouses` plugins): `postgres`. `profiles.yml` holds only `env_var()` references; `warehouse.secret` (default `warehouse_dsn`) is a Postgres URL resolved at run time.
- `validate --check-secrets`; `validate` rejects warehouse types / secrets providers that aren't installed.
- Generated models cast columns by `logicalType` using dbt cross-database type macros.
- Full project includes a `generate_schema_name` macro.
- CI: end-to-end `dbt build` against Postgres.

### Fixed
- Duplicate keys in `client.yml` are rejected instead of silently overriding earlier values.
- Ingestion errors show the connector's message instead of dlt's wrapper.
- Each column of a composite primary key got a `unique` test, which fails on valid data.
- dbt column descriptions containing quotes broke `schema.yml`.
- Models landed in `<schema>_<schema>` (e.g. `analytics_staging_analytics_staging`) because of dbt's default schema naming.
- `new-client` pins the platform over HTTPS by default (works with the git credential helper); SSH users can pass `--platform-source` or use a git `insteadOf` rule.

## 2.0.0 — 2026-10-18

### Breaking
- **Contracts must be valid ODCS v3.1.0** and are validated against the official JSON Schema on every load: `apiVersion: v3.1.0`, required `version`, `description` object, `team` instead of `owner`/`owners`, `servers` as a list, `logicalType` instead of `type`, `unique: true` and `invalidValues` rules instead of `quality: [{type: unique}]` / `enum`.
- hsl-datacore settings moved from `x_hsl` to reserved `customProperties`: `layer`, `materialization`, `dbtSchema`, `schedule`, `freshnessSlaHours`, `partitionBy`; column-level `pii`.
- Python ≥ 3.10.
- API: invalid uploads return 422 with `detail: {message, errors: [...]}`; generate responses include `dbt_sources_yaml`.

### Added
- Client repos: `client.yml`, `new-client`, `validate`; `generate` / `docs` accept a client directory and apply its `defaults`.
- `docs` command: data dictionary (Markdown) and personal-data inventory (CSV).
- Generator plugin registry (`hsl_datacore.generators` entry points) and `generate --target`.
- dbt tests from `primaryKey`, `nullValues` / `duplicateValues` rules.
- CI: lint, tests on 3.10 / 3.13, `dbt compile` of generated example project.

### Fixed
- Generated dbt models compile: `source()` no longer wrapped in `{% raw %}`, and `sources.yml` is generated.
- `hsl-datacore generate <path>` works as documented.
- `--validate-only` exits 1 on invalid contracts; `POST /contracts/validate` works without `datacontract-cli`.
- CLI error messages containing `[...]` are no longer swallowed by Rich markup.

## 1.0.0

Initial release: ODCS-like contracts → dbt model, schema tests, Airflow DAG; CLI; FastAPI service.
