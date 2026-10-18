# src/hsl_datacore/sources/google_sheets.py
"""
Google Sheets, read through the Sheets API with a Google Cloud service account.
Share the spreadsheet with the service account's e-mail (Viewer) first.

    sources:
      - name: metas
        type: google_sheets
        secret: google_service_account  # the service account's JSON key
        spreadsheet: 1AbC…xyz            # the id in the sheet's URL: /spreadsheets/d/<id>/edit
        sheets: [Metas 2026]             # optional: tab names; every tab otherwise

Each tab becomes a raw table; its first row holds the column names.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, ClassVar
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from hsl_datacore.clients.config import SourceConfig
from hsl_datacore.secrets import SecretsProvider
from hsl_datacore.sources import (
    ConnectorConfig,
    DiscoveredColumn,
    DiscoveredTable,
    SourceError,
    normalize_name,
    quiet_dlt,
    require_secret,
)

SHEETS_API = "https://sheets.googleapis.com/v4/spreadsheets"
SCOPES = ["https://www.googleapis.com/auth/spreadsheets.readonly"]


class GoogleSheetsConfig(ConnectorConfig):
    spreadsheet: str
    sheets: list[str] | None = None


def logical_type(values: list[Any]) -> str:
    present = [v for v in values if v not in (None, "")]
    if present and all(isinstance(v, bool) for v in present):
        return "boolean"
    if present and all(isinstance(v, int) and not isinstance(v, bool) for v in present):
        return "integer"
    if present and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in present):
        return "number"
    return "string"


def rows_to_records(values: list[list[Any]]) -> list[dict[str, Any]]:
    """First row = header. Columns without a header are skipped; short rows are padded; empty rows dropped."""
    if not values:
        return []
    header = [str(h).strip() for h in values[0]]
    records = []
    for row in values[1:]:
        if not any(v not in (None, "") for v in row):
            continue
        row = list(row) + [None] * (len(header) - len(row))
        records.append({h: (None if v == "" else v) for h, v in zip(header, row[: len(header)], strict=True) if h})
    return records


class GoogleSheetsSource:
    name: ClassVar[str] = "google_sheets"
    Config: ClassVar[type[ConnectorConfig]] = GoogleSheetsConfig
    requires_secret: ClassVar[bool] = True

    def __init__(self, source: SourceConfig, client_dir: Path, secrets: SecretsProvider | None):
        self.source = source
        self.config: GoogleSheetsConfig = GoogleSheetsConfig.model_validate(source.model_extra or {})
        self._secrets = secrets
        self._token: str | None = None

    def _access_token(self) -> str:
        if self._token:
            return self._token
        try:
            from google.auth.transport.requests import Request as GoogleRequest
            from google.oauth2 import service_account
        except ImportError:
            raise SourceError("Google Sheets sources need the ingest extra: pip install 'hsl-datacore[ingest]'") from None
        try:
            info = json.loads(require_secret(self.source, self._secrets))
            credentials = service_account.Credentials.from_service_account_info(info, scopes=SCOPES)
            credentials.refresh(GoogleRequest())
        except SourceError:
            raise
        except Exception as e:  # malformed key, revoked account, no network
            raise SourceError(
                f"secret '{self.source.secret}': not a usable service account key ({type(e).__name__})"
            ) from None
        self._token = credentials.token
        return self._token

    def _get(self, path: str, **params: str) -> dict[str, Any]:
        url = f"{SHEETS_API}/{quote(self.config.spreadsheet)}{path}"
        if params:
            url += "?" + urlencode(params)
        request = Request(url, headers={"Authorization": f"Bearer {self._access_token()}"})
        try:
            with urlopen(request, timeout=30) as response:
                return json.loads(response.read())
        except HTTPError as e:
            try:
                detail = json.loads(e.read()).get("error", {}).get("message") or e.reason
            except ValueError:
                detail = e.reason
            raise SourceError(f"source '{self.source.name}': Google Sheets HTTP {e.code} — {detail}") from None
        except URLError as e:
            raise SourceError(f"source '{self.source.name}': Google Sheets unreachable: {e.reason}") from None

    def tabs(self) -> list[str]:
        if self.config.sheets:
            return self.config.sheets
        meta = self._get("", fields="sheets.properties.title")
        return [s["properties"]["title"] for s in meta.get("sheets", [])]

    def values(self, tab: str) -> list[list[Any]]:
        data = self._get(
            f"/values/{quote(tab, safe='')}",
            valueRenderOption="UNFORMATTED_VALUE",
            dateTimeRenderOption="FORMATTED_STRING",
        )
        return data.get("values", [])

    def discover(self) -> list[DiscoveredTable]:
        tables = []
        for tab in self.tabs():
            values = self.values(tab)
            header = [h for h in (str(v).strip() for v in (values[0] if values else [])) if h]
            records = rows_to_records(values)
            columns = [
                DiscoveredColumn(name=normalize_name(h), logical_type=logical_type([r.get(h) for r in records]))
                for h in header
            ]
            tables.append(DiscoveredTable(name=normalize_name(tab), columns=columns, description=f"Sheet '{tab}'"))
        return tables

    def dlt_source(self) -> Any:
        quiet_dlt()
        import dlt

        def rows(tab: str):
            yield rows_to_records(self.values(tab))

        return [dlt.resource(rows(tab), name=normalize_name(tab), write_disposition="replace") for tab in self.tabs()]
