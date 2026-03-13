# packages/api/tests/test_routes.py
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, create_engine, Session

from hsl_api.main import app
from hsl_api.database import get_session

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
