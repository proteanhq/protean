"""``timestamp(on=...)`` declares a ``datetime`` field that Protean fills from the domain clock."""

import datetime
from datetime import UTC, timedelta
from datetime import datetime as DateTimeClass
from typing import Annotated

import pytest

from protean import (
    Aggregate,
    Command,
    Event,
    Projection,
    Query,
    ValueObject,
)
from protean.core.value_object import _value_object_from_entity
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import auto, field, timestamp
from protean.utils.globals import current_domain
from tests.shared import FrozenClock

T1 = DateTimeClass(2026, 3, 1, 9, 30, tzinfo=UTC)

type CreatedAt = Annotated[datetime.datetime, timestamp(on="create")]
type SavedAt = Annotated[datetime.datetime, timestamp(on="save")]

IMMUTABLE_BASES = [ValueObject, Command, Event, Query]


@pytest.fixture
def clock(test_domain):
    test_domain.clock = FrozenClock(T1)
    return test_domain.clock


def _register(test_domain, *elements, **options):
    for element in elements:
        test_domain.register(element, **options)
    test_domain.init(traverse=False)


class TestTheCall:
    def test_timestamp_is_exported_beside_field(self):
        import protean.fields

        assert "timestamp" in protean.fields.__all__
        assert protean.fields.timestamp is timestamp

    def test_a_missing_on_raises_type_error(self):
        with pytest.raises(TypeError, match="required keyword-only argument: 'on'"):
            timestamp()  # type: ignore[call-arg]

    def test_a_str_subclass_that_equals_everything_raises(self):
        class Anything(str):
            __hash__ = str.__hash__

            def __eq__(self, other):
                return True

        with pytest.raises(IncorrectUsageError, match="`on` takes"):
            timestamp(on=Anything("garbage"))  # type: ignore[arg-type]

    def test_an_unknown_role_names_both_roles(self):
        with pytest.raises(IncorrectUsageError) as exc:
            timestamp(on="update")  # type: ignore[arg-type]

        message = str(exc.value)
        assert "`on='update'`" in message
        assert '"create"' in message
        assert '"save"' in message

    @pytest.mark.parametrize("keyword", ["default", "default_factory"])
    def test_a_default_raises_type_error_naming_the_role(self, keyword):
        with pytest.raises(TypeError) as exc:

            class Order(Aggregate):
                placed_at: datetime.datetime = timestamp(
                    on="create",
                    **{keyword: None},  # type: ignore[arg-type]
                )

        message = str(exc.value)
        assert f"`{keyword}`" in message
        assert "fills the value" in message

    def test_an_unknown_keyword_raises_type_error(self):
        with pytest.raises(TypeError, match="`nullable`"):
            timestamp(on="create", nullable=True)  # type: ignore[call-arg]

    def test_save_with_frozen_names_frozen(self):
        with pytest.raises(IncorrectUsageError) as exc:
            timestamp(on="save", frozen=True)

        assert "`frozen=True`" in str(exc.value)

    def test_save_with_identifier_names_identifier(self):
        with pytest.raises(IncorrectUsageError) as exc:
            timestamp(on="save", identifier=True)

        assert "`identifier=True`" in str(exc.value)

    def test_create_with_frozen_is_accepted(self):
        declaration = timestamp(on="create", frozen=True)

        assert declaration.options["time_role"] == "create"
        assert declaration.options["frozen"] is True


