# hsl-datacore

**Version:** `v2.0.0` &nbsp;·&nbsp; **Status:** Active

hsl-datacore is a contract-driven data platform builder developed by Luis Bobadilla Dias.

Write an [ODCS v3.1.0](https://bitol-io.github.io/open-data-contract-standard/v3.1.0/) data contract in YAML — DataCore validates it and automatically generates your dbt models, schema tests, and Airflow DAGs.

---

## Stack

| Layer | Technology |
|---|---|
| Contract schema | [Open Data Contract Standard (ODCS) v3.1.0](https://bitol-io.github.io/open-data-contract-standard/v3.1.0/) |
| Validation | Official ODCS v3.1.0 JSON Schema (bundled) + `jsonschema` |
| Core / CLI | Python · Pydantic v2 · Typer · Rich — `packages/core` |
| API | FastAPI · SQLModel · SQLite — `packages/api` |
| UI | [Data Contract Editor](https://github.com/datacontract/datacontract-editor) — `packages/ui` |

---

## Monorepo Layout

```
hsl-datacore/
├── packages/
│   ├── core/                     # contracts, generators, client runtime, CLI
│   │   ├── src/hsl_datacore/
│   │   │   ├── contracts/        # ODCS models, loader, bundled JSON Schema
│   │   │   ├── generators/       # dbt.py, airflow.py, project.py
│   │   │   ├── clients/          # client.yml config, new-client scaffold, workspace
│   │   │   ├── sources/          # SQL, files (CSV/Excel), Google Sheets connectors; contract drafts
│   │   │   ├── warehouses/       # postgres.py
│   │   │   ├── secrets/          # env.py, doppler.py
│   │   │   ├── model_packages/   # ready-made analytics (generic_erp_sales)
│   │   │   ├── serving/          # Metabase dashboards from YAML specs
│   │   │   ├── notifiers/        # smtp.py
│   │   │   ├── io/               # filesystem.py
│   │   │   ├── cli/              # main.py
│   │   │   ├── ingest.py         # dlt ingestion into raw_<source>
│   │   │   ├── runtime.py        # `run`: validate → ingest → dbt build → run log → notify
│   │   │   ├── bundle.py         # deploy/ bundle for the small profile
│   │   │   └── docs.py           # data dictionary + personal-data inventory
│   │   ├── examples/contracts/
│   │   └── tests/
│   ├── api/                # FastAPI service wrapping core
│   │   ├── src/hsl_api/
│   │   │   ├── routers/    # contracts.py, generate.py
│   │   │   ├── models.py
│   │   │   ├── database.py
│   │   │   └── main.py
│   │   └── tests/
│   └── ui/                 # Data Contract Editor (see packages/ui/README.md)
├── docker-compose.yml      # API + UI in one command
├── README.md
└── RUNBOOK.md
```

---

## Quick Start

### Option A — Docker (API + UI)

```bash
docker compose up
# API  → http://localhost:8000
# UI   → http://localhost:4173
```

### Option B — Core CLI only

```bash
cd packages/core
python3 -m venv .venv && source .venv/bin/activate
pip install -e '.[ingest]'   # ingest: source connectors (dlt); omit for contracts/generators only

# Generate dbt + Airflow files from a single contract
hsl-datacore generate examples/contracts/customers_orders.yml

# Process an entire directory of contracts
hsl-datacore generate examples/contracts/ --output ./generated_project

# Preview what would be generated without writing files
hsl-datacore generate examples/contracts/ --dry-run

# Include dbt_project.yml, profiles.yml, and scaffold directories
hsl-datacore generate examples/contracts/customers_orders.yml --full-project

# Run only some generator plugins (repeatable; default: all registered)
hsl-datacore generate examples/contracts/ --target dbt

# Validate contracts against ODCS v3.1.0 (exit code 1 if any is invalid)
hsl-datacore generate examples/contracts/ --validate-only

# Data dictionary (Markdown) + personal-data inventory (CSV) across all contracts
hsl-datacore docs examples/contracts/ --output ./generated_docs

# Client repos: scaffold one, add contracts, validate (and resolve secrets), generate
hsl-datacore new-client ../acme-data --name "ACME S.A." --profile small
hsl-datacore add-source ../acme-data postgres --name erp   # adds the source, drafts a contract per table
hsl-datacore add-source ../acme-data files --name planillas -o 'files={metas: data/metas.xlsx}'
hsl-datacore validate ../acme-data --check-secrets   # needs $DOPPLER_TOKEN (provider: doppler)
hsl-datacore ingest ../acme-data                    # load sources into raw_<source> schemas (dlt)
hsl-datacore generate ../acme-data --full-project   # client defaults fill dbtSchema/schedule
```

### Running a client

```bash
hsl-datacore run ../acme-data        # validate → ingest → dbt build (models + tests) → run log → notify
hsl-datacore run ../acme-data --skip-ingest --no-notify
```

`run` is what cron (or any orchestrator) calls. It exits 1 if any step failed, logs every step to `hsl_meta.run_log` in the warehouse, and reports to the client's `notifications`:

```yaml
notifications:
  - type: email
    secret: smtp_url          # smtp://user:password@smtp.example.com:587 (smtps:// for 465)
    to: [operaciones@example.com]
    when: failure             # failure (default) | always
```

Needs the `dbt` extra (`pip install 'hsl-datacore[ingest,dbt]'`). Working files go to `<client>/.hsl/` (gitignored).

### Dashboards and deployment (`small` profile)

```yaml
schedule: "0 5 * * *"              # when the VM runs `hsl-datacore run` (client timezone)
bi:
  adminEmail: luis@example.com     # Metabase admin; password in the metabase_admin_password secret
  domain: bi.example.com        # optional: HTTPS through Caddy
  # dashboards: [generic_erp_sales.executive, platform.health]   # default: all available
```

`hsl-datacore bi <client>` (and every `run`) creates or updates the Metabase dashboards of the enabled packages, querying as the read-only `bi_reader_dsn`. `hsl-datacore bundle <client> [--ssh-key ~/.ssh/id_ed25519.pub]` writes `deploy/` — Docker Compose (Postgres, Metabase, scheduled runner, nightly backups, optional Caddy), cloud-init for a VM from any provider, and a README with the Doppler secrets and setup steps. Commit it; regenerate after changing `client.yml`.

### Model packages

Ready-made analytics a client enables in `client.yml`, mapping each input to one of its raw tables. `hsl-datacore package generic_erp_sales` shows the inputs and their columns.

```yaml
packages:
  - name: generic_erp_sales
    inputs:
      sales_lines:
        from: erp.ventas_detalle
        columns:                     # input column: raw column or SQL (unmapped = same name)
          order_id: nro_factura
          order_date: fecha
          amount: cantidad * precio
          is_cancelled: anulado = 'S'
      customers: erp.clientes        # optional inputs can be left out
```

`generic_erp_sales` builds `serving.sales_daily`, `sales_monthly`, `sales_by_customer` and `sales_by_product` for BI tools.

Source connectors and ingestion need the `ingest` extra (`pip install 'hsl-datacore[ingest]'`; add `mssql` for SQL Server). New client repos pin the platform with it.

### Sources

| `type` | Secret | Options |
|---|---|---|
| `postgres`, `mysql`, `mssql`, `sqlite` | connection URL (`postgresql://user:pass@host:5432/db`) | `schema`, `tables`, `incremental: {table: cursor_column}` |
| `files` | — | `files: {table: path or glob}` (CSV, Excel), `sheet`, `delimiter`, `decimal` |
| `google_sheets` | service account JSON key | `spreadsheet` (id), `sheets` |

Each source lands in its own schema, `raw_<name>`. Tables are fully replaced on each run; tables with an `incremental` cursor are merged on their primary key. Table and column names are normalized to snake_case without accents (`Código Cliente` → `codigo_cliente`). Draft contracts (`stg_<source>__<table>`, `status: draft`) carry types, primary keys and hints for columns that may hold personal data; review them before use.

### Option C — API standalone

```bash
cd packages/api
pip install -e .
uvicorn hsl_api.main:app --reload
# → http://localhost:8000
# → http://localhost:8000/docs  (Swagger UI)
```

---

## ODCS Contract Format

Contracts are plain [ODCS v3.1.0](https://bitol-io.github.io/open-data-contract-standard/v3.1.0/): every contract is validated against the official ODCS JSON Schema (bundled, no extra install). hsl-datacore settings are ODCS `customProperties` with reserved names; any other custom properties are kept and ignored, so you can add your own.

```yaml
apiVersion: v3.1.0
kind: DataContract
id: urn:datacontract:staging:customers_orders
version: 1.0.0
status: active
name: customers_orders
description:
  purpose: Customer order records from raw S3 CSV source
team:
  name: data_team
tags: [staging, finance]

# hsl-datacore settings (reserved customProperties)
customProperties:
  - { property: layer, value: staging }              # raw | staging | intermediate | mart
  - { property: dbtSchema, value: analytics_staging }
  - { property: materialization, value: view }       # view | table | incremental
  - { property: schedule, value: "0 3 * * *" }
  - { property: freshnessSlaHours, value: 24 }       # optional
  - { property: partitionBy, value: order_date }     # optional

servers:
  - server: source
    type: s3
    location: s3://company-raw/customers/orders.csv

schema:
  - name: customers_orders
    physicalType: table
    properties:
      - name: customer_id
        logicalType: string
        required: true                               # → not_null
      - name: order_id
        logicalType: string
        required: true
        unique: true                                 # → unique
      - name: customer_email
        logicalType: string
        classification: restricted
        customProperties:
          - property: pii                            # personal data (Ley 7593 inventory)
            value: { category: contact, access: restricted, retention: 5y, purpose: invoicing }
      - name: status
        logicalType: string
        quality:                                     # → accepted_values
          - type: library
            metric: invalidValues
            mustBe: 0
            arguments:
              validValues: [pending, confirmed, shipped, delivered, cancelled]
```

### Reserved customProperties

| Level | Property | Values | Default |
|---|---|---|---|
| Contract | `layer` | `raw`, `staging`, `intermediate`, `mart` | `staging` |
| Contract | `materialization` | `view`, `table`, `incremental` | `view` |
| Contract | `dbtSchema` | dbt schema name | `analytics` |
| Contract | `schedule` | cron or Airflow preset | `@daily` |
| Contract | `freshnessSlaHours` | integer | — |
| Contract | `partitionBy` | column name | — |
| Contract | `source` | `<source>.<table>`: the ingested raw table the model reads | model reads `source('<layer>', '<model>')` |
| Column | `pii` | `{category, access: public\|internal\|restricted, retention, purpose}` | — |

### ODCS → dbt test mapping

| ODCS property attribute | Generated dbt test |
|---|---|
| `required: true`, `primaryKey: true`, or `{metric: nullValues, mustBe: 0}` | `not_null` |
| `{metric: invalidValues, arguments: {validValues: [...]}}` | `accepted_values` |
| `unique: true`, `primaryKey: true`, or `{metric: duplicateValues, mustBe: 0}` | `unique` |

See `packages/core/examples/contracts/` for more examples (S3, PostgreSQL, Kinesis).

---

## API Endpoints

| Method | Path | Description |
|---|---|---|
| `GET` | `/health` | Health check |
| `POST` | `/contracts` | Upload and save an ODCS contract |
| `GET` | `/contracts` | List all saved contracts |
| `GET` | `/contracts/{id}` | Get a contract by its ODCS id |
| `DELETE` | `/contracts/{id}` | Delete a contract |
| `POST` | `/contracts/{id}/generate` | Generate dbt + Airflow artifacts |
| `POST` | `/contracts/{id}/pr` | Open a GitHub PR with generated artifacts |
| `POST` | `/contracts/validate` | Validate a contract against ODCS v3.1.0 |
| `POST` | `/generate` | Stateless: generate from uploaded YAML |

### GitHub PR Automation

Set `GITHUB_TOKEN` in the environment (a PAT with `repo` scope), then:

```bash
curl -X POST http://localhost:8000/contracts/urn:datacontract:staging:customers_orders/pr \
  -H "Content-Type: application/json" \
  -d '{"repo": "your-org/your-dbt-repo", "base_branch": "main"}'
```

DataCore will create a branch `data-contract/customers_orders`, commit the generated dbt SQL, schema YAML, and Airflow DAG, then open a PR.

---

## Running Tests

```bash
pip install -e 'packages/core[dev,ingest]' -e 'packages/api[dev]'
pytest packages/core/tests/ packages/api/tests/ -v
```

---

## Contributing

1. Fork the repo and clone it locally.
2. Create a feature branch: `git checkout -b feat/my-feature`
3. Install both packages in editable mode:
   ```bash
   pip install -e packages/core -e packages/api
   ```
4. Make your changes and add tests.
5. Run the test suite: `pytest packages/core/tests/ packages/api/tests/`
6. Open a PR against `main`.

---

## License

MIT License — Luis Bobadilla Dias
