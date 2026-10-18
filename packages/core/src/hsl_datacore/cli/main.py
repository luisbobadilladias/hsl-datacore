# src/hsl_datacore/cli/main.py
from pathlib import Path

import typer
from rich import box
from rich.console import Console
from rich.rule import Rule
from rich.table import Table

from hsl_datacore.contracts.loader import load_contract, validate_contract
from hsl_datacore.contracts.models import Contract
from hsl_datacore.io.filesystem import write_artifacts
from hsl_datacore.registry import available_generators, build_artifacts

app = typer.Typer(help="hsl-datacore – ODCS contracts → dbt + Airflow", add_completion=False)
console = Console()
err_console = Console(stderr=True)


@app.callback()
def main() -> None:
    """hsl-datacore – ODCS contracts → dbt + Airflow"""
    # A callback keeps Typer in multi-command mode, so `hsl-datacore generate …` works
    # even while `generate` is the only command.


def _load_safe(contract_path: Path) -> Contract:
    try:
        return load_contract(contract_path)
    except Exception as e:
        err_console.print(f"[bold red]Error parsing[/] {contract_path.name}: {e}")
        raise typer.Exit(code=1) from None


def _print_verbose(contract_obj: Contract) -> None:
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
    if contract_obj.x_hsl.freshness_sla_hours:
        details.add_row("freshness_sla_hours", str(contract_obj.x_hsl.freshness_sla_hours))
    if contract_obj.x_hsl.partition_by:
        details.add_row("partition_by", contract_obj.x_hsl.partition_by)
    details.add_row("tags", ", ".join(contract_obj.tags))
    console.print(details)


@app.command("generate")
def generate(
    contract: str = typer.Argument(..., help="Path to ODCS contract YAML or directory of contracts"),
    output: str = typer.Option("./generated_project", help="Base output path"),
    validate_only: bool = typer.Option(False, "--validate-only", help="Validate without generating files"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Show what would be generated without writing files"),
    full_project: bool = typer.Option(False, "--full-project", help="Also generate dbt_project.yml, profiles.yml, and dbt scaffolding"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Show parsed contract details"),
    target: list[str] | None = typer.Option(
        None, "--target", "-t", help="Generator plugin to run (repeatable); default: all registered"
    ),
):
    """
    Generate dbt + Airflow files from one ODCS contract or a directory of contracts.
    """
    contract_path = Path(contract)

    unknown = sorted(set(target or []) - set(available_generators()))
    if unknown:
        err_console.print(
            f"[bold red]Error:[/] Unknown target(s): {', '.join(unknown)}. "
            f"Available: {', '.join(available_generators())}"
        )
        raise typer.Exit(code=1)

    if not contract_path.exists():
        err_console.print(f"[bold red]Error:[/] Path not found: {contract_path}")
        raise typer.Exit(code=1)

    # ── resolve contract files ────────────────────────────────────────
    if contract_path.is_dir():
        contract_files: list[Path] = sorted(contract_path.glob("*.yml")) + sorted(contract_path.glob("*.yaml"))
        if not contract_files:
            err_console.print(f"[bold red]Error:[/] No .yml files found in {contract_path}")
            raise typer.Exit(code=1)
    else:
        contract_files = [contract_path]

    out_path = Path(output)

    for contract_file in contract_files:
        if len(contract_files) > 1:
            console.print(Rule(f"[dim]{contract_file.name}[/]"))

        contract_obj = _load_safe(contract_file)

        if verbose:
            _print_verbose(contract_obj)

        # ── validate-only ─────────────────────────────────────────────
        if validate_only:
            try:
                passed, errors = validate_contract(contract_file)
            except RuntimeError as e:
                err_console.print(f"[bold yellow]Warning:[/] {e}")
                raise typer.Exit(code=2) from None

            if passed:
                console.print(f"[bold green]✓[/] [bold]{contract_file.name}[/] is valid")
            else:
                console.print(f"[bold red]✗[/] [bold]{contract_file.name}[/] failed validation:")
                for err in errors:
                    console.print(f"  [red]•[/] {err}")
            continue

        # ── dry-run ───────────────────────────────────────────────────
        if dry_run:
            table = Table("Artifact", "Path", box=box.ROUNDED, show_lines=False)
            for artifact in build_artifacts(contract_obj, full_project=full_project, generators=target):
                table.add_row(artifact.artifact_type, str(out_path / artifact.path))
            console.print(f"\n[bold]Dry run[/] — {contract_file.name}\n")
            console.print(table)
            continue

        # ── generate ──────────────────────────────────────────────────
        written = write_artifacts(
            build_artifacts(contract_obj, full_project=full_project, generators=target), out_path
        )
        table = Table("Artifact", "Path", box=box.ROUNDED, show_lines=False)
        for f in written:
            table.add_row(f.artifact_type, str(f.path))
        console.print(f"\n[bold green]✓[/] Generated [bold]{contract_obj.dataset_name}[/]\n")
        console.print(table)
