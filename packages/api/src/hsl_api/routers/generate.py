# packages/api/src/hsl_api/routers/generate.py
import tempfile
from pathlib import Path

from fastapi import APIRouter, HTTPException, UploadFile

from hsl_api.models import GeneratedArtifacts
from hsl_datacore.contracts.loader import load_contract

router = APIRouter()


@router.post("/", response_model=GeneratedArtifacts)
async def generate(file: UploadFile):
    """
    Generate dbt SQL, schema.yml, sources.yml, and Airflow DAG from an ODCS contract.

    Returns all artifacts as strings in a JSON response.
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

    return GeneratedArtifacts.from_contract(contract)
