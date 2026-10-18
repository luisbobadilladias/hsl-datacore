# packages/api/src/hsl_api/routers/contracts.py
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from sqlmodel import Session, select

from hsl_api.database import get_session
from hsl_api.models import ContractRecord, ContractSummary, GeneratedArtifacts, PRRequest, PRResponse
from hsl_datacore.contracts.loader import load_contract, validate_contract
from hsl_datacore.generators.airflow import generate_airflow_dag
from hsl_datacore.generators.dbt import (
    generate_dbt_model_sql,
    generate_dbt_schema_yaml,
    generate_dbt_sources_yaml,
)

router = APIRouter()


# ── helpers ────────────────────────────────────────────────────────────────

def _parse_yaml_to_contract(yaml_bytes: bytes):
    """Write bytes to a temp file, parse, and return (contract_obj, tmp_path)."""
    with tempfile.NamedTemporaryFile(suffix=".yml", delete=False) as tmp:
        tmp.write(yaml_bytes)
        tmp_path = Path(tmp.name)
    try:
        return load_contract(tmp_path), tmp_path
    except Exception as e:
        tmp_path.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=f"Invalid contract YAML: {e}") from e


# ── validate (stateless) ───────────────────────────────────────────────────

@router.post("/validate")
async def validate(file: UploadFile):
    """
    Validate an ODCS v3.1.0 contract using datacontract-cli (stateless, not saved).
    Returns { valid: bool, errors: [str] }.
    Requires Python 3.10+ and datacontract-cli installed on the server.
    """
    contents = await file.read()
    with tempfile.NamedTemporaryFile(suffix=".yml", delete=False) as tmp:
        tmp.write(contents)
        tmp_path = Path(tmp.name)
    try:
        passed, errors = validate_contract(tmp_path)
        return {"valid": passed, "errors": errors}
    except RuntimeError as e:
        raise HTTPException(status_code=501, detail=str(e)) from e
    finally:
        tmp_path.unlink(missing_ok=True)


# ── CRUD ───────────────────────────────────────────────────────────────────

@router.post("", response_model=ContractSummary, status_code=201)
async def create_contract(file: UploadFile, session: Session = Depends(get_session)):
    """Upload and save an ODCS contract YAML."""
    contents = await file.read()
    contract_obj, tmp_path = _parse_yaml_to_contract(contents)
    tmp_path.unlink(missing_ok=True)

    existing = session.get(ContractRecord, contract_obj.id)
    if existing:
        # upsert: update yaml + timestamps
        existing.yaml_content = contents.decode()
        existing.name = contract_obj.name
        existing.status = contract_obj.status
        existing.owner = contract_obj.owner
        existing.updated_at = datetime.now(timezone.utc)
        session.add(existing)
        session.commit()
        session.refresh(existing)
        return existing

    record = ContractRecord(
        id=contract_obj.id,
        name=contract_obj.name,
        status=contract_obj.status,
        owner=contract_obj.owner,
        yaml_content=contents.decode(),
    )
    session.add(record)
    session.commit()
    session.refresh(record)
    return record


@router.get("", response_model=list[ContractSummary])
def list_contracts(session: Session = Depends(get_session)):
    """List all saved contracts."""
    return session.exec(select(ContractRecord)).all()


@router.get("/{contract_id}", response_model=ContractSummary)
def get_contract(contract_id: str, session: Session = Depends(get_session)):
    """Fetch a contract by its ODCS id."""
    record = session.get(ContractRecord, contract_id)
    if not record:
        raise HTTPException(status_code=404, detail="Contract not found")
    return record


@router.delete("/{contract_id}", status_code=204)
def delete_contract(contract_id: str, session: Session = Depends(get_session)):
    """Delete a contract."""
    record = session.get(ContractRecord, contract_id)
    if not record:
        raise HTTPException(status_code=404, detail="Contract not found")
    session.delete(record)
    session.commit()


@router.post("/{contract_id}/generate", response_model=GeneratedArtifacts)
def generate_for_contract(contract_id: str, session: Session = Depends(get_session)):
    """Generate dbt + Airflow artifacts for a saved contract."""
    record = session.get(ContractRecord, contract_id)
    if not record:
        raise HTTPException(status_code=404, detail="Contract not found")

    contract_obj, tmp_path = _parse_yaml_to_contract(record.yaml_content.encode())
    tmp_path.unlink(missing_ok=True)

    return GeneratedArtifacts(
        dataset_name=contract_obj.dataset_name,
        dbt_model_sql=generate_dbt_model_sql(contract_obj),
        dbt_schema_yaml=generate_dbt_schema_yaml(contract_obj),
        dbt_sources_yaml=generate_dbt_sources_yaml(contract_obj),
        airflow_dag=generate_airflow_dag(contract_obj),
    )


