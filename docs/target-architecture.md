# Target Architecture

## Goals

- **One deployable unit per client**, built from a declarative client config: sources, contracts, model packages, serving, deployment profile.
- **Same contracts and models on every profile.** Warehouse-specific SQL is isolated behind adapters.
- **Pluggable modules.** Adding a connector, model package, or serving target never touches the core.
- **Isolation per client:** separate environment, credentials, and schema/project. No shared client data. Secrets come from a secrets manager, never config files.
- **PII as a first-class contract attribute**, so a personal-data inventory (Paraguay Ley 7593/2025) is generated, not maintained by hand.
- **Analyst-friendly:** models, metrics and dashboards are added by editing config or SQL, never Python internals.
- **Cheap and boring:** open-source, well-known tools; optimized for a single part-time maintainer.

## Core idea: a config-driven runtime, not generated pipelines

v1.0.0 generates a DAG per contract. The target replaces that with one runtime command:

```
hsl run <client>   →   ingest (dlt)  →  dbt build  →  contract tests  →  alerts  →  run log
```

Any scheduler (cron, GitHub Actions, Dagster, Airflow) just invokes `hsl run`. Orchestrator plugins become thin wrappers instead of code generators, which is far less to maintain.

## Tooling

| Concern | Tool | Notes |
|---|---|---|
| Contracts | ODCS v3.1.0, validated against the bundled official JSON Schema | Backbone; `datacontract-cli` optional later for testing against live data |
| Ingestion | dlt | Python library, runs in-process; Airbyte is too heavy for a small VM |
| Transformation | dbt-core (`dbt-postgres`, `dbt-bigquery`) | Model packages are dbt packages |
| Warehouse | Postgres (`small`), BigQuery (`managed`) | |
| BI | Metabase first; Superset adapter later | Metabase OSS uses Postgres as its app DB, not H2 |
| Orchestration | cron/supercronic (`small`); Dagster or Airflow (`managed`) | See [decisions.md](decisions.md) |
| Secrets | Doppler | One project per client |
| Docs/lineage | dbt docs + generated data dictionary | |

## Repository layout

One Python distribution with plugin subpackages registered through entry points. Separate distributions only if a plugin grows heavy dependencies.

```
hsl-datacore/                       platform repo (versioned)
  src/hsl/
    core/        contract model (ODCS + PII), client config model, plugin registry, Artifact, runner
    cli/         new-client, add-source, validate, run, docs
    sources/     sql (postgres/mysql/mssql via dlt), files (excel/csv/google sheets), rest_api
    warehouses/  postgres, bigquery
    transform/   dbt  (today's generators: sources.yml, schema tests, models)
    orchestrate/ cron, github_actions, dagster | airflow
    serve/       metabase, superset, email, whatsapp
    secrets/     env (dev only), doppler
    docs/        data dictionary, lineage, PII inventory
  model_packages/
    generic_erp_sales/   dbt package + input/output contracts + serving views + dashboard specs
    finance_basic/ …
  profiles/
    small/       docker-compose (postgres, metabase, runner) + VM bootstrap
    managed/
  api/           kept, thin over the registry

<client repo>                       one repo per client (scaffolded by `hsl-datacore new-client`) — no data, no secrets
  client.yml   contracts/   models/   dashboards/
  requirements.txt                  pins hsl-datacore @ git tag of this repo (or a fork)
```

The platform repo stays generic so it can be forked: nothing client-specific lives here, and client repos choose where to install the platform from (`--platform-source` / `HSL_DATACORE_SOURCE`).

## Plugin interfaces

Each is a `typing.Protocol`, discovered via `importlib.metadata.entry_points(group="hsl_datacore.<kind>")` — e.g. `hsl_datacore.generators` (implemented in `registry.py`).

```python
@dataclass
class Artifact:
    path: Path
    content: str
    artifact_type: str

class SourceConnector(Protocol):   # one per source entry; options validated by Config (camelCase, strict)
    name: str
    Config: type[BaseModel]
    requires_secret: bool
    def __init__(self, source: SourceConfig, client_dir: Path, secrets: SecretsProvider | None): ...
    def discover(self) -> list[DiscoveredTable]: ...  # → draft contracts (sources/drafts.py) for add-source
    def dlt_source(self) -> Any: ...                  # dlt source/resources; ingest.py runs the pipeline

class Warehouse(Protocol):
    name: str
    def dbt_profiles_yml(self, profile: str, schema: str) -> str: ...  # env_var() references only
    def connection_env(self, client, secrets) -> dict[str, str]: ...   # values for those env vars, at run time
    def dlt_destination(self, client, secrets) -> Any: ...             # where ingestion loads raw_<source>

class Generator(Protocol):
    def generate(self, contract: Contract, ctx: Context) -> list[Artifact]: ...

class Orchestrator(Protocol):
    def render(self, client: ClientConfig) -> list[Artifact]: ...     # crontab, workflow yml, DAG/asset

class Serving(Protocol):
    def provision(self, client: ClientConfig, packages: list[ModelPackage]) -> None: ...

class Notifier(Protocol):         # one per client.yml `notifications` entry; options validated by Config
    name: str
    Config: type[BaseModel]
    def send(self, subject: str, body: str) -> None: ...

class SecretsProvider(Protocol):   # constructed per client from client.yml `secrets`
    name: str
    def get(self, secret: str) -> str: ...  # KeyError if missing; values never logged
```

`Artifact` lists replace the triplicated path layout: the CLI, filesystem writer, and API all consume the same generator output.

## Client config

