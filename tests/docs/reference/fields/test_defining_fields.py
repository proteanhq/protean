import json
import uuid
from datetime import date

import pytest

from protean.exceptions import ValidationError
from protean.utils.reflection import declared_fields
from tests.docs.support import load_example

pytestmark = pytest.mark.no_test_domain


def test_annotation_style_fields_validate_and_default():
    example = load_example(
        "guides/domain-definition/fields/defining-fields/001/domain.py"
    )

    with example.domain.domain_context():
        order = example.Order(customer_name="John")
        order.add_items(example.LineItem(description="Lamp", unit_price=10.0))
        with pytest.raises(ValidationError) as exc:
            example.LineItem(description="Lamp", quantity=0)

    assert list(declared_fields(example.LineItem))[:3] == [
        "description",
        "quantity",
        "unit_price",
    ]
    assert len(order.items) == 1
    assert order.items[0].quantity == 1
    assert "quantity" in exc.value.messages


def test_assignment_style_fields_validate_and_link_the_manager():
    example = load_example(
        "guides/domain-definition/fields/defining-fields/002/domain.py"
    )

    with example.domain.domain_context():
        warehouse = example.Warehouse(
            name="Central", capacity=100, manager=example.InventoryManager(name="Ann")
        )
        with pytest.raises(ValidationError) as exc:
            example.Warehouse(name="Central", capacity=-1)

    assert warehouse.capacity == 100
    assert warehouse.manager.warehouse_ref == warehouse.id
    assert "capacity" in exc.value.messages


def test_free_form_json_field_takes_a_fresh_default():
    example = load_example(
        "guides/domain-definition/fields/defining-fields/003/domain.py"
    )

    with example.domain.domain_context():
        first = example.Metric(name="latency")
        second = example.Metric(name="errors")
        with pytest.raises(ValidationError) as exc:
            example.Metric()

    assert first.score == 0.0
    assert first.metadata == {}
    assert first.metadata is not second.metadata
    assert "name" in exc.value.messages


def test_mixed_styles_validate_the_same_way():
    example = load_example(
        "guides/domain-definition/fields/defining-fields/004/domain.py"
    )

    with example.domain.domain_context():
        product = example.Product(name="Lamp", sku="LMP-1", price=10.0)
        with pytest.raises(ValidationError) as name_exc:
            example.Product(name="x" * 51)
        with pytest.raises(ValidationError) as price_exc:
            example.Product(name="Lamp", price=-1.0)

    assert set(declared_fields(example.Product)) == {
        "name",
        "sku",
        "price",
        "in_stock",
        "metadata",
        "id",
    }
    assert product.in_stock is True
    assert product.metadata == {}
    assert "name" in name_exc.value.messages
    assert "price" in price_exc.value.messages


def test_every_style_works_with_deferred_annotations():
    example = load_example(
        "guides/domain-definition/fields/defining-fields/005/domain.py"
    )

    with example.domain.domain_context():
        product = example.Product(name="Lamp", price=10.0)
        with pytest.raises(ValidationError) as name_exc:
            example.Product(price=10.0)
        with pytest.raises(ValidationError) as length_exc:
            example.Product(name="x" * 51)
        with pytest.raises(ValidationError) as price_exc:
            example.Product(name="Lamp", price=-1.0)

    assert product.name == "Lamp"
    assert product.stock == 0
    assert product.metadata == {}
    assert name_exc.value.messages == {"name": ["is required"]}
    assert "name" in length_exc.value.messages
    assert "price" in price_exc.value.messages


def test_plain_type_fields_validate_and_default():
    example = load_example(
        "guides/domain-definition/fields/defining-fields/006/domain.py"
    )

    with example.domain.domain_context():
        first = example.Customer(name="Ann", born_on=date(1990, 5, 1))
        second = example.Customer(name="Raj", born_on=date(1985, 2, 3))
        first.tags.append("vip")
        with pytest.raises(ValidationError) as missing_exc:
            example.Customer()
        with pytest.raises(ValidationError) as empty_exc:
            example.Customer(name="", born_on=date(1990, 5, 1))

    assert first.nickname is None
    assert first.loyalty_points == 0
    assert second.tags == []
    assert missing_exc.value.messages == {
        "name": ["is required"],
        "born_on": ["is required"],
    }
    assert "name" in empty_exc.value.messages


def test_enum_and_uuid_fields_hold_the_member_and_a_uuid():
    example = load_example(
        "guides/domain-definition/fields/defining-fields/007/domain.py"
    )

    with example.domain.domain_context():
        shipment = example.Shipment(
            status="packed",
            priority=2,
            tracking_ref="6f1c1f3e-2b4a-4c55-9a0e-3d2b7f9c8e10",
        )
        data = shipment.to_dict()
        with pytest.raises(ValidationError) as exc:
            example.Shipment(priority=3, tracking_ref="not-a-uuid")

    assert shipment.status is example.ShipmentStatus.PACKED
    assert shipment.priority is example.Priority.HIGH
    assert type(shipment.tracking_ref) is uuid.UUID
    assert data["priority"] == 2
    assert data["tracking_ref"] == "6f1c1f3e-2b4a-4c55-9a0e-3d2b7f9c8e10"
    assert json.loads(json.dumps(data))["status"] == "packed"
    assert set(exc.value.messages) == {"priority", "tracking_ref"}


def test_shared_types_carry_their_options_to_each_field():
    example = load_example(
        "guides/domain-definition/fields/defining-fields/008/domain.py"
    )

    with example.domain.domain_context():
        order = example.Order(
            order_id="ORD-1",
            buyer_email="ann@example.com",
            approver_email="bob@acme.com",
            cc=["carl@example.com"],
        )
        with pytest.raises(ValidationError) as exc:
            example.Order(
                order_id="ORD-" + "1" * 12,
                buyer_email="a" * 255,
                approver_email="bob@example.com",
                cc=["a" * 255],
            )

    fields = declared_fields(example.Order)
    assert order.approver_email == "bob@acme.com"
    assert fields["order_id"].identifier is True
    assert "id" not in fields
    assert fields["buyer_email"].max_length == 254
    assert set(exc.value.messages) == {
        "order_id",
        "buyer_email",
        "approver_email",
        "cc",
    }
    assert exc.value.messages["approver_email"] == ["Use an acme.com address"]
    assert exc.value.messages["cc"][0].startswith("item 0: ")
