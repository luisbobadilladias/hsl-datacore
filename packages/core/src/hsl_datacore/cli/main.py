# src/hsl_datacore/cli/main.py
from pathlib import Path

import typer
from rich import box
from rich.console import Console
from rich.table import Table

from hsl_datacore.contracts.loader import load_contract, validate_contract
from hsl_datacore.io.filesystem import write_project_files

app = typer.Typer(help="HSL DataCore – ODCS contracts → dbt + Airflow", add_completion=False)
console = Console()
err_console = Console(stderr=True)


@app.command("generate")
def generate(
    contract: str = typer.Argument(..., help="Path to ODCS contract YAML"),
    output: str = typer.Option("./generated_project", help="Base output path"),
    validate_only: bool = typer.Option(False, "--validate-only", help="Validate without generating files"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Show what would be generated without writing files"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Show parsed contract details"),
):
    """
    Generate dbt + Airflow files from an ODCS data contract.
    """
    contract_path = Path(contract)

    if not contract_path.exists():
        err_console.print(f"[bold red]Error:[/] Contract file not found: {contract_path}")
        raise typer.Exit(code=1)

    # ── load ─────────────────────────────────────────────────────────
    try:
        contract_obj = load_contract(contract_path)
    except Exception as e:
        err_console.print(f"[bold red]Error parsing contract:[/] {e}")
        raise typer.Exit(code=1)

    if verbose:
        details = Table(box=box.SIMPLE, show_header=False, pad_edge=False)
        details.add_column("Field", style="dim")
        details.add_column("Value")
        details.add_row("id", contract_obj.id)
        details.add_row("name", contract_obj.name)
        details.add_row("status", contract_obj.status)
        details.add_row("owner", contract_obj.owner)
        details.add_row("layer", contract_obj.x_hsl.layer)
        details.add_row("materialization", contract_obj.x_hsl.materialization)
        details.add_row("dbt_schema", contract_obj.x_hsl.dbt_schema)
        details.add_row("schedule", contract_obj.x_hsl.schedule)
        details.add_row("tags", ", ".join(contract_obj.tags))
        console.print(details)

    # ── validate-only ────────────────────────────────────────────────
    if validate_only:
        try:
            passed, errors = validate_contract(contract_path)
        except RuntimeError as e:
            err_console.print(f"[bold yellow]Warning:[/] {e}")
            raise typer.Exit(code=2)

        if passed:
            console.print(f"[bold green]✓[/] Contract [bold]{contract_path.name}[/] is valid")
        else:
            console.print(f"[bold red]✗[/] Contract [bold]{contract_path.name}[/] failed validation:")
            for err in errors:
                console.print(f"  [red]•[/] {err}")
            raise typer.Exit(code=1)
        return

    # ── dry-run ──────────────────────────────────────────────────────
    out_path = Path(output)

    if dry_run:
        console.print("\n[bold]Dry run[/] — no files written\n")
        table = Table("Artifact", "Path", box=box.ROUNDED, show_lines=False)
        layer = contract_obj.x_hsl.layer
        name = contract_obj.dataset_name
        table.add_row("dbt model SQL",   str(out_path / "dbt" / "models" / layer / f"{name}.sql"))
        table.add_row("dbt schema YAML", str(out_path / "dbt" / "models" / layer / f"{name}_schema.yml"))
        table.add_row("Airflow DAG",     str(out_path / "airflow" / "dags" / f"{name}_dag.py"))
        console.print(table)
        return

    # ── generate ─────────────────────────────────────────────────────
    written = write_project_files(contract_obj, out_path)

    table = Table("Artifact", "Path", box=box.ROUNDED, show_lines=False)
    for f in written:
        table.add_row(f.artifact_type, str(f.path))

    console.print(f"\n[bold green]✓[/] Generated [bold]{contract_obj.dataset_name}[/]\n")
    console.print(table)
