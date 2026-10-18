# packages/api/src/hsl_api/routers/generate.py
from fastapi import APIRouter, UploadFile

from hsl_api.models import GeneratedArtifacts
from hsl_api.parsing import parse_or_422

router = APIRouter()


@router.post("/", response_model=GeneratedArtifacts)
async def generate(file: UploadFile):
    """
    Generate dbt SQL, schema.yml, sources.yml, and Airflow DAG from an ODCS contract.

    Returns all artifacts as strings in a JSON response.
    """
    return GeneratedArtifacts.from_contract(parse_or_422(await file.read()))
