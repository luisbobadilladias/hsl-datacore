# packages/api/src/hsl_api/routers/generate.py
import tempfile
from pathlib import Path

from fastapi import APIRouter, HTTPException, UploadFile

from hsl_datacore.contracts.loader import load_contract
from hsl_datacore.generators.airflow import generate_airflow_dag
from hsl_datacore.generators.dbt import (
    generate_dbt_model_sql,
    generate_dbt_schema_yaml,
    generate_dbt_sources_yaml,
)

router = APIRouter()


@router.post("/")
async def generate(file: UploadFile):
    """
    Generate dbt SQL, dbt schema.yml, and Airflow DAG from an ODCS contract.

    Returns all three artifacts as strings in a JSON response.
    """
    contents = await file.read()
    with tempfile.NamedTemporaryFile(suffix=".yml", delete=False) as tmp:
        tmp.write(contents)
        tmp_path = Path(tmp.name)

    try:
        contract = load_contract(tmp_path)
    except Exception as e:
        raise HTTPException(status_code=422, detail=f"Invalid contract: {e}") from e
    finally:
        tmp_path.unlink(missing_ok=True)

    return {
        "dataset_name": contract.dataset_name,
        "dbt_model_sql": generate_dbt_model_sql(contract),
        "dbt_schema_yaml": generate_dbt_schema_yaml(contract),
        "dbt_sources_yaml": generate_dbt_sources_yaml(contract),
        "airflow_dag": generate_airflow_dag(contract),
    }
