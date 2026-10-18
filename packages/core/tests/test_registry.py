from pathlib import Path, PurePosixPath

import pytest

from hsl_datacore import registry
from hsl_datacore.artifacts import AIRFLOW_DAG, DBT_MODEL_SQL, Artifact
from hsl_datacore.contracts.loader import load_contract
from hsl_datacore.registry import (
    GenerateContext,
    Generator,
    available_generators,
    build_artifacts,
    load_generators,
)

BASE_DIR = Path(__file__).resolve().parents[1]


def _load(filename: str):
    return load_contract(BASE_DIR / "examples" / "contracts" / filename)


class FakeGenerator:
    name = "fake"

    def generate(self, contract, ctx: GenerateContext) -> list[Artifact]:
        suffix = "-full" if ctx.full_project else ""
        return [Artifact(PurePosixPath("fake", f"{contract.dataset_name}{suffix}.txt"), "hi", "fake")]


class NotAGenerator:
    pass


@pytest.fixture
def with_fake(monkeypatch):
    real = registry._discover()
    monkeypatch.setattr(registry, "_discover", lambda: {**real, "fake": FakeGenerator})


def test_builtin_generators_registered_via_entry_points():
    assert {"dbt", "airflow"} <= set(available_generators())


def test_builtin_generators_implement_protocol():
    for generator in load_generators():
        assert isinstance(generator, Generator)


def test_load_generators_sorted_and_filtered():
    assert [g.name for g in load_generators()][:2] == ["airflow", "dbt"]
    assert [g.name for g in load_generators(["dbt"])] == ["dbt"]


def test_unknown_generator_raises():
    with pytest.raises(ValueError, match="Unknown generator"):
        load_generators(["nope"])


def test_build_artifacts_respects_selection():
    types = {a.artifact_type for a in build_artifacts(_load("customers_orders.yml"), generators=["dbt"])}
    assert DBT_MODEL_SQL in types
    assert AIRFLOW_DAG not in types


def test_new_plugin_needs_no_core_changes(with_fake):
    artifacts = build_artifacts(_load("customers_orders.yml"), full_project=True)
    assert PurePosixPath("fake/customers_orders-full.txt") in {a.path for a in artifacts}


def test_plugin_must_implement_protocol(monkeypatch):
    monkeypatch.setattr(registry, "_discover", lambda: {"bad": NotAGenerator})
    with pytest.raises(TypeError, match="Generator protocol"):
        load_generators()
