"""Print `KEY=value` lines for a client's warehouse connection (CI only — writes to $GITHUB_ENV)."""
import sys

from hsl_datacore.clients.config import load_client_config
from hsl_datacore.secrets import secrets_for
from hsl_datacore.warehouses import warehouse_for

client = load_client_config(sys.argv[1])
for key, value in warehouse_for(client).connection_env(client, secrets_for(client)).items():
    print(f"{key}={value}")
