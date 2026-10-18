# src/hsl_datacore/cli/main.py
from pathlib import Path

import typer
import yaml
from rich import box
from rich.console import Console
from rich.markup import escape
from rich.rule import Rule
from rich.table import Table

from hsl_datacore.clients.config import (
    CLIENT_FILE,
    ClientConfig,
    ClientConfigError,
    SourceConfig,
    add_source_entry,
    is_client_dir,
    load_client_config,
    load_client_yaml,
    parse_client_config,
)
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
from hsl_datacore.model_packages import available_packages, load_package, package_output_contracts
from hsl_datacore.registry import available_generators, build_artifacts, build_client_artifacts
from hsl_datacore.secrets import SecretError, missing_secrets, secrets_for
from hsl_datacore.sources import SourceError, connector_class, connector_for, source_config_errors
from hsl_datacore.sources.drafts import draft_contracts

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
    if ws.client and ws.client.packages and not validate_only:
        _generate_packages(ws, out_path, full_project, dry_run, target)


def _generate_packages(ws: Workspace, out_path: Path, full_project: bool, dry_run: bool, target: list[str] | None) -> None:
    contracts = [_load_safe(f, ws.client) for f in ws.contract_files]
    try:
        artifacts = build_client_artifacts(ws.client, contracts, full_project=full_project, generators=target)
    except (ValueError, ContractError) as e:
        err_console.print(f"[bold red]Model packages:[/] {escape(str(e))}")
        raise typer.Exit(code=1) from None
    names = ", ".join(pc.name for pc in ws.client.packages)
    table = Table("Artifact", "Path", box=box.ROUNDED, show_lines=False)
    if dry_run:
        for artifact in artifacts:
            table.add_row(artifact.artifact_type, str(out_path / artifact.path))
        console.print(f"\n[bold]Dry run[/] — model packages: {escape(names)}\n")
    else:
        for f in write_artifacts(artifacts, out_path):
            table.add_row(f.artifact_type, str(f.path))
        console.print(f"\n[bold green]✓[/] Generated model packages: [bold]{escape(names)}[/]\n")
    console.print(table)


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
    contracts += [apply_client_defaults(c, ws.client) for c in package_output_contracts(ws.client)]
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


# ── sources ──────────────────────────────────────────────────────────────────

def _client_dir(path: str) -> tuple[Path, ClientConfig]:
    client_dir = Path(path)
    if not is_client_dir(client_dir):
        err_console.print(f"[bold red]Error:[/] {escape(str(client_dir))} is not a client directory (no {CLIENT_FILE})")
        raise typer.Exit(code=1)
    try:
        return client_dir, load_client_config(client_dir)
    except ClientConfigError as e:
        err_console.print(f"[bold red]Invalid {CLIENT_FILE}:[/]")
        _print_errors(e.errors)
        raise typer.Exit(code=1) from None


def _find_source(client: ClientConfig, name: str) -> SourceConfig:
    for source in client.sources:
        if source.name == name:
            return source
    available = ", ".join(s.name for s in client.sources) or "none"
    err_console.print(f"[bold red]Error:[/] no source '{escape(name)}' in {CLIENT_FILE} (sources: {escape(available)})")
    raise typer.Exit(code=1)


def _parse_options(options: list[str]) -> dict:
    parsed = {}
    for option in options:
        key, sep, value = option.partition("=")
        if not sep or not key:
            err_console.print(f"[bold red]Error:[/] option must be key=value, got '{escape(option)}'")
            raise typer.Exit(code=1)
        try:
            parsed[key.strip()] = yaml.safe_load(value)  # tables=[a, b] → list, files={t: x.csv} → mapping
        except yaml.YAMLError:
            err_console.print(f"[bold red]Error:[/] option {escape(key)}: invalid value '{escape(value)}'")
            raise typer.Exit(code=1) from None
    return parsed


