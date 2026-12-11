"""A string reference whose name matches more than one registered element.

Each test builds classes that share a name in two modules, the way two modules
of one package would.
"""

import sys
import types

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.entity import BaseEntity
from protean.core.projection import BaseProjection
from protean.core.projector import BaseProjector
from protean.core.value_object import BaseValueObject
from protean.domain.validation import _reference_text
from protean.exceptions import ConfigurationError, NotSupportedError
from protean.fields import HasMany, Identifier, List, String, ValueObject
from protean.utils import DomainObjects
from protean.utils.reflection import fields

AMBIGUOUS = "CONFIG_AMBIGUOUS_ELEMENT_NAME"


def _cls(name: str, module: str, base: type, **attrs) -> type:
    return type(name, (base,), {"__module__": module, "__qualname__": name, **attrs})


def _shop(test_domain, billing_ref: str = "Line", shipping_ref: str = "Line"):
    """Register two aggregates, each with its own entity named ``Line``."""
    invoice = test_domain.register(
        _cls("Invoice", "shop.billing", BaseAggregate, lines=HasMany(billing_ref))
    )
    billing_line = test_domain.register(
        _cls("Line", "shop.billing", BaseEntity, amount=String()), part_of=invoice
    )
    parcel = test_domain.register(
        _cls("Parcel", "shop.shipping", BaseAggregate, lines=HasMany(shipping_ref))
    )
    shipping_line = test_domain.register(
        _cls("Line", "shop.shipping", BaseEntity, weight=String()), part_of=parcel
    )
    return invoice, billing_line, parcel, shipping_line


def _two_geos(test_domain) -> None:
    test_domain.register(_cls("Geo", "geo.north", BaseValueObject, lat=String()))
    test_domain.register(_cls("Geo", "geo.south", BaseValueObject, lng=String()))


def test_has_many_naming_two_entities_raises_the_ambiguous_code(test_domain):
    _shop(test_domain)

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert exc.value.code == AMBIGUOUS
    assert exc.value.location == "DomainValidator.check_unresolved_references"
    message = str(exc.value)
    assert "`Invoice.lines` references `Line` via HasMany" in message
    assert "`Parcel.lines` references `Line` via HasMany" in message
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
        _cls("Invoice", "shop.billing", BaseAggregate, lines=HasMany("Line"))
    )
    line = test_domain.register(
        _cls("Line", "shop.billing", BaseEntity, amount=String()), part_of=invoice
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
        _cls("Address", "geo.places", BaseValueObject, geo=ValueObject("Geo"))
    )
    _two_geos(test_domain)

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert exc.value.code == AMBIGUOUS
    message = str(exc.value)
    assert "`Address.geo` references `Geo` via ValueObject" in message
    assert "`geo.north.Geo`, `geo.south.Geo`" in message


def test_check_then_init_lists_an_ambiguous_value_object_name_once(test_domain):
    test_domain.register(
        _cls("Address", "geo.places", BaseValueObject, geo=ValueObject("Geo"))
    )
    _two_geos(test_domain)

    with pytest.raises(ConfigurationError) as checked:
        test_domain.check(traverse=False)
    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert checked.value.code == AMBIGUOUS
    assert str(exc.value).count("`Address.geo` references") == 1


def test_value_object_name_found_in_the_defining_module_is_still_ambiguous(
    test_domain, monkeypatch
):
    north_geo = _cls("Geo", "geo.north", BaseValueObject, lat=String())
    module = types.ModuleType("geo.north")
    module.Geo = north_geo
    monkeypatch.setitem(sys.modules, "geo.north", module)
    test_domain.register(
        _cls("Address", "geo.north", BaseValueObject, geo=ValueObject("Geo"))
    )
    test_domain.register(north_geo)
    test_domain.register(_cls("Geo", "geo.south", BaseValueObject, lng=String()))

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert exc.value.code == AMBIGUOUS
    message = str(exc.value)
    assert "`Address.geo` references `Geo` via ValueObject" in message
    assert "`geo.north.Geo`, `geo.south.Geo`" in message


