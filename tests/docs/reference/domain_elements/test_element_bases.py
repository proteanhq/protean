import re
import types
from pathlib import Path
from typing import ClassVar

import pytest

import protean
from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Entity,
    Event,
    ProcessManager,
    Projection,
    Projector,
    Query,
    Subscriber,
    Upcaster,
    ValueObject,
    invariant,
)
from protean.exceptions import (
    ConfigurationError,
    IncorrectUsageError,
    ValidationError,
)
from protean.fields import field
from protean.ir.builder import IRBuilder
from protean.utils.class_form import CLASS_DOMAIN, public_options
from protean.utils.container import Options
from tests.docs.support import load_example

PAGE = (
    Path(__file__).parents[4] / "docs/reference/domain-elements/element-bases.md"
).read_text()
# The page wraps its prose, so tests compare text with whitespace collapsed.
FLAT_PAGE = " ".join(PAGE.split())
ERRORS_SECTION = " ".join(
    PAGE.split("## Errors at class creation", 1)[1].split("\n---", 1)[0].split()
)

pytestmark = pytest.mark.no_test_domain


def test_the_options_example_sets_limit_and_fact_events():
    example = load_example("reference/domain-elements/element-bases/001/domain.py")

    assert example.User.meta_.limit == 50
    assert example.User.meta_.fact_events is True


def test_options_left_out_keep_their_defaults():
    example = load_example("reference/domain-elements/element-bases/001/domain.py")

    assert example.User.meta_.abstract is False
    assert example.User.meta_.database == "default"
    assert example.User.meta_.schema_name == "user"
    assert example.User.meta_.suppress_checks == ()


def _codes_for(domain, element_name):
    ir = IRBuilder(domain).build()
    return {
        diagnostic["code"]
        for diagnostic in ir["diagnostics"]
        if diagnostic["element"].endswith(f".{element_name}")
    }


def test_suppress_checks_silences_the_named_code_on_that_element():
    example = load_example("reference/domain-elements/element-bases/002/domain.py")

    class Invoice(Aggregate): ...

    example.domain.register(Invoice)

    example.domain.init()

    assert example.Order.meta_.suppress_checks == ("AGGREGATE_NO_INVARIANTS",)
    # The same empty aggregate without the option still gets the diagnostic.
    assert "AGGREGATE_NO_INVARIANTS" in _codes_for(example.domain, "Invoice")
    order_codes = _codes_for(example.domain, "Order")
    assert "AGGREGATE_NO_INVARIANTS" not in order_codes
    # Only the named code is silenced.
    assert "AGGREGATE_WITHOUT_COMMAND_HANDLER" in order_codes


def test_both_version_forms_give_version_two():
    example = load_example("reference/domain-elements/element-bases/003/domain.py")

    assert example.OrderPlaced.meta_.part_of is example.Order
    assert example.OrderPlaced.__version__ == 2
    assert example.OrderShipped.__version__ == 2
    assert example.OrderPlaced.__type__ == "Ordering.OrderPlaced.v2"
    assert example.OrderShipped.__type__ == "Ordering.OrderShipped.v2"


def test_declaring_the_version_both_ways_is_rejected():
    example = load_example("reference/domain-elements/element-bases/003/domain.py")

    with pytest.raises(IncorrectUsageError) as exc:

        class OrderCancelled(Event, part_of=example.Order, version=2):
            __version__ = 2
            order_id: str | None = None

        example.domain.register(OrderCancelled)

    assert "declares its version twice" in str(exc.value)


def test_the_entity_joins_the_domain_as_part_of_user():
    example = load_example("reference/domain-elements/element-bases/004/domain.py")

    entities = [record.cls for record in example.domain.registry.entities.values()]
    assert entities == [example.Address]
    assert example.Address.meta_.part_of is example.User


def _keyword_table():
    rows = re.findall(r"^\| \[`(\w+)`\]\(#[\w-]+\) \| (.+) \|$", PAGE, re.MULTILINE)
    return {base: re.findall(r"`(\w+)`", keywords) for base, keywords in rows}


def _exported_bases():
    return {
        name
        for name in protean.__all__
        if isinstance(getattr(protean, name), type)
        and hasattr(getattr(protean, name), "element_type")
    }


def test_the_table_lists_the_class_keywords_of_every_base():
    table = _keyword_table()
    universal = {"abstract", "deprecated", "domain", "suppress_checks"}

    assert _exported_bases()
    assert set(table) == _exported_bases()
    for base, keywords in table.items():
        expected = set(public_options(getattr(protean, base))) - universal
        assert set(keywords) == expected, base


def test_every_base_takes_suppress_checks_except_upcaster():
    assert (
        "Every base takes `domain`, `abstract` and `deprecated`. Every base "
        "except `Upcaster` takes `suppress_checks`."
    ) in FLAT_PAGE
    table = _keyword_table()
    assert table
    for base in table:
        options = set(public_options(getattr(protean, base)))
        assert ("suppress_checks" in options) is (base != "Upcaster"), base


