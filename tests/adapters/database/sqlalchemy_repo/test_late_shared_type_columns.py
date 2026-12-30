"""A field whose shared type is declared after its class gets the column of its base type on SQLite."""

import sys
from datetime import UTC, datetime, time
from decimal import Decimal

import pytest

from protean import Aggregate, ValueObject
from protean.domain import Domain
from tests.field.late_shared_types import add_class, build_module
from tests.shared import provider_adapter

pytestmark = [pytest.mark.sqlite, pytest.mark.no_test_domain]

FIELDS = {
    "opens": ("Opens | None", None),
    "price": ("Price | None", None),
    "moment": ("Moment | None", None),
    "count": ("Count | None", None),
    "flag": ("Flag | None", None),
    "shade": ("Shade | None", None),
}

VALUES = {
    "opens": time(9, 30),
    "price": Decimal("1.50"),
    "moment": datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC),
    "count": 7,
    "flag": True,
}


def add_plain(module):
    add_class(module, "Slot", Aggregate, FIELDS)


def add_embedding(module):
    # ``Window`` has a late name, so it rebuilds first and ``Slot`` rebuilds with it.
    add_class(module, "Window", ValueObject, {"starts": ("PlainTime | None", None)})
    add_class(module, "Slot", Aggregate, {**FIELDS, "window": ("Window | None", None)})


def add_value_object(module):
    add_class(module, "Held", ValueObject, FIELDS)
    add_class(module, "Slot", Aggregate, {"held": ("Held | None", None)})


CLASSES = {
    "plain": add_plain,
    "embedding": add_embedding,
    "value object": add_value_object,
}


@pytest.fixture
def open_domain(tmp_path):
    domains = []

    def build(form, *, late):
        name = "late_columns" if late else "early_columns"
        module = build_module(name, CLASSES[form], late=late)
        domain = Domain(name="Slots", root_path=str(tmp_path))
        domain.config["databases"]["default"] = {
            "provider": "sqlite",
            "database_uri": f"sqlite:///{tmp_path / name}.db",
        }
        domain.register(module.Slot)
        domain.init(traverse=False)
        domains.append(domain)
        return domain, module

    yield build

    for domain in domains:
        domain.close()
    for name in ("late_columns", "early_columns"):
        sys.modules.pop(name, None)


def _column_types(domain, module):
    with domain.domain_context():
        table = domain.repository_for(module.Slot)._dao.database_model_cls.__table__
        return {column.name: repr(column.type) for column in table.columns}


@pytest.mark.parametrize("form", CLASSES)
def test_each_column_has_the_type_an_early_shared_type_gives(open_domain, form):
    late = _column_types(*open_domain(form, late=True))
    early = _column_types(*open_domain(form, late=False))

    prefix = "held_" if form == "value object" else ""
    assert late == early
    assert late[f"{prefix}opens"] == "Time()"
    assert late[f"{prefix}moment"].startswith("UTCDateTime")
    assert late[f"{prefix}price"].startswith("_DecimalText")
    assert late[f"{prefix}count"] == "Integer()"


@pytest.mark.parametrize("form", CLASSES)
def test_a_saved_value_reads_back_equal(open_domain, form):
    domain, module = open_domain(form, late=True)
    values = {**VALUES, "shade": module.Color.RED}
    held = {"held": module.Held(**values)} if form == "value object" else values

    with domain.domain_context():
        repository = domain.repository_for(module.Slot)
        _ = repository._dao
        provider = provider_adapter(domain, "default")
        provider._metadata.create_all(provider._engine)
        slot = module.Slot(**held)
        repository.add(slot)
        found = repository.get(slot.id)

        source = found.held if form == "value object" else found
        assert {name: getattr(source, name) for name in values} == values
