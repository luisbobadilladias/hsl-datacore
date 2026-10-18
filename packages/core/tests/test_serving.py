import re

import pytest
import yaml
from tests_support import dsn
from typer.testing import CliRunner

from hsl_datacore.bundle import BundleError, build_bundle
from hsl_datacore.cli.main import app
from hsl_datacore.clients.config import ClientConfigError, parse_client_config
from hsl_datacore.clients.workspace import check_workspace
from hsl_datacore.serving import (
    PLATFORM_DASHBOARDS,
    ServingError,
    available_dashboards,
    client_dashboards,
    load_dashboards,
    serving_for,
)
from hsl_datacore.serving.metabase import MetabaseServing, marker, warehouse_details

runner = CliRunner()

BASE = {"apiVersion": "hsl-datacore/v1", "kind": "Client", "id": "acme", "name": "ACME S.A.", "profile": "small"}
BI = {"adminEmail": "luis@example.com"}
SALES = {"name": "generic_erp_sales", "inputs": {"sales_lines": "erp.ventas"}}
ERP = {"name": "erp", "type": "postgres", "secret": "erp_dsn"}


def client(**extra):
    return parse_client_config({**BASE, **extra})


class FakeSecrets:
    name = "fake"

    def __init__(self, values):
        self.values = values

    def get(self, secret):
        if secret not in self.values:
            raise KeyError(secret)
        return self.values[secret]


SECRETS = FakeSecrets({
    "metabase_admin_password": "admin-pw",
    "bi_reader_dsn": dsn("postgresql", "bi_reader", "reader-pw", "postgres:5432/warehouse"),
})


class FakeMetabase:
    """In-memory stand-in for the parts of Metabase's REST API that provisioning uses."""

    def __init__(self):
        self.session = None
        self.users: dict[str, str] = {}
        self.objects: dict[str, dict[int, dict]] = {"database": {}, "collection": {}, "card": {}, "dashboard": {}}
        self.calls: list[tuple[str, str]] = []
        self._next = 1

    def wait_until_ready(self, seconds):
        pass

    def _create(self, kind, body):
        obj = {**body, "id": self._next}
        self.objects[kind][self._next] = obj
        self._next += 1
        return obj

    def request(self, method, path, body=None):
        self.calls.append((method, path))
        if path == "/api/session/properties":
            return {"has-user-setup": bool(self.users), "setup-token": "tok"}
        if path == "/api/setup":
            assert not self.users and body["token"] == "tok"
            self.users[body["user"]["email"]] = body["user"]["password"]
            return {"id": "session-1"}
        if path == "/api/session":
            if self.users.get(body["username"]) != body["password"]:
                raise ServingError("Metabase POST /api/session: HTTP 401")
            return {"id": "session-2"}
        assert self.session, f"{method} {path} without a session"
        parts = path.split("?")[0].strip("/").split("/")[1:]  # drop "api"
        kind = parts[0]
        if kind == "collection" and len(parts) == 3:  # /api/collection/<id>/items
            items = [{**o, "model": k} for k in ("card", "dashboard") for o in self.objects[k].values()
                     if o.get("collection_id") == int(parts[1])]
            return {"data": items}
        if method == "GET":
            return list(self.objects[kind].values())
        if method == "POST" and len(parts) == 1:
            return self._create(kind, body)
        if method == "POST":  # sync_schema
            return {}
        if method == "PUT":
            self.objects[kind][int(parts[1])].update(body)
            return self.objects[kind][int(parts[1])]
        raise AssertionError(f"unexpected {method} {path}")


# ── dashboard specs ──────────────────────────────────────────────────────────

def test_platform_and_package_dashboards():
    dashboards = available_dashboards(client(packages=[SALES]))
    assert list(dashboards) == ["platform.health", "generic_erp_sales.executive"]
    assert [d.id for d in client_dashboards(client(packages=[SALES], bi={**BI, "dashboards": ["platform.health"]}))] == [
        "platform.health"
    ]
    with pytest.raises(ValueError, match="unknown dashboard.*nope.x"):
        client_dashboards(client(bi={**BI, "dashboards": ["nope.x"]}))


def test_dashboard_specs_only_query_serving_views():
    dashboards = available_dashboards(client(packages=[SALES]))
    for spec in dashboards.values():
        keys = [c.key for c in spec.cards]
        assert len(keys) == len(set(keys)), spec.id
        for card in spec.cards:
            assert card.position.col + card.position.width <= 24, f"{spec.id}.{card.key} overflows the grid"
            tables = re.findall(r"\b(?:from|join)\s+([a-z_][\w.]*)", card.sql, flags=re.I)
            assert tables, f"{spec.id}.{card.key}"
            # dashboards read the BI-facing schemas only (what bi_reader may select)
            assert all(t.split(".")[0] in ("serving", "hsl_meta") for t in tables), f"{spec.id}.{card.key}: {tables}"


