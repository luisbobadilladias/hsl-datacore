import csv
import io
from pathlib import Path

from typer.testing import CliRunner

from hsl_datacore.cli.main import app
from hsl_datacore.contracts.loader import load_contract
from hsl_datacore.docs import (
    PII_INVENTORY_COLUMNS,
    generate_data_dictionary,
    generate_pii_inventory_csv,
    pii_inventory_rows,
)

BASE_DIR = Path(__file__).resolve().parents[1]
CONTRACTS_DIR = BASE_DIR / "examples" / "contracts"


def _all():
    return [load_contract(p) for p in sorted(CONTRACTS_DIR.glob("*.yml"))]


def test_dictionary_covers_every_contract_and_column():
    contracts = _all()
    md = generate_data_dictionary(contracts)
    for c in contracts:
        assert f"## {c.name}" in md
        for prop in c.primary_object.properties:
            assert f"| `{prop.name}` |" in md


def test_dictionary_shows_checks_and_personal_data():
    md = generate_data_dictionary(_all())
    assert "one of: active, inactive, suspended, deleted" in md
    assert "contact (restricted)" in md
    assert "prod-db.internal:5432/app.public" in md


def test_pii_inventory_lists_only_tagged_columns():
    rows = pii_inventory_rows(_all())
    assert [(r["table"], r["column"]) for r in rows] == [("users_postgres", "email"), ("users_postgres", "full_name")]
    email = rows[0]
    assert email["pii_category"] == "contact"
    assert email["access"] == "restricted"
    assert email["retention"] == "5y"
    assert email["source_type"] == "postgres"


def test_pii_inventory_csv_has_header_and_rows():
    parsed = list(csv.DictReader(io.StringIO(generate_pii_inventory_csv(_all()))))
    assert list(parsed[0]) == PII_INVENTORY_COLUMNS
    assert len(parsed) == 2


def test_docs_command_writes_both_files(tmp_path):
    result = CliRunner().invoke(app, ["docs", str(CONTRACTS_DIR), "--output", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "data_dictionary.md").read_text().startswith("# Data dictionary")
    assert "users_postgres,email" in (tmp_path / "pii_inventory.csv").read_text().replace('"', "")
    assert "2 personal-data column(s)" in result.output
