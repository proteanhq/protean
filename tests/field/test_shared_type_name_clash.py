"""A name quoted in a ``type`` statement means one class in the statement's module and in the module that uses it."""

import importlib
import sys
from textwrap import dedent
from types import ModuleType

import pytest

from protean import Aggregate, Domain, Event, ValueObject
from protean.exceptions import ConfigurationError, IncorrectUsageError
from protean.utils.reflection import declared_fields

pytestmark = pytest.mark.no_test_domain

IMPORTS = """
from dataclasses import dataclass
from enum import Enum
from typing import Annotated, Any, Optional
from protean import (
    Aggregate, Command, Entity, Event, ProcessManager, Projection, Query, ValueObject
)
from protean.fields import FieldSpec, auto, computed, field
"""
PLACES = 'type Places = list["Address"]'
SHARED = "class Address(ValueObject):\n    street: str"
OTHER = "class Address(ValueObject):\n    line: str"
MOVED = "class Moved(Event, part_of=Voyage):\n    stops: Places"
MIXED = """
class Stops:
    stops: Places = field(description="x")

class Moved(Stops, Event, part_of=Voyage):
    pass
"""
FILES = "tests.field.clashing_names"
LAZY = "from __future__ import annotations\n"
FORMS = {
    "value object": "class Address(ValueObject):\n    line: str",
    "aggregate": "class Address(Aggregate):\n    line: str",
    "entity": "class Address(Entity):\n    line: str",
    "enum": "class Address(Enum):\n    HOME = 'home'",
    "dataclass": "@dataclass\nclass Address:\n    line: str",
}


@pytest.fixture
def modules(monkeypatch):
    """Return a function that runs source text as the module of the given name."""

    def write(name, *parts, lazy=False, **names):
        module = ModuleType(name)
        monkeypatch.setitem(sys.modules, name, module)
        vars(module).update(names, Voyage=Voyage)
        text = "\n".join([LAZY if lazy else "", IMPORTS, *map(dedent, parts)])
        # ``dont_inherit`` keeps the compiler flags of this file out of the module.
        exec(compile(text, name, "exec", dont_inherit=True), vars(module))
        return module

    return write


class Voyage(Aggregate):
    label: str


def domain_of(*classes):
    domain = Domain(name="Trips")
    for cls in (Voyage, *classes):
        domain.register(cls)
    return domain


@pytest.fixture
def initialize():
    """Return a function that registers classes in a new domain, initializes it and enters its context."""
    opened = []

    def run(*classes):
        domain = domain_of(*classes)
        opened.append((domain, domain.domain_context()))
        opened[-1][1].push()
        domain.init(traverse=False)
        return domain

    yield run
    for domain, context in reversed(opened):
        context.pop()
        domain.close()


def address_of(module):
    """Return a value object ``Address`` that belongs to the named module."""

    class Address(ValueObject):
        __module__ = module
        __qualname__ = "Address"
        street: str

    return Address


def with_part(base):
    """Return the bases and keywords of a class statement for the element ``base``."""
    return f"{base}, part_of=Voyage" if base in ("Command", "Event") else base


def assert_clash(
    exc, element="Moved", field="stops", names=("shop.Address", "trips.Address")
):
    message = str(exc.value)
    assert f"`{field}` of `{element}`" in message
    assert "quotes the name `Address`" in message
    assert f"means `{names[0]}` in the module of the statement" in message
    assert f"and `{names[1]}` for `{element}`" in message
    assert "Rename one of the two classes" in message
    assert "must import the class that the statement quotes" in message
    assert f"imports `{names[1]}`, it can instead import that class under" in message
    assert f"import `Address` from `{names[0].rpartition('.')[0]}`" in message


def test_two_files_that_bind_the_name_differently_raise():
    with pytest.raises(IncorrectUsageError) as exc:
        importlib.import_module(f"{FILES}.trips")

    assert_clash(exc, names=(f"{FILES}.shared.Address", f"{FILES}.trips.Address"))


