import warnings

import pytest
from pydantic import Field

from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.command_handler import BaseCommandHandler
from protean.core.entity import BaseEntity
from protean.core.event import BaseEvent
from protean.core.process_manager import BaseProcessManager
from protean.core.projection import BaseProjection
from protean.core.query import BaseQuery
from protean.core.value_object import BaseValueObject
from protean.fields import Identifier, String
from protean.utils.eventing import DomainMeta, Metadata
from protean.utils.mixins import handle


class Customer(BaseAggregate):
    name: String(max_length=50)
    email: String(max_length=254)


class Address(BaseEntity):
    street: String(max_length=50)


class Email(BaseValueObject):
    address: String(max_length=254)


class Registered(BaseEvent):
    customer_id: Identifier()
    name: String(max_length=50)


class Register(BaseCommand):
    customer_id: Identifier(identifier=True)
    name: String(max_length=50)


class CustomerSummary(BaseProjection):
    customer_id: str = Field(json_schema_extra={"identifier": True})
    name: str | None = None


class GetCustomer(BaseQuery):
    name: String(max_length=50)


class Onboarding(BaseProcessManager):
    customer_id: Identifier()

    @handle(Registered, start=True, correlate="customer_id")
    def on_registered(self, event: Registered) -> None:
        self.customer_id = event.customer_id


class CachedCustomer(BaseProjection):
    customer_id: str = Field(json_schema_extra={"identifier": True})
    name: str | None = None


handled: list[Register] = []


class RegisterHandler(BaseCommandHandler):
    @handle(Register)
    def register(self, command: Register) -> None:
        handled.append(command)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Customer)
    test_domain.register(Address, part_of=Customer)
    test_domain.register(Email)
    test_domain.register(Registered, part_of=Customer)
    test_domain.register(Register, part_of=Customer)
    test_domain.register(CustomerSummary)
    test_domain.register(GetCustomer, part_of=CustomerSummary)
    test_domain.register(Onboarding, aggregates=[Customer])
    test_domain.register(CachedCustomer, cache="default")
    test_domain.register(RegisterHandler, part_of=Customer)
    test_domain.init(traverse=False)
    handled.clear()


def _message(cls: type) -> str:
    return (
        f"{cls.__name__} takes keyword arguments only. "
        f"Build it from a dict of values as {cls.__name__}(**(template | {{...}}))."
    )


ELEMENTS = [
    (Customer, {"name": "Ann"}),
    (Address, {"street": "Main"}),
    (Email, {"address": "ann@example.com"}),
    (Registered, {"customer_id": "c-1", "name": "Ann"}),
    (Register, {"customer_id": "c-1", "name": "Ann"}),
    (CustomerSummary, {"customer_id": "c-1", "name": "Ann"}),
    (GetCustomer, {"name": "Ann"}),
    (Onboarding, {"customer_id": "c-1"}),
]


class TestEveryElementRefusesPositionalArguments:
    @pytest.mark.parametrize(
        "cls, values", ELEMENTS, ids=[cls.__name__ for cls, _ in ELEMENTS]
    )
    def test_a_positional_dict_raises(self, cls, values):
        with pytest.raises(TypeError) as exc:
            cls(values)

        assert str(exc.value) == _message(cls)

    @pytest.mark.parametrize(
        "cls, values", ELEMENTS, ids=[cls.__name__ for cls, _ in ELEMENTS]
    )
    def test_the_unpacked_dict_builds_the_element(self, cls, values):
        element = cls(**values)

        for name, value in values.items():
            assert getattr(element, name) == value

    @pytest.mark.parametrize(
        "cls", [Metadata, DomainMeta], ids=["Metadata", "DomainMeta"]
    )
    def test_message_metadata_refuses_a_positional_dict(self, cls):
        with pytest.raises(TypeError) as exc:
            cls({})

        assert str(exc.value) == _message(cls)


