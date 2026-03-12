# src/hsl_datacore/cli/main.py
from pathlib import Path

import typer

from hsl_datacore.contracts.loader import load_contract, validate_contract
from hsl_datacore.io.filesystem import write_project_files

app = typer.Typer(help="HSL DataCore – ODCS contracts → dbt + Airflow")


@app.command("generate")
def generate(
    contract: str = typer.Argument(..., help="Path to ODCS contract YAML"),
    output: str = typer.Option("./generated_project", help="Base output path"),
    validate_only: bool = typer.Option(False, "--validate-only", help="Validate contract without generating files"),
):
    """
    Generate dbt + Airflow files from an ODCS data contract.
    Use --validate-only to lint the contract without writing any files.
    """
    contract_path = Path(contract)

    if validate_only:
        try:
            passed, errors = validate_contract(contract_path)
        except RuntimeError as e:
            typer.echo(str(e), err=True)
            raise typer.Exit(code=2)

        if passed:
            typer.echo(f"✅ Contract '{contract_path.name}' is valid")
        else:
            typer.echo(f"❌ Contract '{contract_path.name}' failed validation:")
            for err in errors:
                typer.echo(f"   • {err}")
            raise typer.Exit(code=1)
        return

    contract_obj = load_contract(contract_path)
    out_path = Path(output)
    write_project_files(contract_obj, out_path)
    typer.echo(f"✅ Generated project for '{contract_obj.dataset_name}' in {out_path}")