def test_every_base_in_the_table_has_a_section():
    for base in _keyword_table():
        assert f"### `{base}` {{ #" in PAGE, base


@pytest.mark.parametrize(
    "bullet, base, keywords, message",
    [
        ("a keyword its kind does not take", Aggregate, {"limt": 5}, "did you mean"),
        (
            "an option the framework sets, such as `aggregate_cluster`",
            Aggregate,
            {"aggregate_cluster": None},
            "are set by the framework",
        ),
        (
            "`schema_name` on an `Aggregate`, `Entity` or `Projection`",
            Aggregate,
            {"schema_name": "orders"},
            "`schema_name` is now set on",
        ),
        (
            "`schema_name` on an `Aggregate`, `Entity` or `Projection`",
            Entity,
            {"schema_name": "orders"},
            "`schema_name` is now set on",
        ),
        (
            "`schema_name` on an `Aggregate`, `Entity` or `Projection`",
            Projection,
            {"schema_name": "orders"},
            "`schema_name` is now set on",
        ),
        (
            "a Pydantic setting, such as `frozen` or `extra`",
            Aggregate,
            {"frozen": True},
            "is a Pydantic setting",
        ),
        (
            "a Pydantic setting, such as `frozen` or `extra`",
            Aggregate,
            {"extra": "forbid"},
            "is a Pydantic setting",
        ),
        (
            "an `abstract` value that is not `True` or `False`",
            Aggregate,
            {"abstract": "yes"},
            "takes `True` or `False`",
        ),
        (
            "a `domain` value that is not a `Domain` object",
            Aggregate,
            {"domain": "Ordering"},
            "takes a `Domain` object",
        ),
    ],
)
def test_a_wrong_class_keyword_raises_configuration_error(
    bullet, base, keywords, message
):
    assert f"- {bullet}" in ERRORS_SECTION
    with pytest.raises(ConfigurationError) as exc:
        type("Order", (base,), {}, **keywords)

    assert message in str(exc.value)


def test_stream_category_on_a_command_handler_raises():
    assert "or `stream_category` on a `CommandHandler`" in ERRORS_SECTION
    with pytest.raises(ConfigurationError) as exc:

        class OrderCommandHandler(CommandHandler, stream_category="orders"):
            pass

    assert "are set by the framework" in str(exc.value)


def test_meta_in_the_class_body_raises():
    assert (
        "- a `meta_` attribute in the class body that is not an `Options` "
        "object, or that comes with class keywords."
    ) in ERRORS_SECTION
    with pytest.raises(ConfigurationError) as exc:

        class Order(Aggregate):
            meta_ = None

    assert "sets `meta_` in its class body" in str(exc.value)


def test_an_options_meta_with_class_keywords_raises():
    with pytest.raises(ConfigurationError) as exc:

        class Order(Aggregate, limit=5):
            meta_ = Options()

    assert "sets `meta_` in its class body" in str(exc.value)


def test_an_inner_meta_class_raises():
    assert "- an inner `class Meta:`." in ERRORS_SECTION
    with pytest.raises(ConfigurationError) as exc:

        class Order(Aggregate):
            class Meta:
                abstract = True

    assert "declares an inner `class Meta:`" in str(exc.value)


def test_two_domains_on_one_class_raise():
    assert "- two sources give the class different domains." in ERRORS_SECTION
    ordering, billing = Domain(name="Ordering"), Domain(name="Billing")
    try:

        class Order(Aggregate, domain=ordering):
            pass

        with pytest.raises(IncorrectUsageError) as exc:

            class Address(ValueObject, part_of=Order, domain=billing):
                pass

        assert "An element belongs to one domain" in str(exc.value)
    finally:
        ordering.close()
        billing.close()


def test_a_subclass_with_no_class_keywords_raises_when_it_gets_a_domain():
    assert (
        "- a subclass with no class keywords other than `domain` gets a domain"
    ) in ERRORS_SECTION
    ordering = Domain(name="Ordering")
    try:

        class Order(Aggregate, domain=ordering):
            pass

        class OrderPlaced(Event, part_of=Order):
            pass

        with pytest.raises(IncorrectUsageError) as exc:

            class OrderPlacedV2(OrderPlaced):
                pass

        assert "Restate `part_of`" in str(exc.value)
    finally:
        ordering.close()


def test_a_subclass_with_only_domain_still_raises():
    ordering = Domain(name="Ordering")
    try:

        class Order(Aggregate, domain=ordering):
            pass

        class OrderPlaced(Event, part_of=Order):
            pass

        with pytest.raises(IncorrectUsageError) as exc:

            class OrderPlacedV2(OrderPlaced, domain=ordering):
                pass

        assert "Restate `part_of`" in str(exc.value)
    finally:
        ordering.close()


