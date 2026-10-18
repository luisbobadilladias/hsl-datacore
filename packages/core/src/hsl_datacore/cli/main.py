# src/hsl_datacore/cli/main.py
from pathlib import Path

import typer
from rich import box
from rich.console import Console
from rich.rule import Rule
from rich.table import Table

from hsl_datacore.contracts.loader import ContractError, load_contract, validate_contract
from hsl_datacore.contracts.models import Contract
from hsl_datacore.docs import build_docs_artifacts, pii_inventory_rows
from hsl_datacore.io.filesystem import write_artifacts
from hsl_datacore.registry import available_generators, build_artifacts

app = typer.Typer(help="hsl-datacore – ODCS contracts → dbt, Airflow, and docs", add_completion=False)
console = Console()
err_console = Console(stderr=True)


@app.callback()
def main() -> None:
    """hsl-datacore – ODCS contracts → dbt, Airflow, and docs"""
    # A callback keeps Typer in multi-command mode even if only one command is registered.


def _print_errors(errors: list[str]) -> None:
    for err in errors:
        err_console.print(f"  [red]•[/] {err}")


def _load_safe(contract_path: Path) -> Contract:
    try:
        return load_contract(contract_path)
    except ContractError as e:
        err_console.print(f"[bold red]Invalid contract[/] {contract_path.name}:")
        _print_errors(e.errors)
        raise typer.Exit(code=1) from None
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
    details.add_row("layer", contract_obj.settings.layer)
    details.add_row("materialization", contract_obj.settings.materialization)
    details.add_row("dbt_schema", contract_obj.settings.dbt_schema)
    details.add_row("schedule", contract_obj.settings.schedule)
    if contract_obj.settings.freshness_sla_hours:
        details.add_row("freshness_sla_hours", str(contract_obj.settings.freshness_sla_hours))
    if contract_obj.settings.partition_by:
        details.add_row("partition_by", contract_obj.settings.partition_by)
    details.add_row("tags", ", ".join(contract_obj.tags))
    console.print(details)


def _resolve_contract_files(contract_path: Path) -> list[Path]:
    """A single contract file, or every .yml/.yaml file in a directory."""
    if not contract_path.exists():
        err_console.print(f"[bold red]Error:[/] Path not found: {contract_path}")
        raise typer.Exit(code=1)
    if contract_path.is_dir():
        contract_files = sorted(contract_path.glob("*.yml")) + sorted(contract_path.glob("*.yaml"))
        if not contract_files:
            err_console.print(f"[bold red]Error:[/] No .yml files found in {contract_path}")
            raise typer.Exit(code=1)
        return contract_files
    return [contract_path]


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

    contract_files = _resolve_contract_files(contract_path)
    out_path = Path(output)
    any_invalid = False

    for contract_file in contract_files:
        if len(contract_files) > 1:
            console.print(Rule(f"[dim]{contract_file.name}[/]"))

        # ── validate-only ─────────────────────────────────────────────
        if validate_only:
            passed, errors = validate_contract(contract_file)
            if passed:
                console.print(f"[bold green]✓[/] [bold]{contract_file.name}[/] is valid")
            else:
                any_invalid = True
                console.print(f"[bold red]✗[/] [bold]{contract_file.name}[/] failed validation:")
                _print_errors(errors)
            if passed and verbose:
                _print_verbose(load_contract(contract_file))
            continue

        contract_obj = _load_safe(contract_file)

        if verbose:
            _print_verbose(contract_obj)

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

    if any_invalid:
        raise typer.Exit(code=1)


@app.command("docs")
def docs(
    contract: str = typer.Argument(..., help="Path to ODCS contract YAML or directory of contracts"),
    output: str = typer.Option("./generated_docs", help="Output directory"),
):
    """
    Generate a data dictionary (Markdown) and a personal-data inventory (CSV) across contracts.
    """
    contracts = [_load_safe(f) for f in _resolve_contract_files(Path(contract))]
    written = write_artifacts(build_docs_artifacts(contracts), Path(output))

    table = Table("Artifact", "Path", box=box.ROUNDED, show_lines=False)
    for f in written:
        table.add_row(f.artifact_type, str(f.path))
    pii_columns = len(pii_inventory_rows(contracts))
    console.print(f"\n[bold green]✓[/] Documented {len(contracts)} contract(s), {pii_columns} personal-data column(s)\n")
    console.print(table)