def _discover_drafts(client_dir: Path, client: ClientConfig, source: SourceConfig, force: bool) -> list:
    """Discover a source and write draft contracts; returns the drafts written."""
    try:
        secrets = secrets_for(client) if source.secret else None
        tables = connector_for(source, client_dir, secrets).discover()
    except (SourceError, SecretError) as e:
        err_console.print(f"[bold red]Discovery failed:[/] {escape(str(e))}")
        raise typer.Exit(code=1) from None

    contracts_dir = client_dir / client.contracts
    drafts = list(zip(tables, draft_contracts(client, source, tables), strict=True))
    new = [(t, a) for t, a in drafts if force or not (contracts_dir / a.path).exists()]
    written = write_artifacts([a for _, a in new], contracts_dir)

    console.print(f"\n[bold green]✓[/] Discovered {len(tables)} table(s) in [bold]{escape(source.name)}[/]\n")
    if written:
        table = Table("Draft contract", "Columns", box=box.ROUNDED, show_lines=False)
        for (t, _), f in zip(new, written, strict=True):
            table.add_row(str(f.path.relative_to(client_dir)), str(len(t.columns)))
        console.print(table)
    for _, artifact in [d for d in drafts if d not in new]:
        console.print(f"[yellow]![/] kept existing {escape(str(contracts_dir / artifact.path))} (--force to overwrite)")
    return written


@app.command("add-source")
def add_source(
    client_path: str = typer.Argument(..., help="Client directory"),
    source_type: str = typer.Argument(..., help="Source type: postgres, mysql, mssql, sqlite, files, google_sheets, …"),
    name: str = typer.Option(..., "--name", help="Source name (lowercase), e.g. erp — raw tables land in raw_<name>"),
    secret: str | None = typer.Option(
        None, "--secret", help="Secret name holding the credentials; default: <name>_dsn for databases"
    ),
    option: list[str] | None = typer.Option(
        None, "--option", "-o", help="Connector option key=value (repeatable), e.g. -o 'tables=[ventas, clientes]'"
    ),
    discover: bool = typer.Option(True, "--discover/--no-discover", help="Connect and draft a contract per table"),
    force: bool = typer.Option(False, "--force", help="Overwrite existing draft contracts"),
):
    """
    Add a data source to client.yml and draft a contract for each of its tables.
    """
    client_dir, client = _client_dir(client_path)
    if any(s.name == name for s in client.sources):
        err_console.print(f"[bold red]Error:[/] source '{escape(name)}' already exists — re-run discovery with "
                          f"[bold]hsl-datacore discover {escape(client_path)} {escape(name)}[/]")
        raise typer.Exit(code=1)
    try:
        cls = connector_class(source_type)
    except ValueError as e:
        err_console.print(f"[bold red]Error:[/] {escape(str(e))}")
        raise typer.Exit(code=1) from None

    entry = {"name": name, "type": source_type}
    if secret or cls.requires_secret:
        entry["secret"] = secret or f"{name}_dsn"
    entry.update(_parse_options(option or []))

    # validate the new client.yml before connecting or writing anything
    client_file = client_dir / CLIENT_FILE
    new_text = add_source_entry(client_file.read_text(), entry)
    try:
        updated = parse_client_config(load_client_yaml(new_text))
    except (ClientConfigError, yaml.YAMLError) as e:
        err_console.print("[bold red]Invalid source:[/]")
        _print_errors(getattr(e, "errors", [str(e)]))
        raise typer.Exit(code=1) from None
    source = updated.sources[-1]
    errors = source_config_errors(source)
    if errors or [s.name for s in updated.sources] != [s.name for s in client.sources] + [name]:
        err_console.print("[bold red]Invalid source:[/]")
        _print_errors(errors or [f"could not add the source to {CLIENT_FILE} automatically — add it by hand"])
        raise typer.Exit(code=1)

    if discover:
        _discover_drafts(client_dir, updated, source, force)
    client_file.write_text(new_text)
    console.print(f"[bold green]✓[/] Added source [bold]{escape(name)}[/] ({escape(source_type)}) to {CLIENT_FILE}")
    if source.secret:
        console.print(f"[dim]Credentials: secret [bold]{escape(source.secret)}[/] in {client.secrets.provider}[/]")


