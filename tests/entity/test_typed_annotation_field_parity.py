"""Each annotated field kind gives its field class, its attributes and its IR entry."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

import pytest

from protean import Aggregate, Domain, Entity
from protean.fields import field
from protean.ir.builder import IRBuilder
from protean.utils import fqn
from protean.utils.reflection import attributes, declared_fields


@pytest.fixture(scope="module")
def shop() -> tuple[Domain, dict[str, type]]:
    domain = Domain(name="Shop")

    class Cart(Aggregate, domain=domain):
        s: str | None = None
        n: int | None = None
        f: float | None = None
        b: bool | None = None
        dd: date | None = None
        dt: datetime | None = None
        dec: Decimal | None = None
        tags: list[str] = field(default_factory=list)
        extra: dict[str, Any] | list[Any] = field(default_factory=dict)
        entries: list["Entry"] = field(default_factory=list)
        note: "Note | None" = None

    class Entry(Entity, domain=domain, part_of=Cart):
        sku: str
        parts: list["Part"] = field(default_factory=list)

    class Note(Entity, domain=domain, part_of=Cart):
        text: str | None = None

    class Part(Entity, domain=domain, part_of=Entry):
        code: str | None = None

    domain.init(traverse=False)
    return domain, {"Cart": Cart, "Entry": Entry, "Note": Note, "Part": Part}


CART_COLUMNS = {"s", "n", "f", "b", "dd", "dt", "dec", "tags", "extra", "id"}


@pytest.mark.no_test_domain
@pytest.mark.parametrize(
    ("element", "associations"),
    [
        ("Cart", {"entries": "_HasMany", "note": "_HasOne"}),
        ("Entry", {"parts": "_HasMany", "cart": "_Reference"}),
        ("Note", {"cart": "_Reference"}),
        ("Part", {"entry": "_Reference"}),
    ],
)
def test_declared_fields_have_their_classes(shop, element, associations) -> None:
    declared = {
        name: type(field_obj).__name__
        for name, field_obj in declared_fields(shop[1][element]).items()
        if not name.startswith("_")
    }

    assert {k: v for k, v in declared.items() if v != "ResolvedField"} == associations


@pytest.mark.no_test_domain
@pytest.mark.parametrize(
    ("element", "expected"),
    [
        ("Cart", CART_COLUMNS),
        ("Entry", {"sku", "id", "cart_id"}),
        ("Note", {"text", "id", "cart_id"}),
        ("Part", {"code", "id", "entry_id"}),
    ],
)
def test_attributes_hold_the_link_and_no_association(shop, element, expected) -> None:
    assert {
        name for name in attributes(shop[1][element]) if not name.startswith("_")
    } == expected


@pytest.mark.no_test_domain
def test_the_ir_records_each_kind(shop) -> None:
    domain, classes = shop
    cluster = IRBuilder(domain).build()["clusters"][fqn(classes["Cart"])]

    fields = cluster["aggregate"]["fields"]
    assert {
        name: (entry["kind"], entry["type"], entry.get("content_type"))
        for name, entry in fields.items()
        if "type" in entry
    } == {
        "s": ("standard", "String", None),
        "n": ("standard", "Integer", None),
        "f": ("standard", "Float", None),
        "b": ("standard", "Boolean", None),
        "dd": ("standard", "Date", None),
        "dt": ("standard", "DateTime", None),
        "dec": ("standard", "Decimal", None),
        "tags": ("standard", "List", "String"),
        "extra": ("standard", "Dict", "Any"),
        "id": ("auto", "String", None),
    }
    assert fields["entries"] == {"kind": "has_many", "target": fqn(classes["Entry"])}
    assert fields["note"] == {
        "kind": "has_one",
        "nullable": True,
        "target": fqn(classes["Note"]),
    }
    assert cluster["entities"][fqn(classes["Entry"])]["fields"]["cart"] == {
        "auto_generated": True,
        "kind": "reference",
        "linked_attribute": "id",
        "links": {"cart_id": "cart_id"},
        "target": fqn(classes["Cart"]),
    }
