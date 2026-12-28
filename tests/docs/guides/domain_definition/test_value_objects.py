from datetime import UTC, datetime
from decimal import Decimal as D

import pytest

from protean.exceptions import IncorrectUsageError, ValidationError
from tests.docs.support import DOCS, load_example

pytestmark = pytest.mark.no_test_domain

VALUE_OBJECTS_PAGE = DOCS / "guides/domain-definition/value-objects.md"


def test_email_accepts_a_valid_address_and_compares_by_value():
    example = load_example("guides/domain-definition/009/domain.py")

    first = example.Email(address="john.doe@gmail.com")
    second = example.Email(address="john.doe@gmail.com")

    assert first == second
    assert first != example.Email(address="jane.doe@gmail.com")


def test_email_rejects_an_address_without_an_at_sign():
    example = load_example("guides/domain-definition/009/domain.py")

    with pytest.raises(ValidationError) as exc:
        example.Email(address="john.doegmail.com")

    assert exc.value.messages == {"address": ["Invalid email address"]}


def test_user_embeds_the_email_and_rejects_an_invalid_one():
    example = load_example("guides/domain-definition/009/domain.py")

    with example.domain.domain_context():
        user = example.User(
            email=example.Email(address="john.doe@gmail.com"),
            name="John Doe",
            timezone="America/Los_Angeles",
        )
        with pytest.raises(ValidationError) as exc:
            example.User(
                email=example.Email(address="john.doegmail.com"), name="John Doe"
            )

    assert user.to_dict()["email"] == {"address": "john.doe@gmail.com"}
    assert "address" in exc.value.messages


def test_user_resolves_the_email_value_object_by_name():
    example = load_example("guides/domain-definition/value-objects/001/domain.py")

    with example.domain.domain_context():
        user = example.User(email=example.Email(address="jane@example.com"))
        with pytest.raises(ValidationError) as exc:
            example.User(email=example.Email())

    assert user.email == example.Email(address="jane@example.com")
    assert "address" in exc.value.messages


def test_account_takes_a_balance_object_and_rejects_a_column_name():
    example = load_example("guides/domain-definition/010/domain.py")

    with example.domain.domain_context():
        account = example.Account(
            balance=example.Balance(currency="USD", amount=D("100.00")),
            name="Checking",
        )
        with pytest.raises(ValidationError) as exc:
            example.Account(balance_currency="USD", name="Checking")

    assert account.to_dict()["balance"] == {"currency": "USD", "amount": "100.00"}
    assert exc.value.messages == {
        "balance_currency": ["Pass balance=Balance(...) instead"]
    }


def test_balance_rejects_a_negative_amount_through_min_value():
    example = load_example("guides/domain-definition/010/domain.py")

    with pytest.raises(ValidationError) as exc:
        example.Balance(currency="USD", amount=D("-1.00"))

    assert "amount" in exc.value.messages


def test_balances_with_equal_fields_are_equal():
    example = load_example("guides/domain-definition/011/domain.py")

    bal1 = example.Balance(currency="USD", amount=D("100.00"))
    bal2 = example.Balance(currency="USD", amount=D("100.00"))
    bal3 = example.Balance(currency="CAD", amount=D("100.00"))

    assert bal1 == bal2
    assert bal1 != bal3


def test_balance_is_immutable_and_rejects_a_missing_currency():
    example = load_example("guides/domain-definition/011/domain.py")
    balance = example.Balance(currency="USD", amount=D("100.00"))

    with pytest.raises(IncorrectUsageError):
        balance.currency = "CAD"
    with pytest.raises(ValidationError) as exc:
        example.Balance(amount=D("100.00"))

    assert "currency" in exc.value.messages


