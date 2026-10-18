# Decisions

## Made

| Date | Decision | Why |
|---|---|---|
| 2026-10-18 | Keep ODCS contracts as the backbone | Open standard; existing model, loader and tests are solid |
| 2026-10-18 | Config-driven `hsl run` runtime instead of generating a pipeline per contract | One command any scheduler can call; far less generated code to maintain |
| 2026-10-18 | One Python distribution, plugins as subpackages via entry points | One version and one test run for a single part-time maintainer |
| 2026-10-18 | dlt for ingestion, dbt-core for transformation | Open source, run in-process, fit a small VM |
| 2026-10-18 | `small` profile hosted on a local Paraguayan provider | Data residency and client trust; profile must be provider-agnostic (no cloud APIs) |
| 2026-10-18 | BI: Metabase first, Superset later via adapter | Metabase OSS for `small`; tool-neutral `serving` views keep dashboards thin |
| 2026-10-18 | Secrets: Doppler, one project per client | Clean project-per-client isolation; simple CLI/API |
| 2026-10-18 | Generated files never contain credentials: `profiles.yml` uses `env_var()`, values injected at run time from the secrets provider | Generated projects can be committed, shared and inspected safely |
| 2026-10-18 | Portable casts via dbt cross-database type macros, not per-warehouse type tables | Same model SQL on Postgres and BigQuery with no adapter code |
| 2026-10-18 | First proof uses a generic ERP sales package, not SIFEN | SIFEN e-invoicing is an unconfirmed idea |
| 2026-10-18 | Minimum Python 3.10 | 3.9 is EOL; `datacontract-cli` requires 3.10 |
| 2026-10-18 | Contracts must validate against the official ODCS v3.1.0 JSON Schema; HSL extensions go in `customProperties` | Current contracts fail ODCS validation; staying on the standard is the point of using ODCS |
| 2026-10-18 | Reserved customProperty names are unprefixed camelCase (`layer`, `dbtSchema`, `pii`, …), not `hsl.*` | Contracts are shown to clients (dictionary, PII inventory) — plain names read better and match ODCS style; the brand prefix carries no meaning. Other names stay free for clients |
| 2026-10-18 | Validate with the bundled ODCS JSON Schema instead of `datacontract-cli` | Works offline and in Docker with one small dependency (`jsonschema`) |
| 2026-10-18 | Client configs live in their own repos, pinning a tagged hsl-datacore version; the platform repo stays generic | Platform repo is private and may be forked; client repos install it by VCS URL (configurable per fork) |
| 2026-10-18 | Contracts may set `dbtSchema`/`schedule`; client `defaults` fill them when unset | Reusable contracts (e.g. in model packages) leave them out; per-client values live in `client.yml` |
| 2026-10-18 | Each source is ingested into its own `raw_<source>` schema; staging contracts point at it with the `source` setting | Raw data stays separate from modelled data and per source; dbt `source()` refs follow from config |
| 2026-10-18 | Ingestion replaces tables by default; merge only with an explicit incremental cursor | ERP tables are small for SME clients; full refresh is always correct, incremental is opt-in per table |
| 2026-10-18 | Ingestion dependencies (dlt, drivers, pandas) are an optional `ingest` extra; client repos install it | Contract tooling and the API stay light; SQL Server driver is a separate `mssql` extra |
| 2026-10-18 | Model packages ship inside the platform (entry-point plugins), versioned with it; no per-package version pin in `client.yml` | One version to reason about; other distributions can still register packages |
| 2026-10-18 | Package inputs are mapped per column in `client.yml` (rename, SQL expression, or null) into generated typed input models | ERP schemas never match; analysts adapt a client in config, package SQL stays identical for every client |
| 2026-10-18 | Package BI views live in a fixed `serving` schema | Isolation is per client database; dashboards target the same names for every client |
| 2026-10-18 | Notifications by e-mail over plain SMTP (URL in a secret) | Works with any provider (Workspace, 365, relays, the hosting provider), no extra dependency or vendor account |
| 2026-10-18 | `run` regenerates the dbt project from config on every run and calls dbt as a subprocess | The project can never drift from `client.yml`/contracts; dbt's own CLI and logs stay usable for debugging |
| 2026-10-18 | A failing source doesn't stop the run; dbt builds on the last good load and the run is reported failed | Dashboards stay as fresh as possible; the failure is still visible and alerted |
| 2026-10-18 | `small` VMs are bootstrapped with plain cloud-init (Ubuntu/Debian) and run everything in Docker Compose | Works with any provider that offers cloud-init user data, including local Paraguayan ones; no provider APIs or Terraform |
| 2026-10-18 | Metabase dashboards are created from YAML specs via its REST API; managed items are found by a marker in their description | Serialization is a paid feature; specs are native SQL on `serving` views, so they are the same for every client |
| 2026-10-18 | Metabase queries the warehouse as a read-only `bi_reader` role limited to `serving` and `hsl_meta` | Dashboards can't see raw/personal data beyond what the serving views expose, and can't write |
| 2026-10-18 | Secrets reach the VM only through `doppler run` with a per-client service token | Nothing secret in the client repo, the images or compose files |
| 2026-10-18 | Personal data is never auto-classified: drafts only add review hints | A false "not personal" is worse than none; the Ley 7593 inventory must reflect a human decision |

## Open

| Question | Needed by |
|---|---|
| `managed` orchestrator: Dagster or Airflow? | `managed` profile |
| `managed` host / cloud beyond BigQuery | `managed` profile |
| Which local Paraguayan VM provider? | Migration step 9 |
| Exact fields required by Ley 7593/2025 for the PII inventory | Migration step 3 (confirm with legal counsel) |
