# packages/api/src/hsl_api/routers/contracts.py
import tempfile
from pathlib import Path

from fastapi import APIRouter, HTTPException, UploadFile

from hsl_datacore.contracts.loader import load_contract, validate_contract

router = APIRouter()


@router.post("/validate")
async def validate(file: UploadFile):
    """
    Validate an ODCS v3.1.0 contract YAML using datacontract-cli.

    Returns { valid: bool, errors: [str] }.

    Note: requires datacontract-cli (Python 3.10+).
    Install on the API server: pip install 'datacontract-cli[all]'
    """
    contents = await file.read()
    with tempfile.NamedTemporaryFile(suffix=".yml", delete=False) as tmp:
        tmp.write(contents)
        tmp_path = Path(tmp.name)

    try:
        passed, errors = validate_contract(tmp_path)
        return {"valid": passed, "errors": errors}
    except RuntimeError as e:
        raise HTTPException(status_code=501, detail=str(e))
    finally:
        tmp_path.unlink(missing_ok=True)