def test_balance_invariant_rejects_negative_usd_only():
    example = load_example("guides/domain-definition/012/domain.py")

    cad = example.Balance(currency="CAD", amount=D("-100.00"))
    with pytest.raises(ValidationError) as exc:
        example.Balance(currency="USD", amount=D("-100.00"))

    assert cad.amount == D("-100.00")
    assert exc.value.messages == {"balance": ["Balance cannot be negative for USD"]}


def test_store_takes_a_nested_geolocation():
    example = load_example("guides/domain-definition/value-objects/002/domain.py")

    assert example.store.address.city == "Springfield"
    assert example.store.address.location == example.GeoLocation(
        latitude=39.78, longitude=-89.65
    )


def test_geolocation_rejects_a_missing_latitude():
    example = load_example("guides/domain-definition/value-objects/002/domain.py")

    with pytest.raises(ValidationError) as exc:
        example.GeoLocation(longitude=-89.65)

    assert "latitude" in exc.value.messages


@pytest.mark.parametrize("name", ["address_city", "address_location_latitude"])
def test_store_rejects_a_flattened_name(name):
    example = load_example("guides/domain-definition/value-objects/002/domain.py")

    with example.domain.domain_context(), pytest.raises(ValidationError) as exc:
        example.Store(name="Downtown", **{name: "Springfield"})

    assert exc.value.messages == {name: ["Pass address=Address(...) instead"]}


def test_from_dict_converts_a_balance_dict_into_a_value_object():
    example = load_example("guides/domain-definition/value-objects/003/domain.py")

    assert isinstance(example.account.balance, example.Balance)
    assert example.account.balance == example.Balance(
        currency="USD", amount=D("100.00")
    )


def test_from_dict_rejects_a_balance_dict_with_a_negative_amount():
    example = load_example("guides/domain-definition/value-objects/003/domain.py")

    with example.domain.domain_context(), pytest.raises(ValidationError) as exc:
        example.Account.from_dict(
            {"balance": {"currency": "USD", "amount": D(-1)}, "name": "X"}
        )

    assert "balance.amount" in exc.value.messages
    assert "amount" not in exc.value.messages


def test_account_refuses_a_balance_dict_with_the_error_the_page_shows():
    example = load_example("guides/domain-definition/value-objects/003/domain.py")

    with example.domain.domain_context(), pytest.raises(ValidationError) as exc:
        example.Account(
            balance={"currency": "USD", "amount": D("100.00")}, name="Checking"
        )

    [message] = exc.value.messages["balance"]
    assert f"{{'balance': ['{message}']}}" in VALUE_OBJECTS_PAGE.read_text()


def test_duration_between_derives_total_seconds_from_start_and_end():
    example = load_example("guides/domain-definition/value-objects/004/domain.py")
    start = datetime(2026, 1, 1, 9, 0, tzinfo=UTC)

    derived = example.Duration.between(start=start, end=start.replace(hour=10))
    given = example.Duration.between(
        start=start, end=start.replace(hour=10), total_seconds=5
    )
    zero = example.Duration.between(
        start=start, end=start.replace(hour=10), total_seconds=0.0
    )

    assert derived.total_seconds == 3600.0
    assert given.total_seconds == 5.0
    assert zero.total_seconds == 0.0
    with pytest.raises(ValidationError) as exc:
        example.Duration(start=start)
    assert "end" in exc.value.messages


def test_replace_returns_a_new_balance_and_keeps_the_original():
    example = load_example("guides/domain-definition/value-objects/005/domain.py")

    assert example.updated == example.Balance(currency="USD", amount=D("200.00"))
    assert example.balance == example.Balance(currency="USD", amount=D("100.00"))


def test_replace_revalidates_the_invariant(capsys):
    example = load_example("guides/domain-definition/value-objects/006/domain.py")

    printed = capsys.readouterr().out
    assert "{'balance': ['Balance cannot be negative for USD']}" in printed

    with pytest.raises(ValidationError) as exc:
        example.balance.replace(amount=D("-1.00"))
    assert "balance" in exc.value.messages
    assert example.balance.replace(currency="CAD", amount=D("-1.00")).amount == D(
        "-1.00"
    )


