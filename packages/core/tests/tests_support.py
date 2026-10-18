from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
CONTRACTS_DIR = BASE_DIR / "examples" / "contracts"


def dsn(scheme: str, user: str, password: str, rest: str) -> str:
    """A fake connection URL, assembled at runtime so secret scanners don't report test fixtures as leaked credentials."""
    return f"{scheme}://{user}:{password}@{rest}"
