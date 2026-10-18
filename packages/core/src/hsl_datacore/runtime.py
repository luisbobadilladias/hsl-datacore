# src/hsl_datacore/runtime.py
"""
`hsl-datacore run`: one command that brings a client's platform up to date, for
any scheduler (cron, GitHub Actions, Dagster, Airflow) to call:

    validate → ingest each source → generate the dbt project → dbt build (models + tests)
    → BI dashboards (if `bi` is configured) → run log (warehouse table hsl_meta.run_log) → notifications

A failed source doesn't stop the run: dbt still builds on the last good load and
the run is reported as failed. Invalid config stops it before anything is loaded.
Working files (generated project, dbt logs, lock) live in `<client>/.hsl/`.
"""
from __future__ import annotations

import json
import os
import secrets as token
import shutil
import subprocess
import sys
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from hsl_datacore.clients.config import ClientConfig
from hsl_datacore.clients.workspace import check_workspace, load_workspace_contracts, resolve_workspace
from hsl_datacore.io.filesystem import write_artifacts
from hsl_datacore.notifiers import NotifyError, notifier_for
from hsl_datacore.registry import build_artifacts, build_client_artifacts
from hsl_datacore.secrets import SecretError, SecretsProvider, secrets_for
from hsl_datacore.serving import client_dashboards, serving_for
from hsl_datacore.sources import SourceError, quiet_dlt
from hsl_datacore.warehouses import warehouse_for

STATE_DIR = ".hsl"
RUN_LOG_SCHEMA = "hsl_meta"
RUN_LOG_TABLE = "run_log"

SUCCESS, FAILED, SKIPPED = "success", "failed", "skipped"


class RunError(RuntimeError):
    """The run couldn't start (another run holds the lock, dbt not installed, …)."""


@dataclass
class StepResult:
    step: str
    status: str = SKIPPED
    started_at: datetime | None = None
    finished_at: datetime | None = None
    rows: int | None = None
    detail: str = ""

    @property
    def seconds(self) -> float | None:
        if self.started_at and self.finished_at:
            return (self.finished_at - self.started_at).total_seconds()
        return None


@dataclass
class RunResult:
    run_id: str
    client: ClientConfig
    started_at: datetime
    finished_at: datetime | None = None
    steps: list[StepResult] = field(default_factory=list)
    notify_errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return all(s.status != FAILED for s in self.steps)

    @property
    def failures(self) -> list[StepResult]:
        return [s for s in self.steps if s.status == FAILED]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def new_run_id() -> str:
    return f"{_now():%Y%m%dT%H%M%SZ}-{token.token_hex(2)}"


@contextmanager
def _step(result: RunResult, name: str) -> Iterator[StepResult]:
    """Time a step; an exception marks it failed (with its message) instead of stopping the run."""
    step = StepResult(name, started_at=_now())
    result.steps.append(step)
    try:
        yield step
        if step.status == SKIPPED:
            step.status = SUCCESS
    except (SourceError, SecretError, RunError, ValueError, OSError) as e:
        step.status, step.detail = FAILED, str(e)
    except Exception as e:  # an unexpected error in one step must still be logged and reported
        step.status, step.detail = FAILED, f"{type(e).__name__}: {e}"
    finally:
        step.finished_at = _now()


@contextmanager
def _lock(state_dir: Path) -> Iterator[None]:
    """One run per client at a time (cron runs can overlap with a slow one)."""
    state_dir.mkdir(parents=True, exist_ok=True)
    try:
        import fcntl
    except ImportError:  # Windows: no lock
        yield
        return
    with open(state_dir / "run.lock", "w") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RunError(f"another run of this client is in progress ({state_dir / 'run.lock'})") from None
        yield


def dbt_command() -> list[str]:
    """dbt from the same environment as hsl-datacore, else from PATH."""
    local = Path(sys.executable).parent / "dbt"
    found = str(local) if local.exists() else shutil.which("dbt")
    if not found:
        raise RunError("dbt not found: pip install 'hsl-datacore[dbt]'")
    return [found]