def test_invalid_dashboard_spec(tmp_path):
    (tmp_path / "bad.yml").write_text(yaml.safe_dump({"name": "x", "cards": [{"key": "a", "name": "A", "display": "map"}]}))
    with pytest.raises(ValueError, match="display"):
        load_dashboards(tmp_path, "pkg")
    assert load_dashboards(tmp_path / "missing", "pkg") == {}
    assert "platform.health" in load_dashboards(PLATFORM_DASHBOARDS, "platform")


# ── bi config ────────────────────────────────────────────────────────────────

def test_bi_config():
    c = client(bi=BI, schedule="30 6 * * 1-5")
    assert c.bi.url == "http://metabase:3000"
    assert c.run_schedule == "30 6 * * 1-5"
    assert c.secret_names == ["warehouse_dsn", "metabase_admin_password", "bi_reader_dsn"]
    assert client(defaults={"schedule": "0 4 * * *"}).run_schedule == "0 4 * * *"
    assert client().run_schedule == "0 5 * * *"
    with pytest.raises(ClientConfigError, match="e-mail"):
        client(bi={"adminEmail": "luis"})
    with pytest.raises(ClientConfigError, match="admin_email|adminEmail"):
        client(bi={})


def test_workspace_checks_bi(tmp_path):
    (tmp_path / "contracts").mkdir()
    (tmp_path / "client.yml").write_text(yaml.safe_dump({**BASE, "bi": {**BI, "type": "tableau"}}))
    assert any("bi:" in e and "tableau" in e for e in check_workspace(tmp_path).errors)
    (tmp_path / "client.yml").write_text(yaml.safe_dump({**BASE, "bi": {**BI, "dashboards": ["platform.nope"]}}))
    assert any("bi:" in e and "platform.nope" in e for e in check_workspace(tmp_path).errors)


def test_serving_for():
    assert isinstance(serving_for(client(bi=BI), SECRETS), MetabaseServing)
    with pytest.raises(ValueError, match="no `bi`"):
        serving_for(client(), SECRETS)


# ── Metabase ─────────────────────────────────────────────────────────────────

def test_warehouse_details():
    details = warehouse_details(dsn("postgresql", "bi_reader", "p%40ss", "db.example.com/warehouse?sslmode=require"))
    assert details == {"host": "db.example.com", "port": 5432, "dbname": "warehouse", "user": "bi_reader",
                       "password": "p@ss", "ssl": True}
    with pytest.raises(ServingError, match="postgresql://") as e:
        warehouse_details(dsn("mysql", "u", "secret-value", "h/db"))
    assert "secret-value" not in str(e.value)


def test_metabase_provision_is_idempotent():
    api = FakeMetabase()
    c = client(packages=[SALES], bi=BI)
    dashboards = client_dashboards(c)
    n_cards = sum(len(d.cards) for d in dashboards)

    counts = MetabaseServing(c, SECRETS, api).provision(dashboards)
    assert counts == {"cards created": n_cards, "cards updated": 0, "dashboards created": 2, "dashboards updated": 0}
    assert ("POST", "/api/setup") in api.calls
    db = next(iter(api.objects["database"].values()))
    assert db["name"] == "ACME S.A. — warehouse" and db["details"]["user"] == "bi_reader"
    assert len(api.objects["collection"]) == 1

    card = next(c for c in api.objects["card"].values() if marker("generic_erp_sales.executive.revenue_month") in c["description"])
    assert card["dataset_query"]["type"] == "native" and card["dataset_query"]["database"] == db["id"]
    executive = next(d for d in api.objects["dashboard"].values() if d["name"] == "Ventas — resumen ejecutivo")
    assert len(executive["dashcards"]) == 8 and all(dc["id"] < 0 for dc in executive["dashcards"])

    # second run: logs in, finds everything by its marker and updates in place
    api.calls.clear()
    counts = MetabaseServing(c, SECRETS, api).provision(dashboards)
    assert counts == {"cards created": 0, "cards updated": n_cards, "dashboards created": 0, "dashboards updated": 2}
    assert ("POST", "/api/session") in api.calls and ("POST", "/api/setup") not in api.calls
    assert len(api.objects["card"]) == n_cards and len(api.objects["dashboard"]) == 2
    assert len(api.objects["database"]) == 1 and len(api.objects["collection"]) == 1