class TestTheClassStatementRaises:
    @pytest.mark.parametrize("using", FORMS)
    @pytest.mark.parametrize("declaring", ["value object", "aggregate", "dataclass"])
    def test_for_each_kind_of_class(self, modules, declaring, using):
        shared = modules("shop", PLACES, FORMS[declaring])
        with pytest.raises(IncorrectUsageError) as exc:
            modules("trips", FORMS[using], MOVED, Places=shared.Places)
        assert_clash(exc)

    @pytest.mark.parametrize(
        ("statement", "annotation"),
        [
            ('type T = "Address"', "T"),
            ('type T = "Address"', "T | None"),
            ('type T = "Address"', "list[T]"),
            ('type T = "Address"', "set[T]"),
            ('type T = "Address"', "dict[str, T]"),
            ('type T = list["Address"]', "T | None"),
            ('type T = Optional["Address"]', "T"),
            ('type T = "list[Address]"', "T"),
            ('type T = "Address | None"', "T"),
            ('type T = Annotated[list["Address"], field(description="d")]', "T"),
            ('type Place = "Address"\ntype T = Place', "T"),
        ],
    )
    def test_for_each_form(self, modules, statement, annotation):
        shared = modules("shop", statement, SHARED)
        with pytest.raises(IncorrectUsageError) as exc:
            modules(
                "trips",
                OTHER,
                f"class Moved(Event, part_of=Voyage):\n    stops: {annotation}",
                T=shared.T,
            )
        assert_clash(exc)

    @pytest.mark.parametrize(
        "base",
        [
            "Aggregate",
            "Command",
            "Entity",
            "Event",
            "ProcessManager",
            "Projection",
            "Query",
            "ValueObject",
        ],
    )
    @pytest.mark.parametrize("call", ["", ' = field(description="x")'])
    def test_on_each_element(self, modules, base, call):
        shared = modules("shop", PLACES, SHARED)
        with pytest.raises(IncorrectUsageError) as exc:
            modules(
                "trips",
                OTHER,
                f"class Moved({with_part(base)}):\n    stops: Places{call}",
                Places=shared.Places,
            )
        assert_clash(exc)

    @pytest.mark.parametrize("clashing", ["mixin", "element"])
    def test_for_a_field_of_a_plain_mixin(self, modules, clashing):
        shared = modules("shop", PLACES, SHARED)
        mixin = modules(
            "mixins",
            OTHER if clashing == "mixin" else "",
            'class Stops:\n    stops: Places = field(description="x")',
            Places=shared.Places,
        )
        with pytest.raises(IncorrectUsageError) as exc:
            modules(
                "trips",
                OTHER if clashing == "element" else "",
                "class Moved(Stops, Event, part_of=Voyage):\n    pass",
                Stops=mixin.Stops,
            )
        place = "mixins" if clashing == "mixin" else "trips"
        assert_clash(exc, names=("shop.Address", f"{place}.Address"))

    def test_when_the_mixin_imports_the_class_of_the_statement(self, modules):
        shared = modules("shop", PLACES, SHARED)
        mixin = modules(
            "mixins",
            'class Stops:\n    stops: Places = field(description="x")',
            Places=shared.Places,
            Address=shared.Address,
        )
        with pytest.raises(IncorrectUsageError) as exc:
            modules(
                "trips",
                OTHER,
                "class Moved(Stops, Event, part_of=Voyage):\n    pass",
                Stops=mixin.Stops,
            )
        assert_clash(exc)

    def test_for_an_element_in_the_module_of_the_statement(self, modules):
        shared = modules("shop", PLACES, SHARED)
        mixin = modules(
            "mixins",
            OTHER,
            'class Stops:\n    stops: Places = field(description="x")',
            Places=shared.Places,
        )
        with pytest.raises(IncorrectUsageError) as exc:

            class Moved(mixin.Stops, Event, part_of=Voyage):
                __module__ = "shop"

        assert_clash(exc, names=("shop.Address", "mixins.Address"))

    def test_for_another_class_of_the_module_of_the_statement(self, modules):
        depot = "class Depot(ValueObject):\n    line: str"
        shared = modules("shop", PLACES, SHARED, depot)
        with pytest.raises(IncorrectUsageError) as exc:
            modules("trips", MOVED, Places=shared.Places, Address=shared.Depot)
        assert_clash(exc, names=("shop.Address", "shop.Depot"))

    def test_for_a_computed_method(self, modules):
        shared = modules("shop", PLACES, SHARED)
        method = """
        class Trip(Aggregate):
            label: str

            @computed
            def stops(self) -> Places:
                return []
        """
        with pytest.raises(IncorrectUsageError) as exc:
            modules("trips", OTHER, method, Places=shared.Places)
        assert_clash(exc, element="Trip")

    def test_for_a_class_in_the_class_body(self, modules):
        shared = modules("shop", PLACES, SHARED)
        body = """
        class Moved(Event, part_of=Voyage):
            class Address(ValueObject):
                line: str

            stops: Places
        """
        with pytest.raises(IncorrectUsageError) as exc:
            modules("trips", body, Places=shared.Places)
        assert_clash(exc, names=("shop.Address", "trips.Moved.Address"))

    @pytest.mark.parametrize("annotation", ["ClassVar[type]", "ClassVar"])
    @pytest.mark.parametrize("lazy", [False, True])
    def test_for_a_class_variable_of_the_class_body(self, modules, annotation, lazy):
        shared = modules("shop", PLACES, SHARED)
        third = modules("third", OTHER)
        body = f"""
        from typing import ClassVar

        class Moved(Event, part_of=Voyage):
            Address: {annotation} = Other
            stops: Places
        """
        with pytest.raises(IncorrectUsageError) as exc:
            modules("trips", body, lazy=lazy, Places=shared.Places, Other=third.Address)
        assert_clash(exc, names=("shop.Address", "third.Address"))

    @pytest.mark.parametrize("outer_in", ["middle", "trips"])
    def test_a_nested_statement_names_the_class_of_its_own_module(
        self, modules, outer_in
    ):
        other = modules("other", 'type Place = "Address"', SHARED)
        outer = "type Outer = other.Place"
        names = {"other": other}
        if outer_in == "middle":
            names["Outer"] = modules("middle", outer, other=other).Outer
            outer = ""
        with pytest.raises(IncorrectUsageError) as exc:
            modules(
                "trips",
                outer,
                OTHER,
                "class Moved(Event, part_of=Voyage):\n    stops: Outer",
                **names,
            )
        assert_clash(exc, names=("other.Address", "trips.Address"))

    def test_an_error_in_the_statement_itself_comes_first(self, modules):
        twice = (
            'type Places = Annotated[list["Address"], field(max_length=3), '
            'field(description="d")]'
        )
        shared = modules("shop", twice, "type Loop = Loop", SHARED)
        with pytest.raises(IncorrectUsageError, match=r"holds 2 `field\(\)` calls"):
            modules("trips", OTHER, MOVED, Places=shared.Places)
        with pytest.raises(IncorrectUsageError, match="built from itself"):
            modules("trips", OTHER, MOVED, Places=shared.Loop)


