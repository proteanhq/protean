import operator
from uuid import uuid4

import pytest

from protean import Aggregate, Event, ProcessManager
from protean.exceptions import ConfigurationError
from protean.fields import auto
from protean.utils.mixins import handle
from protean.utils.reflection import declared_fields


class Order(Aggregate):
    name: str | None = None


class Placed(Event, part_of=Order):
    order_id: str


class Fulfilment(ProcessManager, aggregates=[Order]):
    order_id: str | None = None
    state: str = "new"

    @handle(Placed, start=True, correlate="order_id")
    def on_placed(self, event: Placed) -> None: ...


class Recorder(ProcessManager, aggregates=[Order]):
    order_id: str | None = None
    state: str = "new"

    @handle(Placed, start=True, correlate="order_id")
    def on_placed(self, event: Placed) -> None:
        self.order_id = event.order_id
        self.state = "placed"


class ExpressFulfilment(Fulfilment, aggregates=[Order]):
    pass


class OldShape(ProcessManager, aggregates=[Order]):
    """A process manager whose ``id`` field receives the correlation value.

    Its transitions match those that a process manager with an added ``id`` wrote
    before 0.19.
    """

    id: str = auto(identifier=True)
    order_id: str | None = None
    state: str = "placed"

    @handle(Placed, start=True, correlate="order_id")
    def on_placed(self, event: Placed) -> None: ...


class OldShapeInFulfilmentStream(
    ProcessManager, aggregates=[Order], stream_category="fulfilment"
):
    """``OldShape`` writing to the stream category of ``Fulfilment``."""

    id: str = auto(identifier=True)
    order_id: str | None = None
    state: str = "placed"

    @handle(Placed, start=True, correlate="order_id")
    def on_placed(self, event: Placed) -> None: ...


@pytest.fixture
def fulfilment(test_domain):
    test_domain.register(Order)
    test_domain.register(Placed)
    test_domain.register(Fulfilment)
    test_domain.init(traverse=False)
    return Fulfilment


class TestDeclaredFields:
    def test_a_process_manager_declares_only_its_own_fields(self, fulfilment):
        assert sorted(declared_fields(fulfilment)) == ["order_id", "state"]

    def test_an_instance_has_no_id_attribute(self, fulfilment):
        pm = fulfilment._load_or_create("o-1", is_start=True)

        with pytest.raises(AttributeError):
            pm.id

    @pytest.mark.parametrize("value", [True, False])
    def test_auto_add_id_field_is_not_an_option(self, test_domain, value):
        with pytest.raises(ConfigurationError) as exc:

            class WithOption(
                ProcessManager,
                aggregates=[Order],
                auto_add_id_field=value,
            ):
                order_id: str | None = None

        assert "auto_add_id_field" in str(exc.value)


class TestStartedInstanceEquality:
    def test_started_instances_compare_by_correlation_value(self, fulfilment):
        a = fulfilment._load_or_create("o-1", is_start=True)
        b = fulfilment._load_or_create("o-1", is_start=True)
        c = fulfilment._load_or_create("o-2", is_start=True)

        assert operator.eq(a, a)
        assert a == b
        assert hash(a) == hash(b)
        assert a != c

    def test_a_child_class_is_not_equal_to_its_parent(self, test_domain, fulfilment):
        test_domain.register(ExpressFulfilment)
        test_domain.init(traverse=False)

        parent = fulfilment._load_or_create("o-1", is_start=True)
        child = ExpressFulfilment._load_or_create("o-1", is_start=True)

        assert parent != child
        assert child != parent


class TestReloadedInstanceEquality:
    def test_instances_reloaded_from_one_stream_are_equal(self, fulfilment):
        fulfilment._handle(Placed(order_id="o-9"))

        a = fulfilment._load_or_create("o-9", is_start=False)
        b = fulfilment._load_or_create("o-9", is_start=False)

        assert a is not None and b is not None
        assert a == b
        assert hash(a) == hash(b)
        assert a != fulfilment._load_or_create("o-10", is_start=True)

    def test_replaying_a_start_event_continues_one_instance(
        self, test_domain, fulfilment
    ):
        fulfilment._handle(Placed(order_id="o-8"))
        fulfilment._handle(Placed(order_id="o-8"))

        stream_name = f"{fulfilment.meta_.stream_category}-o-8"
        assert len(test_domain.event_store.read(stream_name)) == 2

        pm = fulfilment._load_or_create("o-8", is_start=False)
        assert pm is not None
        assert pm._version == 1


class TestStreamWrittenWithAnIdField:
    def test_the_stream_still_loads(self, test_domain, fulfilment):
        test_domain.register(OldShapeInFulfilmentStream)
        test_domain.init(traverse=False)
        assert (
            OldShapeInFulfilmentStream.meta_.stream_category
            == fulfilment.meta_.stream_category
        )

        OldShapeInFulfilmentStream._handle(Placed(order_id="o-7"))
        stream_name = f"{OldShapeInFulfilmentStream.meta_.stream_category}-o-7"
        messages = test_domain.event_store.read(stream_name)
        assert len(messages) == 1
        assert messages[0].to_domain_object().state["id"] == "o-7"

        pm = fulfilment._load_or_create("o-7", is_start=False)

        assert pm is not None
        assert pm.to_dict() == {"order_id": None, "state": "placed"}
        assert pm == fulfilment._load_or_create("o-7", is_start=False)

    def test_an_explicit_id_field_reads_the_stored_value(self, test_domain, fulfilment):
        test_domain.register(OldShape)
        test_domain.init(traverse=False)

        OldShape._handle(Placed(order_id="o-6"))
        pm = OldShape._load_or_create("o-6", is_start=False)

        assert pm is not None
        assert pm.id == "o-6"

    def test_an_explicit_id_field_takes_the_correlation_value_when_none_is_stored(
        self, test_domain, fulfilment
    ):
        test_domain.register(OldShape)
        test_domain.init(traverse=False)

        OldShape._handle(Placed(order_id="o-9"))
        stream_name = f"{OldShape.meta_.stream_category}-o-9"
        message = test_domain.event_store.read(stream_name)[0]
        stored = message.to_domain_object()
        state = {key: value for key, value in stored.state.items() if key != "id"}
        transition = stored.model_copy(update={"state": state})
        stored_without_id = type(message).from_domain_object(transition)

        pm = OldShape._from_transitions([stored_without_id], "o-9")

        assert pm.id == "o-9"

    def test_class_keyword_rejects_auto_add_id_field(self):
        with pytest.raises(ConfigurationError) as exc:

            class Keyworded(ProcessManager, auto_add_id_field=False):
                order_id: str | None = None

        assert "auto_add_id_field" in str(exc.value)


class TestInstanceOnAUUIDDomain:
    @pytest.mark.parametrize("correlation", ["ORD-1", "uuid-text"])
    def test_an_instance_rebuilds_from_its_transitions(self, test_domain, correlation):
        test_domain.config["identity_type"] = "uuid"
        test_domain.register(Order)
        test_domain.register(Placed)
        test_domain.register(Recorder)
        test_domain.init(traverse=False)
        value = str(uuid4()) if correlation == "uuid-text" else correlation

        Recorder._handle(Placed(order_id=value))
        pm = Recorder._load_or_create(value, is_start=False)

        assert pm is not None
        assert pm.order_id == value
        assert pm.state == "placed"
