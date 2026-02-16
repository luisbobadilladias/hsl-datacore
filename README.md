# ⚠️ Project Status: Archived

# HSL DataCore

**Version:** `v0.1.1`  
**Status:** Early Prototype (Contract → Code Generator)

HSL DataCore is the core engine of the HappyStep Labs Data Platform Builder.  
It reads a **data contract** written in YAML and automatically generates:

- dbt model SQL (with `config(materialized=..., schema=...)`)
- dbt `schema.yml` including tests derived from `quality_rules`
- Airflow DAG boilerplate using contract metadata

This marks the very first stage of a fully contract-driven data platform.

---

## 🚀 Quick Start

### 1. Clone the repository

```bash
git clone https://github.com/yourusername/hsl-datacore.git
cd hsl-datacore
```

### 2. Create & activate a virtual environment

```bash
python3 -m venv .venv
source .venv/bin/activate       # macOS / Linux
# OR
.\.venv\Scripts\activate       # Windows
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
pip install -e .     # Install the hsl-datacore CLI in editable mode
```

### 4. Generate files from a contract

```bash
hsl-datacore examples/contracts/customers_orders.yml --output ./examples/generated_project
```

You will see:

```
✅ Generated project for 'customers_orders' in examples/generated_project
```

Inside `examples/generated_project/` you will find:

```
dbt/models/<layer>/*.sql
dbt/models/<layer>/*_schema.yml
airflow/dags/*.py
```

---

## 📁 Repository Structure

```
hsl-datacore/
├─ src/hsl_datacore/
│  ├─ contracts/      # Contract models + loader (Pydantic)
│  ├─ generators/     # dbt + Airflow code generators
│  ├─ io/             # Filesystem project writer
│  └─ cli/            # hsl-datacore CLI
├─ examples/
│  ├─ contracts/      # Example contract YAMLs
│  └─ generated_project/
├─ tests/             # Minimal pytest suite
├─ README.md
├─ pyproject.toml
├─ requirements.txt
└─ .gitignore
```

---

## 🧩 Data Contract Specification (v0.1.1)

Example: `examples/contracts/customers_orders.yml`  
(**Updated with `dbt_schema` and `materialization`**)

```yaml
dataset_name: customers_orders
layer: staging
owner: data_team

# NEW in v0.1.1
dbt_schema: analytics_staging
materialization: view

source:
  type: s3_csv
  path: s3://company-raw/customers/orders.csv
  schedule: "0 3 * * *"

schema:
  - name: customer_id
    type: string
    nullable: false
  - name: order_id
    type: string
    nullable: false
  - name: order_date
    type: date
    nullable: false
  - name: total_amount
    type: decimal
    nullable: true

quality_rules:
  - type: not_null
    columns: [customer_id, order_id, order_date]
  - type: unique
    columns: [order_id]

tags:
  - staging
  - finance
```

### ✔ What DataCore does with this contract

- Adds `config(materialized=..., schema=...)` to dbt model  
- Generates SQL selecting every column  
- Converts `quality_rules` → dbt tests in `schema.yml`  
- Generates a DAG named `{dataset_name}_ingestion`  
- Uses `source.schedule` as Airflow DAG schedule  

---

## 🧪 Tests

Run:

```bash
pytest
```

Tests currently validate:

- dbt SQL contains the expected columns  
- dbt schema.yml includes tests derived from `quality_rules`  
- Contracts load correctly via Pydantic  

---

## 🧭 Roadmap (Short-Term)

Before building the FastAPI backend, this core repo will continue to evolve:

- Add richer Airflow DAG templates (`default_args`, retries, stub operators)
- Add contract validation mode (`--validate-only`)
- Add project layout generator (`dbt_project.yml`, macros/, tests/)
- Add more source types (postgres, kinesis, local files)
- Expand contract spec (`freshness_sla`, partitioning, db_schema, owners)
- Add rich CLI output + colors (success, warnings, errors)

---

## 🏗️ Roadmap (Future Repos)

### **Next repo:** `hsl-datacore-api` (FastAPI backend)
- Contract CRUD  
- Generation orchestration  
- GitHub PR automation  
- Contract validation endpoint  

### Future: `hsl-datacore-ui`
- Visual contract builder  
- Dataset catalog  
- DAG + lineage preview  

---

## 🤝 Contributing

Issues, ideas, and contributions are welcome!

---

## 📄 License

MIT License  
Made with ❤️ by **HappyStep Labs**
