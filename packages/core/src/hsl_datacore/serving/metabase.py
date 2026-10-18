# src/hsl_datacore/serving/metabase.py
"""
Metabase (OSS) through its REST API — dashboard serialization is a paid feature,
so dashboards are created from specs instead.

`provision()` is idempotent:
  1. first start: finishes Metabase's setup with the admin user (`bi.adminEmail`,
     password from `bi.adminSecret`); afterwards logs in as that user
  2. the warehouse connection, as the read-only role in `bi.readerSecret`
  3. a collection "hsl-datacore"; in it one question per card and one dashboard per
     spec, found again by a marker in their description — renamed cards update in
     place. Everything in that collection is managed: edits there are overwritten.
"""
from __future__ import annotations

import json
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, unquote, urlparse
from urllib.request import Request, urlopen

from hsl_datacore.clients.config import ClientConfig
from hsl_datacore.secrets import SecretsProvider
from hsl_datacore.serving import CardSpec, DashboardSpec, ServingError

COLLECTION = "hsl-datacore"


def marker(key: str) -> str:
    return f"[managed by hsl-datacore: {key}]"


def _has_marker(item: dict[str, Any], key: str) -> bool:
    return marker(key) in (item.get("description") or "")


def _describe(text: str, key: str) -> str:
    return f"{text}\n\n{marker(key)}".strip()


def warehouse_details(dsn: str) -> dict[str, Any]:
    """Metabase connection details from a postgresql:// URL."""
    url = urlparse(dsn)
    if url.scheme not in ("postgres", "postgresql") or not url.hostname:
        raise ServingError("the BI reader secret must be a URL like postgresql://bi_reader:password@host:5432/db")
    sslmode = (parse_qs(url.query).get("sslmode") or ["prefer"])[0]
    return {
        "host": url.hostname,
        "port": url.port or 5432,
        "dbname": url.path.strip("/"),
        "user": unquote(url.username or ""),
        "password": unquote(url.password or ""),
        "ssl": sslmode in ("require", "verify-ca", "verify-full"),
    }


class MetabaseAPI:
    """Minimal JSON client. Errors never include request bodies (they carry passwords)."""

    def __init__(self, url: str, timeout: int = 30):
        self.url = url.rstrip("/")
        self.timeout = timeout
        self.session: str | None = None

    def request(self, method: str, path: str, body: Any = None) -> Any:
        headers = {"Content-Type": "application/json"}
        if self.session:
            headers["X-Metabase-Session"] = self.session
        data = json.dumps(body).encode() if body is not None else None
        request = Request(f"{self.url}{path}", data=data, headers=headers, method=method)
        try:
            with urlopen(request, timeout=self.timeout) as response:
                raw = response.read()
        except HTTPError as e:
            detail = e.read().decode(errors="replace")[:300]
            raise ServingError(f"Metabase {method} {path}: HTTP {e.code} — {detail}") from None
        except (URLError, OSError) as e:
            raise ServingError(f"Metabase unreachable at {self.url}: {getattr(e, 'reason', e)}") from None
        return json.loads(raw) if raw else None

    def wait_until_ready(self, seconds: int) -> None:
        deadline = time.monotonic() + seconds
        while True:
            try:
                if (self.request("GET", "/api/health") or {}).get("status") == "ok":
                    return
            except ServingError:
                pass
            if time.monotonic() > deadline:
                raise ServingError(f"Metabase at {self.url} not ready after {seconds}s")
            time.sleep(3)


def _items(response: Any) -> list[dict[str, Any]]:
    """List endpoints return either a list or {"data": [...]} depending on the endpoint/version."""
    return response.get("data", []) if isinstance(response, dict) else list(response or [])