@router.post("/{contract_id}/pr", response_model=PRResponse)
def open_pull_request(
    contract_id: str,
    body: PRRequest,
    session: Session = Depends(get_session),
):
    """
    Generate dbt + Airflow files for a saved contract and open a GitHub PR.

    Requires the GITHUB_TOKEN environment variable to be set.
    The PR targets `base_branch` (default: main) on the provided `repo` (owner/repo).
    """
    # ── validate token ────────────────────────────────────────────────────────
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        raise HTTPException(
            status_code=501,
            detail="GITHUB_TOKEN environment variable not set.",
        )

    # ── soft-import PyGitHub ──────────────────────────────────────────────────
    try:
        from github import Auth, Github, GithubException
    except ImportError:
        raise HTTPException(
            status_code=501,
            detail="PyGitHub is not installed. Run: pip install PyGithub",
        ) from None

    # ── load contract + generate artifacts ───────────────────────────────────
    record = session.get(ContractRecord, contract_id)
    if not record:
        raise HTTPException(status_code=404, detail="Contract not found")

    contract_obj, tmp_path = _parse_yaml_to_contract(record.yaml_content.encode())
    tmp_path.unlink(missing_ok=True)

    layer = contract_obj.x_hsl.layer
    name = contract_obj.dataset_name
    sql = generate_dbt_model_sql(contract_obj)
    schema_yaml = generate_dbt_schema_yaml(contract_obj)
    sources_yaml = generate_dbt_sources_yaml(contract_obj)
    dag = generate_airflow_dag(contract_obj)

    # ── file paths inside the target repo ────────────────────────────────────
    files = {
        f"dbt/models/{layer}/{name}.sql": sql,
        f"dbt/models/{layer}/{name}_schema.yml": schema_yaml,
        f"dbt/models/{layer}/{name}_sources.yml": sources_yaml,
        f"airflow/dags/{name}_dag.py": dag,
    }

    # ── GitHub operations ─────────────────────────────────────────────────────
    try:
        gh = Github(auth=Auth.Token(token))
        repo = gh.get_repo(body.repo)

        # get base branch SHA
        base_ref = repo.get_branch(body.base_branch)
        base_sha = base_ref.commit.sha

        # create new branch
        branch_name = f"data-contract/{name}"
        try:
            repo.create_git_ref(f"refs/heads/{branch_name}", base_sha)
        except GithubException as e:
            if e.status == 422:
                # branch already exists — get its head SHA
                branch_name = f"data-contract/{name}-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"
                repo.create_git_ref(f"refs/heads/{branch_name}", base_sha)
            else:
                raise HTTPException(status_code=502, detail=f"GitHub error: {e.data}") from e

        # commit each file
        for file_path, content in files.items():
            try:
                existing = repo.get_contents(file_path, ref=branch_name)
                repo.update_file(
                    file_path,
                    f"chore: update {file_path} from hsl-datacore",
                    content,
                    existing.sha,
                    branch=branch_name,
                )
            except GithubException as e:
                if e.status == 404:
                    repo.create_file(
                        file_path,
                        f"feat: add {file_path} from hsl-datacore",
                        content,
                        branch=branch_name,
                    )
                else:
                    raise HTTPException(status_code=502, detail=f"GitHub error: {e.data}") from e

        # open PR
        pr_title = body.pr_title or f"feat(data-contract): add {name} dbt + Airflow artifacts"
        pr_body = body.pr_body or (
            f"## Data Contract: `{name}`\n\n"
            f"Generated by [hsl-datacore](https://github.com/luisbobadilladias/hsl-datacore) "
            f"from ODCS contract `{contract_id}`.\n\n"
            f"### Files\n"
            + "".join(f"- `{p}`\n" for p in files)
        )
        pr = repo.create_pull(
            title=pr_title,
            body=pr_body,
            head=branch_name,
            base=body.base_branch,
        )

    except HTTPException:
        raise
    except GithubException as e:
        raise HTTPException(status_code=502, detail=f"GitHub error: {e.data}") from e

    return PRResponse(
        pr_url=pr.html_url,
        branch=branch_name,
        files_committed=list(files.keys()),
    )
