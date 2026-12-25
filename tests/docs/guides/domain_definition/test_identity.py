import re
import time
import uuid

import pytest

from protean import Aggregate, Domain
from protean.exceptions import ObjectNotFoundError, ValidationError
from protean.fields import String
from protean.utils.reflection import declared_fields, id_field
from tests.docs.support import load_example

pytestmark = pytest.mark.no_test_domain


def test_customer_gets_a_default_uuid_id():
    example = load_example("guides/domain-definition/identity/001/domain.py")

    with example.domain.domain_context():
        customer = example.Customer(name="Jane Doe")

    assert id_field(example.Customer).field_name == "id"
    assert isinstance(customer.id, str)
    assert uuid.UUID(customer.id)
    assert customer.to_dict() == {
        "name": "Jane Doe",
        "id": customer.id,
        "_version": -1,
    }


def test_user_identity_is_named_user_id_and_there_is_no_id_field():
    example = load_example("guides/domain-definition/identity/002/domain.py")

    with example.domain.domain_context():
        user = example.User(name="John Doe")

    assert id_field(example.User).field_name == "user_id"
    assert "id" not in declared_fields(example.User)
    assert uuid.UUID(user.user_id)
    assert user.to_dict() == {
        "user_id": user.user_id,
        "name": "John Doe",
        "_version": -1,
    }


def test_reading_identity_is_an_integer_value():
    example = load_example("guides/domain-definition/identity/003/domain.py")

    with example.domain.domain_context():
        reading = example.Reading(value="42")

    # The Auto field stores identities as strings, so the integer arrives in
    # its string form. It is all digits, not a hyphenated UUID.
    assert re.fullmatch(r"\d+", reading.reading_id)
    assert int(reading.reading_id) > 0


def test_domain_identity_function_gives_epoch_millisecond_ids():
    example = load_example("guides/domain-definition/identity/004/domain.py")

    before = int(time.time() * 1000)
    with example.domain.domain_context():
        event = example.Event(name="launch")
    after = int(time.time() * 1000)

    assert isinstance(event.id, int)
    assert before <= event.id <= after
    assert event.to_dict() == {"name": "launch", "id": event.id, "_version": -1}


def test_the_identity_function_return_value_is_not_checked_against_identity_type():
    domain = Domain(
        name="Launches",
        config={"identity_strategy": "function", "identity_type": "integer"},
        identity_function=lambda: "abc",
    )

    class Event(Aggregate):
        name: String(max_length=100, required=True)

    domain.register(Event)

    domain.init(traverse=False)

    with domain.domain_context():
        event = Event(name="launch")

    assert event.id == "abc"


def test_invoice_number_is_a_prefixed_business_key():
    example = load_example("guides/domain-definition/identity/005/domain.py")

    with example.domain.domain_context():
        invoice = example.Invoice(customer_name="Acme Corp")
        other = example.Invoice(customer_name="Acme Corp")

    assert re.fullmatch(r"INV-[0-9A-F]{12}", invoice.invoice_number)
    assert invoice.invoice_number != other.invoice_number
    assert invoice.to_dict() == {
        "invoice_number": invoice.invoice_number,
        "customer_name": "Acme Corp",
        "_version": -1,
    }


def test_user_takes_its_email_as_identity():
    example = load_example("guides/domain-definition/identity/006/domain.py")

    with example.domain.domain_context():
        user = example.User(email="john@example.com", name="John Doe")

    assert id_field(example.User).field_name == "email"
    assert user.to_dict() == {
        "email": "john@example.com",
        "name": "John Doe",
        "_version": -1,
    }


def test_user_without_an_email_is_rejected():
    example = load_example("guides/domain-definition/identity/006/domain.py")

    with example.domain.domain_context(), pytest.raises(ValidationError) as exc:
        example.User(name="John Doe")

    assert exc.value.messages["email"] == ["is required"]


def test_customer_takes_its_field_identifier_from_the_caller():
    example = load_example("guides/domain-definition/identity/008/domain.py")

    with example.domain.domain_context():
        customer = example.Customer(email="jane@example.com", name="Jane Doe")
        with pytest.raises(ValidationError) as exc:
            example.Customer(name="Jane Doe")

    assert customer.to_dict() == {
        "email": "jane@example.com",
        "name": "Jane Doe",
        "_version": -1,
    }
    assert exc.value.messages == {"email": ["is required"]}


def test_order_gets_its_identifier_from_its_default_factory():
    example = load_example("guides/domain-definition/identity/008/domain.py")

    with example.domain.domain_context():
        ids = [
            example.Order().order_id,
            example.Order().order_id,
            example.Order(order_id="X-9").order_id,
        ]

    assert ids == ["A-1", "A-2", "X-9"]


def test_audit_entry_has_its_id_and_its_number_before_it_is_saved():
    example = load_example("guides/domain-definition/identity/007/domain.py")

    with example.domain.domain_context():
        first = example.AuditEntry(message="Signed in")
        second = example.AuditEntry(message="Signed out")

        assert [first.entry_number, second.entry_number] == [1, 2]
        assert uuid.UUID(first.entry_id)
        assert uuid.UUID(second.entry_id)
        assert first.entry_id != second.entry_id

        repo = example.domain.repository_for(example.AuditEntry)
        repo.add(first)
        repo.add(second)
        loaded = [repo.get(first.entry_id), repo.get(second.entry_id)]

    assert [(e.entry_number, e.message) for e in loaded] == [
        (1, "Signed in"),
        (2, "Signed out"),
    ]


def test_an_order_refers_to_its_customer_by_a_shared_identity_type():
    example = load_example("guides/domain-definition/identity/009/domain.py")

    with example.domain.domain_context():
        customer = example.Customer(name="Jane Doe")
        example.domain.repository_for(example.Customer).add(customer)
        order = example.Order(customer_id=customer.customer_id)
        assert example.customer_of(order).name == "Jane Doe"

        stray = example.Order(customer_id="no-such-customer")
        with pytest.raises(ObjectNotFoundError):
            example.customer_of(stray)

        ir = example.domain.to_ir()

    (entry,) = ir["shared_types"].values()
    assert entry["name"] == "CustomerId"
    (target,) = entry["targets"]
    assert target.endswith(".Customer")