```yaml
apiVersion: hsl-datacore/v1
kind: Client
id: demo-distribuidora          # drives schema prefix / BQ project, secrets path, compose project name
profile: small                  # defaults for warehouse, orchestrator, BI; any can be overridden
timezone: America/Asuncion

defaults:                       # applied to contracts that don't set these themselves
  dbtSchema: analytics
  schedule: "0 5 * * *"

sources:
  - name: erp
    type: postgres
    secret: erp_dsn             # resolved through the secrets provider, never inline
    tables: [ventas, clientes, productos]
    schedule: "0 5 * * *"
  - name: metas
    type: google_sheets
    secret: gsheets_sa
    spreadsheet: "<id>"

packages:                       # version comes with the pinned platform
  - name: generic_erp_sales
    inputs:                     # package input ← client raw table (+ column mapping)
      sales_lines:
        from: erp.ventas_detalle
        columns: {order_id: nro_factura, order_date: fecha, amount: "cantidad * precio", is_cancelled: "anulado = 'S'"}
      customers: erp.clientes   # shorthand: column names already match

serving:
  bi:
    dashboards: [generic_erp_sales.executive]
  alerts:
    - metric: generic_erp_sales.daily_sales
      rule: "pct_change_7d < -0.20"
      notify: [email:gerencia]
```

## Contracts

- Contracts describe data only. Deployment concerns (`schedule`, schema names) move to the client config.
- Contracts must validate against the official ODCS v3.1.0 JSON Schema. hsl-datacore settings live in ODCS `customProperties` with reserved, unprefixed camelCase names (`layer`, `materialization`, `dbtSchema`, `pii`, …; full list in the README). Other custom properties are kept and ignored.
- Model packages ship **input contracts** (what the package expects) and **output contracts** (what it produces). A client satisfies inputs by mapping raw tables (and columns) in `client.yml`; the dbt plugin turns each mapping into a typed input model `<package>__<input>` that the package's SQL refs, plus `sources.yml` entries. Package SQL never changes per client.

### PII attributes

Per column:

```yaml
- name: customer_document
  type: string
  pii:
    category: identifier        # identifier | contact | financial | health | …
    access: restricted          # public | internal | restricted
    retention: 5y
    purpose: invoicing
```

`hsl docs pii` produces the inventory: table, column, category, access level, retention, owner, source. The exact fields Ley 7593 requires must be confirmed with legal counsel.

## Warehouse portability

Model packages may only use dbt cross-database macros (`dbt.dateadd`, `dbt.type_string`, …) plus a small shared macro package using `adapter.dispatch` for anything else. CI builds every model package against Postgres; BigQuery runs on demand.

## Serving

Each model package exposes a `serving` schema of tool-neutral SQL views and metrics. BI dashboards are thin, per-tool specs on top of those views. Metabase dashboards are created through its API from YAML specs (dashboard serialization is a paid Metabase feature): `dashboards/*.yml` in a model package, plus the platform's run-health dashboard on `hsl_meta.run_log`. Every card is native SQL on `serving` (or `hsl_meta`) views, run as a read-only `bi_reader` role. Provisioning is idempotent (a `[managed by hsl-datacore: <key>]` marker finds cards and dashboards again) and runs as a step of `run` and as `hsl-datacore bi`.

## Deployment profiles

A profile is a set of defaults plus an infrastructure template. Contracts and model packages never reference the profile.

| | `small` | `managed` |
|---|---|---|
| Target | 1–2 sources, a few GB, one dashboard | Many sources, BigQuery-scale |
| Infra budget | ~USD 25–30/month per client | Per engagement |
| Host | Single Linux VM, local Paraguayan provider | BigQuery + TBD |
| Warehouse | Postgres | BigQuery |
| BI | Metabase OSS | Metabase or Superset |
| Scheduling | supercronic in the runner container, or GitHub Actions | Dagster or Airflow |
| Packaging | Docker Compose + cloud-init bootstrap (`hsl-datacore bundle`); no cloud-provider APIs | TBD |
| Backups | `pg_dump` to provider storage | Warehouse-native |

Metabase needs ~1.5 GB RAM, so `small` assumes a 4 GB VM.

## Observability

Every `hsl-datacore run` appends one row per step, plus one for the whole run, to `hsl_meta.run_log` in the client warehouse (run id, step, status, start, end, rows, detail), loaded with dlt like any source, so BI can show it. Failures (or every run, with `when: always`) go to the client's `notifications`. The generated project, dbt logs and a run lock live in `<client>/.hsl/`.

## CLI

| Command | Does |
|---|---|
| `hsl-datacore new-client <dir> --name … --profile small` | Scaffolds a client repo *(done)* |
| `hsl-datacore add-source <client> <type> --name …` | Adds a source to `client.yml` and drafts a contract per table *(done)*; `discover <client> <source>` re-drafts new tables |
| `hsl-datacore ingest <client>` | Loads sources into `raw_<source>` with dlt *(done)*; becomes the first step of `run` |
| `hsl-datacore validate <client>` | Config, contracts, cross-contract checks *(done)*; package input mappings, secret references later |
| `hsl-datacore run <client>` | Validate → ingest → generate → `dbt build` (models + tests) → BI dashboards → run log → notifications *(done)*; metric alerts later |
| `hsl-datacore bi <client>` | Creates/updates the BI dashboards *(done)* |
| `hsl-datacore bundle <client>` | Writes `deploy/` for the `small` profile: compose, runner image, crontab, backups, cloud-init, README *(done)* |
| `hsl-datacore docs <client>` | Data dictionary, PII inventory *(done)*; lineage later |
