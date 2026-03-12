# HSL DataCore

**Version:** `v0.2.0`
**Status:** Active Development

HSL DataCore is a contract-driven data platform builder by HappyStep Labs.
Write an [ODCS v3.1.0](https://bitol-io.github.io/open-data-contract-standard/v3.1.0/) data contract in YAML — DataCore validates it and generates your dbt models and Airflow DAGs automatically.

---

## Stack

| Layer | Technology |
|---|---|
| Contract schema | [Open Data Contract Standard (ODCS) v3.1.0](https://bitol-io.github.io/open-data-contract-standard/v3.1.0/) |
| Validation engine | [datacontract-cli](https://github.com/datacontract/datacontract-cli) (Python) |
| Core / CLI | Python + Pydantic + Typer (`packages/core`) |
| API | FastAPI + uvicorn (`packages/api`) |
| UI | [Data Contract Editor](https://github.com/datacontract/datacontract-editor) (`packages/ui`) |

---

## Monorepo Layout

```
hsl-datacore/
├── packages/
│   ├── core/               # ODCS loader, dbt + Airflow generators, CLI
│   ├── api/                # FastAPI service wrapping core
│   └── ui/                 # Data Contract Editor frontend
├── README.md
└── RUNBOOK.md
```

---

## Quick Start

### Core CLI

```bash
cd packages/core
python3 -m venv .venv && source .venv/bin/activate
pip install -e .

# Generate dbt + Airflow files from a contract
hsl-datacore generate examples/contracts/customers_orders.yml

# Validate a contract only (requires Python 3.10+ and datacontract-cli)
pip install 'datacontract-cli[all]'
hsl-datacore generate examples/contracts/customers_orders.yml --validate-only
```

### API

```bash
cd packages/api
pip install -e .
uvicorn hsl_api.main:app --reload
# → http://localhost:8000
# → http://localhost:8000/docs  (Swagger UI)
```

### UI

```bash
# No install needed
npx datacontract-editor
# → http://localhost:3000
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
tags:
  - staging
  - finance

# HSL-specific extensions
x_hsl:
  layer: staging
  dbt_schema: analytics_staging
  materialization: view
  schedule: "0 3 * * *"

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
        required: true         # → not_null dbt test
      - name: order_id
        type: string
        required: true
        quality:
          - type: unique        # → unique dbt test
      - name: status
        type: string
        required: true
        enum: [pending, confirmed, shipped]   # → accepted_values dbt test
```

### ODCS → dbt test mapping

| ODCS property attribute | Generated dbt test |
|---|---|
| `required: true` | `not_null` |
| `enum: [...]` | `accepted_values` |
| `quality: [{type: unique}]` | `unique` |

---

## API Endpoints

```
GET  /health
POST /contracts/validate     → { valid: bool, errors: [str] }
POST /generate               → { dataset_name, dbt_model_sql, dbt_schema_yaml, airflow_dag }
```

---

## Running Tests

```bash
cd packages/core
pytest tests/ -v
```

---

## License

MIT License
Made with ❤️ by **HappyStep Labs**
