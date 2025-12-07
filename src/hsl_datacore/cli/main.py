# src/hsl_datacore/cli/main.py
import typer
from pathlib import Path

from hsl_datacore.contracts.loader import load_contract
from hsl_datacore.io.filesystem import write_project_files

app = typer.Typer()

@app.command()
def generate(
    contract: str = typer.Argument(..., help="Path to contract YAML"),
    output: str = typer.Option("./generated_project", help="Base output path"),
):
    contract_obj = load_contract(contract)
    out_path = Path(output)
    write_project_files(contract_obj, out_path)
    typer.echo(f"✅ Generated project for '{contract_obj.dataset_name}' in {out_path}")

def run():
    app()

if __name__ == "__main__":
    run()