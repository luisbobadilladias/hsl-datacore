# src/hsl_datacore/registry.py
"""
Generator plugin registry.

Generators are discovered through the `hsl_datacore.generators` entry-point
group, so a new target is added by registering a class in a package's
pyproject.toml — the CLI and API never import generators directly:

    [project.entry-points."hsl_datacore.generators"]
    dbt = "hsl_datacore.generators.dbt:DbtGenerator"
"""
from dataclasses import dataclass
from importlib.metadata import entry_points
from typing import Protocol, runtime_checkable

from hsl_datacore.artifacts import Artifact
from hsl_datacore.contracts.models import Contract

GENERATORS_GROUP = "hsl_datacore.generators"


@dataclass(frozen=True)
class GenerateContext:
    full_project: bool = False  # also emit project scaffolding (dbt_project.yml, profiles.yml, …)


@runtime_checkable
class Generator(Protocol):
    name: str

    def generate(self, contract: Contract, ctx: GenerateContext) -> list[Artifact]: ...


def _discover() -> dict[str, type]:
    return {ep.name: ep.load() for ep in entry_points(group=GENERATORS_GROUP)}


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
) -> list[Artifact]:
    """All artifacts the selected generators produce for one contract."""
    ctx = GenerateContext(full_project=full_project)
    artifacts: list[Artifact] = []
    for generator in load_generators(generators):
        artifacts.extend(generator.generate(contract, ctx))
    return artifacts
