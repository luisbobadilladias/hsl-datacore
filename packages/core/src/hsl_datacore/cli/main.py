# src/hsl_datacore/cli/main.py
from pathlib import Path

import typer
import yaml
from rich import box
from rich.console import Console
from rich.markup import escape
from rich.rule import Rule
from rich.table import Table

from hsl_datacore.clients.config import ClientConfig, ClientConfigError, parse_client_config
from hsl_datacore.clients.scaffold import build_client_scaffold, is_empty_dir, platform_source
from hsl_datacore.clients.workspace import (
    Workspace,
    WorkspaceError,
    apply_client_defaults,
    check_workspace,
    resolve_workspace,
)
from hsl_datacore.contracts.loader import ContractError, load_contract, validate_contract
from hsl_datacore.contracts.models import Contract
from hsl_datacore.docs import build_docs_artifacts, pii_inventory_rows
from hsl_datacore.io.filesystem import write_artifacts
from hsl_datacore.registry import available_generators, build_artifacts
from hsl_datacore.secrets import SecretError, missing_secrets

app = typer.Typer(help="hsl-datacore – ODCS contracts → dbt, Airflow, and docs", add_completion=False)
console = Console()
err_console = Console(stderr=True)


@app.callback()
def main() -> None:
    """hsl-datacore – ODCS contracts → dbt, Airflow, and docs"""
    # A callback keeps Typer in multi-command mode even if only one command is registered.


def _print_errors(errors: list[str]) -> None:
    for err in errors:
        err_console.print(f"  [red]•[/] {escape(err)}")


def _load_safe(contract_path: Path, client: ClientConfig | None = None) -> Contract:
    try:
        return apply_client_defaults(load_contract(contract_path), client)
    except ContractError as e:
        err_console.print(f"[bold red]Invalid contract[/] {contract_path.name}:")
        _print_errors(e.errors)
        raise typer.Exit(code=1) from None
    except Exception as e:
        err_console.print(f"[bold red]Error parsing[/] {contract_path.name}: {escape(str(e))}")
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


def _resolve(path: Path) -> Workspace:
    """A contract file, a directory of contracts, or a client directory (with client.yml)."""
    try:
        ws = resolve_workspace(path)
    except ClientConfigError as e:
        err_console.print("[bold red]Invalid client.yml:[/]")
        _print_errors(e.errors)
        raise typer.Exit(code=1) from None
    except WorkspaceError as e:
        err_console.print(f"[bold red]Error:[/] {escape(str(e))}")
        raise typer.Exit(code=1) from None
    if not ws.contract_files:
        err_console.print(f"[bold red]Error:[/] No .yml contracts found in {path}")
        raise typer.Exit(code=1)
    if ws.client:
        console.print(f"[dim]Client[/] [bold]{ws.client.id}[/] [dim]({ws.client.profile}, {ws.client.warehouse_type})[/]")
    return ws


