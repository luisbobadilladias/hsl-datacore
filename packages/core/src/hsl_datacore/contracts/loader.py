# src/hsl_datacore/contracts/loader.py
import json
from functools import cache
from importlib.resources import files
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft201909Validator
from pydantic import ValidationError

from .models import Contract

ODCS_SCHEMA_FILE = "odcs-json-schema-v3.1.0.json"


class ContractError(ValueError):
    """A contract is not valid ODCS v3.1.0, or its hsl-datacore settings are invalid."""

    def __init__(self, source: str, errors: list[str]):
        self.errors = errors
        super().__init__(f"{source}: " + "; ".join(errors))


@cache
def _validator() -> Draft201909Validator:
    schema = json.loads(files("hsl_datacore.contracts").joinpath("schema", ODCS_SCHEMA_FILE).read_text())
    return Draft201909Validator(schema)


def _schema_errors(data: Any) -> list[str]:
    if not isinstance(data, dict):
        return ["contract must be a YAML mapping"]
    errors = sorted(_validator().iter_errors(data), key=lambda e: list(e.absolute_path))
    return [f"{'/'.join(map(str, e.absolute_path)) or '<root>'}: {e.message}" for e in errors]


def parse_contract(data: Any, source: str = "<contract>") -> Contract:
    """Validate parsed YAML against the ODCS v3.1.0 JSON Schema and build a Contract."""
    errors = _schema_errors(data)
    if errors:
        raise ContractError(source, errors)
    try:
        return Contract.model_validate(data)
    except ValidationError as e:
        errors = [f"{'/'.join(map(str, err['loc'])) or '<root>'}: {err['msg']}" for err in e.errors()]
        raise ContractError(source, errors) from None


def load_contract(path: str | Path) -> Contract:
    """Parse an ODCS v3.1.0 YAML file into a Contract model. Raises ContractError if invalid."""
    path = Path(path)
    return parse_contract(yaml.safe_load(path.read_text()), source=path.name)


def validate_contract(path: str | Path) -> tuple[bool, list[str]]:
    """
    Validate an ODCS contract file against the ODCS v3.1.0 JSON Schema
    and hsl-datacore's settings.

    Returns (passed, list_of_error_messages).
    """
    try:
        load_contract(path)
    except ContractError as e:
        return False, e.errors
    except yaml.YAMLError as e:
        return False, [f"invalid YAML: {e}"]
    return True, []
