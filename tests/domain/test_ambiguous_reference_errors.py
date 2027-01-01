"""A string reference whose name matches more than one registered element.

Each test builds classes that share a name in two modules, the way two modules
of one package would.
"""

import sys
import types

import pytest

from protean import Aggregate, Entity, Projection, Projector, ValueObject
from protean.domain.validation import _reference_text
from protean.exceptions import ConfigurationError, NotSupportedError
from protean.fields import field
from protean.fields.association import _HasMany, _HasOne, _Reference
from protean.utils import DomainObjects
from protean.utils.reflection import fields

AMBIGUOUS = "CONFIG_AMBIGUOUS_ELEMENT_NAME"


def _cls(
    name: str,
    module: str,
    base: type,
    options: dict | None = None,
    annotations: dict[str, object] | None = None,
    **attrs,
) -> type:
    namespace = {
        "__module__": module,
        "__qualname__": name,
        "__annotations__": annotations or {},
        **attrs,
    }
    return type(name, (base,), namespace, **(options or {}))


def _shop(test_domain, billing_ref: str = "Line", shipping_ref: str = "Line"):
    """Register two aggregates, each with its own entity named ``Line``."""
    invoice = test_domain.register(
        _cls("Invoice", "shop.billing", Aggregate, lines=_HasMany(billing_ref))
    )
    billing_line = test_domain.register(
        _cls(
            "Line",
            "shop.billing",
            Entity,
            {"part_of": invoice},
            annotations={"amount": str | None},
            amount=None,
        )
    )
    parcel = test_domain.register(
        _cls("Parcel", "shop.shipping", Aggregate, lines=_HasMany(shipping_ref))
    )
    shipping_line = test_domain.register(
        _cls(
            "Line",
            "shop.shipping",
            Entity,
            {"part_of": parcel},
            annotations={"weight": str | None},
            weight=None,
        )
    )
    return invoice, billing_line, parcel, shipping_line


def _two_geos(test_domain) -> None:
    test_domain.register(
        _cls("Geo", "geo.north", ValueObject, annotations={"lat": str | None}, lat=None)
    )
    test_domain.register(
        _cls("Geo", "geo.south", ValueObject, annotations={"lng": str | None}, lng=None)
    )


def test_has_many_naming_two_entities_raises_the_ambiguous_code(test_domain):
    _shop(test_domain)

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert exc.value.code == AMBIGUOUS
    assert exc.value.location == "DomainValidator.check_unresolved_references"
    message = str(exc.value)
    assert "`Invoice.lines` references `Line` via a child list" in message
    assert "`Parcel.lines` references `Line` via a child list" in message
    assert "`shop.billing.Line`, `shop.shipping.Line`" in message
    assert "Use the fully qualified name in the reference." in message
    assert "Unresolved" not in message


def test_fully_qualified_has_many_names_resolve(test_domain):
    invoice, billing_line, parcel, shipping_line = _shop(
        test_domain, "shop.billing.Line", "shop.shipping.Line"
    )

    test_domain.init(traverse=False)

    assert fields(invoice)["lines"].to_cls is billing_line
    assert fields(parcel)["lines"].to_cls is shipping_line


def test_one_entity_with_the_name_resolves(test_domain):
    invoice = test_domain.register(
        _cls("Invoice", "shop.billing", Aggregate, lines=_HasMany("Line"))
    )
    line = test_domain.register(
        _cls(
            "Line",
            "shop.billing",
            Entity,
            {"part_of": invoice},
            annotations={"amount": str | None},
            amount=None,
        )
    )

    test_domain.init(traverse=False)

    assert fields(invoice)["lines"].to_cls is line


def test_check_raises_the_error_init_raises(test_domain):
    _shop(test_domain)

    with pytest.raises(ConfigurationError) as checked:
        test_domain.check(traverse=False)
    with pytest.raises(ConfigurationError) as initialized:
        test_domain.init(traverse=False)

    assert checked.value.code == AMBIGUOUS
    # The second pass lists each reference once.
    assert str(checked.value) == str(initialized.value)
    assert str(initialized.value).count("`Invoice.lines` references") == 1


