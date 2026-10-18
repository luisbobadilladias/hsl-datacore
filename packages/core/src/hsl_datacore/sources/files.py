# src/hsl_datacore/sources/files.py
"""
Spreadsheet and CSV files on the client's machine or VM (Excel exports, budgets, …).

    sources:
      - name: planillas
        type: files
        files:                        # raw table → file or glob, relative to the client directory
          metas: data/metas_2026.xlsx
          precios: data/precios_*.csv # every matching file is loaded into the same table
        sheet: Hoja1                  # optional: Excel sheet name; the first sheet otherwise

CSV delimiter (`,` `;` tab) and encoding (UTF-8 or Latin-1) are detected. A `;`
delimiter means Spanish-locale Excel: decimal comma and `.` thousands (1.234,5);
override with `delimiter` / `decimal`. Each run replaces the tables with the
current contents of the files.
"""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Any, ClassVar

from hsl_datacore.clients.config import SourceConfig
from hsl_datacore.secrets import SecretsProvider
from hsl_datacore.sources import (
    ConnectorConfig,
    DiscoveredColumn,
    DiscoveredTable,
    SourceError,
    normalize_name,
    quiet_dlt,
)

EXCEL_SUFFIXES = (".xlsx", ".xlsm", ".xls")


class FilesConfig(ConnectorConfig):
    files: dict[str, str]
    sheet: str | None = None
    delimiter: str | None = None  # CSV: detected if not set
    decimal: str | None = None    # CSV: "," when the delimiter is ";" (Spanish-locale Excel), "." otherwise


def logical_type(dtype: Any) -> str:
    import pandas as pd

    if pd.api.types.is_bool_dtype(dtype):
        return "boolean"
    if pd.api.types.is_integer_dtype(dtype):
        return "integer"
    if pd.api.types.is_float_dtype(dtype):
        return "number"
    if pd.api.types.is_datetime64_any_dtype(dtype):
        return "timestamp"
    return "string"


def _encoding(path: Path) -> str:
    try:
        path.read_bytes().decode("utf-8-sig")
        return "utf-8-sig"
    except UnicodeDecodeError:
        return "latin-1"


def _sniff_delimiter(path: Path, encoding: str) -> str:
    with path.open(encoding=encoding, newline="") as f:
        sample = f.read(64 * 1024)
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except csv.Error:
        return ","


class FilesSource:
    name: ClassVar[str] = "files"
    Config: ClassVar[type[ConnectorConfig]] = FilesConfig
    requires_secret: ClassVar[bool] = False

    def __init__(self, source: SourceConfig, client_dir: Path, secrets: SecretsProvider | None):
        self.source = source
        self.config: FilesConfig = FilesConfig.model_validate(source.model_extra or {})
        self.client_dir = Path(client_dir)

    def _paths(self, pattern: str) -> list[Path]:
        base = Path(pattern)
        if base.is_absolute():
            paths = sorted(Path(base.anchor).glob(str(base.relative_to(base.anchor))))
        else:
            paths = sorted(self.client_dir.glob(pattern))
        paths = [p for p in paths if p.is_file()]
        if not paths:
            raise SourceError(f"source '{self.source.name}': no files match '{pattern}'")
        return paths

    def _read(self, path: Path) -> Any:
        try:
            import pandas as pd
        except ImportError:
            raise SourceError("file sources need the ingest extra: pip install 'hsl-datacore[ingest]'") from None
        try:
            if path.suffix.lower() in EXCEL_SUFFIXES:
                return pd.read_excel(path, sheet_name=self.config.sheet or 0)
            if path.suffix.lower() in (".csv", ".txt", ".tsv"):
                encoding = _encoding(path)
                delimiter = self.config.delimiter or _sniff_delimiter(path, encoding)
                decimal = self.config.decimal or ("," if delimiter == ";" else ".")
                return pd.read_csv(
                    path,
                    sep=delimiter,
                    decimal=decimal,
                    thousands="." if decimal == "," else None,
                    encoding=encoding,
                )
        except (ValueError, OSError) as e:  # missing sheet, unreadable file, …
            raise SourceError(f"source '{self.source.name}': can't read {path.name}: {e}") from None
        raise SourceError(f"source '{self.source.name}': unsupported file type '{path.suffix}' ({path.name})")

    def _frames(self, pattern: str) -> list[Any]:
        return [self._read(p) for p in self._paths(pattern)]

    def discover(self) -> list[DiscoveredTable]:
        import pandas as pd

        tables = []
        for table, pattern in self.config.files.items():
            df = pd.concat(self._frames(pattern), ignore_index=True)
            columns = [
                DiscoveredColumn(
                    name=normalize_name(str(col)),
                    logical_type=logical_type(df[col].dtype),
                    physical_type=str(df[col].dtype),
                )
                for col in df.columns
            ]
            tables.append(DiscoveredTable(name=normalize_name(table), columns=columns, description=f"Loaded from {pattern}"))
        return tables

    def dlt_source(self) -> Any:
        quiet_dlt()
        import dlt

        def frames(pattern: str):
            yield from self._frames(pattern)

        return [
            dlt.resource(frames(pattern), name=normalize_name(table), write_disposition="replace")
            for table, pattern in self.config.files.items()
        ]