class TestInitRaises:
    @pytest.mark.parametrize("registered", ["none", "shop", "trips", "both"])
    @pytest.mark.parametrize("late", ["shop", "trips"])
    def test_for_a_class_bound_after_the_element(
        self, modules, initialize, late, registered
    ):
        shared = modules("shop", PLACES, "" if late == "shop" else SHARED)
        parts = [MOVED, OTHER] if late == "trips" else [OTHER, MOVED]
        trips = modules("trips", *parts, Places=shared.Places)
        if late == "shop":
            shared.Address = address_of("shop")
        found = {
            "none": [],
            "shop": [shared.Address],
            "trips": [trips.Address],
            "both": [shared.Address, trips.Address],
        }
        with pytest.raises(IncorrectUsageError) as exc:
            initialize(*found[registered], trips.Moved)
        assert_clash(exc)

    @pytest.mark.parametrize("call", ["", ' = field(description="x")'])
    @pytest.mark.parametrize("registered", ["none", "shop", "trips", "both"])
    def test_for_a_class_that_only_the_function_binds(
        self, modules, initialize, call, registered
    ):
        shared = modules("shop", PLACES, SHARED)
        function = f"""
        def declare():
            class Address(ValueObject):
                line: str

            class Moved(Event, part_of=Voyage):
                stops: Places{call}

            return Address, Moved
        """
        address, moved = modules("trips", function, Places=shared.Places).declare()
        found = {
            "none": [],
            "shop": [shared.Address],
            "trips": [address],
            "both": [shared.Address, address],
        }
        with pytest.raises(IncorrectUsageError) as exc:
            initialize(*found[registered], moved)
        assert_clash(exc, names=("shop.Address", "trips.declare.<locals>.Address"))

    @pytest.mark.parametrize("base", ["Event", "ValueObject", "Aggregate"])
    def test_for_a_statement_imported_after_the_element(
        self, modules, initialize, base
    ):
        modules("shop", PLACES, SHARED)
        trips = modules(
            "trips",
            OTHER,
            f"class Moved({with_part(base)}):\n    stops: Places",
            "from shop import Places",
            lazy=True,
        )
        with pytest.raises(IncorrectUsageError) as exc:
            initialize(trips.Moved)
        assert_clash(exc)

    def test_before_the_error_for_options_in_a_late_statement(
        self, modules, initialize
    ):
        modules(
            "shop",
            'type Places = Annotated[list["Address"], field(description="d")]',
            SHARED,
        )
        trips = modules("trips", OTHER, MOVED, "from shop import Places", lazy=True)
        with pytest.raises(IncorrectUsageError) as exc:
            initialize(trips.Moved)
        assert_clash(exc)

    @pytest.mark.parametrize("when", ["class late", "statement late", "in a function"])
    def test_for_a_computed_method(self, modules, initialize, when):
        shared = modules("shop", PLACES, SHARED)
        trip = (
            "class Trip(Aggregate):\n    label: str\n\n    @computed\n"
            "    def stops(self) -> Places:\n        return []"
        )
        if when == "class late":
            trips = modules("trips", trip, OTHER, Places=shared.Places)
        elif when == "statement late":
            trips = modules("trips", OTHER, trip, "from shop import Places", lazy=True)
        else:
            lines = f"{OTHER}\n{trip}\nreturn Trip".replace("\n", "\n    ")
            trips = modules(
                "trips",
                f"def declare():\n    {lines}\nTrip = declare()",
                Places=shared.Places,
            )
        name = "declare.<locals>.Address" if when == "in a function" else "Address"
        with pytest.raises(IncorrectUsageError) as exc:
            initialize(trips.Trip)
        assert_clash(exc, element="Trip", names=("shop.Address", f"trips.{name}"))

    @pytest.mark.parametrize("kind", ["value object", "aggregate", "entity"])
    @pytest.mark.parametrize("base", ["Event", "ValueObject", "Aggregate"])
    def test_for_a_registered_class_of_a_third_module(
        self, modules, initialize, base, kind
    ):
        shared = modules("shop", PLACES, SHARED)
        root = "class Root(Aggregate):\n    label: str"
        form = FORMS[kind].replace("(Entity)", "(Entity, part_of=Root)")
        third = modules("third", root, form)
        trips = modules(
            "trips",
            f"class Moved({with_part(base)}):\n    stops: Places",
            Places=shared.Places,
        )
        with pytest.raises(IncorrectUsageError) as exc:
            initialize(third.Root, third.Address, trips.Moved)
        assert_clash(exc, names=("shop.Address", "third.Address"))

    def test_for_a_computed_method_and_a_registered_class(self, modules, initialize):
        shared = modules("shop", PLACES, SHARED)
        third = modules("third", OTHER)
        trips = modules("trips", COMPUTED_TRIP, Places=shared.Places)
        with pytest.raises(IncorrectUsageError) as exc:
            initialize(third.Address, trips.Trip)
        assert_clash(exc, element="Trip", names=("shop.Address", "third.Address"))

    def test_for_an_inherited_field_that_still_quotes_the_name(
        self, modules, initialize
    ):
        shared = modules("shop", PLACES, SHARED)
        base = modules(
            "base",
            "class Base(Event, abstract=True):\n    stops: Places",
            Places=shared.Places,
        )
        trips = modules(
            "trips",
            OTHER,
            "class Moved(Base, part_of=Voyage):\n    pass",
            Base=base.Base,
        )
        with pytest.raises(IncorrectUsageError) as exc:
            initialize(trips.Moved)
        assert_clash(exc)

    def test_for_a_class_bound_after_a_subclass(self, modules, initialize):
        shared = modules("shop", PLACES, SHARED)
        base = modules(
            "base",
            "class Base(Event, abstract=True):\n    stops: Places",
            Places=shared.Places,
        )
        trips = modules(
            "trips",
            "class Moved(Base, part_of=Voyage):\n    pass",
            OTHER,
            Base=base.Base,
        )
        with pytest.raises(IncorrectUsageError) as exc:
            initialize(shared.Address, trips.Moved)
        assert_clash(exc)

    def test_for_an_abstract_class_between_the_field_and_the_element(
        self, modules, initialize
    ):
        shared = modules("shop", PLACES, SHARED)
        base = modules(
            "base",
            "class Base(Event, abstract=True):\n    stops: Places",
            Places=shared.Places,
        )
        middle = modules(
            "middle",
            OTHER,
            "class Middle(Base, abstract=True):\n    pass",
            Base=base.Base,
        )
        trips = modules(
            "trips",
            "class Moved(Middle, part_of=Voyage):\n    pass",
            Middle=middle.Middle,
        )
        with pytest.raises(IncorrectUsageError) as exc:
            initialize(shared.Address, trips.Moved)
        assert_clash(exc, names=("shop.Address", "middle.Address"))

    @pytest.mark.parametrize(
        ("statement", "annotation"),
        [
            ('type T = dict[str, "Address"]', "T"),
            (
                'type T = Annotated["Address", field(description="d")]',
                "dict[str, T]",
            ),
        ],
    )
    def test_for_an_abstract_class_that_gives_the_dict_value(
        self, modules, initialize, statement, annotation
    ):
        shared = modules("shop", statement, SHARED)
        base = modules(
            "base",
            f"class Base(Event, abstract=True):\n    stops: {annotation}",
            T=shared.T,
        )
        middle = modules(
            "middle",
            "class Middle(Base, abstract=True):\n    pass",
            Base=base.Base,
            Address=str,
        )
        trips = modules(
            "trips",
            "class Moved(Middle, part_of=Voyage):\n    pass",
            Middle=middle.Middle,
        )
        with pytest.raises(IncorrectUsageError) as exc:
            initialize(shared.Address, trips.Moved)
        assert_clash(exc, names=("shop.Address", "builtins.str"))

    def test_for_a_computed_method_of_a_mixin(self, modules, initialize):
        shared = modules("shop", PLACES, SHARED)
        mixin = modules("mixins", COMPUTED_MIXIN, Places=shared.Places)
        function = """
        def declare():
            class Address(ValueObject):
                line: str

            class Trip(Stops, Aggregate):
                label: str

            return Address, Trip
        """
        declared = modules("trips", function, Stops=mixin.Stops).declare()
        with pytest.raises(IncorrectUsageError) as exc:
            initialize(declared[1])
        assert_clash(
            exc,
            element="Trip",
            names=("shop.Address", "trips.declare.<locals>.Address"),
        )

    @pytest.mark.parametrize("base", ["Event", "Command"])
    def test_for_a_registered_event_or_command(self, modules, initialize, base):
        shared = modules("shop", PLACES, SHARED)
        third = modules("third", f"class Address({with_part(base)}):\n    line: str")
        trips = modules("trips", MOVED, Places=shared.Places)
        with pytest.raises(IncorrectUsageError) as exc:
            initialize(third.Address, trips.Moved)
        assert_clash(exc, names=("shop.Address", "third.Address"))

    def test_again_on_a_second_init(self, modules):
        shared = modules("shop", PLACES, SHARED)
        trips = modules("trips", MOVED, OTHER, Places=shared.Places)
        domain = domain_of(trips.Moved)
        try:
            for _ in range(2):
                with pytest.raises(IncorrectUsageError) as exc:
                    domain.init(traverse=False)
                assert_clash(exc)
        finally:
            domain.close()