class MetabaseServing:
    name = "metabase"

    def __init__(self, client: ClientConfig, secrets: SecretsProvider, api: MetabaseAPI | None = None):
        self.client = client
        self.bi = client.bi
        self.secrets = secrets
        self.api = api or MetabaseAPI(self.bi.url)

    def _secret(self, name: str) -> str:
        try:
            return self.secrets.get(name)
        except KeyError:
            raise ServingError(f"secret '{name}' not found") from None

    # ── session ─────────────────────────────────────────────────────────

    def login(self) -> None:
        password = self._secret(self.bi.admin_secret)
        properties = self.api.request("GET", "/api/session/properties")
        if not properties.get("has-user-setup"):
            session = self.api.request("POST", "/api/setup", {
                "token": properties["setup-token"],
                "user": {
                    "email": self.bi.admin_email, "password": password,
                    "first_name": "hsl-datacore", "last_name": "admin", "site_name": self.client.name,
                },
                "prefs": {"site_name": self.client.name, "site_locale": "es", "allow_tracking": False},
            })
        else:
            session = self.api.request("POST", "/api/session", {"username": self.bi.admin_email, "password": password})
        self.api.session = session["id"]

    # ── warehouse connection ────────────────────────────────────────────

    def database_id(self) -> int:
        name = f"{self.client.name} — warehouse"
        body = {"engine": "postgres", "name": name, "details": warehouse_details(self._secret(self.bi.reader_secret))}
        for db in _items(self.api.request("GET", "/api/database")):
            if db.get("name") == name:
                self.api.request("PUT", f"/api/database/{db['id']}", body)  # keeps the password current
                return db["id"]
        db = self.api.request("POST", "/api/database", body)
        self.api.request("POST", f"/api/database/{db['id']}/sync_schema")
        return db["id"]

    def collection_id(self) -> int:
        for c in _items(self.api.request("GET", "/api/collection")):
            if c.get("name") == COLLECTION and not c.get("archived") and isinstance(c.get("id"), int):
                return c["id"]
        return self.api.request("POST", "/api/collection", {
            "name": COLLECTION, "description": "Dashboards managed by hsl-datacore — edits here are overwritten.",
        })["id"]

    # ── cards and dashboards ────────────────────────────────────────────

    def _card_body(self, card: CardSpec, key: str, database: int, collection: int) -> dict[str, Any]:
        return {
            "name": card.name,
            "description": _describe(card.description, key),
            "type": "question",
            "display": card.display,
            "collection_id": collection,
            "visualization_settings": card.visualization,
            "dataset_query": {
                "type": "native",
                "database": database,
                "native": {"query": card.sql.strip(), "template-tags": {}},
            },
        }

    def provision(self, dashboards: list[DashboardSpec]) -> dict[str, int]:
        self.api.wait_until_ready(120)
        self.login()
        database = self.database_id()
        collection = self.collection_id()
        items = _items(self.api.request("GET", f"/api/collection/{collection}/items?models=card&models=dashboard"))
        counts = {"cards created": 0, "cards updated": 0, "dashboards created": 0, "dashboards updated": 0}

        for spec in dashboards:
            card_ids = {}
            for card in spec.cards:
                key = f"{spec.id}.{card.key}"
                body = self._card_body(card, key, database, collection)
                existing = next((i for i in items if i.get("model") == "card" and _has_marker(i, key)), None)
                if existing:
                    self.api.request("PUT", f"/api/card/{existing['id']}", body)
                    card_ids[card.key] = existing["id"]
                    counts["cards updated"] += 1
                else:
                    card_ids[card.key] = self.api.request("POST", "/api/card", body)["id"]
                    counts["cards created"] += 1

            existing = next((i for i in items if i.get("model") == "dashboard" and _has_marker(i, spec.id)), None)
            meta = {"name": spec.name, "description": _describe(spec.description, spec.id), "collection_id": collection}
            if existing:
                dashboard_id = existing["id"]
                counts["dashboards updated"] += 1
            else:
                dashboard_id = self.api.request("POST", "/api/dashboard", meta)["id"]
                counts["dashboards created"] += 1
            dashcards = [
                {
                    "id": -(i + 1),  # negative ids: replace the dashboard's cards with these
                    "card_id": card_ids[card.key],
                    "row": card.position.row,
                    "col": card.position.col,
                    "size_x": card.position.width,
                    "size_y": card.position.height,
                    "parameter_mappings": [],
                    "visualization_settings": {},
                }
                for i, card in enumerate(spec.cards)
            ]
            self.api.request("PUT", f"/api/dashboard/{dashboard_id}", {**meta, "dashcards": dashcards})
        return counts
