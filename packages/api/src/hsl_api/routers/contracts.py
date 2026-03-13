# packages/api/src/hsl_api/routers/contracts.py
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import List

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from sqlmodel import Session, select

from hsl_datacore.contracts.loader import load_contract, validate_contract
from hsl_datacore.generators.airflow import generate_airflow_dag
from hsl_datacore.generators.dbt import generate_dbt_model_sql, generate_dbt_schema_yaml
from hsl_api.database import get_session
from hsl_api.models import ContractRecord, ContractSummary, GeneratedArtifacts

router = APIRouter()


# ── helpers ────────────────────────────────────────────────────────────────

def _parse_yaml_to_contract(yaml_bytes: bytes):
    """Write bytes to a temp file, parse, and return (contract_obj, tmp_path)."""
    with tempfile.NamedTemporaryFile(suffix=".yml", delete=False) as tmp:
        tmp.write(yaml_bytes)
        tmp_path = Path(tmp.name)
    try:
        return load_contract(tmp_path), tmp_path
    except Exception as e:
        tmp_path.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=f"Invalid contract YAML: {e}")


# ── validate (stateless) ───────────────────────────────────────────────────

@router.post("/validate")
async def validate(file: UploadFile):
    """
    Validate an ODCS v3.1.0 contract using datacontract-cli (stateless, not saved).
    Returns { valid: bool, errors: [str] }.
    Requires Python 3.10+ and datacontract-cli installed on the server.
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


# ── CRUD ───────────────────────────────────────────────────────────────────

@router.post("", response_model=ContractSummary, status_code=201)
async def create_contract(file: UploadFile, session: Session = Depends(get_session)):
    """Upload and save an ODCS contract YAML."""
    contents = await file.read()
    contract_obj, tmp_path = _parse_yaml_to_contract(contents)
    tmp_path.unlink(missing_ok=True)

    existing = session.get(ContractRecord, contract_obj.id)
    if existing:
        # upsert: update yaml + timestamps
        existing.yaml_content = contents.decode()
        existing.name = contract_obj.name
        existing.status = contract_obj.status
        existing.owner = contract_obj.owner
        existing.updated_at = datetime.now(timezone.utc)
        session.add(existing)
        session.commit()
        session.refresh(existing)
        return existing

    record = ContractRecord(
        id=contract_obj.id,
        name=contract_obj.name,
        status=contract_obj.status,
        owner=contract_obj.owner,
        yaml_content=contents.decode(),
    )
    session.add(record)
    session.commit()
    session.refresh(record)
    return record


@router.get("", response_model=List[ContractSummary])
def list_contracts(session: Session = Depends(get_session)):
    """List all saved contracts."""
    return session.exec(select(ContractRecord)).all()


@router.get("/{contract_id}", response_model=ContractSummary)
def get_contract(contract_id: str, session: Session = Depends(get_session)):
    """Fetch a contract by its ODCS id."""
    record = session.get(ContractRecord, contract_id)
    if not record:
        raise HTTPException(status_code=404, detail="Contract not found")
    return record


@router.delete("/{contract_id}", status_code=204)
def delete_contract(contract_id: str, session: Session = Depends(get_session)):
    """Delete a contract."""
    record = session.get(ContractRecord, contract_id)
    if not record:
        raise HTTPException(status_code=404, detail="Contract not found")
    session.delete(record)
    session.commit()


@router.post("/{contract_id}/generate", response_model=GeneratedArtifacts)
def generate_for_contract(contract_id: str, session: Session = Depends(get_session)):
    """Generate dbt + Airflow artifacts for a saved contract."""
    record = session.get(ContractRecord, contract_id)
    if not record:
        raise HTTPException(status_code=404, detail="Contract not found")

    contract_obj, tmp_path = _parse_yaml_to_contract(record.yaml_content.encode())
    tmp_path.unlink(missing_ok=True)

    return GeneratedArtifacts(
        dataset_name=contract_obj.dataset_name,
        dbt_model_sql=generate_dbt_model_sql(contract_obj),
        dbt_schema_yaml=generate_dbt_schema_yaml(contract_obj),
        airflow_dag=generate_airflow_dag(contract_obj),
    )