@app.command("generate")
def generate(
    contract: str = typer.Argument(..., help="Contract YAML, directory of contracts, or client directory"),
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

    ws = _resolve(contract_path)
    contract_files = ws.contract_files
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

        contract_obj = _load_safe(contract_file, ws.client)

        if verbose:
            _print_verbose(contract_obj)

        # ── dry-run ───────────────────────────────────────────────────
        if dry_run:
            table = Table("Artifact", "Path", box=box.ROUNDED, show_lines=False)
            for artifact in build_artifacts(contract_obj, full_project=full_project, generators=target, client=ws.client):
                table.add_row(artifact.artifact_type, str(out_path / artifact.path))
            console.print(f"\n[bold]Dry run[/] — {contract_file.name}\n")
            console.print(table)
            continue

        # ── generate ──────────────────────────────────────────────────
        written = write_artifacts(
            build_artifacts(contract_obj, full_project=full_project, generators=target, client=ws.client), out_path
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
    contract: str = typer.Argument(..., help="Contract YAML, directory of contracts, or client directory"),
    output: str = typer.Option("./generated_docs", help="Output directory"),
):
    """
    Generate a data dictionary (Markdown) and a personal-data inventory (CSV) across contracts.
    """
    ws = _resolve(Path(contract))
    contracts = [_load_safe(f, ws.client) for f in ws.contract_files]
    written = write_artifacts(build_docs_artifacts(contracts), Path(output))

    table = Table("Artifact", "Path", box=box.ROUNDED, show_lines=False)
    for f in written:
        table.add_row(f.artifact_type, str(f.path))
    pii_columns = len(pii_inventory_rows(contracts))
    console.print(f"\n[bold green]✓[/] Documented {len(contracts)} contract(s), {pii_columns} personal-data column(s)\n")
    console.print(table)


def _secret_problems(path: Path) -> list[str]:
    ws = resolve_workspace(path)
    if ws.client is None:
        return ["--check-secrets needs a client directory (with client.yml)"]
    try:
        missing = missing_secrets(ws.client)
    except (SecretError, ValueError) as e:
        return [f"secrets: {e}"]
    return [f"secret '{name}' not found ({ws.client.secrets.provider})" for name in missing]


@app.command("validate")
def validate(
    path: str = typer.Argument(".", help="Client directory, directory of contracts, or contract YAML"),
    check_secrets: bool = typer.Option(
        False, "--check-secrets", help="Also resolve every referenced secret with the client's provider (values are never shown)"
    ),
):
    """
    Validate a client (client.yml + every contract + cross-contract checks) or a set of contracts.
    Reports every problem; exits 1 if there are errors.
    """
    result = check_workspace(path)
    if check_secrets and result.ok:
        result.errors.extend(_secret_problems(Path(path)))
    for warning in result.warnings:
        console.print(f"[bold yellow]![/] {escape(warning)}")
    if result.errors:
        console.print(f"[bold red]✗[/] {len(result.errors)} problem(s):")
        _print_errors(result.errors)
        raise typer.Exit(code=1)
    console.print(f"[bold green]✓[/] {len(result.contracts)} contract(s) valid")


@app.command("new-client")
def new_client(
    directory: str = typer.Argument(..., help="Directory to create the client repo in (must be empty or new)"),
    name: str = typer.Option(..., "--name", help='Client display name, e.g. "Distribuidora Ejemplo S.A."'),
    client_id: str | None = typer.Option(None, "--id", help="Client id (lowercase slug); default: directory name"),
    profile: str = typer.Option("small", "--profile", help="Deployment profile: small | managed"),
    timezone: str = typer.Option("America/Asuncion", "--timezone", help="IANA timezone"),
    source: str | None = typer.Option(
        None, "--platform-source", help="pip VCS URL of the hsl-datacore repo (or fork); default: $HSL_DATACORE_SOURCE"
    ),
):
    """
    Scaffold a client repo: client.yml, contracts/, a pinned platform requirement, README, .gitignore.
    """
    target = Path(directory)
    if not is_empty_dir(target):
        err_console.print(f"[bold red]Error:[/] {target} exists and is not empty")
        raise typer.Exit(code=1)

    artifacts = build_client_scaffold(
        client_id=client_id or target.resolve().name,
        name=name,
        profile=profile,
        timezone=timezone,
        source=source or platform_source(),
    )
    # validate the generated client.yml before writing anything
    try:
        parse_client_config(yaml.safe_load(artifacts[0].content))
    except ClientConfigError as e:
        err_console.print("[bold red]Invalid client options:[/]")
        _print_errors(e.errors)
        raise typer.Exit(code=1) from None

    written = write_artifacts(artifacts, target)
    table = Table("Artifact", "Path", box=box.ROUNDED, show_lines=False)
    for f in written:
        table.add_row(f.artifact_type, str(f.path))
    console.print(f"\n[bold green]✓[/] Created client [bold]{client_id or target.resolve().name}[/]\n")
    console.print(table)
    console.print(f"\nNext: add ODCS contracts to {target / 'contracts'}, then run [bold]hsl-datacore validate {target}[/]")