def test_one_error_lists_each_ambiguous_name(test_domain):
    _shop(test_domain)
    test_domain.register(
        _cls("Store", "geo.places", BaseAggregate, geo=ValueObject("Geo"))
    )
    test_domain.register(
        _cls("Address", "geo.places", BaseValueObject, geo=ValueObject("Geo"))
    )
    _two_geos(test_domain)

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert exc.value.code == AMBIGUOUS
    message = str(exc.value)
    assert "`Invoice.lines` references `Line` via HasMany" in message
    assert "`shop.billing.Line`, `shop.shipping.Line`" in message
    assert "`Store.geo` references `Geo` via ValueObject" in message
    assert "`Address.geo` references `Geo` via ValueObject" in message
    assert "`geo.north.Geo`, `geo.south.Geo`" in message


def test_value_object_field_on_an_aggregate_raises_the_ambiguous_code(test_domain):
    test_domain.register(
        _cls("Store", "geo.places", BaseAggregate, geo=ValueObject("Geo"))
    )
    _two_geos(test_domain)

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert exc.value.code == AMBIGUOUS
    assert "`Store.geo` references `Geo` via ValueObject" in str(exc.value)


def test_value_object_list_on_an_aggregate_raises_the_ambiguous_code(test_domain):
    test_domain.register(
        _cls(
            "Route",
            "geo.places",
            BaseAggregate,
            stops=List(content_type=ValueObject("Geo")),
        )
    )
    _two_geos(test_domain)

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert exc.value.code == AMBIGUOUS
    assert "`Route.stops` references `Geo` via ValueObject" in str(exc.value)


def test_part_of_naming_two_aggregates_raises_the_ambiguous_code(test_domain):
    for module in ("mod_a", "mod_b"):
        test_domain.register(
            _cls("Dup", module, BaseAggregate, id=Identifier(identifier=True))
        )
    test_domain.register(
        _cls("Part", "mod_c", BaseEntity, label=String()), part_of="Dup"
    )

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert exc.value.code == AMBIGUOUS
    message = str(exc.value)
    assert "`Part` references `Dup` via part_of" in message
    assert "`mod_a.Dup`, `mod_b.Dup`" in message


def test_projector_for_naming_two_projections_raises_the_ambiguous_code(
    test_domain,
):
    owner = test_domain.register(_cls("Owner", "views", BaseAggregate, label=String()))
    for module in ("views.a", "views.b"):
        test_domain.register(
            _cls("Board", module, BaseProjection, key=Identifier(identifier=True))
        )
    test_domain.register(
        _cls("BoardProjector", "views", BaseProjector),
        projector_for="Board",
        aggregates=[owner],
    )

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert exc.value.code == AMBIGUOUS
    assert "`BoardProjector` references `Board` via projector_for" in str(exc.value)


def test_ambiguous_references_raise_before_unresolved_ones(test_domain):
    _shop(test_domain)
    test_domain.register(
        _cls("Ledger", "shop.billing", BaseAggregate, entries=HasMany("Entry"))
    )

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert exc.value.code == AMBIGUOUS
    assert "Entry" not in str(exc.value)


def test_unresolved_references_raise_once_the_names_are_qualified(test_domain):
    _shop(test_domain, "shop.billing.Line", "shop.shipping.Line")
    test_domain.register(
        _cls("Ledger", "shop.billing", BaseAggregate, entries=HasMany("Entry"))
    )

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert exc.value.code is None
    assert str(exc.value) == (
        "{'element': 'Unresolved references in domain `Test`: "
        "`Ledger.entries` references `Entry` via HasMany'}"
    )


class TestFetchElementClsFromRegistry:
    def _register_dups(self, test_domain) -> list[type]:
        return [
            test_domain.register(
                _cls("Dup", module, BaseAggregate, id=Identifier(identifier=True))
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
