"""Runs inside a project that ``protean new`` generates, under its own ``conftest.py``."""

from datetime import timedelta
from pathlib import Path

import scaffolded.example
from scaffolded.domain import scaffolded as domain
from scaffolded.example.aggregate import Example
from scaffolded.example.commands import CreateExample

_EXAMPLE = "scaffolded.example.aggregate.Example"
_EXAMPLE_ID = "scaffolded.example.identity.ExampleId"


def test_the_shared_type_identifies_the_example() -> None:
    assert domain.to_ir()["shared_types"][_EXAMPLE_ID]["targets"] == [_EXAMPLE]


def test_each_element_declares_the_shared_type() -> None:
    ir = domain.to_ir()
    cluster = ir["clusters"][_EXAMPLE]
    event = cluster["events"]["scaffolded.example.events.ExampleCreated"]
    summary = ir["projections"]["scaffolded.example.projection.ExampleSummary"]

    assert [
        element["fields"]["example_id"]["shared_type"]
        for element in (cluster["aggregate"], event, summary["projection"])
    ] == [_EXAMPLE_ID] * 3


def test_the_command_returns_the_stored_identity() -> None:
    example_id = domain.process(CreateExample(name="Widget"), asynchronous=False)

    assert domain.repository_for(Example).get(example_id).example_id == example_id


def test_the_modules_declare_the_roles_and_the_key_length() -> None:
    folder = Path(scaffolded.example.__file__).parent
    aggregate = (folder / "aggregate.py").read_text(encoding="utf-8").splitlines()
    projection = (folder / "projection.py").read_text(encoding="utf-8").splitlines()

    assert "    example_id: ExampleId = auto(identifier=True)" in aggregate
    assert '    created_at: datetime = timestamp(on="create")' in aggregate
    assert (
        "    example_id: ExampleId = field(identifier=True, max_length=36)"
        in projection
    )


def test_the_creation_time_carries_the_utc_offset() -> None:
    example = Example.create(name="Widget")

    assert example.created_at.utcoffset() == timedelta(0)
    assert example._events[0].created_at == example.created_at
