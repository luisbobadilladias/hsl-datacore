# src/hsl_datacore/sources/naming.py
"""
dlt naming convention for ingested tables and columns: dlt's snake_case, but
accents are stripped first instead of dropping the letter ('Código' → 'codigo',
not 'c_digo') — Spanish column names are the norm in Paraguayan ERPs.

Selected in `ingest` via dlt's `schema.naming` config (this module's path).
"""
import unicodedata

from dlt.common.normalizers.naming.snake_case import NamingConvention as SnakeCaseNamingConvention


def strip_accents(identifier: str) -> str:
    return unicodedata.normalize("NFKD", identifier).encode("ascii", "ignore").decode()


class NamingConvention(SnakeCaseNamingConvention):
    def normalize_identifier(self, identifier: str) -> str:
        return super().normalize_identifier(strip_accents(identifier))