@app.command("discover")
def discover_source(
    client_path: str = typer.Argument(..., help="Client directory"),
    source_name: str = typer.Argument(..., help="Source name from client.yml"),
    force: bool = typer.Option(False, "--force", help="Overwrite existing draft contracts"),
):
    """
    Re-read a source's tables and draft contracts for any that don't have one yet.
    """
    client_dir, client = _client_dir(client_path)
    _discover_drafts(client_dir, client, _find_source(client, source_name), force)


@app.command("ingest")
def ingest(
    client_path: str = typer.Argument(..., help="Client directory"),
    source_name: list[str] | None = typer.Option(None, "--source", "-s", help="Only this source (repeatable)"),
):
    """
    Load the client's sources into the warehouse (raw_<source> schemas) with dlt.
    """
    from hsl_datacore.ingest import ingest_source

    client_dir, client = _client_dir(client_path)
    sources = [_find_source(client, n) for n in source_name] if source_name else client.sources
    if not sources:
        err_console.print(f"[bold red]Error:[/] no sources in {CLIENT_FILE} — add one with hsl-datacore add-source")
        raise typer.Exit(code=1)

    failed = False
    secrets = secrets_for(client)
    for source in sources:
        try:
            result = ingest_source(client, client_dir, source, secrets)
        except (SourceError, SecretError) as e:
            failed = True
            err_console.print(f"[bold red]✗[/] {escape(source.name)}: {escape(str(e))}")
            continue
        if not result.rows:
            console.print(f"[bold green]✓[/] {escape(source.name)}: no new rows")
            continue
        table = Table("Table", "Rows", box=box.ROUNDED, show_lines=False)
        for name, rows in sorted(result.rows.items()):
            table.add_row(f"{result.schema}.{name}", str(rows))
        console.print(f"\n[bold green]✓[/] Loaded [bold]{escape(source.name)}[/]\n")
        console.print(table)
    if failed:
        raise typer.Exit(code=1)


# ── model packages ───────────────────────────────────────────────────────────

@app.command("package")
def package(name: str | None = typer.Argument(None, help="Package name; omit to list the available packages")):
    """
    Show a model package's inputs and the columns to map in client.yml — or list the packages.
    """
    if name is None:
        table = Table("Package", "Version", "Description", box=box.ROUNDED, show_lines=False)
        for package_name in available_packages():
            pkg = load_package(package_name)
            table.add_row(pkg.name, pkg.version, escape(pkg.description))
        console.print(table)
        return
    try:
        pkg = load_package(name)
    except ValueError as e:
        err_console.print(f"[bold red]Error:[/] {escape(str(e))}")
        raise typer.Exit(code=1) from None

    console.print(f"[bold]{pkg.name}[/] {pkg.version}\n{escape(pkg.description)}\n")
    for spec in pkg.inputs.values():
        required = "[bold]required[/]" if spec.required else "[dim]optional[/]"
        console.print(f"[bold]{spec.name}[/] ({required}) — {escape(spec.description)}")
        table = Table("Column", "Type", "", "Description", box=box.SIMPLE, show_lines=False)
        for col in spec.columns:
            table.add_row(col.name, col.logicalType or "", "required" if col.required or col.primaryKey else "", escape(col.description))
        console.print(table)
    console.print("Outputs: " + ", ".join(c.dataset_name for c in pkg.outputs))
    console.print(
        "\nEnable it in client.yml (unmapped columns are taken by name):\n"
        f"[dim]packages:\n  - name: {pkg.name}\n    inputs:\n"
        + "".join(f"      {i}: {{from: <source>.<table>, columns: {{}}}}\n" for i in pkg.inputs)
        + "[/]"
    )


# ── runtime ──────────────────────────────────────────────────────────────────