COMPUTED_MIXIN = """
class Stops:
    @computed
    def stops(self) -> Places:
        return []
"""
COMPUTED_TRIP = """
class Trip(Aggregate):
    label: str

    @computed
    def stops(self) -> Places:
        return [ADDRESS(street="Main")]
"""


def item_type(cls, name="stops"):
    """Return the class of the items of a list field."""
    field = declared_fields(cls).get(name) or cls.__container_fields__[name]
    (item,) = field._python_type.__args__
    return item


class TestTheFieldTakesTheClassOfTheStatement:
    @pytest.mark.parametrize("registered", ["none", "shop", "third", "both"])
    @pytest.mark.parametrize("position", ["above", "below"])
    @pytest.mark.parametrize(
        "declare",
        [
            "class Moved(Event, part_of=Voyage):\n    stops: Places",
            "class Moved(Aggregate):\n    stops: Places",
            "class Moved(ValueObject):\n    stops: Places",
            'class Moved(Event, part_of=Voyage):\n    stops: Places = field(description="x")',
            'class Moved(ValueObject):\n    stops: Places = field(description="x")',
            MIXED,
            "class Moved(Event, part_of=Voyage):\n    stops: Rules",
            'class Moved(Event, part_of=Voyage):\n    label: str = "a"\n    stops: Places',
        ],
    )
    def test_when_the_using_module_imports_it(
        self, modules, initialize, declare, position, registered
    ):
        rules = 'type Rules = Annotated[list["Address"], field(description="d")]'
        shared = modules("shop", PLACES, rules, SHARED)
        third = modules("third", OTHER)
        imports = "from shop import Address\nfrom third import Address as TripAddress"
        parts = [imports, declare] if position == "above" else [declare, imports]
        trips = modules("trips", *parts, Places=shared.Places, Rules=shared.Rules)
        found = {
            "none": [],
            "shop": [shared.Address],
            "third": [third.Address],
            "both": [shared.Address, third.Address],
        }
        initialize(*found[registered], trips.Moved)

        assert item_type(trips.Moved) is shared.Address
        address = shared.Address(street="Main")
        assert trips.Moved(stops=[address]).stops == [address]

    @pytest.mark.parametrize("registered", ["none", "shop", "third", "both"])
    @pytest.mark.parametrize("position", ["above", "below"])
    def test_for_a_computed_method(self, modules, initialize, position, registered):
        shared = modules("shop", PLACES, SHARED)
        third = modules("third", OTHER)
        imports = "from shop import Address\nfrom third import Address as TripAddress"
        parts = [COMPUTED_TRIP, imports]
        if position == "above":
            parts.reverse()
        trips = modules("trips", *parts, Places=shared.Places, ADDRESS=shared.Address)
        found = {
            "none": [],
            "shop": [shared.Address],
            "third": [third.Address],
            "both": [shared.Address, third.Address],
        }
        initialize(*found[registered], trips.Trip)

        assert item_type(trips.Trip) is shared.Address
        assert trips.Trip(label="a").stops == [shared.Address(street="Main")]

    @pytest.mark.parametrize("call", ["", ' = field(description="x")'])
    def test_a_child_entity_gives_a_child_field(self, modules, initialize, call):
        shared = modules(
            "shop", PLACES, 'class Address(Entity, part_of="Moved"):\n    street: str'
        )
        third = modules("third", OTHER)
        trips = modules(
            "trips",
            f"class Moved(Aggregate):\n    stops: Places{call}",
            "from shop import Address",
            Places=shared.Places,
        )
        initialize(third.Address, shared.Address, trips.Moved)

        assert declared_fields(trips.Moved)["stops"].to_cls is shared.Address

    def test_an_aggregate_is_refused_by_name(self, modules, initialize):
        shared = modules("shop", PLACES, FORMS["aggregate"])
        third = modules("third", OTHER)
        trips = modules(
            "trips", MOVED, "from shop import Address", Places=shared.Places
        )
        with pytest.raises(IncorrectUsageError, match="names the aggregate `Address`"):
            initialize(third.Address, trips.Moved)

    def test_a_dataclass_is_refused(self, modules, initialize):
        shared = modules("shop", PLACES, FORMS["dataclass"])
        third = modules("third", OTHER)
        trips = modules(
            "trips", MOVED, "from shop import Address", Places=shared.Places
        )
        with pytest.raises(IncorrectUsageError, match="not a legal field type"):
            initialize(third.Address, trips.Moved)

    def test_when_the_statement_and_the_class_come_later(self, modules, initialize):
        shared = modules("shop", PLACES, SHARED)
        third = modules("third", OTHER)
        trips = modules("trips", MOVED, "from shop import Address, Places", lazy=True)
        initialize(third.Address, trips.Moved)

        assert item_type(trips.Moved) is shared.Address

    @pytest.mark.parametrize(
        "statements",
        [
            PLACES,
            'type Place = "Address"\ntype Places = list["Place"]',
            'type Stop = "Address"\ntype Place = "Stop"\ntype Places = list["Place"]',
            'type Place = "Address"\ntype Places = "list[Place]"',
        ],
    )
    def test_for_a_computed_method_with_later_statements(
        self, modules, initialize, statements
    ):
        shared = modules("shop", statements, SHARED)
        trips = modules("trips", COMPUTED_TRIP, "from shop import *", lazy=True)
        vars(trips)["ADDRESS"] = shared.Address
        initialize(trips.Trip)

        assert item_type(trips.Trip) is shared.Address
        assert trips.Trip(label="a").stops == [shared.Address(street="Main")]

    @pytest.mark.parametrize("value", ['"Places"', 'list["Places"]'])
    def test_a_later_statement_built_from_itself_is_refused(
        self, modules, initialize, value
    ):
        modules("shop", f"type Places = {value}")
        trips = modules("trips", COMPUTED_TRIP, "from shop import Places", lazy=True)
        with pytest.raises(
            ConfigurationError,
            match="`stops` uses a `type` statement that is built from itself",
        ):
            initialize(trips.Trip)

    @pytest.mark.parametrize("position", ["above", "below"])
    @pytest.mark.parametrize(
        "annotation", ['ClassVar["Address"]', 'list[ClassVar["Address"]]']
    )
    def test_a_computed_method_that_returns_a_class_variable_is_refused(
        self, modules, initialize, annotation, position
    ):
        trip = COMPUTED_TRIP.replace("Places", annotation)
        parts = [SHARED, trip] if position == "above" else [trip, SHARED]
        trips = modules("trips", "from typing import ClassVar", *parts)
        with pytest.raises(
            IncorrectUsageError, match="ClassVar.*does not evaluate to a type"
        ):
            initialize(trips.Trip)

    def test_only_when_every_other_name_resolves(self, modules, initialize):
        shared = modules("shop", 'type Places = dict[str, "Address | Depot"]', SHARED)
        third = modules("third", OTHER)
        trips = modules(
            "trips", MOVED, "from shop import Address", Places=shared.Places
        )
        with pytest.raises(ConfigurationError, match="Depot"):
            initialize(third.Address, trips.Moved)

        assert "Address | Depot" in str(trips.Moved.model_fields["stops"].annotation)

    def test_when_only_its_class_is_registered(self, modules, initialize):
        shared = modules("shop", PLACES, SHARED)
        trips = modules("trips", MOVED, Places=shared.Places)
        initialize(shared.Address, trips.Moved)

        assert item_type(trips.Moved) is shared.Address


