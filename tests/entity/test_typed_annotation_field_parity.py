"""The typed-annotation style declares the same fields as the assignment style.

Every field kind is declared twice, once as ``name = Field(...)`` and once as
``name: <type> = Field(...)``. Both domains must report the same field
classes, the same attributes, and the same IR.
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

import pytest

from protean import Aggregate, Domain, Entity, ValueObject
from protean.fields import (
    Boolean,
    Date,
    DateTime,
    Dict,
    Float,
    HasMany,
    HasOne,
    Identifier,
    Integer,
    List,
    Reference,
    String,
    Text,
)
from protean.fields import Decimal as DecimalField
from protean.fields import ValueObject as ValueObjectField
from protean.ir.builder import IRBuilder
from protean.utils.reflection import attributes, declared_fields


def _build_domain(typed: bool) -> tuple[Domain, dict[str, type]]:
    """Build the same model in one of the two styles.

    Both branches create classes with the same names and qualified names, so
    the IR of the two domains can be compared directly.
    """
    domain = Domain(name="Parity")

    class Money(ValueObject):
        amount: int = Integer(required=True)
        currency: str | None = String(max_length=3)

    domain.register(Money)

    if typed:

        class Cart(Aggregate):
            s: str | None = String()
            t: str | None = Text()
            i: str | None = Identifier()
            n: int | None = Integer()
            f: float | None = Float()
            b: bool | None = Boolean()
            dd: date | None = Date()
            dt: datetime | None = DateTime()
            dec: Decimal | None = DecimalField()
            tags: list[str] = List(content_type=String())
            prices: list[Money] = List(content_type=ValueObjectField(Money))
            extra: dict[str, Any] = Dict()
            total: Money | None = ValueObjectField(Money)
            entries: list["Entry"] = HasMany("Entry")
            note: "Note | None" = HasOne("Note")

        domain.register(Cart)

        class Entry(Entity, part_of=Cart):
            sku: str = String(required=True)
            parts: list["Part"] = HasMany("Part")
            cart: "Cart | None" = Reference("Cart")

        domain.register(Entry)

    else:

        class Cart(Aggregate):  # type: ignore[no-redef]
            s = String()
            t = Text()
            i = Identifier()
            n = Integer()
            f = Float()
            b = Boolean()
            dd = Date()
            dt = DateTime()
            dec = DecimalField()
            tags = List(content_type=String())
            prices = List(content_type=ValueObjectField(Money))
            extra = Dict()
            total = ValueObjectField(Money)
            entries = HasMany("Entry")
            note = HasOne("Note")

        domain.register(Cart)

        class Entry(Entity, part_of=Cart):  # type: ignore[no-redef]
            sku = String(required=True)
            parts = HasMany("Part")
            cart = Reference("Cart")

        domain.register(Entry)

    class Note(Entity, part_of=Cart):
        text: str | None = String()

    domain.register(Note)

    class Part(Entity, part_of=Entry):
        code: str | None = String()

    domain.register(Part)

    domain.init(traverse=False)
    return domain, {"Cart": Cart, "Entry": Entry, "Note": Note, "Part": Part}


@pytest.fixture(scope="module")
def assigned() -> tuple[Domain, dict[str, type]]:
    return _build_domain(typed=False)


@pytest.fixture(scope="module")
def typed() -> tuple[Domain, dict[str, type]]:
    return _build_domain(typed=True)


@pytest.mark.no_test_domain
@pytest.mark.parametrize("element", ["Cart", "Entry", "Note", "Part"])
def test_declared_fields_have_the_same_classes(assigned, typed, element) -> None:
    assigned_fields = declared_fields(assigned[1][element])
    typed_fields = declared_fields(typed[1][element])

    assert len(assigned_fields) > 0
    # Compared as mappings: the auto-injected ``id`` lands at a different
    # position in the two styles, which is unrelated to the field classes.
    assert {name: type(f).__name__ for name, f in typed_fields.items()} == {
        name: type(f).__name__ for name, f in assigned_fields.items()
    }


@pytest.mark.no_test_domain
@pytest.mark.parametrize("element", ["Cart", "Entry", "Note", "Part"])
def test_attributes_match(assigned, typed, element) -> None:
    assert sorted(attributes(typed[1][element])) == sorted(
        attributes(assigned[1][element])
    )


@pytest.mark.no_test_domain
def test_value_object_and_reference_flatten_the_same_way(typed) -> None:
    assert {"total_amount", "total_currency"} <= set(attributes(typed[1]["Cart"]))
    assert "cart_id" in attributes(typed[1]["Entry"])


@pytest.mark.no_test_domain
def test_ir_matches(assigned, typed) -> None:
    assigned_ir = IRBuilder(assigned[0]).build()
    typed_ir = IRBuilder(typed[0]).build()

    assert assigned_ir["clusters"]
    assert typed_ir["clusters"] == assigned_ir["clusters"]
