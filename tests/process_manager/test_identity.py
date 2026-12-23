import operator
from uuid import uuid4

import pytest

from protean import Aggregate, Event, ProcessManager
from protean.exceptions import ConfigurationError
from protean.fields import Identifier, String
from protean.utils.mixins import handle
from protean.utils.reflection import declared_fields


class Order(Aggregate):
    name = String()


class Placed(Event, part_of=Order):
    order_id = Identifier(required=True)


class WithBase(ProcessManager, aggregates=[Order]):
    order_id = Identifier()
    state = String(default="new")

    @handle(Placed, start=True, correlate="order_id")
    def on_placed(self, event: Placed) -> None: ...


class DecoratorOnly:
    order_id = Identifier()
    state = String(default="new")

    @handle(Placed, start=True, correlate="order_id")
    def on_placed(self, event: Placed) -> None: ...


class Recorder:
    order_id = Identifier()
    state = String(default="new")

    @handle(Placed, start=True, correlate="order_id")
    def on_placed(self, event: Placed) -> None:
        self.order_id = event.order_id
        self.state = "placed"


class ChildOfWithBase(WithBase, aggregates=[Order]):
    pass


class OldShape(ProcessManager, aggregates=[Order]):
    """A process manager whose ``id`` field receives the correlation value.

    Its transitions match those that an earlier decorator-form process manager wrote.
    """

    id = Identifier(identifier=True)
    order_id = Identifier()
    state = String(default="placed")

    @handle(Placed, start=True, correlate="order_id")
    def on_placed(self, event: Placed) -> None: ...


class OldShapeInDecoratorOnlyStream(
    ProcessManager, aggregates=[Order], stream_category="decorator_only"
):
    """``OldShape`` writing to the stream category of ``DecoratorOnly``."""

    id = Identifier(identifier=True)
    order_id = Identifier()
    state = String(default="placed")

    @handle(Placed, start=True, correlate="order_id")
    def on_placed(self, event: Placed) -> None: ...


class Registered(ProcessManager):
    order_id = Identifier()


@pytest.fixture
def pm_classes(test_domain):
    test_domain.register(Order)
    test_domain.register(Placed)
    with_base = test_domain.register(WithBase)
    decorator_only = test_domain.process_manager(aggregates=[Order])(DecoratorOnly)
    test_domain.init(traverse=False)
    return [with_base, decorator_only]


class TestDeclaredFields:
    def test_both_forms_declare_only_their_own_fields(self, pm_classes):
        assert len(pm_classes) == 2
        for cls in pm_classes:
            assert sorted(declared_fields(cls)) == ["order_id", "state"]

    def test_decorator_form_instance_has_no_id_attribute(self, pm_classes):
        pm = pm_classes[1]._load_or_create("o-1", is_start=True)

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
                order_id = Identifier()

        assert "auto_add_id_field" in str(exc.value)

    def test_register_rejects_auto_add_id_field(self, test_domain):
        with pytest.raises(ConfigurationError) as exc:
            test_domain.register(
                Registered, aggregates=[Order], auto_add_id_field=False
            )

        assert "auto_add_id_field" in str(exc.value)


class TestStartedInstanceEquality:
    def test_started_instances_compare_by_correlation_value(self, pm_classes):
        assert len(pm_classes) == 2
        for cls in pm_classes:
            a = cls._load_or_create("o-1", is_start=True)
            b = cls._load_or_create("o-1", is_start=True)
            c = cls._load_or_create("o-2", is_start=True)

            assert operator.eq(a, a)
            assert a == b
            assert hash(a) == hash(b)
            assert a != c

    def test_a_child_class_is_not_equal_to_its_parent(self, test_domain, pm_classes):
        test_domain.register(ChildOfWithBase)
        test_domain.init(traverse=False)

        parent = pm_classes[0]._load_or_create("o-1", is_start=True)
        child = ChildOfWithBase._load_or_create("o-1", is_start=True)

        assert parent != child
        assert child != parent


class TestReloadedInstanceEquality:
    def test_instances_reloaded_from_one_stream_are_equal(self, pm_classes):
        assert len(pm_classes) == 2
        for cls in pm_classes:
            cls._handle(Placed(order_id="o-9"))

            a = cls._load_or_create("o-9", is_start=False)
            b = cls._load_or_create("o-9", is_start=False)

            assert a is not None and b is not None
            assert a == b
            assert hash(a) == hash(b)
            assert a != cls._load_or_create("o-10", is_start=True)

    def test_replaying_a_start_event_continues_one_instance(
        self, test_domain, pm_classes
    ):
        cls = pm_classes[1]
        cls._handle(Placed(order_id="o-8"))
        cls._handle(Placed(order_id="o-8"))

        stream_name = f"{cls.meta_.stream_category}-o-8"
        assert len(test_domain.event_store.read(stream_name)) == 2

        pm = cls._load_or_create("o-8", is_start=False)
        assert pm is not None
        assert pm._version == 1


class TestStreamWrittenWithAnIdField:
    def test_the_stream_still_loads(self, test_domain, pm_classes):
        decorator_only = pm_classes[1]
        test_domain.register(OldShapeInDecoratorOnlyStream)
        test_domain.init(traverse=False)
        assert (
            OldShapeInDecoratorOnlyStream.meta_.stream_category
            == decorator_only.meta_.stream_category
        )

        OldShapeInDecoratorOnlyStream._handle(Placed(order_id="o-7"))
        stream_name = f"{OldShapeInDecoratorOnlyStream.meta_.stream_category}-o-7"
        messages = test_domain.event_store.read(stream_name)
        assert len(messages) == 1
        assert messages[0].to_domain_object().state["id"] == "o-7"

        pm = decorator_only._load_or_create("o-7", is_start=False)

        assert pm is not None
        assert pm.to_dict() == {"order_id": None, "state": "placed"}
        assert pm == decorator_only._load_or_create("o-7", is_start=False)

    def test_an_explicit_id_field_reads_the_stored_value(self, test_domain, pm_classes):
        test_domain.register(OldShape)
        test_domain.init(traverse=False)

        OldShape._handle(Placed(order_id="o-6"))
        pm = OldShape._load_or_create("o-6", is_start=False)

        assert pm is not None
        assert pm.id == "o-6"

    def test_an_explicit_id_field_takes_the_correlation_value_when_none_is_stored(
        self, test_domain, pm_classes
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
                order_id = Identifier()

        assert "auto_add_id_field" in str(exc.value)


class TestDecoratorFormOnAUUIDDomain:
    @pytest.mark.parametrize("correlation", ["ORD-1", "uuid-text"])
    def test_an_instance_rebuilds_from_its_transitions(self, test_domain, correlation):
        test_domain.config["identity_type"] = "uuid"
        test_domain.register(Order)
        test_domain.register(Placed)
        recorder = test_domain.process_manager(aggregates=[Order])(Recorder)
        test_domain.init(traverse=False)
        value = str(uuid4()) if correlation == "uuid-text" else correlation

        recorder._handle(Placed(order_id=value))
        pm = recorder._load_or_create(value, is_start=False)

        assert pm is not None
        assert pm.order_id == value
        assert pm.state == "placed"
