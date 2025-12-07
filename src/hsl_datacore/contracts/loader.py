# src/hsl_datacore/contracts/loader.py
from pathlib import Path
from typing import Union
import yaml

from .models import Contract

def load_contract(path: Union[str, Path]) -> Contract:
    path = Path(path)
    data = yaml.safe_load(path.read_text())
    return Contract(**data)