class TestAggregateRefusal:
    @pytest.mark.parametrize("value", ["Ann", None, ["Ann"]], ids=repr)
    def test_a_positional_value_of_any_type_raises(self, value):
        with pytest.raises(TypeError) as exc:
            Customer(value)

        assert str(exc.value) == _message(Customer)

    def test_a_positional_dict_with_a_keyword_raises(self):
        with pytest.raises(TypeError) as exc:
            Customer({"name": "Ann"}, name="Bo")

        assert str(exc.value) == _message(Customer)

    def test_the_refusal_emits_no_deprecation_warning(self):
        with warnings.catch_warnings():
            warnings.simplefilter("error", DeprecationWarning)
            with pytest.raises(TypeError) as exc:
                Customer({"name": "Ann"})

        assert str(exc.value) == _message(Customer)

    def test_the_merge_form_leaves_the_template_unchanged(self):
        template = {"name": "Ann", "email": "ann@example.com"}

        customer = Customer(**(template | {"name": "Bo"}))

        assert customer.name == "Bo"
        assert customer.email == "ann@example.com"
        assert template == {"name": "Ann", "email": "ann@example.com"}

    def test_the_version_keyword_sets_the_version(self):
        customer = Customer(name="Ann", _version=3)

        assert customer._version == 3


class TestMessageKeywordsKeepTheirEffect:
    def test_event_metadata_keyword_is_kept(self):
        original = Registered(customer_id="c-1", name="Ann")

        event = Registered(**original.payload, _metadata=original._metadata)

        assert event._metadata.headers.id == original._metadata.headers.id
        assert event.name == "Ann"

    def test_event_expected_version_keyword_is_kept(self):
        event = Registered(customer_id="c-1", name="Ann", _expected_version=4)

        assert event._expected_version == 4

    def test_command_metadata_keyword_is_kept(self):
        original = Register(customer_id="c-1", name="Ann")

        command = Register(**original.payload, _metadata=original._metadata)

        assert command._metadata.headers.time == original._metadata.headers.time
        assert command.name == "Ann"

    def test_a_rebuilt_command_keeps_the_enriched_headers(self, test_domain):
        test_domain.process(Register(customer_id="c-1", name="Ann"))
        assert len(handled) == 1
        enriched = handled[0]

        rebuilt = Register(**enriched.payload, _metadata=enriched._metadata)

        assert enriched._metadata.headers.id is not None
        assert rebuilt._metadata.headers.id == enriched._metadata.headers.id
        assert rebuilt.name == "Ann"


class TestRebuildSites:
    @pytest.mark.database
    def test_raise_keeps_the_payload_and_the_expected_version(self, test_domain):
        customer = Customer(name="Ann")
        customer.raise_(Registered(customer_id=str(customer.id), name="Ann"))
        customer.raise_(Registered(customer_id=str(customer.id), name="Bo"))

        test_domain.repository_for(Customer).add(customer)

        messages = test_domain.event_store.read(f"test::customer-{customer.id}")
        assert len(messages) == 2
        assert [m.data["name"] for m in messages] == ["Ann", "Bo"]
        assert [m.data["customer_id"] for m in messages] == [str(customer.id)] * 2
        assert [m.metadata.domain.expected_version for m in messages] == [-1, 0]

    def test_command_enricher_output_reaches_the_handler(self, test_domain):
        test_domain.register_command_enricher(lambda command: {"tenant": "t-1"})

        test_domain.process(Register(customer_id="c-1", name="John"))

        assert len(handled) == 1
        assert handled[0].name == "John"
        assert handled[0]._metadata.extensions == {"tenant": "t-1"}

    def test_projection_cache_get_rebuilds_the_projection(self, test_domain):
        cache = test_domain.cache_for(CachedCustomer)
        cache.add(CachedCustomer(customer_id="c-1", name="Ann"))

        stored = cache.get("cached_customer:::c-1")

        assert stored == CachedCustomer(customer_id="c-1", name="Ann")
        assert stored.name == "Ann"

    def test_projection_cache_key_pattern_rebuilds_the_projections(self, test_domain):
        cache = test_domain.cache_for(CachedCustomer)
        cache.add(CachedCustomer(customer_id="c-1", name="Ann"))
        cache.add(CachedCustomer(customer_id="c-2", name="Bo"))

        stored = cache._get_all("cached_customer:::*")

        assert [p.name for p in stored] == ["Ann", "Bo"]


class TestUpdatePathKeepsPositionalDicts:
    def test_update_data_accepts_a_positional_dict(self):
        customer = Customer(name="Ann")

        customer._update_data({"name": "Bo"})

        assert customer.name == "Bo"

    def test_update_data_rejects_a_positional_non_dict(self):
        customer = Customer(name="Ann")

        with pytest.raises(TypeError):
            customer._update_data("Bo")
