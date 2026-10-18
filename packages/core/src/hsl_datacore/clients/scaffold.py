# src/hsl_datacore/clients/scaffold.py
"""
`hsl-datacore new-client`: scaffold a client repo.

A client repo holds only that client's config and contracts. It installs a
pinned hsl-datacore version from the platform repo (or a fork of it), so the
platform never contains client-specific files.
"""
import os
from importlib.metadata import version
from pathlib import Path, PurePosixPath

from hsl_datacore.artifacts import Artifact
from hsl_datacore.clients.config import CLIENT_API_VERSION, CLIENT_FILE

# Where client repos install the platform from. Forks override it with
# --platform-source or the HSL_DATACORE_SOURCE environment variable.
DEFAULT_PLATFORM_SOURCE = "git+https://github.com/luisbobadilladias/hsl-datacore.git"
PLATFORM_SOURCE_ENV = "HSL_DATACORE_SOURCE"


def platform_source() -> str:
    return os.environ.get(PLATFORM_SOURCE_ENV, DEFAULT_PLATFORM_SOURCE)


def _client_yml(client_id: str, name: str, profile: str, timezone: str) -> str:
    return f"""\
apiVersion: {CLIENT_API_VERSION}
kind: Client
id: {client_id}
name: "{name}"
profile: {profile}                # small | managed
timezone: {timezone}

# contracts: contracts           # directory with this client's ODCS contracts

# Secret names below (warehouse, sources) are resolved here — values never live in this repo.
# doppler: one Doppler project per client; run with a service token in $DOPPLER_TOKEN.
# env: environment variables (erp_dsn → $ERP_DSN), e.g. under `doppler run -- …`.
secrets:
  provider: doppler
  # project: {client_id}      # default: client id
  config: prd

warehouse:
  secret: warehouse_dsn       # postgresql://user:password@host:5432/dbname

# Applied to every contract that doesn't set the setting in its customProperties
defaults:
  dbtSchema: analytics
  schedule: "0 5 * * *"

# Data sources. Credentials are referenced by secret name and resolved by the
# secrets manager — never put passwords or connection strings here.
# Add them with `hsl-datacore add-source`, which also drafts a contract per table.
sources: []
#  - name: erp
#    type: postgres               # postgres | mysql | mssql | sqlite | files | google_sheets
#    secret: erp_dsn              # postgresql://readonly:password@host:5432/erp
#    tables: [ventas, clientes]   # optional; every table otherwise

# Where `hsl-datacore run` reports (failures by default; when: always for every run)
notifications: []
#  - type: email
#    secret: smtp_url             # smtp://user:password@smtp.example.com:587 (smtps:// for port 465)
#    to: [operaciones@example.com]
"""

# When the small bundle's scheduler runs `hsl-datacore run` (cron, in this timezone)
# schedule: "0 5 * * *"

# BI: `hsl-datacore bi` (and every run) creates the dashboards of the enabled packages
# bi:
#   adminEmail: you@example.com     # Metabase admin; password in metabase_admin_password
#   domain: bi.example.com          # optional: HTTPS through Caddy (`hsl-datacore bundle`)


def _requirements(source: str, platform_version: str) -> str:
    return f"""\
# Pinned hsl-datacore platform version for this client. Upgrade deliberately.
# SQL Server sources: add the mssql extra (hsl-datacore[ingest,dbt,mssql]).
hsl-datacore[ingest,dbt] @ {source}@v{platform_version}#subdirectory=packages/core
"""


def _readme(name: str) -> str:
    return f"""\
# {name} — data platform config

Client repo for [hsl-datacore](https://github.com/luisbobadilladias/hsl-datacore): this client's
config (`{CLIENT_FILE}`) and ODCS v3.1.0 contracts (`contracts/`). No data and no secrets live here.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

hsl-datacore add-source . postgres --name erp   # add a source + draft a contract per table
hsl-datacore validate .                 # client.yml + every contract
hsl-datacore ingest .                   # load every source into the warehouse (raw_<source>)
hsl-datacore run .                      # ingest → dbt build → run log → notifications (what cron runs)
hsl-datacore generate . --dry-run       # what would be generated
hsl-datacore generate . --full-project  # dbt + Airflow files → ./generated_project
hsl-datacore docs .                     # data dictionary + personal-data inventory → ./generated_docs
```
"""


GITIGNORE = """\
.venv/
.env
generated_project/
generated_docs/
.hsl/
__pycache__/
"""


def build_client_scaffold(
    client_id: str,
    name: str,
    profile: str = "small",
    timezone: str = "America/Asuncion",
    source: str | None = None,
    platform_version: str | None = None,
) -> list[Artifact]:
    source = source or platform_source()
    platform_version = platform_version or version("hsl-datacore")
    return [
        Artifact(PurePosixPath(CLIENT_FILE), _client_yml(client_id, name, profile, timezone), "client config"),
        Artifact(PurePosixPath("contracts", ".gitkeep"), "", "contracts/"),
        Artifact(PurePosixPath("requirements.txt"), _requirements(source, platform_version), "platform pin"),
        Artifact(PurePosixPath("README.md"), _readme(name), "README"),
        Artifact(PurePosixPath(".gitignore"), GITIGNORE, ".gitignore"),
    ]


def is_empty_dir(path: Path) -> bool:
    return not path.exists() or (path.is_dir() and not any(path.iterdir()))
