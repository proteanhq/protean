"""``protean upgrade`` reports each Pydantic ``@computed_field`` and leaves it in place."""

import json
from pathlib import Path
from textwrap import dedent

import pytest

from tests.support.upgrade_roles import upgrade

ELEMENTS = dedent(
    """\
    import pydantic
    from pydantic import BaseModel, computed_field

    from protean import Aggregate, Domain, Event, ValueObject

    domain = Domain()


    class Priced:
        @computed_field
        @property
        def mixed_in(self) -> int:
            return 1


    @domain.aggregate
    class Order(Priced, Aggregate):
        price: int

        @computed_field
        @property
        def total(self) -> int:
            return self.price

        @pydantic.computed_field(alias="n")
        @property
        def untyped(self):
            return 1

        @property
        def plain(self) -> int:
            return 2


    @domain.event(part_of=Order)
    class OrderPlaced(Event):
        price: int

        @computed_field
        @property
        def doubled(self) -> int:
            return self.price * 2


    class Settings(BaseModel):
        @computed_field
        @property
        def url(self) -> str:
            return ""
    """
)


@pytest.fixture
def module(tmp_path: Path) -> Path:
    path = tmp_path / "shop.py"
    path.write_text(ELEMENTS)
    return path


def _reported(path: Path) -> dict[str, dict]:
    """Return the ``@computed_field`` findings of ``--check``, by the line of the method."""
    result = upgrade("--check", "--format", "json", path)
    assert result.exit_code == 1, result.output
    lines = path.read_text().splitlines()
    return {
        lines[int(found["element"].rsplit(":", 1)[1]) - 1].strip(): found
        for found in json.loads(result.output)
        if found["code"] == "OLD_COMPUTED_FIELD"
    }


def test_each_element_and_mixin_method_is_reported_at_its_line(module):
    found = _reported(module)

    assert set(found) == {
        "def mixed_in(self) -> int:",
        "def total(self) -> int:",
        "def untyped(self):",
        "def doubled(self) -> int:",
    }
    assert {Path(each["element"]).name.split(":")[0] for each in found.values()} == {
        "shop.py"
    }


def test_the_fix_names_computed_and_asks_for_a_missing_return_type(module):
    found = _reported(module)
    total = found["def total(self) -> int:"]["remediation"]
    untyped = found["def untyped(self):"]["remediation"]

    assert "`@computed` from `protean.fields`" in total
    assert "Annotate the type" not in total
    assert "Annotate the type the method returns." in untyped


def test_the_fix_for_an_event_names_property(module):
    fix = _reported(module)["def doubled(self) -> int:"]["remediation"]

    assert "`@property` alone" in fix
    assert "@computed`" not in fix


def test_an_async_method_is_reported_with_a_fix_that_loads(tmp_path):
    path = tmp_path / "shop.py"
    path.write_text(
        ELEMENTS.replace("def total(self)", "async def total(self)").replace(
            "def doubled(self)", "async def doubled(self)"
        )
    )

    found = _reported(path)
    fix = found["async def total(self) -> int:"]["remediation"]

    assert "`@computed` takes no `async def`" in fix
    assert "plain `def`" in fix
    assert (
        "`@property` alone" in found["async def doubled(self) -> int:"]["remediation"]
    )


def test_the_write_run_leaves_the_methods_and_lists_them(module):
    result = upgrade(module)

    assert result.exit_code == 1, result.output
    assert module.read_text().count("@computed_field\n") == ELEMENTS.count(
        "@computed_field\n"
    )
    assert "from pydantic import BaseModel, computed_field" in module.read_text()
    assert result.output.count("OLD_COMPUTED_FIELD Left unchanged:") == 4


def test_a_method_named_computed_field_from_another_module_is_silent(tmp_path):
    path = tmp_path / "shop.py"
    path.write_text(
        ELEMENTS.replace(
            "from pydantic import BaseModel, computed_field",
            "from pydantic import BaseModel\nfrom helpers import computed_field",
        )
    )

    assert set(_reported(path)) == {"def untyped(self):"}
