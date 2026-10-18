# src/hsl_datacore/registry.py
"""
Plugin registry.

Plugins are classes discovered through entry-point groups, so a new generator,
warehouse, secrets provider, or source connector is added by registering it in a package's
pyproject.toml — the CLI and API never import plugins directly:

    [project.entry-points."hsl_datacore.generators"]
    dbt = "hsl_datacore.generators.dbt:DbtGenerator"

Groups: hsl_datacore.generators, hsl_datacore.warehouses, hsl_datacore.secrets, hsl_datacore.sources,
hsl_datacore.notifiers, hsl_datacore.serving,
hsl_datacore.model_packages (modules: data directories, not classes)
"""
from dataclasses import dataclass
from importlib.metadata import entry_points
from typing import Protocol, runtime_checkable

from hsl_datacore.artifacts import Artifact
from hsl_datacore.clients.config import ClientConfig
from hsl_datacore.contracts.models import Contract

GENERATORS_GROUP = "hsl_datacore.generators"
WAREHOUSES_GROUP = "hsl_datacore.warehouses"
SECRETS_GROUP = "hsl_datacore.secrets"
SOURCES_GROUP = "hsl_datacore.sources"
MODEL_PACKAGES_GROUP = "hsl_datacore.model_packages"
NOTIFIERS_GROUP = "hsl_datacore.notifiers"
SERVING_GROUP = "hsl_datacore.serving"


def discover_plugins(group: str) -> dict[str, type]:
    return {ep.name: ep.load() for ep in entry_points(group=group)}


def plugin_class(group: str, name: str) -> type:
    """The plugin class registered as `name` in `group`; ValueError listing the alternatives if unknown."""
    discovered = discover_plugins(group)
    if name not in discovered:
        kind = group.rsplit(".", 1)[-1]
        raise ValueError(f"Unknown {kind} plugin '{name}'. Available: {', '.join(sorted(discovered)) or 'none'}")
    return discovered[name]


@dataclass(frozen=True)
class GenerateContext:
    full_project: bool = False  # also emit project scaffolding (dbt_project.yml, profiles.yml, …)
    client: ClientConfig | None = None  # set when generating inside a client directory


@runtime_checkable
class Generator(Protocol):
    """
    A generator turns each contract into artifacts. It may also define
    `generate_client(client, contracts, ctx) -> list[Artifact]` for artifacts that
    depend on the whole client (e.g. dbt models for its model packages).
    """
    name: str

    def generate(self, contract: Contract, ctx: GenerateContext) -> list[Artifact]: ...


def _discover() -> dict[str, type]:
    return discover_plugins(GENERATORS_GROUP)


def available_generators() -> list[str]:
    return sorted(_discover())


def load_generators(names: list[str] | None = None) -> list[Generator]:
    """
    Instantiate generator plugins, sorted by name.

    Args:
        names: only load these generators; all registered ones when None or empty.
    """
    discovered = _discover()
    selected = sorted(names) if names else sorted(discovered)

    unknown = [n for n in selected if n not in discovered]
    if unknown:
        raise ValueError(
            f"Unknown generator(s): {', '.join(unknown)}. Available: {', '.join(sorted(discovered)) or 'none'}"
        )

    generators = []
    for name in selected:
        generator = discovered[name]()
        if not isinstance(generator, Generator):
            raise TypeError(f"Generator plugin '{name}' does not implement the Generator protocol")
        generators.append(generator)
    return generators


def build_artifacts(
    contract: Contract,
    full_project: bool = False,
    generators: list[str] | None = None,
    client: ClientConfig | None = None,
) -> list[Artifact]:
    """All artifacts the selected generators produce for one contract."""
    ctx = GenerateContext(full_project=full_project, client=client)
    artifacts: list[Artifact] = []
    for generator in load_generators(generators):
        artifacts.extend(generator.generate(contract, ctx))
    return artifacts


def build_client_artifacts(
    client: ClientConfig,
    contracts: list[Contract],
    full_project: bool = False,
    generators: list[str] | None = None,
) -> list[Artifact]:
    """Client-level artifacts (model packages, …) from generators that define `generate_client`."""
    ctx = GenerateContext(full_project=full_project, client=client)
    artifacts: list[Artifact] = []
    for generator in load_generators(generators):
        generate_client = getattr(generator, "generate_client", None)
        if generate_client is not None:
            artifacts.extend(generate_client(client, contracts, ctx))
    return artifacts