@app.command("run")
def run(
    client_path: str = typer.Argument(".", help="Client directory"),
    source_name: list[str] | None = typer.Option(None, "--source", "-s", help="Only ingest this source (repeatable)"),
    skip_ingest: bool = typer.Option(False, "--skip-ingest", help="Rebuild dbt on the data already loaded"),
    no_notify: bool = typer.Option(False, "--no-notify", help="Don't send notifications"),
):
    """
    Validate, ingest every source, build dbt (models + tests), log the run and notify.
    Exits 1 if any step failed — schedule this with cron or any orchestrator.
    """
    from hsl_datacore.runtime import RunError, run_client

    client_dir, client = _client_dir(client_path)
    if source_name:
        for name in source_name:
            _find_source(client, name)
    console.print(f"[dim]Client[/] [bold]{client.id}[/] [dim]({client.profile}, {client.warehouse_type})[/]")
    try:
        result = run_client(
            client_dir, sources=source_name, skip_ingest=skip_ingest, send_notifications=not no_notify
        )
    except (RunError, SecretError, ValueError) as e:
        err_console.print(f"[bold red]Error:[/] {escape(str(e))}")
        raise typer.Exit(code=1) from None

    style = {"success": "green", "failed": "red", "skipped": "dim"}
    table = Table("Step", "Status", "Rows", "Time", box=box.ROUNDED, show_lines=False)
    for step in result.steps:
        table.add_row(
            escape(step.step),
            f"[{style[step.status]}]{step.status}[/]",
            f"{step.rows:,}" if step.rows is not None else "",
            f"{step.seconds:.1f}s" if step.seconds is not None else "",
        )
    console.print(table)
    for step in result.failures:
        err_console.print(f"[bold red]✗[/] {escape(step.step)}:")
        _print_errors(step.detail.splitlines())
    for problem in result.notify_errors:
        err_console.print(f"[bold yellow]![/] notification not sent — {escape(problem)}")
    if not result.ok:
        console.print(f"[bold red]✗[/] Run {result.run_id} failed")
        raise typer.Exit(code=1)
    console.print(f"[bold green]✓[/] Run {result.run_id} succeeded")


# ── BI ───────────────────────────────────────────────────────────────────────

@app.command("bi")
def bi(client_path: str = typer.Argument(".", help="Client directory")):
    """
    Create or update the client's BI dashboards (Metabase) from the enabled packages' specs.
    Idempotent; `run` does this too.
    """
    from hsl_datacore.serving import ServingError, client_dashboards, serving_for

    _, client = _client_dir(client_path)
    if client.bi is None:
        err_console.print(f"[bold red]Error:[/] no `bi` section in {CLIENT_FILE}")
        raise typer.Exit(code=1)
    try:
        dashboards = client_dashboards(client)
        counts = serving_for(client, secrets_for(client)).provision(dashboards)
    except (ServingError, SecretError, ValueError) as e:
        err_console.print(f"[bold red]Error:[/] {escape(str(e))}")
        raise typer.Exit(code=1) from None
    names = ", ".join(escape(d.name) for d in dashboards)
    summary = ", ".join(f"{n} {k}" for k, n in counts.items() if n)
    console.print(f"[bold green]✓[/] {names} ({summary}) at {escape(client.bi.url)}")


# ── deployment ───────────────────────────────────────────────────────────────

@app.command("bundle")
def bundle(
    client_path: str = typer.Argument(".", help="Client directory"),
    ssh_key: list[Path] = typer.Option(
        [], "--ssh-key", help="SSH public key file(s) for the VM's `hsl` user in cloud-init.yml (repeatable)"
    ),
    dry_run: bool = typer.Option(False, "--dry-run", help="List the files without writing them"),
):
    """
    Write deploy/ for the `small` profile: Docker Compose (Postgres, Metabase, scheduled runner,
    backups, optional Caddy), cloud-init for the VM and a README. Commit the result.
    """
    from hsl_datacore.bundle import DEPLOY_DIR, BundleError, build_bundle

    client_dir, client = _client_dir(client_path)
    try:
        keys = [k.read_text() for k in ssh_key]
        artifacts = build_bundle(client, keys)
    except (BundleError, OSError) as e:
        err_console.print(f"[bold red]Error:[/] {escape(str(e))}")
        raise typer.Exit(code=1) from None

    if dry_run:
        for a in artifacts:
            console.print(str(client_dir / a.path))
        return
    for f in write_artifacts(artifacts, client_dir):
        if f.path.suffix == ".sh":
            f.path.chmod(0o755)
    console.print(f"[bold green]✓[/] Wrote {len(artifacts)} files to {escape(str(client_dir / DEPLOY_DIR))}")
    console.print(f"Next: follow {escape(str(client_dir / DEPLOY_DIR / 'README.md'))}")