def test_metabase_missing_secret():
    with pytest.raises(ServingError, match="secret 'metabase_admin_password' not found"):
        MetabaseServing(client(bi=BI), FakeSecrets({}), FakeMetabase()).provision([])


# ── deployment bundle ────────────────────────────────────────────────────────

def _files(c, keys=None):
    return {str(a.path): a.content for a in build_bundle(c, keys)}


def test_bundle_without_bi():
    files = _files(client(sources=[ERP]))
    compose = yaml.safe_load(files["deploy/compose.yml"])
    assert set(compose["services"]) == {"postgres", "runner", "backup"}
    assert compose["name"] == "hsl-acme"
    runner_env = compose["services"]["runner"]["environment"]
    assert runner_env == {"TZ": "America/Asuncion", "DOPPLER_TOKEN": None, "WAREHOUSE_DSN": None, "ERP_DSN": None}
    assert files["deploy/runner/crontab"].strip().endswith("0 5 * * * hsl-datacore run /client")
    assert "hsl-datacore bi" not in files["deploy/runner/start.sh"]
    assert "METABASE" not in files["deploy/README.md"]
    assert "REPLACE_WITH_YOUR_SSH_PUBLIC_KEY" in files["deploy/cloud-init.yml"]


def test_bundle_with_bi_and_domain():
    c = client(packages=[SALES], sources=[ERP], schedule="30 6 * * 1-5", bi={**BI, "domain": "bi.acme.com.py"})
    files = _files(c, ["ssh-ed25519 AAAAC3Nz luis@laptop\n"])
    compose = yaml.safe_load(files["deploy/compose.yml"])
    assert set(compose["services"]) == {"postgres", "metabase", "runner", "backup", "caddy"}
    assert "ports" not in compose["services"]["metabase"]  # only through Caddy
    assert compose["services"]["metabase"]["environment"]["MB_SITE_URL"] == "https://bi.acme.com.py"
    assert "bi.acme.com.py" in compose["services"]["caddy"]["command"]
    assert {"METABASE_ADMIN_PASSWORD", "BI_READER_DSN"} <= set(compose["services"]["runner"]["environment"])
    assert files["deploy/runner/crontab"].strip().endswith("30 6 * * 1-5 hsl-datacore run /client")
    assert "hsl-datacore bi /client" in files["deploy/runner/start.sh"]
    cloud = yaml.safe_load(files["deploy/cloud-init.yml"])
    assert cloud["users"][0]["ssh_authorized_keys"] == ["ssh-ed25519 AAAAC3Nz luis@laptop"]
    assert "| `METABASE_ADMIN_PASSWORD` |" in files["deploy/README.md"]

    without_domain = yaml.safe_load(_files(client(bi=BI))["deploy/compose.yml"])
    assert "caddy" not in without_domain["services"]
    assert without_domain["services"]["metabase"]["ports"] == ["127.0.0.1:3000:3000"]


def test_bundle_never_contains_credentials():
    c = client(sources=[ERP], bi=BI, notifications=[{"type": "email", "secret": "smtp_url", "to": ["a@b.co"]}])
    for path, content in _files(c).items():
        # only ${VAR} placeholders may follow `user:` in a URL
        for match in re.findall(r"://[^/\s:@`]+:([^@/\s`]+)@", content):
            assert match.startswith("${"), f"{path}: {match}"


def test_bundle_rejects_other_profiles():
    with pytest.raises(BundleError, match="small profile"):
        build_bundle(client(profile="managed"))
    with pytest.raises(BundleError, match="Postgres"):
        build_bundle(client(warehouse={"type": "bigquery"}))


def test_bundle_cli(tmp_path):
    (tmp_path / "client.yml").write_text(yaml.safe_dump({**BASE, "bi": BI}))
    key = tmp_path / "id.pub"
    key.write_text("ssh-ed25519 AAAAC3Nz luis@laptop\n")
    result = runner.invoke(app, ["bundle", str(tmp_path), "--dry-run"])
    assert result.exit_code == 0 and "compose.yml" in result.output
    assert not (tmp_path / "deploy").exists()

    result = runner.invoke(app, ["bundle", str(tmp_path), "--ssh-key", str(key)])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "deploy" / "up.sh").stat().st_mode & 0o111
    assert "luis@laptop" in (tmp_path / "deploy" / "cloud-init.yml").read_text()

    (tmp_path / "client.yml").write_text(yaml.safe_dump({**BASE, "profile": "managed"}))
    result = runner.invoke(app, ["bundle", str(tmp_path)])
    assert result.exit_code == 1 and "small profile" in result.output
