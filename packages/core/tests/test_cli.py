from pathlib import Path

from typer.testing import CliRunner

from hsl_datacore.cli.main import app

BASE_DIR = Path(__file__).resolve().parents[1]
CONTRACTS_DIR = BASE_DIR / "examples" / "contracts"

runner = CliRunner()


def test_generate_subcommand_writes_files(tmp_path):
    result = runner.invoke(
        app, ["generate", str(CONTRACTS_DIR / "customers_orders.yml"), "--output", str(tmp_path)]
    )
    assert result.exit_code == 0, result.output
    assert (tmp_path / "dbt" / "models" / "staging" / "customers_orders.sql").exists()
    assert (tmp_path / "dbt" / "models" / "staging" / "customers_orders_sources.yml").exists()


def test_generate_dry_run_writes_nothing(tmp_path):
    result = runner.invoke(
        app, ["generate", str(CONTRACTS_DIR), "--output", str(tmp_path), "--dry-run"]
    )
    assert result.exit_code == 0, result.output
    assert not any(tmp_path.iterdir())


def test_generate_missing_path_exits_1(tmp_path):
    result = runner.invoke(app, ["generate", str(tmp_path / "nope.yml")])
    assert result.exit_code == 1


def test_generate_target_selects_generators(tmp_path):
    result = runner.invoke(
        app,
        ["generate", str(CONTRACTS_DIR / "customers_orders.yml"), "--output", str(tmp_path), "--target", "dbt"],
    )
    assert result.exit_code == 0, result.output
    assert (tmp_path / "dbt" / "models" / "staging" / "customers_orders.sql").exists()
    assert not (tmp_path / "airflow").exists()


def test_generate_unknown_target_exits_1(tmp_path):
    result = runner.invoke(
        app, ["generate", str(CONTRACTS_DIR / "customers_orders.yml"), "--output", str(tmp_path), "-t", "nope"]
    )
    assert result.exit_code == 1
    assert not any(tmp_path.iterdir())


def test_validate_only_passes_for_examples():
    result = runner.invoke(app, ["generate", str(CONTRACTS_DIR), "--validate-only"])
    assert result.exit_code == 0, result.output
    assert "is valid" in result.output


def test_validate_only_fails_with_errors(tmp_path):
    bad = tmp_path / "bad.yml"
    bad.write_text("apiVersion: 3.1.0\nkind: DataContract\nid: x\nstatus: active\n")
    result = runner.invoke(app, ["generate", str(bad), "--validate-only"])
    assert result.exit_code == 1
    assert "failed validation" in result.output


def test_generate_invalid_contract_exits_1(tmp_path):
    bad = tmp_path / "bad.yml"
    bad.write_text("apiVersion: 3.1.0\nkind: DataContract\nid: x\nstatus: active\n")
    result = runner.invoke(app, ["generate", str(bad), "--output", str(tmp_path / "out")])
    assert result.exit_code == 1
    assert not (tmp_path / "out").exists()
