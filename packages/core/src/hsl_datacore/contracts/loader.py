# src/hsl_datacore/contracts/loader.py
from pathlib import Path

import yaml

from .models import Contract


def load_contract(path: str | Path) -> Contract:
    """Parse an ODCS v3.1.0 YAML file into a Contract model."""
    path = Path(path)
    data = yaml.safe_load(path.read_text())
    return Contract(**data)


def validate_contract(path: str | Path) -> tuple[bool, list[str]]:
    """
    Validate an ODCS contract file using datacontract-cli.

    Returns (passed, list_of_error_messages).

    Requirements:
        pip install 'datacontract-cli[all]'
        Python >= 3.10
    """
    try:
        from datacontract.data_contract import DataContract
    except ImportError:
        raise RuntimeError(
            "datacontract-cli is required for validation.\n"
            "Install with: pip install 'datacontract-cli[all]'\n"
            "Note: requires Python 3.10+"
        ) from None

    dc = DataContract(data_contract_file=str(path))
    run = dc.lint()
    errors = [
        check.reason
        for check in run.checks
        if not check.passed and check.reason
    ]
    return run.has_passed(), errors