def test_a_subclass_inherits_the_version_of_a_registered_event():
    assert "so a subclass inherits that version" in FLAT_PAGE
    ordering = Domain(name="Ordering")
    try:

        class Order(Aggregate, domain=ordering):
            pass

        class OrderPlaced(Event, part_of=Order, version=3):
            order_id: str | None = None

        class OrderPlacedAgain(OrderPlaced, part_of=Order):
            pass

        ordering.init(traverse=False)

        assert OrderPlacedAgain.meta_.version is None
        assert OrderPlacedAgain.__type__ == "Ordering.OrderPlacedAgain.v3"
    finally:
        ordering.close()


def test_a_registered_class_passes_no_domain_to_a_class_that_names_it():
    assert (
        "A class that `init()` or `register()` registered passes no domain on."
    ) in FLAT_PAGE
    ordering = Domain(name="Ordering")
    try:

        class Order(Aggregate):
            pass

        ordering.register(Order)

        class OrderPlaced(Event, part_of=Order):
            pass

        assert OrderPlaced.__dict__[CLASS_DOMAIN] is None
    finally:
        ordering.close()


def test_a_class_declared_with_domain_passes_it_to_a_class_that_names_it():
    ordering = Domain(name="Ordering")
    try:

        class Order(Aggregate, domain=ordering):
            pass

        class OrderPlaced(Event, part_of=Order):
            pass

        assert OrderPlaced.__dict__[CLASS_DOMAIN] is ordering
    finally:
        ordering.close()


def test_an_entity_with_no_part_of_raises_when_it_gets_a_domain():
    assert (
        "A class that gets a domain raises `IncorrectUsageError` when it lacks "
        "the link its kind needs, such as `part_of` on an `Entity` or a "
        "`CommandHandler`, `projector_for` on a `Projector`, `stream` on a "
        "`Subscriber` or `event_type` on an `Upcaster`."
    ) in FLAT_PAGE
    ordering = Domain(name="Ordering")
    try:
        with pytest.raises(IncorrectUsageError) as exc:

            class Address(Entity, domain=ordering):
                pass

        assert "needs to be associated with an Aggregate" in str(exc.value)
    finally:
        ordering.close()


def test_a_command_handler_with_no_part_of_raises_when_it_gets_a_domain():
    ordering = Domain(name="Ordering")
    try:
        with pytest.raises(IncorrectUsageError) as exc:

            class OrderCommandHandler(CommandHandler, domain=ordering):
                pass

        assert "needs to be associated with an Aggregate" in str(exc.value)
    finally:
        ordering.close()


def test_an_abstract_class_gets_no_id_and_refuses_register():
    class Base(Aggregate, abstract=True):
        name: str | None = None

    assert "id" not in Base.__container_fields__
    ordering = Domain(name="Ordering")
    try:
        with pytest.raises(IncorrectUsageError) as exc:
            ordering.register(Base)

        assert "is abstract" in str(exc.value)
    finally:
        ordering.close()


def test_deprecated_without_since_raises():
    ordering = Domain(name="Ordering")
    try:
        with pytest.raises(ConfigurationError) as exc:

            class Order(Aggregate, domain=ordering, deprecated={"removal": "0.22"}):
                pass

        assert "must include a 'since' key" in str(exc.value)
    finally:
        ordering.close()


@pytest.mark.parametrize(
    "base, message",
    [
        (Projector, "needs to be associated with a Projection"),
        (Subscriber, "needs to be associated with a stream"),
        (Upcaster, "must specify `event_type`"),
    ],
)
def test_a_class_with_no_link_raises_when_it_gets_a_domain(base, message):
    ordering = Domain(name="Ordering")
    try:
        with pytest.raises(IncorrectUsageError) as exc:
            types.new_class("Linkless", (base,), {"domain": ordering})

        assert message in str(exc.value)
    finally:
        ordering.close()


@pytest.mark.parametrize("base", [Aggregate, ValueObject, ProcessManager])
def test_a_class_that_needs_no_link_registers_with_only_a_domain(base):
    ordering = Domain(name="Ordering")
    try:
        cls = types.new_class("Linkless", (base,), {"domain": ordering})

        assert cls.__dict__[CLASS_DOMAIN] is ordering
    finally:
        ordering.close()


def test_event_sourced_is_stored_as_is_event_sourced():
    assert "stored as `meta_.is_event_sourced`" in FLAT_PAGE

    class Ledger(Aggregate, event_sourced=True):
        pass

    assert Ledger.meta_.is_event_sourced is True
    assert "event_sourced" not in Ledger.meta_