def summarize_dbt(run_results: dict[str, Any]) -> tuple[bool, int, str]:
    """(ok, problems, detail) from dbt's target/run_results.json."""
    counts: Counter[str] = Counter()
    problems = []
    for r in run_results.get("results", []):
        # unique_id: <kind>.<project>.<name>[.<hash>] (tests carry a hash suffix)
        kind, _, name = (r["unique_id"].split(".") + ["", ""])[:3]
        counts[f"{kind} {r['status']}"] += 1
        if r["status"] in ("error", "fail"):
            message = (r.get("message") or "").strip().splitlines()
            problems.append(f"{kind} {name}: {r['status']}{' — ' + message[0] if message else ''}")
    summary = ", ".join(f"{n} {k}" for k, n in sorted(counts.items()))
    return not problems, len(problems), "\n".join([summary, *problems])


def run_dbt(project_dir: Path, env: dict[str, str], log_file: Path, command: list[str] | None = None) -> tuple[bool, str]:
    """`dbt build` on a generated project; (ok, detail). Output goes to log_file."""
    dbt_dir = project_dir / "dbt"
    results_file = dbt_dir / "target" / "run_results.json"
    results_file.unlink(missing_ok=True)
    log_file.parent.mkdir(parents=True, exist_ok=True)
    args = [*(command or dbt_command()), "build", "--project-dir", str(dbt_dir), "--profiles-dir", str(project_dir)]
    with open(log_file, "w") as log:
        code = subprocess.run(args, cwd=dbt_dir, env={**os.environ, **env}, stdout=log, stderr=subprocess.STDOUT).returncode
    if not results_file.exists():
        tail = "\n".join(log_file.read_text().strip().splitlines()[-5:])
        return False, f"dbt exited with code {code} before building (log: {log_file})\n{tail}"
    ok, _, detail = summarize_dbt(json.loads(results_file.read_text()))
    return ok and code == 0, detail


def generate_project(client_dir: Path, project_dir: Path) -> int:
    """Regenerate the client's dbt project from scratch; returns the number of files."""
    ws = resolve_workspace(client_dir)
    contracts = load_workspace_contracts(ws)
    artifacts = [a for c in contracts for a in build_artifacts(c, full_project=True, generators=["dbt"], client=ws.client)]
    artifacts += build_client_artifacts(ws.client, contracts, full_project=True, generators=["dbt"])
    if not contracts:
        raise RunError("nothing to build: the client has no contracts")
    if project_dir.exists():
        shutil.rmtree(project_dir)
    return len(write_artifacts(artifacts, project_dir))


def run_log_rows(result: RunResult) -> list[dict[str, Any]]:
    status = SUCCESS if result.ok else FAILED
    overall = StepResult("run", status, result.started_at, result.finished_at or _now(), detail="")
    return [
        {
            "run_id": result.run_id,
            "client_id": result.client.id,
            "step": s.step,
            "status": s.status,
            "started_at": s.started_at,
            "finished_at": s.finished_at,
            "rows": s.rows,
            "detail": s.detail,
        }
        for s in [*result.steps, overall]
        if s.step != "run log"  # being written right now
    ]


def write_run_log(result: RunResult, secrets: SecretsProvider, destination: Any = None, pipelines_dir: Path | None = None):
    """Append the run's steps to hsl_meta.run_log in the client's warehouse (dlt, like ingestion)."""
    quiet_dlt()
    import dlt

    pipeline = dlt.pipeline(
        pipeline_name=f"hsl_{result.client.id.replace('-', '_')}_run_log",
        destination=destination or warehouse_for(result.client).dlt_destination(result.client, secrets),
        dataset_name=RUN_LOG_SCHEMA,
        pipelines_dir=str(pipelines_dir) if pipelines_dir else None,
    )
    from dlt.pipeline.exceptions import PipelineStepFailed

    try:
        pipeline.run(run_log_rows(result), table_name=RUN_LOG_TABLE, write_disposition="append").raise_on_failed_jobs()
    except PipelineStepFailed as e:
        raise RunError(f"run log: {e.step} failed — {e.__cause__ or e.exception}") from None


