# packages/api/tests/test_routes.py
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from hsl_api.database import get_session
from hsl_api.main import app

# ── test fixtures ───────────────────────────────────────────────────────────

CONTRACTS_DIR = Path(__file__).resolve().parents[3] / "packages" / "core" / "examples" / "contracts"
CUSTOMERS_ORDERS_YML = CONTRACTS_DIR / "customers_orders.yml"
PRODUCTS_YML = CONTRACTS_DIR / "products.yml"


@pytest.fixture(name="session")
def session_fixture():
    # Import models here to ensure SQLModel.metadata is populated before create_all
    import hsl_api.models  # noqa: F401

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


@pytest.fixture(name="client")
def client_fixture(session: Session):
    def override_session():
        yield session

    app.dependency_overrides[get_session] = override_session
    # Don't use context manager — lifespan creates tables in the real engine,
    # not our test engine. Tables are already created by session_fixture.
    client = TestClient(app, raise_server_exceptions=True)
    yield client
    app.dependency_overrides.clear()


def _upload(client: TestClient, path: Path, route: str = "/contracts"):
    with open(path, "rb") as f:
        return client.post(route, files={"file": (path.name, f, "application/x-yaml")})


# ── health ───────────────────────────────────────────────────────────────────

def test_health(client: TestClient):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


# ── generate (stateless) ─────────────────────────────────────────────────────

def test_generate_returns_all_artifacts(client: TestClient):
    r = _upload(client, CUSTOMERS_ORDERS_YML, "/generate/")
    assert r.status_code == 200
    body = r.json()
    assert "dbt_model_sql" in body
    assert "dbt_schema_yaml" in body
    assert "dbt_sources_yaml" in body
    assert "airflow_dag" in body
    assert body["dataset_name"] == "customers_orders"


def test_generate_sql_contains_columns(client: TestClient):
    r = _upload(client, CUSTOMERS_ORDERS_YML, "/generate/")
    assert "customer_id" in r.json()["dbt_model_sql"]
    assert "order_id" in r.json()["dbt_model_sql"]


def test_generate_schema_yaml_contains_tests(client: TestClient):
    r = _upload(client, CUSTOMERS_ORDERS_YML, "/generate/")
    assert "not_null" in r.json()["dbt_schema_yaml"]
    assert "unique" in r.json()["dbt_schema_yaml"]


# ── contract CRUD ─────────────────────────────────────────────────────────────

def test_create_contract(client: TestClient):
    r = _upload(client, CUSTOMERS_ORDERS_YML)
    assert r.status_code == 201
    body = r.json()
    assert body["id"] == "urn:datacontract:staging:customers_orders"
    assert body["name"] == "customers_orders"
    assert body["status"] == "active"


def test_list_contracts_empty(client: TestClient):
    r = client.get("/contracts")
    assert r.status_code == 200
    assert r.json() == []


def test_list_contracts_after_create(client: TestClient):
    _upload(client, CUSTOMERS_ORDERS_YML)
    _upload(client, PRODUCTS_YML)
    r = client.get("/contracts")
    assert r.status_code == 200
    assert len(r.json()) == 2


def test_get_contract_by_id(client: TestClient):
    _upload(client, CUSTOMERS_ORDERS_YML)
    r = client.get("/contracts/urn:datacontract:staging:customers_orders")
    assert r.status_code == 200
    assert r.json()["name"] == "customers_orders"


def test_get_contract_not_found(client: TestClient):
    r = client.get("/contracts/urn:datacontract:nope")
    assert r.status_code == 404


def test_delete_contract(client: TestClient):
    _upload(client, CUSTOMERS_ORDERS_YML)
    r = client.delete("/contracts/urn:datacontract:staging:customers_orders")
    assert r.status_code == 204
    r = client.get("/contracts/urn:datacontract:staging:customers_orders")
    assert r.status_code == 404


def test_generate_for_saved_contract(client: TestClient):
    _upload(client, CUSTOMERS_ORDERS_YML)
    r = client.post("/contracts/urn:datacontract:staging:customers_orders/generate")
    assert r.status_code == 200
    body = r.json()
    assert body["dataset_name"] == "customers_orders"
    assert "SELECT" in body["dbt_model_sql"]
    assert "dag_id" in body["airflow_dag"]