class TestNoClash:
    def test_when_the_declaring_module_binds_no_class(self, modules, initialize):
        shared = modules("shop", PLACES)
        trips = modules("trips", OTHER, MOVED, Places=shared.Places)
        initialize(trips.Moved)

        assert item_type(trips.Moved) is trips.Address

    def test_when_the_declaring_module_binds_the_name_to_a_value(
        self, modules, initialize
    ):
        shared = modules("shop", PLACES, "Address = 5")
        trips = modules("trips", OTHER, MOVED, Places=shared.Places)
        initialize(trips.Moved)

        assert item_type(trips.Moved) is trips.Address

    def test_when_the_using_module_binds_the_name_to_a_value(self, modules):
        shared = modules("shop", PLACES, SHARED)
        with pytest.raises(IncorrectUsageError, match="not a legal field type"):
            modules("trips", "Address = 5", MOVED, Places=shared.Places)

    def test_in_the_module_of_the_statement(self, modules, initialize):
        function = """
        def declare():
            class Address(ValueObject):
                line: str

            class Moved(Event, part_of=Voyage):
                stops: Places

            return Address, Moved
        """
        shared = modules("shop", PLACES, SHARED, function)
        address, moved = shared.declare()
        initialize(moved)

        assert item_type(moved) is address

    def test_in_the_module_of_the_statement_with_a_mixin_from_another(
        self, modules, initialize
    ):
        function = """
        def declare(base):
            class Address(ValueObject):
                line: str

            class Moved(base, Event, part_of=Voyage):
                pass

            return Address, Moved
        """
        shared = modules("shop", PLACES, SHARED, function)
        mixins = modules(
            "mixins",
            'class Stops:\n    stops: Places = field(description="x")',
            Places=shared.Places,
        )
        address, moved = shared.declare(mixins.Stops)
        initialize(moved)

        assert item_type(moved) is address

    def test_for_the_fields_own_quoted_name(self, modules, initialize):
        shared = modules("shop", PLACES, SHARED)
        third = modules("third", OTHER)
        trips = modules(
            "trips",
            "class Moved(Event, part_of=Voyage):\n    stops: Places\n    own: list['Address']",
            "from shop import Address",
            Places=shared.Places,
        )
        initialize(third.Address, trips.Moved)

        assert item_type(trips.Moved) is shared.Address
        assert item_type(trips.Moved, "own") is third.Address

    def test_for_a_subclass_of_an_initialized_class(self, modules, initialize):
        shared = modules("shop", PLACES, SHARED)
        base = modules("base", MOVED, Places=shared.Places)
        domain = initialize(shared.Address, base.Moved)
        trips = modules(
            "trips",
            OTHER,
            "class Left(Moved, part_of=Voyage):\n    pass",
            Moved=base.Moved,
        )
        domain.register(trips.Left)
        domain.init(traverse=False)

        assert item_type(trips.Left) is shared.Address

    @pytest.mark.parametrize(
        "statement",
        [
            'type Places = dict[str, "Address"]',
            'type Places = "dict[str, Address]"',
            'type Places = dict[str, "Address"] | None',
        ],
    )
    def test_for_a_subclass_that_binds_the_name_to_the_dict_key_type(
        self, modules, initialize, statement
    ):
        shared = modules("shop", statement, SHARED)
        base = modules(
            "base",
            "from shop import Address, Places",
            "class Base(Event, abstract=True):\n    stops: Places",
        )
        trips = modules(
            "trips",
            "class Moved(Base, part_of=Voyage):\n    pass",
            Base=base.Base,
            Address=str,
        )
        initialize(shared.Address, trips.Moved)

        address = shared.Address(street="Main")
        assert trips.Moved(stops={"a": address}).stops == {"a": address}

    def test_for_a_field_that_replaces_an_inherited_one(self, modules, initialize):
        shared = modules("shop", PLACES, SHARED)
        base = modules("base", MOVED, Places=shared.Places)
        trips = modules(
            "trips",
            OTHER,
            "class Left(Moved, part_of=Voyage):\n    stops: list[Address]",
            Moved=base.Moved,
        )
        initialize(trips.Left)

        assert item_type(trips.Left) is trips.Address

    def test_for_a_statement_beside_a_field_spec(self, modules, initialize):
        shared = modules("shop", PLACES, SHARED)
        trips = modules(
            "trips",
            OTHER,
            "class Moved(Event, part_of=Voyage):\n    stops: Places = FieldSpec(str)",
            Places=shared.Places,
        )
        initialize(trips.Moved)

        assert declared_fields(trips.Moved)["stops"]._python_type == str | None

    def test_for_text_that_does_not_parse(self, modules):
        shared = modules("shop", 'type Places = list["Address["]', SHARED)
        with pytest.raises(SyntaxError, match="Forward reference must be an expres"):
            modules("trips", OTHER, MOVED, Places=shared.Places)

    def test_for_a_statement_in_a_class_body(self, modules, initialize):
        kit = """
        class Kit:
            class Address(ValueObject):
                line: str

            type Places = list["Address"]
        """
        shared = modules("shop", SHARED, kit)
        trips = modules(
            "trips", MOVED, Places=shared.Kit.Places, Address=shared.Kit.Address
        )
        initialize(trips.Moved)

        assert item_type(trips.Moved) is shared.Kit.Address

    def test_for_a_statement_in_a_function(self, modules, initialize):
        function = """
        def declare():
            class Address(ValueObject):
                line: str

            type Places = list["Address"]
            return Address, Places
        """
        address, places = modules("shop", SHARED, function).declare()
        trips = modules("trips", MOVED, Places=places, Address=address)
        initialize(trips.Moved)

        assert item_type(trips.Moved) is address