def report(result: RunResult) -> tuple[str, str]:
    """(subject, plain-text body) of a run report, times in the client's timezone."""
    client = result.client
    tz = ZoneInfo(client.timezone)
    status = "succeeded" if result.ok else f"FAILED ({len(result.failures)} step(s))"
    subject = f"[hsl-datacore] {client.name}: run {status}"

    def local(ts: datetime | None) -> str:
        return ts.astimezone(tz).strftime("%Y-%m-%d %H:%M:%S %Z") if ts else "—"

    lines = [
        f"Run {result.run_id} for {client.name} ({client.id}) {status}.",
        "",
        f"Started   {local(result.started_at)}",
        f"Finished  {local(result.finished_at)}",
        "",
        f"{'Step':<28} {'Status':<8} {'Rows':>10} {'Time':>8}",
    ]
    for s in result.steps:
        rows = f"{s.rows:,}" if s.rows is not None else ""
        secs = f"{s.seconds:.1f}s" if s.seconds is not None else ""
        lines.append(f"{s.step:<28} {s.status:<8} {rows:>10} {secs:>8}")
    if result.failures:
        lines += ["", "Problems:"]
        for s in result.failures:
            lines.append(f"- {s.step}: {s.detail}")
    lines += ["", f"Run log: {RUN_LOG_SCHEMA}.{RUN_LOG_TABLE} in the client's warehouse."]
    return subject, "\n".join(lines) + "\n"


def notify(result: RunResult, secrets: SecretsProvider | None) -> None:
    subject, body = report(result)
    for notification in result.client.notifications:
        if notification.when == "failure" and result.ok:
            continue
        try:
            notifier_for(notification, secrets).send(subject, body)
        except (NotifyError, ValueError) as e:
            result.notify_errors.append(f"{notification.type}: {e}")


def run_client(
    client_dir: str | Path,
    sources: list[str] | None = None,
    skip_ingest: bool = False,
    secrets: SecretsProvider | None = None,
    project_dir: Path | None = None,
    dbt: list[str] | None = None,
    destination: Any = None,
    pipelines_dir: Path | None = None,
    send_notifications: bool = True,
) -> RunResult:
    """
    Run everything for one client and report it. Never raises for a failing step —
    check `RunResult.ok`; raises RunError only if the run can't start.
    `destination` (a dlt destination) and `dbt` (the dbt command) are for tests.
    """
    from hsl_datacore.ingest import ingest_source

    client_dir = Path(client_dir).resolve()  # dbt runs in the project directory
    state_dir = client_dir / STATE_DIR
    project_dir = (project_dir or state_dir / "project").resolve()
    ws = resolve_workspace(client_dir)
    if ws.client is None:
        raise RunError(f"{client_dir} is not a client directory")
    client = ws.client
    secrets = secrets or secrets_for(client)
    result = RunResult(run_id=new_run_id(), client=client, started_at=_now())

    with _lock(state_dir):
        with _step(result, "validate"):
            check = check_workspace(client_dir)
            if not check.ok:
                raise RunError("; ".join(check.errors))
        valid = result.steps[-1].status == SUCCESS

        for source in [s for s in client.sources if not sources or s.name in sources]:
            if not valid or skip_ingest:
                result.steps.append(StepResult(f"ingest {source.name}"))
                continue
            with _step(result, f"ingest {source.name}") as step:
                loaded = ingest_source(client, client_dir, source, secrets, destination, pipelines_dir)
                step.rows = sum(loaded.rows.values())

        if valid:
            with _step(result, "generate") as step:
                step.detail = f"{generate_project(client_dir, project_dir)} files"
        else:
            result.steps.append(StepResult("generate"))

        if result.steps[-1].status == SUCCESS:
            with _step(result, "dbt build") as step:
                env = warehouse_for(client).connection_env(client, secrets)
                ok, step.detail = run_dbt(project_dir, env, state_dir / "logs" / f"{result.run_id}-dbt.log", dbt)
                if not ok:
                    step.status = FAILED
        else:
            result.steps.append(StepResult("dbt build"))

        if client.bi:
            with _step(result, "bi dashboards") as step:
                counts = serving_for(client, secrets).provision(client_dashboards(client))
                step.detail = ", ".join(f"{n} {k}" for k, n in counts.items() if n)

        result.finished_at = _now()
        with _step(result, "run log"):
            write_run_log(result, secrets, destination, pipelines_dir)
        result.finished_at = _now()

        if send_notifications:
            notify(result, secrets)
    return result
