import io
import json
from pathlib import PurePosixPath
from unittest.mock import patch
from urllib.error import HTTPError

import pytest
import yaml
from tests_support import CONTRACTS_DIR, dsn

from hsl_datacore.clients.config import parse_client_config
from hsl_datacore.contracts.loader import load_contract
from hsl_datacore.registry import build_artifacts
from hsl_datacore.secrets import SecretError, missing_secrets, secrets_for
from hsl_datacore.secrets.doppler import DopplerSecrets
from hsl_datacore.secrets.env import EnvSecrets
from hsl_datacore.warehouses import warehouse_for
from hsl_datacore.warehouses.postgres import PostgresWarehouse

BASE = {"apiVersion": "hsl-datacore/v1", "kind": "Client", "id": "acme", "name": "ACME", "profile": "small"}


def _client(**overrides):
    return parse_client_config({**BASE, **overrides})


class FakeSecrets:
    name = "fake"

    def __init__(self, values):
        self.values = values

    def get(self, secret):
        if secret not in self.values:
            raise KeyError(secret)
        return self.values[secret]


# ── providers ────────────────────────────────────────────────────────────────

def test_env_provider_uses_upper_snake_names():
    secrets = EnvSecrets(_client(), environ={"ERP_DSN": "x"})
    assert secrets.get("erp_dsn") == "x"
    with pytest.raises(KeyError, match="WAREHOUSE_DSN"):
        secrets.get("warehouse_dsn")


def test_provider_selected_from_client_config():
    assert isinstance(secrets_for(_client()), EnvSecrets)
    assert isinstance(secrets_for(_client(secrets={"provider": "doppler"})), DopplerSecrets)
    with pytest.raises(ValueError, match="Unknown secrets plugin 'vault'"):
        secrets_for(_client(secrets={"provider": "vault"}))


def test_missing_secrets_lists_unresolved_names(monkeypatch):
    client = _client(sources=[{"name": "erp", "type": "postgres", "secret": "erp_dsn"}])
    assert client.secret_names == ["warehouse_dsn", "erp_dsn"]
    monkeypatch.setenv("WAREHOUSE_DSN", dsn("postgresql", "u", "p", "h/db"))
    monkeypatch.delenv("ERP_DSN", raising=False)
    assert missing_secrets(client) == ["erp_dsn"]


def _response(payload):
    return io.BytesIO(json.dumps(payload).encode())


def test_doppler_fetches_once_with_project_and_config():
    client = _client(secrets={"provider": "doppler", "config": "dev"})
    doppler = DopplerSecrets(client, token="dp.st.test")
    with patch("hsl_datacore.secrets.doppler.urlopen", return_value=_response({"ERP_DSN": "v1", "X": "v2"})) as call:
        assert doppler.get("erp_dsn") == "v1"
        assert doppler.get("x") == "v2"
    assert call.call_count == 1
    request = call.call_args.args[0]
    assert "project=acme" in request.full_url and "config=dev" in request.full_url
    assert request.get_header("Authorization") == "Bearer dp.st.test"
    with pytest.raises(KeyError, match="not found in Doppler acme/dev"):
        doppler.get("missing")


def test_doppler_without_token_fails_clearly(monkeypatch):
    monkeypatch.delenv("DOPPLER_TOKEN", raising=False)
    with pytest.raises(SecretError, match="DOPPLER_TOKEN"):
        DopplerSecrets(_client(secrets={"provider": "doppler"})).get("erp_dsn")


def test_doppler_http_error_message_without_token():
    error = HTTPError("url", 401, "Unauthorized", {}, io.BytesIO(b'{"messages": ["Invalid Service token"]}'))
    with patch("hsl_datacore.secrets.doppler.urlopen", side_effect=error):
        with pytest.raises(SecretError) as exc:
            DopplerSecrets(_client(), token="dp.st.secret-value").get("erp_dsn")
    assert "HTTP 401" in str(exc.value) and "Invalid Service token" in str(exc.value)
    assert "secret-value" not in str(exc.value)


# ── Postgres warehouse ───────────────────────────────────────────────────────

def test_connection_env_from_dsn():
    secrets = FakeSecrets({"warehouse_dsn": dsn("postgresql", "etl%40acme", "p%3Ass", "db.acme.py:6543/acme?sslmode=require")})
    env = PostgresWarehouse().connection_env(_client(), secrets)
    assert env == {
        "HSL_PG_HOST": "db.acme.py",
        "HSL_PG_PORT": "6543",
        "HSL_PG_USER": "etl@acme",
        "HSL_PG_PASSWORD": "p:ss",
        "HSL_PG_DBNAME": "acme",
        "HSL_PG_SSLMODE": "require",
    }


def test_connection_env_uses_configured_secret_and_default_port():
    secrets = FakeSecrets({"dw": dsn("postgres", "u", "p", "h/db")})
    env = PostgresWarehouse().connection_env(_client(warehouse={"secret": "dw"}), secrets)
    assert env["HSL_PG_PORT"] == "5432"
    assert "HSL_PG_SSLMODE" not in env


def test_invalid_dsn_error_never_contains_the_secret():
    secrets = FakeSecrets({"warehouse_dsn": dsn("mysql", "user", "hunter2", "host/db")})
    with pytest.raises(SecretError) as exc:
        PostgresWarehouse().connection_env(_client(), secrets)
    assert "hunter2" not in str(exc.value)


def test_profiles_yml_has_only_env_var_references():
    profiles = yaml.safe_load(PostgresWarehouse().dbt_profiles_yml(profile="analytics", schema="analytics"))
    output = profiles["analytics"]["outputs"]["prod"]
    assert output["type"] == "postgres"
    assert output["schema"] == "analytics"
    for key in ("host", "port", "user", "password", "dbname"):
        assert "env_var('HSL_PG_" in output[key]


def test_warehouse_for_client():
    assert isinstance(warehouse_for(None), PostgresWarehouse)
    assert isinstance(warehouse_for(_client()), PostgresWarehouse)
    with pytest.raises(ValueError, match="Unknown warehouses plugin 'bigquery'"):
        warehouse_for(_client(profile="managed"))


# ── dbt output ───────────────────────────────────────────────────────────────

def test_model_sql_casts_by_logical_type():
    from hsl_datacore.generators.dbt import generate_dbt_model_sql

    sql = generate_dbt_model_sql(load_contract(CONTRACTS_DIR / "customers_orders.yml"))
    assert "cast(customer_id as {{ dbt.type_string() }}) as customer_id" in sql
    assert "cast(order_date as date) as order_date" in sql
    assert "cast(total_amount as {{ dbt.type_numeric() }}) as total_amount" in sql


def test_full_project_uses_warehouse_profiles_and_schema_macro():
    artifacts = build_artifacts(load_contract(CONTRACTS_DIR / "customers_orders.yml"), full_project=True)
    by_path = {a.path: a.content for a in artifacts}
    assert "env_var('HSL_PG_PASSWORD')" in by_path[PurePosixPath("profiles.yml")]
    assert "generate_schema_name" in by_path[PurePosixPath("dbt/macros/generate_schema_name.sql")]