def test_generate_for_missing_contract(client: TestClient):
    r = client.post("/contracts/urn:datacontract:nope/generate")
    assert r.status_code == 404


def test_upsert_contract(client: TestClient):
    _upload(client, CUSTOMERS_ORDERS_YML)
    _upload(client, CUSTOMERS_ORDERS_YML)  # second upload → upsert
    r = client.get("/contracts")
    assert len(r.json()) == 1             # still only one record


# ── GitHub PR automation ──────────────────────────────────────────────────────

def test_pr_requires_github_token(client: TestClient, monkeypatch):
    """Returns 501 when GITHUB_TOKEN is not set."""
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    _upload(client, CUSTOMERS_ORDERS_YML)
    r = client.post(
        "/contracts/urn:datacontract:staging:customers_orders/pr",
        json={"repo": "owner/repo"},
    )
    assert r.status_code == 501
    assert "GITHUB_TOKEN" in r.json()["detail"]


def test_pr_contract_not_found(client: TestClient, monkeypatch):
    """Returns 404 when the contract ID does not exist."""
    monkeypatch.setenv("GITHUB_TOKEN", "fake-token")
    r = client.post(
        "/contracts/urn:datacontract:nope/pr",
        json={"repo": "owner/repo"},
    )
    assert r.status_code == 404


def test_pr_opens_pull_request(client: TestClient, monkeypatch):
    """Happy path — mocks PyGitHub and verifies the response shape."""
    from unittest.mock import MagicMock, patch

    monkeypatch.setenv("GITHUB_TOKEN", "fake-token")
    _upload(client, CUSTOMERS_ORDERS_YML)

    mock_pr = MagicMock()
    mock_pr.html_url = "https://github.com/owner/repo/pull/1"

    from github import GithubException

    not_found = GithubException(404, {"message": "Not Found"}, None)

    mock_repo = MagicMock()
    mock_repo.get_branch.return_value.commit.sha = "abc123"
    mock_repo.create_git_ref.return_value = None
    mock_repo.get_contents.side_effect = not_found  # files don't exist yet
    mock_repo.create_file.return_value = None
    mock_repo.create_pull.return_value = mock_pr

    mock_gh = MagicMock()
    mock_gh.get_repo.return_value = mock_repo

    with patch("github.Github", return_value=mock_gh), \
         patch("github.Auth"):
        r = client.post(
            "/contracts/urn:datacontract:staging:customers_orders/pr",
            json={"repo": "owner/repo", "base_branch": "main"},
        )

    assert r.status_code == 200
    body = r.json()
    assert body["pr_url"] == "https://github.com/owner/repo/pull/1"
    assert body["branch"] == "data-contract/customers_orders"
    assert len(body["files_committed"]) == 4
    assert "dbt/models/staging/customers_orders_sources.yml" in body["files_committed"]


def test_openapi_version_matches_package(client: TestClient):
    from importlib.metadata import version

    assert client.get("/openapi.json").json()["info"]["version"] == version("hsl-datacore-api")


# ── validate (built-in ODCS schema) ──────────────────────────────────────────

def test_validate_valid_contract(client: TestClient):
    r = _upload(client, CUSTOMERS_ORDERS_YML, "/contracts/validate")
    assert r.status_code == 200
    assert r.json() == {"valid": True, "errors": []}


def test_validate_invalid_contract_lists_errors(client: TestClient):
    r = client.post(
        "/contracts/validate",
        files={"file": ("bad.yml", b"apiVersion: 3.1.0\nkind: DataContract\n", "application/x-yaml")},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["valid"] is False
    assert any("version" in e for e in body["errors"])


def test_generate_invalid_contract_returns_422_with_errors(client: TestClient):
    r = client.post(
        "/generate/",
        files={"file": ("bad.yml", b"apiVersion: v3.1.0\nkind: DataContract\n", "application/x-yaml")},
    )
    assert r.status_code == 422
    assert r.json()["detail"]["errors"]
