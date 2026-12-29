"""``protean upgrade`` keeps a stored name that a field of unsettled type can hold."""

import tracemalloc
from pathlib import Path

import pytest

from protean.upgrade_rewrite.field_form import project_links
from protean.upgrade_rewrite.scope import load_project
from protean.upgrade_rewrite.stored_places import StoredPlaces
from tests.support.upgrade_cases import modules, run, write

TREES = Path(__file__).parents[1] / "support" / "upgrade_trees"
SQLITE = "[databases.default]\nprovider = 'sqlite'\ndatabase_uri = 'sqlite:///x.db'\n"
STORED_NOTHING = "Remove `referenced_as`. The option stored nothing on this field."


def _reason(expression: str, name: str) -> str:
    return (
        f"Left unchanged: a field takes its type from `{expression}`, which can be "
        f"`{name}`, and the source does not settle it. "
    )


class TestOneModule:
    @pytest.fixture(scope="class")
    @classmethod
    def result(cls, tmp_path_factory):
        text = (TREES / "model_left" / "held_types.py").read_text()
        return run(tmp_path_factory.mktemp("held"), {"shop.py": text}, SQLITE)

    @pytest.mark.parametrize(
        ("line", "expression", "name"),
        [
            ("city = ", "Home", "Address"),
            ("amount = ", "PRICES['list']", "Price"),
            ("grams = ", "weigh()", "Weight"),
            ("metres = ", "ValueObject(**OPTIONS)", "Height"),
            ("shade = ", "Kinds.colour", "Colour"),
            ("digits = ", "Call", "Phone"),
            ("corners = ", "kinds().kind", "Shape"),
            ("width = ", "Embedded(Size)", "Size"),
        ],
    )
    def test_the_value_object_keeps_its_stored_name(
        self, result, line, expression, name
    ):
        assert result.exit_code == 1
        assert result.left(line).startswith(_reason(expression, name))
        assert result.at(line)["OLD_REFERENCED_AS"].startswith(
            _reason(expression, name)
        )

    def test_a_value_object_that_no_field_reaches_loses_the_option(self, result):
        assert result.at("free = ")["OLD_REFERENCED_AS"].startswith(STORED_NOTHING)

    def test_a_field_of_known_type_still_moves(self, result):
        assert result.has('name = sa.Column("full_name")')


class TestSeveralModules:
    @pytest.fixture(scope="class")
    @classmethod
    def result(cls, tmp_path_factory):
        files = modules(TREES / "model_held")
        return run(tmp_path_factory.mktemp("held"), files, SQLITE)

    @pytest.mark.parametrize(
        ("line", "expression", "name"),
        [
            ("city = ", "Residence", "Address"),
            ("amount = ", "kinds.Cost", "Price"),
            ("grams = ", "Load", "Weight"),
        ],
    )
    def test_the_walk_follows_each_import(self, result, line, expression, name):
        found = result.at(line, "shop/addresses.py")["OLD_REFERENCED_AS"]

        assert found.startswith(_reason(expression, name))

    def test_an_alias_that_no_field_names_reaches_nothing(self, result):
        found = result.at("free = ", "shop/addresses.py")["OLD_REFERENCED_AS"]

        assert found.startswith(STORED_NOTHING)


def _planning_memory(root: Path, fields: int) -> int:
    """Return the peak bytes of the search for ``Address`` with ``fields`` unsettled fields."""
    names = 150
    aliases = [f"Name{n} = Name{n + 1}" for n in range(names)]
    module = [
        "from protean import Aggregate, ValueObject",
        "class Address(ValueObject):\n    city: str",
        f"Name{names} = Address",
        *reversed(aliases),
        "class Customer(Aggregate):",
        *(f"    field{n}: Name{n}" for n in range(fields)),
    ]
    write(root, {"shop.py": "\n".join(module)}, SQLITE)
    project = load_project(root)
    places = StoredPlaces(project_links(project))
    address = next(
        each for each in places.classes.all_classes() if each.name == "Address"
    )
    places.embedded_names(address)
    tracemalloc.start()
    try:
        reason = places.of(address, "city")
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert isinstance(reason, str)
    assert "which can be `Address`" in reason
    return peak


def test_memory_does_not_grow_with_each_unsettled_field(tmp_path):
    """A set of reached names per field took gigabytes on a large project (#2567)."""
    few = _planning_memory(tmp_path / "few", 5)
    many = _planning_memory(tmp_path / "many", 60)

    assert many < 3 * few
