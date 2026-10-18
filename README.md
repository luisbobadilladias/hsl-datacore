# hsl-datacore

**Version:** `v1.0.0` &nbsp;·&nbsp; **Status:** Active

hsl-datacore is a contract-driven data platform builder developed by Luis Bobadilla Dias.

Write an [ODCS v3.1.0](https://bitol-io.github.io/open-data-contract-standard/v3.1.0/) data contract in YAML — DataCore validates it and automatically generates your dbt models, schema tests, and Airflow DAGs.

---

## Stack

| Layer | Technology |
|---|---|
| Contract schema | [Open Data Contract Standard (ODCS) v3.1.0](https://bitol-io.github.io/open-data-contract-standard/v3.1.0/) |
| Validation engine | [datacontract-cli](https://github.com/datacontract/datacontract-cli) (Python) |
| Core / CLI | Python · Pydantic v2 · Typer · Rich — `packages/core` |
| API | FastAPI · SQLModel · SQLite — `packages/api` |
| UI | [Data Contract Editor](https://github.com/datacontract/datacontract-editor) — `packages/ui` |

---

## Monorepo Layout

```
hsl-datacore/
├── packages/
│   ├── core/               # ODCS loader, dbt + Airflow generators, CLI
│   │   ├── src/hsl_datacore/
│   │   │   ├── contracts/  # models.py, loader.py
│   │   │   ├── generators/ # dbt.py, airflow.py, project.py
│   │   │   ├── io/         # filesystem.py
│   │   │   └── cli/        # main.py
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
pip install -e .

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

# Validate a contract (requires Python 3.10+ and datacontract-cli)
pip install 'datacontract-cli[all]'
hsl-datacore generate examples/contracts/customers_orders.yml --validate-only
```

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

Contracts follow [ODCS v3.1.0](https://bitol-io.github.io/open-data-contract-standard/v3.1.0/) with HSL-specific extensions under the `x_hsl` key.

```yaml
apiVersion: 3.1.0
kind: DataContract
id: urn:datacontract:staging:customers_orders
status: active
name: customers_orders
description: Customer order records from raw S3 CSV source
owner: data_team
owners:
  - data_team
  - backend_team
tags:
  - staging
  - finance

# HSL-specific extensions
x_hsl:
  layer: staging              # raw | staging | intermediate | mart
  dbt_schema: analytics_staging
  materialization: view       # view | table | incremental
  schedule: "0 3 * * *"
  freshness_sla_hours: 24     # optional SLA
  partition_by: order_date    # optional partition column

servers:
  source:
    type: s3
    location: s3://company-raw/customers/orders.csv

schema:
  - name: customers_orders
    type: table
    properties:
      - name: customer_id
        type: string
        required: true          # → not_null dbt test
      - name: order_id
        type: string
        required: true
        quality:
          - type: unique        # → unique dbt test
      - name: status
        type: string
        enum: [pending, confirmed, shipped, delivered, cancelled]
        # → accepted_values dbt test
```

### ODCS → dbt test mapping

| ODCS property attribute | Generated dbt test |
|---|---|
| `required: true` | `not_null` |
| `enum: [...]` | `accepted_values` |
| `quality: [{type: unique}]` | `unique` |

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
| `POST` | `/contracts/validate` | Validate a contract (datacontract-cli) |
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
# Core (44 tests)
cd packages/core && pytest tests/ -v

# API (16 tests)
cd packages/api && pytest tests/ -v

# Both from repo root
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