@pytest.mark.parametrize(
    "base, options",
    [
        (Command, {"part_of": "Order"}),
        (Event, {"part_of": "Order"}),
        (Query, {"part_of": "Order"}),
        (Projection, {}),
    ],
)
def test_an_invariant_on_a_message_or_projection_raises(base, options):
    assert (
        "a command, event, query or projection declares or inherits an "
        "`@invariant` method"
    ) in ERRORS_SECTION

    def body(namespace):
        namespace["never_runs"] = invariant.post(lambda self: None)

    with pytest.raises(IncorrectUsageError, match="invariants run only on"):
        types.new_class("Ruled", (base,), options, body)


def test_part_of_with_the_wrong_kind_raises_at_registration():
    assert "The message names the kinds that `part_of` accepts." in ERRORS_SECTION

    class Money(ValueObject):
        amount: int = 0

    class Line(Entity, part_of=Money):
        quantity: int = 1

    ordering = Domain(name="Ordering")
    try:
        with pytest.raises(IncorrectUsageError) as exc:
            ordering.register(Line)

        assert "can only be associated with an Aggregate or an Entity" in str(exc.value)
    finally:
        ordering.close()


def test_part_of_with_an_abstract_aggregate_raises():
    assert "whose `part_of` names an abstract aggregate raises too" in ERRORS_SECTION

    class BaseOrder(Aggregate, abstract=True):
        note: str | None = None

    class Line(Entity, part_of=BaseOrder):
        quantity: int = 1

    ordering = Domain(name="Ordering")
    try:
        with pytest.raises(IncorrectUsageError, match="`BaseOrder` is abstract"):
            ordering.register(Line)
    finally:
        ordering.close()


def test_a_part_of_string_with_the_wrong_kind_raises_at_init():
    assert "The error reports the reference as unresolved" in ERRORS_SECTION

    class Money(ValueObject):
        amount: int = 0

    class Line(Entity, part_of="Money"):
        quantity: int = 1

    ordering = Domain(name="Ordering")
    try:
        ordering.register(Money)
        ordering.register(Line)
        with pytest.raises(ConfigurationError, match="Unresolved references"):
            ordering.init(traverse=False)
    finally:
        ordering.close()


def test_a_chain_of_entities_that_loops_back_raises_at_init():
    assert "A chain of entities loops back on itself." in ERRORS_SECTION

    class Shelf(Entity, part_of="Box"):
        label: str | None = None

    class Box(Entity, part_of="Shelf"):
        label: str | None = None

    storage = Domain(name="Storage")
    try:
        storage.register(Shelf)
        storage.register(Box)
        with pytest.raises(ConfigurationError, match="loops back on itself"):
            storage.init(traverse=False)
    finally:
        storage.close()


class TestFailedWrites:
    """The changes of a `post` invariant that a failed write keeps and undoes."""

    @pytest.fixture
    def order(self):
        class Line(Entity, part_of="Order"):
            quantity: int = 1

        class Order(Aggregate):
            total: int = 0
            note: str | None = None
            tags: list[str] = field(default_factory=list)
            lines: list[Line] = field(default_factory=list)
            changes: ClassVar[list] = []

            @invariant.post
            def change_and_refuse(self):
                if self.changes:
                    self.changes.pop()(self)
                    raise ValidationError({"total": ["is refused"]})

        ordering = Domain(name="Ordering")
        ordering.register(Line)
        ordering.register(Order)
        ordering.init(traverse=False)
        with ordering.domain_context():
            yield Order(lines=[Line()])
        ordering.close()

    def test_an_in_place_change_stays_after_a_failed_simple_assignment(self, order):
        assert (
            "a `post` invariant changed another list, dict or set field of the "
            "assigned entity in place"
        ) in FLAT_PAGE
        order.changes.append(lambda self: self.tags.append("late"))

        with pytest.raises(ValidationError):
            order.total = 1

        assert order.total == 0
        assert order.tags == ["late"]

    def test_a_failed_simple_assignment_undoes_a_child_change(self, order):
        assert (
            "It also undoes what a `pre` or a `post` invariant changed for that write"
            in FLAT_PAGE
        )
        order.changes.append(lambda self: setattr(self.lines[0], "quantity", 5))

        with pytest.raises(ValidationError):
            order.total = 1

        assert order.total == 0
        assert order.lines[0].quantity == 1

    def test_a_failed_child_assignment_undoes_an_aggregate_change(self, order):
        order.changes.append(lambda self: setattr(self, "note", "late"))

        with pytest.raises(ValidationError):
            order.lines[0].quantity = 7

        assert order.lines[0].quantity == 1
        assert order.note is None

    def test_a_failed_list_call_undoes_the_invariant_s_changes(self, order):
        order.changes.append(lambda self: self.tags.append("late"))

        with pytest.raises(ValidationError):
            order.lines.append(type(order.lines[0])())

        assert len(order.lines) == 1
        assert order.tags == []