class TestTheAnnotation:
    def test_date_with_create_names_a_factory_and_the_clock(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(Aggregate):
                placed_on: datetime.date = timestamp(on="create")

        message = str(exc.value)
        assert "`placed_on`" in message
        assert "`Order`" in message
        assert "field(default_factory=...)" in message
        assert "domain.clock" in message

    def test_date_with_save_names_a_datetime_field(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(Aggregate):
                changed_on: datetime.date = timestamp(on="save")

        message = str(exc.value)
        assert "`changed_on`" in message
        assert "`datetime`" in message
        assert "default_factory" not in message

    @pytest.mark.parametrize("annotation", [str, int], ids=["str", "int"])
    def test_another_type_names_the_field(self, annotation):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(Aggregate):
                placed_at: annotation = timestamp(on="create")  # type: ignore[valid-type]

        message = str(exc.value)
        assert "`placed_at`" in message
        assert "`Order`" in message
        assert "datetime.datetime" in message

    def test_an_optional_datetime_names_the_field(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(Aggregate):
                placed_at: datetime.datetime | None = timestamp(on="create")

        message = str(exc.value)
        assert "`placed_at`" in message
        assert "None" in message

    def test_a_string_annotation_is_accepted(self, test_domain, clock):
        class Order(Aggregate):
            placed_at: "datetime.datetime" = timestamp(on="create")

        _register(test_domain, Order)

        assert Order.__protean_field_meta__["placed_at"].time_role == "create"
        assert Order().placed_at == T1


class TestSaveOnAnImmutableElement:
    @pytest.mark.parametrize("base", IMMUTABLE_BASES, ids=lambda b: b.__name__)
    def test_save_raises_naming_the_field_and_create(self, test_domain, base):
        with pytest.raises(IncorrectUsageError) as exc:

            class Notice(base):
                changed_at: datetime.datetime = timestamp(on="save")

            test_domain.register(Notice, **_OWNER_OPTIONS.get(base, {}))

        message = str(exc.value)
        assert "`changed_at`" in message
        assert 'on="create"' in message


class _Owner(Aggregate):
    name: str | None = None


class _OwnerView(Projection):
    owner_id: str = auto(identifier=True)


_OWNER_OPTIONS = {
    Command: {"part_of": _Owner},
    Event: {"part_of": _Owner},
    Query: {"part_of": _OwnerView},
}


class TestCreateOnEveryElement:
    def test_a_value_object_is_filled(self, test_domain, clock):
        class Stamp(ValueObject):
            label: str
            made_at: datetime.datetime = timestamp(on="create")

        _register(test_domain, Stamp)

        assert Stamp(label="a").made_at == T1

    def test_value_objects_built_at_different_times_are_unequal(
        self, test_domain, clock
    ):
        class Stamp(ValueObject):
            label: str
            made_at: datetime.datetime = timestamp(on="create")

        _register(test_domain, Stamp)
        first = Stamp(label="a")
        clock.advance(timedelta(seconds=1))

        assert first != Stamp(label="a")
        assert first == Stamp(label="a", made_at=T1)

    def test_a_command_is_filled(self, test_domain, clock):
        class PlaceOrder(Command):
            name: str | None = None
            sent_at: datetime.datetime = timestamp(on="create")

        _register(test_domain, PlaceOrder, part_of=_Owner)

        assert PlaceOrder(name="a").sent_at == T1

    def test_an_event_is_filled(self, test_domain, clock):
        class OrderPlaced(Event):
            name: str | None = None
            placed_at: datetime.datetime = timestamp(on="create")

        _register(test_domain, OrderPlaced, part_of=_Owner)

        assert OrderPlaced(name="a").placed_at == T1

    def test_a_query_is_filled(self, test_domain, clock):
        class OrderById(Query):
            name: str | None = None
            asked_at: datetime.datetime = timestamp(on="create")

        test_domain.register(_OwnerView)
        _register(test_domain, OrderById, part_of=_OwnerView)

        assert OrderById(name="a").asked_at == T1

    def test_a_projection_is_filled(self, test_domain, clock):
        class OrderView(Projection):
            order_id: str = auto(identifier=True)
            seen_at: datetime.datetime = timestamp(on="create")

        _register(test_domain, OrderView)

        assert OrderView(order_id="1").seen_at == T1

    def test_a_rebuilt_event_requires_the_time_of_an_embedded_value_object(
        self, test_domain, clock
    ):
        class Stamp(ValueObject):
            label: str
            made_at: datetime.datetime = timestamp(on="create")

        class OrderStamped(Event):
            stamp: Stamp | None = None

        _register(test_domain, Stamp)
        _register(test_domain, OrderStamped, part_of=_Owner)

        with pytest.raises(ValidationError) as exc:
            OrderStamped.from_dict({"stamp": {"label": "a"}}, rebuild=True)

        assert exc.value.messages == {"made_at": ["is required"]}

    def test_an_event_with_init_false_is_filled_and_refuses_the_keyword(
        self, test_domain, clock
    ):
        class OrderShipped(Event):
            name: str | None = None
            placed_at: datetime.datetime = timestamp(on="create", init=False)

        _register(test_domain, OrderShipped, part_of=_Owner)

        assert OrderShipped(name="a").placed_at == T1
        with pytest.raises(TypeError, match="placed_at"):
            OrderShipped(name="a", placed_at=T1)


class TestInitAndFrozen:
    def test_init_false_builds_and_fills(self, test_domain, clock):
        class Order(Aggregate):
            placed_at: datetime.datetime = timestamp(on="create", init=False)

        _register(test_domain, Order)

        assert Order().placed_at == T1

    def test_frozen_init_false_builds_and_fills(self, test_domain, clock):
        class Order(Aggregate):
            placed_at: datetime.datetime = timestamp(
                on="create", frozen=True, init=False
            )

        _register(test_domain, Order)

        assert Order().placed_at == T1

    def test_a_frozen_create_role_refuses_assignment(self, test_domain, clock):
        class Order(Aggregate):
            placed_at: datetime.datetime = timestamp(on="create", frozen=True)

        _register(test_domain, Order)
        order = Order()

        with pytest.raises(ValidationError) as exc:
            order.placed_at = T1 + timedelta(days=1)

        assert exc.value.messages == {"placed_at": ["is frozen and cannot be changed"]}
        assert order.placed_at == T1

    def test_a_plain_field_with_init_false_and_no_value_still_raises(self):
        with pytest.raises(IncorrectUsageError, match="`placed_at`"):

            class Order(Aggregate):
                placed_at: datetime.datetime = field(init=False)


class TestFromValueObject:
    def test_an_entity_from_a_value_object_without_times_is_filled(
        self, test_domain, clock
    ):
        class Order(Aggregate):
            name: str
            placed_at: datetime.datetime = timestamp(on="create")
            updated_at: datetime.datetime = timestamp(on="save")

        _register(test_domain, Order)
        OrderData = _value_object_from_entity(Order)

        order = Order.from_value_object(OrderData(name="a"))

        assert order.placed_at == T1
        assert order.updated_at == T1

    def test_an_explicit_none_still_raises_in_the_constructor(self, test_domain, clock):
        class Order(Aggregate):
            name: str
            placed_at: datetime.datetime = timestamp(on="create")

        _register(test_domain, Order)

        with pytest.raises(ValidationError) as exc:
            Order(name="a", placed_at=None)

        assert "placed_at" in exc.value.messages


class TestSharedType:
    @pytest.mark.parametrize(
        ("shared", "role"),
        [(CreatedAt, "create"), (SavedAt, "save")],
        ids=["create", "save"],
    )
    def test_a_shared_type_holding_a_role_raises(self, shared, role):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(Aggregate):
                stamped_at: shared  # type: ignore[valid-type]

        message = str(exc.value)
        assert "`stamped_at`" in message
        assert "`Order`" in message
        assert shared.__name__ in message
        assert f'timestamp(on="{role}")' in message


class TestNoDomainContext:
    @pytest.mark.no_test_domain
    def test_the_fill_gives_an_aware_utc_time(self):
        class Stamp(ValueObject):
            label: str
            made_at: datetime.datetime = timestamp(on="create")

        assert not current_domain
        before = datetime.datetime.now(UTC)
        stamp = Stamp(label="a")
        after = datetime.datetime.now(UTC)

        assert stamp.made_at.tzinfo is not None
        assert stamp.made_at.utcoffset() == timedelta(0)
        assert before <= stamp.made_at <= after