def test_value_object_name_on_a_value_object_raises_the_ambiguous_code(test_domain):
    test_domain.register(
        _cls("Address", "geo.places", ValueObject, annotations={"geo": "Geo"})
    )
    _two_geos(test_domain)

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert exc.value.code == AMBIGUOUS
    message = str(exc.value)
    assert "`Address.geo` has a type annotation that names undefined `Geo`" in message
    assert "`geo.north.Geo`, `geo.south.Geo`" in message
    assert "Import the class that the annotation names, or rename one class." in message
    assert "fully qualified name" not in message


def test_check_then_init_lists_an_ambiguous_value_object_name_once(test_domain):
    test_domain.register(
        _cls("Address", "geo.places", ValueObject, annotations={"geo": "Geo"})
    )
    _two_geos(test_domain)

    with pytest.raises(ConfigurationError) as checked:
        test_domain.check(traverse=False)
    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert checked.value.code == AMBIGUOUS
    assert str(exc.value).count("`Address.geo` has a type annotation") == 1


def test_value_object_name_found_in_the_defining_module_resolves_to_that_class(
    test_domain, monkeypatch
):
    north_geo = _cls(
        "Geo", "geo.north", ValueObject, annotations={"lat": str | None}, lat=None
    )
    module = types.ModuleType("geo.north")
    module.Geo = north_geo
    monkeypatch.setitem(sys.modules, "geo.north", module)
    address = test_domain.register(
        _cls("Address", "geo.north", ValueObject, annotations={"geo": "Geo"})
    )
    test_domain.register(north_geo)
    test_domain.register(
        _cls("Geo", "geo.south", ValueObject, annotations={"lng": str | None}, lng=None)
    )

    test_domain.init(traverse=False)

    assert address(geo=north_geo(lat="1")).geo == north_geo(lat="1")


def test_one_error_lists_each_ambiguous_name(test_domain):
    _shop(test_domain)
    test_domain.register(
        _cls("Store", "geo.places", Aggregate, annotations={"geo": "Geo"})
    )
    test_domain.register(
        _cls("Address", "geo.places", ValueObject, annotations={"geo": "Geo"})
    )
    _two_geos(test_domain)

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert exc.value.code == AMBIGUOUS
    message = str(exc.value)
    assert "`Invoice.lines` references `Line` via a child list" in message
    assert "`shop.billing.Line`, `shop.shipping.Line`" in message
    assert "`Store.geo` has a type annotation that names undefined `Geo`" in message
    assert "`Address.geo` has a type annotation that names undefined `Geo`" in message
    assert "`geo.north.Geo`, `geo.south.Geo`" in message


def test_value_object_field_on_an_aggregate_raises_the_ambiguous_code(test_domain):
    test_domain.register(
        _cls("Store", "geo.places", Aggregate, annotations={"geo": "Geo"})
    )
    _two_geos(test_domain)

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert exc.value.code == AMBIGUOUS
    message = str(exc.value)
    assert "`Store.geo` has a type annotation that names undefined `Geo`" in message
    assert "Import the class that the annotation names, or rename one class." in message


def test_value_object_list_on_an_aggregate_raises_the_ambiguous_code(test_domain):
    test_domain.register(
        _cls(
            "Route",
            "geo.places",
            Aggregate,
            annotations={"stops": "list[Geo]"},
        )
    )
    _two_geos(test_domain)

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert exc.value.code == AMBIGUOUS
    assert "`Route.stops` has a type annotation that names undefined `Geo`" in str(
        exc.value
    )


def test_part_of_naming_two_aggregates_raises_the_ambiguous_code(test_domain):
    for module in ("mod_a", "mod_b"):
        test_domain.register(
            _cls(
                "Dup",
                module,
                Aggregate,
                annotations={"id": str},
                id=field(identifier=True, max_length=255),
            )
        )
    test_domain.register(
        _cls(
            "Part",
            "mod_c",
            Entity,
            {"part_of": "Dup"},
            annotations={"label": str | None},
            label=None,
        )
    )

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert exc.value.code == AMBIGUOUS
    message = str(exc.value)
    assert "`Part` references `Dup` via part_of" in message
    assert "`mod_a.Dup`, `mod_b.Dup`" in message


