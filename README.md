# HSL DataCore

HSL DataCore is the core engine of the HappyStep Labs Data Platform Builder.  
It reads a **data contract** (YAML) and automatically generates:

- dbt model SQL files  
- dbt `schema.yml`  
- Airflow DAG boilerplate  

This is the foundation for the upcoming DataCore backend and UI.  
For now, the project focuses on **contract → code generation**.

---

## Quick Start

### Clone the repository

```bash
git clone https://github.com/yourusername/hsl-datacore.git
cd hsl-datacore
```

### Create/Activate Python Environment

``` bash
python3 -m venv .venv
source .venv/bin/activate     # macOS / Linux
# OR
.\.venv\Scripts\activate     # Windows
```

### Install Python Dependencies

```bash 
pip3 install -r requirements.txt

```

### Generate Project with CLI

```bash
hsl-datacore generate \
    examples/contracts/customers_orders.yml \
    --output ./examples/generated_project
```

## Directory Structure

```
hsl-datacore/
├─ src/hsl_datacore/
│  ├─ contracts/
│  ├─ generators/
│  ├─ io/
│  └─ cli/
├─ examples/
│  ├─ contracts/
│  └─ generated_project/  (created after running CLI)
├─ tests/
├─ README.md
├─ requirements.txt
└─ .gitignore
```

## Data Contract Format (v0)
An example contract (examples/contracts/customers_orders.yml):

```yaml
dataset_name: customers_orders
layer: staging
owner: data_team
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

##  CLI Reference

### Generate dbt + Airflow files

```bash
hsl-datacore generate <contract-file> --output <output-directory>

```

### Example

```bash
hsl-datacore generate examples/contracts/customers_orders.yml --output ./generated
```

## Roadmap

- Add support for AWS Glue Crawlers & Classifiers
- Add support for Lake Formation tags
- Add Pydantic code generation for schema validation
- Add automatic unit tests for each generated dataset
- Add GitHub PR auto-creation
- Build FastAPI backend
- Build web UI to edit/manage contracts
- Build HSL DataCore “Pro” edition for AWS platform automation

## Contributing

Contributions, issues, and feature requests are welcome!

## License

MIT License

Made with ❤️ by HappyStep Labs
