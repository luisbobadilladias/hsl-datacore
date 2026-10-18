# packages/api/src/hsl_api/parsing.py
import yaml
from fastapi import HTTPException

from hsl_datacore.contracts.loader import ContractError, parse_contract
from hsl_datacore.contracts.models import Contract


def contract_errors(yaml_bytes: bytes) -> list[str]:
    """Validation errors for an uploaded contract; empty when valid."""
    try:
        parse_contract(yaml.safe_load(yaml_bytes))
    except ContractError as e:
        return e.errors
    except yaml.YAMLError as e:
        return [f"invalid YAML: {e}"]
    return []


def parse_or_422(yaml_bytes: bytes) -> Contract:
    """Parse an uploaded ODCS contract, or raise HTTP 422 listing every validation error."""
    try:
        return parse_contract(yaml.safe_load(yaml_bytes))
    except ContractError as e:
        raise HTTPException(status_code=422, detail={"message": "Invalid contract", "errors": e.errors}) from e
    except yaml.YAMLError as e:
        raise HTTPException(status_code=422, detail={"message": "Invalid YAML", "errors": [str(e)]}) from e