def test_replace_rejects_an_unknown_field(capsys):
    example = load_example("guides/domain-definition/value-objects/006/domain.py")

    assert "Unknown field(s) for Balance: nonexistent" in capsys.readouterr().out
    with pytest.raises(IncorrectUsageError):
        example.balance.replace(nonexistent=42)


def test_replace_with_none_clears_the_field():
    example = load_example("guides/domain-definition/value-objects/007/domain.py")

    assert example.updated == example.Profile(name="Alice")
    assert example.profile.nickname == "Ali"
    with pytest.raises(ValidationError) as exc:
        example.profile.replace(name=None)
    assert "name" in exc.value.messages


def test_value_objects_work_as_dict_keys_and_set_members():
    example = load_example("guides/domain-definition/value-objects/008/domain.py")

    assert example.prices[example.Balance(currency="USD", amount=D("9.99"))] == (
        "budget"
    )
    assert len(example.unique_emails | {example.Email(address="a@b.com")}) == 2


def test_order_item_vo_mirrors_the_entity_fields():
    example = load_example("guides/domain-definition/value-objects/009/domain.py")

    vo = example.value_object_from_entity(example.OrderItem)
    item = vo(product_name="Pen", quantity=2, internal_notes="fragile")

    assert item.id is None
    assert item.to_dict()["internal_notes"] == "fragile"
    assert "order" not in item.to_dict()
    with pytest.raises(ValidationError) as exc:
        vo(product_name="Pen", quantity="two")
    assert "quantity" in exc.value.messages


def test_generated_vo_does_not_copy_the_entity_max_length():
    example = load_example("guides/domain-definition/value-objects/009/domain.py")
    vo = example.value_object_from_entity(example.OrderItem)

    item = vo(product_name="x" * 101, quantity=2)

    assert len(item.product_name) == 101
    with example.domain.domain_context(), pytest.raises(ValidationError):
        example.OrderItem(product_name="x" * 101, quantity=2)


def test_custom_vo_has_the_given_name_and_drops_internal_notes():
    example = load_example("guides/domain-definition/value-objects/009/domain.py")

    assert example.OrderItemVO.__name__ == "OrderItemPayload"
    item = example.OrderItemVO(product_name="Pen", quantity=2)
    assert "internal_notes" not in item.to_dict()


def test_place_order_handler_rebuilds_entities_from_the_command_items():
    example = load_example("guides/domain-definition/value-objects/009/domain.py")

    with example.domain.domain_context():
        command = example.PlaceOrder.from_dict(
            {
                "customer_id": "c-1",
                "items": [{"product_name": "Pen", "quantity": 2, "unit_price": "1.50"}],
            }
        )
        order = example.PlaceOrderHandler().handle_place_order(command)

    assert order.customer_id == "c-1"
    assert len(order.items) == 1
    assert isinstance(order.items[0], example.OrderItem)
    assert order.items[0].product_name == "Pen"
    assert order.items[0].quantity == 2
    assert order.items[0].order_id == order.id


def test_a_payload_written_by_hand_loses_the_gift_note_and_check_reports_it():
    example = load_example("guides/domain-definition/value-objects/010/domain.py")

    with example.domain.domain_context():
        command = example.PlaceOrder(
            customer_id="c-1",
            items=[example.OrderItemPayload(product_name="Pen", quantity=2)],
        )
        order = example.PlaceOrderHandler().place(command)

    assert [item.product_name for item in order.items] == ["Pen"]
    assert order.items[0].gift_note is None

    findings = [
        entry
        for entry in example.domain.check(traverse=False)["diagnostics"]
        if entry["code"] == "VALUE_OBJECT_ENTITY_MISMATCH"
    ]
    assert [finding["field"] for finding in findings] == ["gift_note"]
    assert findings[0]["element"].endswith(".OrderItemPayload")