@pytest.mark.parametrize("imported", [False, True])
@pytest.mark.parametrize("base", ["Event", "ValueObject", "Aggregate"])
def test_two_registered_value_objects_stay_ambiguous(
    modules, initialize, base, imported
):
    shared = modules("shop", PLACES, SHARED)
    third = modules("third", OTHER)
    trips = modules(
        "trips",
        "from third import Address as TripAddress" if imported else "",
        f"class Moved({with_part(base)}):\n    stops: Places",
        Places=shared.Places,
    )
    with pytest.raises(ConfigurationError, match="more than one|ambiguous"):
        initialize(shared.Address, third.Address, trips.Moved)


def test_an_aggregate_of_the_same_name_leaves_two_value_objects_ambiguous(
    modules, initialize
):
    shared = modules("shop", PLACES, SHARED)
    third = modules("third", OTHER)
    fourth = modules("fourth", FORMS["aggregate"])
    trips = modules("trips", MOVED, Places=shared.Places)
    with pytest.raises(ConfigurationError, match="more than one|ambiguous"):
        initialize(shared.Address, third.Address, fourth.Address, trips.Moved)


def test_a_fact_event_and_a_copy_hold_the_class_of_the_statement(modules, initialize):
    shared = modules("shop", PLACES, SHARED)
    third = modules("third", OTHER)
    trips = modules(
        "trips",
        "class Moved(Aggregate, fact_events=True):\n    stops: Places",
        "from shop import Address",
        Places=shared.Places,
    )
    initialize(third.Address, trips.Moved)

    fact = trips.Moved._fact_event_cls
    assert item_type(fact) is shared.Address


def test_a_reloaded_module_gives_no_clash(modules, initialize):
    shared = importlib.import_module(f"{FILES}.shared")
    first = shared.Address
    importlib.reload(shared)
    assert shared.Address is not first
    trips = modules("trips", MOVED, Places=shared.Places, Address=first)
    initialize(trips.Moved)

    assert item_type(trips.Moved) is first
