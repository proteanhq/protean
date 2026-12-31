"""A link to an element whose database model renames the identifier."""

import pytest

from protean import Aggregate, DatabaseModel, Entity
from protean.fields import field
from protean.fields.association import _Reference


class Basket(Aggregate):
    code: str = field(identifier=True, max_length=20)
    lines: list["Line"] = field(via="basket_code", default_factory=list)


class BasketModel(DatabaseModel, part_of=Basket, database_type="memory"):
    code = "ref"


class Line(Entity, part_of=Basket):
    sku: str | None = field(max_length=20, default=None)


class Note(Aggregate):
    text: str | None = field(max_length=50, default=None)
    basket = _Reference(Basket)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element in (Basket, BasketModel, Line, Note):
        test_domain.register(element)
    test_domain.init(traverse=False)


def test_the_link_takes_the_identifier_of_the_object_it_is_set_to():
    note = Note(text="fragile")
    note.basket = Basket(code="b1")

    assert note.basket_code == "b1"


def test_a_loaded_child_links_to_the_parent_that_loaded_it(test_domain):
    repo = test_domain.repository_for(Basket)
    repo.add(Basket(code="b1", lines=[Line(sku="pen")]))

    basket = repo.get("b1")

    (line,) = basket.lines
    assert line.basket_code == "b1"
    assert line.basket is basket