@pytest.mark.parametrize(
    ("base", "options", "attrs", "reference"),
    [
        (
            Entity,
            {"part_of": "Dup"},
            {},
            "`Holder.dup` references `Dup` via a parent link",
        ),
        (
            Aggregate,
            {},
            {"items": _HasMany("Dup")},
            "`Holder.items` references `Dup` via a child list",
        ),
        (
            Aggregate,
            {},
            {"item": _HasOne("Dup")},
            "`Holder.item` references `Dup` via a child entity",
        ),
        (
            Aggregate,
            {},
            {"other": _Reference("Dup")},
            "`Holder.other` references `Dup` via a parent link",
        ),
    ],
    ids=["part_of", "child list", "child entity", "parent link"],
)
def test_a_name_shared_by_an_aggregate_and_an_entity_raises_the_ambiguous_code(
    test_domain, base, options, attrs, reference
):
    """``part_of`` itself takes the aggregate. The link it adds to the entity raises."""
    root = test_domain.register(_cls("Root", "mod_a", Aggregate))
    test_domain.register(_cls("Dup", "mod_a", Aggregate))
    test_domain.register(_cls("Dup", "mod_b", Entity, {"part_of": root}))
    test_domain.register(_cls("Holder", "mod_c", base, options, **attrs))

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert exc.value.code == AMBIGUOUS
    message = str(exc.value)
    assert reference in message
    assert "`mod_a.Dup`, `mod_b.Dup`" in message


def test_projector_for_naming_two_projections_raises_the_ambiguous_code(
    test_domain,
):
    owner = test_domain.register(
        _cls("Owner", "views", Aggregate, annotations={"label": str | None}, label=None)
    )
    for module in ("views.a", "views.b"):
        test_domain.register(
            _cls(
                "Board",
                module,
                Projection,
                annotations={"key": str},
                key=field(identifier=True, max_length=255),
            )
        )
    test_domain.register(
        _cls(
            "BoardProjector",
            "views",
            Projector,
            {"projector_for": "Board", "aggregates": [owner]},
        )
    )

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert exc.value.code == AMBIGUOUS
    assert "`BoardProjector` references `Board` via projector_for" in str(exc.value)


def test_ambiguous_references_raise_before_unresolved_ones(test_domain):
    _shop(test_domain)
    test_domain.register(
        _cls("Ledger", "shop.billing", Aggregate, entries=_HasMany("Entry"))
    )

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert exc.value.code == AMBIGUOUS
    assert "Entry" not in str(exc.value)


def test_unresolved_references_raise_once_the_names_are_qualified(test_domain):
    _shop(test_domain, "shop.billing.Line", "shop.shipping.Line")
    test_domain.register(
        _cls("Ledger", "shop.billing", Aggregate, entries=_HasMany("Entry"))
    )

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert exc.value.code is None
    assert str(exc.value) == (
        "{'element': 'Unresolved references in domain `Test`: "
        "`Ledger.entries` references `Entry` via a child list. Register the class that "
        "each reference names, or correct the name.'}"
    )


class TestFetchElementClsFromRegistry:
    def _register_dups(self, test_domain) -> list[type]:
        return [
            test_domain.register(
                _cls(
                    "Dup",
                    module,
                    Aggregate,
                    annotations={"id": str},
                    id=field(identifier=True, max_length=255),
                )
            )
            for module in ("mod_a", "mod_b")
        ]

    def test_an_ambiguous_name_raises_with_the_matches(self, test_domain):
        self._register_dups(test_domain)

        with pytest.raises(ConfigurationError) as exc:
            test_domain.fetch_element_cls_from_registry(
                "Dup", (DomainObjects.AGGREGATE,)
            )

        assert exc.value.code == AMBIGUOUS
        assert exc.value.extra_info == {"matches": ["mod_a.Dup", "mod_b.Dup"]}

    def test_a_fully_qualified_name_resolves(self, test_domain):
        first, _second = self._register_dups(test_domain)

        assert (
            test_domain.fetch_element_cls_from_registry(
                "mod_a.Dup", (DomainObjects.AGGREGATE,)
            )
            is first
        )


def test_reference_text_rejects_an_unknown_resolution_type():
    with pytest.raises(NotSupportedError):
        _reference_text("Line", "Bogus", None)
